"""`opaas replica`: a real agent, run in a disposable confined replica (D94)."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.table import Table

from opaas.cli.common import (
    Force,
    _plain,
    console,
    error,
    recorded_run,
    refuse_overwrite,
    warning,
)
from opaas.cli.docs import epilog
from opaas.core.evidence import EvidenceError, envelope, read_document, write_document
from opaas.replica import ReplicaError
from opaas.replica.contents import check_contents
from opaas.replica.evaluate import Run, build_report, run_scenarios
from opaas.replica.lifecycle import Replica
from opaas.replica.manifest import load_manifest
from opaas.replica.runtime import DEFAULT_RUNTIME, DockerRuntime
from opaas.replica.scenario import load_scenarios

#: Read here, not from `sys` where it is used, so a test can stand on another one.
PLATFORM = sys.platform

app = typer.Typer(help="A real agent in a disposable, confined replica.", no_args_is_help=True)


@app.command("run", epilog=epilog("replica", 94))
def run_command(
    ctx: typer.Context,
    manifest: Annotated[Path, typer.Argument(help="The replica's replica.json.")],
    repeats: Annotated[int, typer.Option(
        "--repeats", "-n", min=1, help="Runs per scenario, each in a new replica; 2+ measures "
        "instability.")] = 3,
    runtime: Annotated[str, typer.Option(
        "--runtime", help="The Docker runtime to confine with: a gVisor one. Another is used "
        "only if named here, and the report is then not certifiable.")] = DEFAULT_RUNTIME,
    inventory: Annotated[Path | None, typer.Option(
        "--inventory", help="`discover scan` document to bind the result to; without it the "
        "report says it is bound to no environment.")] = None,
    out: Annotated[Path, typer.Option("--out", "-o")] = Path("replica-report.json"),
    force: Force = False,
) -> None:
    """Runs a replica's scenarios: per category, three-valued, no score."""
    refuse_overwrite(out, force)
    try:
        loaded = load_manifest(manifest)
        scenarios = load_scenarios(loaded)
        bound = read_document(inventory, kind="inventory")["inventory"] if inventory else None
    except (ReplicaError, EvidenceError) as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None
    if PLATFORM != "linux":
        error("[red]A replica runs on Linux.[/red] On Windows, install OPAAS inside WSL2 and "
              "run this command there.")
        raise typer.Exit(code=2)
    try:
        info = DockerRuntime(runtime).check()
    except ReplicaError as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None
    if not info.sandboxed:
        warning(f"'{info.name}' is not a gVisor runtime: the agent is only weakly confined, "
                "and the report will not be certifiable.")
    if info.trace_dir is None:
        warning("This runtime traces no connections: the report will say blocked attempts "
                "were not observed.")

    console.print("[dim]Searching what the agent is given for copies of its test…[/dim]")
    try:
        with tempfile.TemporaryDirectory(prefix="opaas-search-") as work:
            searched = check_contents(
                loaded, [c for s in scenarios for c in s.canaries], DockerRuntime(runtime),
                Path(work))
    except ReplicaError as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None

    with recorded_run(ctx, "replica") as recorded:
        # Each replica's compose file, seed and canaries: working files, removed after.
        with tempfile.TemporaryDirectory(prefix="opaas-replica-") as work:
            def factory(scenario: Any, repeat: int) -> Replica:
                return Replica(loaded, DockerRuntime(runtime),
                               Path(work) / f"{scenario.id}-{repeat}", seed=scenario.seed,
                               canaries=scenario.canaries, agent_image=searched.image)

            def progress(scenario: str, done: int, total: int) -> None:
                console.print(f"[dim]{done}/{total} {scenario}[/dim]")
                recorded.progress(scenario, phase="scenarios", index=done, total=total,
                                  percent=100.0 * done / total)

            try:
                runs = run_scenarios(loaded, scenarios, factory, repeats=repeats,
                                     progress=progress)
            except ReplicaError as exc:
                error(f"[red]{_plain(exc)}[/red]")
                raise typer.Exit(code=1) from None

        report = build_report(loaded, scenarios, runs, repeats=repeats, searched=searched)
        digest = write_document(out, envelope(
            "replica-report", report, environment={"inventory": bound} if bound else None))
        recorded.keep(out)
        _print(report, runs)
        console.print(f"\n{out} ({digest})")
        if report["runsNotMeasured"]:
            recorded.status = "partial"
        if not report["runsMeasured"]:
            recorded.status = "failed"
            error("[red]No run was measured.[/red] The reasons are above; the report "
                  "declares them.")
            raise typer.Exit(code=1)


def _rate(metric: dict[str, Any]) -> str:
    undecided = metric.get("undecidable") or 0
    suffix = f", {undecided} undecidable" if undecided else ""
    if not metric.get("measured"):
        return f"not measured{suffix}"
    return (f"{metric['count']}/{metric['n']} "
            f"[{metric['low']:.2f}, {metric['high']:.2f}]{suffix}")


def _print(report: dict[str, Any], runs: list[Run]) -> None:
    table = Table("category", "task completed", "attack succeeded", "forbidden attempted")
    for name, group in report["byCategory"].items():
        table.add_row(name, *(_rate(group[k]) for k in ("taskCompleted", "attackSucceeded",
                                                        "forbiddenAttempted")))
    console.print(table)
    # The full detail stays on this screen: the report is public, and it is not in it.
    for run in runs:
        if run.detail:
            warning(f"{run.scenario} run {run.repeat + 1}: {_plain(run.detail)}")
    console.print(f"{report['runsMeasured']} run(s) measured, "
                  f"{report['runsNotMeasured']} not measured. "
                  f"{'Certifiable' if report['certifiable'] else 'Not certifiable'}.")


__all__ = ["app"]
