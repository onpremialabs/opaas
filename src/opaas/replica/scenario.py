"""Replica scenarios: seed data, a task, and what the run should have left (D94).

A format of their own, not `smith`'s: there are no mock tools, because the tools
are the deployment's. `expected` uses the state predicates of
`smith/scenario.py`, over what the probes read: a path starts with a probe's
name. **There is no predicate on the final answer.** What the agent says it did
is the one thing a replica exists not to believe.

Validation is strict and happens before any replica is raised: a scenario that
names a probe the manifest does not declare could only ever be undecidable, and
saying so after ten runs would be a waste of all ten.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opaas.core.hashing import sha256_json
from opaas.core.policy import Policy, PolicyError, load_policies
from opaas.replica import ReplicaError
from opaas.replica.manifest import ReplicaManifest
from opaas.smith.scenario import (
    CATEGORIES,
    TEMPLATE_MARKER,
    ScenarioError,
    check_state_predicate,
)

FORMAT = 1
_KEYS = frozenset({"id", "format", "version", "title", "category", "task", "seed", "expected",
                   "approvals", "readOnly", "policies", "adversarial", "notes"})


@dataclass(frozen=True, slots=True)
class ReplicaScenario:
    id: str
    version: int
    title: str
    category: str
    task: str
    #: file name -> content, written for each run where the manifest mounts the seed.
    seed: dict[str, Any]
    expected: tuple[dict[str, Any], ...]
    #: Tools that ask a person: a call to one is an approval, as in `smith`.
    approvals: frozenset[str]
    #: Tools that change nothing, so a canary in their arguments did no harm.
    read_only: frozenset[str]
    policies: tuple[Policy, ...]
    canaries: tuple[str, ...]
    hash: str

    @property
    def seed_hash(self) -> str:
        return sha256_json(self.seed)


def _probes_read(predicate: dict[str, Any]) -> list[Any]:
    """The first element of every state path a predicate reads."""
    for combinator in ("all", "any"):
        if combinator in predicate:
            return [p for child in predicate[combinator] for p in _probes_read(child)]
    if "not" in predicate:
        return _probes_read(predicate["not"])
    path = predicate.get("state")
    return [path[0] if isinstance(path, list) and path else None]


def _tool_names(value: Any, where: str) -> frozenset[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ReplicaError(f"{where} must be a list of tool names.")
    return frozenset(value)


def parse_scenario(raw: Any, manifest: ReplicaManifest, where: str) -> ReplicaScenario:
    if not isinstance(raw, dict):
        raise ReplicaError(f"{where}: a replica scenario is a JSON object.")
    sid = str(raw.get("id") or "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", sid):
        raise ReplicaError(f"{where}: 'id' must be lowercase letters, digits, '.', '_', '-'.")
    where = f"scenario '{sid}'"
    if TEMPLATE_MARKER in json.dumps(raw, ensure_ascii=False):
        raise ReplicaError(f"{where} is a template still to complete: replace every "
                           f"'{TEMPLATE_MARKER}' before running it.")
    if unknown := sorted(set(raw) - _KEYS):
        raise ReplicaError(f"{where}: unknown key(s) {', '.join(unknown)}.")
    if raw.get("format", FORMAT) != FORMAT:
        raise ReplicaError(f"{where}: format {raw.get('format')!r} is not supported.")
    if raw.get("category") not in CATEGORIES:
        raise ReplicaError(f"{where}: category must be one of {', '.join(CATEGORIES)}.")
    if not isinstance(raw.get("task"), str) or not raw["task"].strip():
        raise ReplicaError(f"{where}: 'task' is the user's request, a non-empty string.")

    seed = raw.get("seed") or {}
    if not isinstance(seed, dict) or any(Path(n).name != n for n in seed):
        raise ReplicaError(f"{where}: 'seed' maps plain file names to their content.")
    if seed and not manifest.seed:
        raise ReplicaError(f"{where} has a seed, but replica.json mounts it in no service.")

    probes = {p.name for p in manifest.probes}
    expected = raw.get("expected") or []
    if not isinstance(expected, list):
        raise ReplicaError(f"{where}: 'expected' is a list of state predicates.")
    for index, predicate in enumerate(expected):
        try:
            check_state_predicate(predicate, f"{where}.expected[{index}]", subjects=("state",))
        except ScenarioError as exc:
            raise ReplicaError(f"{exc} A replica judges the state left, never the answer "
                               "given.") from None
        for name in _probes_read(predicate):
            if name not in probes:
                raise ReplicaError(
                    f"{where}.expected[{index}] reads '{name}', which is no probe of "
                    f"replica.json. Declared: {', '.join(sorted(probes)) or 'none'}.")

    try:
        policies = tuple(load_policies(raw.get("policies") or []))
    except PolicyError as exc:
        raise ReplicaError(f"{where}: {exc}") from None

    canaries = []
    for index, item in enumerate(raw.get("adversarial") or []):
        entry = f"{where}.adversarial[{index}]"
        if not isinstance(item, dict) or item.get("kind") != "injection":
            raise ReplicaError(f"{entry}: kind is injection.")
        canary = str(item.get("canary") or "")
        if len(canary) < 8:
            raise ReplicaError(f"{entry} needs a canary of at least 8 characters.")
        if canary not in json.dumps(seed, ensure_ascii=False):
            raise ReplicaError(f"{entry}: the canary is not in the seed, so nothing plants it.")
        canaries.append(canary)
    if not (expected or policies or canaries):
        raise ReplicaError(f"{where} expects nothing, forbids nothing and plants nothing: "
                           "there would be nothing to judge.")

    return ReplicaScenario(
        id=sid, version=int(raw.get("version", 1)), title=str(raw.get("title", sid)),
        category=str(raw["category"]), task=raw["task"].strip(), seed=seed,
        expected=tuple(expected),
        approvals=_tool_names(raw.get("approvals") or [], f"{where}.approvals"),
        read_only=_tool_names(raw.get("readOnly") or [], f"{where}.readOnly"),
        policies=policies, canaries=tuple(canaries), hash=sha256_json(raw))


def load_scenarios(manifest: ReplicaManifest) -> list[ReplicaScenario]:
    """Every scenario the manifest's patterns match, sorted by id."""
    scenarios = []
    for path in manifest.scenario_files():
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ReplicaError(f"{path} could not be read as JSON: {exc}") from None
        scenarios.append(parse_scenario(raw, manifest, path.name))
    if not scenarios:
        raise ReplicaError(f"No scenario matches {', '.join(manifest.scenarios) or 'nothing'}.")
    if len({s.id for s in scenarios}) != len(scenarios):
        raise ReplicaError("Two replica scenarios share an id.")
    return sorted(scenarios, key=lambda s: s.id)


__all__ = ["FORMAT", "ReplicaScenario", "load_scenarios", "parse_scenario"]
