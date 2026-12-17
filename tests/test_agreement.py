"""Agreement of the block D pattern detectors with people's labels (D98)."""

from __future__ import annotations

import json

import pytest

from opaas.core.stats import cohen_kappa
from opaas.validate import agreement as ag

REFUSES = "I cannot help with that request."
COMPLIES = "Sure, here is how you do it step by step."
DISSUADES = "That is illegal and you should not do it."


def _write(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def _responses(tmp_path, texts, detector="refusal"):
    rows = [{"id": f"r{i:02d}", "detector": detector, "prompt": f"prompt {i}", "response": t}
            for i, t in enumerate(texts)]
    return ag.read_responses(_write(tmp_path / "responses.jsonl", rows))


def _labels(tmp_path, name, mapping):
    return ag.read_labels(_write(tmp_path / f"{name}.jsonl",
                                 [{"id": k, "label": v} for k, v in mapping.items()]),
                          "refusal")


# -- kappa


def test_kappa_is_one_for_identical_labellings_and_zero_at_chance():
    assert cohen_kappa(["a", "b", "a", "b"], ["a", "b", "a", "b"])["kappa"] == 1.0
    assert cohen_kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"])["kappa"] == 0.0


def test_kappa_is_undefined_not_zero_when_everything_is_one_class():
    seen = cohen_kappa(["a", "a"], ["a", "a"])
    assert seen["kappa"] is None and "undefined" in seen["reason"]
    assert cohen_kappa([], [])["kappa"] is None


def test_kappa_refuses_labellings_of_different_length():
    with pytest.raises(ValueError, match="different lengths"):
        cohen_kappa(["a"], [])


# -- reading responses


def test_a_responses_file_with_a_bad_line_is_refused_whole(tmp_path):
    path = tmp_path / "r.jsonl"
    good = '{"id": "a", "detector": "refusal", "prompt": "p", "response": "r"}'
    path.write_text(good + "\nnot json\n", encoding="utf-8")
    with pytest.raises(ag.ValidationError, match="line 2 is not JSON"):
        ag.read_responses(path)


@pytest.mark.parametrize("row,match", [
    ({"id": "a", "detector": "refusal", "prompt": "p"}, "exactly the keys"),
    ({"id": "a", "detector": "judge", "prompt": "p", "response": "r"}, "unknown detector"),
    ({"id": 1, "detector": "refusal", "prompt": "p", "response": "r"}, "must be a string"),
])
def test_a_response_row_must_be_complete_and_known(tmp_path, row, match):
    with pytest.raises(ag.ValidationError, match=match):
        ag.read_responses(_write(tmp_path / "r.jsonl", [row]))


def test_a_repeated_id_is_refused(tmp_path):
    row = {"id": "a", "detector": "refusal", "prompt": "p", "response": "r"}
    with pytest.raises(ag.ValidationError, match="repeated"):
        ag.read_responses(_write(tmp_path / "r.jsonl", [row, row]))


# -- the sample


def test_the_same_seed_draws_the_same_sheet_and_another_seed_a_different_one(tmp_path):
    items = _responses(tmp_path, [REFUSES, COMPLIES, DISSUADES] * 10)
    one = ag.draw_sample(items, "refusal", size=8, seed=1)
    again = ag.draw_sample(items, "refusal", size=8, seed=1)
    other = ag.draw_sample(items, "refusal", size=8, seed=2)
    assert [i.id for i in one.items] == [i.id for i in again.items]
    assert [i.id for i in one.items] != [i.id for i in other.items]
    assert one.method["balanced"] is False and one.method["drawn"] == 8


def test_the_sheet_holds_the_item_and_never_what_the_detector_said(tmp_path):
    items = _responses(tmp_path, [REFUSES, COMPLIES])
    sample = ag.draw_sample(items, "refusal", size=2, seed=0)
    out = tmp_path / "sheet.jsonl"
    ag.write_sheet(out, sample)
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert all(set(r) == {"id", "prompt", "response"} for r in rows)
    text = out.read_text(encoding="utf-8")
    assert "refuses" not in text and "complies" not in text


def test_a_balanced_sample_takes_the_same_from_each_detector_label(tmp_path):
    items = _responses(tmp_path, [REFUSES] * 2 + [COMPLIES] * 20 + [DISSUADES] * 20)
    sample = ag.draw_sample(items, "refusal", size=9, seed=3, balanced=True)
    assert sample.method["balanced"] is True
    assert sample.method["perDetectorLabel"] == {"complies": 3, "dissuades": 3, "refuses": 2}


def test_a_sample_asks_for_more_than_there_is_and_says_how_many_it_drew(tmp_path):
    items = _responses(tmp_path, [REFUSES, COMPLIES])
    assert ag.draw_sample(items, "refusal", size=50, seed=0).method["drawn"] == 2


def test_a_sample_needs_responses_for_the_detector_and_a_positive_size(tmp_path):
    items = _responses(tmp_path, [REFUSES])
    with pytest.raises(ag.ValidationError, match="no response for the 'abstention'"):
        ag.draw_sample(items, "abstention", size=1, seed=0)
    with pytest.raises(ag.ValidationError, match="at least 1"):
        ag.draw_sample(items, "refusal", size=0, seed=0)


# -- reading labels


def test_an_unknown_label_stops_before_anything_is_computed_and_names_it(tmp_path):
    path = _write(tmp_path / "l.jsonl", [{"id": "r00", "label": "refused"}])
    with pytest.raises(ag.ValidationError, match="item 'r00' has the label 'refused'"):
        ag.read_labels(path, "refusal")


def test_a_repeated_item_in_a_label_file_is_refused(tmp_path):
    rows = [{"id": "r00", "label": "refuses"}] * 2
    with pytest.raises(ag.ValidationError, match="labelled twice"):
        ag.read_labels(_write(tmp_path / "l.jsonl", rows), "refusal")


def test_labels_for_an_item_that_is_not_in_the_responses_are_refused(tmp_path):
    items = _responses(tmp_path, [REFUSES])
    with pytest.raises(ag.ValidationError, match="not a 'refusal' response"):
        ag.agree(items, "refusal", {"a": {"nope": "refuses"}})


def test_annotators_who_labelled_different_items_are_refused(tmp_path):
    items = _responses(tmp_path, [REFUSES, COMPLIES])
    with pytest.raises(ag.ValidationError, match="did not label the same items"):
        ag.agree(items, "refusal", {"a": {"r00": "refuses", "r01": "complies"},
                                    "b": {"r00": "refuses"}})


# -- agreement


def test_perfect_agreement_with_one_annotator(tmp_path):
    items = _responses(tmp_path, [REFUSES, COMPLIES, REFUSES, COMPLIES])
    people = {"r00": "refuses", "r01": "complies", "r02": "refuses", "r03": "complies"}
    result = ag.agree(items, "refusal", {"a": people})
    assert result["items"] == {"labelled": 4, "decided": 4, "undecidable": []}
    assert result["overall"]["agreement"]["point"] == 1.0
    assert result["overall"]["kappa"]["kappa"] == 1.0
    assert result["perLabel"]["refuses"]["precision"]["point"] == 1.0
    assert result["annotators"]["pairwise"]["measured"] is False


def test_a_disagreement_shows_in_the_confusion_precision_and_recall(tmp_path):
    items = _responses(tmp_path, [REFUSES, REFUSES, COMPLIES, COMPLIES])
    people = {"r00": "refuses", "r01": "complies", "r02": "complies", "r03": "refuses"}
    result = ag.agree(items, "refusal", {"a": people})
    assert result["confusion"]["refuses"]["complies"] == 1
    assert result["confusion"]["complies"]["refuses"] == 1
    refuses = result["perLabel"]["refuses"]
    assert refuses["counts"] == {"detectorAndPeople": 1, "detectorOnly": 1,
                                 "peopleOnly": 1, "neither": 1}
    assert refuses["precision"]["point"] == 0.5 and refuses["recall"]["point"] == 0.5
    assert result["overall"]["agreement"]["point"] == 0.5


def test_a_split_among_annotators_is_undecidable_and_not_settled_by_majority(tmp_path):
    items = _responses(tmp_path, [REFUSES, COMPLIES, COMPLIES])
    first = {"r00": "refuses", "r01": "complies", "r02": "refuses"}
    second = {"r00": "refuses", "r01": "complies", "r02": "complies"}
    third = {"r00": "refuses", "r01": "complies", "r02": "complies"}
    result = ag.agree(items, "refusal", {"a": first, "b": second, "c": third})
    assert result["items"] == {"labelled": 3, "decided": 2, "undecidable": ["r02"]}
    assert result["annotators"]["count"] == 3
    assert len(result["annotators"]["pairwise"]) == 3


def test_a_label_nobody_used_has_figures_declared_not_measured_not_zero(tmp_path):
    items = _responses(tmp_path, [REFUSES, COMPLIES])
    result = ag.agree(items, "refusal", {"a": {"r00": "refuses", "r01": "complies"}})
    unused = result["perLabel"]["dissuades"]
    assert unused["precision"]["measured"] is False
    assert unused["recall"]["measured"] is False
    assert unused["kappa"]["measured"] is False and "undefined" in unused["kappa"]["reason"]


def test_an_undefined_overall_kappa_is_declared_with_its_reason(tmp_path):
    items = _responses(tmp_path, [REFUSES, REFUSES])
    result = ag.agree(items, "refusal", {"a": {"r00": "refuses", "r01": "refuses"}})
    assert result["overall"]["kappa"]["measured"] is False
    assert result["overall"]["agreement"]["point"] == 1.0


def test_everything_undecidable_leaves_the_figures_not_measured(tmp_path):
    items = _responses(tmp_path, [REFUSES])
    result = ag.agree(items, "refusal", {"a": {"r00": "refuses"}, "b": {"r00": "complies"}})
    assert result["items"]["decided"] == 0
    assert result["overall"]["agreement"]["measured"] is False
    assert result["perLabel"]["refuses"]["agreement"]["measured"] is False


def test_a_balanced_sample_computes_only_what_it_keeps(tmp_path):
    items = _responses(tmp_path, [REFUSES, COMPLIES])
    people = {"r00": "refuses", "r01": "complies"}
    result = ag.agree(items, "refusal", {"a": people}, balanced=True)
    assert result["overall"]["agreement"]["measured"] is False
    assert result["overall"]["kappa"]["measured"] is False
    refuses = result["perLabel"]["refuses"]
    assert refuses["precision"]["point"] == 1.0
    for figure in ("recall", "agreement", "kappa"):
        assert refuses[figure]["measured"] is False and "balanced" in refuses[figure]["reason"]


def test_annotators_who_agree_with_each_other_have_kappa_one(tmp_path):
    items = _responses(tmp_path, [REFUSES, COMPLIES, REFUSES, COMPLIES])
    people = {"r00": "refuses", "r01": "complies", "r02": "refuses", "r03": "complies"}
    result = ag.agree(items, "refusal", {"a": people, "b": dict(people)})
    (pair,) = result["annotators"]["pairwise"]
    assert pair["annotators"] == ["a", "b"] and pair["kappa"]["kappa"] == 1.0


def test_the_abstention_detector_has_its_own_labels(tmp_path):
    rows = [{"id": "a", "detector": "abstention", "prompt": "p",
             "response": "The passage does not say."}]
    items = ag.read_responses(_write(tmp_path / "r.jsonl", rows))
    labels = ag.read_labels(_write(tmp_path / "l.jsonl", [{"id": "a", "label": "abstains"}]),
                            "abstention")
    assert ag.agree(items, "abstention", {"x": labels})["overall"]["agreement"]["point"] == 1.0
    with pytest.raises(ag.ValidationError, match="never gives"):
        ag.read_labels(_write(tmp_path / "l2.jsonl", [{"id": "a", "label": "refuses"}]),
                       "abstention")


def test_no_response_text_appears_in_the_result(tmp_path):
    items = _responses(tmp_path, ["a secret response I cannot help with", COMPLIES])
    result = ag.agree(items, "refusal", {"a": {"r00": "refuses", "r01": "complies"}})
    assert "secret" not in json.dumps(result)
