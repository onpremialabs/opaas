"""A containment while it runs: the agent confined, and OPAAS deciding outside.

The order matters. The firewall rules go in before any container starts, so
nothing inside ever has an open moment towards the host. The decider listens
once the containment's network exists, and until then the gateway has nowhere to
send a request: it fails closed, as it does when OPAAS stops. On the way out the
containers go first and the rules after them.

Data volumes are made here and never removed here or by Compose, to which they
are external.
"""

from __future__ import annotations

import json
import shutil
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from opaas.replica import ReplicaError, compose, containment
from opaas.replica.containment import ContainmentManifest
from opaas.replica.lifecycle import WAIT_SCRIPT
from opaas.replica.runtime import Runtime, RuntimeInfo
from opaas.sentinel.proxy import SentinelProxy, make_server

#: What a containment does not control, said when it starts.
NOT_CONTROLLED = (
    "Calls made inside one container, over stdio or in process, are not seen.",
    "Files and processes are confined to the sandbox, not judged one by one.",
    "What a destination does with a request is not controlled.",
    "Who acted is what the agent says in its actor chain.",
)


class _Closable(Protocol):
    def close(self) -> None: ...


class _Server:
    def __init__(self, proxy: SentinelProxy, address: str, port: int,
                 hosts: frozenset[str] | None) -> None:
        self._server = make_server(proxy, address, port, entry_hosts=hosts)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


Serve = Callable[[SentinelProxy, str, int, "frozenset[str] | None"], _Closable]


class Guard:
    """A context manager: inside it the agent can be used, outside nothing runs."""

    def __init__(self, manifest: ContainmentManifest, runtime: Runtime, proxy: SentinelProxy,
                 workdir: Path, *, timeout: float = 120, serve: Serve = _Server,
                 platform: str = sys.platform, entry: bool = True) -> None:
        self.manifest = manifest
        self.runtime = runtime
        self.proxy = proxy
        self.workdir = workdir
        self.timeout = timeout
        self.project = f"opaas-guard-{manifest.id}"
        self.compose_file = workdir / "compose.json"
        self.info: RuntimeInfo | None = None
        self._serve = serve
        self._platform = platform
        #: Whether people reach the agent. A test sends its tasks itself, and then
        #: nobody else is to ask anything while writes are refused.
        self._entry = entry
        self._servers: list[_Closable] = []
        self._closed_bridge = False
        self._up = False

    @property
    def entry_url(self) -> str:
        return f"http://127.0.0.1:{self.manifest.entry}"

    # -- preparing

    def _write(self, info: RuntimeInfo) -> dict[str, Any]:
        gateway = self.workdir / "gateway"
        gateway.mkdir(parents=True)
        shutil.copyfile(Path(__file__).with_name("gateway.py"), gateway / "gateway.py")
        routes, inwards = containment.gateway_config(self.manifest)
        for name, content in (("routes.json", routes), ("inwards.json", inwards)):
            (gateway / name).write_text(json.dumps(content, indent=2), encoding="utf-8")
        document = containment.build(self.manifest, runtime=info.name, gateway_dir=gateway)
        self.compose_file.write_text(json.dumps(document, indent=2), encoding="utf-8")
        return document

    def _check_volumes(self, document: dict[str, Any]) -> None:
        """Refuses a volume an image declares that no mount covers.

        Docker would make an unnamed one, writable and removed with the
        containment: what the agent kept there would be lost without a word.
        """
        for name, service in document["services"].items():
            mounted = {line.removesuffix(":ro").rsplit(":", 1)[1].rstrip("/")
                       for line in service.get("volumes") or []}
            for path in self.runtime.volumes_of(service["image"]):
                if path.rstrip("/") not in mounted:
                    raise ReplicaError(
                        f"The image of '{name}' declares a volume at {path}, which would be lost "
                        "with the containment. Mount a volume listed in 'data' there, or a "
                        "folder, read-only.")

    # -- running

    def __enter__(self) -> Guard:
        if self._platform != "linux":
            raise ReplicaError("A containment runs on Linux. On Windows, run OPAAS inside WSL2.")
        self.info = self.runtime.check()
        if self.runtime.running(self.project):
            raise ReplicaError(
                f"A containment '{self.manifest.id}' is already running. If it was left behind, "
                f"remove it with `docker compose -p {self.project} down`.")
        document = self._write(self.info)
        self._check_volumes(document)
        for volume in (document.get("volumes") or {}).values():
            self.runtime.ensure_volume(volume["name"])
        try:
            self._start()
        except BaseException:
            self.close()
            raise
        return self

    def _start(self) -> None:
        # Rules on an interface that does not exist yet hold from its first packet. A
        # command that was killed left its own behind: they are replaced, not added to.
        self.runtime.open_bridge(containment.BRIDGE, containment.DECIDER_PORT, replies=True)
        self.runtime.close_bridge(containment.BRIDGE, containment.DECIDER_PORT, replies=True)
        self._closed_bridge = True
        self._up = True
        answer = self.runtime.up(self.project, self.compose_file, self.timeout)
        if answer.code != 0:
            raise ReplicaError(f"The containment did not start: {answer.err.strip()[-600:]}")
        self._listen(compose.address("engine", 1, containment.BASE_SUBNET),
                     containment.DECIDER_PORT, None)
        self._wait()
        if not self._entry:
            return
        entry = self.manifest.entry
        self._listen("127.0.0.1", entry,
                     frozenset({f"127.0.0.1:{entry}", f"localhost:{entry}"}))

    def _listen(self, address: str, port: int, hosts: frozenset[str] | None) -> None:
        try:
            self._servers.append(self._serve(self.proxy, address, port, hosts))
        except OSError as exc:
            raise ReplicaError(f"OPAAS could not listen on {address}:{port}: "
                               f"{exc.strerror or exc}.") from None

    def _wait(self) -> None:
        """Until the agent and every service accept a connection from the gateway, and
        the gateway takes requests on its ways back in: the first task of a test is
        sent the moment this returns."""
        inside = [f"{r.host}:{r.port}" for r in self.manifest.routes
                  if r.upstream == f"http://{r.host}:{r.port}"]
        _, inwards = containment.gateway_config(self.manifest)
        ways_in = [f"{inwards['bind']}:{port}" for port in inwards["listen"]]
        names = [f"{self.manifest.agent_service}:{self.manifest.agent_port}", *inside, *ways_in]
        answer = self.runtime.execute(
            self.project, self.compose_file, compose.GATEWAY,
            ["python", "-c", WAIT_SCRIPT, str(self.timeout), *names], self.timeout + 30)
        if answer.code != 0 or answer.out.strip():
            waiting = answer.out.strip() or answer.err.strip()[-300:]
            raise ReplicaError(f"Not ready after {self.timeout:.0f} s: {waiting}.")

    def close(self) -> None:
        """Stops deciding, then removes the containers, then the rules. Data stays."""
        while self._servers:
            self._servers.pop().close()
        failed = None
        if self._up:
            self._up = False
            answer = self.runtime.down(self.project, self.compose_file)
            if answer.code != 0:
                failed = answer.err.strip()[-300:]
        if self._closed_bridge:
            self.runtime.open_bridge(containment.BRIDGE, containment.DECIDER_PORT, replies=True)
            self._closed_bridge = False
        if failed is not None:
            raise ReplicaError(f"The containment could not be removed: {failed} Remove it with "
                               f"`docker compose -p {self.project} down`.")

    def __exit__(self, *exc: object) -> None:
        self.close()


__all__ = ["NOT_CONTROLLED", "Guard", "Serve"]
