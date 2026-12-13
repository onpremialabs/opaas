"""A containment: its manifest, its confinement and where each request is decided.

No Docker and no socket: documents are written, and the upstream is injected.
"""

from __future__ import annotations

import gzip
import io
import json
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path

import httpx
import pytest

from opaas.core.events import EventLog, read_log, records, verify_chain
from opaas.core.policy import load_policies
from opaas.replica import ReplicaError, compose, containment, gateway
from opaas.sentinel.proxy import DESTINATION_HEADER, REFUSED_HEADER, SentinelProxy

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
