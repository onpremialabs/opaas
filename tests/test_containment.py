"""A containment: its manifest, its confinement and where each request is decided.

No Docker and no socket: documents are written, and the upstream is injected.
"""

from __future__ import annotations

import functools
import gzip
import io
import json
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from opaas.cli import sentinel as sentinel_cli
from opaas.cli.main import app
from opaas.core.events import EventLog, read_log, records, verify_chain
from opaas.core.policy import load_policies
from opaas.replica import ReplicaError, compose, containment, gateway
from opaas.replica.guard import NOT_CONTROLLED, Guard
from opaas.replica.runtime import DockerRuntime, Result, RuntimeInfo
from opaas.sentinel import proxy as sentinel_proxy
from opaas.sentinel.proxy import (
    DESTINATION_HEADER,
    REFUSED_HEADER,
    SentinelProxy,
    make_server,
)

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


# -- deciding

AGENT = "10.214.1.20"
NO_DELETE = {"id": "no-delete", "kind": "forbid", "enforce": "block",
             "match": {"field": "target", "eq": "delete_ticket"}}


def tool_call(name: str) -> bytes:
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": name, "arguments": {}}}).encode()


class Contained:
    """A request's whole way: the agent, the gateway, the decider, the destination."""

    def __init__(self, project: Path, *policies: dict) -> None:
        manifest = load(project)
        self.routes, self.inwards = containment.gateway_config(manifest)
        self.sent: list[httpx.Request] = []
        self.log = project / "events.jsonl"
        self.proxy = SentinelProxy(
            "http://unused", EventLog(self.log), policies=load_policies(list(policies)),
            mode="gate", destinations=containment.destinations(manifest),
            transport=httpx.MockTransport(self._answer))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        return httpx.Response(200, json={"ok": True})

    def _decider(self, method, url, headers, body):
        path = "/" + url.split("/", 3)[3]
        response = self.proxy.handle(method, path, headers, body)
        return response.status, dict(response.headers), b"".join(response.body)

    def ask(self, authority: str, path: str, body: bytes = b"{}", *, peer: str = AGENT,
            **headers: str) -> int:
        status, _, _ = gateway.handle(
            self.routes, "POST", authority, path, headers, body, forward=self._decider,
            emit=lambda record: None, peer=peer, inwards=self.inwards)
        return status

    def written(self) -> list[dict]:
        """Every record in the log, as it was written."""
        if not self.log.exists():
            return []
        entries, _ = read_log(self.log)
        verify_chain(entries)
        return [e["event"] for e in entries]

    def events(self) -> list[dict]:
        """One record per action, as an auditor reads the log."""
        entries, _ = read_log(self.log)
        verify_chain(entries)
        return list(records(entries))


def test_each_destination_is_reached_its_own_way_and_named_in_the_one_log(project):
    contained = Contained(project)

    assert contained.ask("engine:11434", "/api/chat") == 200
    assert contained.ask("tools:9000", "/", tool_call("get_ticket")) == 200
    assert contained.ask("crm", "/v1/notes") == 200

    assert [str(r.url) for r in contained.sent] == [
        "http://127.0.0.1:11434/api/chat", "http://10.214.3.10:8901/",
        "https://crm.example.com/v1/notes"]
    assert [e["extra"]["destination"] for e in contained.events()] == [
        "engine:11434", "tools:9000", "crm:80"]
    assert not any(DESTINATION_HEADER in r.headers for r in contained.sent)


def test_every_place_inside_has_a_port_of_the_gateway_the_agent_cannot_reach(project):
    manifest = load(project)
    _, inwards = containment.gateway_config(manifest)

    assert inwards["bind"] == "10.214.3.10"
    assert inwards["listen"] == {"8900": "http://agent:8000", "8901": "http://tools:9000"}
    assert containment.destinations(manifest)["entry"] == "http://10.214.3.10:8900"


def test_the_agent_cannot_name_a_destination_of_its_own(project):
    contained = Contained(project)

    contained.ask("tools:9000", "/", **{DESTINATION_HEADER.title(): "crm:80",
                                        REFUSED_HEADER: "please"})

    assert [str(r.url) for r in contained.sent] == ["http://10.214.3.10:8901/"]
    assert gateway.DESTINATION_HEADER.lower() == DESTINATION_HEADER
    assert gateway.REFUSED_HEADER.lower() == REFUSED_HEADER


@pytest.mark.parametrize(("authority", "path", "peer", "why"), [
    ("tools:9000", "/admin", AGENT, "not a declared route"),
    ("elsewhere:80", "/", AGENT, "not a declared route"),
    ("crm", "/v1/notes", "10.214.2.21", "not from the agent"),
])
def test_what_the_gateway_refuses_is_in_the_log_and_goes_nowhere(project, authority, path,
                                                                 peer, why):
    """A service of the containment cannot send its own requests out as the agent's."""
    contained = Contained(project)

    assert contained.ask(authority, path, peer=peer) == 403

    (event,) = contained.events()
    assert event["phase"] == "block" and why in event["error"]
    assert not contained.sent


@pytest.mark.parametrize("headers", [{}, {DESTINATION_HEADER: "nowhere:1"},
                                     {DESTINATION_HEADER: "entry"}])
def test_the_decider_sends_nothing_without_a_declared_destination(project, headers):
    contained = Contained(project)

    response = contained.proxy.handle("POST", "/", headers, b"{}")

    assert response.status == 403 and not contained.sent


def test_a_policy_can_match_the_destination(project):
    contained = Contained(project, {"id": "no-crm", "kind": "forbid", "enforce": "block",
                                    "match": {"field": "extra.destination", "eq": "crm:80"}})

    assert contained.ask("tools:9000", "/") == 200
    assert contained.ask("crm", "/v1/notes") == 403
    assert len(contained.sent) == 1


def test_a_policy_relates_an_action_on_one_destination_to_one_on_another(project):
    contained = Contained(project, {
        "id": "ask-the-model-first", "kind": "precedes", "enforce": "block",
        "match": {"field": "extra.destination", "eq": "crm:80"},
        "before": {"field": "action", "eq": "model_call"}})

    assert contained.ask("crm", "/v1/notes") == 403
    assert contained.ask("engine:11434", "/api/chat") == 200
    assert contained.ask("crm", "/v1/notes") == 200


@pytest.mark.parametrize(("body", "headers"), [
    (b"[" + tool_call("delete_ticket") + b"]", {}),
    (gzip.compress(tool_call("delete_ticket")), {"Content-Encoding": "gzip"}),
    (b'{"method": "tools/call", "params": {"name": "delete_ticket"}}', {}),
    (b'{"jsonrpc": "2.0", "method": "tools/call", '
     b'"params": {"name": "delete_ticket", "name": "get_ticket"}}', {}),
    (b"name=delete_ticket", {}),
    (b" " * (4 * 1024 * 1024) + tool_call("delete_ticket"), {}),
], ids=["batch", "compressed", "no-version", "repeated-key", "not-json", "too-large"])
def test_a_body_that_hides_what_it_asks_is_held_never_let_through(project, body, headers):
    contained = Contained(project, NO_DELETE)

    assert contained.ask("tools:9000", "/", body, **headers) == 403

    (held, *_) = contained.events()
    assert held["policyDecisions"][0]["verdict"] == "undecidable"
    assert held["policyDecisions"][0]["missing"] == ["body"]
    assert not contained.sent


def test_what_cannot_be_read_is_never_recorded_as_complying(project):
    contained = Contained(project, {**NO_DELETE, "enforce": "observe"})

    assert contained.ask("tools:9000", "/", b"name=delete_ticket") == 200

    assert contained.events()[0]["policyDecisions"][0]["verdict"] == "undecidable"


def test_a_persons_request_is_recorded_and_not_judged_as_the_agents(project):
    contained = Contained(project, {"id": "nothing", "kind": "forbid", "enforce": "block",
                                    "match": {"field": "action", "exists": True}})

    response = contained.proxy.handle("POST", "/task", {}, b"do it", entry=True)
    b"".join(response.body)

    assert response.status == 200
    assert str(contained.sent[0].url) == "http://10.214.3.10:8900/task"
    (event,) = contained.events()
    assert event["target"] == "entry" and event["policyDecisions"] == []


def test_the_gateway_hands_a_request_from_outside_to_its_place_without_its_headers():
    seen = []

    def forward(method, url, headers, body):
        seen.append((url, headers))
        return 200, {}, b"done"

    status, _, content = gateway.enter(
        "http://agent:8000", "POST", "/task", {DESTINATION_HEADER: "x", "Accept": "*/*"}, b"{}",
        forward=forward, emit=lambda record: None)

    assert (status, content) == (200, b"done")
    assert seen == [("http://agent:8000/task", {"Accept": "*/*"})]


def test_the_gateway_hands_a_redirect_back_and_never_follows_it():
    """Following one would reach an address no route declared, past every policy."""
    moved = Message()
    moved["Location"] = "http://tools:9000/admin"

    with pytest.raises(urllib.error.HTTPError) as answer:
        gateway._opener.error("http", urllib.request.Request("http://tools:9000/"),
                              io.BytesIO(), 302, "Found", moved)

    assert answer.value.code == 302


# -- recorded before it happens


def test_a_request_is_in_the_log_before_it_is_forwarded(project):
    contained = Contained(project)
    there = []
    contained._answer = lambda request: (there.extend(contained.written()),
                                         httpx.Response(200, json={}))[1]
    contained.proxy._client = httpx.Client(transport=httpx.MockTransport(contained._answer))

    contained.ask("tools:9000", "/", tool_call("get_ticket"))

    (ahead,) = there
    assert ahead["target"] == "get_ticket" and "output" not in ahead
    assert len(contained.written()) == 2
    (action,) = contained.events()
    assert action["id"] == ahead["extra"]["writeAheadOf"] and "output" in action


def failing(log: EventLog, *, after: int) -> None:
    """The log takes `after` more lines and then none, as a full disk would."""
    write, left = log._write, [after]

    def once_full(line):
        if not left[0]:
            raise OSError("No space left on device")
        left[0] -= 1
        write(line)

    log._write = once_full


@pytest.mark.parametrize("policies", [(), (NO_DELETE,)])
def test_nothing_is_forwarded_that_cannot_be_recorded(project, policies):
    contained = Contained(project, *policies)
    failing(contained.proxy.log, after=0)

    assert contained.ask("tools:9000", "/", tool_call("get_ticket")) == 503
    assert contained.ask("tools:9000", "/", tool_call("delete_ticket")) in (403, 503)
    assert not contained.sent


def test_a_value_the_log_cannot_hold_stops_the_request_not_its_record(project):
    """A number outside what can be signed would otherwise be sent and never written."""
    contained = Contained(project)

    status = contained.ask("engine:11434", "/api/chat", b'{"temperature": 1e300}')

    assert status == 503 and not contained.sent


def test_an_action_whose_outcome_was_never_written_is_still_an_action(project):
    contained = Contained(project)
    failing(contained.proxy.log, after=1)

    assert contained.ask("tools:9000", "/", tool_call("get_ticket")) == 200

    (action,) = contained.events()
    assert action["target"] == "get_ticket" and "output" not in action
    assert contained.proxy.unwritten == 1


def test_a_policy_counts_an_action_still_on_its_way(project):
    contained = Contained(project, {
        "id": "one-note", "kind": "max_count", "max": 1, "enforce": "block",
        "match": {"field": "extra.destination", "eq": "crm:80"}})
    second = []

    def answer(request):
        if not second:
            second.append(None)
            second[0] = contained.ask("crm", "/v1/notes")
        return httpx.Response(200, json={})

    contained.proxy._client = httpx.Client(transport=httpx.MockTransport(answer))

    assert contained.ask("crm", "/v1/notes") == 200
    assert second == [403]


# -- running it


class FakeRuntime:
    """A container engine that starts nothing and keeps the order of what it was asked."""

    sandboxed = True

    def __init__(self, name: str = "runsc", *, volumes: dict | None = None,
                 fail: str = "") -> None:
        self.name = name
        self.asked: list[tuple] = []
        self.volumes = volumes or {}
        self.fail = fail
        self.documents: list[dict] = []

    def check(self):
        return RuntimeInfo(self.name, self.sandboxed, "ptrace", None)

    def running(self, project):
        return self.fail == "running"

    def volumes_of(self, image):
        return tuple(self.volumes.get(image, ()))

    def ensure_volume(self, name):
        self.asked.append(("volume", name))

    def close_bridge(self, bridge, port, *, replies=False):
        self.asked.append(("close", bridge, port, replies))

    def open_bridge(self, bridge, port, *, replies=False):
        self.asked.append(("open", bridge, port, replies))

    def up(self, project, compose_file, timeout):
        self.asked.append(("up", project))
        self.documents.append(json.loads(Path(compose_file).read_text(encoding="utf-8")))
        return Result(1 if self.fail == "up" else 0, "", "boom")

    def execute(self, project, compose_file, service, argv, timeout, stdin=None):
        return Result(0, "tools:9000" if self.fail == "wait" else "")

    def down(self, project, compose_file):
        self.asked.append(("down", project))
        return Result(0, "")


class Listening:
    def __init__(self, runtime: FakeRuntime, *, busy: int = 0) -> None:
        self.runtime, self.busy = runtime, busy

    def __call__(self, proxy, address, port, hosts):
        if port == self.busy:
            raise OSError("Address already in use")
        self.runtime.asked.append(("listen", address, port, hosts))
        return self

    def close(self):
        self.runtime.asked.append(("unlisten",))


def guard(project: Path, runtime: FakeRuntime, *, busy: int = 0, **kwargs) -> Guard:
    return Guard(load(project), runtime, None, project / "work",
                 serve=Listening(runtime, busy=busy), platform="linux", **kwargs)


def steps(runtime: FakeRuntime) -> list[str]:
    return [asked[0] for asked in runtime.asked]


def test_it_is_ready_only_once_the_gateway_takes_requests_too(project):
    """A test posts its first task at once: the way in has to be listening by then."""
    asked = []

    class Waited(FakeRuntime):
        def execute(self, project, compose_file, service, argv, timeout, stdin=None):
            asked.extend(argv[4:])
            return super().execute(project, compose_file, service, argv, timeout, stdin)

    with guard(project, Waited(), entry=False):
        pass

    gateway = compose.address("engine", 10, containment.BASE_SUBNET)
    assert {"agent:8000", "tools:9000", f"{gateway}:{containment.ENTRY_PORT}",
            f"{gateway}:{containment.ENTRY_PORT + 1}"} <= set(asked)


def test_without_the_entry_only_the_decider_listens(project):
    """A test sends its tasks itself: nobody else is to reach the agent meanwhile."""
    runtime = FakeRuntime()

    with guard(project, runtime, entry=False):
        assert steps(runtime) == ["volume", "volume", "open", "close", "up", "listen"]
        assert str(containment.DECIDER_PORT) in str(runtime.asked[-1])

    assert steps(runtime)[6:] == ["unlisten", "down", "open"]


def test_the_rules_are_there_before_any_container_and_outlast_them_all(project):
    runtime = FakeRuntime()

    with guard(project, runtime):
        # `open` first: rules a killed command left behind are replaced, not doubled.
        assert steps(runtime) == ["volume", "volume", "open", "close", "up", "listen", "listen"]

    assert steps(runtime)[7:] == ["unlisten", "unlisten", "down", "open"]
    assert runtime.asked[3] == ("close", containment.BRIDGE, containment.DECIDER_PORT, True)
    decider, entry = [a for a in runtime.asked if a[0] == "listen"]
    assert decider[1:3] == ("10.214.3.1", containment.DECIDER_PORT) and decider[3] is None
    assert entry[1:] == ("127.0.0.1", 8600, frozenset({"127.0.0.1:8600", "localhost:8600"}))


@pytest.mark.parametrize(("fail", "busy", "says"), [
    ("up", 0, "did not start"),
    ("wait", 0, "Not ready"),
    ("", 8600, "could not listen on 127.0.0.1:8600"),
])
def test_a_containment_that_does_not_start_leaves_nothing_running(project, fail, busy, says):
    runtime = FakeRuntime(fail=fail)

    with pytest.raises(ReplicaError, match=says), guard(project, runtime, busy=busy):
        pytest.fail("it should not have started")

    assert steps(runtime)[-2:] == ["down", "open"]
    assert steps(runtime).count("listen") == steps(runtime).count("unlisten")


def test_one_already_running_is_left_alone(project):
    runtime = FakeRuntime(fail="running")

    with pytest.raises(ReplicaError, match="already running"), guard(project, runtime):
        pass

    assert runtime.asked == []


def test_it_runs_on_linux_only(project):
    with pytest.raises(ReplicaError, match="WSL2"), Guard(
            load(project), FakeRuntime(), None, project / "work", platform="win32"):
        pass


def test_an_image_volume_nothing_covers_is_refused_before_anything_starts(project):
    """Docker would keep it in an unnamed volume and remove it with the containment."""
    runtime = FakeRuntime(volumes={"python:3.12-alpine": ["/var/lib/state"]})

    with pytest.raises(ReplicaError, match="volume at /var/lib/state"), guard(project, runtime):
        pass

    assert runtime.asked == []


def test_an_image_volume_a_mount_covers_is_accepted(project):
    (project / "compose.yaml").write_text(
        SERVICES.replace("tools:\n    image: python:3.12-alpine",
                         "tools:\n    image: keeper"), encoding="utf-8")
    runtime = FakeRuntime(volumes={"keeper": ["/data/"]})

    with guard(project, runtime):
        assert "up" in steps(runtime)


def test_the_rule_for_replies_is_above_the_drops_and_replicas_do_not_get_it():
    ran = []
    docker = DockerRuntime(runner=lambda argv, timeout, stdin: (ran.append(argv),
                                                                Result(0, ""))[1])

    docker.close_bridge("opaas-guard", 11500, replies=True)

    # Each is inserted at the top, so the last one in is the first one read.
    assert [argv[-1] for argv in ran] == ["DROP", "DROP", "ACCEPT"]
    assert ran[-1][-6:] == ["--ctstate", "ESTABLISHED", "--ctdir", "REPLY", "-j", "ACCEPT"]
    ran.clear()
    docker.close_bridge("opaas-engine", 11500)
    assert [argv[-1] for argv in ran] == ["DROP", "DROP"]


@pytest.mark.parametrize(("headers", "status"), [
    ({"Host": "127.0.0.1:8600"}, 200),
    ({"Host": "localhost:8600", "Origin": "http://localhost:8600"}, 200),
    ({"Host": "evil.example:8600"}, 403),
    ({"Host": "127.0.0.1:8600", "Origin": "https://evil.example"}, 403),
])
def test_a_page_in_a_browser_cannot_drive_the_agent_through_its_entry(project, monkeypatch,
                                                                      headers, status):
    contained = Contained(project)
    # The handler alone: nothing is bound and no request goes over a socket.
    monkeypatch.setattr(sentinel_proxy, "ThreadingHTTPServer", lambda address, handler: handler)
    handler_class = make_server(contained.proxy, "127.0.0.1", 8600,
                                entry_hosts=frozenset({"127.0.0.1:8600", "localhost:8600"}))
    handler = object.__new__(handler_class)
    handler.command, handler.path = "POST", "/task"
    handler.headers = {**headers, "Content-Length": "2"}
    handler.rfile, handler.wfile = io.BytesIO(b"{}"), io.BytesIO()
    answered = []
    handler.send_response = lambda code: answered.append(code)
    handler.send_error = lambda code, message=None: answered.append(code)
    handler.send_header = handler.end_headers = lambda *a: None

    handler.do_POST()

    assert answered == [status] and len(contained.sent) == (status == 200)


# -- the command

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "containment-helpdesk"


def command(tmp_path, monkeypatch, runtime: FakeRuntime, *extra: str):
    monkeypatch.setattr(sentinel_cli, "DockerRuntime", lambda name: runtime)
    monkeypatch.setattr(sentinel_cli, "PLATFORM", "linux")
    monkeypatch.setattr(sentinel_cli, "_wait_until_stopped",
                        lambda: (_ for _ in ()).throw(KeyboardInterrupt))
    monkeypatch.setattr(sentinel_cli, "Guard", functools.partial(Guard, serve=Listening(runtime)))
    return CliRunner().invoke(app, [
        "sentinel", "contain", str(EXAMPLE / "containment.json"), "--log",
        str(tmp_path / "events.jsonl"), "--queue", str(tmp_path / "queue"), *extra],
        env={"COLUMNS": "200"})


def test_the_example_starts_says_what_it_does_not_control_and_stops(tmp_path, monkeypatch):
    runtime = FakeRuntime()

    result = command(tmp_path, monkeypatch, runtime, "--policies",
                     str(EXAMPLE / "policies.json"))

    assert result.exit_code == 0, result.output
    assert "http://127.0.0.1:8600" in result.output and "2 policies" in result.output
    for line in NOT_CONTROLLED:
        assert line in result.output
    assert steps(runtime)[-2:] == ["down", "open"]
    services = runtime.documents[0]["services"]
    assert services["tools"]["volumes"][-1] == "tickets:/data"
    assert runtime.documents[0]["volumes"]["tickets"]["external"] is True


def test_without_policies_the_command_says_nothing_will_be_refused(tmp_path, monkeypatch):
    result = command(tmp_path, monkeypatch, FakeRuntime())

    assert result.exit_code == 0 and "none is refused" in result.output


def test_a_weaker_runtime_is_the_operators_choice_and_is_said(tmp_path, monkeypatch):
    runtime = FakeRuntime("runc")
    runtime.sandboxed = False

    result = command(tmp_path, monkeypatch, runtime, "--runtime", "runc")

    assert "is not gVisor" in result.output


def test_a_start_that_fails_is_told_and_exits_non_zero(tmp_path, monkeypatch):
    result = command(tmp_path, monkeypatch, FakeRuntime(fail="up"))

    assert result.exit_code == 1 and "did not start" in result.output
