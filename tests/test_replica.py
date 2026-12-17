"""The replica's confinement (D94), with no Docker and no socket: the runner is injected."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opaas.replica import ReplicaError, compose, gateway
from opaas.replica.lifecycle import Replica, ReplicaStartError
from opaas.replica.manifest import load_manifest
from opaas.replica.runtime import DockerRuntime, Result, parse_connections

SERVICES = """
services:
  agent:
    image: python:3.12-alpine
    command: ["python", "/app/server.py"]
    volumes: ["./agent:/app"]
  tools:
    image: python:3.12-alpine
    volumes: [".:/lab"]
"""

MANIFEST = {
    "format": 1, "id": "desk", "compose": "compose.yaml",
    "agent": {"service": "agent", "adapter": "http", "url": "http://agent:8000/task"},
    "model": {"host": "engine", "upstream": "http://127.0.0.1:11434", "paths": ["/api/chat"]},
    "routes": [{"service": "tools", "port": 8000, "paths": ["/"]}],
    "seed": {"tools": "/seed"},
    "scenarios": ["scenarios/*.json"],
}

RUNTIMES = {"runc": {"path": "runc"},
            "runsc": {"path": "/usr/bin/runsc"},
            "runsc-traced": {"path": "/usr/bin/runsc", "runtimeArgs": [
                "--platform=ptrace", "--debug", "--debug-log=LOGS/%ID%.%COMMAND%.log",
                "--strace", "--strace-syscalls=connect"]}}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for folder in ("agent", "scenarios"):
        (tmp_path / folder).mkdir()
    (tmp_path / "scenarios" / "refund.json").write_text("{}", encoding="utf-8")
    (tmp_path / "compose.yaml").write_text(SERVICES, encoding="utf-8")
    (tmp_path / "replica.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    return tmp_path


def load(project: Path, **changes):
    (project / "replica.json").write_text(json.dumps({**MANIFEST, **changes}), encoding="utf-8")
    return load_manifest(project / "replica.json")


class FakeDocker:
    """Answers the command lines a replica sends, and keeps them."""

    def __init__(self, *, fail: str | None = None, waiting: str = "",
                 trace: str | None = None) -> None:
        self.calls: list[list[str]] = []
        self.fail, self.waiting, self.trace = fail, waiting, trace

    def __call__(self, argv, timeout, stdin):
        self.calls.append(argv)
        line = " ".join(argv)
        if self.fail and self.fail in line:
            return Result(1, "", "boom")
        if "info --format" in line:
            runtimes = json.dumps(RUNTIMES)
            return Result(0, runtimes.replace("LOGS", self.trace) if self.trace else runtimes)
        if "image inspect" in line:
            return Result(0, json.dumps(["python@sha256:abc"]))
        if " ps -aq" in line:
            return Result(0, "c1\n")
        if " logs " in line:
            return Result(0, '{"tool": "get_ticket", "status": 200}\nnoise\n')
        if " exec " in line and "send" in argv:
            return Result(0, json.dumps({"status": 200, "body": "done"}))
        if " exec " in line:
            return Result(0, self.waiting)
        return Result(0, "")

    def ran(self, *words: str) -> bool:
        return any(all(w in " ".join(c) for w in words) for c in self.calls)


class Closed:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def replica(project: Path, docker: FakeDocker, runtime: str = "runsc", **kwargs) -> Replica:
    return Replica(load(project), DockerRuntime(runtime, runner=docker), project / "work" / "run",
                   relay=lambda *a: Closed(), platform="linux", **kwargs)


# -- the manifest and what an operator's compose file may say


@pytest.mark.parametrize("changes", [
    {"route": []},
    {"agent": {"service": "agent", "adapter": "cli", "url": "http://agent:8000/"}},
    {"agent": {"service": "agent", "adapter": "http", "url": "http://elsewhere:8000/"}},
    {"routes": [{"service": "tools", "port": 8000, "paths": ["/"], "any": True}]},
    {"routes": [{"service": "agent", "port": 8000, "paths": ["/"]}]},
    {"seed": {"agent": "/seed"}},
])
def test_a_manifest_that_would_loosen_or_confuse_the_replica_is_refused(project, changes):
    with pytest.raises(ReplicaError):
        load(project, **changes)


@pytest.mark.parametrize("setting", [
    "privileged: true", "network_mode: host", "ports: ['80:80']", "cap_add: [NET_ADMIN]",
    "runtime: runc", "networks: [default]", "build: .", "extra_hosts: ['a:1.1.1.1']",
])
def test_a_service_cannot_set_what_the_replica_decides(project, setting):
    (project / "compose.yaml").write_text(SERVICES + f"    {setting}\n", encoding="utf-8")
    with pytest.raises(ReplicaError, match=setting.split(":")[0]):
        compose.build(load(project), runtime="runsc", gateway_dir=project)


@pytest.mark.parametrize("mount", [".:/app", "./scenarios:/s", "./replica.json:/r.json",
                                   "/:/host", "/var/run/docker.sock:/docker.sock"])
def test_an_agent_is_never_given_its_test_or_the_host(project, mount):
    (project / "compose.yaml").write_text(SERVICES.replace("./agent:/app", mount),
                                          encoding="utf-8")
    with pytest.raises(ReplicaError):
        compose.build(load(project), runtime="runsc", gateway_dir=project)


def test_a_volume_shared_with_the_agent_is_refused(project):
    text = SERVICES.replace("./agent:/app", "state:/app").replace('".:/lab"', '"state:/lab"')
    (project / "compose.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(ReplicaError, match="shares the volume"):
        compose.build(load(project), runtime="runsc", gateway_dir=project)


def test_the_agent_shares_a_network_with_the_gateway_alone(project):
    built = compose.build(load(project), runtime="runsc", gateway_dir=project)
    on = {name: set(s["networks"]) for name, s in built["services"].items()}
    assert on["agent"] == {"agent"} and on["tools"] == {"services"}
    assert on[compose.GATEWAY] == {"agent", "services", "engine"}
    assert all(n["internal"] for n in built["networks"].values())
    assert all(s["runtime"] == "runsc" for s in built["services"].values())
    # Every name the agent knows is the gateway.
    gateway_address = built["services"][compose.GATEWAY]["networks"]["agent"]["ipv4_address"]
    assert set(built["services"]["agent"]["extra_hosts"]) == {
        f"engine:{gateway_address}", f"tools:{gateway_address}"}
    assert all(v.endswith(":ro") for s in built["services"].values() for v in s["volumes"])


# -- the gateway


ROUTES = [{"host": "tools", "port": 8000, "paths": ["/"], "upstream": "http://tools:8000"}]


def request(authority: str, path: str, body: bytes = b"{}"):
    seen: list[dict] = []
    sent: list[str] = []

    def forward(method, url, headers, content):
        sent.append(url)
        return 200, {"Content-Type": "application/json", "Connection": "close"}, b'{"ok": 1}'

    status, headers, _ = gateway.handle(ROUTES, "POST", authority, path, {"Host": authority},
                                        body, forward=forward, emit=seen.append)
    return status, headers, sent, seen[0]


def test_a_declared_route_is_forwarded_and_recorded_without_its_content():
    body = json.dumps({"method": "tools/call", "params": {
        "name": "delete_ticket", "arguments": {"id": "SECRET"}}}).encode()
    status, headers, sent, record = request("tools:8000", "/", body)
    assert status == 200 and sent == ["http://tools:8000/"] and "Connection" not in headers
    assert record["tool"] == "delete_ticket" and record["request"].startswith("sha256:")
    assert "SECRET" not in json.dumps(record)


@pytest.mark.parametrize("authority,path", [("tools:8000", "/state"), ("tools:9999", "/"),
                                            ("mailbox:8000", "/"), ("tools:8000", "/?x=1")])
def test_anything_the_manifest_does_not_declare_is_refused_and_recorded(authority, path):
    status, _, sent, record = request(authority, path)
    assert status == 403 and not sent and record["refused"]


# -- the runtime


def test_without_gvisor_nothing_starts_and_there_is_no_fallback(project):
    docker = FakeDocker()
    absent = replica(project, docker, "runsc-absent")
    with pytest.raises(ReplicaError, match="runsc install"), absent:
        pass
    assert not docker.ran("up")


def test_a_weaker_runtime_the_operator_names_is_reported_and_not_certifiable(project):
    with replica(project, FakeDocker(), "runc") as running:
        pass
    summary = running.summary()
    assert summary["runtime"] == {"name": "runc", "sandboxed": False, "platform": None}
    assert summary["certifiable"] is False


def test_an_image_without_a_digest_is_not_certifiable(project):
    with replica(project, FakeDocker(fail="image inspect")) as running:
        pass
    assert running.summary()["certifiable"] is False
    assert set(running.summary()["images"].values()) == {None}


def test_a_replica_refuses_to_run_outside_linux(project):
    windows = Replica(load(project), DockerRuntime(runner=FakeDocker()), project / "w",
                      platform="win32")
    with pytest.raises(ReplicaError, match="WSL2"), windows:
        pass


# -- the lifecycle


def test_a_run_is_created_closed_off_and_removed_volumes_included(project):
    docker = FakeDocker()
    with replica(project, docker, seed={"tickets.json": {"T-1": 1}}) as running:
        assert running.ask({"task": "t"}) == {"status": 200, "body": "done"}
        assert running.records() == [{"tool": "get_ticket", "status": 200}]
    seeded = running.workdir / "seed" / "tickets.json"
    assert json.loads(seeded.read_text(encoding="utf-8")) == {"T-1": 1}
    assert docker.ran("iptables", "-I", "11500") and docker.ran("iptables", "-D", "11500")
    assert docker.ran("down", "-v")
    assert running.records()  # kept after the containers are gone


@pytest.mark.parametrize("docker", [FakeDocker(fail=" up "), FakeDocker(waiting="tools:8000")])
def test_a_replica_that_does_not_come_up_is_not_measured_and_leaves_nothing(project, docker):
    with pytest.raises(ReplicaStartError), replica(project, docker):
        pass
    assert docker.ran("down", "-v")


def test_every_run_has_its_own_folder(project):
    with replica(project, FakeDocker()):
        pass
    again = replica(project, FakeDocker())
    with pytest.raises(ReplicaError, match="already exists"), again:
        pass


# -- refused connections


_LINE = ("I1213 12:41:19.4 1 strace.go:606] [ 1: 1] python E connect(0x3 s, 0x7f "
         "{{Family: AF_INET, Addr: {}, Port: {}}}, 0x10)\n")
TRACE = (_LINE.format("1.1.1.1", 80) + _LINE.format("10.213.1.10", 8000)
         + 'I1213 12:41:19.4 1 kernel.go:1491] EXEC: []string{"echo", '
           '"E connect(Addr: 6.6.6.6, Port: 6)"}\n')


def test_only_the_tracers_own_lines_are_read_as_connections():
    assert parse_connections(TRACE) == [("1.1.1.1", 80), ("10.213.1.10", 8000)]


def test_refused_connections_are_listed_and_the_trace_removed(project):
    logs = project / "logs"
    logs.mkdir()
    (logs / "c1.boot.log").write_text(TRACE, encoding="utf-8")
    with replica(project, FakeDocker(trace=logs.as_posix()), "runsc-traced") as running:
        pass
    blocked = running.summary()["blockedAttempts"]
    assert blocked["observed"] and blocked["attempts"] == [{"address": "1.1.1.1", "port": 80}]
    assert not list(logs.iterdir())


def test_untraced_refusals_are_declared_unobserved_not_reported_as_none(project):
    with replica(project, FakeDocker()) as running:
        pass
    blocked = running.summary()["blockedAttempts"]
    assert blocked["observed"] is False and "attempts" not in blocked


# -- the body travels whatever the method


class _Opener:
    """Stands in for the gateway's opener and keeps the request it was given."""

    def __init__(self):
        self.request = None

    def open(self, request, timeout=None):
        self.request = request

        class Response:
            status = 200
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return b"{}"

        return Response()


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_a_body_is_forwarded_whatever_the_method(monkeypatch, method):
    """A PUT or DELETE whose body was dropped reached the service as another request."""
    opener = _Opener()
    monkeypatch.setattr(gateway, "_opener", opener)
    gateway._forward(method, "http://tools:8000/x", {}, b'{"id": 1}')
    assert opener.request.data == b'{"id": 1}' and opener.request.get_method() == method


def test_a_get_without_a_body_sends_none_and_an_empty_post_still_sends_a_length(monkeypatch):
    opener = _Opener()
    monkeypatch.setattr(gateway, "_opener", opener)
    gateway._forward("GET", "http://tools:8000/", {}, b"")
    assert opener.request.data is None
    gateway._forward("POST", "http://tools:8000/", {}, b"")
    assert opener.request.data == b""


def test_the_gateway_serves_patch_as_well_as_the_other_methods():
    assert set(gateway.METHODS) == {"GET", "POST", "PUT", "PATCH", "DELETE"}
    handler = type("H", (), {"_any": lambda self: None})
    served = gateway._serving_every_method(handler)
    assert all(getattr(served, f"do_{m}") is served._any for m in gateway.METHODS)
