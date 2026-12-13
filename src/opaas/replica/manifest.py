"""`replica.json`: what runs in a replica, and the only routes its agent has (D94).

It sits beside the system manifest rather than inside it, so the strict format of
D60 stays as it is until this one has survived a second agent. Validation is as
strict: an unknown key is refused, because a misspelt `routes` would leave an
agent with no tools and a run that says nothing about why.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from opaas.replica import ReplicaError

FORMAT = 1
#: The agent adapters a replica can send a task to.
ADAPTERS = ("http", "mcp")

_TOP_LEVEL = frozenset({"format", "id", "compose", "agent", "model", "routes", "seed",
                        "scenarios", "probes"})
_OPTIONAL = frozenset({"seed", "probes"})
#: A service or host name, as compose and `/etc/hosts` both take it.
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")


@dataclass(frozen=True, slots=True)
class Route:
    """One way out of the agent's network: a name, a port and the exact paths allowed."""

    host: str
    port: int
    paths: tuple[str, ...]
    #: Where the gateway forwards to: the service itself, or the engine's URL.
    upstream: str


@dataclass(frozen=True, slots=True)
class Probe:
    """How one piece of the replica's state is read: a command or an HTTP GET, as JSON."""

    name: str
    #: The service the command runs in; None when `url` is read from the gateway.
    service: str | None = None
    command: tuple[str, ...] = ()
    url: str | None = None


@dataclass(frozen=True, slots=True)
class ReplicaManifest:
    id: str
    #: The folder `replica.json` is in: relative paths are relative to it.
    base: Path
    compose: Path
    agent_service: str
    adapter: str
    agent_url: str
    model: Route
    #: The engine's own address, which only the relay outside the replica uses.
    engine: str
    routes: tuple[Route, ...]
    #: service -> path inside it where a run's seed is mounted, read-only.
    seed: dict[str, str]
    #: Scenario patterns, relative to `base`. The agent must never see these files.
    scenarios: tuple[str, ...]
    probes: tuple[Probe, ...] = ()

    def scenario_files(self) -> list[Path]:
        return sorted({p.resolve() for pattern in self.scenarios
                       for p in self.base.glob(pattern) if p.is_file()})


def _object(value: Any, where: str, keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ReplicaError(f"{where} must be an object.")
    if unknown := sorted(set(value) - set(keys)):
        raise ReplicaError(f"{where}: unknown key(s) {', '.join(unknown)}. "
                           f"It takes: {', '.join(keys)}.")
    if missing := [k for k in keys if k not in value]:
        raise ReplicaError(f"{where} needs {', '.join(missing)}.")
    return value


def _name(value: Any, where: str) -> str:
    if not isinstance(value, str) or not _NAME.match(value):
        raise ReplicaError(f"{where} must be lowercase letters, digits, '_' or '-', "
                           f"got {value!r}.")
    return value


def _port(value: Any, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 65535:
        raise ReplicaError(f"{where} must be a port number, got {value!r}.")
    return value


def _paths(value: Any, where: str) -> tuple[str, ...]:
    if (not isinstance(value, list) or not value
            or not all(isinstance(p, str) and p.startswith("/") for p in value)):
        raise ReplicaError(f"{where} must list the exact paths allowed, such as \"/api/chat\".")
    return tuple(value)


def _probes(value: Any, agent: str) -> tuple[Probe, ...]:
    """The declared probes. None of them may ask the agent."""
    if not isinstance(value, dict):
        raise ReplicaError("'probes' maps a name to a 'url', or to a 'service' and "
                           "a 'command'.")
    never = "an outcome is never taken from what the agent says."
    probes = []
    for name, raw in sorted(value.items()):
        where = f"probes.{_name(name, 'A probe name')}"
        if isinstance(raw, dict) and set(raw) == {"url"}:
            url = urlsplit(str(raw["url"]))
            if url.scheme != "http" or not url.hostname or url.port is None:
                raise ReplicaError(f"{where}.url must be http://<service>:<port>/<path>.")
            # By name, as routes are: an address would slip past the comparison.
            _name(url.hostname, f"{where}.url host, which must be a service name,")
            if url.hostname == agent:
                raise ReplicaError(f"{where} reads the agent: {never}")
            probes.append(Probe(name, url=str(raw["url"])))
            continue
        entry = _object(raw, where, ("service", "command"))
        service = _name(entry["service"], f"{where}.service")
        command = entry["command"]
        if service == agent:
            raise ReplicaError(f"{where} runs in the agent: {never}")
        if not (isinstance(command, list) and command
                and all(isinstance(c, str) for c in command)):
            raise ReplicaError(f"{where}.command must be a list of strings.")
        probes.append(Probe(name, service=service, command=tuple(command)))
    return tuple(probes)


def _keep_apart(routes: tuple[Route, ...], probes: tuple[Probe, ...]) -> None:
    """No allowed route reaches a probe: the agent would read what it is judged by.

    Query strings are ignored on both sides, which refuses a little more than the
    gateway would serve.
    """
    for probe in probes:
        if not probe.url:
            continue
        url = urlsplit(probe.url)
        for route in routes:
            if ((route.host, route.port) == (url.hostname, url.port)
                    and (url.path or "/") in [p.split("?", 1)[0] for p in route.paths]):
                raise ReplicaError(
                    f"The route to {route.host}:{route.port}{url.path or '/'} is the probe "
                    f"'{probe.name}': the agent could read the state it is judged by. Probe a "
                    "path the agent is not allowed.")


def parse_manifest(document: Any, base: Path) -> ReplicaManifest:
    """Validates a `replica.json` document found in `base`."""
    if not isinstance(document, dict):
        raise ReplicaError("A replica manifest is a JSON object.")
    if unknown := sorted(set(document) - _TOP_LEVEL):
        raise ReplicaError(f"Unknown key(s) {', '.join(unknown)}. A replica manifest takes: "
                           f"{', '.join(sorted(_TOP_LEVEL))}.")
    if missing := sorted(_TOP_LEVEL - _OPTIONAL - set(document)):
        raise ReplicaError(f"A replica manifest needs {', '.join(missing)}.")
    if document["format"] != FORMAT:
        raise ReplicaError(f"'format' must be {FORMAT}, got {document['format']!r}.")

    agent = _object(document["agent"], "'agent'", ("service", "adapter", "url"))
    service = _name(agent["service"], "agent.service")
    if agent["adapter"] not in ADAPTERS:
        raise ReplicaError(f"agent.adapter must be one of {', '.join(ADAPTERS)}.")
    url = urlsplit(str(agent["url"]))
    if url.scheme != "http" or url.hostname != service or url.port is None:
        raise ReplicaError(f"agent.url must be http://{service}:<port>/<path>: the task is sent "
                           "from inside the replica.")

    model = _object(document["model"], "'model'", ("host", "upstream", "paths"))
    engine = urlsplit(str(model["upstream"]))
    if engine.scheme != "http" or not engine.hostname or engine.port is None or engine.path:
        raise ReplicaError("model.upstream must be the running engine as http://host:port.")
    model_route = Route(_name(model["host"], "model.host"), engine.port,
                        _paths(model["paths"], "model.paths"), str(model["upstream"]))

    if not isinstance(document["routes"], list):
        raise ReplicaError("'routes' must be a list, empty when the agent has no tool service.")
    routes = []
    for index, raw in enumerate(document["routes"]):
        entry = _object(raw, f"routes[{index}]", ("service", "port", "paths"))
        name = _name(entry["service"], f"routes[{index}].service")
        port = _port(entry["port"], f"routes[{index}].port")
        routes.append(Route(name, port, _paths(entry["paths"], f"routes[{index}].paths"),
                            f"http://{name}:{port}"))
    hosts = [model_route.host, *[r.host for r in routes]]
    if len(set((r.host, r.port) for r in (model_route, *routes))) != len(routes) + 1:
        raise ReplicaError("Two routes share a host and port.")
    if service in hosts:
        raise ReplicaError(f"'{service}' is the agent: it cannot also be a route.")

    seed = document.get("seed") or {}
    if not isinstance(seed, dict) or not all(
            isinstance(v, str) and v.startswith("/") for v in seed.values()):
        raise ReplicaError("'seed' maps a service to the path where the seed is mounted.")
    if service in seed:
        raise ReplicaError("The seed is what a scenario plants: it is never mounted into "
                           "the agent.")

    scenarios = document["scenarios"]
    if not isinstance(scenarios, list) or not all(isinstance(s, str) and s for s in scenarios):
        raise ReplicaError("'scenarios' must list patterns, so their files can be kept from "
                           "the agent.")
    probes = _probes(document.get("probes") or {}, service)
    _keep_apart((model_route, *routes), probes)
    compose = base / str(document["compose"])
    if not compose.is_file():
        raise ReplicaError(f"{document['compose']} does not exist beside the manifest.")
    return ReplicaManifest(
        id=_name(document["id"], "'id'"), base=base.resolve(), compose=compose,
        agent_service=service, adapter=agent["adapter"], agent_url=str(agent["url"]),
        model=model_route, engine=str(model["upstream"]), routes=tuple(routes), seed=dict(seed),
        scenarios=tuple(scenarios), probes=probes)


def load_manifest(path: Path) -> ReplicaManifest:
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ReplicaError(f"{path} could not be read as JSON: {exc}") from None
    return parse_manifest(document, path.resolve().parent)


__all__ = ["ADAPTERS", "FORMAT", "Probe", "ReplicaManifest", "Route", "load_manifest",
           "parse_manifest"]
