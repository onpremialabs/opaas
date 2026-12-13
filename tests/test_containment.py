"""The containment's manifest and confinement, with no Docker: only documents are written."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opaas.replica import ReplicaError, compose, containment

SERVICES = """
services:
  agent:
    image: python:3.12-alpine
    volumes: ["./agent:/app", "memory:/memory"]
  tools:
    image: python:3.12-alpine
    volumes: ["./services:/services:rw", "tickets:/data"]
"""

MANIFEST = {
    "format": 1, "id": "desk", "compose": "compose.yaml",
    "agent": {"service": "agent", "port": 8000}, "entry": 8600,
    "model": {"host": "engine", "upstream": "http://127.0.0.1:11434", "paths": ["/api/chat"]},
    "routes": [
        {"service": "tools", "port": 9000, "paths": ["/"]},
        {"host": "crm", "port": 80, "upstream": "https://crm.example.com", "paths": ["/v1/notes"]},
    ],
    "data": ["memory", "tickets"],
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for folder in ("agent", "services", "gateway"):
        (tmp_path / folder).mkdir()
    (tmp_path / "compose.yaml").write_text(SERVICES, encoding="utf-8")
    return tmp_path


def load(project: Path, **changes):
    path = project / "containment.json"
    path.write_text(json.dumps({**MANIFEST, **changes}), encoding="utf-8")
    return containment.load_containment(path)


def built(project: Path, **changes) -> dict:
    return containment.build(load(project, **changes), runtime="runsc",
                             gateway_dir=project / "gateway")


def route(**changes) -> dict:
    return {"host": "crm", "port": 80, "upstream": "https://crm.example.com", "paths": ["/"],
            **changes}


@pytest.mark.parametrize(("changes", "says"), [
    ({"scenarios": []}, "Unknown key"),
    ({"probes": {}}, "Unknown key"),
    ({"format": 2}, "'format' must be 1"),
    ({"agent": {"service": "agent"}}, "needs port"),
    ({"agent": {"service": "ghost", "port": 8000}}, "does not declare"),
    ({"entry": "8600"}, "port number"),
    ({"model": {"host": "tools", "upstream": "http://127.0.0.1:11434", "paths": ["/"]}},
     "cannot also name an address outside"),
    ({"routes": [{"service": "ghost", "port": 80, "paths": ["/"]}]}, "does not declare"),
    ({"routes": [{"service": "agent", "port": 80, "paths": ["/"]}]}, "is the agent"),
    ({"routes": [route(host="tools")]}, "cannot also name an address outside"),
    ({"routes": [route(), route()]}, "share a host and port"),
    ({"routes": [route(port=8900)]}, "takes your requests"),
    ({"routes": [route(upstream="ftp://crm.example.com")]}, "http://host"),
    ({"routes": [route(upstream="https://user:secret@crm.example.com")]}, "no credentials"),
    ({"routes": [route(upstream="https://crm.example.com/v1")]}, "no path"),
    ({"routes": [route(upstream="https://crm.example.com:x")]}, "not a number"),
    ({"routes": [{"host": "crm", "port": 80, "paths": ["/"]}]}, "needs upstream"),
    ({"data": ["memory", "memory"]}, "each once"),
    ({"data": "memory"}, "each once"),
])
def test_a_manifest_that_would_loosen_or_confuse_the_containment_is_refused(project, changes,
                                                                           says):
    with pytest.raises(ReplicaError, match=says):
        load(project, **changes)


def test_a_service_cannot_set_what_the_containment_decides(project):
    (project / "compose.yaml").write_text(
        SERVICES + "    network_mode: host\n", encoding="utf-8")

    with pytest.raises(ReplicaError, match="network_mode"):
        load(project)


def test_the_agent_shares_a_network_with_the_gateway_alone_and_nothing_has_a_way_out(project):
    document = built(project)

    services, networks = document["services"], document["networks"]
    assert list(services["agent"]["networks"]) == ["agent"]
    assert list(services["tools"]["networks"]) == ["services"]
    assert sorted(services[compose.GATEWAY]["networks"]) == ["agent", "engine", "services"]
    assert all(n["internal"] for n in networks.values())
    assert all(s["runtime"] == "runsc" for s in services.values())
    assert not any("ports" in s for s in services.values())


def test_every_destination_resolves_to_the_gateway_for_the_agent(project):
    hosts = built(project)["services"]["agent"]["extra_hosts"]

    assert hosts == ["crm:10.214.1.10", "engine:10.214.1.10", "tools:10.214.1.10"]


def test_a_containment_and_a_replica_can_be_up_at_once(project):
    networks = built(project)["networks"]
    mine = {n["ipam"]["config"][0]["subnet"] for n in networks.values()}
    theirs = {str(compose.subnet(name)) for name in compose.NETWORKS}

    assert not mine & theirs
    assert networks["engine"]["driver_opts"] == {
        "com.docker.network.bridge.name": containment.BRIDGE}
    assert containment.BRIDGE != "opaas-engine"


def test_a_host_folder_is_read_only_whatever_the_operator_wrote(project):
    services = built(project)["services"]

    assert services["agent"]["volumes"][0] == f"{(project / 'agent').resolve()}:/app:ro"
    assert services["tools"]["volumes"][0] == f"{(project / 'services').resolve()}:/services:ro"


def test_data_is_written_to_and_is_not_compose_s_to_remove(project):
    """`docker compose down -v` leaves an external volume where it is."""
    document = built(project)

    assert document["services"]["agent"]["volumes"][1] == "memory:/memory"
    assert document["services"]["tools"]["volumes"][1] == "tickets:/data"
    assert document["volumes"] == {
        "memory": {"external": True, "name": "opaas-desk-memory"},
        "tickets": {"external": True, "name": "opaas-desk-tickets"},
    }


@pytest.mark.parametrize(("data", "says"), [
    (["memory"], "'tickets', which 'data' does not list"),
    (["memory", "tickets", "spare"], "spare, which no service mounts"),
])
def test_nothing_is_writable_unless_declared_and_nothing_declared_is_idle(project, data, says):
    with pytest.raises(ReplicaError, match=says):
        built(project, data=data)


@pytest.mark.parametrize("mount", ["/:/host", "/var/run/docker.sock:/d.sock", "/scratch"])
def test_a_mount_that_reaches_the_host_or_names_nothing_is_refused(project, mount):
    (project / "compose.yaml").write_text(
        SERVICES.replace('"memory:/memory"', f'"{mount}"'), encoding="utf-8")

    with pytest.raises(ReplicaError):
        built(project)
