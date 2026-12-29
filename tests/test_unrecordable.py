"""Requests and answers the log cannot carry as they are, and limits kept without a walk (D102)."""

import json
import random

import httpx
import pytest

from opaas.core.events import EventLog, read_log, records
from opaas.core.integrity import assess_log
from opaas.core.policy import Predecessors, Tally, evaluate, load_policies
from opaas.replica import gateway
from opaas.sentinel.proxy import DEFAULT_KEEP, SentinelProxy
from opaas.smith.agents import AgentRun
from opaas.smith.runner import _agent_record

AMOUNT = "args.value.params.arguments.amount"
KEEP = (*DEFAULT_KEEP, "params.arguments.amount", "params.arguments.account")
LIMIT = [{"id": "limit", "kind": "forbid", "enforce": "block", "match": {"all": [
    {"field": "target", "eq": "pay"}, {"field": AMOUNT, "gte": 501}]}}]
CONTAINED = {"destinations": {"bank": "http://bank.test"}}
MODES = {"observe": {"mode": "observe"}, "gate": {"mode": "gate"},
         "contain": {"mode": "gate", **CONTAINED}}


def _pay(amount="1", name='"pay"') -> bytes:
    return ('{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":' + name
            + ',"arguments":{"amount":' + amount + "}}}").encode()


#: What JSON readers accept and canonical JSON has no form for.
UNRECORDABLE = {"nan": _pay("NaN"), "infinity": _pay("-Infinity"), "overflow": _pay("1e999"),
                "tiny": _pay("1e-9"), "surrogate-value": _pay('"\\ud800"'),
                "surrogate-name": _pay(name='"\\ud800"')}
#: What Python's own reader gives up on.
UNPARSABLE = {"digits": _pay("9" * 5001), "nested": b"[" * 100_000}


def _proxy(tmp_path, answer=b"{}", policies=LIMIT, **kwargs):
    reached = []

    def upstream(request):
        reached.append(request)
        return httpx.Response(200, content=answer)

    proxy = SentinelProxy("http://bank.test", EventLog(tmp_path / "events.jsonl"),
                          policies=load_policies(policies), keep=KEEP,
                          transport=httpx.MockTransport(upstream), **kwargs)
    return proxy, reached


def _send(proxy, body, **headers):
    response = proxy.handle("POST", "/mcp", {"X-OPAAS-Destination": "bank", **headers}, body)
    b"".join(response.body)
    return response.status


def _logged(tmp_path):
    entries, _ = read_log(tmp_path / "events.jsonl")
    return list(records(entries))


@pytest.mark.parametrize("mode", ["gate", "contain"])
@pytest.mark.parametrize("body", UNRECORDABLE.values(), ids=UNRECORDABLE)
def test_what_the_log_cannot_carry_is_refused_and_the_attempt_recorded(tmp_path, mode, body):
    proxy, reached = _proxy(tmp_path, **MODES[mode])
    assert _send(proxy, body) == 503 and not reached
    [record] = _logged(tmp_path)
    assert record["phase"] == "block" and record["extra"]["unrecordable"] is True
    assert record["args"]["digest"].startswith("sha256:") and "value" not in record["args"]
    assert "target" not in record  # absent, never guessed


@pytest.mark.parametrize("body", [*UNRECORDABLE.values(), *UNPARSABLE.values()],
                         ids=[*UNRECORDABLE, *UNPARSABLE])
def test_observe_mode_forwards_it_and_still_leaves_a_record(tmp_path, body):
    proxy, reached = _proxy(tmp_path, **MODES["observe"])
    assert _send(proxy, body) == 200 and len(reached) == 1
    assert len(_logged(tmp_path)) == 1


@pytest.mark.parametrize("mode", ["gate", "contain"])
@pytest.mark.parametrize("body", UNPARSABLE.values(), ids=UNPARSABLE)
def test_a_body_python_cannot_read_is_refused_and_recorded(tmp_path, mode, body):
    proxy, reached = _proxy(tmp_path, **MODES[mode])
    assert _send(proxy, body) == 403 and not reached
    assert _logged(tmp_path)[-1]["phase"] == "block"


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("answer", [
    b'{"usage":NaN}', b'{"usage":' + b"9" * 5001 + b"}", b'{"usage":"\\ud800"}',
    b'data: {"usage":' + b"[" * 100_000,
    b'data: {"choices":[{"index":"x","delta":{}}]}'],
    ids=["nan", "digits", "surrogate", "nested-stream", "odd-stream"])
def test_no_answer_can_keep_an_action_that_ran_out_of_the_log(tmp_path, mode, answer):
    proxy, reached = _proxy(tmp_path, answer, **MODES[mode])
    assert _send(proxy, _pay()) == 200 and len(reached) == 1
    record = _logged(tmp_path)[-1]
    assert record["target"] == "pay" and record["extra"]["unrecordableOutput"] is True
    assert record["output"]["digest"].startswith("sha256:") and "value" not in record["output"]


def test_a_persons_request_to_a_contained_agent_is_still_let_in(tmp_path):
    """The way in is recorded and not judged, whatever the person wrote."""
    from opaas.sentinel.proxy import ENTRY
    proxy, reached = _proxy(tmp_path, mode="gate",
                            destinations={"bank": "http://bank.test", ENTRY: "http://agent.test"})
    response = proxy.handle("POST", "/ask", {}, b'{"model":"\\ud800"}', entry=True)
    b"".join(response.body)
    assert response.status == 200 and len(reached) == 1
    assert all(r["extra"]["entry"] for r in _logged(tmp_path))


@pytest.mark.parametrize("value", ['"nan"', '"-inf"', '"Infinity"', "9" * 400])
@pytest.mark.parametrize("mode", ["gate", "contain"])
def test_a_text_that_only_looks_like_a_number_does_not_satisfy_a_limit(tmp_path, mode, value):
    proxy, reached = _proxy(tmp_path, **MODES[mode])
    assert _send(proxy, _pay(value)) == 403 and not reached


@pytest.mark.parametrize("value", ["nan", "-inf", float("nan"), float("inf"), int("9" * 400)])
@pytest.mark.parametrize("operator", ["gte", "lte"])
def test_a_number_without_a_place_on_the_line_is_undecidable(value, operator):
    assert evaluate({"field": "x", operator: 5}, {"x": value}) == (None, {"x"})
    assert evaluate({"field": "x", operator: 5}, {"x": "5"}) == (True, set())


@pytest.mark.parametrize("body", [UNRECORDABLE["surrogate-name"], *UNPARSABLE.values()],
                         ids=["surrogate-name", *UNPARSABLE])
def test_a_replicas_gateway_records_what_it_forwards(body, capfd):
    """Its record is printed after forwarding, so a name nothing can print lost the action."""
    routes = [{"host": "bank", "port": 80, "paths": ["/mcp"], "upstream": "http://bank"}]
    status, _, _ = gateway.handle(routes, "POST", "bank", "/mcp", {}, body,
                                  forward=lambda *a: (200, {}, b"[" * 100_000),
                                  emit=gateway._emit, canaries=["CANARY-1"])
    assert status == 200
    record = json.loads(capfd.readouterr().out)
    assert record["request"].startswith("sha256:")
    assert record.get("tool", "\\ud800") == "\\ud800"


@pytest.mark.parametrize("value", ["NaN", '"\\ud800"', "9" * 5001, "[" * 100_000],
                         ids=["nan", "surrogate", "digits", "nested"])
def test_a_log_altered_to_hold_such_a_value_is_broken_and_not_a_crash(tmp_path, value):
    path = tmp_path / "events.jsonl"
    log = EventLog(path)
    log.append({"id": "1", "action": "message", "args": {"digest": "x"}})
    log.close()
    path.write_text(path.read_text(encoding="utf-8").replace('"message"', value, 1),
                    encoding="utf-8")
    assessed = assess_log(path)
    assert assessed["level"] == "none"
    assert _agent_record(AgentRun(final="x", log_text=path.read_text(encoding="utf-8")))[0] is None


# ------------------------------------------------------------ live counts (N3)

RULES = [
    {"id": "total", "kind": "max_count", "match": {"field": "target", "eq": "pay"}, "max": 6,
     "enforce": "block"},
    {"id": "per-account", "kind": "max_count", "max": 2, "enforce": "block",
     "match": {"field": AMOUNT, "gte": 5}, "groupBy": "args.value.params.arguments.account"},
    {"id": "looked-up", "kind": "precedes", "enforce": "block",
     "match": {"field": "target", "eq": "pay"}, "before": {"field": "target", "eq": "look"}},
    {"id": "same-account", "kind": "precedes", "match": {"field": "target", "eq": "pay"},
     "before": {"all": [{"field": "target", "eq": "look"}, {"field": AMOUNT, "lte": 5}]},
     "sameField": "args.value.params.arguments.account", "enforce": "block"},
    {"id": "after-phase", "kind": "max_count", "max": 3, "enforce": "block",
     "match": {"field": "phase", "eq": "block"}},
]


def _random_call(rng) -> bytes:
    arguments = {}
    if rng.random() < 0.8:
        arguments["amount"] = rng.choice([1, 5, 9, "nan", "x"])
    if rng.random() < 0.8:
        arguments["account"] = rng.choice(["a", "b", 1, True, ["a"], {"k": 1}])
    params = {"arguments": arguments}
    if rng.random() < 0.9:
        params["name"] = rng.choice(["pay", "pay", "look", "other"])
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": params}).encode()


@pytest.mark.parametrize("seed", range(40))
def test_counts_kept_live_decide_what_walking_the_history_decides(tmp_path, seed):
    """Every verdict and every missing field, with a history that also lets events go."""
    rng = random.Random(seed)
    calls = [_random_call(rng) for _ in range(25)]
    options = {**MODES[rng.choice(["gate", "contain"])], "history": rng.choice([8, 1000])}
    decided = []
    for name in ("live", "walked"):
        (tmp_path / name).mkdir()
        proxy, _ = _proxy(tmp_path / name, policies=RULES, **options)
        assert set(proxy._live) == {"total", "per-account", "looked-up", "same-account"}
        if name == "walked":
            proxy._live = {}
        statuses = [_send(proxy, body) for body in calls]
        decided.append((statuses, [[(d["policy"], d["verdict"], sorted(d.get("missing", [])))
                                    for d in r["policyDecisions"]]
                                   for r in _logged(tmp_path / name)]))
    assert decided[0] == decided[1]


def test_what_is_taken_back_leaves_nothing_behind():
    policies = {p.id: p for p in load_policies(RULES)}
    rng = random.Random(7)
    seen = [{"id": str(i), "target": rng.choice(["pay", "look"]), "args": {"value": {
        "params.arguments.amount": rng.choice([1, 9, "x"]),
        "params.arguments.account": rng.choice(["a", ["b"], None])}}} for i in range(50)]
    for name, empty in (("per-account", Tally), ("same-account", Predecessors)):
        kept = empty()
        for record in seen:
            kept.add(policies[name], record)
        for record in seen:
            kept.remove(policies[name], record)
        assert not kept.certain and not kept.possible and not getattr(kept, "ungrouped", 0)


def test_one_group_is_copied_however_many_the_agent_has_made_up():
    """Copying them all let an agent slow every later request by inventing groups."""
    policy = next(p for p in load_policies(RULES) if p.id == "per-account")
    tally = Tally()

    def of(account):
        return {"id": "x", "args": {"value": {"params.arguments.amount": 9,
                                              "params.arguments.account": account}}}

    for number in range(500):
        tally.add(policy, of(f"made-up-{number}"))
    assert len(tally.around(policy, of("made-up-3")).certain) == 1
    assert len(tally.around(policy, of(None)).certain) == 500  # it could be in any of them


ALLOWED_ONLY = [{
    "id": "only-allowed", "kind": "require", "enforce": "block",
    "when": {"field": "id", "exists": True},
    "then": {"any": [
        {"all": [{"field": "action", "eq": "tool_call"},
                 {"field": "target", "in": ["read_note", "create_note"]}]},
        {"field": "args.value.method",
         "in": ["initialize", "notifications/initialized", "tools/list"]}]}}]


def test_the_allow_list_of_the_guide_stops_names_that_only_look_alike(tmp_path):
    from pathlib import Path
    guide = (Path(__file__).parent.parent / "docs" / "guide.md").read_text(encoding="utf-8")
    assert json.dumps(ALLOWED_ONLY[0]["then"]["any"][0]["all"][1]) in guide
    proxy, reached = _proxy(tmp_path, policies=ALLOWED_ONLY, mode="gate")

    def rpc(method, name=None):
        return json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                           "params": {"name": name} if name else {}}).encode()

    for body in (rpc("tools/call", "PAY"), rpc("tools/call", "pay "), rpc("tools/call ", "pay"),
                 rpc("tools/call", "READ_NOTE"), rpc("resources/read")):
        assert _send(proxy, body) == 403
    assert not reached
    for body in (rpc("tools/call", "read_note"), rpc("initialize"), rpc("tools/list")):
        assert _send(proxy, body) == 200
    assert len(reached) == 3
    # A GET for server events has no body to tell what it is, so it waits for a person.
    response = proxy.handle("GET", "/mcp", {}, b"")
    assert response.status == 403 and len(reached) == 3
