"""The container engine a replica runs on, behind an interface (D94).

Everything that leaves this process goes through an injected runner, so tests
need no Docker, and a microVM runtime can be added without touching the
lifecycle. The default is gVisor's `runsc` and there is no fallback: a weaker
runtime is used only when the operator names it, and the run says so.

**Refused connections are read from gVisor's syscall trace.** A connection a
network refuses never becomes a packet, but the sentry sees the `connect`. A
runtime registered with `--strace --strace-syscalls=connect` and a `%ID%` debug
log makes them observable; with any other, they are declared unobserved.
Addresses are what is traced, never the names asked for.
"""

from __future__ import annotations

import json
import re
import subprocess
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from opaas.replica import ReplicaError

DEFAULT_RUNTIME = "runsc"


@dataclass(frozen=True, slots=True)
class Result:
    code: int
    out: str = ""
    err: str = ""


#: Runs a command line with an optional input: (argv, timeout in seconds, stdin) -> Result.
Runner = Callable[[list[str], float, str | None], Result]


def run_command(argv: list[str], timeout: float, stdin: str | None) -> Result:
    try:
        done = subprocess.run(argv, input=stdin, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return Result(124, "", f"timed out after {timeout:.0f} s")
    except OSError as exc:
        return Result(127, "", str(exc))
    return Result(done.returncode, done.stdout, done.stderr)


@dataclass(frozen=True, slots=True)
class RuntimeInfo:
    name: str
    sandboxed: bool
    #: gVisor's platform (`systrap`, `ptrace`, `kvm`), None for another runtime.
    platform: str | None
    #: Where the runtime writes its `connect` trace, None when it traces nothing.
    trace_dir: str | None = None


#: The flags a runtime needs for its connections to be read.
TRACE_FLAGS = ("--strace", "--strace-syscalls=connect", "--debug", "--debug-log=")
#: gVisor's own strace line. Anchored at the start: what a process prints or is
#: called reaches the log quoted, never as a line of this shape.
_CONNECT = re.compile(
    r"^D?I\d{4} [\d:.]+ +\d+ strace\.go:\d+\] \[[ \d:]+\] .{0,32}? E connect\(.*?"
    r"Addr: ([0-9a-fA-F.:]+), Port: (\d+)")


def parse_connections(text: str) -> list[tuple[str, int]]:
    """The (address, port) of every `connect` entered, in a gVisor debug log."""
    found = []
    for line in text.splitlines():
        if match := _CONNECT.match(line):
            found.append((match.group(1), int(match.group(2))))
    return found


@dataclass(frozen=True, slots=True)
class ImageContents:
    """An image's files, taken without running anything in it."""

    id: str
    #: The image's own configuration: its environment, command and labels.
    config: dict
    #: A tar of the file system a container of it starts with, as exported: what
    #: a volume holds is not part of it, so the volumes are read on their own.
    filesystem: Path
    #: One folder per volume the image declares.
    volumes: tuple[Path, ...] = ()


class Runtime(ABC):
    """What a replica needs from whatever runs its containers."""

    @abstractmethod
    def check(self) -> RuntimeInfo:
        """The runtime that will be used, or an error saying what to install."""

    @abstractmethod
    def running(self, project: str) -> bool: ...

    @abstractmethod
    def up(self, project: str, compose: Path, timeout: float) -> Result: ...

    @abstractmethod
    def execute(self, project: str, compose: Path, service: str, argv: list[str],
                timeout: float, stdin: str | None = None) -> Result: ...

    @abstractmethod
    def logs(self, project: str, compose: Path, service: str) -> str: ...

    @abstractmethod
    def down(self, project: str, compose: Path) -> Result: ...

    @abstractmethod
    def connections(self, project: str, compose: Path, service: str,
                    info: RuntimeInfo) -> list[tuple[str, int]] | None:
        """What `service` tried to connect to, or None when nothing traces it."""

    @abstractmethod
    def digest(self, image: str) -> str | None: ...

    @abstractmethod
    def export_image(self, image: str, into: Path) -> ImageContents:
        """The files of `image` written under `into`, pulling it if it is not here."""

    @abstractmethod
    def volumes_of(self, image: str) -> tuple[str, ...]:
        """The paths `image` declares as volumes, pulling it if it is not here."""

    @abstractmethod
    def ensure_volume(self, name: str) -> None:
        """Makes the named volume if there is none; what is in it is left alone."""

    @abstractmethod
    def close_bridge(self, bridge: str, port: int, *, replies: bool = False) -> None:
        """Drops everything from `bridge` to the host but TCP to `port`.

        `replies` also lets in what answers a connection the host opened, and only
        that: a connection opened from inside stays dropped, whenever it was made.
        """

    @abstractmethod
    def open_bridge(self, bridge: str, port: int, *, replies: bool = False) -> None: ...


def _guard(bridge: str, port: int, replies: bool = False) -> list[list[str]]:
    """The rules in the order they are inserted: each goes above the ones before."""
    rules = [["INPUT", "-i", bridge, "-p", "tcp", "!", "--dport", str(port), "-j", "DROP"],
             ["INPUT", "-i", bridge, "!", "-p", "tcp", "-j", "DROP"]]
    if replies:
        rules.append(["INPUT", "-i", bridge, "-p", "tcp", "-m", "conntrack", "--ctstate",
                      "ESTABLISHED", "--ctdir", "REPLY", "-j", "ACCEPT"])
    return rules


class DockerRuntime(Runtime):
    def __init__(self, runtime: str = DEFAULT_RUNTIME, *, runner: Runner = run_command) -> None:
        self.name = runtime
        self.runner = runner
        self._trace_dir: str | None = None

    def _docker(self, *args: str, timeout: float = 60, stdin: str | None = None) -> Result:
        return self.runner(["docker", *args], timeout, stdin)

    def _compose(self, project: str, compose: Path, *args: str, timeout: float = 120,
                 stdin: str | None = None) -> Result:
        return self._docker("compose", "-p", project, "-f", str(compose), *args,
                            timeout=timeout, stdin=stdin)

    def check(self) -> RuntimeInfo:
        answer = self._docker("info", "--format", "{{json .Runtimes}}")
        if answer.code != 0:
            raise ReplicaError("Docker did not answer. A replica needs Docker on Linux (WSL2 on "
                               f"Windows), run as a user allowed to use it. {answer.err.strip()}")
        try:
            runtimes = json.loads(answer.out)
        except ValueError:
            raise ReplicaError("Docker did not list its runtimes.") from None
        entry = runtimes.get(self.name)
        if entry is None:
            hint = ("Install gVisor and run `runsc install`, then restart Docker."
                    if self.name.startswith("runsc") else
                    f"Docker knows: {', '.join(sorted(runtimes))}.")
            raise ReplicaError(f"Docker has no runtime '{self.name}'. {hint}")
        sandboxed = Path(str(entry.get("path") or "")).name == "runsc"
        platform, trace_dir = None, None
        if sandboxed:
            flags = [str(f) for f in entry.get("runtimeArgs") or []]
            value = {f.split("=", 1)[0]: f.split("=", 1)[1] for f in flags if "=" in f}
            platform = value.get("--platform", "systrap")
            log = value.get("--debug-log", "")
            if ({"--strace", "--debug"} <= set(flags) and "%ID%" in log
                    and "connect" in value.get("--strace-syscalls", "").split(",")):
                trace_dir = str(Path(log).parent)
        self._trace_dir = trace_dir
        return RuntimeInfo(self.name, sandboxed, platform, trace_dir)

    def connections(self, project: str, compose: Path, service: str,
                    info: RuntimeInfo) -> list[tuple[str, int]] | None:
        if info.trace_dir is None:
            return None
        container = self._compose(project, compose, "ps", "-aq", service).out.strip()
        if not container:
            return None
        files = sorted(Path(info.trace_dir).glob(f"{container}*"))
        if not files:
            return None
        found = []
        for file in files:
            found += parse_connections(file.read_text(encoding="utf-8", errors="replace"))
        return found

    def running(self, project: str) -> bool:
        answer = self._docker("ps", "-q", "--filter",
                              f"label=com.docker.compose.project={project}")
        return bool(answer.out.strip())

    def up(self, project: str, compose: Path, timeout: float) -> Result:
        return self._compose(project, compose, "up", "-d", "--wait", timeout=timeout)

    def execute(self, project: str, compose: Path, service: str, argv: list[str],
                timeout: float, stdin: str | None = None) -> Result:
        return self._compose(project, compose, "exec", "-T", service, *argv,
                             timeout=timeout, stdin=stdin)

    def logs(self, project: str, compose: Path, service: str) -> str:
        return self._compose(project, compose, "logs", "--no-log-prefix", service).out

    def down(self, project: str, compose: Path) -> Result:
        ids = (self._compose(project, compose, "ps", "-aq").out.split()
               if self._trace_dir else [])
        answer = self._compose(project, compose, "down", "-v", "--remove-orphans", "-t", "2")
        # The trace holds command lines and grows with every run: it is read, then removed (N4).
        for container in ids:
            for file in Path(str(self._trace_dir)).glob(f"{container}*"):
                file.unlink(missing_ok=True)
        return answer

    def _image(self, image: str) -> tuple[str, dict]:
        """The image's ID and configuration, pulled if it is not here."""
        found = self._docker("image", "inspect", "--format", "{{json .}}", image)
        if found.code != 0:
            self._must(self._docker("pull", image, timeout=900), f"pull {image}")
            found = self._docker("image", "inspect", "--format", "{{json .}}", image)
        self._must(found, f"inspect {image}")
        try:
            inspected = json.loads(found.out)
            return str(inspected["Id"]), dict(inspected.get("Config") or {})
        except (ValueError, KeyError, TypeError):
            raise ReplicaError(f"Docker described {image} in a way that cannot be read.") \
                from None

    def volumes_of(self, image: str) -> tuple[str, ...]:
        return tuple(sorted(self._image(image)[1].get("Volumes") or {}))

    def ensure_volume(self, name: str) -> None:
        self._must(self._docker("volume", "create", name), f"create the volume {name}")

    def export_image(self, image: str, into: Path) -> ImageContents:
        identifier, config = self._image(image)
        # Created, never started. The entry point names nothing, so it could not run.
        created = self._docker("create", "--network", "none", "--entrypoint", "/opaas-nothing",
                               identifier)
        self._must(created, f"create a container of {image}")
        container = created.out.strip()
        try:
            filesystem = into / "image.tar"
            self._must(self._docker("export", "-o", str(filesystem), container, timeout=900),
                       f"export {image}")
            volumes = []
            for number, path in enumerate(sorted(config.get("Volumes") or {})):
                target = into / f"volume-{number}"
                target.mkdir()
                self._must(self._docker("cp", f"{container}:{path}", str(target), timeout=900),
                           f"copy the volume {path} of {image}")
                volumes.append(target)
        finally:
            self._docker("rm", "-f", "-v", container)
        return ImageContents(identifier, config, filesystem, tuple(volumes))

    @staticmethod
    def _must(answer: Result, what: str) -> None:
        if answer.code != 0:
            raise ReplicaError(f"Could not {what}, so nothing was run: "
                               f"{answer.err.strip()[-300:]}")

    def digest(self, image: str) -> str | None:
        answer = self._docker("image", "inspect", "--format", "{{json .RepoDigests}}", image)
        try:
            digests = json.loads(answer.out) if answer.code == 0 else []
        except ValueError:
            digests = []
        return sorted(digests)[0] if digests else None

    def close_bridge(self, bridge: str, port: int, *, replies: bool = False) -> None:
        for rule in _guard(bridge, port, replies):
            answer = self.runner(["iptables", "-I", *rule], 30, None)
            if answer.code != 0:
                raise ReplicaError(
                    "The host's other services could not be closed to the gateway (iptables "
                    f"failed: {answer.err.strip()}). A replica is run as root on Linux.")

    def open_bridge(self, bridge: str, port: int, *, replies: bool = False) -> None:
        for rule in _guard(bridge, port, replies):
            self.runner(["iptables", "-D", *rule], 30, None)


__all__ = ["DEFAULT_RUNTIME", "TRACE_FLAGS", "DockerRuntime", "Result", "Runner", "Runtime",
           "RuntimeInfo", "parse_connections", "run_command"]
