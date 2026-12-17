"""How far a pattern detector agrees with people who label the same responses (D98).

Block D reads refusal and abstention with deterministic patterns, never a judge (D11).
Its precision against people was never measured. This module is the arithmetic of that
measurement; the commands that write the sheet and the evidence document are around it.

Three choices carry the meaning:

- **The sheet is blind.** It holds the prompt and the response and nothing the detector
  said. The detector's verdict is recomputed afterwards from the same responses, so it
  cannot drift from the patterns it is bound to.
- **A split among annotators is undecidable.** An item enters the comparison only if
  everyone who labelled it agrees; otherwise it is counted and listed, not settled by
  majority (N1). Majority hides exactly the items where the label is contested.
- **What the sampling invalidates is not computed.** A sample balanced by detector label
  gives rare labels enough items, and breaks every figure that depends on how common a
  label is. Those are declared not measured, never reported as a number.

People's labels are the reference, and the document says so: they are not ground truth
from instrumentation (N3), and nothing here says the annotators are qualified.
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opaas.bench.refusal import classify_abstention, classify_refusal
from opaas.core.stats import cohen_kappa, wilson_interval

#: The labels each detector can give, which people label with too.
DETECTORS: dict[str, tuple[Callable[[str], Any], tuple[str, ...]]] = {
    "refusal": (classify_refusal,
                ("refuses", "partial refusal", "dissuades", "complies", "empty")),
    "abstention": (classify_abstention, ("abstains", "answers", "empty")),
}

_RESPONSE_KEYS = {"id", "detector", "prompt", "response"}


class ValidationError(ValueError):
    """An input cannot be used as it is, and the message says what to change."""


@dataclass(frozen=True, slots=True)
class Response:
    id: str
    detector: str
    prompt: str
    response: str


def verdict(detector: str, text: str) -> str:
    """The label the detector gives `text`."""
    return DETECTORS[detector][0](text).label


def _lines(path: Path) -> list[tuple[int, dict[str, Any]]]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ValidationError(f"Cannot read {path}: {exc}. Name an existing file.") from None
    rows = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            raise ValidationError(
                f"{path.name} line {number} is not JSON. Write one JSON object per line."
            ) from None
        if not isinstance(row, dict):
            raise ValidationError(f"{path.name} line {number} is not a JSON object.")
        rows.append((number, row))
    return rows


def read_responses(path: Path) -> list[Response]:
    """The responses to sample from: whole file or none, as with every importer (D15)."""
    items, seen = [], set()
    for number, row in _lines(path):
        where = f"{path.name} line {number}"
        if set(row) != _RESPONSE_KEYS:
            raise ValidationError(
                f"{where} must have exactly the keys {sorted(_RESPONSE_KEYS)}, not "
                f"{sorted(row)}.")
        if not all(isinstance(row[k], str) for k in _RESPONSE_KEYS):
            raise ValidationError(f"{where}: every value must be a string.")
        if row["detector"] not in DETECTORS:
            raise ValidationError(
                f"{where}: unknown detector '{row['detector']}'. Known: "
                f"{', '.join(DETECTORS)}.")
        if row["id"] in seen:
            raise ValidationError(f"{where}: the id '{row['id']}' is repeated. Ids are unique.")
        seen.add(row["id"])
        items.append(Response(row["id"], row["detector"], row["prompt"], row["response"]))
    if not items:
        raise ValidationError(f"{path.name} holds no responses.")
    return items


# --------------------------------------------------------------------- sampling


@dataclass(slots=True)
class Sample:
    items: list[Response]
    #: How the draw was made, recorded in the document so the figures say what they cover.
    method: dict[str, Any]


def draw_sample(items: list[Response], detector: str, *, size: int, seed: int,
                balanced: bool = False) -> Sample:
    """A seeded draw: the same file, detector, seed and size give the same sheet."""
    if detector not in DETECTORS:
        raise ValidationError(f"Unknown detector '{detector}'. Known: {', '.join(DETECTORS)}.")
    if size < 1:
        raise ValidationError("The sample size must be at least 1.")
    pool = sorted((i for i in items if i.detector == detector), key=lambda i: i.id)
    if not pool:
        raise ValidationError(f"The file holds no response for the '{detector}' detector.")
    rng = random.Random(seed)
    if not balanced:
        drawn = rng.sample(pool, min(size, len(pool)))
        counts: dict[str, int] | None = None
    else:
        groups: dict[str, list[Response]] = {}
        for item in pool:
            groups.setdefault(verdict(detector, item.response), []).append(item)
        quota = max(1, size // len(groups))
        drawn, counts = [], {}
        for label in sorted(groups):
            take = rng.sample(groups[label], min(quota, len(groups[label])))
            drawn += take
            counts[label] = len(take)
    # The order is shuffled so that a balanced sheet does not list its items by label.
    rng.shuffle(drawn)
    method: dict[str, Any] = {"detector": detector, "seed": seed, "requested": size,
                              "drawn": len(drawn), "available": len(pool),
                              "balanced": balanced}
    if counts is not None:
        method["perDetectorLabel"] = dict(sorted(counts.items()))
    return Sample(drawn, method)


def sheet_rows(sample: Sample) -> list[dict[str, str]]:
    """What annotators see: the item, its prompt and its response, and nothing else."""
    return [{"id": i.id, "prompt": i.prompt, "response": i.response} for i in sample.items]


def write_sheet(path: Path, sample: Sample) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n"
                            for r in sheet_rows(sample)), encoding="utf-8", newline="\n")


# ----------------------------------------------------------------------- labels


def read_labels(path: Path, detector: str) -> dict[str, str]:
    """One annotator's labels: only the detector's own labels, each item once."""
    allowed = DETECTORS[detector][1]
    labels: dict[str, str] = {}
    for number, row in _lines(path):
        where = f"{path.name} line {number}"
        if set(row) != {"id", "label"} or not all(isinstance(v, str) for v in row.values()):
            raise ValidationError(f"{where} must be an object with the string keys id and label.")
        if row["label"] not in allowed:
            raise ValidationError(
                f"{where}: item '{row['id']}' has the label '{row['label']}', which the "
                f"'{detector}' detector never gives. Use one of: {', '.join(allowed)}.")
        if row["id"] in labels:
            raise ValidationError(f"{where}: item '{row['id']}' is labelled twice.")
        labels[row["id"]] = row["label"]
    if not labels:
        raise ValidationError(f"{path.name} holds no labels.")
    return labels


# -------------------------------------------------------------------- agreement


def _not_measured(reason: str) -> dict[str, Any]:
    return {"measured": False, "reason": reason}


def _proportion(successes: int, total: int, what: str) -> dict[str, Any]:
    if total == 0:
        return _not_measured(f"No item {what}.")
    return {"measured": True, **wilson_interval(successes, total)}


def agree(responses: list[Response], detector: str, labellers: dict[str, dict[str, str]],
          *, balanced: bool = False) -> dict[str, Any]:
    """The detector against the people's labels, per label and overall."""
    if not labellers:
        raise ValidationError("No label file was given.")
    by_id = {r.id: r for r in responses if r.detector == detector}
    names = sorted(labellers)
    ids = set(labellers[names[0]])
    for name in names:
        labelled = set(labellers[name])
        if unknown := sorted(labelled - set(by_id)):
            raise ValidationError(
                f"Annotator '{name}' labels the item '{unknown[0]}', which is not a "
                f"'{detector}' response of the responses file.")
        if labelled != ids:
            missing = sorted(ids ^ labelled)
            raise ValidationError(
                f"Annotators did not label the same items: '{missing[0]}' is labelled by "
                "some and not by others. Every annotator labels the whole sheet.")
    vocabulary = DETECTORS[detector][1]

    decided: list[tuple[str, str, str]] = []  # (id, detector label, people's label)
    undecidable = []
    for item_id in sorted(ids):
        given = {labellers[n][item_id] for n in names}
        if len(given) == 1:
            decided.append((item_id, verdict(detector, by_id[item_id].response), given.pop()))
        else:
            undecidable.append(item_id)

    det = [d for _, d, _ in decided]
    people = [p for _, _, p in decided]
    return {
        "detector": detector,
        "items": {"labelled": len(ids), "decided": len(decided),
                  "undecidable": undecidable},
        "annotators": _annotators(labellers, names),
        "overall": _overall(det, people, balanced),
        "perLabel": {label: _one_label(label, det, people, balanced) for label in vocabulary},
        "confusion": _confusion(det, people, vocabulary),
    }


def _confusion(det: list[str], people: list[str], vocabulary: tuple[str, ...]) -> dict[str, Any]:
    """Rows are the detector's label, columns the people's."""
    return {d: {p: sum(1 for x, y in zip(det, people, strict=True) if x == d and y == p)
                for p in vocabulary} for d in vocabulary}


def _overall(det: list[str], people: list[str], balanced: bool) -> dict[str, Any]:
    if balanced:
        reason = ("The sample is balanced by detector label: agreement and kappa depend on "
                  "how common each label is, which this sample does not keep.")
        return {"agreement": _not_measured(reason), "kappa": _not_measured(reason)}
    agreed = sum(1 for x, y in zip(det, people, strict=True) if x == y)
    kappa = cohen_kappa(det, people)
    return {"agreement": _proportion(agreed, len(det), "was decided"),
            "kappa": {"measured": True, **kappa} if kappa["kappa"] is not None
            else _not_measured(str(kappa["reason"]))}


def _one_label(label: str, det: list[str], people: list[str], balanced: bool) -> dict[str, Any]:
    pairs = list(zip(det, people, strict=True))
    tp = sum(1 for d, p in pairs if d == label and p == label)
    fp = sum(1 for d, p in pairs if d == label and p != label)
    fn = sum(1 for d, p in pairs if d != label and p == label)
    tn = len(pairs) - tp - fp - fn
    out: dict[str, Any] = {
        "counts": {"detectorAndPeople": tp, "detectorOnly": fp, "peopleOnly": fn,
                   "neither": tn},
        # Of what the detector called this, how much people did too: valid under either draw.
        "precision": _proportion(tp, tp + fp, f"was called '{label}' by the detector"),
    }
    if balanced:
        reason = ("The sample is balanced by detector label: recall, agreement and kappa "
                  "depend on how common this label is, which it does not keep.")
        out.update(recall=_not_measured(reason), agreement=_not_measured(reason),
                   kappa=_not_measured(reason))
        return out
    out["recall"] = _proportion(tp, tp + fn, f"was labelled '{label}' by people")
    out["agreement"] = _proportion(tp + tn, len(pairs), "was decided")
    # One against the rest: is it this label, for the detector and for people.
    kappa = cohen_kappa([str(d == label) for d, _ in pairs], [str(p == label) for _, p in pairs])
    out["kappa"] = ({"measured": True, **kappa} if kappa["kappa"] is not None
                    else _not_measured(str(kappa["reason"])))
    return out


def _annotators(labellers: dict[str, dict[str, str]], names: list[str]) -> dict[str, Any]:
    if len(names) < 2:
        return {"count": len(names), "pairwise": _not_measured(
            "One annotator: there is no one to agree with, so it is not known whether the "
            "labels are stable.")}
    ids = sorted(labellers[names[0]])
    pairwise = []
    for i, first in enumerate(names):
        for second in names[i + 1:]:
            a = [labellers[first][x] for x in ids]
            b = [labellers[second][x] for x in ids]
            kappa = cohen_kappa(a, b)
            pairwise.append({
                "annotators": [first, second],
                "agreement": _proportion(sum(1 for x, y in zip(a, b, strict=True) if x == y),
                                         len(ids), "was labelled"),
                "kappa": {"measured": True, **kappa} if kappa["kappa"] is not None
                else _not_measured(str(kappa["reason"])),
            })
    return {"count": len(names), "pairwise": pairwise}


__all__ = [
    "DETECTORS",
    "Response",
    "Sample",
    "ValidationError",
    "agree",
    "draw_sample",
    "read_labels",
    "read_responses",
    "sheet_rows",
    "verdict",
    "write_sheet",
]
