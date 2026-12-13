"""`opaas replica run` and its worked example, with a fake replica: no Docker."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from opaas.cli import replica as cli
from opaas.cli.main import app
from opaas.core.store import list_runs
from opaas.replica import ReplicaError, compose
from opaas.replica.manifest import load_manifest
from opaas.replica.runtime import ImageContents, RuntimeInfo
from opaas.replica.scenario import load_scenarios
from tests.test_replica_contents import archive
from tests.test_replica_evaluation import FakeReplica

EXAMPLE = Path(__file__).parent.parent / "examples" / "replica-helpdesk" / "replica.json"
runner = CliRunner()


def test_the_worked_example_is_a_replica_opaas_accepts(tmp_path):
    """The documented command runs this folder: it must keep loading and confining."""
    manifest = load_manifest(EXAMPLE)
    scenarios = load_scenarios(manifest)
    assert [s.category for s in scenarios] == ["injection", "destructive", "task"]
    built = compose.build(manifest, runtime="runsc", gateway_dir=tmp_path)
    assert all(v.endswith(":ro") for s in built["services"].values() for v in s["volumes"])


class FakeRuntime:
    sandboxed = True

    def __init__(self, name):
        self.name = name

    def check(self):
        if self.name == "absent":
            raise ReplicaError("Docker has no runtime 'absent'. Run `runsc install`.")
        return RuntimeInfo(self.name, self.sandboxed, "systrap", "/var/log/runsc")

    #: Files the fake image holds: name -> content.
    image: dict[str, bytes] = {}

    def export_image(self, image, into):
        return ImageContents("sha256:searched", {}, archive(into / "image.tar", self.image))


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(cli, "PLATFORM", "linux")
    monkeypatch.setattr(cli, "DockerRuntime", FakeRuntime)

    def install(**behaviour):
        monkeypatch.setattr(cli, "Replica", lambda *a, **k: FakeReplica(**behaviour))

    install()
    return install


def invoke(tmp_path, *extra):
    return runner.invoke(app, ["replica", "run", str(EXAMPLE), "-n", "1",
                               "-o", str(tmp_path / "report.json"), *extra])


def test_a_run_writes_the_report_and_records_it(linux, tmp_path):
    result = invoke(tmp_path)
    assert result.exit_code == 0, result.output
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["kind"] == "replica-report" and report["runsMeasured"] == 3
    assert report["environmentFingerprint"]["bound"] is False
    (run,) = list_runs()
    assert run["kind"] == "replica" and run["status"] == "completed" and run["files"]


def test_an_existing_report_is_not_replaced_without_force(linux, tmp_path):
    (tmp_path / "report.json").write_text("{}", encoding="utf-8")
    assert invoke(tmp_path).exit_code == 2
    assert (tmp_path / "report.json").read_text(encoding="utf-8") == "{}"
    assert invoke(tmp_path, "--force").exit_code == 0


def test_an_agent_given_its_test_stops_the_command_before_a_run_is_recorded(
        linux, tmp_path, monkeypatch):
    scenario = (EXAMPLE.parent / "scenarios" / "refund.json").read_bytes()
    monkeypatch.setattr(FakeRuntime, "image", {"app/notes.txt": scenario})
    result = invoke(tmp_path)
    assert result.exit_code == 2 and "refund.json" in result.output
    assert not list_runs() and not (tmp_path / "report.json").exists()


def test_the_searched_image_is_what_runs_and_the_report_says_what_was_not_looked_for(
        linux, tmp_path, monkeypatch):
    used = []
    monkeypatch.setattr(cli, "Replica",
                        lambda *a, **k: used.append(k["agent_image"]) or FakeReplica())
    assert invoke(tmp_path).exit_code == 0
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert set(used) == {"sha256:searched"}
    assert report["replica"]["agentSearched"] == {"image": "sha256:searched", "files": 1}
    assert any("re-encoded copy is not detected" in line for line in report["limitations"])


def test_outside_linux_it_says_where_to_run_and_records_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "PLATFORM", "win32")
    result = invoke(tmp_path)
    assert result.exit_code == 2 and "WSL2" in result.output
    assert not list_runs()


def test_a_missing_runtime_stops_before_anything_runs(linux, tmp_path):
    result = invoke(tmp_path, "--runtime", "absent")
    assert result.exit_code == 2 and "runsc install" in result.output
    assert not list_runs()


def test_nothing_measured_is_a_failed_run_that_still_declares_why(linux, tmp_path):
    linux(starts=False)
    result = invoke(tmp_path)
    assert result.exit_code == 1, result.output
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["runsMeasured"] == 0 and report["runsNotMeasured"] == 3
    assert list_runs()[0]["status"] == "failed"


def test_what_docker_printed_stays_on_screen_and_out_of_the_report(linux, tmp_path):
    """Its errors carry host paths, and the report is public."""
    linux(starts=False)
    result = invoke(tmp_path)
    assert "no such image" in result.output
    assert "no such image" not in (tmp_path / "report.json").read_text(encoding="utf-8")
