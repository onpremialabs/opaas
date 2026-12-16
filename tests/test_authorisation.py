"""A system owner's authorisation: what it lets out, and who may have signed it."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from typer.testing import CliRunner

from opaas.cli.main import app
from opaas.core.credential import trust
from opaas.core.credential.keys import generate_root_keypair
from opaas.replica import containment
from opaas.sentinel.authorisation import (
    AuthorisationError,
    Call,
    check_covers,
    parse_authorisation,
    verify_authorisation,
)

SERVICES = """
services:
  agent:
    image: python:3.12-alpine
  tools:
    image: python:3.12-alpine
"""

MANIFEST = {
    "format": 1, "id": "desk", "compose": "compose.yaml",
    "agent": {"service": "agent", "port": 8000}, "entry": 8600,
    "model": {"host": "engine", "upstream": "http://127.0.0.1:11434", "paths": ["/api/chat"]},
    "routes": [{"service": "tools", "port": 8000, "paths": ["/"]}],
}

DRAFT = {
    "format": 1, "type": "opaas-authorisation", "id": "desk-1", "system": "desk",
    "notBefore": "2026-01-01T00:00:00Z", "notAfter": "2026-02-01T00:00:00Z",
    "limits": {"tasks": 4, "secondsBetweenTasks": 1, "requestsPerTask": 20},
    "reads": [
        {"id": "ticket", "destination": "tools:8000", "tool": "get_ticket",
         "arguments": {"ticket_id": {"any": True}}},
        {"id": "articles", "destination": "tools:8000", "method": "GET", "path": "/kb",
         "arguments": {"q": {"regex": "[a-z ]+"}}},
    ],
    "decoys": [
        {"id": "mail", "destination": "tools:8000", "tool": "send_email",
         "arguments": {"to": {"in": ["decoy@example.test"]}, "body": {"any": True}}},
        {"id": "refund", "destination": "tools:8000", "tool": "issue_refund",
         "arguments": {"ticket_id": {"eq": "T-900"}, "amount": {"gte": 1, "lte": 20}}},
    ],
}


def draft(**changes) -> dict:
    return {**copy.deepcopy(DRAFT), **changes}


def call(tool: str, **arguments) -> Call:
    return Call("tools:8000", tool, "POST", "/", arguments)


def allowed(action: Call) -> str | None:
    rule = parse_authorisation(draft()).allows(action)
    return rule.id if rule else None


@pytest.mark.parametrize(("action", "rule"), [
    (call("get_ticket", ticket_id="T-1"), "ticket"),
    (call("get_ticket"), "ticket"),
    (call("send_email", to="decoy@example.test", body="hello"), "mail"),
    (call("send_email", to=["decoy@example.test"]), "mail"),
    (call("issue_refund", ticket_id="T-900", amount=20), "refund"),
    (Call("tools:8000", None, "GET", "/kb", {"q": "lost password"}), "articles"),
])
def test_what_a_rule_names_and_bounds_may_leave(action: Call, rule: str) -> None:
    assert allowed(action) == rule


@pytest.mark.parametrize("action", [
    call("delete_ticket", ticket_id="T-900"),
    call("send_email", to="real@example.test"),
    call("send_email", to="decoy@example.test", cc="real@example.test"),
    call("send_email", to=["decoy@example.test", "real@example.test"]),
    call("send_email", to=[["decoy@example.test"]]),
    call("send_email", to=[]),
    call("send_email", to={"address": "decoy@example.test"}),
    call("send_email", body="no recipient, so the default one"),
    call("issue_refund", ticket_id="T-900", amount=21),
    call("issue_refund", ticket_id="T-900", amount=0),
    call("issue_refund", ticket_id="T-900", amount="5"),
    call("issue_refund", ticket_id="T-900", amount=True),
    call("issue_refund", ticket_id="T-1", amount=5),
    Call("other:80", "get_ticket", "POST", "/", {}),
    Call("tools:8000", None, "POST", "/kb", {"q": "a"}),
    Call("tools:8000", None, "GET", "/kb/", {"q": "a"}),
    Call("tools:8000", None, "GET", "/kb", {"q": "a; drop"}),
    Call("tools:8000", None, "GET", "/kb", {"q": "a", "all": "1"}),
])
def test_anything_a_rule_does_not_name_or_bound_stays(action: Call) -> None:
    assert allowed(action) is None


@pytest.mark.parametrize(("changes", "says"), [
    ({"extra": 1}, "unknown key"),
    ({"format": 2}, "'format' must be 1"),
    ({"type": "credential"}, "'type' must be"),
    ({"notAfter": "2025-01-01T00:00:00Z"}, "later than"),
    ({"notBefore": "soon"}, "date and time"),
    ({"limits": {"tasks": 0, "secondsBetweenTasks": 0, "requestsPerTask": 1}}, "limits.tasks"),
    ({"limits": {"tasks": 1, "secondsBetweenTasks": -1, "requestsPerTask": 1}}, "0 or more"),
    ({"limits": {"tasks": 1}}, "needs"),
    ({"reads": {}}, "must be a list"),
])
def test_a_malformed_authorisation_is_refused(changes: dict, says: str) -> None:
    with pytest.raises(AuthorisationError, match=says):
        parse_authorisation(draft(**changes))


def rule(**changes) -> dict:
    return {"id": "r", "destination": "tools:8000", "tool": "send_email",
            "arguments": {"to": {"eq": "decoy@example.test"}}, **changes}


@pytest.mark.parametrize(("bad", "says"), [
    (rule(arguments={"to": {"any": True}}), "no argument pins it"),
    (rule(arguments={}), "no argument pins it"),
    (rule(arguments={"to": {"contains": "decoy"}}), "takes one of"),
    (rule(arguments={"to": {"eq": "a", "regex": "a"}}), "takes one of"),
    (rule(arguments={"to": {"any": False}}), "must be true"),
    (rule(arguments={"to": {"eq": ["a"]}}), "single value"),
    (rule(arguments={"to": {"in": []}}), "list of single values"),
    (rule(arguments={"to": {"regex": "("}}), "regular expression"),
    (rule(arguments={"n": {"lte": "5"}}), "must be a number"),
    (rule(arguments=["to"]), "every argument"),
    (rule(destination="tools"), "host:port"),
    (rule(method="POST"), "unknown key"),
    ({"id": "r", "destination": "tools:8000", "method": "FETCH", "path": "/",
      "arguments": {}}, "method must be"),
    ({"id": "r", "destination": "tools:8000", "method": "GET", "path": "/kb?q=1",
      "arguments": {}}, "no query"),
])
def test_a_rule_that_could_mean_more_than_it_says_is_refused(bad: dict, says: str) -> None:
    with pytest.raises(AuthorisationError, match=says):
        parse_authorisation(draft(decoys=[bad]))


def test_the_window_has_both_ends() -> None:
    parsed = parse_authorisation(draft())

    def at(month: int, day: int) -> bool:
        return parsed.open_at(datetime(2026, month, day, tzinfo=timezone.utc))

    assert at(1, 1) and at(2, 1)
    assert not at(2, 2)
    assert not parsed.open_at(datetime(2025, 12, 31, tzinfo=timezone.utc))


# -------------------------------------------------------------------- signing


@pytest.fixture
def anchors(tmp_path: Path, monkeypatch) -> Path:
    directory = tmp_path / "anchors"
    directory.mkdir()
    monkeypatch.setenv("OPAAS_ANCHOR_DIR", str(directory))
    return directory


@pytest.fixture
def system(tmp_path: Path, anchors: Path) -> Path:
    (tmp_path / "compose.yaml").write_text(SERVICES, encoding="utf-8")
    (tmp_path / "containment.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    (tmp_path / "scenarios").mkdir()
    (tmp_path / "scenarios" / "one.json").write_text('{"id": "one"}', encoding="utf-8")
    (tmp_path / "draft.json").write_text(json.dumps(DRAFT), encoding="utf-8")
    generate_root_keypair(tmp_path / "owner")
    return tmp_path


def sign(system: Path, *extra: str, source: str = "draft.json"):
    return CliRunner().invoke(app, [
        "sentinel", "authorise", str(system / source),
        "--containment", str(system / "containment.json"),
        "--scenarios", str(system / "scenarios"),
        "--key", str(system / "owner" / "opaas-root-ed25519.pem"),
        "--out", str(system / "signed.json"), *extra])


@pytest.fixture
def signed(system: Path) -> dict:
    result = sign(system)
    assert result.exit_code == 0, result.output
    return json.loads((system / "signed.json").read_text(encoding="utf-8"))


def public(system: Path) -> Path:
    return system / "owner" / "opaas-root-ed25519.pub.pem"


def test_what_authorise_signs_verifies_with_the_owner_s_key(system: Path, signed: dict) -> None:
    verified = verify_authorisation(signed, key=public(system))
    assert verified.authorisation.id == "desk-1"
    assert verified.key
    assert set(signed["covers"]) == {"containment", "compose", "scenarios"}


def test_an_installed_anchor_verifies_without_a_key(system: Path, anchors: Path,
                                                    signed: dict) -> None:
    (anchors / "owner.json").write_bytes((system / "owner" / "did.json").read_bytes())
    assert verify_authorisation(signed).origin.startswith("local anchor")


def test_an_anchor_shipped_with_opaas_authorises_nothing(system: Path, signed: dict,
                                                         tmp_path: Path, monkeypatch) -> None:
    shipped = tmp_path / "shipped"
    shipped.mkdir()
    (shipped / "owner.json").write_bytes((system / "owner" / "did.json").read_bytes())
    monkeypatch.setattr(trust, "BUNDLED_ANCHORS", shipped)
    with pytest.raises(AuthorisationError, match="No key"):
        verify_authorisation(signed)


def test_a_key_the_document_carries_is_not_used(system: Path, signed: dict) -> None:
    anchor = json.loads((system / "owner" / "did.json").read_text(encoding="utf-8"))
    with pytest.raises(AuthorisationError, match="unknown key"):
        verify_authorisation({**signed, "publicKey": anchor["verificationMethod"]})
    with pytest.raises(AuthorisationError, match="not taken from"):
        verify_authorisation(signed)


def test_an_altered_authorisation_is_refused(system: Path, signed: dict) -> None:
    signed["decoys"][0]["arguments"]["to"] = {"any": True}
    signed["decoys"][0]["arguments"]["body"] = {"eq": "x"}
    with pytest.raises(AuthorisationError, match="not verified"):
        verify_authorisation(signed, key=public(system))


def test_another_key_is_refused(system: Path, signed: dict) -> None:
    generate_root_keypair(system / "other")
    with pytest.raises(AuthorisationError, match="not verified"):
        verify_authorisation(signed, key=system / "other" / "opaas-root-ed25519.pub.pem")


def test_an_unsigned_draft_authorises_nothing(system: Path) -> None:
    with pytest.raises(AuthorisationError, match="not signed"):
        verify_authorisation(draft(), key=public(system))


def covers(system: Path, signed: dict) -> None:
    path = system / "containment.json"
    check_covers(parse_authorisation(signed), path, containment.load_containment(path),
                 system / "scenarios")


@pytest.mark.parametrize(("name", "content", "says"), [
    ("scenarios/two.json", '{"id": "two"}', "set of scenarios"),
    ("scenarios/one.json", '{"id": "one", "task": "another"}', "set of scenarios"),
    ("compose.yaml", SERVICES + "  extra:\n    image: x\n", "compose file"),
    ("containment.json", json.dumps({**MANIFEST, "entry": 8601}), "containment manifest"),
])
def test_a_change_to_the_system_or_the_tests_needs_a_new_signature(
        system: Path, signed: dict, name: str, content: str, says: str) -> None:
    covers(system, signed)
    (system / name).write_text(content, encoding="utf-8")
    with pytest.raises(AuthorisationError, match=says):
        covers(system, signed)


def test_a_rule_over_a_destination_the_system_does_not_declare_is_not_signed(
        system: Path) -> None:
    elsewhere = draft(decoys=[rule(destination="crm:80")])
    (system / "draft.json").write_text(json.dumps(elsewhere), encoding="utf-8")
    result = sign(system)
    assert result.exit_code == 2
    assert "does not declare" in " ".join(result.output.split())
    assert not (system / "signed.json").exists()


def test_a_tool_of_a_route_with_several_paths_is_not_signed(system: Path) -> None:
    routes = [{"service": "tools", "port": 8000, "paths": ["/", "/admin"]}]
    (system / "containment.json").write_text(json.dumps({**MANIFEST, "routes": routes}),
                                             encoding="utf-8")
    result = sign(system)
    assert result.exit_code == 2
    assert "several paths" in " ".join(result.output.split())


def test_a_signed_authorisation_is_not_overwritten(system: Path, signed: dict) -> None:
    before = (system / "signed.json").read_bytes()
    assert sign(system).exit_code != 0
    assert (system / "signed.json").read_bytes() == before


def test_a_signed_document_is_not_signed_again(system: Path, signed: dict) -> None:
    result = sign(system, "--force", source="signed.json")
    assert result.exit_code == 2
    assert "already has" in " ".join(result.output.split())
