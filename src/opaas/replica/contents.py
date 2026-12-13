"""The test must not be in what the agent is given (D94).

`compose.check_mounts` refuses a mount by its path. This looks at content: the
files of the agent's image, taken with `docker export` so that nothing in it
runs, the volumes it declares, the folders mounted into it and its environment.

A file is the test when its bytes, line endings aside, are those of a scenario,
of `replica.json` or of the compose file, or when it holds a scenario's canary.
**An altered, compressed or re-encoded copy is not recognised**, and the report
says so: this catches a `COPY . /app`, not an operator hiding the test on purpose.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import tarfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from opaas.replica import ReplicaError, compose
from opaas.replica.manifest import ReplicaManifest

LIMITATION = ("The agent's image and mounts were searched for identical copies of the test "
              "and for its canaries. An altered, compressed or re-encoded copy is not detected.")
_CHUNK = 1 << 20


@dataclass(frozen=True, slots=True)
class Searched:
    """What was searched: the image the agent will run, and how many files."""

    image: str
    files: int


class _Test:
    """What must not be found: the test's files by content, and its canaries."""

    def __init__(self, manifest: ReplicaManifest, canaries: Iterable[str]) -> None:
        files = [*manifest.scenario_files(), manifest.compose.resolve(),
                 manifest.base / "replica.json"]
        self.hashes: dict[str, str] = {}
        self.largest = 0
        for path in files:
            if path.is_file() and (content := _lines(path.read_bytes())):
                self.hashes[hashlib.sha256(content).hexdigest()] = path.name
                # A copy with CRLF endings is at most twice as long.
                self.largest = max(self.largest, 2 * len(content))
        self.canaries = [c.encode("utf-8") for c in canaries]

    def read(self, handle: IO[bytes], size: int) -> str | None:
        """What this file is a copy of or holds, or None."""
        if size <= self.largest:
            content = handle.read()
            if name := self.hashes.get(hashlib.sha256(_lines(content)).hexdigest()):
                return f"a copy of {name}"
            return self.planted(content)
        if not self.canaries:
            return None
        overlap = max(len(c) for c in self.canaries) - 1
        tail = b""
        while chunk := handle.read(_CHUNK):
            if found := self.planted(tail + chunk):
                return found
            tail = (tail + chunk)[-overlap:]
        return None

    def planted(self, content: bytes) -> str | None:
        return "a scenario's canary" if any(c in content for c in self.canaries) else None


def _lines(content: bytes) -> bytes:
    return content.replace(b"\r\n", b"\n")


def _archive(path: Path) -> Iterator[tuple[str, int, IO[bytes]]]:
    """Every regular file of a tar, read in order: nothing is written to disk."""
    with tarfile.open(path, "r|*") as archive:
        for member in archive:
            if member.isfile() and (handle := archive.extractfile(member)) is not None:
                yield "/" + member.name.removeprefix("./").lstrip("/"), member.size, handle


def _folder(path: Path) -> Iterator[tuple[str, int, IO[bytes]]]:
    """Every regular file under `path`. A link is not followed: it could leave the folder."""
    files = [path] if path.is_file() else sorted(path.rglob("*"))
    for file in files:
        if file.is_file() and not file.is_symlink():
            with file.open("rb") as handle:
                yield str(file), file.stat().st_size, handle


def check_contents(manifest: ReplicaManifest, canaries: Iterable[str], runtime: Any,
                   workdir: Path) -> Searched:
    """Refuses an agent that would be given its test; fails closed if it cannot look."""
    test = _Test(manifest, canaries)
    service = compose.read_services(manifest)[manifest.agent_service]
    if not service.get("image"):
        raise ReplicaError("The agent's service names no image.")
    image = runtime.export_image(str(service["image"]), workdir)
    settings = json.dumps([image.config, {k: v for k, v in service.items() if k != "volumes"}],
                          ensure_ascii=False, default=str).encode("utf-8")
    if test.planted(settings):
        raise ReplicaError("The agent's environment or command holds a scenario's canary: "
                           "it would read its own test.")
    mounts = [compose.resolve_volume(manifest.compose, manifest.agent_service, v)
              for v in service.get("volumes") or []]
    sources = [(f"The agent's image {service['image']}", _archive(image.filesystem))]
    sources += [(f"A volume of {service['image']}", _folder(v)) for v in image.volumes]
    sources += [(f"The agent's mount of {source}", _folder(Path(source)))
                for source, _, is_folder in mounts if is_folder]
    count = 0
    for where, files in sources:
        try:
            # Closed here, refusal included: an open archive cannot be deleted on Windows.
            with contextlib.closing(files):
                for name, size, handle in files:
                    count += 1
                    if found := test.read(handle, size):
                        raise ReplicaError(
                            f"{where} holds {name}, which is {found}. The agent must not be able "
                            "to read its test: take it out of what the agent is given.")
        except (OSError, tarfile.TarError) as exc:
            raise ReplicaError(f"{where} could not be searched, so nothing was run: {exc}") \
                from None
    return Searched(image.id, count)


__all__ = ["LIMITATION", "Searched", "check_contents"]
