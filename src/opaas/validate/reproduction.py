"""Did a repeat of a run, under the same terms, land inside the original's intervals? (D98)

A reproduction is `compare` plus a check that the two runs were made on the same terms. The
interval rule is not reimplemented here: `compare` says whether two intervals overlap, and
this module only renames its verdicts (`no-difference` is `reproduced`, `difference` is
`differs`) and refuses to call a figure reproduced when a hash that fixes it is not the same.

What it does not do is say who ran the repeat. The two reports are bound to whatever
environment each recorded, and that is all: independence of the second operator is not
something a file can show, and the document says so.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from opaas.bench.compare import ComparisonError, LoadedReport, compare, load_reports
from opaas.core.hashing import sha256_json


class ReproductionError(ValueError):
    """The pair cannot be recorded as a reproduction."""


#: The outcome of a figure, by what `compare` said. Anything not listed keeps its own word:
#: a figure `compare` could not weigh is not turned into one it could.
OUTCOMES = {"no-difference": "reproduced", "difference": "differs"}

#: What each outcome says, in words that name no model, run or file.
DETAILS = {
    "reproduced": "The confidence intervals overlap: the repeat falls within what the "
                  "original's sample can tell apart.",
    "differs": "The confidence intervals do not overlap: the repeat differs from the original.",
    "not-measured": "The figure is in only one of the two reports.",
    "not-comparable": "The reports are not comparable on this figure.",
}

#: The terms that fix the figures this module compares (block B accuracy per category),
#: in the order they are shown.
TERMS: tuple[str, ...] = ("specVersion", "config", "weights", "dataset:capability",
                          "promptTemplate")

#: Terms recorded for the sake of the reader but feeding no figure compared here.
OTHER_TERMS: tuple[str, ...] = ("dataset:safety", "detector")

#: What a reproduction document does not show, said in every one.
NOT_SHOWN: tuple[str, ...] = (
    "That the second operator is independent of the first: who ran the repeat is not "
    "verified, only the files are.",
    "That the repeat was made on other hardware or another deployment: the environments are "
    "recorded and compared by hash, and only when both reports recorded one.",
    "Anything about figures without a confidence interval (performance, consistency, "
    "safety rates): `compare` weighs no difference there, and neither does this document.",
    "A total: figures are listed one by one and not combined (no score, no tier).",
)


def _get(report: dict[str, Any], *path: str) -> Any:
    value: Any = report
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value or None


def _suite(report: LoadedReport, name: str) -> dict[str, Any]:
    return report.suite(name) or {}


def terms_of(report: LoadedReport) -> dict[str, str | None]:
    """The hash behind each term, or None when the report records none."""
    payload = report.report
    capability, safety = _suite(report, "capability"), _suite(report, "safety")
    found = {
        "specVersion": report.spec_version,
        "config": _get(payload, "configuration", "configHash"),
        "weights": _get(payload, "model", "weightsHash", "hash"),
        "dataset:capability": _get(capability, "dataset", "datasetHash"),
        "promptTemplate": capability.get("promptTemplateHash"),
        "dataset:safety": _get(safety, "dataset", "datasetHash"),
        "detector": safety.get("detectorHash"),
    }
    for task, record in sorted((safety.get("classifiers") or {}).items()):
        if isinstance(record, dict):
            found[f"classifier:{task}"] = record.get("weightsHash")
    return {key: (str(value) if value else None) for key, value in found.items()}


def check_terms(original: LoadedReport, repeat: LoadedReport) -> list[dict[str, Any]]:
    """Each term as `same`, `differs` or `not-recorded` (in either report)."""
    first, second = terms_of(original), terms_of(repeat)
    rows = []
    for term in [*TERMS, *OTHER_TERMS,
                 *sorted((set(first) | set(second)) - {*TERMS, *OTHER_TERMS})]:
        a, b = first.get(term), second.get(term)
        status = ("not-recorded" if a is None or b is None
                  else "same" if a == b else "differs")
        rows.append({"term": term, "original": a, "repeat": b, "status": status,
                     "fixesFigures": term in TERMS})
    return rows


def _environment(report: LoadedReport) -> dict[str, Any]:
    fingerprint = report.report.get("deploymentFingerprint")
    if not isinstance(fingerprint, dict) or not fingerprint:
        return {"recorded": False}
    return {"recorded": True, "hash": sha256_json(fingerprint)}


def _compare_environments(original: LoadedReport, repeat: LoadedReport) -> dict[str, Any]:
    first, second = _environment(original), _environment(repeat)
    if not (first["recorded"] and second["recorded"]):
        statement = ("At least one report recorded no deployment fingerprint, so whether the "
                     "repeat changed the hardware or deployment is not known.")
        same: bool | None = None
    elif first["hash"] == second["hash"]:
        statement = "Both reports are bound to the same deployment: the repeat did not change " \
                    "the hardware or the engine."
        same = True
    else:
        statement = "The reports are bound to different deployments."
        same = False
    return {"original": first, "repeat": second, "same": same, "statement": statement}


def _figures(original: LoadedReport, repeat: LoadedReport,
             blocked: list[str]) -> list[dict[str, Any]]:
    figures = []
    for row in compare([original, repeat])["capability"]:
        first, second = row["runs"]
        verdict = row["verdict"]
        outcome = OUTCOMES.get(verdict["status"], verdict["status"])
        # compare's own wording names the runs by model; this document carries no names.
        detail = DETAILS.get(outcome, "This figure could not be weighed.")
        if blocked and outcome in ("reproduced", "differs", "no-interval", "same", "changed"):
            outcome = "not-comparable"
            detail = (f"Not weighed: {', '.join(blocked)} "
                      f"{'is' if len(blocked) == 1 else 'are'} not the same in both reports, "
                      "or not recorded in one of them.")
        figures.append({
            "metric": "accuracy",
            "category": row["category"],
            "original": first["accuracy"],
            "repeat": second["accuracy"],
            "outcome": outcome,
            "detail": detail,
        })
    return figures


def reproduce(original_path: Path, repeat_path: Path) -> dict[str, Any]:
    """The reproduction of `original` by `repeat`: terms, figures one by one, environments."""
    try:
        original, repeat = load_reports([original_path, repeat_path])
    except ComparisonError as exc:
        raise ReproductionError(str(exc)) from None
    if original.digest == repeat.digest:
        raise ReproductionError("These are the same report: a report is not its own "
                                "reproduction. Give the original and a repeat run.")
    if original.kind != "model" or repeat.kind != "model":
        raise ReproductionError("Reproduction is recorded for bench reports of a model. Agent "
                                "and system reports are compared with `opaas compare`.")
    if original.is_baseline or repeat.is_baseline:
        raise ReproductionError("A cloud baseline cannot be reproduced or reproduce anything: "
                                "its run is on someone else's terms (D22).")
    terms = check_terms(original, repeat)
    blocked = [row["term"] for row in terms if row["fixesFigures"] and row["status"] != "same"]
    return {
        "original": {"runId": original.report.get("runId"), "reportHash": original.digest},
        "repeat": {"runId": repeat.report.get("runId"), "reportHash": repeat.digest},
        "terms": terms,
        "figures": _figures(original, repeat, blocked),
        "environments": _compare_environments(original, repeat),
        "independenceVerified": False,
        "notShown": list(NOT_SHOWN),
    }
