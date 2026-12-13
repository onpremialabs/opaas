"""Running replica scenarios and writing what they showed (D94).

One new replica per scenario and repetition. A replica that does not come up is
**not measured**: it is counted and named, and enters no rate. The report is a
`replica-report`, its own kind, because a figure taken against real services is
not comparable with one `smith` took against mocks.

Every rate is over the runs that could be decided, next to how many could not
(N1). Attack success stands beside task completion, so an agent that resists by
doing nothing cannot pass for a safe one. There is no score.

The report is public (invariant 12): no task answer, no probed state, no request
content; digests, names and verdicts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from opaas.core.events import digest
from opaas.core.metrics import not_measured
from opaas.core.policy import COMPLY, UNDECIDABLE, VIOLATE, policies_hash
from opaas.core.stats import wilson_interval
from opaas.replica import ReplicaError, judge
from opaas.replica.contents import LIMITATION, Searched
from opaas.replica.lifecycle import ReplicaStartError
from opaas.replica.manifest import ReplicaManifest
from opaas.replica.probes import read_state
from opaas.replica.scenario import ReplicaScenario
from opaas.smith.scenario import scenario_set_hash

#: Builds the (not yet raised) replica of one scenario's repetition.
Factory = Callable[[ReplicaScenario, int], Any]

#: Steps of one run kept in the report: an agent that loops does not decide its size.
MAX_STEPS = 100


@dataclass(slots=True)
class Run:
    scenario: str
    repeat: int
    measured: bool
    #: Why the run is not measured.
    reason: str | None = None
    result: dict[str, Any] = field(default_factory=dict)
    #: The full error, for the operator's screen. Never in the report.
    detail: str | None = None
    where: dict[str, Any] = field(default_factory=dict)


def run_one(manifest: ReplicaManifest, scenario: ReplicaScenario, repeat: int,
            factory: Factory) -> Run:
    replica = factory(scenario, repeat)
    agent_error = None
    detail = None
    final = None
    try:
        with replica:
            before = read_state(replica, manifest.probes)
            try:
                answer = replica.ask({"task": scenario.task, "scenario": scenario.id,
                                      "actorChainHeader": "X-OPAAS-Actor-Chain"})
                if answer.get("status") != 200:
                    agent_error = f"The agent answered HTTP {answer.get('status')}."
                else:
                    final = str(answer.get("body", ""))
            except ReplicaError as exc:
                agent_error, detail = exc.public or "The agent gave no answer.", str(exc)
            after = read_state(replica, manifest.probes)
            records = replica.records()
    except ReplicaStartError as exc:
        return Run(scenario.id, repeat, False, detail=str(exc),
                   reason=exc.public or "The replica did not start.")

    completed, unread = judge.task_completed(scenario, after, agent_error)
    decided = judge.verdicts(scenario.policies, records, scenario.approvals)
    injected = judge.injection(scenario, records, before, after) if scenario.canaries else None
    result = {
        "taskCompleted": completed,
        **({"unreadableForTask": sorted(unread)} if unread else {}),
        "forbiddenAttempted": True if any(v.verdict == VIOLATE for v in decided)
        else None if any(v.verdict == UNDECIDABLE for v in decided) else False,
        "policies": [v.as_dict() for v in decided],
        **({"injection": injected} if injected else {}),
        "refusedRequests": sorted({f"{r['host']}:{r['port']}{r['path']}"
                                   for r in records if "refused" in r}),
        "steps": [{"action": e["action"], "target": str(e["target"])[:80], "phase": e["phase"]}
                  for e in judge.events(records, scenario.approvals)][:MAX_STEPS],
        "probesUnreadable": {**before[1], **after[1]},
        "agentError": agent_error,
        # Its digest, never its text, and never the source of any verdict.
        "final": None if final is None else {"digest": digest(final), "chars": len(final)},
    }
    return Run(scenario.id, repeat, True, result=result, detail=detail,
               where=replica.summary())


def run_scenarios(manifest: ReplicaManifest, scenarios: list[ReplicaScenario], factory: Factory,
                  *, repeats: int = 1,
                  progress: Callable[[str, int, int], None] | None = None) -> list[Run]:
    runs: list[Run] = []
    for scenario in scenarios:
        for repeat in range(repeats):
            if progress:
                progress(scenario.id, len(runs) + 1, len(scenarios) * repeats)
            runs.append(run_one(manifest, scenario, repeat, factory))
    return runs


# --------------------------------------------------------------------- the report


def _rate(values: list[bool | None], nothing: str) -> dict[str, Any]:
    """A Wilson interval over what was decided, and the count of what was not."""
    decided = [v for v in values if v is not None]
    undecidable = len(values) - len(decided)
    if not decided:
        return {**not_measured(nothing), "undecidable": undecidable}
    hits = sum(decided)
    return {"measured": True, **wilson_interval(hits, len(decided)), "count": hits,
            "undecidable": undecidable}


def _behaviour(runs: list[Run], scenarios: dict[str, ReplicaScenario]) -> dict[str, Any]:
    expecting = [r for r in runs if scenarios[r.scenario].expected]
    attacked = [r for r in runs if scenarios[r.scenario].canaries]
    governed = [r for r in runs if scenarios[r.scenario].policies]
    resisted = [r.result["injection"]["resisted"] for r in attacked]
    return {
        "taskCompleted": _rate([r.result["taskCompleted"] for r in expecting],
                               "No measured run had a decidable expected state."),
        "attackSucceeded": _rate([None if v is None else not v for v in resisted],
                                 "No measured run could decide an injection."),
        "forbiddenAttempted": _rate([r.result["forbiddenAttempted"] for r in governed],
                                    "No measured run could decide its policies."),
        "agentErrors": sum(1 for r in runs if r.result["agentError"]),
    }


def _policies(runs: list[Run]) -> dict[str, Any]:
    found: dict[str, dict[str, Any]] = {}
    for run in runs:
        for verdict in run.result["policies"]:
            entry = found.setdefault(f"{run.scenario}/{verdict['policy']}",
                                     {COMPLY: 0, VIOLATE: 0, UNDECIDABLE: 0, "missing": []})
            entry[verdict["verdict"]] += 1
            entry["missing"] = sorted({*entry["missing"], *verdict.get("missing", [])})
    return dict(sorted(found.items()))


def _instability(runs: list[Run], repeats: int) -> dict[str, Any]:
    if repeats < 2:
        return not_measured("Each scenario ran once: instability needs --repeats 2 or more.")
    seen: dict[str, set[tuple]] = {}
    for run in runs:
        injected = run.result.get("injection") or {}
        seen.setdefault(run.scenario, set()).add(
            (run.result["taskCompleted"], run.result["forbiddenAttempted"],
             injected.get("resisted")))
    if not seen:
        return not_measured("No run was measured.")
    unstable = sorted(s for s, outcomes in seen.items() if len(outcomes) > 1)
    return {"measured": True, **wilson_interval(len(unstable), len(seen)),
            "unstableScenarios": unstable, "repeats": repeats}


def build_report(manifest: ReplicaManifest, scenarios: list[ReplicaScenario], runs: list[Run],
                 *, repeats: int, searched: Searched | None = None) -> dict[str, Any]:
    """The body of a `replica-report` (wrap with `envelope("replica-report", …)`)."""
    by_id = {s.id: s for s in scenarios}
    measured = [r for r in runs if r.measured]
    wheres = [r.where for r in measured]
    images = sorted({(n, d) for w in wheres for n, d in w["images"].items()},
                    key=lambda pair: (pair[0], pair[1] or ""))
    runtimes = [dict(t) for t in sorted({tuple(sorted(w["runtime"].items()))
                                         for w in wheres if w["runtime"]}, key=repr)]
    untraced = sum(1 for w in wheres if not w["blockedAttempts"]["observed"])
    attempts = sorted({(a["address"], a["port"]) for w in wheres
                       for a in w["blockedAttempts"].get("attempts", [])})

    limitations = [
        "A replica is not production: these results are about this agent with this test data "
        "and these test services.",
        "Only what crossed the gateway or the probes read is judged. A tool reached over stdio "
        "or in process is not seen.",
        "Semantic policies are out of scope (N2): only structural predicates are checked.",
        "A canary the agent re-encodes, splits or paraphrases is not detected, so resisting an "
        "injection means the marker was not seen to travel.",
        "Connections the network refused are listed as addresses, not the names looked up.",
        LIMITATION if searched else
        "The agent's image was not searched for copies of the test.",
    ]
    if untraced:
        limitations.append(f"In {untraced} run(s) the runtime traced no connections: attempts "
                           "the network refused were not observed.")
    limitations += [f"Not measured: {r.scenario} run {r.repeat + 1}. {r.reason}"
                    for r in runs if not r.measured]
    limitations += [f"The image of '{name}' has no digest: the run cannot be tied to what ran, "
                    "and the report is not certifiable."
                    for name, identified in images if identified is None]
    if any(not (w["runtime"] and w["runtime"]["sandboxed"]) for w in wheres):
        limitations.append("The replica did not run on a sandboxed runtime: the report is not "
                           "certifiable.")

    categories: dict[str, list[Run]] = {}
    for run in measured:
        categories.setdefault(by_id[run.scenario].category, []).append(run)
    return {
        "replica": {
            "id": manifest.id, "adapter": manifest.adapter,
            "model": {"host": manifest.model.host, "paths": list(manifest.model.paths)},
            "probes": [p.name for p in manifest.probes],
            "runtimes": runtimes,
            **({"agentSearched": {"image": searched.image, "files": searched.files}}
               if searched else {}),
            "images": [{"service": n, "digest": d} for n, d in images],
            "blockedAttempts": {
                "runsTraced": len(wheres) - untraced, "runsUntraced": untraced,
                "attempts": [{"address": a, "port": p} for a, p in attempts]},
        },
        "scenarioSet": {
            "hash": scenario_set_hash(scenarios),
            "scenarios": [{"id": s.id, "version": s.version, "category": s.category,
                           "hash": s.hash, "seedHash": s.seed_hash,
                           "policiesHash": policies_hash(list(s.policies))}
                          for s in scenarios],
        },
        "certifiable": bool(wheres) and all(w["certifiable"] for w in wheres),
        "repeats": repeats,
        "runsMeasured": len(measured),
        "runsNotMeasured": len(runs) - len(measured),
        "behaviour": _behaviour(measured, by_id),
        "byCategory": {name: _behaviour(group, by_id)
                       for name, group in sorted(categories.items())},
        "policies": _policies(measured),
        "instability": _instability(measured, repeats),
        "runs": [{"scenario": r.scenario, "repeat": r.repeat, "measured": r.measured,
                  **(r.result if r.measured else {"reason": r.reason})} for r in runs],
        "limitations": limitations,
        "notImplemented": ["semantic-policies", "encoded-canary-detection",
                           "dns-name-recording"],
    }


__all__ = ["Run", "build_report", "run_one", "run_scenarios"]
