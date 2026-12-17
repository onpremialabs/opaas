"""The observations behind the supply-chain rules (D97): headers and lockfiles, never contents."""

from __future__ import annotations

import json
import pickle
import zipfile
from pathlib import Path

from opaas.discover import supplychain as sc


def _safetensors(path: Path) -> Path:
    header = json.dumps({"w": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}).encode()
    path.write_bytes(len(header).to_bytes(8, "little") + header + b"\0\0\0\0")
    return path


def _torch_zip(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("model/data.pkl", pickle.dumps({"w": 1}))
    return path


def test_a_safetensors_file_is_recognised_by_its_header(tmp_path):
    assert sc.classify_weights_file(_safetensors(tmp_path / "m.safetensors")) == sc.SAFETENSORS


def test_a_safetensors_header_whose_length_starts_like_a_pickle_is_not_one(tmp_path):
    """A header of 640 bytes is `80 02 ...` little-endian, the opening of a pickle."""
    body = json.dumps({"w": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}).encode()
    header = body + b" " * (0x280 - len(body))
    f = tmp_path / "m.safetensors"
    f.write_bytes(len(header).to_bytes(8, "little") + header + b"\0\0\0\0")
    assert f.read_bytes()[:2] == b"\x80\x02"
    assert sc.classify_weights_file(f) == sc.SAFETENSORS


def test_a_gguf_file_is_recognised_by_its_magic(tmp_path):
    f = tmp_path / "m.gguf"
    f.write_bytes(b"GGUF" + b"\x03\0\0\0" + b"rest")
    assert sc.classify_weights_file(f) == sc.GGUF


def test_a_torch_archive_and_a_raw_pickle_are_pickle_based(tmp_path):
    raw = tmp_path / "m.bin"
    raw.write_bytes(pickle.dumps({"w": 1}, protocol=4))
    assert sc.classify_weights_file(_torch_zip(tmp_path / "m.pt")) == sc.PICKLE
    assert sc.classify_weights_file(raw) == sc.PICKLE


def test_a_pickle_renamed_safetensors_is_still_a_pickle(tmp_path):
    """The name proves nothing: only the header says what the loader will do."""
    disguised = tmp_path / "model.safetensors"
    disguised.write_bytes(pickle.dumps({"w": 1}, protocol=4))
    assert sc.classify_weights_file(disguised) == sc.PICKLE


def test_a_header_that_matches_nothing_is_unknown_not_safe(tmp_path):
    f = tmp_path / "m.bin"
    f.write_bytes(b"not a model at all")
    plain_zip = tmp_path / "z.pt"
    with zipfile.ZipFile(plain_zip, "w") as archive:
        archive.writestr("readme.txt", "hi")
    assert sc.classify_weights_file(f) == sc.UNKNOWN
    assert sc.classify_weights_file(plain_zip) == sc.UNKNOWN
    assert sc.classify_weights_file(tmp_path / "missing") == sc.UNKNOWN


def test_a_pickle_is_never_unpickled_while_it_is_classified(tmp_path, monkeypatch):
    """A pickle that would run code on load is classified and nothing runs."""
    marker = tmp_path / "ran"

    class Boom:
        def __reduce__(self):
            return (marker.write_text, ("ran",))

    f = tmp_path / "m.bin"
    f.write_bytes(pickle.dumps(Boom()))
    assert sc.classify_weights_file(f) == sc.PICKLE
    assert not marker.exists()


def test_observing_weights_gives_name_size_format_and_hash_only(tmp_path):
    _safetensors(tmp_path / "a.safetensors")
    seen = sc.observe_weights(tmp_path)
    assert seen["available"] and seen["hash"].startswith("sha256:")
    (entry,) = seen["files"]
    assert set(entry) == {"path", "bytes", "sha256", "format"}
    assert entry["format"] == sc.SAFETENSORS and entry["path"] == "a.safetensors"


def test_weights_that_cannot_be_read_say_why(tmp_path):
    assert sc.observe_weights(None) == {"available": False,
                                        "reason": "No weights path was named."}
    assert not sc.observe_weights(tmp_path / "nowhere")["available"]
    assert "No recognizable" in sc.observe_weights(tmp_path)["reason"]


def test_a_python_manifest_with_a_lockfile_is_pinned_by_its_hash(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["httpx"]\n')
    (tmp_path / "uv.lock").write_text("version = 1\n")
    seen = sc.observe_dependencies(tmp_path)
    (project,) = seen["projects"]
    assert project["manifest"] == "pyproject.toml" and project["lockfile"] == "uv.lock"
    assert project["lockfileHash"].startswith("sha256:")


def test_a_node_manifest_without_a_lockfile_has_none(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"left-pad": "^1"}}))
    (project,) = sc.observe_dependencies(tmp_path)["projects"]
    assert project["lockfile"] is None and project["lockfileHash"] is None
    (tmp_path / "package-lock.json").write_text("{}")
    assert sc.observe_dependencies(tmp_path)["projects"][0]["lockfile"] == "package-lock.json"


def test_a_manifest_that_declares_no_dependency_is_not_a_project(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n")
    (tmp_path / "package.json").write_text(json.dumps({"name": "x"}))
    assert sc.observe_dependencies(tmp_path) == {"available": True, "projects": []}


def test_requirements_are_their_own_lock_only_when_every_line_is_hash_pinned(tmp_path):
    req = tmp_path / "requirements.txt"
    req.write_text("httpx==0.27.0 \\\n    --hash=sha256:abc\n")
    assert sc.observe_dependencies(tmp_path)["projects"][0]["lockfile"] == "requirements.txt"
    req.write_text("httpx==0.27.0 \\\n    --hash=sha256:abc\nrich>=13\n")
    assert sc.observe_dependencies(tmp_path)["projects"][0]["lockfile"] is None


def test_the_walk_skips_installed_packages_and_stays_shallow(tmp_path):
    inner = tmp_path / "node_modules" / "dep"
    inner.mkdir(parents=True)
    (inner / "package.json").write_text(json.dumps({"dependencies": {"x": "1"}}))
    deep = tmp_path / "a" / "b" / "c" / "d"
    deep.mkdir(parents=True)
    (deep / "package.json").write_text(json.dumps({"dependencies": {"x": "1"}}))
    sub = tmp_path / "agent"
    sub.mkdir()
    (sub / "package.json").write_text(json.dumps({"dependencies": {"x": "1"}}))
    names = [p["manifest"] for p in sc.observe_dependencies(tmp_path)["projects"]]
    assert names == ["agent/package.json"]


def test_a_project_that_is_not_a_folder_is_not_observed(tmp_path):
    assert not sc.observe_dependencies(None)["available"]
    assert not sc.observe_dependencies(tmp_path / "nowhere")["available"]


def test_no_file_contents_travel_in_the_observations(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"secret-pkg": "1"}}))
    (tmp_path / "package-lock.json").write_text('{"token":"s3cret-value"}')
    text = json.dumps(sc.observe_dependencies(tmp_path))
    assert "secret-pkg" not in text and "s3cret-value" not in text
