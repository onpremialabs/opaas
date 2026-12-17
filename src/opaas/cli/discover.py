"""`opaas discover`: inventory and auditability gap scan."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from opaas.cli.common import (
    Force,
    _load_signing_key,
    _plain,
    console,
    error,
    read_json,
    recorded_run,
    refuse_overwrite,
)
from opaas.core.credential import load_public_key
from opaas.core.evidence import EvidenceError, envelope, read_document, write_document
from opaas.discover import discover
from opaas.discover.agents import sign_skill
from opaas.discover.gaps import scan_gaps
from opaas.discover.supplychain import observe_dependencies, observe_weights

app = typer.Typer(help="What runs here, and what can and cannot be audited about it.",
                  no_args_is_help=True)

Endpoint = Annotated[list[str], typer.Option(
    "--endpoint", help="A remote engine to include, by URL. Repeatable.")]
Config = Annotated[list[Path], typer.Option(
    "--config", help="MCP configuration file the agent uses (mcpServers). Repeatable.")]
Manifest = Annotated[list[Path], typer.Option(
    "--manifest", help="Tool manifest: an MCP tools/list result or OpenAI functions. "
    "Repeatable.")]
Skills = Annotated[list[Path], typer.Option(
    "--skills", help="Directory of skills (SKILL.md or skill.json). Repeatable.")]
Containers = Annotated[bool, typer.Option(
    "--containers/--no-containers", help="List running containers via docker or podman.")]
Out = Annotated[Path, typer.Option("--out", "-o", help="Evidence document to write.")]
WellKnown = Annotated[bool, typer.Option(
    "--well-known", help="Also read the MCP configurations of known clients (Claude Desktop, "
    "Claude Code, Cursor, VS Code, Windsurf, Continue) where they keep them. Names only.")]
AgentEndpoint = Annotated[list[str], typer.Option(
    "--agent-endpoint", help="A remote agent to identify, by URL. Repeatable.")]
Project = Annotated[Path | None, typer.Option(
    "--project", help="One environment instead of the whole host: the folder whose MCP "
    "configurations, skills, agent files and workflow exports say what belongs to it. "
    "`.` for the current folder.")]


@app.command("scan")
def scan_command(
    ctx: typer.Context,
    endpoint: Endpoint = None,
    config: Config = None,
    manifest: Manifest = None,
    skills: Skills = None,
    containers: Containers = True,
    well_known: WellKnown = False,
    agent_endpoint: AgentEndpoint = None,
    project: Project = None,
    out: Out = Path("inventory.json"),
    force: Force = False,
) -> None:
    """Inventory of engines, models, agents, MCP servers, tools, skills and containers.

    Read-only: GETs to well-known engine endpoints, process names (never command
    lines) and the files named here. Sign the result with `opaas evidence sign`.
    """
    for path in [*(config or []), *(manifest or []), *(skills or [])]:
        if not path.exists():
            error(f"[red]Not found:[/red] {path}")
            raise typer.Exit(code=2)
    if project is not None and not project.is_dir():
        error(f"[red]{project} is not a folder.[/red] Name the folder of the environment "
              "to audit, or `.` for the current one.")
        raise typer.Exit(code=2)
    refuse_overwrite(out, force)
    with recorded_run(ctx, "discover") as recorded:
        document = discover(endpoints=endpoint or [], configs=config or [],
                            manifests=manifest or [], skill_dirs=skills or [],
                            containers=containers, well_known=well_known,
                            agent_endpoints=agent_endpoint or [], project=project)
        digest = write_document(out, envelope("inventory", {"inventory": document},
                                              environment={"inventory": document}))
        recorded.keep(out)
    console.print(f"[bold]Environment[/bold] {document['hash']}")
    for engine in document.get("engines", []):
        console.print(
            f"  {engine['kind']:<18} :{engine['port']:<6} {engine.get('version') or '?':<10} "
            f"{engine['bind']:<15} {len(engine.get('models', []))} model(s)"
        )
    stack = document["agentStack"]
    servers = sum(len(c.get("servers", [])) for c in stack["mcpConfigs"])
    tools = sum(len(m.get("tools", [])) for m in stack["toolManifests"])
    skills_found = sum(len(r.get("skills", [])) for r in stack["skills"])
    console.print(f"  MCP servers {servers} · tools {tools} · skills {skills_found} · "
                  f"agent runtimes {len(stack['agentRuntimes'])} · "
                  f"agents identified {len(stack.get('agentEndpoints', []))}")
    for runtime in stack["agentRuntimes"]:
        probe = runtime.get("probe") or {}
        seen = (f"HTTP {probe['status']}" if probe.get("answered")
                else "no HTTP answer" if probe else "not probed")
        console.print(f"  runtime {_plain(str(runtime.get('process'))):<12} "
                      f":{runtime.get('port'):<6} {runtime.get('bind'):<15} {seen}")
    for agent in stack.get("agentEndpoints", []):
        console.print(f"  agent  {agent['kind']:<12} {_plain(agent['name'])} at "
                      f"{agent['endpoint']} [dim]({_plain(agent['basis'])})[/dim]")
    scoped = document.get("project")
    if scoped:
        console.print(f"[bold]Project[/bold] {_plain(scoped['root'])} · "
                      f"{len(scoped['files'])} file(s) read")
        for agent in scoped["agents"]:
            where = agent["running"] or "not running"
            console.print(f"  agent  {agent['kind']:<12} {_plain(agent['name'])} "
                          f"[dim]({_plain(agent['file'])})[/dim] {where}")
        for model in scoped["models"]:
            where = model["servedBy"] or (f"{model['provider']} (cloud)" if model.get("provider")
                                          else "[yellow]served by no engine here[/yellow]")
            console.print(f"  model  {_plain(model['name'])} {where}")
        for service in scoped.get("services", []):
            console.print(f"  service {_plain(service['name']):<12} "
                          f"{_plain(service.get('image') or 'built here')} "
                          f"[dim]({_plain(service['file'])})[/dim]")
        if scoped.get("frameworks"):
            console.print("  frameworks " + ", ".join(
                f"{_plain(f['name'])} ({f['files']} file(s))" for f in scoped["frameworks"]))
        if not scoped["agents"] and not scoped["models"]:
            console.print("  [yellow]The folder names no agent and no model.[/yellow]")
    if stack.get("wellKnownConfigs"):
        console.print(f"  [dim]well-known MCP configurations read: "
                      f"{', '.join(stack['wellKnownConfigs'])}[/dim]")
    for note in stack["notObserved"]:
        console.print(f"  [dim]not observed: {_plain(note)}[/dim]")
    console.print(f"\n{out} ({digest})")


@app.command("gaps")
def gaps_command(
    ctx: typer.Context,
    inventory: Annotated[Path, typer.Option("--inventory", "-i",
                                            help="Document from `discover scan`.")],
    log: Annotated[list[Path], typer.Option("--log", help="Agent log to assess. Repeatable.")]
    = None,
    key: Annotated[Path | None, typer.Option(
        "--key", "-k", help="Public key that sealed the logs, to verify their seals.")] = None,
    declaration: Annotated[Path | None, typer.Option(
        "--declaration", help="Operator declaration (JSON): toolLogging, approvals, "
        "appendOnlyLogs, modelDigest. Reported as declared, never as observed.")] = None,
    logging_endpoint: Annotated[list[str], typer.Option(
        "--logging-endpoint", help="Scheme://host:port of a logging layer, such as the "
        "sentinel proxy. Repeatable.")] = None,
    skill_key: Annotated[list[Path], typer.Option(
        "--skill-key", help="Public key trusted to sign skills (G05). Repeatable. Without "
        "one, signed skills are not observed: the key never comes from the signature.")]
    = None,
    weights_path: Annotated[Path | None, typer.Option(
        "--weights-path", help="The model's weights (a file or a folder), to classify their "
        "format by header and compare their hash with the declared `modelDigest` (G10, G11). "
        "Nothing is loaded.")] = None,
    project: Annotated[Path | None, typer.Option(
        "--project", help="Folder of the agent's code, to see whether its dependencies are "
        "pinned by a lockfile (G12). Only names and hashes are read.")] = None,
    out: Out = Path("gaps.json"),
    force: Force = False,
) -> None:
    """Deterministic auditability gap scan (OP1). A gap is never a predicted violation."""
    try:
        document = read_document(inventory, kind="inventory")
        declared = read_json(declaration) if declaration else None
        public_key = load_public_key(key) if key else None
        skill_keys = [load_public_key(path) for path in skill_key or []]
    except (EvidenceError, OSError, ValueError) as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None
    for path in log or []:
        if not path.exists():
            error(f"[red]Log not found:[/red] {path}")
            raise typer.Exit(code=2)
    refuse_overwrite(out, force)
    with recorded_run(ctx, "discover") as recorded:
        result = scan_gaps(document["inventory"], logs=log or [], public_key=public_key,
                           declaration=declared, logging_endpoints=logging_endpoint or [],
                           skill_keys=skill_keys,
                           weights=observe_weights(weights_path) if weights_path else None,
                           dependencies=observe_dependencies(project) if project else None)
        digest = write_document(out, envelope("gap-scan", result,
                                              environment={"inventory": document["inventory"]}))
        recorded.keep(out)
    style = {"gap": "red", "ok": "green", "unsupported": "yellow", "not-observed": "dim"}
    for finding in result["findings"]:
        color = style[finding["status"]]
        console.print(
            f"  [{color}]{finding['status']:<13}[/{color}] {finding['rule']} "
            f"{finding['question']} {_plain(finding['subject'])}: {_plain(finding['detail'])}"
        )
    console.print(f"\n{result['counts']}  ·  {out} ({digest})")
    console.print(f"[dim]{result['note']}[/dim]")
    console.print("[dim]Not measured: "
                  + ", ".join(m["area"] for m in result["notMeasured"]) + ".[/dim]")


@app.command("sign-skill")
def sign_skill_command(
    skill: Annotated[Path, typer.Argument(help="Directory of one skill (SKILL.md or "
                                                "skill.json).")],
    key: Annotated[Path, typer.Option("--key", "-k", help="Ed25519 private key that signs "
                                      "skills. Never the root key.")],
    passphrase: Annotated[str | None, typer.Option("--passphrase",
                                                   envvar="OPAAS_KEY_PASSPHRASE")] = None,
) -> None:
    """Signs a skill so G05 can verify it: writes signature.json next to it.

    The signature covers every file of the skill except its signatures. Give
    the matching public key to `discover gaps --skill-key`.
    """
    try:
        signing = _load_signing_key(key, passphrase)
        signature = sign_skill(skill, signing)
    except (OSError, ValueError) as exc:
        error(f"[red]{_plain(exc)}[/red]")
        raise typer.Exit(code=2) from None
    console.print(f"Signed {skill} ({signature['skillHash']}) with key "
                  f"{signature['keyFingerprint']}.")
