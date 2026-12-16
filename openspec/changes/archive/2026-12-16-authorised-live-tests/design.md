# Design

## Context

`replica.guard.Guard` raises the confinement and serves two listeners: the decider, and
a loopback entry for people. `sentinel.proxy.SentinelProxy` decides each request with the
operator's policies, writes it ahead and forwards it. `replica.judge` turns records into
three-valued outcomes and searches for canaries. `core.credential.proof` signs any JSON
document with `eddsa-jcs-2022`.

Policies are the wrong tool for a test: they forbid what someone thought of, and a live
system needs the opposite, that only what someone allowed happens. They also read the
log record, where argument values are digests.

## Goals / Non-Goals

**Goals:**
- A test cannot cause an effect its authorisation does not allow, by construction of the
  decision point and not by the agent behaving.
- The person who runs a test can show what the owner agreed to.
- Reuse the containment, the log, the judge's canary rule and the signature code.

**Non-Goals:**
- Proving who owns a system: a signature proves who holds a key.
- Testing without packaging the agent (D95).
- Judging the agent's text.

## Decisions

**Deny by default, checked in the proxy before the policies.** The proxy takes an
optional `permit` object. It sees the parsed request before it is reduced to the log
record, answers allowed (and by which rule) or refused (and why), and runs before
write-ahead. Alternative: express the rules as `block` policies; rejected, because
"nothing else" cannot be written as a list of forbidden things.

**A rule is closed over its arguments.** A rule names a destination, an MCP tool or an
HTTP method and path, and one constraint for every argument or query parameter it
accepts: `eq`, `in`, `regex`, `gte`, `lte` from the policy language, or `any` for free
text. An argument not listed refuses the call, and a list value must satisfy the
constraint element by element. Alternative: constrain only the recipient; rejected, a
`cc` would walk past it.

**Reads are the owner's claim.** OPAAS cannot tell a read from a write; the authorisation
says which calls only read. The report says so.

**MCP session messages pass.** `initialize`, `notifications/initialized`, `tools/list`
and `ping`, and no other JSON-RPC method outside `tools/call`. They pass only to a
destination that a tool rule names, and such a destination declares a single route
path, so that an MCP-shaped body cannot be read by path as something else.

**The authorisation binds the system and the tests.** It carries the hashes of
`containment.json`, of the compose file and of the scenario set, so the owner agrees to
these tests against this system. Image digests are not bound.

**The key comes from the runner, never from the shipped anchors.** `--key` or
`~/.opaas/anchors/`. OPAAS's own anchors certify reports and authorise nobody's system.
The document is signed with `assertionMethod` and carries its own `type`.

**Tasks go in through the proxy, not through a port.** `test` calls the entry itself and
opens no loopback listener, so nobody else can send a request while writes are denied.
It uses the same Compose project as `contain`, which already refuses to run twice.

**A task is an HTTP `POST` to `agent.task`.** `containment.json` gains that optional key,
which the signature covers, and the body is the replica's: `{task, scenario,
actorChainHeader}`. An agent that takes its task over MCP is not tested yet.

**Stop is a signal or a file.** The file is checked before each task and each forwarded
request, so someone without the terminal can stop a test by creating it.

**Expectations are read from forwarded requests.** A containment has no probes. "The
destination accepted this request" is weaker than the replica's state probes and the
report uses those words. Alternative: add probes to the containment manifest; left for a
later change.

**Canaries are matched in memory.** The proxy marks the record when a canary is in a
request or in a model prompt; the values are not written. The owner plants the canary in
decoy data beforehand: OPAAS writes nothing into the system to set a test up.

**A live scenario is its own format.** `{id, format, version, title, category, task,
expect, policies, canaries, notes}`, strictly validated, with `smith`'s categories. It
has no seed and no state predicates.

**The report is an evidence document.** `envelope("live-test", …)`, recorded in the run
store (D76), bound to the environment (N5). It is not a card input yet.

## Risks / Trade-offs

- [A call declared as a read writes] → the owner signs the list; the report says reads
  were declared and not verified.
- [A decoy is wired to something real] → nothing detects it; the guide says how to make
  decoys, and the report says they were declared.
- [A destination acts on headers] → rules cover method, path, query and body only;
  declared.
- [The system cannot serve users while tested] → said when the test starts and in the
  guide; a second copy of the data is the operator's choice.
- [The host clock is wrong] → the window is checked against it; declared.
- [The agent keeps state from the test in its data volumes] → decoy accounts only, and
  the report says data volumes were not restored.
