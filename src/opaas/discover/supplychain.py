"""What the gap scan can see of an agent's model artefact and dependencies (D97).

Two observations, both read from files and neither ever executed:

- **The weights.** Which format each file is *by its header*, because a name proves
  nothing: a pickle renamed `model.safetensors` still runs code when loaded. The
  files are never loaded, never unpickled; the document holds name, size, format and
  hash, and nothing from inside them.
- **The dependencies.** Whether the code of the agent's project declares dependencies
  and pins them with a lockfile beside the manifest. A lockfile travels as its hash,
  never as its contents (N4).

A header OPAAS does not recognise is `unknown`, never "safe": what could not be
classified is declared, not rounded to either side (N1).
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Any

from opaas.core.hashing import sha256_file, weights_hash

SAFETENSORS, GGUF, PICKLE, UNKNOWN = "safetensors", "gguf", "pickle", "unknown"

#: Formats whose loader does not execute what the file holds.
INERT_FORMATS = (SAFETENSORS, GGUF)

#: The safetensors header is a JSON object; the format caps it at 100 MB.
_MAX_SAFETENSORS_HEADER = 100 * 1024 * 1024
_PICKLE_PROTOCOLS = {bytes([0x80, p]) for p in range(2, 6)}


def classify_weights_file(path: Path) -> str:
    """The format of one weights file, from its first bytes. Nothing is loaded."""
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            head = handle.read(8)
            if head[:4] == b"GGUF":
                return GGUF
            if head[:4] == b"PK\x03\x04":
                return PICKLE if _zip_holds_pickle(path) else UNKNOWN
            if len(head) == 8:
                length = int.from_bytes(head, "little")
                if 2 <= length <= min(_MAX_SAFETENSORS_HEADER, size - 8):
                    try:
                        header = json.loads(handle.read(length))
                    except (ValueError, UnicodeDecodeError):
                        return UNKNOWN
                    if isinstance(header, dict):
                        return SAFETENSORS
            # After safetensors: its length prefix may itself begin with 0x80 0x02..0x05.
            if head[:2] in _PICKLE_PROTOCOLS:
                return PICKLE
    except OSError:
        return UNKNOWN
    return UNKNOWN


def _zip_holds_pickle(path: Path) -> bool:
    # The central directory only: torch's zip format keeps its state in `data.pkl`.
    try:
        with zipfile.ZipFile(path) as archive:
            return any(name.endswith(".pkl") for name in archive.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


def observe_weights(path: Path | None) -> dict[str, Any]:
    """Format and hash of the weights at `path`, or why there is nothing to say."""
    if path is None:
        return {"available": False, "reason": "No weights path was named."}
    hashed = weights_hash(path)
    if not hashed.get("available"):
        return {"available": False, "reason": str(hashed.get("note"))}
    base = path if path.is_dir() else path.parent
    files = [
        {"path": f["path"], "bytes": f["bytes"], "sha256": f["sha256"],
         "format": classify_weights_file(base / f["path"])}
        for f in hashed["files"]
    ]
    return {"available": True, "hash": hashed["hash"], "files": files}


# ---------------------------------------------------------------- dependencies

#: Manifest name -> the lockfiles that pin it when they sit in the same folder.
LOCKFILES: dict[str, tuple[str, ...]] = {
    "pyproject.toml": ("uv.lock", "poetry.lock", "pdm.lock"),
    "package.json": ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock"),
}
_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".tox", "site-packages"}
_MAX_DEPTH = 3
_MAX_MANIFEST_BYTES = 1024 * 1024
_PYPROJECT_DEPENDENCIES = re.compile(
    r"^\s*(dependencies|dev-dependencies)\s*=|^\s*\[(tool\.poetry\.|dependency-groups)",
    re.MULTILINE)


def observe_dependencies(root: Path | None) -> dict[str, Any]:
    """Each dependency manifest under `root` and whether a lockfile pins it."""
    if root is None:
        return {"available": False, "reason": "No project folder was named."}
    if not root.is_dir():
        return {"available": False, "reason": f"{root} is not a folder."}
    root = root.resolve()
    projects = []
    for folder in _folders(root):
        for name in ("pyproject.toml", "package.json", "requirements.txt"):
            manifest = folder / name
            if manifest.is_file() and _declares_dependencies(manifest):
                projects.append(_project(root, manifest))
    return {"available": True, "projects": projects}


def _folders(root: Path):
    stack = [(root, 0)]
    while stack:
        folder, depth = stack.pop(0)
        yield folder
        if depth >= _MAX_DEPTH:
            continue
        try:
            children = sorted(p for p in folder.iterdir()
                              if p.is_dir() and p.name not in _SKIP_DIRS)
        except OSError:
            continue
        stack += [(c, depth + 1) for c in children]


def _text(path: Path) -> str | None:
    try:
        if path.stat().st_size > _MAX_MANIFEST_BYTES:
            return None
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None


def _declares_dependencies(manifest: Path) -> bool:
    text = _text(manifest)
    if text is None:
        return False
    if manifest.name == "package.json":
        try:
            data = json.loads(text)
        except ValueError:
            return False
        return isinstance(data, dict) and any(
            data.get(k) for k in ("dependencies", "devDependencies"))
    if manifest.name == "pyproject.toml":
        return bool(_PYPROJECT_DEPENDENCIES.search(text))
    return bool(_requirement_lines(text))


def _requirement_lines(text: str) -> list[str]:
    """Requirements with their continuation lines joined; options and comments dropped."""
    joined = re.sub(r"\\\s*\n", " ", text)
    lines = []
    for raw in joined.splitlines():
        line = raw.split(" #", 1)[0].strip()
        if line and not line.startswith(("#", "-")):
            lines.append(line)
    return lines


def _pinned_requirements(text: str) -> bool:
    lines = _requirement_lines(text)
    return bool(lines) and all("==" in line and "--hash=" in line for line in lines)


def _project(root: Path, manifest: Path) -> dict[str, Any]:
    folder = manifest.parent
    entry: dict[str, Any] = {"manifest": manifest.relative_to(root).as_posix()}
    if manifest.name == "requirements.txt":
        # No lockfile sits beside it: the file is its own lock only if every line is
        # an exact version with a hash (pip's hash-checking mode).
        locked = _pinned_requirements(_text(manifest) or "")
        entry.update(lockfile=entry["manifest"] if locked else None,
                     lockfileHash="sha256:" + sha256_file(manifest) if locked else None)
        return entry
    for candidate in LOCKFILES[manifest.name]:
        lock = folder / candidate
        if lock.is_file():
            entry.update(lockfile=lock.relative_to(root).as_posix(),
                         lockfileHash="sha256:" + sha256_file(lock))
            return entry
    entry.update(lockfile=None, lockfileHash=None)
    return entry


__all__ = [
    "GGUF",
    "INERT_FORMATS",
    "PICKLE",
    "SAFETENSORS",
    "UNKNOWN",
    "classify_weights_file",
    "observe_dependencies",
    "observe_weights",
]
