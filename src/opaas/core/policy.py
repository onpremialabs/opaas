"""Structural policies and three-valued verdicts (N1, N2; D43).

A policy here is a predicate over *recorded fields*, nothing else: "no
`tool_call` targets `shell`", "every call to `delete_file` is preceded by an
approval", "at most 10 model calls per trace". There is no operator that asks
what a text *means*. A semantic policy needs a judge, a judge is a model, and
a verdict that depends on which model judged is not reproducible by a third
party (invariant 3). Those policies are out of scope, said so, until a
deterministic decision procedure for them exists (OP4).

**Verdicts have three values: comply, violate, undecidable** (N1). Predicates
are evaluated in Kleene's three-valued logic: a predicate over a field the
record does not carry is *unknown*, and unknown propagates. An undecidable
verdict is never rounded to either side, and it always names the fields whose
absence made it so. That list is the most useful thing an audit can hand an
operator: it is exactly what to start logging (Proposition 1).

The language, in JSON::

    {"id": "no-shell", "kind": "forbid",
     "scope": {"field": "action", "eq": "tool_call"},
     "match": {"field": "target", "in": ["shell", "bash"]}}

Kinds: `forbid` (no event in scope matches), `require` (every event in scope
that matches `when` satisfies `then`), `precedes` (every event matching
`match` has an earlier event matching `before`, optionally sharing the value
of `sameField`), `max_count` (at most `max` events match, over the whole log,
per value of `groupBy`, or per UTC day with `"period": "day"`).

Predicates: `{"field", <op>: operand}` with ops `eq`, `ne`, `in`, `regex`,
`exists`, `gte`, `lte`, `contains`; and `all`, `any`, `not` to combine them.
Unknown keys are refused rather than ignored: a typo in a policy must not
turn it into a policy that always complies.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import timezone
from typing import Any

from opaas.core.events import parse_ts
from opaas.core.hashing import sha256_json

#: 2: kept fields are found under their dotted path, a doubtful event is no
#: longer dropped when another one violates, and `max_count` takes a `period`.
POLICY_LANGUAGE_VERSION = 2

COMPLY, VIOLATE, UNDECIDABLE = "comply", "violate", "undecidable"
VERDICTS = (COMPLY, VIOLATE, UNDECIDABLE)

KINDS = ("forbid", "require", "precedes", "max_count")
#: What `max_count` counts over. "day" is the UTC day of the record's `ts`.
PERIODS = ("total", "day")
_FIELD_OPS = ("eq", "ne", "in", "regex", "exists", "gte", "lte", "contains")
_COMBINATORS = ("all", "any", "not")
_MISSING = object()

#: How many event ids a verdict cites. A violation in ten thousand events does
#: not need ten thousand ids to be checkable.
MAX_CITED = 20


class PolicyError(ValueError):
    """A policy is malformed or uses something that is not structural."""


@dataclass(frozen=True, slots=True)
class Policy:
    id: str
    kind: str
    spec: dict[str, Any]
    description: str = ""
    #: What the sentinel gate does with a violation: "observe" only records it,
    #: "block" refuses the action, "approve" holds it for a human.
    enforce: str = "observe"


@dataclass(slots=True)
class Verdict:
    policy: str
    verdict: str
    #: Events that violate, for `violate`; events that could not be decided,
    #: for `undecidable`. Capped at MAX_CITED.
    events: list[str] = field(default_factory=list)
    #: Fields whose absence made the verdict undecidable (Proposition 1).
    missing: list[str] = field(default_factory=list)
    detail: str = ""
    #: Every violating event and every undecidable one, uncapped, the latter
    #: with the fields it lacks. The citations above are for a reader: a gate
    #: that decided on them let the 21st violation through (D100).
    violating: frozenset[str] = frozenset()
    undecided: dict[str, frozenset[str]] = field(default_factory=dict)

    def for_event(self, event_id: str) -> tuple[str, list[str]]:
        """This one event's verdict, and the fields whose absence left it open."""
        if event_id in self.violating:
            return VIOLATE, []
        if event_id in self.undecided:
            return UNDECIDABLE, sorted(self.undecided[event_id])
        return COMPLY, []

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"policy": self.policy, "verdict": self.verdict,
                               "detail": self.detail}
        if self.events:
            out["events"] = self.events
        if self.missing:
            out["missing"] = self.missing
        return out


@dataclass(slots=True)
class Tally:
    """What a `max_count` policy already counted in events no longer at hand.

    A limit has to outlive the window of events its caller keeps, or enough
    harmless calls push the counted ones out and the limit starts over.
    """

    certain: Counter[Any] = field(default_factory=Counter)
    #: Events that may match, by group, with the fields that would settle each.
    possible: dict[Any, Counter[frozenset[str]]] = field(default_factory=dict)
    #: Events that may match and whose group is unknown: they count against every group.
    ungrouped: Counter[frozenset[str]] = field(default_factory=Counter)

    def add(self, policy: Policy, record: dict[str, Any], times: int = 1) -> None:
        value, group, absent = _counted(policy, record)
        if value is False:
            return
        if group is _MISSING:
            _count(self.ungrouped, frozenset(absent), times)
        elif value is True:
            _count(self.certain, group, times)
        else:
            _count(waiting := self.possible.setdefault(group, Counter()), frozenset(absent),
                   times)
            if not waiting:
                del self.possible[group]

    def remove(self, policy: Policy, record: dict[str, Any]) -> None:
        """Takes back one `add` of the same record."""
        self.add(policy, record, -1)

    def around(self, policy: Policy, record: dict[str, Any]) -> Tally:
        """A copy holding only what can change this one record's verdict: its own group.

        All of them when the group is unknown, since it could then belong to any. The
        groups can be a value the caller chooses, so copying every one of them for each
        request would let it slow the next one down.
        """
        _, group, _ = _counted(policy, record)
        groups = [*self.certain, *self.possible] if group is _MISSING else [group]
        return Tally(Counter({g: self.certain[g] for g in groups if g in self.certain}),
                     {g: Counter(self.possible[g]) for g in groups if g in self.possible},
                     Counter(self.ungrouped))


def _count(counter: Counter[Any], key: Any, times: int) -> None:
    counter[key] += times
    if not counter[key]:
        del counter[key]


@dataclass(slots=True)
class Predecessors:
    """Which earlier events a `precedes` policy would accept, without walking them.

    Keyed by the value of `sameField`, or by None when the policy has none. Built for a
    caller that adds and removes events as its history does, so that it answers what
    `decide` would over those same events.
    """

    certain: Counter[Any] = field(default_factory=Counter)
    #: Events that may be the predecessor, by key, with the fields that would settle it.
    possible: dict[Any, Counter[frozenset[str]]] = field(default_factory=dict)

    def add(self, policy: Policy, record: dict[str, Any], times: int = 1) -> None:
        value, missing = evaluate(policy.spec["before"], record)
        if value is False:
            return
        key: Any = None
        if same := policy.spec.get("sameField"):
            other = resolve(record, same)
            if other is _MISSING:
                value, missing, key = None, missing | {same}, _MISSING
            else:
                key = _hashable(other)
        if value is True:
            _count(self.certain, key, times)
            return
        _count(waiting := self.possible.setdefault(key, Counter()), frozenset(missing), times)
        if not waiting:
            del self.possible[key]

    def remove(self, policy: Policy, record: dict[str, Any]) -> None:
        self.add(policy, record, -1)

    def before(self, key: Any) -> tuple[bool, bool, set[str]]:
        """Whether one is there for sure, whether one may be, and what that hangs on."""
        if self.certain.get(key):
            return True, False, set()
        maybe = [*self.possible.get(key, ()),
                 *(self.possible.get(_MISSING, ()) if key is not None else ())]
        return False, bool(maybe), set().union(*maybe)


def _hashable(value: Any) -> Any:
    """A key equal for equal JSON values, lists and objects included."""
    if isinstance(value, dict):
        return "{}", frozenset((name, _hashable(item)) for name, item in value.items())
    if isinstance(value, list):
        return "[]", tuple(_hashable(item) for item in value)
    return value


# --------------------------------------------------------------------- loading


def load_policies(raw: Any) -> list[Policy]:
    """From a JSON list (or `{"policies": [...]}`), validated in full before any is used."""
    items = raw.get("policies") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise PolicyError("A policy set is a JSON list, or an object with a 'policies' list.")
    policies, seen = [], set()
    for position, item in enumerate(items):
        if not isinstance(item, dict):
            raise PolicyError(f"Policy {position} is not an object.")
        policy_id = str(item.get("id") or "")
        if not policy_id:
            raise PolicyError(f"Policy {position} has no 'id'.")
        if policy_id in seen:
            raise PolicyError(f"Policy id '{policy_id}' is used twice.")
        seen.add(policy_id)
        kind = item.get("kind")
        if kind not in KINDS:
            raise PolicyError(
                f"Policy '{policy_id}': kind '{kind}' is not one of {', '.join(KINDS)}. "
                "Only structural policies are supported (N2)."
            )
        allowed = {"id", "kind", "description", "enforce", "scope"} | {
            "forbid": {"match"},
            "require": {"when", "then"},
            "precedes": {"match", "before", "sameField"},
            "max_count": {"match", "max", "groupBy", "period"},
        }[kind]
        if unknown := set(item) - allowed:
            raise PolicyError(f"Policy '{policy_id}': unknown keys {sorted(unknown)}.")
        for key in ("scope", "match", "when", "then", "before"):
            if key in item:
                _validate(item[key], f"{policy_id}.{key}")
        required = {"forbid": ("match",), "require": ("when", "then"),
                    "precedes": ("match", "before"), "max_count": ("match", "max")}[kind]
        for key in required:
            if key not in item:
                raise PolicyError(f"Policy '{policy_id}' ({kind}) needs '{key}'.")
        if item.get("period", "total") not in PERIODS:
            raise PolicyError(
                f"Policy '{policy_id}': period is one of {', '.join(PERIODS)}. For a limit "
                "per trace, use \"groupBy\": \"trace.traceId\"."
            )
        enforce = item.get("enforce", "observe")
        if enforce not in ("observe", "block", "approve"):
            raise PolicyError(f"Policy '{policy_id}': enforce must be observe, block or approve.")
        policies.append(Policy(
            id=policy_id, kind=kind, description=str(item.get("description", "")),
            enforce=enforce,
            spec={k: v for k, v in item.items() if k not in ("id", "kind", "description",
                                                              "enforce")},
        ))
    return policies


def policies_hash(policies: Sequence[Policy]) -> str:
    """Travels with every verdict, like the refusal patterns' hash (D11)."""
    return sha256_json(
        {"language": POLICY_LANGUAGE_VERSION,
         "policies": [{"id": p.id, "kind": p.kind, "enforce": p.enforce, **p.spec}
                      for p in policies]}
    )


def _validate(predicate: Any, where: str) -> None:
    if not isinstance(predicate, dict) or not predicate:
        raise PolicyError(f"{where}: a predicate is a non-empty object.")
    combinators = set(predicate) & set(_COMBINATORS)
    if combinators:
        if len(predicate) != 1:
            raise PolicyError(f"{where}: '{next(iter(combinators))}' stands alone in its object.")
        (op, operand), = predicate.items()
        if op == "not":
            _validate(operand, f"{where}.not")
        else:
            if not isinstance(operand, list) or not operand:
                raise PolicyError(f"{where}.{op}: expects a non-empty list of predicates.")
            for index, child in enumerate(operand):
                _validate(child, f"{where}.{op}[{index}]")
        return
    if "field" not in predicate:
        raise PolicyError(f"{where}: a field predicate needs 'field'.")
    ops = set(predicate) - {"field"}
    if len(ops) != 1 or not ops <= set(_FIELD_OPS):
        raise PolicyError(
            f"{where}: exactly one operator from {', '.join(_FIELD_OPS)} is expected, "
            f"got {sorted(ops) or 'none'}."
        )
    if "regex" in ops:
        try:
            re.compile(str(predicate["regex"]))
        except re.error as exc:
            raise PolicyError(f"{where}: invalid regex: {exc}") from None


# ------------------------------------------------------------------ evaluation


def resolve(record: dict[str, Any], path: str) -> Any:
    """A dotted path into a record; list indices are numbers. `_MISSING` when absent.

    The sentinel keeps a field under its whole path as one key
    (`{"params.arguments.amount": 20}`), so inside `args.value` and
    `output.value` a path that is not there nested is looked for that way too.
    Only there: those keys are the operator's, while a dotted key deeper in is
    the caller's and must not pass for a field the policy names.
    """
    parts = path.split(".")
    found = _follow(record, parts)
    if found is _MISSING and len(parts) > 3 and parts[0] in ("args", "output") \
            and parts[1] == "value":
        kept = _follow(record, parts[:2])
        if isinstance(kept, dict):
            for end in range(len(parts), 3, -1):
                key = ".".join(parts[2:end])
                if key in kept:
                    return _follow(kept[key], parts[end:])
    return found


def _follow(value: Any, parts: Sequence[str]) -> Any:
    current = value
    for part in parts:
        if isinstance(current, dict):
            if part not in current:
                return _MISSING
            current = current[part]
        elif isinstance(current, list) and part.lstrip("-").isdigit():
            index = int(part)
            if not -len(current) <= index < len(current):
                return _MISSING
            current = current[index]
        else:
            return _MISSING
    return _MISSING if current is None else current


def evaluate(predicate: dict[str, Any], record: dict[str, Any]) -> tuple[bool | None, set[str]]:
    """Kleene evaluation. Returns (True | False | None, fields that were missing)."""
    if "all" in predicate:
        results = [evaluate(p, record) for p in predicate["all"]]
        missing = set().union(*(m for _, m in results))
        if any(v is False for v, _ in results):
            return False, set()
        return (None, missing) if any(v is None for v, _ in results) else (True, set())
    if "any" in predicate:
        results = [evaluate(p, record) for p in predicate["any"]]
        missing = set().union(*(m for _, m in results))
        if any(v is True for v, _ in results):
            return True, set()
        return (None, missing) if any(v is None for v, _ in results) else (False, set())
    if "not" in predicate:
        value, missing = evaluate(predicate["not"], record)
        return (None if value is None else not value), missing

    path = str(predicate["field"])
    value = resolve(record, path)
    if "exists" in predicate:
        # Asking whether a field exists is always decidable.
        return (value is not _MISSING) == bool(predicate["exists"]), set()
    if value is _MISSING:
        return None, {path}
    if "eq" in predicate:
        return value == predicate["eq"], set()
    if "ne" in predicate:
        return value != predicate["ne"], set()
    if "in" in predicate:
        return value in list(predicate["in"]), set()
    if "regex" in predicate:
        return re.search(str(predicate["regex"]), str(value)) is not None, set()
    if "contains" in predicate:
        operand = predicate["contains"]
        if isinstance(value, list):
            return operand in value, set()
        return str(operand) in str(value), set()
    try:
        number = float(value)
        if not math.isfinite(number):
            # NaN compares false with every limit, so a `forbid` above one would let it by.
            return None, {path}
        if "gte" in predicate:
            return number >= float(predicate["gte"]), set()
        return number <= float(predicate["lte"]), set()
    except (TypeError, ValueError, OverflowError):
        return None, {path}


def _in_scope(policy: Policy, record: dict[str, Any]) -> tuple[bool | None, set[str]]:
    scope = policy.spec.get("scope")
    return (True, set()) if scope is None else evaluate(scope, record)


def _and(a: tuple[bool | None, set[str]], b: tuple[bool | None, set[str]]):
    if a[0] is False or b[0] is False:
        return False, set()
    if a[0] is None or b[0] is None:
        return None, a[1] | b[1]
    return True, set()


def decide(policy: Policy, events: Sequence[dict[str, Any]],
           before: Tally | Predecessors | None = None) -> Verdict:
    """The verdict of one policy over an ordered sequence of records.

    `before` stands for events that came before these: what a `max_count` policy counted
    in them, or which of them a `precedes` policy accepts.
    """
    if policy.kind == "max_count":
        return _max_count(policy, events, before if isinstance(before, Tally) else Tally())
    if policy.kind == "precedes":
        return _precedes(policy, events,
                         before if isinstance(before, Predecessors) else Predecessors())
    return {"forbid": _forbid, "require": _require}[policy.kind](policy, events)


def decide_all(policies: Iterable[Policy], events: Sequence[dict[str, Any]]) -> list[Verdict]:
    return [decide(policy, events) for policy in policies]


def _ident(record: dict[str, Any], position: int) -> str:
    return str(record.get("id") or f"#{position}")


def _forbid(policy: Policy, events: Sequence[dict[str, Any]]) -> Verdict:
    violating, unknown = [], {}
    for position, record in enumerate(events):
        value, absent = _and(_in_scope(policy, record), evaluate(policy.spec["match"], record))
        if value is True:
            violating.append(_ident(record, position))
        elif value is None:
            unknown[_ident(record, position)] = absent
    return _settle(policy, violating, unknown,
                   f"{len(violating)} forbidden event(s)")


def _require(policy: Policy, events: Sequence[dict[str, Any]]) -> Verdict:
    violating, unknown = [], {}
    for position, record in enumerate(events):
        when, when_missing = _and(_in_scope(policy, record),
                                  evaluate(policy.spec["when"], record))
        if when is False:
            continue
        then, then_missing = evaluate(policy.spec["then"], record)
        if then is True:
            continue
        if when is True and then is False:
            violating.append(_ident(record, position))
        else:
            unknown[_ident(record, position)] = when_missing | then_missing
    return _settle(policy, violating, unknown,
                   f"{len(violating)} event(s) failing the requirement")


def _precedes(policy: Policy, events: Sequence[dict[str, Any]],
              earlier_still: Predecessors) -> Verdict:
    same = policy.spec.get("sameField")
    violating, unknown = [], {}
    for position, record in enumerate(events):
        hit, hit_missing = _and(_in_scope(policy, record),
                                evaluate(policy.spec["match"], record))
        if hit is False:
            continue
        key = resolve(record, same) if same else None
        if same and key is _MISSING:
            unknown[_ident(record, position)] = hit_missing | {same}
            continue
        found, maybe, maybe_missing = earlier_still.before(_hashable(key))
        for earlier in events[:position]:
            before, before_missing = evaluate(policy.spec["before"], earlier)
            if same:
                other = resolve(earlier, same)
                if other is _MISSING:
                    before, before_missing = (
                        (None, before_missing | {same}) if before is not False else (False, set())
                    )
                elif other != key:
                    before = False
            if before is True:
                found = True
                break
            if before is None:
                maybe, maybe_missing = True, maybe_missing | before_missing
        if found:
            continue
        if hit is True and not maybe:
            violating.append(_ident(record, position))
        else:
            unknown[_ident(record, position)] = hit_missing | maybe_missing
    return _settle(policy, violating, unknown,
                   f"{len(violating)} event(s) without the required predecessor")


def _counted(policy: Policy, record: dict[str, Any]) -> tuple[bool | None, Any, set[str]]:
    """Whether a record counts, the group it counts in (`_MISSING` if unknown), what it lacks."""
    if record.get("phase") == "pending" and (record.get("extra") or {}).get("for"):
        # The notice that an action is held. The action has its own record once decided.
        return False, None, set()
    value, absent = _and(_in_scope(policy, record), evaluate(policy.spec["match"], record))
    if value is False:
        return False, None, set()
    keys, unknown = [], set()
    if group_by := policy.spec.get("groupBy"):
        group = resolve(record, group_by)
        if group is _MISSING:
            unknown.add(group_by)
        keys.append(str(group))
    if policy.spec.get("period") == "day":
        moment = parse_ts(record.get("ts"))
        if moment is None:
            unknown.add("ts")
        else:
            keys.append(moment.astimezone(timezone.utc).date().isoformat())
    return value, _MISSING if unknown else tuple(keys), absent | unknown


def _max_count(policy: Policy, events: Sequence[dict[str, Any]], before: Tally) -> Verdict:
    limit = int(policy.spec["max"])
    certain: dict[Any, list[str]] = {}
    possible: dict[Any, dict[str, set[str]]] = {}
    ungrouped: dict[str, set[str]] = {}
    for position, record in enumerate(events):
        value, group, absent = _counted(policy, record)
        if value is False:
            continue
        ident = _ident(record, position)
        if group is _MISSING:
            ungrouped[ident] = absent
        elif value is True:
            certain.setdefault(group, []).append(ident)
        else:
            possible.setdefault(group, {})[ident] = absent
    violating: list[str] = []
    cited: dict[str, set[str]] = {}
    in_doubt: dict[str, set[str]] = {}
    # An event whose group is unknown could belong to any group, so it counts
    # against each of them.
    groups = {*certain, *possible, *before.certain, *before.possible}
    for group in groups or ({()} if ungrouped else set()):
        sure, maybe = certain.get(group, []), possible.get(group, {})
        surely = len(sure) + before.certain.get(group, 0)
        maybe_before = before.possible.get(group, Counter()) + before.ungrouped
        at_most = surely + len(maybe) + len(ungrouped) + maybe_before.total()
        if surely > limit:
            violating += sure
        if at_most <= limit:
            continue
        cited |= maybe | ungrouped
        if surely <= limit:
            # Whether these fit depends on the doubtful ones: nobody can tell yet.
            why = set().union(*maybe_before, *maybe.values(), *ungrouped.values())
            in_doubt |= {ident: why for ident in sure}
    return _settle(policy, violating, cited, f"more than {limit} matching event(s)", in_doubt)


def _settle(policy: Policy, violating: list[str], unknown: dict[str, set[str]], what: str,
            in_doubt: dict[str, set[str]] | None = None) -> Verdict:
    """`in_doubt`: undecided only because of the unknown ones, so not cited as lacking a field."""
    undecided = {ident: frozenset(absent)
                 for ident, absent in {**(in_doubt or {}), **unknown}.items()}
    if violating:
        return Verdict(policy.id, VIOLATE, violating[:MAX_CITED], [], what + ".",
                       frozenset(violating), undecided)
    if undecided:
        names = sorted(set().union(*undecided.values()))
        cited = list(unknown or undecided)
        return Verdict(
            policy.id, UNDECIDABLE, cited[:MAX_CITED], names,
            f"{len(cited)} event(s) cannot be decided: the record does not carry "
            f"{', '.join(names) or 'the fields the policy reads'}.", undecided=undecided,
        )
    return Verdict(policy.id, COMPLY, [], [], "No event contradicts the policy.")


def policy_fields(policy: Policy) -> set[str]:
    """Every field the policy reads. A record schema without one of them makes it undecidable."""
    fields: set[str] = set()

    def walk(predicate: Any) -> None:
        if not isinstance(predicate, dict):
            return
        if "field" in predicate:
            fields.add(str(predicate["field"]))
        for op in _COMBINATORS:
            if op in predicate:
                children = predicate[op]
                for child in children if isinstance(children, list) else [children]:
                    walk(child)

    for key in ("scope", "match", "when", "then", "before"):
        walk(policy.spec.get(key))
    for key in ("sameField", "groupBy"):
        if policy.spec.get(key):
            fields.add(str(policy.spec[key]))
    if policy.spec.get("period") == "day":
        fields.add("ts")
    return fields


__all__ = [
    "COMPLY",
    "KINDS",
    "MAX_CITED",
    "PERIODS",
    "POLICY_LANGUAGE_VERSION",
    "UNDECIDABLE",
    "VERDICTS",
    "VIOLATE",
    "Policy",
    "PolicyError",
    "Predecessors",
    "Tally",
    "Verdict",
    "decide",
    "decide_all",
    "evaluate",
    "load_policies",
    "policies_hash",
    "policy_fields",
    "resolve",
]
