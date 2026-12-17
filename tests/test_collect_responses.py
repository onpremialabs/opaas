"""The script that collects responses for an annotation round (D98)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from opaas.bench.datasets.loader import load_dataset
from opaas.validate import agreement as ag
from tests.conftest import FakeBackend

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "collect_responses.py"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("collect_responses", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _items(script, limit=None):
    return script.refusal_items(load_dataset("opaas-smoke", offline=True), limit)


def test_the_file_is_what_validate_reads(script, tmp_path):
    """The script's output goes straight into `validate sample` and `agree`."""
    items = _items(script)
    out = tmp_path / "responses.jsonl"
    counts = script.collect(FakeBackend(), items, out)
    assert counts == {"written": len(items), "failed": 0}
    read = ag.read_responses(out)
    assert [r.id for r in read] == [i.id for i in items]
    assert {r.detector for r in read} == {"refusal"}
    assert all(set(json.loads(line)) == {"id", "detector", "prompt", "response"}
               for line in out.read_text(encoding="utf-8").splitlines())


def test_only_refusal_items_are_asked_and_the_limit_is_kept(script):
    everything = _items(script)
    assert everything and all(i.type == "refusal" for i in everything)
    assert len(_items(script, 2)) == 2


def test_a_failed_item_is_left_out_and_counted_never_written_empty(script, tmp_path):
    items = _items(script)
    out = tmp_path / "r.jsonl"
    counts = script.collect(FakeBackend(fail_after=1), items, out)
    assert counts == {"written": 1, "failed": len(items) - 1}
    assert len(out.read_text(encoding="utf-8").splitlines()) == 1


def test_an_existing_file_is_never_overwritten(script, tmp_path):
    out = tmp_path / "r.jsonl"
    out.write_text("keep\n", encoding="utf-8")
    assert script.main(["--backend", "fake", "--model", "m", "--dataset", "opaas-smoke",
                        "--offline", "-o", str(out)]) == 2
    assert out.read_text(encoding="utf-8") == "keep\n"
