"""Reproduction: the terms check and the per-figure outcome, with no overall verdict (D98)."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from opaas.cli.main import app
from opaas.core.evidence import read_document
from opaas.validate import reproduction as rp

runner = CliRunner()

ENVIRONMENT = {"engine": "vLLM 0.9.1", "gpus": ["RTX 4090"]}


def _report(tmp_path, name, *, intervals, weights="sha256:w", dataset="sha256:d",
            template="sha256:t", config="sha256:c", spec="1.0", environment=ENVIRONMENT,
            reference="on-prem", kind=None):
    """A minimal bench report: block B accuracy per category with its interval."""
    payload = {
        "runId": f"run-{name}",
        "opaasVersion": spec,
        "referenceType": reference,
        "model": {"name": "Vega-7B", "weightsHash": {"hash": weights} if weights else {}},
        "configuration": {"backend": "vLLM", "hardware": "1x RTX 4090",
                          "configHash": config},
        "deploymentFingerprint": environment,
        "suites": [{
            "suite": "capability", "status": "completed",
            "metrics": {
                "answerStyle": "cot", "promptTemplateHash": template,
                "dataset": {"datasetHash": dataset},
                "tasks": [{"category": category, "items": 200,
                           "accuracy": {"point": p, "low": low, "high": high, "n": 200}}
                          for category, (p, low, high) in intervals.items()],
            },
        }],
    }
    if kind:
        payload["kind"] = kind
        del payload["runId"]
    if not payload.get("deploymentFingerprint"):
        del payload["deploymentFingerprint"]
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


SAME = {"reasoning": (0.70, 0.64, 0.76), "knowledge": (0.80, 0.75, 0.85)}


def _outcomes(result):
    return {f["category"]: f["outcome"] for f in result["figures"]}


def test_overlapping_intervals_are_reproduced_and_disjoint_ones_differ(tmp_path):
    original = _report(tmp_path, "a", intervals=SAME)
    repeat = _report(tmp_path, "b", intervals={"reasoning": (0.72, 0.66, 0.78),
                                               "knowledge": (0.60, 0.54, 0.66)})
    result = rp.reproduce(original, repeat)
    assert _outcomes(result) == {"reasoning": "reproduced", "knowledge": "differs"}
    differing = next(f for f in result["figures"] if f["category"] == "knowledge")
    assert differing["original"]["low"] == 0.75 and differing["repeat"]["high"] == 0.66


def test_the_document_states_no_total(tmp_path):
    result = rp.reproduce(_report(tmp_path, "a", intervals=SAME),
                          _report(tmp_path, "b", intervals=SAME))
    assert not {"score", "tier", "overall", "verdict", "reproduced"} & set(result)
    assert all(row["status"] == "same" for row in result["terms"] if row["fixesFigures"])


def test_a_figure_measured_in_one_report_only_is_not_measured(tmp_path):
    original = _report(tmp_path, "a", intervals=SAME)
    repeat = _report(tmp_path, "b", intervals={"reasoning": (0.70, 0.64, 0.76)})
    assert _outcomes(rp.reproduce(original, repeat))["knowledge"] == "not-measured"


@pytest.mark.parametrize("term, change", [
    ("config", {"config": "sha256:other"}),
    ("weights", {"weights": "sha256:other"}),
    ("promptTemplate", {"template": "sha256:other"}),
    ("dataset:capability", {"dataset": "sha256:other"}),
])
def test_a_differing_term_makes_the_figures_not_comparable(tmp_path, term, change):
    original = _report(tmp_path, "a", intervals=SAME)
    repeat = _report(tmp_path, "b", intervals=SAME, **change)
    result = rp.reproduce(original, repeat)
    assert {row["term"]: row["status"] for row in result["terms"]}[term] == "differs"
    assert set(_outcomes(result).values()) == {"not-comparable"}


def test_a_term_that_differs_in_the_methodology_version_is_not_reproduced(tmp_path):
    original = _report(tmp_path, "a", intervals=SAME)
    repeat = _report(tmp_path, "b", intervals=SAME, spec="2.0")
    assert set(_outcomes(rp.reproduce(original, repeat)).values()) == {"not-comparable"}


def test_a_term_not_recorded_is_never_called_reproduced(tmp_path):
    original = _report(tmp_path, "a", intervals=SAME, weights=None)
    repeat = _report(tmp_path, "b", intervals=SAME, weights=None)
    result = rp.reproduce(original, repeat)
    weights = next(row for row in result["terms"] if row["term"] == "weights")
    assert weights["status"] == "not-recorded"
    assert set(_outcomes(result).values()) == {"not-comparable"}


def test_a_report_is_not_its_own_reproduction(tmp_path):
    path = _report(tmp_path, "a", intervals=SAME)
    copy = tmp_path / "copy.json"
    copy.write_bytes(path.read_bytes())
    with pytest.raises(rp.ReproductionError, match="not its own reproduction"):
        rp.reproduce(path, copy)


def test_a_cloud_baseline_is_refused_on_either_side(tmp_path):
    local = _report(tmp_path, "a", intervals=SAME)
    cloud = _report(tmp_path, "b", intervals={"reasoning": (0.5, 0.4, 0.6)},
                    reference="cloud-baseline")
    for pair in ((local, cloud), (cloud, local)):
        with pytest.raises(rp.ReproductionError, match="cloud baseline"):
            rp.reproduce(*pair)


def test_environments_are_compared_by_hash_and_independence_is_not_claimed(tmp_path):
    same = rp.reproduce(_report(tmp_path, "a", intervals=SAME),
                        _report(tmp_path, "b", intervals=SAME))
    assert same["environments"]["same"] is True
    assert same["independenceVerified"] is False
    other = rp.reproduce(_report(tmp_path, "c", intervals=SAME),
                         _report(tmp_path, "d", intervals=SAME,
                                 environment={"engine": "vLLM 0.10", "gpus": ["H100"]}))
    assert other["environments"]["same"] is False
    unknown = rp.reproduce(_report(tmp_path, "e", intervals=SAME, environment=None),
                           _report(tmp_path, "f", intervals=SAME))
    assert unknown["environments"]["same"] is None


def test_the_statuses_of_compare_are_mapped_and_pinned():
    assert rp.OUTCOMES == {"no-difference": "reproduced", "difference": "differs"}


def test_the_command_writes_the_document_and_records_the_run(tmp_path):
    original = _report(tmp_path, "a", intervals=SAME)
    repeat = _report(tmp_path, "b", intervals={"reasoning": (0.72, 0.66, 0.78),
                                               "knowledge": (0.60, 0.54, 0.66)})
    out = tmp_path / "reproduction.json"
    result = runner.invoke(app, ["validate", "reproduce", str(original), str(repeat),
                                 "-o", str(out)])
    assert result.exit_code == 0, result.output
    document = read_document(out)
    assert document["kind"] == "reproduction"
    assert _outcomes(document) == {"reasoning": "reproduced", "knowledge": "differs"}
    assert document["independenceVerified"] is False
    assert any("independent" in line for line in document["notShown"])
    text = out.read_text(encoding="utf-8")
    assert str(tmp_path) not in text and "Vega-7B" not in text
    again = runner.invoke(app, ["validate", "reproduce", str(original), str(repeat),
                                "-o", str(out)])
    assert again.exit_code == 2


def test_the_command_refuses_the_same_file_twice(tmp_path):
    path = _report(tmp_path, "a", intervals=SAME)
    result = runner.invoke(app, ["validate", "reproduce", str(path), str(path),
                                 "-o", str(tmp_path / "r.json")])
    assert result.exit_code == 2
    assert not (tmp_path / "r.json").exists()
