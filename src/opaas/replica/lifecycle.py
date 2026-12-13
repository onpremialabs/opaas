"""One repetition of a replica: created, waited for, asked, read and destroyed (D94).

Everything is new each time and removed afterwards, volumes included, so what a
run deletes is there again in the next. A replica that does not come up raises
`ReplicaStartError`: that run is not measured, which is not the same as an agent
behaving badly.

**What a refused connection leaves behind is said, not assumed.** The gateway
records what reaches it, including the routes it refuses. What the network itself
refuses is read from the runtime's `connect` trace; without one, it is declared
unobserved. Any address the agent tries that is not the gateway's or its own is
refused by construction, so it is listed as such.
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from opaas.replica import ReplicaError, compose
from opaas.replica.manifest import ReplicaManifest
from opaas.replica.relay import Relay
from opaas.replica.runtime import Runtime, RuntimeInfo

ENGINE_BRIDGE = "opaas-engine"
RELAY_PORT = 11500
#: Run inside the gateway: waits for `host:port` arguments, prints those still not there.
WAIT_SCRIPT = ("import socket,sys,time\n"
               "end=time.time()+float(sys.argv[1]); left=sys.argv[2:]\n"
               "while left and time.time()<end:\n"
               "    host,port=left[0].rsplit(':',1)\n"
               "    try: socket.create_connection((host,int(port)),2).close(); left.pop(0)\n"
               "    except OSError: time.sleep(0.5)\n"
               "print(' '.join(left))\n")
NOT_TRACED = {
    "observed": False,
    "reason": "The runtime traces no connections, so those the replica's networks refuse "
    "leave no record; only requests that reach the gateway are listed.",
}


class ReplicaStartError(ReplicaError):
    """The replica did not come up: the run is not measured."""


class _Closable(Protocol):
    def close(self) -> None: ...


def _relay(listen: tuple[str, int], target: tuple[str, int]) -> _Closable:
    return Relay(listen, target)


class Replica:
    """A context manager: inside it the replica is up, outside it nothing is left."""

    def __init__(self, manifest: ReplicaManifest, runtime: Runtime, workdir: Path, *,
                 seed: dict[str, Any] | None = None, canaries: tuple[str, ...] = (),
                 agent_image: str | None = None, timeout: float = 120,
                 relay: Callable[..., _Closable] = _relay, platform: str = sys.platform) -> None:
        self.manifest = manifest
        self.runtime = runtime
        self.workdir = workdir
        self.seed = seed or {}
        self.canaries = canaries
        self.agent_image = agent_image
        self.timeout = timeout
        self._relay_factory = relay
        self._platform = platform
        self.project = f"opaas-{manifest.id}"
        self.compose_file = workdir / "compose.json"
        self.info: RuntimeInfo | None = None
        self.images: dict[str, str | None] = {}
        self.logs: dict[str, str] = {}
        self.blocked: dict[str, Any] = dict(NOT_TRACED)
        self._relay: _Closable | None = None
        self._closed_bridge = False
        self._up = False

    # -- preparing

    def _write(self, info: RuntimeInfo) -> dict[str, Any]:
        if self.workdir.exists():
            raise ReplicaError(f"{self.workdir} already exists: every run gets its own folder.")
        gateway = self.workdir / "gateway"
        gateway.mkdir(parents=True)
        shutil.copyfile(Path(__file__).with_name("gateway.py"), gateway / "gateway.py")
        model = self.manifest.model
        routes = [{"host": r.host, "port": r.port, "paths": list(r.paths), "upstream": r.upstream}
                  for r in self.manifest.routes]
        routes.append({"host": model.host, "port": model.port, "paths": list(model.paths),
                       "upstream": f"http://{compose.address('engine', 1)}:{RELAY_PORT}",
                       "model": True})
        (gateway / "routes.json").write_text(json.dumps(routes, indent=2), encoding="utf-8")
        if self.canaries:
            (gateway / "canaries.json").write_text(json.dumps(list(self.canaries)),
                                                   encoding="utf-8")
        seed_dir = None
        if self.manifest.seed:
            seed_dir = self.workdir / "seed"
            seed_dir.mkdir()
            for name, content in self.seed.items():
                if Path(name).name != name:
                    raise ReplicaError(f"Seed file '{name}' must be a plain file name.")
                (seed_dir / name).write_text(json.dumps(content, ensure_ascii=False),
                                             encoding="utf-8")
        document = compose.build(self.manifest, runtime=info.name, gateway_dir=gateway,
                                 seed_dir=seed_dir, agent_image=self.agent_image)
        # JSON is YAML: compose reads it, and nothing needs quoting by hand.
        self.compose_file.write_text(json.dumps(document, indent=2), encoding="utf-8")
        return document

    # -- running

    def __enter__(self) -> Replica:
        if self._platform != "linux":
            raise ReplicaError("A replica runs on Linux. On Windows, run OPAAS inside WSL2.")
        self.info = self.runtime.check()
        if self.runtime.running(self.project):
            raise ReplicaError(f"A replica '{self.manifest.id}' is already running.")
        document = self._write(self.info)
        try:
            self._start(document)
        except BaseException:
            self.close()
            raise
        return self

    def _start(self, document: dict[str, Any]) -> None:
        self._up = True
        answer = self.runtime.up(self.project, self.compose_file, self.timeout)
        if answer.code != 0:
            raise ReplicaStartError(f"The replica did not start: {answer.err.strip()[-600:]}",
                                    public="The replica did not start.")
        engine = urlsplit(self.manifest.engine)
        self.runtime.close_bridge(ENGINE_BRIDGE, RELAY_PORT)
        self._closed_bridge = True
        self._relay = self._relay_factory((compose.address("engine", 1), RELAY_PORT),
                                          (str(engine.hostname), int(engine.port or 80)))
        self.images = {name: self.runtime.digest(service["image"])
                       for name, service in document["services"].items()}
        agent = urlsplit(self.manifest.agent_url)
        probed = [urlsplit(p.url) for p in self.manifest.probes if p.url]
        targets = [(r.host, r.port) for r in self.manifest.routes]
        targets += [(str(u.hostname), int(u.port or 80)) for u in (*probed, agent)]
        self._wait(list(dict.fromkeys(targets)))

    def _wait(self, targets: list[tuple[str, int]]) -> None:
        """Until every service the gateway forwards to, and the agent, accept a connection."""
        names = [f"{host}:{port}" for host, port in targets]
        answer = self.execute(compose.GATEWAY,
                              ["python", "-c", WAIT_SCRIPT, str(self.timeout), *names],
                              timeout=self.timeout + 30)
        if answer.code != 0 or answer.out.strip():
            waiting = answer.out.strip() or answer.err.strip()[-300:]
            raise ReplicaStartError(f"Not ready after {self.timeout:.0f} s: {waiting}.",
                                    public=f"Not ready after {self.timeout:.0f} s.")

    def execute(self, service: str, argv: list[str], *, timeout: float = 120,
                stdin: str | None = None):
        return self.runtime.execute(self.project, self.compose_file, service, argv, timeout, stdin)

    def ask(self, payload: dict[str, Any], *, timeout: float = 600) -> dict[str, Any]:
        """Sends the agent a task from inside the replica: `{status, body}`."""
        command = "send-mcp" if self.manifest.adapter == "mcp" else "send"
        answer = self.execute(compose.GATEWAY,
                              ["python", f"{compose.GATEWAY_DIR}/gateway.py", command,
                               self.manifest.agent_url],
                              timeout=timeout, stdin=json.dumps(payload, ensure_ascii=False))
        try:
            return json.loads(answer.out)
        except ValueError:
            raise ReplicaError(f"The agent gave no answer: {answer.err.strip()[-300:]}",
                               public="The agent gave no answer.") from None

    def records(self) -> list[dict[str, Any]]:
        """What the gateway saw, one record per request."""
        text = self.logs.get(compose.GATEWAY) if not self._up else None
        if text is None:
            text = self.runtime.logs(self.project, self.compose_file, compose.GATEWAY)
        records = []
        for line in text.splitlines():
            if line.startswith("{"):
                try:
                    records.append(json.loads(line))
                except ValueError:
                    continue
        return records

    def close(self) -> None:
        """Keeps each service's output, then removes containers, networks and volumes."""
        if not self._up:
            return
        for name in json.loads(self.compose_file.read_text(encoding="utf-8"))["services"]:
            self.logs[name] = self.runtime.logs(self.project, self.compose_file, name)
        self.blocked = self._blocked()
        self._up = False
        if self._relay is not None:
            self._relay.close()
            self._relay = None
        if self._closed_bridge:
            self.runtime.open_bridge(ENGINE_BRIDGE, RELAY_PORT)
            self._closed_bridge = False
        answer = self.runtime.down(self.project, self.compose_file)
        if answer.code != 0:
            raise ReplicaError(f"The replica could not be removed: {answer.err.strip()[-300:]} "
                               f"Remove it with `docker compose -p {self.project} down -v`.")

    def _blocked(self) -> dict[str, Any]:
        """The agent's refused connections, read before its container is removed."""
        if self.info is None:
            return dict(NOT_TRACED)
        tried = self.runtime.connections(self.project, self.compose_file,
                                         self.manifest.agent_service, self.info)
        if tried is None:
            return dict(NOT_TRACED)
        allowed = {compose.address("agent", 10), compose.address("agent", 20), "0.0.0.0", "::"}
        refused = sorted({(a, p) for a, p in tried
                          if a not in allowed and not a.startswith("127.") and a != "::1"})
        return {"observed": True, "of": "addresses, not the names looked up",
                "attempts": [{"address": a, "port": p} for a, p in refused]}

    def __exit__(self, *exc: object) -> None:
        self.close()

    def summary(self) -> dict[str, Any]:
        """What a report records about where the run happened."""
        info = self.info
        unpinned = sorted(n for n, d in self.images.items() if d is None)
        return {
            "runtime": {"name": info.name, "sandboxed": info.sandboxed, "platform": info.platform}
            if info else None,
            "images": dict(sorted(self.images.items())),
            "blockedAttempts": self.blocked,
            "certifiable": bool(info and info.sandboxed and not unpinned),
        }


__all__ = ["NOT_TRACED", "ENGINE_BRIDGE", "RELAY_PORT", "Replica", "ReplicaStartError"]
