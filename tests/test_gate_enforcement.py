"""The gate holds for every event: not only the first twenty, one at a time, or until a restart."""

import gzip
import json
import threading
import time

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from typer.testing import CliRunner

from opaas.cli.main import app
from opaas.core.events import EventLog, read_log
from opaas.core.integrity import assess_log, parse_head
from opaas.core.policy import (
    COMPLY,
    MAX_CITED,
    UNDECIDABLE,
    VIOLATE,
    PolicyError,
    decide,
    load_policies,
    resolve,
)
from opaas.inquest import audit, import_records, parse_degradation
from opaas.sentinel.gate import ApprovalQueue
from opaas.sentinel.proxy import DEFAULT_KEEP, SentinelProxy

REFUND = {"field": "target", "eq": "refund"}
NO_REFUND = {"id": "no-refund", "kind": "forbid", "enforce": "block", "match": REFUND}
FIVE = {"id": "five", "kind": "max_count", "max": 5, "enforce": "block", "match": REFUND}
AMOUNT = "params.arguments.amount"


class Gated:
    """A gate in front of a tool server that counts what reached it."""

    def __init__(self, tmp_path, *policies, delay=0.0, keep=(), destinations=False, **kwargs):
        self.path = tmp_path / "events.jsonl"
        self.executed = []
        self.destinations = destinations

        def answer(request):
            self.executed.append(json.loads(request.content))
            time.sleep(delay)
            return httpx.Response(200, json={"ok": True})

        self.proxy = SentinelProxy(
            "http://tools.test", EventLog(self.path, signing_key=kwargs.pop("key", None)),
            policies=load_policies(list(policies)), mode="gate", keep=(*DEFAULT_KEEP, *keep),
            transport=httpx.MockTransport(answer),
            destinations={"tools": "http://tools.test"} if destinations else None, **kwargs)

    def call(self, tool="refund", arguments=None, **headers):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": tool, "arguments": arguments or {}}}).encode()
        if self.destinations:
            headers["X-OPAAS-Destination"] = "tools"
        response = self.proxy.handle("POST", "/mcp", headers, body)
        b"".join(response.body)
        return response.status

    def at_once(self, count):
        threads = [threading.Thread(target=self.call) for _ in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()


# -- every event is decided


def test_a_forbidden_call_is_blocked_however_many_came_before(tmp_path):
    """A report cites twenty events; the gate decided on that list and let the 21st through."""
    gated = Gated(tmp_path, NO_REFUND)
    assert {gated.call() for _ in range(3 * MAX_CITED)} == {403}
    assert gated.executed == []


def test_a_verdict_cites_a_few_events_and_knows_them_all():
    (policy,) = load_policies([NO_REFUND])
    verdict = decide(policy, [{"id": str(i), "target": "refund"} for i in range(50)])
    assert len(verdict.events) == MAX_CITED and len(verdict.violating) == 50
    assert verdict.for_event("49") == (VIOLATE, [])
    assert set(verdict.as_dict()) == {"policy", "verdict", "detail", "events"}


def test_an_undecidable_call_is_held_after_a_violation_too(tmp_path):
    gated = Gated(tmp_path, {"id": "small", "kind": "forbid", "enforce": "block",
                             "match": {"field": f"args.value.{AMOUNT}", "gte": 100}},
                  keep=[AMOUNT])
    assert [gated.call(), gated.call(arguments={"amount": 500}), gated.call()] == [403] * 3
    assert gated.executed == []
    last = [e["event"] for e in read_log(gated.path)[0]][-1]
    (decision,) = last["policyDecisions"]
    assert decision["verdict"] == UNDECIDABLE and decision["missing"] == [f"args.value.{AMOUNT}"]


def test_a_spent_limit_does_not_let_undecidable_events_through():
    """Beyond the limit, a doubtful event was in neither list, and so complied."""
    (policy,) = load_policies([{**FIVE, "max": 2}])
    events = [{"id": str(i), "target": "refund"} for i in range(4)] + [{"id": "doubt"}]
    verdict = decide(policy, events)
    assert verdict.verdict == VIOLATE
    assert verdict.for_event("doubt") == (UNDECIDABLE, ["target"])


def test_an_event_that_fits_only_if_a_doubtful_one_did_not_count_is_undecidable():
    (policy,) = load_policies([{**FIVE, "max": 2}])
    events = [{"id": "doubt"}, {"id": "1", "target": "refund"}, {"id": "2", "target": "refund"}]
    assert decide(policy, events[:2]).for_event("1") == (COMPLY, [])
    assert decide(policy, events).for_event("2") == (UNDECIDABLE, ["target"])


@pytest.mark.parametrize("wrap", ["batch", "gzip", "repeated key", "form"])
def test_a_forbidden_call_cannot_be_wrapped_to_get_past_the_gate(tmp_path, wrap):
    """A batch was recorded as a plain message, which no policy on the tool forbade."""
    call = b'{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "refund"}}'
    body, headers = {
        "batch": (b"[" + call + b"]", {}),
        "gzip": (gzip.compress(call), {"Content-Encoding": "gzip"}),
        "repeated key": (call[:-1] + b', "params": {"name": "read"}}', {}),
        "form": (b"name=refund", {"Content-Type": "application/x-www-form-urlencoded"}),
    }[wrap]
    gated = Gated(tmp_path, NO_REFUND)
    response = gated.proxy.handle("POST", "/mcp", headers, body)
    assert response.status == 403 and gated.executed == []
    held = read_log(gated.path)[0][-1]["event"]
    assert held["policyDecisions"][0]["verdict"] == UNDECIDABLE and held["extra"]["unreadable"]


def test_observe_mode_forwards_a_batch_untouched(tmp_path):
    seen = []
    proxy = SentinelProxy(
        "http://tools.test", EventLog(tmp_path / "events.jsonl"),
        policies=load_policies([NO_REFUND]),
        transport=httpx.MockTransport(lambda r: seen.append(r.content) or httpx.Response(200)))
    assert proxy.handle("POST", "/mcp", {}, b'[{"jsonrpc": "2.0"}]').status == 200
    assert seen == [b'[{"jsonrpc": "2.0"}]']


# -- limits


@pytest.mark.parametrize("destinations", [False, True])
def test_calls_sent_at_once_do_not_exceed_a_limit(tmp_path, destinations):
    gated = Gated(tmp_path, FIVE, delay=0.05, destinations=destinations)
    gated.at_once(30)
    assert len(gated.executed) == 5


def test_a_limit_outlives_the_history_and_a_restart(tmp_path):
    """Harmless calls pushed the counted ones out, and a restart began from zero."""
    gated = Gated(tmp_path, FIVE, history=20)
    assert [gated.call() for _ in range(5)] == [200] * 5
    assert {gated.call("read") for _ in range(60)} == {200}
    assert gated.call() == 403
    again = Gated(tmp_path, FIVE, history=20)
    assert again.call("read") == 200 and again.call() == 403


def test_a_held_call_counts_once_from_the_moment_it_is_held(tmp_path):
    """Calls held together would otherwise all look within the limit to who approves them."""
    queue = ApprovalQueue(tmp_path / "queue", poll_s=0.01)
    ask = {"id": "ask", "kind": "forbid", "enforce": "approve", "match": REFUND}
    gated = Gated(tmp_path, ask, {**FIVE, "max": 2}, queue=queue, approval_timeout_s=20)
    statuses = []
    threads = [threading.Thread(target=lambda: statuses.append(gated.call())) for _ in range(4)]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + 10
    while len(statuses) + len(queue.pending()) < 4 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert statuses == [403, 403] and len(queue.pending()) == 2
    for entry in queue.pending():
        queue.decide(entry["id"], "approve", by="ana")
    for thread in threads:
        thread.join()
    assert sorted(statuses) == [200, 200, 403, 403] and len(gated.executed) == 2
    # And the audit of that log counts them as the gate did: 4 actions, not 4 and 2 notices.
    (three, four) = load_policies([{**FIVE, "max": 3}, {**FIVE, "id": "four", "max": 4}])
    records = import_records(gated.path, "sentinel").records
    assert decide(three, records).verdict == VIOLATE and decide(four, records).verdict == COMPLY


def test_a_request_that_could_not_be_written_does_not_use_up_a_limit(tmp_path, monkeypatch):
    gated = Gated(tmp_path, FIVE, destinations=True)
    with monkeypatch.context() as broken:
        broken.setattr(gated.proxy.log, "append",
                       lambda record: (_ for _ in ()).throw(OSError("full")))
        assert {gated.call() for _ in range(10)} == {503}
    assert [gated.call() for _ in range(6)] == [200] * 5 + [403]


def test_a_limit_per_day_starts_over_each_utc_day():
    (policy,) = load_policies([{**FIVE, "max": 1, "period": "day"}])
    def at(i, ts):
        return {"id": i, "target": "refund", "ts": ts}
    first, late = at("a", "2026-12-24T10:00:00Z"), at("b", "2026-12-25T00:30:00+01:00")
    assert decide(policy, [first, at("c", "2026-12-25T00:00:00Z")]).verdict == COMPLY
    assert decide(policy, [first, late]).verdict == VIOLATE  # 23:30 UTC, still the 24th
    undated = decide(policy, [first, {"id": "d", "target": "refund"}])
    assert undated.verdict == UNDECIDABLE and undated.missing == ["ts"]
    with pytest.raises(PolicyError, match="groupBy"):
        load_policies([{**FIVE, "period": "trace"}])


# -- kept fields


def test_a_policy_reads_an_argument_the_proxy_kept(tmp_path):
    gated = Gated(tmp_path, {"id": "small", "kind": "forbid", "enforce": "block",
                             "match": {"field": f"args.value.{AMOUNT}", "gte": 100}},
                  keep=[AMOUNT])
    assert gated.call(arguments={"amount": 20}) == 200
    assert gated.call(arguments={"amount": 500}) == 403


def test_a_path_reaches_inside_a_kept_object_but_a_callers_dotted_key_is_not_a_path():
    """The dotted keys are the operator's. One inside a kept object is the agent's own."""
    record = {"args": {"value": {"params.arguments": {"amount": 20, "order.total": 1}}}}
    assert resolve(record, f"args.value.{AMOUNT}") == 20
    (policy,) = load_policies([{"id": "t", "kind": "forbid", "match": {
        "field": "args.value.params.arguments.order.total", "gte": 100}}])
    assert decide(policy, [record]).verdict == UNDECIDABLE


def test_dropping_a_kept_field_is_felt_by_the_policy_that_reads_it(tmp_path):
    gated = Gated(tmp_path, keep=[AMOUNT])
    gated.call(arguments={"amount": 20})
    policies = load_policies([{"id": "small", "kind": "forbid", "match": {
        "field": f"args.value.{AMOUNT}", "gte": 100}}])
    imported = import_records(gated.path, "sentinel")
    assert audit(imported, policies=policies)["verdicts"][0]["verdict"] == COMPLY
    degraded = audit(imported, policies=policies,
                     degradations=[parse_degradation(f"drop-field:args.value.{AMOUNT}")])
    assert degraded["verdicts"][0]["verdict"] == UNDECIDABLE


# -- what the log can and cannot show


@pytest.fixture
def sealed(tmp_path):
    key = Ed25519PrivateKey.generate()
    log = EventLog(tmp_path / "events.jsonl", signing_key=key, seal_every=2)
    for i in range(5):
        log.append({"id": str(i), "action": "tool_call", "target": "read"})
    log.close()
    return log, key.public_key()


def _cut(log, entries):
    """The log up to `entries` entries, and the seal right after them."""
    lines = log.path.read_text(encoding="utf-8").splitlines(keepends=True)
    seen = 0
    for number, line in enumerate(lines):
        seen += "seal" not in json.loads(line)
        if seen == entries:
            log.path.write_text("".join(lines[:number + 2]), encoding="utf-8")
            return


def test_seals_that_are_gone_are_a_problem_when_a_key_was_given(sealed):
    log, public_key = sealed
    lines = log.path.read_text(encoding="utf-8").splitlines(keepends=True)
    log.path.write_text("".join(x for x in lines if "seal" not in json.loads(x)),
                        encoding="utf-8")
    found = assess_log(log.path, public_key=public_key)
    assert found["level"] == "hash-chained" and "carries none" in found["problems"][0]
    assert assess_log(log.path)["problems"] == []


def test_a_cut_after_a_seal_shows_only_against_a_head_noted_elsewhere(sealed):
    log, public_key = sealed
    head = parse_head(log.reference)
    whole = assess_log(log.path, public_key=public_key, expected_head=head)
    assert whole["problems"] == [] and whole["closed"] is True
    _cut(log, 4)
    alone = assess_log(log.path, public_key=public_key)
    assert alone["level"] == "signed" and alone["unsealedTail"] == 0
    assert alone["problems"] == [] and alone["closed"] is False
    assert "ends before entry 4" in assess_log(
        log.path, public_key=public_key, expected_head=head)["problems"][0]


def test_an_audit_says_the_log_cannot_show_it_is_whole(sealed):
    log, public_key = sealed
    said = audit(import_records(log.path, "sentinel", public_key=public_key))["limitations"][-1]
    assert "--expect-head" in said and "closing seal" not in said
    _cut(log, 2)
    said = audit(import_records(log.path, "sentinel", public_key=public_key))["limitations"][-1]
    assert "closing seal" in said


def test_another_logs_head_is_a_problem_and_a_malformed_one_is_refused(sealed):
    log, _ = sealed
    other = assess_log(log.path, expected_head=(4, "sha256:" + "0" * 64))
    assert "not the head" in other["problems"][0]
    with pytest.raises(ValueError, match="<seq>:sha256"):
        parse_head("4")


def test_a_log_is_closed_once_per_stop_and_can_be_continued(sealed):
    log, public_key = sealed
    assert log.close() is None
    again = EventLog(log.path, signing_key=log._key)
    assert again.close() is None
    again.append({"id": "5", "action": "tool_call"})
    assert assess_log(log.path, public_key=public_key)["closed"] is False
    assert again.close().closing
    assert assess_log(log.path, public_key=public_key)["closed"] is True


def test_the_closing_mark_is_signed(sealed):
    log, public_key = sealed
    text = log.path.read_text(encoding="utf-8")
    log.path.write_text(text.replace('"closing": true', '"closing": false'), encoding="utf-8")
    assert "does not match the key" in assess_log(log.path, public_key=public_key)["problems"][0]


def test_an_audit_exits_non_zero_on_a_broken_log_only_when_asked(sealed, tmp_path):
    log, public_key = sealed
    key = tmp_path / "ops.pub.pem"
    key.write_bytes(public_key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    def run(name, *more):
        out = tmp_path / name
        result = CliRunner().invoke(app, ["inquest", "audit", str(log.path), "--key", str(key),
                                          "--out", str(out), *more])
        assert out.exists() or result.exit_code == 2
        return result.exit_code
    check = ("--fail-on-integrity", "--expect-head", log.reference)
    assert run("whole.json", *check) == 0
    _cut(log, 4)
    assert run("told.json", "--expect-head", log.reference) == 0
    assert run("failed.json", *check) == 1
    assert run("bad.json", "--expect-head", "x") == 2
