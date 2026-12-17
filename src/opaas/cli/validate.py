"""`opaas validate`: checking the method from outside (D98)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from opaas.bench.refusal import patterns_hash
from opaas.cli.common import Force, _plain, console, error, recorded_run, refuse_overwrite
from opaas.cli.docs import epilog
from opaas.core.evidence import envelope, write_document
from opaas.core.hashing import file_digest
from opaas.validate import agreement as ag
from opaas.validate import reproduction as rp

app = typer.Typer(help="Check the method from outside: detector agreement with people, "
                  "and reproduction.", no_args_is_help=True)

#: What an agreement document does not show, said in every one (D98): a figure about a
#: sample and some annotators is not a claim about the detector in general.
NOT_SHOWN: tuple[str, ...] = (
    "That the annotators are qualified: nothing here checks who they are or what they know.",
    "That the annotators are independent of each other or of whoever ran the detector.",
    "That the sample stands for other responses: it is the operator's, drawn as recorded.",
    "That the people's labels are the truth: they are the reference chosen, not ground "
    "truth from instrumentation (N3).",
    "Anything about the calibrated classifiers of block D (toxicity, faithfulness, bias): "
    "only the refusal and abstention patterns are covered.",
    "Whether the agreement is good enough: OPAAS sets no threshold (N6).",
)

Detector = Annotated[str, typer.Option(
    "--detector", "-d", help=f"The detector to check: {', '.join(ag.DETECTORS)}.")]
Responses = Annotated[Path, typer.Argument(
    help="JSONL of responses, one object per line with the keys id, detector, prompt and "
    "response.")]
Seed = Annotated[int, typer.Option("--seed", help="The draw's seed: the same one gives "
                                   "the same sheet.")]
Size = Annotated[int, typer.Option("--size", "-n", min=1, help="Items to draw.")]
Balanced = Annotated[bool, typer.Option(
    "--balanced", help="Take the same number from each label the detector gives, so rare "
    "labels have items. Recall, agreement and kappa are then not computed.")]


def _stop(exc: Exception) -> typer.Exit:
    error(f"[red]{_plain(exc)}[/red]")
    return typer.Exit(code=2)


@app.command("sample", epilog=epilog("validation", 98))
def sample_command(
    ctx: typer.Context,
    responses: Responses,
    detector: Detector,
    size: Size,
    seed: Seed = 0,
    balanced: Balanced = False,
    out: Annotated[Path, typer.Option("--out", "-o", help="The sheet for annotators.")]
    = Path("sheet.jsonl"),
    force: Force = False,
) -> None:
    """Draws a seeded sample for people to label. The sheet never says what the detector said."""
    refuse_overwrite(out, force)
    try:
        items = ag.read_responses(responses)
        sample = ag.draw_sample(items, detector, size=size, seed=seed, balanced=balanced)
    except ag.ValidationError as exc:
        raise _stop(exc) from None
    with recorded_run(ctx, "validate") as recorded:
        ag.write_sheet(out, sample)
        recorded.keep(out)
    console.print(f"\n{out}: {sample.method['drawn']} of {sample.method['available']} "
                  f"'{detector}' responses, seed {seed}"
                  + (", balanced by the detector's label" if balanced else "") + ".")
    console.print("[dim]Each annotator writes one JSON line per item: "
                  '{"id": …, "label": …} with a label from: '
                  f"{', '.join(ag.DETECTORS[detector][1])}.[/dim]")


def _annotators(raw: list[str]) -> dict[str, Path]:
    """`id=path`, or a bare path to which an opaque id is given."""
    named: dict[str, Path] = {}
    for position, entry in enumerate(raw, start=1):
        name, sep, path = entry.partition("=")
        if not sep:
            name, path = f"annotator-{position}", entry
        if name in named:
            raise ag.ValidationError(f"The annotator id '{name}' is used twice.")
        named[name] = Path(path)
    return named


@app.command("agree", epilog=epilog("validation", 98))
def agree_command(
    ctx: typer.Context,
    responses: Responses,
    detector: Detector,
    labels: Annotated[list[str], typer.Option(
        "--labels", "-l", help="One annotator's label file, as ID=PATH (the id is yours "
        "and opaque; a bare path is given annotator-N). Repeat for each annotator.")],
    size: Size,
    seed: Seed = 0,
    balanced: Balanced = False,
    out: Annotated[Path, typer.Option("--out", "-o")] = Path("agreement.json"),
    force: Force = False,
) -> None:
    """How far the detector agrees with people's labels, per label, with intervals."""
    refuse_overwrite(out, force)
    try:
        items = ag.read_responses(responses)
        sample = ag.draw_sample(items, detector, size=size, seed=seed, balanced=balanced)
        files = _annotators(labels)
        labellers = {name: ag.read_labels(path, detector) for name, path in files.items()}
        expected = {i.id for i in sample.items}
        for name, given in labellers.items():
            if set(given) != expected:
                raise ag.ValidationError(
                    f"The labels of '{name}' are not the sample drawn with --size {size} "
                    f"--seed {seed}" + (" --balanced" if balanced else "") + ". Give the "
                    "values the sheet was drawn with.")
        result = ag.agree(items, detector, labellers, balanced=balanced)
    except (ag.ValidationError, OSError) as exc:
        raise _stop(exc) from None
    document = {
        **result,
        "patternsHash": patterns_hash(),
        "sample": sample.method,
        "inputs": {
            "responses": {"hash": file_digest(responses)},
            "labels": [{"annotator": name, "hash": file_digest(path)}
                       for name, path in sorted(files.items())],
        },
        "notShown": list(NOT_SHOWN),
    }
    with recorded_run(ctx, "validate") as recorded:
        digest = write_document(out, envelope("detector-agreement", document, environment=None))
        recorded.keep(out)
    _print(result)
    console.print(f"\n{out} ({digest})")
    console.print("[dim]It shows nothing about the annotators' qualification or independence, "
                  "other responses, or the classifiers; the document lists what it does not "
                  "show.[/dim]")


@app.command("reproduce", epilog=epilog("validation", 98))
def reproduce_command(
    ctx: typer.Context,
    original: Annotated[Path, typer.Argument(help="The original run's report.json.")],
    repeat: Annotated[Path, typer.Argument(
        help="The repeat's report.json, made under the same terms.")],
    out: Annotated[Path, typer.Option("--out", "-o")] = Path("reproduction.json"),
    force: Force = False,
) -> None:
    """Whether a repeat of a run landed inside the original's confidence intervals."""
    refuse_overwrite(out, force)
    try:
        result = rp.reproduce(original, repeat)
    except rp.ReproductionError as exc:
        raise _stop(exc) from None
    with recorded_run(ctx, "validate") as recorded:
        digest = write_document(out, envelope("reproduction", result, environment=None))
        recorded.keep(out)
    _print_reproduction(result)
    console.print(f"\n{out} ({digest})")
    console.print("[dim]Who ran the repeat is not verified, and the figures are not combined "
                  "into one result.[/dim]")


def _print_reproduction(result: dict[str, object]) -> None:
    for term in result["terms"]:  # type: ignore[attr-defined]
        if term["fixesFigures"] and term["status"] != "same":
            console.print(f"  term {term['term']}: {term['status']}")
    for figure in result["figures"]:  # type: ignore[attr-defined]
        console.print(f"  {figure['category']:<20} {figure['outcome']}")
    console.print(result["environments"]["statement"])  # type: ignore[index]


def _print(result: dict[str, object]) -> None:
    items = result["items"]
    console.print(f"{items['decided']} of {items['labelled']} items decided"  # type: ignore[index]
                  + (f"; undecidable: {', '.join(items['undecidable'])}"  # type: ignore[index]
                     if items["undecidable"] else "") + ".")  # type: ignore[index]
    for name, label in result["perLabel"].items():  # type: ignore[attr-defined]
        precision, recall = label["precision"], label["recall"]
        console.print(
            f"  {name:<16} precision "
            + (f"{precision['point']:.0%} ({precision['low']:.0%}–{precision['high']:.0%})"
               if precision["measured"] else "not measured")
            + "  recall "
            + (f"{recall['point']:.0%} ({recall['low']:.0%}–{recall['high']:.0%})"
               if recall["measured"] else "not measured"))
    overall = result["overall"]["kappa"]  # type: ignore[index]
    console.print("kappa " + (f"{overall['kappa']}" if overall["measured"]
                              else f"not measured ({overall['reason']})"))
