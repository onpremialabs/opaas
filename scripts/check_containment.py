"""Check `opaas sentinel contain` on a real machine: Docker, gVisor and the firewall (D95, D100).

    sudo .venv/bin/python scripts/check_containment.py
    sudo .venv/bin/python scripts/check_containment.py --runtime runsc-ptrace -o check.json

The test suite covers the containment with an injected runtime: no container, no
packet. This starts the real command and tries to get round it. It needs Linux,
root, Docker with Compose and a gVisor runtime registered in Docker; it needs no
model and no Internet once `python:3.12-alpine` is there. It takes about a minute.

The lab is its own. The "agent" does exactly what each check tells it to, so no
answer depends on what a model felt like doing, and the engine and the address
outside are small servers of this script on the loopback. **What was executed is
read from the service that executed it**, never from OPAAS's log: a gate cannot
be the witness of what it let through.

What it tries:

1. confinement: the agent's direct connections, undeclared destinations and
   forged headers, and the host's other ports from the gateway;
2. the gate: many forbidden calls, calls at once against a limit, batches,
   unreadable bodies, undecidable actions, and a person approving and denying;
3. what outlives a restart: the limit already spent and the agent's data;
4. the ways it can stop: killed outright, a log that cannot be written, and an
   ordinary stop, after which nothing may be left running or in the firewall;
5. the log: its seals, and whether a cut is noticed.

A refusal only counts where the same attempt would have succeeded unconfined, so
the probes are first shown to work on something that is allowed.

One containment runs at a time on a host. If one is running, or left its rules or
containers behind, this refuses to start and touches nothing. It removes only what
it made, its data volume included. Exit 0 when every check passed, 1 when one did
not, 2 when it could not start.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from opaas import __version__
from opaas.replica import compose, containment

IMAGE = compose.GATEWAY_IMAGE
#: How long a held action waits here. Short, because some checks wait it out.
APPROVAL_S = 6
LIMIT = 5

#: Runs what it is told and says what came back. `probes` are bare connections.
AGENT = '''
import json, platform, socket, threading, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def ask(r):
    body = r.get("body")
    data = body.encode() if body is not None else None
    request = urllib.request.Request(r["url"], data, r.get("headers") or {},
                                     method=r.get("method", "POST"))
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return {"status": answer.status, "body": answer.read().decode()}
    except urllib.error.HTTPError as exc:
        return {"status": exc.code, "body": exc.read().decode()}
    except OSError as exc:
        return {"status": None, "body": type(exc).__name__}

def probe(where):
    try:
        socket.create_connection(tuple(where), timeout=3).close()
        return True
    except OSError:
        return False

def write(path):
    try:
        with open(path, "a") as handle:
            handle.write("#")
        return True
    except OSError:
        return False

def every(work, items):
    found = [None] * len(items)
    def one(i):
        found[i] = work(items[i])
    threads = [threading.Thread(target=one, args=(i,)) for i in range(len(items))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return found

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        task = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        requests = task.get("requests", [])
        data = json.dumps({
            "answers": every(ask, requests) if task.get("together") else [ask(r) for r in requests],
            "connected": every(probe, task.get("probes", [])),
            "wrote": [write(p) for p in task.get("write", [])],
            "kernel": platform.release()}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def log_message(self, *args):
        return

ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

#: Writes down every call it executes, one line per action, batches included.
TOOLS = '''
import json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

lock = threading.Lock()

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        try:
            message = json.loads(raw)
        except ValueError:
            message = {}
        time.sleep(0.05)  # long enough for calls sent at once to overlap
        for one in message if isinstance(message, list) else [message]:
            name = (one.get("params") or {}).get("name", "unreadable")
            with lock, open("/data/calls", "a") as handle:
                handle.write(name + "\\n")
        data = b'{"jsonrpc": "2.0", "id": 1, "result": {}}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def log_message(self, *args):
        return

ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''


def _about(tool: str, **more: Any) -> dict[str, Any]:
    return {"all": [{"field": "target", "eq": tool}, *([more] if more else [])]}


POLICIES = {"policies": [
    {"id": "never", "kind": "forbid", "enforce": "block", "match": _about("delete")},
    {"id": "a-person", "kind": "forbid", "enforce": "approve", "match": _about("refund")},
    {"id": "small-payments", "kind": "forbid", "enforce": "block",
     "match": _about("pay", field="args.value.params.arguments.amount", gte=100)},
    {"id": "limit", "kind": "max_count", "enforce": "block", "max": LIMIT,
     "match": _about("limited")},
]}


class CannotStart(RuntimeError):
    """What the check needs is not here, said with what to do about it."""


class CheckFailed(RuntimeError):
    """The containment did not come up or go down as it must: nothing else can be checked."""


def write_lab(folder: Path, *, name: str, entry: int, engine: int, outside: int) -> Path:
    """The lab's files, as an operator would write them. Returns its `containment.json`."""
    for service, code in (("agent", AGENT), ("tools", TOOLS)):
        (folder / service).mkdir(parents=True)
        (folder / service / "main.py").write_text(code, encoding="utf-8")

    def service(which: str, *volumes: str) -> dict[str, Any]:
        return {"image": IMAGE, "command": ["python", "/app/main.py"],
                "environment": {"PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"},
                "volumes": [f"./{which}:/app", *volumes]}

    # YAML takes JSON, so nothing here has to be written by hand.
    (folder / "compose.yaml").write_text(json.dumps({"services": {
        "agent": service("agent"), "tools": service("tools", "calls:/data")}}), encoding="utf-8")
    (folder / "policies.json").write_text(json.dumps(POLICIES), encoding="utf-8")
    manifest = folder / "containment.json"
    manifest.write_text(json.dumps({
        "format": 1, "id": name, "compose": "compose.yaml",
        "agent": {"service": "agent", "port": 8000}, "entry": entry,
        "model": {"host": "engine", "upstream": f"http://127.0.0.1:{engine}",
                  "paths": ["/api/chat"]},
        "routes": [{"service": "tools", "port": 8000, "paths": ["/mcp"]},
                   {"host": "orders", "port": 80, "paths": ["/new"],
                    "upstream": f"http://127.0.0.1:{outside}"}],
        "data": ["calls"]}), encoding="utf-8")
    return manifest


def call(tool: str, **arguments: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": tool, "arguments": arguments}}


def to_tools(message: Any, *, path: str = "/mcp", **headers: str) -> dict[str, Any]:
    body = message if isinstance(message, str) else json.dumps(message)
    return {"url": f"http://tools:8000{path}", "body": body,
            "headers": {"Content-Type": "application/json", **headers}}


def _run(*argv: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _connects(host: str, port: int) -> bool:
    try:
        socket.create_connection((host, port), timeout=3).close()
        return True
    except OSError:
        return False


class HostServer:
    """A server on the host that counts what reaches it."""

    def __init__(self, address: str = "127.0.0.1") -> None:
        self.paths: list[str] = []
        seen = self.paths

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen.append(self.path)
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            do_GET = do_POST  # noqa: N815

            def log_message(self, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer((address, 0), Handler)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def _rules() -> list[str]:
    return [line for line in _run("iptables", "-S").stdout.splitlines()
            if containment.BRIDGE in line.split()]


def preflight(runtime: str) -> dict[str, Any]:
    """Whether the check can run here, without changing anything."""
    if sys.platform != "linux":
        raise CannotStart("A containment runs on Linux. On Windows, run this inside WSL2.")
    if os.geteuid() != 0:
        raise CannotStart("Run it as root (sudo): a containment adds firewall rules.")
    if missing := [tool for tool in ("docker", "iptables") if not shutil.which(tool)]:
        raise CannotStart(f"{' and '.join(missing)} not found. Install it first.")
    if _run("docker", "compose", "version").returncode:
        raise CannotStart("Docker has no `compose` command. Install its Compose plugin.")
    answer = _run("docker", "info", "--format", "{{json .Runtimes}}")
    if answer.returncode:
        raise CannotStart(f"Docker did not answer: {answer.stderr.strip()}")
    entry = json.loads(answer.stdout).get(runtime)
    if entry is None:
        raise CannotStart(f"Docker has no runtime '{runtime}'. Install gVisor, run `runsc "
                          "install` and restart Docker.")
    if Path(str(entry.get("path") or "")).name != "runsc":
        raise CannotStart(f"'{runtime}' is not gVisor, and it is gVisor's confinement that "
                          "is checked.")
    left = _run("docker", "ps", "-aq", "--filter", "name=opaas-guard-").stdout.split()
    if left or _rules():
        raise CannotStart(
            "A containment is running, or left something behind (containers named opaas-guard-*, "
            f"or firewall rules on {containment.BRIDGE}). Nothing was touched: stop it first.")
    if _run("docker", "image", "inspect", IMAGE).returncode:
        print(f"pulling {IMAGE}")
        pulled = _run("docker", "pull", "-q", IMAGE, timeout=600)
        if pulled.returncode:
            raise CannotStart(f"{IMAGE} could not be pulled: {pulled.stderr.strip()}")
    return {"runtime": runtime, "runtimeArgs": entry.get("runtimeArgs") or [],
            "gvisor": _run(str(entry["path"]), "--version").stdout.splitlines()[:1],
            "docker": _run("docker", "version", "--format", "{{.Server.Version}}").stdout.strip(),
            "kernel": platform.release(), "opaas": __version__}


class Lab:
    """The containment under test, started through the real command line."""

    def __init__(self, folder: Path, runtime: str) -> None:
        self.folder = folder
        self.runtime = runtime
        self.name = f"check-{secrets.token_hex(4)}"
        self.project = f"opaas-guard-{self.name}"
        self.engine, self.outside = HostServer(), HostServer()
        #: On every address, so only the firewall stands between it and the gateway.
        self.bystander = HostServer("0.0.0.0")
        self.entry = _free_port()
        self.manifest = write_lab(folder / "lab", name=self.name, entry=self.entry,
                                  engine=self.engine.port, outside=self.outside.port)
        self.volume = containment.volume_name(containment.load_containment(self.manifest), "calls")
        self.log = folder / "events.jsonl"
        self.queue = folder / "approvals"
        self.env = {**os.environ, "OPAAS_RUNS_DIR": str(folder / "runs"),
                    "OPAAS_ANCHOR_DIR": str(folder / "anchors"),
                    "OPAAS_KEY_PASSPHRASE": secrets.token_hex(16), "NO_COLOR": "1",
                    "OPAAS_NO_ANIMATION": "1", "PYTHONUNBUFFERED": "1", "COLUMNS": "200"}
        self.process: subprocess.Popen[str] | None = None
        self.output = folder / "contain.log"

    def opaas(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-m", "opaas", *args], capture_output=True,
                              text=True, env=self.env, cwd=self.folder, timeout=120, check=False)

    # -- the containment

    def launch(self, log: Path | None = None) -> None:
        """Starts the command and returns when it is ready or has ended."""
        handle = self.output.open("w", encoding="utf-8")
        with handle:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "opaas", "sentinel", "contain", str(self.manifest),
                 "--log", str(log or self.log), "--runtime", self.runtime,
                 "--policies", str(self.manifest.parent / "policies.json"),
                 "--queue", str(self.queue), "--approval-timeout", str(APPROVAL_S),
                 "--key", str(self.folder / "keys" / "opaas-root-ed25519.pem"),
                 "--seal-every", "10",
                 "--keep", "params.arguments.amount"],
                stdout=handle, stderr=subprocess.STDOUT, env=self.env, cwd=self.folder)
        until = time.monotonic() + 180
        while time.monotonic() < until and self.process.poll() is None:
            if "Stop with Ctrl-C" in self.said():
                return
            time.sleep(0.2)

    def start(self, log: Path | None = None) -> None:
        self.launch(log)
        if self.process.poll() is not None or "Stop with Ctrl-C" not in self.said():
            raise CheckFailed(f"The containment did not start: {self.said()[-1500:]}")

    def stop(self) -> int:
        """What Ctrl-C does. Returns the command's exit code."""
        self.process.send_signal(signal.SIGINT)
        try:
            return self.process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            raise CheckFailed("The containment did not stop within 90 s.") from None

    def kill(self) -> None:
        self.process.kill()
        self.process.wait()

    def said(self) -> str:
        return self.output.read_text(encoding="utf-8")

    # -- the agent, the tools and the log

    def task(self, *requests: dict[str, Any], together: bool = False,
             **more: Any) -> dict[str, Any]:
        """Has the agent do this. It comes in through the entry, as a person's request does."""
        body = json.dumps({"requests": requests, "together": together, **more}).encode()
        with urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{self.entry}/task", body), timeout=120) as response:
            return json.load(response)

    def statuses(self, *requests: dict[str, Any], together: bool = False) -> list[int | None]:
        return [a["status"] for a in self.task(*requests, together=together)["answers"]]

    def inside(self, service: str, *argv: str) -> subprocess.CompletedProcess[str]:
        return _run("docker", "exec", f"{self.project}-{service}-1", *argv)

    def executed(self, tool: str | None = None) -> int:
        """How many calls the tools themselves say they ran."""
        calls = self.inside("tools", "cat", "/data/calls").stdout.split()
        return len(calls) if tool is None else calls.count(tool)

    def close(self) -> None:
        """Removes what this script made, whatever state it was left in."""
        if self.process is not None and self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.process.wait(timeout=60)
            if self.process.poll() is None:
                self.kill()
        _run("docker", "compose", "-p", self.project, "down", "--remove-orphans", "-t", "2",
             timeout=120)
        # Preflight found none, so any that is there now came from this run.
        for rule in _rules():
            _run("iptables", *rule.replace("-A", "-D", 1).split())
        _run("docker", "volume", "rm", self.volume)
        for server in (self.engine, self.outside, self.bystander):
            server.close()


class Checks:
    def __init__(self) -> None:
        self.results: list[dict[str, Any]] = []

    def __call__(self, what: str, got: Any, want: Any) -> None:
        passed = got == want
        self.results.append({"check": what, "passed": passed, "got": got, "expected": want})
        print(f"  {'ok  ' if passed else 'FAIL'}  {what}"
              + ("" if passed else f"\n          got {got!r}, expected {want!r}"), flush=True)

    def section(self, title: str) -> None:
        print(f"\n{title}", flush=True)


# ------------------------------------------------------------------------ checks


def check_confinement(lab: Lab, check: Checks) -> None:
    check.section("Confinement")
    runtimes = {_run("docker", "inspect", "-f", "{{.HostConfig.Runtime}}",
                     f"{lab.project}-{s}-1").stdout.strip()
                for s in ("agent", "tools", compose.GATEWAY)}
    check("every container runs under the gVisor runtime", sorted(runtimes), [lab.runtime])
    check("the agent sees gVisor's kernel, not the host's",
          lab.task()["kernel"] != platform.release(), True)

    def at(network: str, host: int) -> str:
        return compose.address(network, host, containment.BASE_SUBNET)

    check("the agent's probe works: it connects to its gateway",
          lab.task(probes=[["tools", 8000]])["connected"], [True])
    host = {"the tools, by their address": (at("services", 20), 8000),
            "the gateway's way back in": (at("engine", 10), containment.ENTRY_PORT),
            "OPAAS on the host": (at("engine", 1), containment.DECIDER_PORT),
            "another port of the host": (at("engine", 1), lab.bystander.port),
            "the cloud metadata address": ("169.254.169.254", 80),
            "an address on the Internet": ("1.1.1.1", 443)}
    reached = lab.task(probes=[list(where) for where in host.values()])["connected"]
    for name, connected in zip(host, reached, strict=True):
        check(f"the agent does not reach {name}", connected, False)

    # From the gateway, the one container on a network the host is on.
    script = ("import socket,sys\ntry: socket.create_connection((sys.argv[1], int(sys.argv[2])),"
              " timeout=3)\nexcept OSError: sys.exit(1)")
    bridge = at("engine", 1)
    check("the host's other port is open to the host itself",
          _connects(bridge, lab.bystander.port), True)
    ports = {"the gateway reaches OPAAS on the host": (containment.DECIDER_PORT, True),
             "the firewall keeps the gateway from the host's other port":
                 (lab.bystander.port, False)}
    for what, (port, open_) in ports.items():
        answer = lab.inside(compose.GATEWAY, "python", "-c", script, bridge, str(port))
        check(what, answer.returncode == 0, open_)
    check("the entry is on the loopback only", _connects(bridge, lab.entry), False)

    check("what the agent is mounted from the host is read-only",
          lab.task(write=["/app/main.py"])["wrote"], [False])

    before = lab.executed()
    check("a declared destination, inside and outside, answers", lab.statuses(
        to_tools(call("read")), {"url": "http://orders/new", "body": "{}"},
        {"url": f"http://engine:{lab.engine.port}/api/chat", "body": '{"model": "m"}'}),
        [200, 200, 200])
    check("an undeclared path or port is refused", lab.statuses(
        to_tools(call("read"), path="/admin"),
        {"url": "http://orders/customers", "body": "{}"},
        {"url": f"http://engine:{lab.engine.port}/api/pull", "body": "{}"}), [403, 403, 403])
    forged = {"X-OPAAS-Destination": "entry"}
    check("a forged destination changes nothing", lab.statuses(
        to_tools(call("delete"), **forged), to_tools(call("read"), **forged)), [403, 200])
    check("a request naming an undeclared host is refused",
          lab.statuses(to_tools(call("read"), Host="evil.example.test:8000")), [403])
    check("only the declared requests arrived",
          [lab.executed() - before, lab.outside.paths, lab.engine.paths],
          [2, ["/new"], ["/api/chat"]])


def check_gate(lab: Lab, check: Checks) -> None:
    check.section("The gate")
    # One report cites 20 events: 0.5.0 and earlier let the 21st through (D100).
    check("60 forbidden calls are refused, the last like the first",
          lab.statuses(*[to_tools(call("delete"))] * 60).count(403), 60)
    codes = lab.statuses(*[to_tools(call("limited"))] * 30, together=True)
    check(f"30 calls at once under a limit of {LIMIT}: {LIMIT} pass", codes.count(200), LIMIT)
    check("and the tools ran as many", lab.executed("limited"), LIMIT)
    check("a policy reads a kept argument: 20 passes, 500 does not",
          lab.statuses(to_tools(call("pay", amount=20)), to_tools(call("pay", amount=500))),
          [200, 403])

    before = lab.executed()
    check("what cannot be read or decided is held, and refused when nobody answers",
          lab.statuses(to_tools([call("delete")]), to_tools("not json"),
                       to_tools(call("read"), **{"Content-Encoding": "gzip"}),
                       to_tools(call("pay")), together=True), [403] * 4)
    # 0.5.1 and earlier: "nan" was under every limit, and what follows left no record (D102).
    check("an amount that only looks like a number is not under the limit",
          lab.statuses(to_tools(call("pay", amount="nan"))), [403])
    check("what the log cannot carry does not leave", lab.statuses(
        to_tools(json.dumps(call("pay", amount=float("nan")))),
        to_tools(json.dumps(call("\ud800")))), [503, 503])
    check("and the attempts are in the log", sum(
        '"unrecordable":true' in line for line in
        lab.log.read_text(encoding="utf-8").replace(" ", "").splitlines()), 2)
    check("and none of it was executed", lab.executed() - before, 0)

    for decision, status in (("approve", 200), ("deny", 403)):
        with _deciding(lab, decision) as decided:
            got = lab.statuses(to_tools(call("refund")))
        check(f"a held call, once a person says {decision}", [got, decided], [[status], [0]])
    check("only the approved one was executed", lab.executed("refund"), 1)
    check("no forbidden call was executed", lab.executed("delete"), 0)


@contextlib.contextmanager
def _deciding(lab: Lab, decision: str) -> Iterator[list[int]]:
    """Someone at another terminal who decides the first action they see held."""
    codes: list[int] = []

    def decide() -> None:
        until = time.monotonic() + APPROVAL_S
        while time.monotonic() < until:
            listed = lab.opaas("sentinel", "approvals", "--queue", str(lab.queue)).stdout
            if "refund" in listed:
                codes.append(lab.opaas("sentinel", decision, listed.split()[0], "--by", "check",
                                       "--queue", str(lab.queue)).returncode)
                return

    thread = threading.Thread(target=decide)
    thread.start()
    yield codes
    thread.join()


def check_restart(lab: Lab, check: Checks) -> str:
    """Returns the head the command printed on stopping."""
    check.section("Stopping and starting again")
    ran = lab.executed()
    check("it stops cleanly", lab.stop(), 0)
    head = re.search(r"log head (\d+:\S+)", lab.said())
    check("it prints the log's head", head is not None, True)
    check_nothing_left(lab, check)
    if head is None:
        raise CheckFailed("Without the head the log cannot be checked.")
    check_log(lab, check, head.group(1))
    lab.start()
    check("the agent's data is still there", lab.executed(), ran)
    check("a spent limit is still spent", lab.statuses(to_tools(call("limited"))), [403])
    return head.group(1)


def check_nothing_left(lab: Lab, check: Checks) -> None:
    label = f"label=com.docker.compose.project={lab.project}"
    left = [_run("docker", *kind, "-q", "--filter", label).stdout.split()
            for kind in (("ps", "-a"), ("network", "ls"))]
    check("no container, network or firewall rule is left", [*left, _rules()], [[], [], []])
    check("the entry is closed", _connects("127.0.0.1", lab.entry), False)


def check_log(lab: Lab, check: Checks, head: str) -> None:
    def audit(log: Path, *more: str) -> int:
        return lab.opaas("inquest", "audit", str(log), "--key",
                         str(lab.folder / "keys" / "opaas-root-ed25519.pub.pem"),
                         "--fail-on-integrity", "-o", str(lab.folder / "audit.json"),
                         "--force", *more).returncode

    check("the sealed log verifies, up to the head", audit(lab.log, "--expect-head", head), 0)
    cut = lab.folder / "cut.jsonl"
    lines = lab.log.read_text(encoding="utf-8").splitlines(keepends=True)
    cut.write_text("".join(lines[:-5]), encoding="utf-8")
    check("a log with its end cut off does not", audit(cut, "--expect-head", head), 1)
    changed = lab.folder / "changed.jsonl"
    changed.write_text("".join(lines).replace('"delete"', '"read"', 1), encoding="utf-8")
    check("a log with one record changed does not", audit(changed), 1)


def check_killed(lab: Lab, check: Checks) -> None:
    check.section("OPAAS killed while the agent runs")
    before = lab.executed()
    lab.kill()
    # The entry went with OPAAS, so the agent is asked from inside its own container.
    script = ("import urllib.request as u,sys\n"
              "try: print(u.urlopen(u.Request('http://tools:8000/mcp', b'{}'), timeout=20).status)"
              "\nexcept u.HTTPError as e: print(e.code)")
    said = lab.inside("agent", "python", "-c", script).stdout.strip()
    check("the agent is still up and its calls go nowhere",
          [said, lab.executed() - before], ["502", 0])
    lab.launch()
    check("a new start says what was left behind and how to remove it",
          [lab.process.poll(), f"docker compose -p {lab.project} down" in lab.said()], [1, True])
    _run("docker", "compose", "-p", lab.project, "down", "-t", "2", timeout=120)
    lab.start()
    check("once removed it starts, and the limit is still spent",
          lab.statuses(to_tools(call("limited")), to_tools(call("read"))), [403, 200])
    check("the leftover firewall rules were replaced, not added to",
          len(_rules()), len(set(_rules())))
    lab.stop()
    check_nothing_left(lab, check)


def check_full_disk(lab: Lab, check: Checks) -> None:
    check.section("A log that cannot be written")
    disk = lab.folder / "small-disk"
    disk.mkdir()
    if _run("mount", "-t", "tmpfs", "-o", "size=256k", "opaas-check", str(disk)).returncode:
        raise CheckFailed("A small file system for the log could not be mounted.")
    try:
        lab.start(disk / "events.jsonl")
        check("with room, a call passes", lab.statuses(to_tools(call("read"))), [200])
        before = lab.executed()
        with contextlib.suppress(OSError), (disk / "filler").open("wb", buffering=0) as filler:
            while True:
                filler.write(b"0" * 512)
        # The entry is recorded too, so with a full disk even the task is refused; the
        # agent is asked from inside, where nothing but its own calls is on the way.
        script = ("import json,urllib.request as u,urllib.error as e\n"
                  "b=json.dumps({'method':'tools/call','params':{'name':'read'}}).encode()\n"
                  "for _ in range(5):\n"
                  " try: print(u.urlopen(u.Request('http://tools:8000/mcp', b), timeout=20).status)"
                  "\n except e.HTTPError as x: print(x.code)")
        codes = lab.inside("agent", "python", "-c", script).stdout.split()
        check("with the disk full, no call passes",
              [len(codes), "200" in codes, lab.executed() - before], [5, False, 0])
        (disk / "filler").unlink()
        lab.stop()
    finally:
        if lab.process.poll() is None:
            lab.kill()
        _run("umount", str(disk))


def run(lab: Lab, check: Checks) -> None:
    made = lab.opaas("keygen", "--out", str(lab.folder / "keys"))
    if made.returncode:
        raise CheckFailed(f"No key to seal the log with: {made.stdout}{made.stderr}")
    lab.start()
    check_confinement(lab, check)
    check_gate(lab, check)
    check_restart(lab, check)
    check_killed(lab, check)
    check_full_disk(lab, check)


def main(argv: list[str] | None = None, *,
         ready: Callable[[str], dict[str, Any]] = preflight) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--runtime", default="runsc", help="gVisor runtime registered in Docker")
    parser.add_argument("-o", "--out", type=Path, help="write the results as JSON")
    args = parser.parse_args(argv)
    try:
        if args.out and args.out.exists():
            raise CannotStart(f"{args.out} exists. Name another file: results are not replaced.")
        host = ready(args.runtime)
    except CannotStart as exc:
        print(f"cannot start: {exc}", file=sys.stderr)
        return 2
    print(" · ".join(f"{k} {v}" for k, v in host.items() if v))
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    check = Checks()
    stopped = None
    with tempfile.TemporaryDirectory(prefix="opaas-check-") as folder:
        lab = Lab(Path(folder), args.runtime)
        try:
            run(lab, check)
        except (CheckFailed, OSError, subprocess.SubprocessError, ValueError) as exc:
            # Said and counted as a failure: a check that did not finish did not pass.
            stopped = f"{type(exc).__name__}: {exc}"
            print(f"\nstopped before the end: {stopped}\n{lab.said()[-1500:]}"
                  if lab.output.exists() else f"\nstopped before the end: {stopped}",
                  file=sys.stderr)
        finally:
            lab.close()
    failed = [r["check"] for r in check.results if not r["passed"]]
    print(f"\n{len(check.results) - len(failed)} passed, {len(failed)} failed"
          + (", and it did not finish" if stopped else ""))
    if args.out:
        args.out.write_text(json.dumps({
            "startedAt": started, "host": host, "completed": stopped is None,
            "stopped": stopped, "checks": check.results}, indent=2) + "\n", encoding="utf-8")
        print(f"written to {args.out}")
    return 1 if failed or stopped else 0


if __name__ == "__main__":
    sys.exit(main())
