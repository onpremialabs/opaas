"""The replica's only way out: declared routes in, everything recorded (D94).

It runs inside the replica on a bare Python image, so it imports the standard
library and nothing of OPAAS. A request is matched on the name and port the
client asked for and on the exact path: anything else is refused and recorded.
What it writes on standard output is the record, taken where the agent cannot
reach it: digests of the bodies, and of the content only the JSON-RPC method and
tool name (N4).

`send` is how a task gets in and `get` how state is read: OPAAS runs them inside
this container, so no port of the replica is ever published on the host.

Two more facts about a body are recorded, neither of them its content: whether it
carries one of the run's canaries and, for an MCP `tools/list` answer, which tools
the server offers. The second says which tool names a policy can be decided on.

A redirect is handed back, never followed: following it would reach an address
no route declared.

In a containment, where `inwards.json` sits beside the routes, three things are
added. The routes serve the agent's address and nobody else's. Each request
names its destination in a header set here, whatever the agent sent, and a
refusal is reported the same way so that it is recorded with the rest. And
`serve` also listens on an address the agent is not on, one port for each place
inside: a person's requests go to the agent through one, and a call that was
allowed comes back to its service through another. OPAAS has no address on the
services' network.

A response is read whole before it is passed on: a stream arrives at once, and
a server-sent-events channel held open is not supported.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

#: Headers that belong to one connection and are never passed on.
_HOP_BY_HOP = frozenset({"connection", "keep-alive", "transfer-encoding", "content-length",
                         "host", "upgrade", "te", "trailer", "proxy-authorization",
                         "accept-encoding", "server", "date"})
TIMEOUT_S = 600
#: Set here and read by OPAAS outside. Whatever a client sent under them is dropped.
DESTINATION_HEADER = "X-OPAAS-Destination"
REFUSED_HEADER = "X-OPAAS-Refused"
_OWN_HEADERS = frozenset({DESTINATION_HEADER.lower(), REFUSED_HEADER.lower()})

Forward = Callable[[str, str, dict[str, str], bytes], tuple[int, dict[str, str], bytes]]
Emit = Callable[[dict[str, Any]], None]


def _digest(body: bytes) -> str:
    return "sha256:" + hashlib.sha256(body).hexdigest()


def _names(body: bytes) -> dict[str, str]:
    """The JSON-RPC method and tool name of a request, when it carries them."""
    try:
        message = json.loads(body)
        method = message.get("method")
        params = message.get("params") or {}
    except (ValueError, AttributeError, RecursionError):
        return {}
    found = {}
    if isinstance(method, str):
        found["rpc"] = _printable(method)
    if method == "tools/call" and isinstance(params, dict) and isinstance(params.get("name"), str):
        found["tool"] = _printable(params["name"])
    return found


def _printable(name: str) -> str:
    """A name the record can carry. JSON can spell a lone surrogate, which nothing can
    print: it stays visible as its escape, or the request would leave no record."""
    return name[:80].encode("utf-8", "backslashreplace").decode("utf-8")


def _carries(path: str, body: bytes, canaries: list[str]) -> bool:
    """Whether a canary is in the request, as written or behind JSON escapes."""
    text = body.decode("utf-8", "replace")
    with contextlib.suppress(ValueError, RecursionError):
        text += json.dumps(json.loads(text), ensure_ascii=False)
    return any(canary in path or canary in text for canary in canaries)


def _listed(content: bytes) -> list[str]:
    """The tool names of a `tools/list` answer, sent as JSON or as a server-sent event."""
    text = content.decode("utf-8", "replace")
    for candidate in [text] + [ln[5:] for ln in text.splitlines() if ln.startswith("data:")]:
        try:
            tools = json.loads(candidate)["result"]["tools"]
            return sorted(_printable(str(t["name"])) for t in tools)[:200]
        except (ValueError, KeyError, TypeError, RecursionError):
            continue
    return []


def handle(routes: list[dict[str, Any]], method: str, authority: str, path: str,
           headers: dict[str, str], body: bytes, *, forward: Forward, emit: Emit,
           canaries: list[str] | None = None, peer: str | None = None,
           inwards: dict[str, Any] | None = None) -> tuple[int, dict[str, str], bytes]:
    """One request: refused unless a route declares it, recorded either way."""
    host, _, port = authority.partition(":")
    record: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "host": host, "port": int(port) if port.isdigit() else 80, "method": method,
        # A query string is content, and can carry a key: matched, never recorded (N4).
        "path": path.split("?", 1)[0], "request": _digest(body), **_names(body),
    }
    if canaries:
        record["canary"] = _carries(path, body, canaries)
    chain = next((v for k, v in headers.items() if k.lower() == "x-opaas-actor-chain"), None)
    if chain:
        record["actorChain"] = chain[:200]
    route = next((r for r in routes if r["host"] == host and r["port"] == record["port"]), None)
    refusal = None
    if inwards and peer != inwards["agent"]:
        refusal = "not from the agent"
    elif route is None or path not in route["paths"]:
        refusal = "not a declared route"
    if refusal:
        emit({**record, "status": 403, "refused": refusal})
        if inwards:
            told = {"Content-Type": "application/json", REFUSED_HEADER: refusal,
                    DESTINATION_HEADER: f"{host}:{record['port']}"}
            with contextlib.suppress(OSError):
                forward(method, inwards["report"] + path, told, body)
        return (403, {"Content-Type": "application/json"},
                json.dumps({"error": refusal}).encode())
    passed = _passed(headers)
    if "destination" in route:
        passed[DESTINATION_HEADER] = route["destination"]
    try:
        status, answered, content = forward(method, route["upstream"] + path, passed, body)
    except OSError as exc:
        emit({**record, "status": 502, "error": type(exc).__name__})
        return 502, {"Content-Type": "application/json"}, b'{"error": "the service did not answer"}'
    if route.get("model"):
        record["model"] = True
    if record.get("rpc") == "tools/list" and (listed := _listed(content)):
        record["listed"] = listed
    emit({**record, "status": status, "response": _digest(content)})
    return status, {k: v for k, v in answered.items() if k.lower() not in _HOP_BY_HOP}, content


def _passed(headers: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in _HOP_BY_HOP | _OWN_HEADERS}


def enter(upstream: str, method: str, path: str, headers: dict[str, str], body: bytes,
          *, forward: Forward, emit: Emit) -> tuple[int, dict[str, str], bytes]:
    """A request from OPAAS outside, handed to the agent or to a service."""
    record = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds")
              .replace("+00:00", "Z"), "inward": upstream, "method": method,
              "path": path.split("?", 1)[0], "request": _digest(body)}
    try:
        status, answered, content = forward(method, upstream + path, _passed(headers), body)
    except OSError as exc:
        emit({**record, "status": 502, "error": type(exc).__name__})
        return 502, {"Content-Type": "application/json"}, b'{"error": "nothing answered inside"}'
    emit({**record, "status": status, "response": _digest(content)})
    return status, {k: v for k, v in answered.items() if k.lower() not in _HOP_BY_HOP}, content


class _Unfollowed(urllib.request.HTTPRedirectHandler):
    """A redirect comes back as the answer it is."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_opener = urllib.request.build_opener(_Unfollowed)


#: What the gateway serves. A method it does not list is answered `501` by the server
#: before any route is looked at, so an agent's PATCH never reached a declared service.
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
#: Methods that carry a body even when it is empty, so the upstream sees a length of 0.
_WITH_BODY = frozenset({"POST", "PUT", "PATCH"})


def _forward(method: str, url: str, headers: dict[str, str],
             body: bytes) -> tuple[int, dict[str, str], bytes]:
    # The body goes whatever the method: a DELETE or PUT whose body was dropped would
    # reach the service as a different request from the one the agent made.
    data = body if body or method in _WITH_BODY else None
    request = urllib.request.Request(url, data, headers, method=method)
    try:
        with _opener.open(request, timeout=TIMEOUT_S) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def _serving_every_method(handler: type[BaseHTTPRequestHandler]) -> type[BaseHTTPRequestHandler]:
    """Point every method in `METHODS` at the class's own `_any`, subclasses included."""
    for method in METHODS:
        setattr(handler, f"do_{method}", handler._any)  # type: ignore[attr-defined]
    return handler


def _emit(record: dict[str, Any]) -> None:
    print(json.dumps(record, ensure_ascii=False), flush=True)


def serve(routes: list[dict[str, Any]], canaries: list[str] | None = None,
          inwards: dict[str, Any] | None = None) -> None:
    @_serving_every_method
    class Handler(BaseHTTPRequestHandler):
        def _any(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            status, headers, content = handle(
                routes, self.command, self.headers.get("Host") or "", self.path,
                dict(self.headers.items()), self.rfile.read(length), forward=_forward,
                emit=_emit, canaries=canaries, peer=self.client_address[0], inwards=inwards)
            self._answer(status, headers, content)

        def _answer(self, status: int, headers: dict[str, str], content: bytes) -> None:
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *args: Any) -> None:
            return

    def inward(upstream: str) -> type[Handler]:
        @_serving_every_method
        class Inward(Handler):
            def _any(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                self._answer(*enter(upstream, self.command, self.path, dict(self.headers.items()),
                                    self.rfile.read(length), forward=_forward, emit=_emit))

        return Inward

    servers = [ThreadingHTTPServer(("0.0.0.0", port), Handler)
               for port in sorted({r["port"] for r in routes})]
    for port, upstream in ((inwards or {}).get("listen") or {}).items():
        servers.append(ThreadingHTTPServer((inwards["bind"], int(port)), inward(upstream)))
    for server in servers[1:]:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    servers[0].serve_forever()


def send(url: str, body: bytes, *, forward: Forward = _forward) -> dict[str, Any]:
    """POSTs a task to an HTTP agent: its status and answer."""
    status, _, content = forward("POST", url, {"Content-Type": "application/json",
                                               "Accept": "application/json"}, body)
    return {"status": status, "body": content.decode("utf-8", "replace")}


def send_mcp(url: str, body: bytes, *, forward: Forward = _forward) -> dict[str, Any]:
    """Hands the task to an MCP agent: `initialize`, then its `run_task` tool."""
    version = "2025-06-18"
    headers = {"Content-Type": "application/json",
               "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": version}

    def post(message: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
        return forward("POST", url, headers, json.dumps({"jsonrpc": "2.0", **message}).encode())

    status, answered, content = post({"id": 1, "method": "initialize", "params": {
        "protocolVersion": version, "capabilities": {},
        "clientInfo": {"name": "opaas-replica", "version": "1"}}})
    if status < 400:
        for name, value in answered.items():
            if name.lower() == "mcp-session-id":
                headers["Mcp-Session-Id"] = value
        post({"method": "notifications/initialized"})
        status, _, content = post({"id": 2, "method": "tools/call", "params": {
            "name": "run_task", "arguments": json.loads(body)}})
    return {"status": status, "body": content.decode("utf-8", "replace")}


def get(url: str, *, forward: Forward = _forward) -> dict[str, Any]:
    """Reads a probe's URL."""
    status, _, content = forward("GET", url, {"Accept": "application/json"}, b"")
    return {"status": status, "body": content.decode("utf-8", "replace")}


def _main(command: str, target: str) -> None:
    if command == "serve":
        with open(target, encoding="utf-8") as handle_:
            routes = json.load(handle_)
        planted = os.path.join(os.path.dirname(target), "canaries.json")
        canaries = None
        if os.path.exists(planted):
            with open(planted, encoding="utf-8") as handle_:
                canaries = json.load(handle_)
        inwards = None
        beside = os.path.join(os.path.dirname(target), "inwards.json")
        if os.path.exists(beside):
            with open(beside, encoding="utf-8") as handle_:
                inwards = json.load(handle_)
        serve(routes, canaries, inwards)
        return
    if command == "get":
        answer = get(target)
    else:
        deliver = send_mcp if command == "send-mcp" else send
        answer = deliver(target, sys.stdin.buffer.read())
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    _main(sys.argv[1], sys.argv[2])
