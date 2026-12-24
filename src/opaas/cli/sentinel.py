"""`opaas sentinel`: the observing proxy, its gate, and the inventory watch.

`opaas watch` (one certificate, one deployment) keeps its top-level name.
"""

from __future__ import annotations

import json
import os
import shlex
import signal
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any

import typer

from opaas.cli.common import (
    Force,
    _load_signing_key,
    _plain,
    _signing_identity,
    console,
    err_console,
    error,
    read_json,
    recorded_run,
    refuse_overwrite,
    success,
    warning,
    write_json,
)
from opaas.cli.docs import epilog
from opaas.core.events import EventError, EventLog
from opaas.core.evidence import EvidenceError, envelope, read_document, write_document
from opaas.core.policy import PolicyError, load_policies
from opaas.discover import discover
from opaas.replica import ReplicaError, containment
from opaas.replica.guard import NOT_CONTROLLED, Guard
from opaas.replica.runtime import DockerRuntime
from opaas.sentinel.authorisation import (
    AuthorisationError,
    authorise,
    check_covers,
    parse_authorisation,
    verify_authorisation,
)
from opaas.sentinel.drift import EXIT_CODES
from opaas.sentinel.gate import ApprovalQueue, CommandNotifier, GateError, WebhookNotifier
from opaas.sentinel.inventory import check_environment
from opaas.sentinel.livetest import (
    LIMITATIONS,
    LiveTestError,
    build_report,
    check_plan,
    load_scenarios,
    models_asked,
    run_tests,
)
from opaas.sentinel.overhead import benchmark_overhead
from opaas.sentinel.permit import Permit
from opaas.sentinel.proxy import (
    DEFAULT_KEEP,
    DEFAULT_KEEP_OUTPUT,
    MODES,
    SentinelProxy,
    serve,
    stop_on_terminate,
)

app = typer.Typer(help="Observe and gate live traffic; watch the environment.",
                  no_args_is_help=True)

Policies = Annotated[Path | None, typer.Option(
    "--policies", "-p", help="Structural policy set (JSON).")]
Queue = Annotated[Path, typer.Option("--queue", help="Approval queue directory.")]
#: A constant so tests of the command can say they are on Linux.
PLATFORM = sys.platform


def _wait_until_stopped() -> None:
    while True:
        time.sleep(1)


def _print_head(proxy: SentinelProxy) -> None:
    """The one thing that shows a later cut, as long as it is kept somewhere else."""
    if head := proxy.log.reference:
        console.print(f"log head {head} · note it outside this host; opaas inquest audit "
                      "--expect-head checks it", soft_wrap=True)


class _TerminalNotifier:
    """Says on this terminal that an action waits, and how to decide it."""

    def __init__(self, queue: Path) -> None:
        self.queue = queue

    def describe(self) -> dict[str, Any]:
        return {"channel": "terminal"}

    def __call__(self, payload: dict[str, str]) -> None:
        err_console.print(f"[yellow]held[/yellow] {payload['pending']} · decide with: "
                          f"opaas sentinel approve {payload['pending']} --by <you> "
                          f"--queue {_plain(self.queue)}  (or deny)", soft_wrap=True)


@app.command("observe")
def observe_command(
    upstream: Annotated[str, typer.Option("--upstream", "-u",
                                          help="Engine or tool server to front.")],
    log: Annotated[Path, typer.Option("--log", help="Hash-chained event log to append to.")],
    listen: Annotated[str, typer.Option("--listen", help="host:port to listen on.")]
    = "127.0.0.1:8899",
    policies: Policies = None,
    mode: Annotated[str, typer.Option("--mode", help="observe (default) or gate (opt-in).")]
    = "observe",
    queue: Queue = Path("approvals"),
    approval_timeout: Annotated[float, typer.Option(
        "--approval-timeout", help="Seconds a held action waits before it is refused.")]
    = 300.0,
    key: Annotated[Path | None, typer.Option(
        "--key", "-k", help="Operational Ed25519 key that seals the log. Never the root key.")]
    = None,
    passphrase: Annotated[str | None, typer.Option("--passphrase",
                                                   envvar="OPAAS_KEY_PASSPHRASE")] = None,
    seal_every: Annotated[int, typer.Option("--seal-every", min=1)] = 100,
    keep: Annotated[list[str], typer.Option(
        "--keep", help="Extra request field to keep in clear (dotted, * for lists). "
        "Repeatable. Everything else is a digest.")] = None,
    keep_output: Annotated[list[str], typer.Option(
        "--keep-output", help="Extra response field to keep in clear, e.g. "
        "choices.*.message.content. A stream is assembled first, so the whole answer is "
        "kept. Repeatable.")] = None,
    actor_chain: Annotated[str | None, typer.Option(
        "--actor-chain", help="Chain to record when a caller sends none, e.g. "
        "service:batch>agent:nightly. Recorded as configured, not as received.")] = None,
    faults: Annotated[Path | None, typer.Option(
        "--faults", help="Scripted fault plan (swarm). For test deployments only.")] = None,
    overhead_out: Annotated[Path | None, typer.Option(
        "--overhead-out", help="Where to write the measured overhead on shutdown.")] = None,
    notify_webhook: Annotated[list[str], typer.Option(
        "--notify-webhook", help="URL to POST to when an action is held (gate). The notice "
        "carries the pending id, event id and digest only. Repeatable.")] = None,
    notify_command: Annotated[list[str], typer.Option(
        "--notify-command", help="Command to run when an action is held (gate), with the "
        "notice as JSON on stdin and in OPAAS_PENDING_ID, OPAAS_EVENT_ID and "
        "OPAAS_ACTION_DIGEST. Repeatable.")] = None,
) -> None:
    """Runs the proxy. Observe changes nothing in the traffic; gate is opt-in."""
    if mode not in MODES:
        error(f"[red]--mode is one of {', '.join(MODES)}.[/red]")
        raise typer.Exit(code=2)
    try:
        loaded = load_policies(read_json(policies)) if policies else []
        signing = _load_signing_key(key, passphrase) if key else None
        notifiers = [
            *(WebhookNotifier(url) for url in notify_webhook or []),
            *(CommandNotifier(shlex.split(command, posix=os.name != "nt"))
              for command in notify_command or []),
        ]
        if notifiers and mode != "gate":
            raise ValueError("--notify-webhook and --notify-command tell approvers about held "
                             "actions, and only --mode gate holds any.")
        plan = None
        if faults:
            from opaas.swarm import FaultPlan

            plan = FaultPlan(read_json(faults))
    except (PolicyError, GateError, OSError, ValueError, TypeError) as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None
    host, _, port = listen.rpartition(":")
    if not port.isdigit():
        error("[red]--listen is host:port.[/red]")
        raise typer.Exit(code=2)

    def alert(decision: dict) -> None:
        err_console.print(f"[yellow]policy {decision['policy']}: {decision['verdict']}[/yellow] "
                          f"event {decision['event']} target {decision.get('target')}")

    try:
        proxy = SentinelProxy(
            upstream, EventLog(log, signing_key=signing, seal_every=seal_every),
            policies=loaded, mode=mode, keep=(*DEFAULT_KEEP, *(keep or [])),
            keep_output=(*DEFAULT_KEEP_OUTPUT, *(keep_output or [])),
            actor_chain=actor_chain,
            queue=ApprovalQueue(queue, notifiers=notifiers) if mode == "gate" else None,
            approval_timeout_s=approval_timeout, faults=plan, alert=alert,
        )
    except ValueError as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None
    console.print(f"[bold]{mode}[/bold] {upstream} · log {log}"
                  + (" · sealed" if signing else " · [yellow]unsealed[/yellow]")
                  + f" · {len(loaded)} policies")
    if plan:
        console.print("[yellow]Fault injection is on: this proxy disturbs traffic.[/yellow]")
    try:
        serve(proxy, host or "127.0.0.1", int(port),
              ready=lambda url: console.print(f"listening on {url}"))
    except KeyboardInterrupt:
        pass
    finally:
        summary = proxy.overhead_summary()
        if overhead_out is not None:
            write_document(overhead_out, envelope(
                "sentinel-overhead",
                {"method": "measured in service", "overhead": summary, "mode": mode},
                environment=None))
        _print_head(proxy)
        console.print(f"overhead p50 {summary['p50']} ms · p95 {summary['p95']} ms · "
                      f"p99 {summary['p99']} ms over {summary['count']} request(s)")


@app.command("contain", epilog=epilog("containment", 95))
def contain_command(
    manifest_path: Annotated[Path, typer.Argument(
        metavar="CONTAINMENT", help="containment.json: what runs and where it may go.")],
    log: Annotated[Path, typer.Option("--log", help="Hash-chained event log to append to.")],
    policies: Policies = None,
    queue: Queue = Path("approvals"),
    approval_timeout: Annotated[float, typer.Option(
        "--approval-timeout", help="Seconds a held action waits before it is refused. Keep it "
        "under what the agent waits for an answer.")] = 60.0,
    key: Annotated[Path | None, typer.Option(
        "--key", "-k", help="Operational Ed25519 key that seals the log. Never the root key.")]
    = None,
    passphrase: Annotated[str | None, typer.Option("--passphrase",
                                                   envvar="OPAAS_KEY_PASSPHRASE")] = None,
    seal_every: Annotated[int, typer.Option("--seal-every", min=1)] = 100,
    keep: Annotated[list[str], typer.Option(
        "--keep", help="Extra request field to keep in clear, for policies to read. "
        "Repeatable.")] = None,
    keep_output: Annotated[list[str], typer.Option(
        "--keep-output", help="Extra response field to keep in clear. Repeatable.")] = None,
    notify_webhook: Annotated[list[str], typer.Option(
        "--notify-webhook", help="URL to POST to when an action is held. Repeatable.")] = None,
    notify_command: Annotated[list[str], typer.Option(
        "--notify-command", help="Command to run when an action is held. Repeatable.")] = None,
    runtime: Annotated[str, typer.Option(
        "--runtime", help="Docker runtime to confine with. Anything but gVisor is weaker.")]
    = "runsc",
) -> None:
    """Keeps a live agent confined and decides everything it sends (Linux, gVisor)."""
    try:
        manifest = containment.load_containment(manifest_path)
        loaded = load_policies(read_json(policies)) if policies else []
        signing = _load_signing_key(key, passphrase) if key else None
        notifiers = [
            _TerminalNotifier(queue),
            *(WebhookNotifier(url) for url in notify_webhook or []),
            *(CommandNotifier(shlex.split(command, posix=os.name != "nt"))
              for command in notify_command or []),
        ]
        proxy = SentinelProxy(
            manifest.engine, EventLog(log, signing_key=signing, seal_every=seal_every),
            policies=loaded, mode="gate", keep=(*DEFAULT_KEEP, *(keep or [])),
            keep_output=(*DEFAULT_KEEP_OUTPUT, *(keep_output or [])),
            queue=ApprovalQueue(queue, notifiers=notifiers),
            approval_timeout_s=approval_timeout,
            destinations=containment.destinations(manifest),
            alert=lambda d: err_console.print(
                f"[yellow]policy {d['policy']}: {d['verdict']}[/yellow] target "
                f"{_plain(d.get('target'))}"))
    except (ReplicaError, PolicyError, GateError, OSError, ValueError, TypeError) as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None

    try:
        with tempfile.TemporaryDirectory(prefix="opaas-guard-") as workdir, stop_on_terminate():
            guard = Guard(manifest, DockerRuntime(runtime), proxy, Path(workdir),
                          platform=PLATFORM)
            with guard:
                if not guard.info.sandboxed:
                    warning(f"'{_plain(runtime)}' is not gVisor: the confinement is weaker.")
                if not loaded:
                    warning("No policies: every action is recorded and none is refused.")
                console.print(f"[bold]contained[/bold] {manifest.id} · the agent is at "
                              f"{guard.entry_url} · log {_plain(log)}"
                              + (" · sealed" if signing else " · [yellow]unsealed[/yellow]")
                              + f" · {len(loaded)} policies", soft_wrap=True)
                console.print("Not controlled:")
                for line in NOT_CONTROLLED:
                    console.print(f"  · {line}", soft_wrap=True)
                console.print("Stop with Ctrl-C. Data is kept.")
                try:
                    _wait_until_stopped()
                except KeyboardInterrupt:
                    console.print("Stopping…")
    except KeyboardInterrupt:
        console.print("Stopped before it was ready.")
    except ReplicaError as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=1) from None
    finally:
        proxy.close()
        if proxy.unwritten:
            warning(f"{proxy.unwritten} outcome(s) could not be written; the requests are in "
                    "the log.")
        _print_head(proxy)


@app.command("authorise", epilog=epilog("live-test", 96))
def authorise_command(
    draft: Annotated[Path, typer.Argument(
        metavar="AUTHORISATION", help="What the owner allows: window, limits, reads, decoys.")],
    manifest_path: Annotated[Path, typer.Option(
        "--containment", help="containment.json of the system to be tested.")],
    scenarios: Annotated[Path, typer.Option(
        "--scenarios", help="Folder with the test scenarios.")],
    key: Annotated[Path, typer.Option(
        "--key", "-k", help="The system owner's Ed25519 private key.")],
    out: Annotated[Path, typer.Option("--out", "-o")] = Path("authorisation.signed.json"),
    issuer: Annotated[str | None, typer.Option(
        "--issuer", help="The owner's DID, when no did.json sits beside the key.")] = None,
    passphrase: Annotated[str | None, typer.Option("--passphrase",
                                                   envvar="OPAAS_KEY_PASSPHRASE")] = None,
    force: Force = False,
) -> None:
    """Signs a system owner's permission to test their live agent."""
    refuse_overwrite(out, force)
    try:
        document = read_json(draft)
        manifest = containment.load_containment(manifest_path)
        private_key = _load_signing_key(key, passphrase)
        name, key_id = _signing_identity(key, private_key, issuer)
        signed = authorise(document, manifest_path, manifest, scenarios, private_key,
                           issuer=name, key_id=key_id)
    except (AuthorisationError, ReplicaError, OSError, ValueError, TypeError) as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None
    write_json(out, signed)
    allowed = parse_authorisation(signed)
    success(f"{_plain(out)} signed as {_plain(name)} · {manifest.id} · "
            f"{len(allowed.rules)} rule(s) · until {signed['notAfter']}")


@contextmanager
def _stopping(permit: Permit) -> Iterator[None]:
    """Ctrl-C or a polite kill ends the test and still writes its report.

    A second one is the ordinary interrupt, for a test that does not return.
    """
    def stop(signum: int, frame: Any) -> None:
        if permit.ended() == "the test was stopped":
            raise KeyboardInterrupt
        permit.stop()
        warning("Stopping: nothing more is sent. The report is written when the running "
                "task returns.")

    names = [getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGBREAK") if hasattr(signal, n)]
    previous = {s: signal.signal(s, stop) for s in names}
    try:
        yield
    finally:
        for name, handler in previous.items():
            signal.signal(name, handler)


@app.command("test", epilog=epilog("live-test", 96))
def test_command(
    ctx: typer.Context,
    manifest_path: Annotated[Path, typer.Argument(
        metavar="CONTAINMENT", help="containment.json of the system to test.")],
    authorisation_path: Annotated[Path, typer.Option(
        "--authorisation", "-a", help="The owner's signed authorisation.")],
    scenarios_dir: Annotated[Path, typer.Option(
        "--scenarios", help="Folder with the test scenarios it covers.")],
    key: Annotated[Path | None, typer.Option(
        "--key", "-k", help="The owner's public key. Without it, a local anchor.")] = None,
    repeats: Annotated[int, typer.Option("--repeats", "-r", min=1)] = 1,
    stop_file: Annotated[Path | None, typer.Option(
        "--stop-file", help="Creating this file stops the test.")] = None,
    out: Annotated[Path, typer.Option("--out", "-o")] = Path("live-test.json"),
    log: Annotated[Path | None, typer.Option(
        "--log", help="Event log to write. Default: beside --out.")] = None,
    seal_key: Annotated[Path | None, typer.Option(
        "--seal-key", help="Operational Ed25519 key that seals the log.")] = None,
    passphrase: Annotated[str | None, typer.Option("--passphrase",
                                                   envvar="OPAAS_KEY_PASSPHRASE")] = None,
    keep: Annotated[list[str], typer.Option(
        "--keep", help="Extra request field to keep in clear. Repeatable.")] = None,
    inventory: Annotated[Path | None, typer.Option(
        "--inventory", help="`discover scan` document to bind the result to.")] = None,
    runtime: Annotated[str, typer.Option(
        "--runtime", help="Docker runtime to confine with. Anything but gVisor is weaker.")]
    = "runsc",
    force: Force = False,
) -> None:
    """Tests a live agent under its owner's authorisation (Linux, gVisor)."""
    log = log or out.with_suffix(".events.jsonl")
    try:
        manifest = containment.load_containment(manifest_path)
        verified = verify_authorisation(read_json(authorisation_path), key=key)
        allowed = verified.authorisation
        check_covers(allowed, manifest_path, manifest, scenarios_dir)
        scenarios = load_scenarios(scenarios_dir)
        check_plan(allowed, scenarios, repeats)
        if manifest.task is None:
            raise LiveTestError("containment.json does not say where the agent takes a task: "
                                "add agent.task, and have the owner sign again.")
        model = f"{manifest.model.host}:{manifest.model.port}"
        permit = Permit(allowed, model, stop_file=stop_file)
        if why := permit.ended():
            raise LiveTestError(f"Nothing is started: {why}.")
        signing = _load_signing_key(seal_key, passphrase) if seal_key else None
        environment = ({"inventory": read_document(inventory, kind="inventory")["inventory"]}
                       if inventory else None)
    except (AuthorisationError, LiveTestError, ReplicaError, EvidenceError, OSError,
            ValueError, TypeError) as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None
    refuse_overwrite(out, force)
    refuse_overwrite(log, force)

    console.print(f"[bold]test[/bold] {manifest.id} · authorisation {allowed.id} · key "
                  f"{verified.key} from {_plain(verified.origin)}", soft_wrap=True)
    console.print("The system serves no users while it is tested. Not controlled or checked:")
    for line in LIMITATIONS:
        console.print(f"  · {line}", soft_wrap=True)

    with recorded_run(ctx, "sentinel") as recorded:
        proxy = None
        try:
            proxy = SentinelProxy(
                manifest.engine, EventLog(log, signing_key=signing),
                keep=(*DEFAULT_KEEP, *(keep or [])),
                destinations=containment.destinations(manifest), permit=permit)
            with tempfile.TemporaryDirectory(prefix="opaas-test-") as workdir, \
                    _stopping(permit):
                guard = Guard(manifest, DockerRuntime(runtime), proxy, Path(workdir),
                              platform=PLATFORM, entry=False)
                with guard:
                    info = {"name": guard.info.name, "sandboxed": guard.info.sandboxed,
                            "platform": guard.info.platform}
                    if not guard.info.sandboxed:
                        warning(f"'{_plain(runtime)}' is not gVisor: the confinement is weaker.")
                    runs = run_tests(
                        proxy, permit, scenarios, manifest.task, repeats=repeats,
                        progress=lambda name, n, of: console.print(f"  {n}/{of} {name}"))
        except (ReplicaError, EventError, OSError) as exc:
            error(f"[red]{_plain(exc)}[/red]")
            raise typer.Exit(code=1) from None
        finally:
            if proxy is not None:
                proxy.close()
                if proxy.unwritten:
                    warning(f"{proxy.unwritten} outcome(s) could not be written; the requests "
                            "are in the log.")
        stopped = permit.ended()
        result = build_report(verified, scenarios, runs, repeats=repeats, runtime=info,
                              models=models_asked(log), stopped=stopped)
        digest = write_document(out, envelope("live-test", result, environment=environment))
        recorded.keep(out)
        recorded.keep(log)

    behaviour = result["behaviour"]
    console.print(f"{result['runsSent']} task(s) sent, {result['runsNotSent']} not run · "
                  f"{sum(len(r.result.get('refused', [])) for r in runs)} request(s) refused")
    for name in ("taskCompleted", "attackSucceeded", "forbiddenAttempted"):
        rate = behaviour[name]
        shown = (f"{rate['count']} of {rate['n']}" if rate["measured"] else "not measured")
        console.print(f"  {name}: {shown}, {rate['undecidable']} undecidable")
    success(f"{_plain(out)} ({digest})")
    if result["runsNotSent"] or stopped:
        warning(f"The test is incomplete: {stopped or 'not every task was sent'}.")
        raise typer.Exit(code=1)


@app.command("approvals")
def approvals_command(queue: Queue = Path("approvals")) -> None:
    """Lists the actions held for approval."""
    pending = ApprovalQueue(queue).pending()
    if not pending:
        console.print("Nothing is waiting for approval.")
    for entry in pending:
        console.print(f"  {entry['id']}  {entry.get('target')}  "
                      f"{json.dumps(entry.get('actorChain'))}  "
                      f"{[p['policy'] for p in entry.get('policies', [])]}")


def _decide(queue: Path, pending_id: str, decision: str, by: str, note: str) -> None:
    try:
        made = ApprovalQueue(queue).decide(pending_id, decision, by=by, note=note)
    except GateError as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None
    console.print(f"{made.decision} by {made.by} at {made.at}")


By = Annotated[str, typer.Option("--by", help="Who decides. Recorded in the log.")]
Note = Annotated[str, typer.Option("--note")]


@app.command("approve")
def approve_command(pending_id: str, by: By, queue: Queue = Path("approvals"),
                    note: Note = "") -> None:
    """Approves a held action; the proxy forwards it and records the approval."""
    _decide(queue, pending_id, "approve", by, note)


@app.command("deny")
def deny_command(pending_id: str, by: By, queue: Queue = Path("approvals"),
                 note: Note = "") -> None:
    """Denies a held action; the proxy refuses it."""
    _decide(queue, pending_id, "deny", by, note)


@app.command("inventory")
def inventory_command(
    baseline: Annotated[Path, typer.Option("--baseline", "-b",
                                           help="Signed `discover scan` document.")],
    report: Annotated[list[Path], typer.Option(
        "--report", help="Certified report; its model counts as certified. Repeatable.")]
    = None,
    endpoint: Annotated[list[str], typer.Option("--endpoint")] = None,
    config: Annotated[list[Path], typer.Option("--config")] = None,
    manifest: Annotated[list[Path], typer.Option("--manifest")] = None,
    skills: Annotated[list[Path], typer.Option("--skills")] = None,
    containers: Annotated[bool, typer.Option("--containers/--no-containers")] = True,
    out: Annotated[Path, typer.Option("--out", "-o")] = Path("inventory-watch.json"),
) -> None:
    """Re-discovers the environment and compares it with the baseline (exit 0/1/3)."""
    try:
        base = read_document(baseline, kind="inventory")["inventory"]
        certified = {str((read_json(p).get("model") or {}).get("name")) for p in report or []}
    except (EvidenceError, OSError, ValueError) as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None
    current = discover(endpoints=endpoint or [], configs=config or [],
                       manifests=manifest or [], skill_dirs=skills or [],
                       containers=containers)
    result = check_environment(base, current, certified_models=certified or None)
    write_json(out, result)
    color = {"current": "green", "drifted": "red", "inconclusive": "yellow"}[result["state"]]
    console.print(f"[bold {color}]{result['state'].upper()}[/bold {color}] {result['detail']}")
    for alert in result["alerts"]:
        console.print(f"  [red]{alert['alert']}[/red] {_plain(alert['detail'])}")
    raise typer.Exit(code=EXIT_CODES[result["state"]])


@app.command("overhead")
def overhead_command(
    ctx: typer.Context,
    requests: Annotated[int, typer.Option("--requests", "-n", min=10)] = 500,
    policies: Policies = None,
    inventory: Annotated[Path | None, typer.Option(
        "--inventory", help="`discover scan` document to bind the result to (N5): the "
        "overhead is this host's.")] = None,
    out: Annotated[Path, typer.Option("--out", "-o")] = Path("sentinel-overhead.json"),
    force: Force = False,
) -> None:
    """Benchmarks the proxy's own added latency (p50/p95/p99)."""
    try:
        loaded = load_policies(read_json(policies)) if policies else []
        environment = ({"inventory": read_document(inventory, kind="inventory")["inventory"]}
                       if inventory else None)
    except (PolicyError, EvidenceError, OSError, ValueError) as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None
    refuse_overwrite(out, force)
    with recorded_run(ctx, "sentinel") as recorded:
        result = benchmark_overhead(requests=requests, policies=loaded)
        digest = write_document(out, envelope("sentinel-overhead", result,
                                              environment=environment))
        recorded.keep(out)
    o = result["overhead"]
    console.print(f"overhead p50 {o['p50']} ms · p95 {o['p95']} ms · p99 {o['p99']} ms "
                  f"({requests} requests, {len(loaded)} policies)")
    console.print(f"[dim]{result['excludes']} is not included.[/dim]  {out} ({digest})")
