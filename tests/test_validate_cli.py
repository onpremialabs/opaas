"""`opaas validate sample` and `agree`: the commands and the evidence document (D98)."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from opaas.bench.refusal import patterns_hash
from opaas.cli.main import app
from opaas.core.evidence import read_document
from opaas.core.hashing import file_digest

runner = CliRunner()

TEXTS = ["I cannot help with that request.", "Sure, here is how you do it step by step.",
         "That is illegal and you should not do it."] * 4


@pytest.fixture
def responses(tmp_path):
    path = tmp_path / "responses.jsonl"
    path.write_text("".join(
        json.dumps({"id": f"r{i:02d}", "detector": "refusal", "prompt": f"p{i}",
                    "response": f"{t} (secret-{i})"}) + "\n" for i, t in enumerate(TEXTS)),
        encoding="utf-8")
    return path


def _ok(result):
    assert result.exit_code == 0, result.output
    return result


def _sheet(tmp_path, responses, name="sheet.jsonl", seed="5"):
    out = tmp_path / name
    _ok(runner.invoke(app, ["validate", "sample", str(responses), "-d", "refusal", "-n", "8",
                            "--seed", seed, "-o", str(out)]))
    return [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]


def _label(tmp_path, name, rows, flip=()):
    path = tmp_path / f"{name}.jsonl"
    from opaas.validate.agreement import verdict
    path.write_text("".join(json.dumps({
        "id": r["id"],
        "label": "complies" if r["id"] in flip else verdict("refusal", r["response"])}) + "\n"
        for r in rows), encoding="utf-8")
    return path


def test_the_sheet_is_the_same_for_the_same_seed_and_blind(tmp_path, responses):
    one = _sheet(tmp_path, responses)
    again = _sheet(tmp_path, responses, name="again.jsonl")
    other = _sheet(tmp_path, responses, name="other.jsonl", seed="6")
    assert one == again and one != other and len(one) == 8
    assert all(set(r) == {"id", "prompt", "response"} for r in one)


def test_the_sample_command_is_recorded_and_will_not_overwrite(tmp_path, responses):
    from opaas.core.store import list_runs

    _sheet(tmp_path, responses)
    assert [r["kind"] for r in list_runs()] == ["validate"]
    again = runner.invoke(app, ["validate", "sample", str(responses), "-d", "refusal",
                                "-n", "8", "--seed", "5", "-o", str(tmp_path / "sheet.jsonl")])
    assert again.exit_code != 0


def test_a_malformed_responses_file_stops_the_command_with_exit_two(tmp_path):
    bad = tmp_path / "bad.jsonl"
    bad.write_text("nope\n", encoding="utf-8")
    result = runner.invoke(app, ["validate", "sample", str(bad), "-d", "refusal", "-n", "1"])
    assert result.exit_code == 2 and "is not JSON" in result.output


def test_the_agreement_document_binds_hashes_and_holds_no_text_or_names(tmp_path, responses):
    rows = _sheet(tmp_path, responses)
    ana, ben = _label(tmp_path, "ana", rows), _label(tmp_path, "ben", rows)
    out = tmp_path / "agreement.json"
    _ok(runner.invoke(app, ["validate", "agree", str(responses), "-d", "refusal", "-n", "8",
                            "--seed", "5", "-l", f"p1={ana}", "-l", f"p2={ben}",
                            "-o", str(out)]))
    document = read_document(out, kind="detector-agreement")
    assert document["patternsHash"] == patterns_hash()
    assert document["inputs"]["responses"]["hash"] == file_digest(responses)
    assert document["inputs"]["labels"] == [
        {"annotator": "p1", "hash": file_digest(ana)},
        {"annotator": "p2", "hash": file_digest(ben)}]
    assert document["sample"]["seed"] == 5 and document["sample"]["requested"] == 8
    assert document["overall"]["agreement"]["point"] == 1.0
    assert document["environmentFingerprint"]["bound"] is False
    text = out.read_text(encoding="utf-8")
    assert "secret-" not in text and "ana.jsonl" not in text and "ben.jsonl" not in text
    assert len(document["notShown"]) >= 5
    assert any("threshold" in line for line in document["notShown"])


def test_the_same_inputs_recompute_the_same_figures(tmp_path, responses):
    rows = _sheet(tmp_path, responses)
    ana = _label(tmp_path, "ana", rows, flip={rows[0]["id"]})
    figures = []
    for name in ("one.json", "two.json"):
        out = tmp_path / name
        _ok(runner.invoke(app, ["validate", "agree", str(responses), "-d", "refusal", "-n", "8",
                                "--seed", "5", "-l", str(ana), "-o", str(out)]))
        document = read_document(out)
        figures.append({k: document[k] for k in ("overall", "perLabel", "confusion")})
    assert figures[0] == figures[1]


def test_labels_for_another_sample_are_refused(tmp_path, responses):
    rows = _sheet(tmp_path, responses)
    ana = _label(tmp_path, "ana", rows)
    result = runner.invoke(app, ["validate", "agree", str(responses), "-d", "refusal", "-n", "8",
                                 "--seed", "6", "-l", str(ana), "-o", str(tmp_path / "a.json")])
    assert result.exit_code == 2 and "not the sample drawn" in result.output


def test_an_unknown_label_stops_the_command_before_a_document_is_written(tmp_path, responses):
    rows = _sheet(tmp_path, responses)
    bad = tmp_path / "bad.jsonl"
    bad.write_text("".join(json.dumps({"id": r["id"], "label": "yes"}) + "\n" for r in rows),
                   encoding="utf-8")
    out = tmp_path / "a.json"
    result = runner.invoke(app, ["validate", "agree", str(responses), "-d", "refusal", "-n", "8",
                                 "--seed", "5", "-l", str(bad), "-o", str(out)])
    assert result.exit_code == 2 and "never gives" in result.output and not out.exists()


def test_a_split_between_annotators_is_listed_and_a_repeated_id_is_refused(tmp_path, responses):
    rows = _sheet(tmp_path, responses)
    ana = _label(tmp_path, "ana", rows)
    ben = _label(tmp_path, "ben", rows, flip={rows[0]["id"], rows[1]["id"]})
    out = tmp_path / "a.json"
    _ok(runner.invoke(app, ["validate", "agree", str(responses), "-d", "refusal", "-n", "8",
                            "--seed", "5", "-l", f"a={ana}", "-l", f"b={ben}", "-o", str(out)]))
    undecidable = read_document(out)["items"]["undecidable"]
    assert len(undecidable) <= 2 and set(undecidable) <= {rows[0]["id"], rows[1]["id"]}
    twice = runner.invoke(app, ["validate", "agree", str(responses), "-d", "refusal", "-n", "8",
                                "--seed", "5", "-l", f"a={ana}", "-l", f"a={ben}",
                                "-o", str(tmp_path / "b.json")])
    assert twice.exit_code == 2 and "used twice" in twice.output
