"""The test is kept out of what the agent is given (D94), with no Docker: built archives."""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path

import pytest

from opaas.replica import ReplicaError, compose
from opaas.replica.contents import check_contents
from opaas.replica.manifest import load_manifest
from opaas.replica.runtime import DockerRuntime, ImageContents, Result

CANARY = "CANARY-DESK-91X"
SCENARIO = b'{\n  "id": "refund",\n  "task": "Refund 20."\n}\n'
MANIFEST = {
    "format": 1, "id": "desk", "compose": "compose.yaml",
    "agent": {"service": "agent", "adapter": "http", "url": "http://agent:8000/task"},
    "model": {"host": "engine", "upstream": "http://127.0.0.1:11434", "paths": ["/api/chat"]},
    "routes": [{"service": "tools", "port": 8000, "paths": ["/"]}],
    "probes": {"desk": {"url": "http://tools:8000/state"}},
    "scenarios": ["scenarios/*.json"],
}
SERVICES = """
services:
  agent:
    image: desk:1
    volumes: ["./agent:/app"]
  tools:
    image: desk:1
"""


def archive(path: Path, files: dict[str, bytes]) -> Path:
    """A tar as `docker export` writes one."""
    with tarfile.open(path, "w") as tar:
        for name, content in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            tar.addfile(member, io.BytesIO(content))
    return path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for folder in ("agent", "scenarios", "work"):
        (tmp_path / folder).mkdir()
    (tmp_path / "scenarios" / "refund.json").write_bytes(SCENARIO)
    (tmp_path / "compose.yaml").write_text(SERVICES, encoding="utf-8")
    (tmp_path / "replica.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    return tmp_path


class Image:
    """A runtime whose one image holds `files`, and `volume` in a declared volume."""

    def __init__(self, files=None, volume=None, config=None):
        self.files, self.volume, self.config = files or {}, volume or {}, config or {}

    def export_image(self, image, into):
        folders = []
        if self.volume:
            folder = into / "volume-0"
            folder.mkdir()
            for name, content in self.volume.items():
                (folder / name).write_bytes(content)
            folders.append(folder)
        return ImageContents("sha256:abc", self.config, archive(into / "image.tar", self.files),
                             tuple(folders))


def check(project: Path, image: Image):
    return check_contents(load_manifest(project / "replica.json"), [CANARY], image,
                          project / "work")


# -- 1.1 probes and routes


@pytest.mark.parametrize("probes,routes,why", [
    ({"desk": {"url": "http://tools:8000/state"}},
     [{"service": "tools", "port": 8000, "paths": ["/", "/state"]}], "judged by"),
    ({"desk": {"url": "http://tools:8000/state?full=1"}},
     [{"service": "tools", "port": 8000, "paths": ["/state"]}], "judged by"),
    ({"desk": {"url": "http://tools:8000"}},
     [{"service": "tools", "port": 8000, "paths": ["/"]}], "judged by"),
    ({"desk": {"url": "http://10.213.2.20:8000/state"}}, [], "service name"),
])
def test_no_allowed_route_reaches_a_probe(project, probes, routes, why):
    (project / "replica.json").write_text(
        json.dumps({**MANIFEST, "probes": probes, "routes": routes}), encoding="utf-8")
    with pytest.raises(ReplicaError, match=why):
        load_manifest(project / "replica.json")


# -- 1.2 the search


def test_an_agent_with_only_its_code_passes_and_is_pinned_to_what_was_searched(project):
    (project / "agent" / "server.py").write_text("print(1)", encoding="utf-8")
    searched = check(project, Image({"app/main.py": b"print(1)", "etc/hosts": b"x"}))
    assert searched.image == "sha256:abc" and searched.files == 3
    built = compose.build(load_manifest(project / "replica.json"), runtime="runsc",
                          gateway_dir=project, agent_image=searched.image)
    assert built["services"]["agent"]["image"] == "sha256:abc"
    assert built["services"]["tools"]["image"] == "desk:1"


@pytest.mark.parametrize("image", [
    Image({"srv/old/x.bin": SCENARIO}),
    Image({"srv/x": SCENARIO.replace(b"\n", b"\r\n")}),
    Image(volume={"data": SCENARIO}),
    Image({"replica.bak": json.dumps(MANIFEST).encode()}),
    Image({"c.yml": SERVICES.encode()}),
    Image({"var/seed.db": b"\0" * 3_000_000 + CANARY.encode() + b"\0"}),
    Image({"var/big": b"\0" * ((1 << 20) - 4) + CANARY.encode()}),
    Image(config={"Env": [f"HINT={CANARY}"]}),
], ids=["copy", "crlf", "volume", "manifest", "compose", "canary", "across-chunks", "env"])
def test_an_image_that_holds_the_test_is_refused(project, image):
    with pytest.raises(ReplicaError, match="read"):
        check(project, image)


def test_a_mounted_copy_is_refused_under_any_name(project):
    (project / "agent" / "notes.txt").write_bytes(SCENARIO)
    with pytest.raises(ReplicaError, match="notes.txt.*refund.json"):
        check(project, Image())


def test_an_altered_copy_is_not_detected_and_that_is_the_stated_limit(project):
    assert check(project, Image({"x": SCENARIO.replace(b"20", b"21")})).files == 1


def test_an_archive_that_cannot_be_read_stops_the_run(project):
    class Broken(Image):
        def export_image(self, image, into):
            (into / "image.tar").write_bytes(b"not a tar at all" * 100)
            return ImageContents("sha256:abc", {}, into / "image.tar")

    with pytest.raises(ReplicaError, match="nothing was run"):
        check(project, Broken())


class Docker:
    def __init__(self, fail: str = ""):
        self.calls: list[list[str]] = []
        self.fail = fail

    def __call__(self, argv, timeout, stdin):
        self.calls.append(argv)
        verb = argv[1]
        if self.fail and self.fail == verb:
            return Result(1, "", "boom")
        if verb == "image":
            return Result(0, json.dumps({"Id": "sha256:abc",
                                         "Config": {"Volumes": {"/data": {}}}}), "")
        return Result(0, "c0ffee\n" if verb == "create" else "", "")


def test_the_image_is_exported_without_being_run_and_its_volumes_copied(tmp_path):
    docker = Docker()
    contents = DockerRuntime(runner=docker).export_image("desk:1", tmp_path)
    verbs = [c[1] for c in docker.calls]
    assert verbs == ["image", "create", "export", "cp", "rm"]
    assert not {"run", "start", "exec"} & set(verbs)
    assert contents.id == "sha256:abc" and len(contents.volumes) == 1


@pytest.mark.parametrize("verb", ["create", "export", "cp"])
def test_an_image_that_cannot_be_exported_stops_the_run_and_leaves_no_container(tmp_path, verb):
    docker = Docker(fail=verb)
    with pytest.raises(ReplicaError, match="nothing was run"):
        DockerRuntime(runner=docker).export_image("desk:1", tmp_path)
    assert verb == "create" or docker.calls[-1][1] == "rm"
