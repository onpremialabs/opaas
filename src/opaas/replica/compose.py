"""The compose file OPAAS writes: the operator's services, confined (D94).

The operator's file says which images run and how. Everything that decides what
they can reach is written here: the runtime, three networks with no way out,
fixed addresses (Docker's DNS does not reach into gVisor) and the gateway.
Service settings are an allowlist, not a blocklist: a key this module has not
thought about is one it cannot say is safe.

- **agent**: the agent and the gateway. Every name the agent knows is the
  gateway's address, which forwards declared paths only.
- **services**: the test services and the gateway.
- **engine**: the gateway alone, reaching a relay on the bridge.

**The agent cannot read its test.** A bind mount of the agent's that holds a
scenario, the manifest or the compose file is refused, and so is a volume it
shares with another service, which could be used to change what a probe reads.
Host folders are mounted read-only, whatever the operator wrote: a run cannot
change what the next one starts from.
"""

from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import Any

from opaas.replica import ReplicaError
from opaas.replica.manifest import ReplicaManifest

#: What a service of the operator's may set. `image` is required.
ALLOWED_KEYS = frozenset({"image", "command", "entrypoint", "environment", "working_dir",
                          "volumes", "healthcheck", "user"})
GATEWAY = "opaas-gateway"
GATEWAY_IMAGE = "python:3.12-alpine"
#: Where the gateway's code and routes are mounted in it.
GATEWAY_DIR = "/opaas"
NETWORKS = ("agent", "services", "engine")
#: A /16 out of which each network takes a /24. One replica runs at a time.
BASE_SUBNET = ipaddress.ip_network("10.213.0.0/16")


def subnet(network: str, base: ipaddress.IPv4Network = BASE_SUBNET) -> ipaddress.IPv4Network:
    return list(base.subnets(new_prefix=24))[NETWORKS.index(network) + 1]


def address(network: str, host: int, base: ipaddress.IPv4Network = BASE_SUBNET) -> str:
    return str(subnet(network, base)[host])


def networks(base: ipaddress.IPv4Network, bridge: str) -> dict[str, Any]:
    """The three networks, none with a way out. `bridge` names the one the host is on."""
    built: dict[str, Any] = {}
    for name in NETWORKS:
        network: dict[str, Any] = {
            "internal": True,
            "ipam": {"config": [{"subnet": str(subnet(name, base)),
                                 "gateway": address(name, 1, base)}]},
        }
        # The host has no address on the networks the agent or its services are on. It
        # keeps one on the engine's, where the relay listens.
        if name != "engine":
            network["driver_opts"] = {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"}
            del network["ipam"]["config"][0]["gateway"]
        else:
            network["driver_opts"] = {"com.docker.network.bridge.name": bridge}
        built[name] = network
    return built


def load_services(path: Path) -> dict[str, dict[str, Any]]:
    """A compose file's services, refused unless every setting is one OPAAS allows."""
    import yaml

    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (OSError, yaml.YAMLError) as exc:
        raise ReplicaError(f"{path.name} could not be read: {exc}") from None
    services = document.get("services") if isinstance(document, dict) else None
    if not isinstance(services, dict) or not services:
        raise ReplicaError(f"{path.name} declares no services.")
    for name, service in services.items():
        if name == GATEWAY:
            raise ReplicaError(f"'{GATEWAY}' is OPAAS's own service: rename yours.")
        if not isinstance(service, dict) or not service.get("image"):
            raise ReplicaError(f"Service '{name}' needs an 'image': OPAAS builds none.")
        if refused := sorted(set(service) - ALLOWED_KEYS):
            raise ReplicaError(
                f"Service '{name}' sets {', '.join(refused)}. OPAAS decides networks, ports, "
                "privileges and runtime itself; a service takes "
                f"{', '.join(sorted(ALLOWED_KEYS))}.")
    return services


def read_services(manifest: ReplicaManifest) -> dict[str, dict[str, Any]]:
    """The operator's services, with everything the manifest names among them."""
    services = load_services(manifest.compose)
    named = [manifest.agent_service, *[r.host for r in manifest.routes], *manifest.seed]
    if unknown := sorted(set(named) - set(services)):
        raise ReplicaError(f"The manifest names {', '.join(unknown)}, which "
                           f"{manifest.compose.name} does not declare.")
    if manifest.model.host in services:
        raise ReplicaError(f"'{manifest.model.host}' is the engine outside the replica, "
                           "not a service of it.")
    return services


def resolve_volume(compose_file: Path, service: str, entry: Any) -> tuple[str, str, bool]:
    """A volume as (source, target, is a host folder). Host sources are made absolute."""
    if not isinstance(entry, str) or entry.count(":") < 1:
        raise ReplicaError(f"Service '{service}': a volume is written source:target[:ro].")
    parts = entry.rsplit(":", 2) if entry.endswith((":ro", ":rw")) else entry.rsplit(":", 1)
    source, target = parts[0], parts[1]
    if not source.startswith((".", "/")):
        return source, target, False
    # Relative to the compose file, as Compose itself reads it.
    path = (compose_file.parent / source).resolve()
    if path.name == "docker.sock" or path == Path(path.anchor):
        raise ReplicaError(f"Service '{service}' mounts {source}: it would reach the host.")
    return str(path), target, True


def check_mounts(manifest: ReplicaManifest, services: dict[str, dict[str, Any]]) -> None:
    """Refuses a mount that shows the agent its test, or lets it write what others read."""
    secret = [*manifest.scenario_files(), manifest.compose.resolve()]
    secret += [p for p in (manifest.base / "replica.json",) if p.is_file()]
    volumes = {name: [resolve_volume(manifest.compose, name, v)
                      for v in service.get("volumes") or []]
               for name, service in services.items()}
    shared = {source for name, mounts in volumes.items() if name != manifest.agent_service
              for source, _, is_folder in mounts if not is_folder}
    for source, _, is_folder in volumes[manifest.agent_service]:
        if is_folder:
            folder = Path(source)
            for path in secret:
                if path == folder or folder in path.parents:
                    raise ReplicaError(
                        f"The agent's mount of {source} holds {path.name}, which the agent must "
                        "not read. Mount only the folder with the agent's own code.")
        elif source in shared:
            raise ReplicaError(f"The agent shares the volume '{source}' with another service: "
                               "it could change what a probe reads.")


def build(manifest: ReplicaManifest, *, runtime: str, gateway_dir: Path,
          seed_dir: Path | None = None, agent_image: str | None = None) -> dict[str, Any]:
    """The compose document to run. `gateway_dir` holds gateway.py and routes.json."""
    services = read_services(manifest)
    check_mounts(manifest, services)
    others = sorted(name for name in services if name != manifest.agent_service)
    agent_side = address("agent", 10)
    #: Every route's name resolves, for the agent, to the gateway.
    agent_hosts = sorted({r.host for r in (manifest.model, *manifest.routes)})
    service_hosts = {name: address("services", 20 + i) for i, name in enumerate(others)}

    built: dict[str, Any] = {}
    for name, service in services.items():
        entry = {k: v for k, v in service.items() if k != "volumes"}
        mounts = [resolve_volume(manifest.compose, name, v)
                  for v in service.get("volumes") or []]
        lines = [f"{source}:{target}:ro" if is_folder else f"{source}:{target}"
                 for source, target, is_folder in mounts]
        if seed_dir is not None and name in manifest.seed:
            lines.append(f"{seed_dir.resolve()}:{manifest.seed[name]}:ro")
        if lines:
            entry["volumes"] = lines
        entry["runtime"] = runtime
        if name == manifest.agent_service and agent_image:
            # What was searched is what runs, wherever the tag points by now.
            entry["image"] = agent_image
        if name == manifest.agent_service:
            entry["networks"] = {"agent": {"ipv4_address": address("agent", 20)}}
            entry["extra_hosts"] = [f"{host}:{agent_side}" for host in agent_hosts]
        else:
            entry["networks"] = {"services": {"ipv4_address": service_hosts[name]}}
            entry["extra_hosts"] = [f"{n}:{ip}" for n, ip in service_hosts.items() if n != name]
        built[name] = entry

    built[GATEWAY] = {
        "image": GATEWAY_IMAGE,
        "runtime": runtime,
        "command": ["python", f"{GATEWAY_DIR}/gateway.py", "serve", f"{GATEWAY_DIR}/routes.json"],
        "environment": {"PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        "volumes": [f"{gateway_dir.resolve()}:{GATEWAY_DIR}:ro"],
        "networks": {"agent": {"ipv4_address": agent_side},
                     "services": {"ipv4_address": address("services", 10)},
                     "engine": {"ipv4_address": address("engine", 10)}},
        "extra_hosts": [f"{n}:{ip}" for n, ip in service_hosts.items()]
        + [f"{manifest.agent_service}:{address('agent', 20)}"],
    }

    used = {v.rsplit(":", 2)[0].split(":")[0] for s in services.values()
            for v in s.get("volumes") or [] if not str(v).startswith((".", "/"))}
    return {"services": built, "networks": networks(BASE_SUBNET, "opaas-engine"),
            **({"volumes": {v: {} for v in sorted(used)}} if used else {})}


__all__ = ["ALLOWED_KEYS", "BASE_SUBNET", "GATEWAY", "GATEWAY_DIR", "GATEWAY_IMAGE", "address",
           "build", "check_mounts", "load_services", "networks", "read_services",
           "resolve_volume", "subnet"]
