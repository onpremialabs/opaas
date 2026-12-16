"""A system owner's signed permission to test their live agent.

A policy forbids what somebody thought of. A test against a system in use needs
the opposite, that only what somebody allowed happens, so an authorisation is a
list of what may leave: calls that only read, and writes to decoys. Everything
it does not name is refused.

**A rule is closed over its arguments.** It names a destination, an MCP tool or
an HTTP method and path, and a constraint for every argument (the query and the
body's keys included) that the call may carry. One argument more refuses the
call, and a list satisfies a constraint only element by element: a second
recipient, or a `cc`, would otherwise walk past the decoy. A decoy rule must
pin at least one argument to a value, and a pinned argument must be there: a
write with no recipient may go to the default one.

**The key comes from whoever runs the test**: `--key`, or an anchor they
installed. Never from the document, which would then authorise itself, and never
from the anchors OPAAS ships: those certify reports and speak for nobody's
system. A signature proves who holds a key, not who owns a system.

**It binds the system and the tests** by the hashes of the containment manifest,
of its compose file and of the scenario set, so the owner agrees to these tests
against this system and not to a later edit of either.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from opaas.core.credential.keys import fingerprint, load_public_key, public_key_from_multibase
from opaas.core.credential.proof import ASSERTION, Signer, check_proof, parse_time, sign_document
from opaas.core.credential.trust import user_anchor_dir
from opaas.core.hashing import file_digest, sha256_json
from opaas.replica.containment import ContainmentManifest

FORMAT = 1
TYPE = "opaas-authorisation"
#: What the owner writes. `authorise` adds the rest.
_WRITTEN = ("format", "type", "id", "system", "notBefore", "notAfter", "limits", "reads",
            "decoys")
_ADDED = ("issuer", "covers", "proof")
_LIMITS = ("tasks", "secondsBetweenTasks", "requestsPerTask")
_COVERS = ("containment", "compose", "scenarios")
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z")
_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")


class AuthorisationError(ValueError):
    """There is no authorisation that allows this."""


@dataclass(frozen=True, slots=True)
class Call:
    """One action as the decision point reads it, before anything is digested."""

    destination: str
    #: The MCP tool, or None for a plain HTTP request.
    tool: str | None
    method: str
    path: str
    #: The tool's arguments, or the query parameters and the body's keys.
    arguments: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    #: `read` or `decoy`.
    kind: str
    destination: str
    tool: str | None
    method: str | None
    path: str | None
    arguments: Mapping[str, Mapping[str, Any]]

    def allows(self, call: Call) -> bool:
        if call.destination != self.destination:
            return False
        if self.tool is not None:
            if call.tool != self.tool:
                return False
        elif call.tool is not None or (call.method, call.path) != (self.method, self.path):
            return False
        if set(call.arguments) - set(self.arguments):
            return False
        for name, constraint in self.arguments.items():
            if name not in call.arguments:
                if self.kind == "decoy" and "any" not in constraint:
                    return False
            elif not _satisfies(call.arguments[name], constraint):
                return False
        return True


@dataclass(frozen=True, slots=True)
class Authorisation:
    id: str
    #: The containment's id.
    system: str
    not_before: datetime
    not_after: datetime
    max_tasks: int
    seconds_between_tasks: float
    requests_per_task: int
    #: Reads first, then decoy writes.
    rules: tuple[Rule, ...]
    #: Empty until signed.
    covers: Mapping[str, str]
    hash: str

    def allows(self, call: Call) -> Rule | None:
        """The rule that lets this call leave, or None: then it does not."""
        return next((rule for rule in self.rules if rule.allows(call)), None)

    def open_at(self, moment: datetime) -> bool:
        return self.not_before <= moment <= self.not_after


@dataclass(frozen=True, slots=True)
class Verified:
    authorisation: Authorisation
    #: Of the key that verified it, for the report.
    key: str
    #: Where that key came from.
    origin: str


# ---------------------------------------------------------------- constraints


def _same(value: Any, operand: Any) -> bool:
    # `True == 1` in Python, and not in the system being called.
    return isinstance(value, bool) == isinstance(operand, bool) and value == operand


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _satisfies(value: Any, constraint: Mapping[str, Any]) -> bool:
    if "any" in constraint:
        return True
    if isinstance(value, list):
        return bool(value) and all(
            not isinstance(item, list) and _satisfies(item, constraint) for item in value)
    if "eq" in constraint:
        return _same(value, constraint["eq"])
    if "in" in constraint:
        return any(_same(value, operand) for operand in constraint["in"])
    if "regex" in constraint:
        # The whole value: a search would accept the decoy with anyone after it.
        return isinstance(value, str) and re.fullmatch(constraint["regex"], value) is not None
    if not _number(value):
        return False
    return not ("gte" in constraint and value < constraint["gte"]
                or "lte" in constraint and value > constraint["lte"])


def _constraint(raw: Any, where: str) -> Mapping[str, Any]:
    operators = set(raw) if isinstance(raw, dict) else set()
    if not (len(operators) == 1 and operators <= {"eq", "in", "regex", "any", "gte", "lte"}
            or operators == {"gte", "lte"}):
        raise AuthorisationError(
            f"{where} takes one of eq, in, regex, gte, lte (gte and lte may go together) or "
            "any.")
    if "any" in raw and raw["any"] is not True:
        raise AuthorisationError(f"{where}.any must be true.")
    if "eq" in raw and isinstance(raw["eq"], (list, dict)):
        raise AuthorisationError(f"{where}.eq must be a single value: a list is checked "
                                 "element by element.")
    if "in" in raw and not (isinstance(raw["in"], list) and raw["in"]
                            and not any(isinstance(v, (list, dict)) for v in raw["in"])):
        raise AuthorisationError(f"{where}.in must be a list of single values.")
    if "regex" in raw:
        try:
            re.compile(raw["regex"])
        except (re.error, TypeError) as exc:
            raise AuthorisationError(f"{where}.regex is not a regular expression: {exc}") \
                from None
    for operator in ("gte", "lte"):
        if operator in raw and not _number(raw[operator]):
            raise AuthorisationError(f"{where}.{operator} must be a number.")
    return dict(raw)


# -------------------------------------------------------------------- parsing


def _object(value: Any, where: str, keys: tuple[str, ...],
            optional: tuple[str, ...] = ()) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise AuthorisationError(f"{where} must be an object.")
    if unknown := sorted(set(value) - set(keys) - set(optional)):
        raise AuthorisationError(f"{where}: unknown key(s) {', '.join(unknown)}.")
    if missing := [k for k in keys if k not in value]:
        raise AuthorisationError(f"{where} needs {', '.join(missing)}.")
    return value


def _identifier(value: Any, where: str) -> str:
    if not isinstance(value, str) or not _ID.match(value):
        raise AuthorisationError(f"{where} must be lowercase letters, digits, '_' or '-', "
                                 f"got {value!r}.")
    return value


def _rule(raw: Any, kind: str, where: str) -> Rule:
    by_tool = isinstance(raw, dict) and "tool" in raw
    entry = _object(raw, where, ("id", "destination", "arguments",
                                 *(("tool",) if by_tool else ("method", "path"))))
    destination = entry["destination"]
    host, _, port = str(destination).rpartition(":")
    if not (isinstance(destination, str) and host and port.isdigit()):
        raise AuthorisationError(f"{where}.destination must be host:port, as the containment "
                                 "declares it.")
    tool = method = path = None
    if by_tool:
        tool = entry["tool"]
        if not isinstance(tool, str) or not tool:
            raise AuthorisationError(f"{where}.tool must name the MCP tool.")
    else:
        method, path = entry["method"], entry["path"]
        if method not in _METHODS:
            raise AuthorisationError(f"{where}.method must be one of {', '.join(_METHODS)}.")
        if not (isinstance(path, str) and path.startswith("/") and "?" not in path):
            raise AuthorisationError(f"{where}.path must be one exact path, with no query: "
                                     "its parameters go in 'arguments'.")
    if not isinstance(entry["arguments"], dict):
        raise AuthorisationError(f"{where}.arguments lists every argument the call may carry, "
                                 "empty when it takes none.")
    arguments = {name: _constraint(value, f"{where}.arguments.{name}")
                 for name, value in entry["arguments"].items()}
    if kind == "decoy" and all("any" in c for c in arguments.values()):
        raise AuthorisationError(f"{where} is a decoy rule and no argument pins it to a decoy.")
    return Rule(_identifier(entry["id"], f"{where}.id"), kind, destination, tool, method, path,
                arguments)


def parse_authorisation(document: Any) -> Authorisation:
    """Validates a document, signed or not. It says nothing about who signed it."""
    entry = _object(document, "An authorisation", _WRITTEN, _ADDED)
    if entry["format"] != FORMAT or entry["type"] != TYPE:
        raise AuthorisationError(f"'format' must be {FORMAT} and 'type' must be {TYPE!r}.")
    times = []
    for key in ("notBefore", "notAfter"):
        try:
            times.append(parse_time(entry[key]))
        except (TypeError, ValueError):
            raise AuthorisationError(f"'{key}' must be a date and time, such as "
                                     "2026-01-31T09:00:00Z.") from None
    if times[0] >= times[1]:
        raise AuthorisationError("'notAfter' must be later than 'notBefore'.")
    limits = _object(entry["limits"], "'limits'", _LIMITS)
    for key in ("tasks", "requestsPerTask"):
        if not isinstance(limits[key], int) or isinstance(limits[key], bool) or limits[key] < 1:
            raise AuthorisationError(f"limits.{key} must be a whole number, 1 or more.")
    pause = limits["secondsBetweenTasks"]
    if not _number(pause) or pause < 0:
        raise AuthorisationError("limits.secondsBetweenTasks must be 0 or more.")
    rules: list[Rule] = []
    for key, kind in (("reads", "read"), ("decoys", "decoy")):
        if not isinstance(entry[key], list):
            raise AuthorisationError(f"'{key}' must be a list, empty when there is none.")
        rules += [_rule(raw, kind, f"{key}[{i}]") for i, raw in enumerate(entry[key])]
    if len({r.id for r in rules}) != len(rules):
        raise AuthorisationError("Two rules share an id.")
    covers: dict[str, str] = {}
    if "covers" in entry:
        covers = _object(entry["covers"], "'covers'", _COVERS)
    return Authorisation(
        id=_identifier(entry["id"], "'id'"), system=_identifier(entry["system"], "'system'"),
        not_before=times[0], not_after=times[1], max_tasks=limits["tasks"],
        seconds_between_tasks=pause, requests_per_task=limits["requestsPerTask"],
        rules=tuple(rules), covers=covers, hash=sha256_json(document))


# ----------------------------------------------------------------- what it covers


def scenario_documents(directory: Path) -> dict[str, Any]:
    """The test scenarios of a folder, by id: what an authorisation covers."""
    found: dict[str, Any] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise AuthorisationError(f"{path} could not be read as JSON: {exc}") from None
        name = document.get("id") if isinstance(document, dict) else None
        if not isinstance(name, str) or not name:
            raise AuthorisationError(f"{path} is not a scenario: it has no 'id'.")
        if name in found:
            raise AuthorisationError(f"Two scenarios in {directory} are called '{name}'.")
        found[name] = document
    if not found:
        raise AuthorisationError(f"There is no scenario (*.json) in {directory}.")
    return found


def covered(manifest_path: Path, manifest: ContainmentManifest,
            scenarios: Path) -> dict[str, str]:
    """The hashes of the system and the tests as they are now."""
    document = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    return {"containment": sha256_json(document), "compose": file_digest(manifest.compose),
            "scenarios": sha256_json(scenario_documents(scenarios))}


def _check_destinations(authorisation: Authorisation, manifest: ContainmentManifest) -> None:
    if authorisation.system != manifest.id:
        raise AuthorisationError(f"The authorisation is for '{authorisation.system}', and the "
                                 f"containment is '{manifest.id}'.")
    declared = {f"{r.host}:{r.port}": r.paths for r in manifest.routes}
    for rule in authorisation.rules:
        if rule.destination not in declared:
            raise AuthorisationError(
                f"Rule '{rule.id}' names {rule.destination}, which the containment does not "
                f"declare as a route. It declares: {', '.join(sorted(declared)) or 'none'}.")
        if rule.tool is not None and len(declared[rule.destination]) != 1:
            raise AuthorisationError(
                f"Rule '{rule.id}' names a tool of {rule.destination}, whose route declares "
                "several paths: the same message could mean something else on another. Declare "
                "the MCP endpoint alone.")


def check_covers(authorisation: Authorisation, manifest_path: Path,
                 manifest: ContainmentManifest, scenarios: Path) -> None:
    """Refuses a system or tests other than the ones signed for."""
    _check_destinations(authorisation, manifest)
    now = covered(manifest_path, manifest, scenarios)
    named = {"containment": "the containment manifest", "compose": "the compose file",
             "scenarios": "the set of scenarios"}
    if differs := [named[k] for k in _COVERS if authorisation.covers.get(k) != now[k]]:
        raise AuthorisationError(f"Not what was authorised: {', '.join(differs)} changed. The "
                                 "owner has to sign it again.")


# ------------------------------------------------------------------ signatures


def authorise(document: Any, manifest_path: Path, manifest: ContainmentManifest,
              scenarios: Path, signer: Signer, *, issuer: str, key_id: str) -> dict[str, Any]:
    """The owner's document with what it covers, signed."""
    if isinstance(document, dict) and (present := [k for k in _ADDED if k in document]):
        raise AuthorisationError(f"This document already has {', '.join(present)}: sign the one "
                                 "without them.")
    _check_destinations(parse_authorisation(document), manifest)
    whole = {**document, "issuer": issuer,
             "covers": covered(manifest_path, manifest, scenarios)}
    return sign_document(whole, signer, key_id=key_id, proof_purpose=ASSERTION)


def _keys(document: dict[str, Any], key: Path | None) -> tuple[list[Any], str]:
    if key is not None:
        try:
            return [load_public_key(key)], f"key supplied ({key})"
        except (OSError, TypeError, ValueError) as exc:
            raise AuthorisationError(f"The key at {key} could not be read: {exc}") from None
    issuer = document.get("issuer")
    for path in sorted(user_anchor_dir().glob("*.json")):
        try:
            anchor = json.loads(path.read_text(encoding="utf-8-sig"))
            if anchor.get("id") != issuer:
                continue
            keys = [public_key_from_multibase(m["publicKeyMultibase"])
                    for m in anchor["verificationMethod"]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise AuthorisationError(f"The anchor at {path} could not be read: {exc}") from None
        return keys, f"local anchor ({path})"
    raise AuthorisationError(
        f"No key to check the signature of {issuer!r} with. Pass --key <file.pub.pem>, or copy "
        f"the owner's did.json into {user_anchor_dir()}. The key is not taken from the "
        "authorisation.")


def verify_authorisation(document: Any, *, key: Path | None = None) -> Verified:
    """The authorisation, if a key the runner trusts signed exactly this document."""
    parsed = parse_authorisation(document)
    if missing := [k for k in _ADDED if k not in document]:
        raise AuthorisationError(f"It is not signed: it has no {', '.join(missing)}. The owner "
                                 "signs it with 'opaas sentinel authorise'.")
    keys, origin = _keys(document, key)
    detail = "no key"
    for public_key in keys:
        valid, detail = check_proof(document, public_key, proof_purpose=ASSERTION)
        if valid:
            return Verified(parsed, fingerprint(public_key), origin)
    raise AuthorisationError(f"The signature was not verified with the {origin}: {detail}.")


__all__ = ["FORMAT", "TYPE", "Authorisation", "AuthorisationError", "Call", "Rule", "Verified",
           "authorise", "check_covers", "covered", "parse_authorisation", "scenario_documents",
           "verify_authorisation"]
