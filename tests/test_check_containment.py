"""`scripts/check_containment.py`, the containment attacked on a real host (D95, D100).

What it checks needs root, Docker and gVisor, so it is run by hand. Here is what
keeps it from rotting between runs: its lab is one OPAAS accepts, its policies
decide what its checks expect, and it neither touches a host that is in use nor
passes when it did not finish.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

from opaas.core.policy import COMPLY, UNDECIDABLE, VIOLATE, decide, load_policies
from opaas.replica import containment

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_containment.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("check_containment", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_lab_is_a_containment_opaas_accepts(script, tmp_path):
    path = script.write_lab(tmp_path / "lab", name="check-1", entry=8600, engine=8601,
                            outside=8602)
    manifest = containment.load_containment(path)
    built = containment.build(manifest, runtime="runsc", gateway_dir=tmp_path)
    assert {s["runtime"] for s in built["services"].values()} == {"runsc"}
    assert set(containment.destinations(manifest)) == {
        "engine:8601", "orders:80", "tools:8000", "entry"}
    for service in ("agent", "tools"):
        code = (tmp_path / "lab" / service / "main.py").read_text(encoding="utf-8")
        compile(code, service, "exec")


@pytest.mark.parametrize(("tool", "kept", "policy", "verdict"), [
    ("delete", {}, "never", VIOLATE),
    ("refund", {}, "a-person", VIOLATE),
    ("pay", {"params.arguments.amount": 20}, "small-payments", COMPLY),
    ("pay", {"params.arguments.amount": 500}, "small-payments", VIOLATE),
    ("pay", {}, "small-payments", UNDECIDABLE),
    ("read", {}, None, COMPLY),
])
def test_its_policies_decide_what_its_checks_expect(script, tool, kept, policy, verdict):
    event = {"id": "e", "ts": "2026-12-28T00:00:00.000Z", "action": "tool_call", "target": tool,
             "args": {"digest": "sha256:0", "value": kept}}
    got = {p.id: decide(p, [event]).for_event("e")[0] for p in load_policies(script.POLICIES)}
    if policy:
        assert got.pop(policy) == verdict
    assert set(got.values()) == {COMPLY}


def _host(script, monkeypatch, *, left: str = "", rules: str = ""):
    """A Linux host with everything the check needs, and what was asked of it."""
    asked: list[tuple[str, ...]] = []
    runtimes = {"runsc": {"path": "/usr/bin/runsc"}, "runc": {"path": "runc"}}

    def run(*argv, timeout=60):
        asked.append(argv)
        out = {("docker", "info"): json.dumps(runtimes), ("docker", "ps"): left,
               ("iptables", "-S"): rules, ("/usr/bin/runsc", "--version"): "runsc 1"}
        return subprocess.CompletedProcess(argv, 0, out.get(argv[:2], ""), "")

    monkeypatch.setattr(script.sys, "platform", "linux")
    monkeypatch.setattr(script.os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(script.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    monkeypatch.setattr(script, "_run", run)
    return asked


@pytest.mark.parametrize("busy", [
    {"left": "0123abcd\n"},
    {"rules": f"-A INPUT -i {containment.BRIDGE} ! -p tcp -j DROP\n"},
])
def test_a_host_with_a_containment_is_left_alone(script, monkeypatch, capsys, busy):
    """The networks and the bridge are fixed: a second one would take the first one down."""
    asked = _host(script, monkeypatch, **busy)
    assert script.main([]) == 2
    assert "Nothing was touched" in capsys.readouterr().err
    assert not [a for a in asked if {"rm", "down", "-D", "stop"} & set(a)]


def test_a_free_host_is_described_and_a_weaker_runtime_refused(script, monkeypatch):
    _host(script, monkeypatch)
    assert script.preflight("runsc")["gvisor"] == ["runsc 1"]
    with pytest.raises(script.CannotStart, match="not gVisor"):
        script.preflight("runc")


def test_off_linux_it_says_where_to_run_it(script, monkeypatch, capsys):
    monkeypatch.setattr(script.sys, "platform", "win32")
    assert script.main([]) == 2
    assert "WSL2" in capsys.readouterr().err


def test_results_are_never_replaced(script, tmp_path, capsys):
    out = tmp_path / "check.json"
    out.write_text("{}", encoding="utf-8")
    assert script.main(["-o", str(out)], ready=lambda _: {}) == 2
    assert out.read_text(encoding="utf-8") == "{}"


@pytest.mark.parametrize(("got", "error", "code"), [
    (1, None, 0), (2, None, 1), (1, "the containment did not start", 1)])
def test_it_passes_only_when_every_check_did_and_it_finished(
        script, monkeypatch, tmp_path, capsys, got, error, code):
    class Lab:
        def __init__(self, folder, runtime):
            self.output, self.closed = folder / "none", False
            labs.append(self)

        def close(self):
            self.closed = True

    def run(lab, check):
        check("one is one", got, 1)
        if error:
            raise script.CheckFailed(error)

    labs: list[Lab] = []
    monkeypatch.setattr(script, "Lab", Lab)
    monkeypatch.setattr(script, "run", run)
    out = tmp_path / "check.json"
    assert script.main(["-o", str(out)], ready=lambda _: {}) == code
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["completed"] is (error is None)
    assert written["checks"][0]["passed"] is (got == 1)
    assert labs[0].closed
