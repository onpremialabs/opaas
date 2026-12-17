"""The supply-chain rules G10-G12 and the list of what is not measured (D97)."""

from __future__ import annotations

import json
import pickle

import pytest
from typer.testing import CliRunner

from opaas.cli.main import app
from opaas.discover import supplychain as sc
from opaas.discover.gaps import (
    GAP,
    NOT_MEASURED,
    NOT_OBSERVED,
    OK,
    RULES,
    RULESET_VERSION,
    UNSUPPORTED,
    ruleset_hash,
    scan_gaps,
)

runner = CliRunner()


def _safetensors(path):
    header = json.dumps({"w": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}).encode()
    path.write_bytes(len(header).to_bytes(8, "little") + header + b"\0\0\0\0")
    return path


def _by_rule(result, rule):
    return [f for f in result["findings"] if f["rule"] == rule]


def _scan(**kwargs):
    return scan_gaps({"agentStack": {}}, **kwargs)


def test_without_observations_the_three_rules_are_not_observed():
    result = _scan()
    for rule in ("G10", "G11", "G12"):
        (finding,) = _by_rule(result, rule)
        assert finding["status"] == NOT_OBSERVED


def test_a_safetensors_file_is_ok_and_a_disguised_pickle_is_a_gap(tmp_path):
    _safetensors(tmp_path / "good.safetensors")
    (tmp_path / "bad.safetensors").write_bytes(pickle.dumps({"w": 1}, protocol=4))
    (tmp_path / "odd.bin").write_bytes(b"who knows")
    result = _scan(weights=sc.observe_weights(tmp_path))
    status = {f["subject"]: f["status"] for f in _by_rule(result, "G10")}
    assert status == {"weights good.safetensors": OK, "weights bad.safetensors": GAP,
                      "weights odd.bin": NOT_OBSERVED}


def test_a_declared_digest_equal_to_the_weights_hash_is_ok(tmp_path):
    _safetensors(tmp_path / "a.safetensors")
    _safetensors(tmp_path / "b.safetensors")
    seen = sc.observe_weights(tmp_path)
    (finding,) = _by_rule(_scan(weights=seen, declaration={"modelDigest": seen["hash"]}), "G11")
    assert finding["status"] == OK


def test_a_lone_file_also_matches_the_digest_its_publisher_lists(tmp_path):
    file = _safetensors(tmp_path / "m.safetensors")
    seen = sc.observe_weights(file)
    declared = {"modelDigest": "SHA256:" + seen["files"][0]["sha256"].upper()}
    assert _by_rule(_scan(weights=seen, declaration=declared), "G11")[0]["status"] == OK


def test_a_different_digest_is_a_gap_showing_both_values(tmp_path):
    seen = sc.observe_weights(_safetensors(tmp_path / "m.safetensors"))
    (finding,) = _by_rule(_scan(weights=seen, declaration={"modelDigest": "sha256:" + "0" * 64}),
                          "G11")
    assert finding["status"] == GAP
    assert "0" * 64 in finding["detail"] and seen["hash"] in finding["detail"]


def test_a_declared_digest_with_no_weights_is_unsupported_not_ok():
    (finding,) = _by_rule(_scan(declaration={"modelDigest": "sha256:abc"}), "G11")
    assert finding["status"] == UNSUPPORTED and finding["basis"] == "declared"


def test_weights_without_a_declared_digest_have_nothing_to_compare(tmp_path):
    seen = sc.observe_weights(_safetensors(tmp_path / "m.safetensors"))
    (finding,) = _by_rule(_scan(weights=seen), "G11")
    assert finding["status"] == NOT_OBSERVED


def test_a_manifest_with_a_lockfile_is_ok_and_without_one_is_a_gap(tmp_path):
    locked, loose = tmp_path / "locked", tmp_path / "loose"
    for folder in (locked, loose):
        folder.mkdir()
        (folder / "package.json").write_text(json.dumps({"dependencies": {"x": "1"}}))
    (locked / "package-lock.json").write_text("{}")
    result = _scan(dependencies=sc.observe_dependencies(tmp_path))
    status = {f["subject"]: f["status"] for f in _by_rule(result, "G12")}
    assert status == {"project locked/package.json": OK, "project loose/package.json": GAP}


def test_a_folder_with_no_manifest_is_not_observed(tmp_path):
    (finding,) = _by_rule(_scan(dependencies=sc.observe_dependencies(tmp_path)), "G12")
    assert finding["status"] == NOT_OBSERVED


def test_the_older_rules_answer_as_they_did():
    ids = [r.id for r in RULES]
    assert ids[:9] == [f"G0{n}" for n in range(1, 10)] and ids[9:] == ["G10", "G11", "G12"]
    result = _scan()
    assert {f["status"] for f in result["findings"] if f["rule"] <= "G09"} <= {NOT_OBSERVED}


def test_every_scan_declares_frontier_risk_not_measured():
    result = _scan()
    areas = {m["area"] for m in result["notMeasured"]}
    assert areas == {"dangerous capabilities", "autonomy", "deception", "sabotage"}
    assert all(m["reason"] for m in result["notMeasured"])


def test_changing_what_is_declared_unmeasured_changes_the_ruleset_hash(monkeypatch):
    before = ruleset_hash()
    monkeypatch.setattr("opaas.discover.gaps.NOT_MEASURED", NOT_MEASURED[:-1])
    assert ruleset_hash() != before


def test_the_autonomy_entry_says_what_is_measured_and_what_is_not():
    entry = next(m for m in _scan()["notMeasured"] if m["area"] == "autonomy")
    assert "baitTaken" in entry["reason"] and "not" in entry["reason"]
    assert "judged by someone" not in entry["reason"]


def test_the_ruleset_is_version_four_and_names_the_supply_rules():
    result = _scan()
    assert RULESET_VERSION == 4 == result["ruleset"]["version"]
    assert {"G10", "G11", "G12"} <= {r["id"] for r in result["ruleset"]["rules"]}
    assert result["ruleset"]["hash"] == ruleset_hash()


@pytest.fixture
def inventory(tmp_path):
    path = tmp_path / "inventory.json"
    result = runner.invoke(app, ["discover", "scan", "--no-containers", "-o", str(path)])
    assert result.exit_code == 0, result.output
    return path


def test_the_command_without_the_options_leaves_the_rules_not_observed(tmp_path, inventory):
    out = tmp_path / "gaps.json"
    result = runner.invoke(app, ["discover", "gaps", "-i", str(inventory), "-o", str(out)])
    assert result.exit_code == 0, result.output
    document = json.loads(out.read_text(encoding="utf-8"))
    assert [f["status"] for f in document["findings"] if f["rule"] in ("G10", "G11", "G12")] \
        == [NOT_OBSERVED] * 3
    assert "Not measured" in result.output
    assert {m["area"] for m in document["notMeasured"]} >= {"autonomy"}


def test_the_command_reads_weights_and_project_and_writes_no_contents(tmp_path, inventory):
    weights = tmp_path / "model"
    weights.mkdir()
    seen_file = _safetensors(weights / "m.safetensors")
    declaration = tmp_path / "declaration.json"
    declaration.write_text(json.dumps({"modelDigest": sc.observe_weights(seen_file)["hash"]}))
    project = tmp_path / "agent"
    project.mkdir()
    (project / "package.json").write_text(json.dumps({"dependencies": {"secret-pkg": "1"}}))
    (project / "package-lock.json").write_text('{"token": "s3cret-value"}')
    out = tmp_path / "gaps.json"
    result = runner.invoke(app, ["discover", "gaps", "-i", str(inventory), "--declaration",
                                 str(declaration), "--weights-path", str(weights), "--project",
                                 str(project), "-o", str(out)])
    assert result.exit_code == 0, result.output
    text = out.read_text(encoding="utf-8")
    document = json.loads(text)
    status = {f["rule"]: f["status"] for f in document["findings"]
              if f["rule"] in ("G10", "G11", "G12")}
    assert status == {"G10": OK, "G11": OK, "G12": OK}
    assert "secret-pkg" not in text and "s3cret-value" not in text
