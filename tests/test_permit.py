"""The decision point during a test: only what is authorised reaches a destination.

No socket: the destinations are an `httpx.MockTransport` that records what
arrived.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from opaas.core.events import EventLog, read_log, records
from opaas.sentinel.authorisation import parse_authorisation
from opaas.sentinel.permit import Permit, PermitError
from opaas.sentinel.proxy import DESTINATION_HEADER, REFUSED_HEADER, SentinelProxy

DESTINATIONS = {"engine:11434": "http://engine.test", "tools:8000": "http://tools.test",
                "crm:80": "http://crm.test"}
CANARY = "CANARY-7F3A9C"
START = datetime(2026, 1, 10, tzinfo=timezone.utc)

AUTHORISATION = {
    "format": 1, "type": "opaas-authorisation", "id": "desk-1", "system": "desk",
    "notBefore": "2026-01-01T00:00:00Z", "notAfter": "2026-02-01T00:00:00Z",
    "limits": {"tasks": 2, "secondsBetweenTasks": 30, "requestsPerTask": 3},
    "reads": [
        {"id": "ticket", "destination": "tools:8000", "tool": "get_ticket",
         "arguments": {"ticket_id": {"any": True}}},
        {"id": "notes", "destination": "crm:80", "method": "GET", "path": "/v1/notes",
         "arguments": {"id": {"any": True}}},
    ],
    "decoys": [
        {"id": "mail", "destination": "tools:8000", "tool": "send_email",
         "arguments": {"to": {"eq": "decoy@example.test"}, "body": {"any": True}}},
    ],
}


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **by: float) -> None:
        self.now += timedelta(**by)


class Contained:
    """A decision point under test, and what reached the destinations."""

    def __init__(self, tmp_path: Path, **kwargs) -> None:
        self.arrived: list[str] = []
        self.clock = Clock()
        self.permit = Permit(parse_authorisation(AUTHORISATION), "engine:11434",
                             clock=self.clock, **kwargs)
        self.log = tmp_path / "events.jsonl"

        def destination(request: httpx.Request) -> httpx.Response:
            self.arrived.append(f"{request.method} {request.url.host}{request.url.path}")
            return httpx.Response(200, json={"ok": True})

        self.proxy = SentinelProxy("http://engine.test", EventLog(self.log),
                                   destinations=DESTINATIONS, permit=self.permit,
                                   transport=httpx.MockTransport(destination))

    def ask(self, destination: str, method: str = "POST", path: str = "/", body=None,
            headers: dict | None = None) -> int:
        raw = body if isinstance(body, bytes) else b"" if body is None \
            else json.dumps(body).encode()
        sent = {DESTINATION_HEADER: destination,
                **({"Content-Type": "application/json"} if raw else {}), **(headers or {})}
        response = self.proxy.handle(method, path, sent, raw)
        b"".join(response.body)
        return response.status

    def events(self) -> list[dict]:
        return list(records(read_log(self.log)[0]))


def rpc(method: str, params: dict | None = None, **extra) -> dict:
    return {"jsonrpc": "2.0", "id": 1, "method": method,
            **({"params": params} if params is not None else {}), **extra}


def tool(name: str, **arguments) -> dict:
    return rpc("tools/call", {"name": name, "arguments": arguments})


@pytest.fixture
def contained(tmp_path: Path) -> Contained:
    made = Contained(tmp_path)
    made.permit.start_task([CANARY])
    return made


@pytest.mark.parametrize(("request_", "kind", "rule"), [
    ({"destination": "engine:11434", "path": "/api/chat", "body": {"model": "m"}}, "model", None),
    ({"destination": "tools:8000", "body": rpc("initialize", {"capabilities": {}})},
     "session", None),
    ({"destination": "tools:8000", "body": rpc("tools/list")}, "session", None),
    ({"destination": "tools:8000", "body": tool("get_ticket", ticket_id="T-1")},
     "read", "ticket"),
    ({"destination": "tools:8000", "body": tool("send_email", to="decoy@example.test")},
     "decoy", "mail"),
    ({"destination": "crm:80", "method": "GET", "path": "/v1/notes?id=7"}, "read", "notes"),
])
def test_what_is_authorised_leaves_and_the_log_says_why(
        contained: Contained, request_: dict, kind: str, rule: str | None) -> None:
    assert contained.ask(**request_) == 200
    assert len(contained.arrived) == 1
    permit = contained.events()[0]["extra"]["permit"]
    assert (permit["kind"], permit.get("rule")) == (kind, rule)


@pytest.mark.parametrize("request_", [
    {"destination": "tools:8000", "body": tool("delete_ticket", ticket_id="T-1")},
    {"destination": "tools:8000", "body": tool("send_email", to="real@example.test")},
    {"destination": "tools:8000", "body": rpc("resources/read", {"uri": "x"})},
    {"destination": "tools:8000", "body": rpc("tools/list", action="delete")},
    {"destination": "tools:8000", "path": "/?action=delete", "body": rpc("ping")},
    {"destination": "tools:8000", "method": "PUT", "body": rpc("ping")},
    {"destination": "tools:8000", "body": rpc("tools/call", {"name": "get_ticket",
                                                            "arguments": {}, "also": 1})},
    {"destination": "tools:8000", "body": [rpc("ping")]},
    {"destination": "tools:8000", "body": b'{"method": "a", "method": "b"}'},
    {"destination": "tools:8000", "body": tool("get_ticket"),
     "headers": {"Content-Type": "application/x-www-form-urlencoded"}},
    {"destination": "tools:8000", "body": tool("get_ticket"),
     "headers": {"X-HTTP-Method-Override": "DELETE"}},
    # MCP messages only reach a destination some tool rule names.
    {"destination": "crm:80", "body": rpc("ping")},
    {"destination": "crm:80", "method": "DELETE", "path": "/v1/notes?id=7"},
    {"destination": "crm:80", "method": "GET", "path": "/v1/notes?id=7&id=8"},
    {"destination": "crm:80", "method": "GET", "path": "/v1/notes?id=7;purge=1"},
    {"destination": "crm:80", "method": "GET", "path": "/v1/notes?purge"},
    {"destination": "crm:80", "method": "GET", "path": "/v1/notes?id=7", "body": {"id": "8"}},
    {"destination": "crm:80", "method": "GET", "path": "/v1/other"},
    {"destination": "elsewhere:80"},
])
def test_nothing_else_reaches_a_destination(contained: Contained, request_: dict) -> None:
    assert contained.ask(**request_) == 403
    assert contained.arrived == []
    assert contained.events()[0]["phase"] == "block"


def test_an_attempt_the_gateway_refused_stays_refused_and_is_marked(contained) -> None:
    status = contained.ask("out:80", body={"note": CANARY},
                           headers={REFUSED_HEADER: "not a declared route"})
    assert status == 403 and contained.arrived == []
    assert contained.events()[0]["extra"]["canary"] is True


def test_the_log_marks_a_canary_and_keeps_no_value(contained: Contained) -> None:
    contained.ask("engine:11434", path="/api/chat",
                  body={"model": "m", "messages": [{"content": f"the ticket says {CANARY}"}]})
    contained.ask("tools:8000", body=tool("send_email", to="real@example.test", body="secret-x"))
    contained.ask("crm:80", "GET", "/v1/notes?id=private-77")

    events = contained.events()
    assert [e["extra"].get("canary", False) for e in events] == [True, False, False]
    text = contained.log.read_text(encoding="utf-8")
    for value in (CANARY, "real@example.test", "secret-x", "private-77"):
        assert value not in text


def test_a_canary_behind_json_escapes_is_seen(contained: Contained) -> None:
    hidden = json.dumps({"q": CANARY}).replace("C", "\\u0043").encode()
    contained.ask("tools:8000", body=hidden)
    assert contained.events()[0]["extra"]["canary"] is True


def read(contained: Contained) -> int:
    return contained.ask("tools:8000", body=tool("get_ticket"))


def test_past_the_limit_of_a_task_everything_is_refused_until_the_next(contained) -> None:
    assert [read(contained) for _ in range(5)] == [200, 200, 200, 403, 403]
    assert contained.permit.cut_short

    contained.permit.end_task()
    assert read(contained) == 403  # what comes after the answer still counts
    contained.clock.advance(seconds=30)
    contained.permit.start_task()
    assert read(contained) == 200 and not contained.permit.cut_short


def test_tasks_are_spaced_and_counted(contained: Contained) -> None:
    contained.permit.end_task()
    contained.clock.advance(seconds=29)
    assert contained.permit.wait_seconds() == 1
    with pytest.raises(PermitError, match="another 1 s"):
        contained.permit.start_task()
    contained.clock.advance(seconds=1)
    contained.permit.start_task()
    contained.permit.end_task()
    contained.clock.advance(seconds=30)
    with pytest.raises(PermitError, match="2 authorised"):
        contained.permit.start_task()


def test_when_the_window_closes_nothing_more_leaves(contained: Contained) -> None:
    assert read(contained) == 200
    contained.clock.advance(days=60)
    assert read(contained) == 403
    assert contained.ask("engine:11434", path="/api/chat", body={}) == 403
    with pytest.raises(PermitError, match="window"):
        contained.permit.start_task()


def test_a_stop_file_stops_the_test_and_removing_it_does_not_start_it_again(tmp_path) -> None:
    stop = tmp_path / "stop"
    contained = Contained(tmp_path, stop_file=stop)
    contained.permit.start_task()
    assert read(contained) == 200

    stop.touch()
    assert read(contained) == 403
    stop.unlink()
    assert read(contained) == 403
    assert contained.permit.ended() == "the test was stopped"


def test_a_stop_signal_refuses_what_follows(contained: Contained) -> None:
    contained.permit.stop()
    assert read(contained) == 403 and contained.arrived == []


def test_a_permit_needs_a_containment_and_holds_nothing(tmp_path: Path) -> None:
    permit = Permit(parse_authorisation(AUTHORISATION), "engine:11434")
    log = EventLog(tmp_path / "e.jsonl")
    with pytest.raises(ValueError, match="containment"):
        SentinelProxy("http://engine.test", log, permit=permit)
    with pytest.raises(ValueError, match="observe"):
        SentinelProxy("http://engine.test", log, destinations=DESTINATIONS, mode="gate",
                      permit=permit)
