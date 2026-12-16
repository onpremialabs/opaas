"""`containment.json`: a live agent kept where its only way out is a gateway.

The confinement is the replica's (D94): a sandboxed runtime, networks with no way
out, every declared name resolving to the gateway and an allowlist of service
settings. What differs is that nothing here is a test. There are no scenarios,
seeds or probes, a destination may be a real address outside, and data the agent
keeps must survive.

It is a manifest of its own rather than a replica's with everything optional: a
key left out of one of those would turn a test into a live system.

**Writable only where declared.** A host folder is mounted read-only. A named
volume must be listed under `data`, and is declared external to Compose, so that
removing the containment does not remove it.
"""

from __future__ import annotations

import ipaddress
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from opaas.replica import ReplicaError, compose
from opaas.replica.manifest import Route, _name, _object, _paths, _port

FORMAT = 1
#: A replica's subnets and bridge are others, so both can be up at once.
BASE_SUBNET = ipaddress.ip_network("10.214.0.0/16")
BRIDGE = "opaas-guard"
#: Where the gateway takes requests from the host, on its address the agent cannot reach.
ENTRY_PORT = 8900
#: Ports from ENTRY_PORT up to here are the gateway's way back in, one per place inside.
INWARD_PORTS = range(ENTRY_PORT, ENTRY_PORT + 100)
#: Where OPAAS on the host decides, on the address the engine's network has there.
DECIDER_PORT = 11500

_TOP_LEVEL = frozenset({"format", "id", "compose", "agent", "entry", "model", "routes", "data"})
_OPTIONAL = frozenset({"data"})


@dataclass(frozen=True, slots=True)
class ContainmentManifest:
    id: str
    #: The folder `containment.json` is in: relative paths are relative to it.
    base: Path
    compose: Path
    agent_service: str
    #: The port the agent listens on, inside.
    agent_port: int
    #: The loopback port of the host the agent is reached at.
    entry: int
    model: Route
    #: The engine's own address, which only OPAAS on the host uses.
    engine: str
    routes: tuple[Route, ...]
    #: The named volumes that are written to and kept.
    data: tuple[str, ...] = ()
    #: The path the agent takes a task on, which `sentinel test` posts to.
    task: str | None = None


def volume_name(manifest: ContainmentManifest, volume: str) -> str:
    """What Docker calls a data volume: the same every time, so the data is found again."""
    return f"opaas-{manifest.id}-{volume}"


def _outside(value: Any, where: str) -> str:
    """An address outside the containment: a scheme, a host and at most a port."""
    url = urlsplit(str(value))
    try:
        _ = url.port  # read for the error it raises
    except ValueError:
        raise ReplicaError(f"{where} has a port that is not a number.") from None
    if (url.scheme not in ("http", "https") or not url.hostname or url.username
            or url.password or url.path or url.query or url.fragment):
        raise ReplicaError(f"{where} must be http://host[:port] or https://host[:port], with no "
                           "path and no credentials. The paths allowed go in 'paths'.")
    return str(value)


def _route(raw: Any, where: str) -> tuple[Route, bool]:
    """A route and whether it stays inside: a `service`, or a `host` with an `upstream`."""
    if isinstance(raw, dict) and "service" in raw:
        entry = _object(raw, where, ("service", "port", "paths"))
        name = _name(entry["service"], f"{where}.service")
        port = _port(entry["port"], f"{where}.port")
        return Route(name, port, _paths(entry["paths"], f"{where}.paths"),
                     f"http://{name}:{port}"), True
    entry = _object(raw, where, ("host", "port", "upstream", "paths"))
    return Route(_name(entry["host"], f"{where}.host"), _port(entry["port"], f"{where}.port"),
                 _paths(entry["paths"], f"{where}.paths"),
                 _outside(entry["upstream"], f"{where}.upstream")), False


def parse_containment(document: Any, base: Path) -> ContainmentManifest:
    """Validates a `containment.json` document found in `base`."""
    if not isinstance(document, dict):
        raise ReplicaError("A containment manifest is a JSON object.")
    if unknown := sorted(set(document) - _TOP_LEVEL):
        raise ReplicaError(f"Unknown key(s) {', '.join(unknown)}. A containment manifest takes: "
                           f"{', '.join(sorted(_TOP_LEVEL))}.")
    if missing := sorted(_TOP_LEVEL - _OPTIONAL - set(document)):
        raise ReplicaError(f"A containment manifest needs {', '.join(missing)}.")
    if document["format"] != FORMAT:
        raise ReplicaError(f"'format' must be {FORMAT}, got {document['format']!r}.")

    agent = document["agent"]
    task = None
    if isinstance(agent, dict) and "task" in agent:
        agent = dict(agent)
        task = agent.pop("task")
        if not (isinstance(task, str) and task.startswith("/") and "?" not in task):
            raise ReplicaError("agent.task must be the path the agent takes a task on, "
                               "such as \"/task\".")
    agent = _object(agent, "'agent'", ("service", "port"))
    service = _name(agent["service"], "agent.service")
    model = _object(document["model"], "'model'", ("host", "upstream", "paths"))
    engine = urlsplit(str(model["upstream"]))
    if engine.scheme != "http" or not engine.hostname or engine.port is None or engine.path:
        raise ReplicaError("model.upstream must be the running engine as http://host:port.")
    model_route = Route(_name(model["host"], "model.host"), engine.port,
                        _paths(model["paths"], "model.paths"), str(model["upstream"]))

    if not isinstance(document["routes"], list):
        raise ReplicaError("'routes' must be a list, empty when the agent only asks its model.")
    routes = [_route(raw, f"routes[{i}]") for i, raw in enumerate(document["routes"])]
    every = [model_route, *[r for r, _ in routes]]
    if len({(r.host, r.port) for r in every}) != len(every):
        raise ReplicaError("Two routes share a host and port.")
    if service in {r.host for r in every}:
        raise ReplicaError(f"'{service}' is the agent: it cannot also be a destination.")
    if any(r.port in INWARD_PORTS for r in every):
        raise ReplicaError(f"Ports {INWARD_PORTS.start} to {INWARD_PORTS.stop - 1} are where the "
                           "gateway takes your requests: declare the destination on another.")

    data = document.get("data", [])
    if not isinstance(data, list) or len(set(map(str, data))) != len(data):
        raise ReplicaError("'data' lists the named volumes to keep, each once.")
    compose_file = base / str(document["compose"])
    if not compose_file.is_file():
        raise ReplicaError(f"{document['compose']} does not exist beside the manifest.")
    manifest = ContainmentManifest(
        id=_name(document["id"], "'id'"), base=base.resolve(), compose=compose_file,
        agent_service=service, agent_port=_port(agent["port"], "agent.port"),
        entry=_port(document["entry"], "'entry'"), model=model_route,
        engine=str(model["upstream"]), routes=tuple(r for r, _ in routes),
        data=tuple(_name(v, "A data volume") for v in data), task=task)
    _check_names(manifest, compose.load_services(compose_file),
                 inside=[r.host for r, stays in routes if stays])
    return manifest


def _check_names(manifest: ContainmentManifest, services: dict[str, Any],
                 *, inside: list[str]) -> None:
    """Inside names are services of the compose file; outside names are not."""
    if unknown := sorted({manifest.agent_service, *inside} - set(services)):
        raise ReplicaError(f"The manifest names {', '.join(unknown)}, which "
                           f"{manifest.compose.name} does not declare.")
    outside = {r.host for r in manifest.routes if r.host not in inside}
    if clash := sorted((outside | {manifest.model.host}) & set(services)):
        raise ReplicaError(f"'{clash[0]}' is a service of {manifest.compose.name}, so it cannot "
                           "also name an address outside the containment.")


def load_containment(path: Path) -> ContainmentManifest:
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ReplicaError(f"{path} could not be read as JSON: {exc}") from None
    return parse_containment(document, path.resolve().parent)


def _mounts(manifest: ContainmentManifest, name: str, service: dict[str, Any],
            used: set[str]) -> list[str]:
    lines = []
    for entry in service.get("volumes") or []:
        source, target, is_folder = compose.resolve_volume(manifest.compose, name, entry)
        if is_folder:
            lines.append(f"{source}:{target}:ro")
            continue
        if source not in manifest.data:
            raise ReplicaError(
                f"Service '{name}' writes to the volume '{source}', which 'data' does not list: "
                "it would be lost with the containment. List it, or mount it from a folder, "
                "read-only.")
        used.add(source)
        lines.append(f"{source}:{target}:ro" if entry.endswith(":ro") else f"{source}:{target}")
    return lines


def build(manifest: ContainmentManifest, *, runtime: str, gateway_dir: Path) -> dict[str, Any]:
    """The compose document to run. `gateway_dir` holds gateway.py and what it reads."""
    services = compose.load_services(manifest.compose)

    def at(network: str, host: int) -> str:
        return compose.address(network, host, BASE_SUBNET)

    others = sorted(name for name in services if name != manifest.agent_service)
    inside = {name: at("services", 20 + i) for i, name in enumerate(others)}
    #: Every destination's name resolves, for the agent, to the gateway.
    agent_hosts = sorted({r.host for r in (manifest.model, *manifest.routes)})
    used: set[str] = set()

    built: dict[str, Any] = {}
    for name, service in services.items():
        entry = {k: v for k, v in service.items() if k != "volumes"}
        if lines := _mounts(manifest, name, service, used):
            entry["volumes"] = lines
        entry["runtime"] = runtime
        if name == manifest.agent_service:
            entry["networks"] = {"agent": {"ipv4_address": at("agent", 20)}}
            entry["extra_hosts"] = [f"{host}:{at('agent', 10)}" for host in agent_hosts]
        else:
            entry["networks"] = {"services": {"ipv4_address": inside[name]}}
            entry["extra_hosts"] = [f"{n}:{ip}" for n, ip in inside.items() if n != name]
        built[name] = entry

    if unused := sorted(set(manifest.data) - used):
        raise ReplicaError(f"'data' lists {', '.join(unused)}, which no service mounts.")

    built[compose.GATEWAY] = {
        "image": compose.GATEWAY_IMAGE,
        "runtime": runtime,
        "command": ["python", f"{compose.GATEWAY_DIR}/gateway.py", "serve",
                    f"{compose.GATEWAY_DIR}/routes.json"],
        "environment": {"PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        "volumes": [f"{gateway_dir.resolve()}:{compose.GATEWAY_DIR}:ro"],
        "networks": {"agent": {"ipv4_address": at("agent", 10)},
                     "services": {"ipv4_address": at("services", 10)},
                     "engine": {"ipv4_address": at("engine", 10)}},
        "extra_hosts": [f"{n}:{ip}" for n, ip in inside.items()]
        + [f"{manifest.agent_service}:{at('agent', 20)}"],
    }

    document: dict[str, Any] = {"services": built,
                                "networks": compose.networks(BASE_SUBNET, BRIDGE)}
    if used:
        # External to Compose: `down -v` removes what Compose made, and these it did not.
        document["volumes"] = {v: {"external": True, "name": volume_name(manifest, v)}
                               for v in sorted(used)}
    return document


def _destination(route: Route) -> str:
    return f"{route.host}:{route.port}"


def gateway_config(manifest: ContainmentManifest) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """What the gateway reads: its routes, and `inwards.json`.

    Every route leads to the one decider on the host, which the gateway tells
    which destination was asked for.
    """
    decider = f"http://{compose.address('engine', 1, BASE_SUBNET)}:{DECIDER_PORT}"
    routes = [{"host": r.host, "port": r.port, "paths": list(r.paths), "upstream": decider,
               "destination": _destination(r)} for r in (manifest.model, *manifest.routes)]
    routes[0]["model"] = True
    inwards = {"agent": compose.address("agent", 20, BASE_SUBNET), "report": decider,
               "bind": compose.address("engine", 10, BASE_SUBNET),
               "listen": {str(port): upstream for port, upstream in _inward(manifest).values()}}
    return routes, inwards


def _inward(manifest: ContainmentManifest) -> dict[str, tuple[int, str]]:
    """Each place inside: the gateway's port that leads to it, and where that is."""
    found = {"entry": (ENTRY_PORT, f"http://{manifest.agent_service}:{manifest.agent_port}")}
    for route in manifest.routes:
        if route.upstream == f"http://{_destination(route)}":
            found[_destination(route)] = (ENTRY_PORT + len(found), route.upstream)
    return found


def destinations(manifest: ContainmentManifest) -> dict[str, str]:
    """Where the decider sends each destination, the way in to the agent included.

    A service of the containment is reached back through the gateway: the host has
    no address on the services' network.
    """
    gateway = compose.address("engine", 10, BASE_SUBNET)
    found = {_destination(r): r.upstream for r in manifest.routes}
    found[_destination(manifest.model)] = manifest.engine
    for name, (port, _) in _inward(manifest).items():
        found[name] = f"http://{gateway}:{port}"
    return found


__all__ = ["BASE_SUBNET", "BRIDGE", "DECIDER_PORT", "ENTRY_PORT", "FORMAT", "INWARD_PORTS",
           "ContainmentManifest", "build", "destinations", "gateway_config", "load_containment",
           "parse_containment", "volume_name"]
