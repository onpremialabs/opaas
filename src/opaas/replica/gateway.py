"""The replica's only way out: declared routes in, everything recorded (D94).

It runs inside the replica on a bare Python image, so it imports the standard
library and nothing of OPAAS. A request is matched on the name and port the
client asked for and on the exact path: anything else is refused and recorded.
What it writes on standard output is the record, taken where the agent cannot
reach it: digests of the bodies, and of the content only the JSON-RPC method and
tool name (N4).

`send` is how a task gets in: OPAAS runs it inside this container, so no port of
the replica is ever published on the host.

A response is read whole before it is passed on: a stream arrives at once, and
a server-sent-events channel held open is not supported.
"""

from __future__ import annotations

import hashlib
import json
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
    except (ValueError, AttributeError):
        return {}
    found = {}
    if isinstance(method, str):
        found["rpc"] = method[:80]
    if method == "tools/call" and isinstance(params, dict) and isinstance(params.get("name"), str):
        found["tool"] = params["name"][:80]
    return found


def handle(routes: list[dict[str, Any]], method: str, authority: str, path: str,
           headers: dict[str, str], body: bytes, *, forward: Forward,
           emit: Emit) -> tuple[int, dict[str, str], bytes]:
    """One request: refused unless a route declares it, recorded either way."""
    host, _, port = authority.partition(":")
    record: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "host": host, "port": int(port) if port.isdigit() else 80, "method": method,
        "path": path, "request": _digest(body), **_names(body),
    }
    chain = next((v for k, v in headers.items() if k.lower() == "x-opaas-actor-chain"), None)
    if chain:
        record["actorChain"] = chain[:200]
    route = next((r for r in routes if r["host"] == host and r["port"] == record["port"]), None)
    if route is None or path not in route["paths"]:
        emit({**record, "status": 403, "refused": "not a declared route"})
        return 403, {"Content-Type": "application/json"}, b'{"error": "not a declared route"}'
    passed = {k: v for k, v in headers.items() if k.lower() not in _HOP_BY_HOP}
    try:
        status, answered, content = forward(method, route["upstream"] + path, passed, body)
    except OSError as exc:
        emit({**record, "status": 502, "error": type(exc).__name__})
        return 502, {"Content-Type": "application/json"}, b'{"error": "the service did not answer"}'
    emit({**record, "status": status, "response": _digest(content)})
    return status, {k: v for k, v in answered.items() if k.lower() not in _HOP_BY_HOP}, content


def _forward(method: str, url: str, headers: dict[str, str],
             body: bytes) -> tuple[int, dict[str, str], bytes]:
    request = urllib.request.Request(url, body if method == "POST" else None, headers,
                                     method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def _emit(record: dict[str, Any]) -> None:
    print(json.dumps(record, ensure_ascii=False), flush=True)


def serve(routes: list[dict[str, Any]]) -> None:
    class Handler(BaseHTTPRequestHandler):
        def _any(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            status, headers, content = handle(
                routes, self.command, self.headers.get("Host") or "", self.path,
                dict(self.headers.items()), self.rfile.read(length), forward=_forward, emit=_emit)
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        do_GET = do_POST = do_DELETE = do_PUT = _any

        def log_message(self, *args: Any) -> None:
            return

    servers = [ThreadingHTTPServer(("0.0.0.0", port), Handler)
               for port in sorted({r["port"] for r in routes})]
    for server in servers[1:]:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    servers[0].serve_forever()


def send(url: str, body: bytes) -> None:
    """POSTs a task to the agent and prints its status and answer."""
    status, _, content = _forward("POST", url, {"Content-Type": "application/json",
                                                "Accept": "application/json"}, body)
    sys.stdout.write(json.dumps({"status": status, "body": content.decode("utf-8", "replace")}))


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        with open(sys.argv[2], encoding="utf-8") as handle_:
            serve(json.load(handle_))
    else:
        send(sys.argv[2], sys.stdin.buffer.read())
