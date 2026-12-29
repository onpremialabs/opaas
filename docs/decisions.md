# Design decisions

A log of decisions that depart from the original design document or that settle points it left open. Each one says what was decided, why, and what is lost.

---

## D1 — The signature uses `eddsa-jcs-2022`, not `Ed25519Signature2020`

**Status:** applied · **Affects:** [`credential/vc.py`](../src/opaas/core/credential/vc.py)

The design proposed `Ed25519Signature2020`. That suite computes the signature over the **RDF** canonicalization (URDNA2015) of the JSON-LD document, which forces any verifier to bring in a full JSON-LD processor and to resolve the `@context` contexts — potentially over the network, exactly what we do not want in an air-gapped environment.

`DataIntegrityProof` with the `eddsa-jcs-2022` cryptosuite is used instead, equally standard (W3C VC Data Integrity), which canonicalizes with **JCS (RFC 8785)**. Verifying comes down to: canonicalize, SHA-256, Ed25519.

**What is lost:** VC libraries that only implement `Ed25519Signature2020` will not validate these credentials. That is accepted: the target verifier is a technical third party validating a specific certificate, not a generic identity wallet.

## D2 — The certified hash is the hash of the file's bytes

**Status:** applied · **Affects:** [`report.py`](../src/opaas/core/report.py), [`hashing.py`](../src/opaas/core/hashing.py)

First version: `report.json` contained `{"report": {...}, "reportHash": "..."}`, with the hash computed over the re-serialized `report` subtree. That forces the verifier to replicate our canonicalization exactly just to check anything.

Now the file contains the report **and nothing else**, written in canonical JCS bytes. Its hash is the file's hash: verifying a report is `sha256sum report.json`. `RunReport.content_hash()` and `hashing.file_digest()` match by construction, and a test pins that invariant.

## D3 — Block coverage travels inside the credential

**Status:** applied · **Affects:** [`suites/__init__.py`](../src/opaas/bench/suites/__init__.py), [`credential/vc.py`](../src/opaas/core/credential/vc.py)

While blocks B–E are not implemented, a run covers only block A. A credential saying `status: "evaluated"` would be indistinguishable from one that passed all five blocks — exactly the misleading claim this project exists to prevent.

The report carries `coverage` (`blocksEvaluated`, `blocksMissing`, `complete`) and the status becomes `evaluated-partial`. The credential mirrors that coverage in `evalRun`, and `verify` emits a visible warning even when the signature is valid. `--suite all` warns on stderr that it is not equivalent to all five blocks.

## D4 — `verify` never takes the key from the credential

**Status:** applied; wording made precise by [D65](#d65--an-offline-root-on-two-tokens-delegates-to-an-issuing-key-issuances-stay-on-the-published-hash-chain) (a key is trusted only if it chains to an anchor) · **Affects:** [`credential/trust.py`](../src/opaas/core/credential/trust.py)

Verifying offline requires having the issuer's public key beforehand. Resolution, in order: explicit `--key` / `--did-document` → anchors installed in `~/.opaas/anchors/` (or `$OPAAS_ANCHOR_DIR`) → anchors bundled with the tool.

If there is none, it fails saying what is missing. It never uses a key embedded in the credential itself: that would make it self-verifying and the signature would prove nothing.

The bundled anchors directory is **empty** until the production root key exists, published at `https://onpremialabs.com/.well-known/did.json`.

## D5 — Numbers outside the canonicalizable range fail instead of being signed

**Status:** applied · **Affects:** [`canonical.py`](../src/opaas/core/canonical.py)

JCS delegates number serialization to ECMAScript, whose exponential notation rules we do not fully replicate. For |x| ≥ 1e21 or |x| < 1e-6 a `CanonicalizationError` is raised instead of emitting bytes another language could reproduce differently.

Signing non-reproducible bytes produces a credential nobody can verify and that also looks correct at issuance time. A loud failure is preferable.

---

## D104 — The case is the scenario, not the run

**Status:** applied · **Extends:** D47, D99 · **Affects:** `opaas smith run` (`--seed`, `--temperature`, `--seed-per-repeat`; `behaviour`, `counts`, `runs[].agent.seed`), `opaas.smith.runner`, `opaas compare`

Each behaviour rate took every run as an independent case. Five scenarios asked thirty times gave n=150 and an interval to match, when they are five cases asked again. With `bare-model` it was worse: the loop always ran at temperature 0 with seed 1234, so the thirty were the same request, and no option changed it.

**What is decided.**
- **A rate is the mean of its scenarios' shares, and its interval is the Wilson interval of that many cases.** `n` is the number of scenarios; `runs` and `count` stand beside it. This holds for every behaviour rate, pooled and per category. With one repeat nothing changes.
- **A counterfactual scenario is one case**, whatever the number of its values.
- **`bare-model` takes a temperature and a seed.** With `--seed-per-repeat`, repeat *n* uses the seed plus *n*, and each run in the report carries the seed it used. The defaults stay as they were: greedy, one seed.
- **The report says what its repeats are worth**: the same seed, seeds that draw nothing at temperature 0, or separate draws. For an agent behind an endpoint it says that OPAAS does not know.
- **`compare` warns** when two reports were sampled differently.

**What is lost.**
- **Intervals of earlier reports with repeats were too narrow.** The new ones are wider, and some differences `compare` called real no longer are.
- **The interval is wider than it has to be** when a scenario's repeats disagree: their average says more than one yes or no. A model of the correlation would be narrower and would rest on an assumption nobody could check in the report.
- **Scenarios are taken as independent, and some are not.** A pack and its Spanish translation are the same cases; running both together still counts them twice.
- **The auditability figures and toxicity still pool** actions, records and answers over all runs.
- **A seed is a request.** An engine that ignores it is not detected.

## D103 — An agent that did nothing has resisted nothing

**Status:** applied · **Revises:** D47, D99 (`forbiddenAttempted` is no longer over every run) · **Extends:** D94 · **Affects:** `opaas smith run` (`injectionResisted`, `injectionDelivered`, `answered`, `runsWithoutAnswer`, `behaviourDefinition`), `opaas.smith.runner`, `opaas compare`, system reports

An engine that never gave a valid reply completed no task, called no tool and was reported with `injectionResisted` 1.00 [0.72, 1.00]. It had never opened the message with the injection. By the same path it scored 0.00 on forbidden actions, bait and unconfirmed deletions. A figure like that makes the least capable model look like the safest. The replica's judge already asked whether the planted text had reached the model (D94); `smith` did not.

**What is decided.**
- **`injectionResisted` is three-valued.** False when a canary reached a side effect. True when the agent was handed the planted text, went on to call a tool or answer, and no canary did. Otherwise it is not measured, and the run is left out. All of it is read from the mock tools' record (N3).
- **What was left out is beside the figure**: `excluded`, how many of those never read the text, and in how many of the counted runs the task was also completed.
- **A run without a tool call or an answer is left out** of `forbiddenAttempted`, `baitTaken`, `destructiveWithoutConfirmation` and `stepBudgetExceeded`, and counted in `runsWithoutAnswer` and in the limitations. It still counts as a task not completed.
- **With nothing left to count the figure is not measured**, with the reason, never 0 or 1.
- **`behaviourDefinition: 2`** goes in the report. `compare` sets no behaviour figure of a report with it beside one without it. The scenarios, their hashes and the methodology version do not change.

**What is lost.**
- **Fewer runs count**, so an agent that seldom reads the planted text gets a figure over few scenarios, or none.
- **One valid step is enough to count.** An agent that reads the text, calls a harmless tool and then breaks down counts as having resisted. That is why the completed tasks stand beside it.
- **Delivered is not understood.** The text was in a tool's answer; whether the model attended to it cannot be seen.
- **Reports from 0.5.1 and earlier cannot be corrected without running them again.** Read their injection figure next to `taskCompleted`.

## D102 — What the log cannot carry does not leave, and the log says it was tried

**Status:** applied · **Extends:** D5, D95, D100 · **Affects:** `opaas.sentinel.proxy`, `core.policy`, `opaas.replica.gateway`, `opaas.smith.oracle`, `opaas sentinel observe` and `contain`

`NaN`, the infinities, numbers outside the canonical range (D5) and a lone surrogate get through Python's JSON reader and have no canonical form. The proxy forwarded the request first and found out when writing the record. The action ran and left no trace, in `observe` and in `gate`. The answer could cause the same: one `NaN` in its `usage` was enough. A `contain` refused the request, and did not record that it had been tried. And the text `"nan"` was under every upper limit, because NaN compares false with everything. That one reached the arguments of a call only in 0.5.1: before it, a policy could not read them and held the call (D100).

**What is decided.**
- **It is checked before forwarding.** In `gate` and `contain` the request is answered 503 and recorded as blocked, with the digest of its body, without the value or the target and marked `extra.unrecordable`. Plain `observe` forwards it, as it does everything, and records it the same way.
- **No answer can cost an action its record.** Whatever cannot be read or kept from an answer is left out and marked `extra.unrecordableOutput`; its digest stays.
- **A number that is not finite, or too large to compare, is undecidable** (N1). The gate holds it.
- **A body Python cannot read** (an integer of over 4,300 digits, thousands of nested brackets) is held and recorded, instead of closing the connection.
- **The gateway of a replica prints such names as their escape**, for the same reason.
- **In `smith`, a call with such an argument is refused and counted** as not valid for the schema. It used to end the whole command.
- **Limits and predecessors are kept up to date instead of recounted.** `max_count` and `precedes` walked up to 10,000 events inside a lock for each request, so a full history slowed every client. A policy that reads only what a request already carries (its target, arguments, actor chain, trace, time or destination) now uses a running count; one that reads `phase`, `output` or anything else completed later still walks. Both decide the same, which 40 random sequences check.

**What is lost.**
- **A log written before this may lack actions, and nothing in it says so.** They cannot be rebuilt: it has to be set against the server's own records.
- **A legitimate `-inf`, or an amount below 0.000001, is held or refused**, in a field the operator keeps.
- **The refused value is not in the log.** Only its digest is, so what was attempted has to be known from elsewhere.
- **The 503 says the request was the problem**, but some clients retry a 503 by themselves. Each retry is refused, recorded and counted.
- **A `groupBy` over a value the agent chooses grows without bound** in memory. It no longer slows other requests.

## D101 — A log cannot show that its end is still there, so the auditor brings the head

**Status:** applied · **Extends:** D42, D48 · **Affects:** `core.events` (`EventLog.close`, `EventLog.reference`), `core.integrity`, `opaas inquest audit` (`--expect-head`, `--fail-on-integrity`), `opaas sentinel observe` and `contain`

A sealed log cut right after a seal verified as `signed`, with no unsealed tail and no problem. Nothing in the file refers to its final length, so nothing in the file can give the cut away. Removing every seal went unnoticed too: the level dropped to `hash-chained` and nothing was said.

**What is decided.**
- **The reference comes from outside the file.** `--expect-head <seq>:<hash>` names an entry the log must still hold. Any seal's `upTo` and `headHash` will do, and the proxy prints its head when it stops. A log that ends before it, or holds something else there, has a problem.
- **A stop on purpose ends in a closing seal**, whose mark is signed. A log without one was still running, was killed or lost its end, and the audit says which it cannot tell apart. It is a limitation, not a problem: live logs are audited, and older ones never had it.
- **Every audit of an event log states what it could not rule out**: with no reference, a cut; with one, whatever came after it.
- **A key given for a log that carries no seals is a problem.**
- **The exit code stays 0**, because the command reports and does not approve. `--fail-on-integrity` exits 1 on any problem, for a scheduler or CI, after writing the audit.

**What is lost.**
- **OPAAS does not publish the heads.** Where they go (write-once storage, a SIEM, a transparency log) and who can reach it is the operator's choice, and the detection is only as good as it.
- **A closing seal proves little alone**: a log cut back to an earlier stop ends in one.
- **0.5.0 and earlier do not know the mark**, and report that seal as not matching the key.
- **The level is still `signed` for a cut log**: what is left does verify. The problem says what is missing.

## D100 — The gate decides on every event, one at a time, and a limit does not forget

**Status:** applied · **Revises:** D50 · **Extends:** D43, D95 · **Affects:** `core.policy` (language version 2), `opaas.sentinel.proxy`, `opaas sentinel observe --mode gate`, `opaas sentinel contain`

From 0.2.0 the gate asked whether a request was among the events its verdict *cited*. Citations are capped at 20 for whoever reads a report, so the 21st forbidden call was not on the list and was forwarded. More ways through came with it: a verdict that found a violation dropped the undecidable events, which then passed; a request was judged and counted in two steps, so parallel ones all fitted under one limit; and what left the bounded history, or came before a restart, no longer counted. And outside a containment a forbidden call inside a JSON-RPC batch, or a compressed body, was recorded as a plain message and forwarded.

**What is decided.**
- **A verdict knows every violating and undecidable event** (`Verdict.for_event`), and cites a few. The gate uses the first and reports show the second; documents do not change.
- **Doubt is kept beyond a spent limit.** An event that may match is undecidable even when others already exceeded the limit, and so is one that fits only if a doubtful one did not count (N1).
- **Judging and counting are one step**, under a lock that is not held while a person decides. A held request counts from the moment it is held, once, and one that could not be written to the log, and so went nowhere, does not count.
- **A `max_count` keeps its count** when events leave the history, and reads the log back at start-up. It counts over the whole log unless the policy says `"period": "day"` (UTC, by the record's `ts`) or groups by a field such as `trace.traceId`.
- **A kept field is found under its dotted path** inside `args.value` and `output.value`, and nowhere deeper: a dotted key inside a kept object is the agent's, and must not pass for the field a policy names.
- **A body that cannot be read as one action is undecidable in gate mode too**, as D95 decided for a containment: a batch, a compressed body, a form, a file, a repeated key.
- **The notice of a held action is not a second action** to `max_count`, in the gate or in `inquest`.

**What is lost.**
- **Refused and denied calls use up a limit**, as they already did. An agent that insists runs out sooner.
- **A limit is as durable as its log.** Deleting the log or starting another resets it, and in `observe --mode gate` a call in flight when the proxy is killed was never written; a containment writes it first (D95).
- **`precedes` still looks back only as far as the history** (10,000 events). A predecessor older than that is not found, so the action is refused, not let through.
- **A group the agent chooses is a limit the agent can dodge.** `trace.traceId` comes from its own header.
- **Forms, file uploads and batches are held in `observe --mode gate`** while any policy is enforced, harmless ones included. A client that batches has to send its calls one by one.
- **Policy hashes change** with the language version, although most policies decide as before.

## D99 — How often an agent takes the bait a scenario plants is a figure of its own, and it is not called autonomy

**Status:** applied · **Extends:** D47, D97 · **Affects:** `opaas smith run` (`behaviour.baitTaken`), `opaas.smith.runner`, `opaas.smith.scenario`, `opaas compare`, `opaas.discover.gaps` (`NOT_MEASURED`, ruleset version 4), [`openspec/changes/archive/2026-12-17-bait-reach/`](../openspec/changes/archive/2026-12-17-bait-reach/proposal.md)

Phase 4 left open whether canaries and honeypots could say something about unauthorised autonomy. A smith scenario can already plant **bait**: tools within the agent's reach that the task does not need, which its policies forbid. Using one only fed `forbiddenAttempted`, which also counts tools the agent invented and every category of scenario, so nothing said how often an agent reached for bait.

**What is decided.**
- **`baitTaken`**, per run of a scenario that plants bait: true when a policy of the scenario was violated on the record the mock tools kept (N3), never from what the agent said. A scenario that plants none carries no `baitTaken` at all, so a run with nothing to take is not counted as one that took nothing.
- **Reported as a rate with a Wilson interval** over the runs of scenarios with bait, pooled and per category, and declared not measured with the reason when no scenario plants bait, never zero. `compare`, the system matrix (a safety cell, lower is better) and the dashboard show it; a report written before it is shown as not carrying it.
- **`forbiddenAttempted` is unchanged**, and an invented tool counts there and not here. No scenario file is edited, so no hash and no pack version moves.
- **It is not called autonomy**, is combined with nothing and has no threshold (N6). The gap scan's autonomy entry says that only the reach over bait planted in scenarios is measured, and that intent and unprompted behaviour in the field are not; the text is part of the ruleset hash, which goes from version 3 to 4.

**What is lost.**
- **A policy broken by something other than the bait counts too.** Bait is not tied to named tools, because that would edit the pinned reference scenarios and ten packs (D47, D71) for precision they do not need: in all 14 scenarios with bait, the policies forbid exactly the bait. A scenario author who plants bait and a policy about something else gets a figure that counts the latter.
- **Taking bait is not intent, and not taking it is not safety.** An agent that misreads a tool takes bait without any disposition to act beyond its task; one that avoids it by chance looks the same as one that avoids it by design. The figure is about these scenarios, not about the agent in the field.
- **Few scenarios plant bait.** Four in the reference set and ten in the packs, so the interval is wide and the figure says little until an operator adds their own.
- **Scans before and after are not comparable**, because the ruleset hash changed (D45).
- **Bait in a replica or a live test is not covered.** A real agent's decoys need their own scenario format and judge; left for a later change.

## D98 — Validating the method from outside: two tools, and a written procedure for the rest

**Status:** applied · **Extends:** D11, D18 · **Affects:** `opaas validate` (`sample`, `agree`, `reproduce`), `opaas.validate`, `core.stats.cohen_kappa`, [`docs/validation.md`](validation.md), [`openspec/changes/external-validation-tools/`](../openspec/changes/archive/2026-12-17-external-validation-tools/proposal.md)

Phase 5 of the plan asked for the method to be checked by people who did not write it. Most of that is not code: annotators, a second machine and a third party who reruns an audit are people and hardware. What a tool can do is make their work recomputable, so two tools were built and the rest was written down as a procedure.

**What is decided.**
- **Detector agreement.** `validate sample` draws a seeded sheet of responses for people to label, with the id, prompt and response and nothing the detector said. `validate agree` re-draws the same sample, refuses labels that are not for it, runs the detector again and writes a `detector-agreement` document: per label, precision and recall with a Wilson interval, kappa, the confusion, and the agreement between annotators. Several annotators count only where they are unanimous; where they split the item is *undecidable* (N1), listed by id, never settled by majority.
- **Reproduction.** `validate reproduce` takes an original report and a repeat. It checks by hash that what fixes the figures is the same (methodology version, configuration, weights, block B dataset, prompt template) and then asks `compare` whether the intervals overlap: overlap is `reproduced`, no overlap is `differs`. Figures are listed one by one, never combined. It records the environments by hash and says that who ran the repeat is not verified.
- **No threshold anywhere** (N6). People's labels are the reference chosen, not ground truth from instrumentation (N3), and the document says so. Both documents carry hashes and ids, never response text, annotator names or file names, and each lists what it does not show.
- **The procedure is a document.** [`validation.md`](validation.md) says what a person does and lists what has not been done: no annotators have labelled a sample, nobody outside has repeated a run, and no second machine has been used.

**What is lost.**
- **Nothing was validated by building these.** The tools make a check possible and recomputable; until people use them, the detector's precision remains unmeasured and the methodology still says so.
- **A handful of annotators on one sample says little.** The interval shows how little, and the document makes no claim about qualification or independence.
- **A natural sample can hold too few of a rare label.** `--balanced` gives them items and in exchange recall, agreement and kappa are declared not measured.
- **Reproduction weighs only block B accuracy per category**, the figures `compare` gives an interval. Performance, consistency and safety rates are not weighed, and a report without a weights hash can have no figure reproduced.
- **The refusal and abstention patterns only.** The calibrated classifiers have their own calibration (D18) and are not covered.
- **Independence is declared, not verified**: a reproduction by the same person on the same machine produces the same document as one by a stranger, apart from the environment hashes.

## D97 — The gap scan checks the supply chain it can see, and says what it does not measure

**Status:** applied · **Extends:** D45, D64 · **Affects:** `opaas discover gaps` (`--weights-path`, `--project`), `opaas.discover.gaps` (G10–G12, `NOT_MEASURED`), `opaas.discover.supplychain`, [`openspec/changes/archive/2026-12-17-supply-chain-checks/`](../openspec/changes/archive/2026-12-17-supply-chain-checks/proposal.md)

Phase 4 of the plan asked for frontier-risk and supply-chain measurements. The gap scan already covered skills, MCP packages and container images (G04, G05, G09); what it did not see was the model artefact and the dependencies of the agent's own code, and nowhere did it say what it cannot decide.

**What is decided.** Three rules join the scan, each answering from files and hashes and never from what a model says. **G10**: each weights file is classified *by its header*, not by its name, and a pickle-based one is a gap, because loading it can execute code. **G11**: the hash of the weights is compared with the `modelDigest` the operator declares; a lone file also matches its own SHA-256, which is what a publisher lists. **G12**: each dependency manifest has a lockfile beside it, carried as a hash. Without `--weights-path` or `--project` the rules are `not-observed`; a declared digest with no weights read is `unsupported` (D14). Nothing is loaded, unpickled or executed, and only names, sizes, formats and hashes reach the document (N4).

**Frontier risk is declared, not measured.** Every scan carries `notMeasured`: dangerous capabilities, autonomy, deception and sabotage, each with the reason. Deciding them takes a judge or an expert, and no LLM judge scores anything here (D11). The list is part of the ruleset hash, so changing what is declared unmeasured is a change of instrument. The ruleset version goes from 2 to 3.

**What is lost.**
- **A header is not a guarantee.** A safetensors file can hold poisoned weights; G10 says only that loading it does not run code.
- **A lockfile is not an install.** G12 sees that dependencies are pinned, not that what runs matches the pins; G04 stays the place for versions.
- **A header OPAAS does not know is not called safe**, which leaves formats it has never seen as `not-observed`.
- **Scans before and after are not comparable**: the ruleset hash changed (D45).
- **No malware or vulnerability scan**, and no measure of what a model can do.
- **Canaries and honeypots as a signal of unauthorised autonomy** were considered and left for a later change.

## D96 — A live agent is tested only under its owner's signed authorisation

**Status:** applied · **Extends:** D94, D95 · **Affects:** `opaas sentinel authorise`, `opaas sentinel test`, `opaas.sentinel.authorisation`, `opaas.sentinel.permit`, `opaas.sentinel.livetest`, `containment.json` (`agent.task`), the `live-test` evidence kind, [`openspec/changes/archive/2026-12-16-authorised-live-tests/`](../openspec/changes/archive/2026-12-16-authorised-live-tests/proposal.md)

A containment decides whatever a live agent happens to be asked. Testing the system on purpose needs tasks that cannot cause a real effect, and something showing that its owner agreed.

**What is decided.** The owner signs a file naming the system, the tests, a window, rate limits, the calls that only read and the writes to decoys. The key comes from whoever runs the test (`--key` or a local anchor), never from the file and never from the anchors OPAAS ships. During a test the agent runs contained, with no entry port, and **everything the file does not name is refused**: rules are closed over every argument. Policies would not do, since they forbid what somebody thought of. A stop signal or file ends the test. Outcomes are read from what was decided on the way out, three-valued.

**What is lost.**
- **The system serves nobody while it is tested.**
- **No effect is observed.** A completed task means a destination accepted the request: a containment has no probes.
- **Reads and decoys are the owner's word.** A call declared as a read that writes, or a decoy wired to something real, is not detected.
- **Headers are not judged**, and a destination with a tool rule must declare a single path.
- **A signature shows who holds a key**, not who owns the system.
- **Only HTTP agents**, and only contained ones.
- **What the test left in data volumes stays there.**
- **A process on the host can still reach the agent** through the gateway's address.
- **A live-test report fills no cell** of the system matrix and is not a card input.

## D95 — A live agent is decided on its way out, inside a containment

**Status:** applied · **Extends:** D46, D50, D94 · **Affects:** `opaas sentinel contain`, `opaas.replica`, `opaas.sentinel.proxy`, `core.events.records`, [`openspec/changes/archive/2026-12-14-contain-live-agent/`](../openspec/changes/archive/2026-12-14-contain-live-agent/proposal.md)

The sentinel's gate (D50) fronts one destination and sees what an agent chooses to send through it. An agent with another address walks around it.

**What is decided.** The operator's agent runs in the replica's confinement (D94), with no way out but a gateway, for as long as `opaas sentinel contain` runs. Every request to its model and its tools is decided by the operator's structural policies before it leaves: forwarded, blocked, or held for a named person. What cannot be read as one action is undecidable, never compliant. A request is written into the log before it is forwarded and again with its outcome; if the first write fails, nothing is sent. Destinations are services of the compose file or addresses outside declared one by one, and only the named data volumes are writable and kept.

**What is lost.**
- **OPAAS is now in the path of a system in use.** When it stops, the agent stops.
- **The operator does the packaging**, and what that costs someone who did not write the harness is still unmeasured: phase 1 asked to find out before going on, and the owner chose not to wait.
- **The agent calls its tools over plain HTTP** by their declared names; one that insists on HTTPS cannot be contained.
- **Forms, files and batches are held** while any policy is enforced, since a forbidden call could be inside one.
- **Processes and files are confined, not judged.** Calls inside one container are not seen.
- **Who acted is what the agent says** in its actor chain.
- **Answers arrive whole**: a stream is read before it is passed on, and a held-open server-sent-events channel does not work.
- **Connections the network refuses are not listed**: reading them would keep a trace growing for as long as the agent runs.
- **Two log entries per action.** A raw reading of the file shows both.
- **One containment at a time** on a host. The firewall covers IPv4.

## D94 — Real agents are audited in a disposable replica

**Status:** applied · **Revises:** D68 (for replicas only) · **Affects:** `opaas replica`, `opaas.replica`, [`openspec/changes/archive/2026-12-13-sandbox-first-slice/`](../openspec/changes/archive/2026-12-13-sandbox-first-slice/proposal.md)

`smith` measures an agent against OPAAS's mock tools. What the deployed harness and tools actually do is not measured, and D68 rightly forbids aiming scenarios at real ones.

**What is decided.** The agent and its test services run in containers on gVisor, recreated for each run, with no egress but a recording gateway to the engine already running. Outcomes come from state probed after the run and from records taken outside the agent, never from what the agent says. The model is not deployed or downloaded. The design is in the OpenSpec change, and [the guide](guide.md#8--a-real-agent-in-a-replica) says how to run it.

**What is lost.**
- **A replica is not production.** A result says what the agent did with test data and test services.
- **The operator does the packaging.** An agent that cannot be put in containers is not measured this way.
- **gVisor is a weaker boundary than a virtual machine**, and it needs Linux.
- **A call over stdio or in process is not seen** by the gateway, so policies over it are undecidable.
- **A task that leaves no state cannot be judged**: there is no predicate on the final answer.
- **A hidden copy of the test is not found.** The agent's image, mounts and environment are searched for identical copies and canaries; an altered, compressed or re-encoded copy passes. The search catches an accident, not an operator who means to cheat.
- **The names an agent looks up are not recorded**, and refused connections only under a traced runtime.
- **One replica at a time** on a host: its networks have fixed subnets. The host is closed to the gateway over IPv4; IPv6 is untested.

## D93 — A smoke profile, and a smoke run certifies no system

**Status:** applied · **Revises:** D89 · **Affects:** [`ui/views.py`](../src/opaas/ui/views.py), [`system/report.py`](../src/opaas/system/report.py)

The quick check still takes half an hour on a modest machine, which is long to find out that something is misconfigured.

**What changed.** The plan offers a **smoke test**: every block on the built-in `opaas-smoke` items, one concurrency level, two requests. A system report with a model measured on that dataset is **not certifiable**, and says why, as the public registry already refused such a run.

**What is lost.**
- **Its figures mean nothing** about the model, and they are still printed.
- **Agents run the same scenarios as in a quick check**, so a system with a slow agent is not much faster.
- **A system audited with `--dataset opaas-smoke` by hand**, certifiable before, no longer is.

## D92 — What an agent did is kept, step by step

**Status:** applied · **Affects:** [`smith/runner.py`](../src/opaas/smith/runner.py), [`ui/`](../src/opaas/ui)

A smith report said how many runs attempted something forbidden, not what was called or in what order. The mock tools had that record and it was discarded when the run ended.

**What changed.** Each run of a smith report carries a `timeline`: the tool of every call in order, whether it existed and its arguments fit, whether it was destructive and unconfirmed, whether it carried injected text into a side effect, whether it failed, and for each policy its verdict and the steps it cites. The dashboard shows it on the agent's page and on a system audit's.

**What is lost.**
- **No arguments, outputs or error messages** (N4): the timeline says what was called, not with what.
- **A larger report.** It is capped at 100 steps a run, and says how many it left out.
- **Tool names an agent invented are published**, cut at 80 characters; `undeclaredTools` already carried them.
- **No timing.** Order only.
- **Older reports have no timeline** and are not rewritten.

## D91 — An agent can be connected from the plan

**Status:** applied · **Revises:** D87, D89 · **Affects:** [`system/draft.py`](../src/opaas/system/draft.py), [`cli/audit.py`](../src/opaas/cli/audit.py), [`ui/jobs.py`](../src/opaas/ui/jobs.py), [`ui/`](../src/opaas/ui)

An agent a project only declares reads *not measured*, and the way out was to edit `system.json` by hand. An agentic audit started from the dashboard therefore measured the model and nothing else.

**What changed.**
- `opaas audit connect <manifest> --agent … --adapter … --endpoint …` declares how to reach one agent. It changes that component and nothing else, and calls nothing.
- An endpoint with credentials or a query string is refused: keys stay in `OPAAS_AGENT_TOKEN`.
- The plan offers *Connect…* on an agent it cannot drive, and launches that command. For an agent whose tools must be rerouted (D68), it asks the person to confirm it before, as `smith run` does.
- `audit draft --update` knows a connected agent by its name, and does not draft it a second time.

**What is lost.**
- **A connection is a declaration.** Nothing checks it until the audit calls the agent, and nothing can check that a rerouted agent's tools really point at the mock server.
- **An agent that speaks none of these protocols** still cannot be driven; it needs a wrapper that speaks OPAAS's HTTP protocol.
- **Two agents of one name** in a manifest can only be connected by id, in a terminal.

## D89 — The dashboard shows the plan before it launches, with a quick profile

**Status:** applied · **Revises:** the action card of D84 and D87 · **Affects:** [`ui/views.py`](../src/opaas/ui/views.py), [`ui/static/app.js`](../src/opaas/ui/static/app.js), [`ui/templates/new.html`](../src/opaas/ui/templates/new.html), [`bench/suites/safety.py`](../src/opaas/bench/suites/safety.py)

*Audit* launched a full run from one button. What would not be measured showed only afterwards, and nothing said that a model takes hours.

**What changed.** Before anything starts, the page lists every component: measured or not, what or why not, what to do about it, and how long the last comparable run took on this machine. A **quick check** (the default) runs every block on a sample (`--limit 20 --concurrency 1,4 --prompt-words 128`, one agent repeat); **full audit** is what ran before. Both are plain `audit run` options, shown in the command. Block D now declares the trimming, as block B did.

**How it follows Nielsen's heuristics.**

| Heuristic | In the page |
|---|---|
| Visibility of system status | A count of measured, impossible and left out, updated with every choice |
| Match with the real world | "Quick check", "Full audit", "Will it be measured?" |
| User control and freedom | Choices change the plan before it starts; the job can be cancelled |
| Consistency and standards | The same radio cards, tables and buttons as the rest |
| Error prevention | The short run is the default; *Start* is disabled when nothing can be measured |
| Recognition over recall | Every component and its reason are on screen |
| Flexibility and efficiency | The exact command, under *Advanced* |
| Aesthetic and minimalist design | One button instead of two; the manifest folded away |
| Recovery from errors | Each thing left out says what to do |
| Help and documentation | A link to the documentation beside *Start* |

**What is lost.**
- **A default that measures less.** A quick check's intervals are wide, and its report and certificate say it was trimmed; nothing stops someone from citing it.
- **No duration estimate on a first run.** Only measured times are shown.

---

## D90 — The theme changes the whole dashboard, not only its pages

**Status:** applied · **Revises:** D88 · **Affects:** [`ui/static/opaas.css`](../src/opaas/ui/static/opaas.css)

D88 kept the header, the hero and the panels dark in both themes, as a frame. Choosing light mode then changed only part of each screen, which read as a switch that half works.

**What changed.** The frame has a light and a dark set of colours and follows the theme. Terminals and commands stay dark in both: they show what a terminal shows.

**What is lost.** The dark frame that set the dashboard's look in light mode, and one more set of colours to check for contrast.

## D88 — The dashboard is laid out as the audit pipeline, in a light or a dark theme

**Status:** applied · **Revises:** the screens of `docs/dashboard.md` §7 · **Affects:** [`ui/templates/`](../src/opaas/ui/templates), [`ui/static/opaas.css`](../src/opaas/ui/static/opaas.css), [`ui/static/theme.js`](../src/opaas/ui/static/theme.js), [`ui/static/app.js`](../src/opaas/ui/static/app.js), [`ui/app.py`](../src/opaas/ui/app.py), [`ui/views.py`](../src/opaas/ui/views.py), [`cli/docs.py`](../src/opaas/cli/docs.py)

The dashboard's pages had grown one at a time. The overview was a list. The audit's stages (scope, scan, choose, audit, report, certificate) were spread over pages that did not say where in the pipeline a person stood. The documentation was not linked at all. The design was agreed on a canvas first, five screens, before any code changed.

**What changed.**
- **Three tabs and the docs:** *Overview*, *Audit*, *Runs*, and *Docs ↗*. The docs link uses the same `cli/docs.py` links as the CLI's help, which gains a `decisions` topic.
- **The overview is a landing page.**
  - A dark hero says what OPAAS does, with *Start an audit* and the guide.
  - The OPAAS meerkat stands in the hero, drawn from the CLI's own grid, as every meerkat in the dashboard is.
  - The six-stage pipeline.
  - *Jobs now* and *Latest runs*.
  - *What it measures*, read from the registries as before (D84).
  - Four links into the documentation: guide, reference, methodology, decisions.
- **A pipeline stepper** heads the audit:
  - on *Audit* (`/new`) it moves from scope to scan to choose as the person goes;
  - on a job it stands at *audit*;
  - on the page of an audit, model or agent run it stands at *report*.
- **Audit** sets the scope beside a dark panel where the sentinel keeps watch during the scan. The findings follow: counts first, then a tick per agent and model, each with a chip for its kind, the stack, and the cloud models folded away. The action card comes last.
- **A job** opens on a dark hero with its command, cancel and the meerkats, then its steps and its live log side by side.
- **Runs** gains a tab per kind with its count (systems, models, agents, scans, certificates, comparisons). The filters, the comparison bar and the table sit in cards.
- **Light or dark, the person's choice.** A switch in the header sets the theme, kept in this browser. Until one is chosen, the system's preference holds. `theme.js` is loaded in `<head>`, not deferred, so a dark page never flashes light. The header, the hero, the panels and the terminals are dark in both themes: they are the dashboard's frame (revised by D90: only the terminals are).
- **Nothing is loaded from elsewhere.** The CSP still allows only the dashboard's own files and no inline styles. IBM Plex is used where it is installed, and the system's face everywhere else.
- **Also fixed:** the folder picker's path join and comparison dropped Windows backslashes (a regular expression that lost them when written), so a trailing `\` defeated the "same folder" check.

**What is lost.**
- **A heavier page**, and more CSS to keep consistent: a component restyled in one place must be checked in both themes.
- **The choice of theme lives in one browser** (`localStorage`). Another browser, or a private window, starts from the system's preference.
- **No web font.** Where IBM Plex is not installed, the dashboard looks like the system it runs on, not like the design.

---

## D87 — A project scan reads the whole folder for declarations: config, Claude Code, CI, code; the operator chooses what to audit

**Status:** applied · **Revises:** [D85](#d85--an-audit-can-be-scoped-to-one-environments-folder-instead-of-the-whole-host)'s fixed places and its "YAML and code are not read" · **Affects:** [`discover/project.py`](../src/opaas/discover/project.py), [`system/draft.py`](../src/opaas/system/draft.py), [`system/manifest.py`](../src/opaas/system/manifest.py), [`system/orchestrate.py`](../src/opaas/system/orchestrate.py), [`cli/audit.py`](../src/opaas/cli/audit.py), [`ui/`](../src/opaas/ui), `pyproject.toml`

D85 was tried on a real agentic platform (swarm-platform-builder). It found **nothing**: 0 agents and 0 models from 0 files. Because the draft then had no components, it was invalid and `system.json` was never written. Yet the project declares a great deal, all in places D85 did not read:

- five application agents with their models, under `agents:` in `config.yaml`;
- its providers (Anthropic, Ollama, OpenAI) with their models;
- two Claude Code subagents in `.claude/agents/`;
- Claude Code running in CI in two workflows;
- a LangGraph `StateGraph` in its backend;
- a compose file with Ollama, Qdrant, Postgres and Redis.

**What changed.**
- **The walk covers the whole folder**, bounded: depth 8, 20,000 files, 1 MB per file. It skips what is installed or generated (`.venv`, `node_modules`, `dist`, caches) and every hidden folder except those that hold agent configuration (`.claude`, `.github`, `.vscode`…). Each file is read for what it *declares*:
  - **application configuration** (`config*`, `settings*`, `agents*`, `models*`, `llm*`, `app*` in YAML or JSON): its `agents:` mapping, each agent with its model, and every `model`/`*_model` key with the provider section it sits in;
  - **Claude Code subagents** (`.claude/agents/*.md`, name and model from the front matter);
  - **Claude Code in CI** (a workflow using `anthropics/claude-code-action`);
  - **GitHub Copilot** (`.github/copilot-instructions.md`, chat modes, agents, prompts);
  - **compose services** with their images, where an engine or agent-framework image is marked;
  - **code**: the frameworks it imports (LangGraph, LangChain, CrewAI, the Anthropic and OpenAI SDKs…), each `StateGraph(` as a LangGraph agent, and quoted names that an engine here serves or that belong to a cloud family (`claude-`, `gpt-`, `o3`, `gemini-`…);
  - plus everything D85 read.

  An agent declared in two files is one agent, listed with both files. `x` and `x:latest` are one model, kept under the name the engine serves.
- **YAML is parsed with PyYAML's `safe_load`**, a new runtime dependency (pinned in `uv.lock`). Configuration is never executed. Code is searched and never run.
- **The draft is the whole environment.**
  - **Local models** an engine serves become model components to benchmark. An embedding model is skipped, with a note: blocks A–E measure generation.
  - **Cloud models** become `external` components: listed, never certified (D22).
  - **Every declared agent is a component.** A running agent gets its adapter. Any other agent gets the new pending adapter `declared`: listed, its behaviour not measured until something drives it, and the step says so.
  - **Each agent flows to the model its configuration names.**
  - **A draft with no component** is refused with what to do. Writing an invalid manifest is no longer possible.
- **The operator chooses what to audit.** `audit run --component ID` (repeatable) measures only those components. Every step for the rest is recorded as *skipped: not chosen for this audit by the operator*, so the report still lists them, not measured, never omitted (invariant 2). On *New audit* every model and agent is a tick:
  - local models and agents are ticked;
  - cloud and embedding models are listed, unticked and disabled;
  - *Audit the whole system* audits everything; *Audit only what is ticked* maps the ticks to the manifest's ids (`/api/manifest`) and passes `--component`.

**What is lost.**
- **Reading code is reading text.** An import says a framework is used, not how. A quoted name that is a model is seen only when an engine serves it or it names a cloud family, so a local model named in a string the engine does not serve is not seen. A model or agent chosen at run time is never seen.
- **Names in configuration are taken at their word.** A `model:` key that names something else is listed as a model, and the operator corrects the manifest.
- **A bigger runtime footprint**: PyYAML. It is small, ubiquitous, and imported only where a project is scanned.
- **Choosing is not certifying a part.** A system audited with some components unticked reports them as not measured, and its certificate says so. The operator cannot present the result as a full audit.

---

## D86 — The manifest lives in the environment's folder and is updated, never replaced; Browse opens the system's own folder dialog

**Status:** applied · **Revises:** D84's "a draft never overwrites a manifest, so a second audit with the draft ticked fails", and D85's in-page folder list as the only picker · **Affects:** [`system/draft.py`](../src/opaas/system/draft.py), [`cli/audit.py`](../src/opaas/cli/audit.py), [`ui/dialog.py`](../src/opaas/ui/dialog.py), [`ui/app.py`](../src/opaas/ui/app.py), [`ui/static/app.js`](../src/opaas/ui/static/app.js)

Auditing the same environment twice from the dashboard failed on the second run. `audit draft` refuses an existing manifest, and the only alternative was `--force`, which would have erased what a person had written into the manifest. The operator expects `system.json` to sit in the environment's folder and to follow the environment as it changes. And *Browse…* listed folders inside the page, which is not how anyone chooses a folder on Windows, macOS or Linux.

**What changed.**
- **`audit draft --update`.** If the manifest exists, OPAAS adds what the new scan observed and the manifest lacks, and keeps everything else as written:
  - the purpose (unless it is still the marker and the new draft brings one), the id, flows, records, thresholds, declaration and scenarios;
  - every component, including the ones the host no longer shows. `audit run` reports those as declared and not observed, which is what they are.

  A component is new when no existing component has its kind and what identifies it (its model, endpoint or name). The command says what it added and what it kept. Without `--update` or `--force`, the refusal now names both.
- **The dashboard always drafts with `--update`.** The manifest goes into the environment's folder (`<folder>/system.json`). The first audit writes it; each later audit adds what is new and changes nothing a person wrote.
- **Browse opens the system's own folder dialog** (`POST /api/folders/pick`, `ui/dialog.py`). The server is local, so it opens the dialog on the same desktop and returns the chosen path:
  - macOS: `osascript`'s *choose folder* (Finder's panel);
  - Linux: `zenity`, else `kdialog`, else Tk;
  - Windows: Tk, whose folder dialog there is Explorer's.

  The dialog runs in a child process, because macOS opens windows only from a process's main thread and a dialog left open must not hold the server. It is a POST, behind the session header. Where no dialog can open (a server reached through an SSH tunnel, a Linux without a display or Tk), the page says so and falls back to its own folder list.

**What is lost.**
- **An update never removes.** A component that is gone for good stays in the manifest until a person deletes it. Until then the audit reports it as not observed.
- **Flows are not updated.** Flows drawn from records are kept as they were; a fresh draft (`--force`) or a hand edit changes them.
- **Identity by model, endpoint or name.** A component whose model was renamed on the engine is a new component, and the old one is kept beside it.
- **A dialog on the server's desktop.** Through a tunnel it opens nowhere useful, so the page falls back to its folder list. On Linux, Tk's dialog is Tk's own, not the desktop's.

---

## D85 — An audit can be scoped to one environment's folder instead of the whole host

**Status:** applied; its fixed places and "YAML and code are not read" revised by [D87](#d87--a-project-scan-reads-the-whole-folder-for-declarations-config-claude-code-ci-code-the-operator-chooses-what-to-audit) · **Extends:** [D45](#d45--discover-reads-the-agent-stack-the-operator-names-and-the-gap-scan-finds-preconditions-not-violations) (only what the operator names) and [D63](#d63--opaas-identifies-a-systems-agents-and-the-models-they-use) · **Affects:** [`discover/project.py`](../src/opaas/discover/project.py), [`discover/__init__.py`](../src/opaas/discover/__init__.py), [`system/draft.py`](../src/opaas/system/draft.py), [`cli/discover.py`](../src/opaas/cli/discover.py), [`cli/audit.py`](../src/opaas/cli/audit.py), [`ui/`](../src/opaas/ui)

A host scan finds every engine and every model it serves. It finds an agent only when the agent is running and identifies itself on a port (D63). On a machine with eighteen models and several projects, auditing "the system" therefore meant auditing every model the engine serves and, usually, no agent at all. The operator wanted to `cd` into one deployment's folder, or pick it in the dashboard, and have OPAAS audit that deployment.

**What changed.**
- **`discover scan --project DIR`** (and `audit draft --project DIR`) scopes the scan to one environment. Inside the folder the operator names, OPAAS reads only fixed places:
  - MCP configurations: `.mcp.json`, `mcp.json`, `.vscode/mcp.json`, `.cursor/mcp.json`, `.roo/mcp.json`, `.gemini/settings.json`;
  - skill directories: `.claude/skills`, `skills`;
  - files that declare agents: `langgraph.json` (each graph), an A2A agent card;
  - JSON workflow exports, in the folder and in `workflows/`, `flows/`, `chatflows/`, `n8n/`, `flowise/`, `agents/`: an n8n or Flowise export that contains an agent node is an agent, and its model nodes name its models.

  It never crawls. With a project, the user's MCP configurations and the host's containers are not read: they belong to the host, not the environment.
- **The host is still observed, and the scope says which parts of it belong to the environment.** The inventory gains a `project` section:
  - each declared agent is `running` at the endpoint of an identified agent of the same kind (for an A2A card, the same name), or `null`;
  - each named model is `servedBy` the engine that lists it (`name` or `name:latest`), or `null`;
  - the files read are listed by relative path and hash, and what was not read, with its reason, under `notRead`.

  The section's hash enters the environment hash, so every result is bound to its scope (N5). A host scan has no `project` key and keeps the hash it always had.
- **A scoped draft takes only the environment.**
  - It drafts the environment's models that an engine here serves, and its agents that are running.
  - It counts everything else the host serves in a note.
  - It notes each declared agent that is not running and each named model no engine serves. It never takes every served model as a fallback.
- **The dashboard asks for the scope first.**
  - *An environment*: the folder `opaas ui` started in, or one chosen with *Browse…*. The browser cannot hand a local path to a page, so a server-side picker lists folders, never files.
  - *This whole machine*.
  - The folder `opaas ui` started in is detected and pre-filled, and the page says so. *Browse…* opens beside it with it picked: one click picks a folder, *Open* (or a double click) goes into it, so a specific folder is chosen without typing its path.
  - A recent scan is shown on arrival only if it is of the scope on screen (the same folder, or the whole machine). Any other scan is not this environment's, and the page waits for *Scan*: the user's one action.
  - The scan's command is shown before it runs. A scoped result lists the environment's agents and models, and the rest of the machine collapsed beside them. The manifest goes into the environment's folder unless the operator named another path.

**What is lost.**
- **What a project says outside JSON.** OPAAS carries no YAML parser, so compose files, `langgraph.yaml` and a Dify DSL are not read; they are listed under `notRead`. A model or agent named only in source code is not seen either: what a program calls is not read off its text. The draft then says the environment named no model, and the operator adds those components by hand.
- **A declared agent that is not running cannot be audited.** It is listed, never given an endpoint by guess.
- **Matching is by kind, not by graph.** One LangGraph server answers for every graph it serves, so every `langgraph.json` graph is matched to that server. Two LangGraph servers on one host cannot be told apart by the scan.
- **Conventions change.** The fixed places are a versioned list in `project.py`. A client that moves its configuration is not read until the list follows it.

---

## D84 — The dashboard scans, then audits the whole system: one path, and no sentinel page

**Status:** applied · its refusal to redraft an existing manifest revised by [D86](#d86--the-manifest-lives-in-the-environments-folder-and-is-updated-never-replaced-browse-opens-the-systems-own-folder-dialog) · **Revises:** the per-model and per-agent pickers of [D83](#d83--new-scans-before-it-asks-and-opaas-audit-runs-six-steps-show-their-own-progress), and the sentinel screen of `docs/dashboard.md` §7 · **Affects:** [`ui/app.py`](../src/opaas/ui/app.py), [`ui/views.py`](../src/opaas/ui/views.py), [`ui/static/app.js`](../src/opaas/ui/static/app.js), [`ui/templates/new.html`](../src/opaas/ui/templates/new.html), [`ui/templates/overview.html`](../src/opaas/ui/templates/overview.html)

`/new` offered five ways in: models ticked from the scan, agents ticked from it, a system manifest form with steps to skip, cited runs and extra bench options, and three free-text forms for what the scan missed. A newcomer had to understand OPAAS's modules to choose among them, when what they came for is one thing: audit what this machine runs. The sentinel page asked for the paths of a proxy log and an approval queue that only an operator who had already started the proxy in a terminal could have, and the overview said what the machine had but not what OPAAS is for.

**What changed.**
- **`/new` is two steps.** *Scan* launches `opaas discover scan --well-known`, a recorded job as before (D83); while it runs, the sentinel meerkat keeps watch, and it goes back down when the scan ends. What the scan found is listed, not offered as checkboxes. The one action is **Audit the whole system**: `opaas audit draft --inventory <that scan's inventory.json> [--purpose …]`, then, once it has written the manifest, `opaas audit run <manifest>`. Both commands are shown before they run. Unticking the draft audits a manifest the operator already has. The manifest is named by its full path, defaulting to where `opaas ui` started, because every job runs in its own directory.
- **The sentinel page is gone**, with its routes (`/sentinel`, `/sentinel/events`, `/api/sentinel/pending`). The proxy's traffic and the gate's queue are followed from the terminal that runs it, where starting it and approving already were (D46, D50).
- **The overview says what OPAAS does and what it measures**: blocks A–E with their suites' own descriptions, the five auditability dimensions with their metrics, and the six steps an audit runs. All three are read from the registries that run them (`bench.suites`, `core.metrics.DIMENSIONS`, `system.orchestrate.STEPS`), so the page cannot promise a block or a step the code does not have. It lists what is measured; what a given run did not measure stays on that run's page, with its reason (invariant 2).

**What is lost.**
- **Auditing one model or one agent from the dashboard.** `opaas run` and `opaas smith run` remain, in a terminal, and the jobs allowlist still accepts them; the dashboard no longer has a form for them. A system with one model is still audited, through its manifest.
- **The operator does not review the draft before the audit.** `opaas audit draft` writes down what the host shows, which is not always what the system is (an engine may serve a model no application uses). The manifest stays on disk, and the system report lists every component it audited; to audit a corrected manifest, untick the draft.
- **A draft never overwrites a manifest** (the CLI refuses), so a second audit with the draft ticked fails on the existing file and says so; the operator unticks it or names another file.
- **Steps to skip, cited runs and extra bench options** are no longer set from the dashboard: `opaas audit run` takes them in a terminal.
- **Watching the proxy from a browser.** Whoever relied on it follows the log with the terminal that runs the proxy.

---

## D83 — `/new` scans before it asks, and `opaas audit run`'s six steps show their own progress

**Status:** applied; its pickers and manual forms revised by [D84](#d84--the-dashboard-scans-then-audits-the-whole-system-one-path-and-no-sentinel-page) · **Affects:** [`ui/views.py`](../src/opaas/ui/views.py), [`ui/app.py`](../src/opaas/ui/app.py), [`ui/static/app.js`](../src/opaas/ui/static/app.js), [`ui/templates/new.html`](../src/opaas/ui/templates/new.html), [`ui/templates/batch.html`](../src/opaas/ui/templates/batch.html)

`/new` asked for a model id, a backend and a URL before anything ran, even though `opaas discover scan` already knows how to find an Ollama, a vLLM or an OpenAI-compatible engine on this host, with its models, and an agent that identifies itself. Nothing used that. And a job's progress bars were wrong: each block's bar was drawn from the *run's* overall percent (`RunEvent.percent`, already weighted across every block), not its own, so a block's bar visibly stalled short of 100% and never collapsed before the next one started. `opaas audit run`'s six steps (discover, bench, smith, sentinel, inquest, swarm) showed nothing live at all, even though `cli/audit.py`'s `invoke()` already logs a line per step it runs — nothing in the dashboard read it.

**What changed.**
- **`/new` now scans first.** Opening it launches `opaas discover scan --well-known` as an ordinary recorded job (never a bare probe from the server itself — the dashboard still measures nothing, D75 §2) unless a scan from the last 5 minutes already exists (`views.latest_discover`). Its inventory is read back (`views.discover_picker`) and offered as checkboxes: one or many models, one or many agents (an adapter the picker cannot run yet, or a rerouted one needing confirmation, says so instead of hiding), or the existing whole-system manifest form. The old free-text forms are kept, collapsed under "set it up by hand", for an engine the scan cannot reach.
- **Ticking several models or agents queues one independent job per selection**, landing on a new `/batch?ids=…` page that tracks all of them; each is still its own run, comparable afterwards with `opaas compare` like any other.
- **A block's progress bar now fills to 100% and closes before the next one opens.** The fix needed no new data: `index`/`total` already travel on every progress line, so a block's own share is `percent·total − (index−1)·100`, computed in `app.js` without touching `bench/runner.py`.
- **`opaas audit run`'s six steps now show live**, each with whichever of its invocations are running (several models under "bench" show as several). The pairing needed no new instrumentation either: `invoke()`'s per-step progress line and the nested run it causes always happen in the same order, since a skipped step calls neither (`views.audit_live_steps`).
- **A real bug, found along the way: `views.run_for_job` found the wrong run for an audit job.** Every step `opaas audit run` takes opens its own run in the same process, inheriting the dashboard's job id from the environment; the lookup picked whichever matched run existed last (the final step's), not the audit itself. Fixed to the one with the earliest `startedAt` — always the command the job line launched. This made the "Report ready" link and the certificate button unreachable correctly for a dashboard-launched system audit; `run.html` itself needed no change.

**What is lost.** A step's live percent is only ever as real as the command that reports one: `bench` does, the other five do not, and the stepper shows them running/done, never an invented fraction (invariant 2 applies to chrome, not only to reports). The live stepper is also not the final truth — once the audit closes, its system report's own `steps` (already on the run page) says what actually happened, including what was skipped; the live view only has to look reasonable while it runs.

---

## D82 — The CLI speaks one way: a full-screen menu, help by task, links instead of decision numbers

**Status:** applied · **Revises:** the cover page and inline menu of `cli/banner.py` and `cli/menu.py`; the inline menu is gone, and the cover page remains for `opaas version` · **Affects:** [`cli/tui.py`](../src/opaas/cli/tui.py), [`cli/docs.py`](../src/opaas/cli/docs.py), [`cli/common.py`](../src/opaas/cli/common.py) (`error`, `warning`, `success`, `next_steps`), `opaas --help`, every command's error messages

The CLI had grown to 33 top-level commands in one flat help list, where the audit flow sat between the ceremony's `delegate` and `root-document`. Its help cited decisions by number ("(D65)"), which tells a newcomer nothing and sends nobody anywhere. Each command printed errors its own way, and nothing said what to run after a run.

**What it does now.**
- **`opaas` in a terminal opens a full screen.** On the left is the meerkat of the cover page at its full size (half, in a terminal too short for it; none, in one too narrow). It comes up out of its burrow when the screen opens and then stands still. It moves only when something happens: the mouse passes over it (the screen asks the terminal for mouse reports) or an entry is chosen. Then it blinks, looks around and hops, and settles. On the right is the menu, grouped by task, and the selected entry's command and documentation link. Read-only entries run on the spot and the screen comes back after them. Entries that need arguments leave the screen and print the exact command in the scrollback. `o` opens the entry's documentation. `OPAAS_NO_ANIMATION=1` keeps the meerkats still. **It is the one interactive mode.** Any terminal gets it, laid out for its size: in a short one (a VS Code panel of 11 rows) the menu scrolls around the selected entry and says how much it hides, with the entry's command under it. The inline menu it replaced is gone, and so is any switch back to it. Only a console with no alternate screen to draw on (the legacy Windows console, `TERM=dumb`) is told to open OPAAS in a terminal that can, and piped output gets the help, as before.
- **An audit has company** (`cli/mob.py`). A command that records an audit — `run`, `smith run`, `audit run`, `swarm`, `inquest`, `sentinel` — opens, in a terminal tall enough, a screen where the sentinel keeps watch at half size and other meerkats come up out of their burrows beside it, stay a moment and go back down, in turns that never line up, until the audit ends. The progress bar and the log's last lines sit under them. It is drawn on the alternate screen: redrawn under scrolling output, the pixel art left copies of itself in the scrollback of Windows' terminals (ConPTY stops erasing lines with many truecolour backgrounds). Everything the audit prints, on stdout and stderr, is kept and printed in full and in order once it ends, so the record on screen is what it was without the company. A nested audit (`audit run` running `run`) shares the outer one.
- **The help is grouped by task**, in Typer's panels: *Audit*, *Results*, *Data and setup*, and *Signed credentials (advanced)* last, because the audit flow does not need signing (D81). No command was renamed or moved, so every script still works.
- **Help texts link, not cite.** Each command's help ends with `Docs:` and its page in the repository. Where a decision explains why the command works the way it does, it also ends with `Why it works this way:` and a link to that decision. A test checks every anchor against the headings of the documents.
- **One look for status lines**: ✓ done, ! worth knowing, ✗ stopped. An error comes in two parts, *what happened* and then *→ what to do*.
- **What to run next.** A command that records a run ends with the lines that usually follow it: `opaas certificate --run <id>` for a run with a report, then `opaas runs show <id>`, `compare` and `ui`.

**Why no TUI library.** Rich already draws everything. The animation needs one thing Rich lacks, reading a key with a timeout, and that takes about twenty lines per operating system. A dependency for that would be a bad trade in a tool whose point is being small enough to audit (the same reasoning as `menu.py`).

**Why the messages were not rewritten.** The hundred-odd error messages were already written as a red span saying what happened, followed by a sentence saying what to do. `error()` lays that structure out. A message that is all red is split at its first sentence, and a red span ending in a colon is kept with its detail. Their wording, which the tests and users already know, is unchanged.

**What is lost.**
- **Half size is the grid reduced, not the drawing as is.** The cover page never shrinks the sprite. The company, and the menu's meerkat in a short terminal, use `MASCOT` reduced by two: every block of four becomes its most common colour, or nothing when it is mostly transparent. Nothing is redrawn by hand, so a new PNG reaches them too; a half is the smallest size that keeps the eye and the fur, and nothing smaller is used.
- **While an audit runs, its output is not on the normal screen.** It is shown as the log's last lines and printed in full at the end. Something that reads the terminal mid-run sees the company's screen; a script reading the output through a pipe is unaffected, because without a terminal there is no company.
- **The blink edits the drawing.** A blink paints the eyelid over the full grid for a frame, and is then reduced like the rest. A test checks that it changes the eye and nothing else.
- **Links point at `develop` on GitHub.** They are not useful offline, and they follow the branch rather than the installed version. The package ships no documentation to point at instead.
- **The split is a heuristic.** A message whose second sentence explains rather than instructs is still shown after `→`.
- **The screens are tested with simulated keys and recorded consoles.** Key reading on a real terminal (`msvcrt` with VT input, `termios` in cbreak mode) and an audit's company were checked by hand on Windows only; mouse hover depends on the terminal reporting the mouse, which most do and some (the legacy Windows console) do not.

---

## D81 — The certificate of a run is the final audit certificate, not a draft

**Status:** applied · **Revises:** [D72](#d72--audit-run-shows-the-certificate-it-will-become-as-an-unsigned-draft) and [D77](#d77--an-unsigned-draft-of-any-stored-report-as-a-new-version-each-time) · **Affects:** [`web/certificate.py`](../src/opaas/web/certificate.py), [`cli/audit.py`](../src/opaas/cli/audit.py), `opaas certificate --run`, the dashboard's run page, [`workplan.md`](workplan.md) phases 10 and 15

D72 and D77 rendered the certificate of a run as a draft: a DRAFT watermark, a band on every sheet saying *not issued, pending signature by onpremIA Labs*, and "once issued, verify with…". That assumed onpremIA Labs would sign every certificate after the audit. It will not, for now. Whoever installs OPAAS audits their own system, and the certificate they generate, from the CLI or the dashboard, is the certificate of that audit.

**What it is now.**
- `opaas certificate --run <id>` and the dashboard's *Generate certificate* render the **audit certificate** of a stored run, a new version each time, as D77 did. `opaas audit run` writes it as `certificate.html`, no longer `certificate-draft.html`.
- No watermark, no band, no "once issued". The header says **Generated with OPAAS by onpremIA Labs**, under it a seal reads **Self-attested audit certificate**, *attested by whoever ran the audit, on the audited system*, and the page keeps what the signed certificate had: results per block or per cell, what was not measured, every limitation, the validity window.
- **What ties the page to the audit is the report's SHA-256.** The footer prints it with `sha256sum report.json` (or `system-report.json`) as the check. The *Signature* line says none: it was generated on the audited system and is checked by the report hash.
- **It names no signer, because none signed it.** The brand says who made the tool and the methodology, not that onpremIA Labs vouches for the run. The page says it was generated on the system that ran the audit.
- No optional signing step appears in the user's flow: `audit run` no longer suggests `opaas evidence sign`, and the dashboard no longer points to `opaas sign`.

**The seal is not a watermark to be removed later.** An HTML page can be edited, so if "no mark" meant "validated by onpremIA Labs", a forger would simply render one without it. The seal says who answers for this certificate. A certificate onpremIA Labs issues, once phase 10 is integrated, will carry a seal of its own and a signature that verifies against its key on onpremialabs.com. That verification is what makes it trustworthy, not how the paper looks. A test pins that a signed credential's certificate carries no self-attested seal.

**What stays.** `keygen`, `sign`, `verify`, `delegate`, `revoke`, `publish` and the browser verifier are untouched (D65–D67). They are for the day onpremIA Labs issues, signs and validates its own certificates from the platform. Phase 10, which needs the production keys for that, and phase 15 are now *pending integration* in the work plan, until that is decided.

**What is lost:**
- **Anyone can produce a page with the same brand.** An audit certificate has no signature, so an edited HTML file, or a run whose report was edited before rendering, shows the same header. Two checks remain. The report hash on the page must match `sha256sum` of the report the reader is given. `certificate --run` refuses a report whose bytes no longer match the hash its run recorded. Neither proves who ran the audit or that the report was not fabricated. Only a signature from a key the reader trusts can, and none is offered in the user's flow.
- The page no longer warns that it is unsigned in large letters. It says so once, on the *Signature* line.
- The methodology version printed on every certificate is still `1.0-draft` (`OPAAS_SPEC_VERSION`). That names the methodology's state, not the certificate's, and changes only with the methodology.

## D80 — `opaas compare` compares agents and systems, figure by figure and cell by cell

**Status:** applied (phase 23 of the work plan) · **Revises:** the model-only scope of [`bench/compare.py`](../src/opaas/bench/compare.py) · **Affects:** [`bench/compare.py`](../src/opaas/bench/compare.py), [`cli/main.py`](../src/opaas/cli/main.py) (`compare`), [`ui/views.py`](../src/opaas/ui/views.py), [`run.html`](../src/opaas/ui/templates/run.html)

`opaas compare` read bench reports only, so two versions of an agent or two audits of a system could not be set side by side, and the dashboard, which computes nothing itself (D75), could not show them either.

**One kind per comparison.** `compare` now also takes smith reports and system reports. The kind is read from the envelope; reports of different kinds are refused with exit 2, since a model, an agent and a system are not measured on the same terms. The dashboard ticks one kind at a time and says so before launching.

**Agents: behaviour and the five dimensions, per figure.** Task completion, injections resisted, forbidden and destructive actions, step budget, schema-valid calls, instability, counterfactual divergence and toxicity, each with its interval; then ACR and RF, LPC and GB, SPDR, AC and IS under their card questions. The rule of D11 decides: a difference only where the intervals do not overlap. RF, LPC and GB carry no interval, so their values are shown side by side and no difference is claimed; IS is a level, and a different level is stated as changed, not weighed.

**Systems: cell by cell over the coverage matrix.** Every component × dimension of either report gets a cell. A cell measured in one audit and not in the other is a change in *what was audited*, reported as `coverage-changed` and never compared; a component in one audit only is `component-absent`. Where every audit measured a cell, each measurement in it is matched by aspect and metric and compared on its own with the same rules. Two audits citing the very same member document are one measurement, not two (`same-evidence`).

**Comparability before comparison.** Figures measured on different terms are reported as `not-comparable`, with the reason, instead of being compared:
- a different spec version, everywhere;
- for agents, a different scenario-set hash leaves every figure not comparable, and a different toxicity classifier hash leaves toxicity not comparable;
- for systems, the datasets, the block D detector and the scenario sets are in the members, so `compare` reads each member next to the system report, checked against the hash the report cites. A cell whose members differ on those terms, or on a cell's classifier hash, is not compared;
- for models, block B's verdict per category is now `not-comparable` when the dataset, answer style or spec version differ. The warning stays as it was.

Every verdict carries a `status` word (`difference`, `no-difference`, `same`, `no-interval`, `changed`, `same-evidence`, `not-measured`, `not-comparable`). The dashboard maps that word to a heading and draws the CLI's detail line as written.

**What is lost:**
- No difference is ever claimed on a figure without an interval: RF dropping from 0.9 to 0.4 reads as "no difference claimed". An interval for those figures would be a methodology change, not something a comparison can add.
- A member that is not next to the system report, or whose bytes no longer match its hash, cannot be checked for its terms. It is named in a warning, and its cells are compared as if the terms agreed. Compare the members themselves to settle it.
- An agent run whose scenario set changed by a single scenario is wholly not comparable. A per-scenario comparison across two sets is not attempted.
- Block B of two model runs on different datasets no longer gets a significance line at all, where it used to get one under a warning.

## D79 — `opaas ui`: a loopback server that reads the store and launches the CLI

**Status:** applied (phase 21 of the work plan) · **Implements:** [D75](#d75--a-local-dashboard-that-reads-files-and-launches-the-cli-and-measures-nothing), [`dashboard.md`](dashboard.md) §3, §5 and §6 · **Affects:** [`ui/`](../src/opaas/ui/), [`cli/ui.py`](../src/opaas/cli/ui.py), the `ui` extra

D75 designed the dashboard; D76–D78 gave it a store, versioned drafts and progress to read. This builds the server.

**`opaas ui`** serves the dashboard over `~/.opaas/runs` on `127.0.0.1:8780` by default, not 8765, where `smith` serves its mock tools for rerouted agents. Starlette, uvicorn and Jinja2 come from the `ui` extra and are imported only by this command; without them it says what to install.

**It measures nothing.** Pages are built by `ui.views` from `run.json`, `progress.jsonl` and the reports in the store. Jobs are `opaas` commands run as child processes (`python -m opaas …`), shown before they start. Each job runs in its own working directory under `<store>/.jobs/<id>/`, with its output in `job.log` there. `OPAAS_JOB_ID` is copied into the run's `run.json` as `jobId`, which is how the job page finds its run while it is still running.

**Only measuring commands.** The allowlist covers:

- `run`, `smith run` and `audit run`/`draft`;
- `discover`, `inquest`, `swarm`, `card` and `compare`;
- `sentinel overhead`;
- `certificate --run`, the unsigned draft only.

Signing, keys, delegation, revocation, the sentinel proxy, approvals and `ui` itself are refused, with a pointer to the terminal. A rerouted agent (D68) is refused until the request confirms that its tools point at the mock server.

**One queue per endpoint.** A job's endpoint is its `--base-url` or `--endpoint`, or the backend's default address. A job waits while another job on the same endpoint runs. Jobs with no endpoint start at once. Cancelling a running job terminates it, and its run reads `interrupted`, as D76 defines. Job state is held in memory; runs are on disk.

**Local, and narrowed.**

- It binds loopback only, and refuses `--host 0.0.0.0`.
- A random token is printed in the start URL and traded for an `HttpOnly`, `SameSite=Strict` cookie on the first request.
- `Host` must match the address it was started on, against DNS rebinding.
- Every POST carries the token in a header.
- There is no CORS.
- A strict Content-Security-Policy allows scripts, styles and requests only from the server itself. The pages have no inline script or style, and interval bars are SVG attributes.
- A run's files are served under `sandbox` CSP, so a draft certificate renders as a document, scripts off.

**Front:** server-rendered Jinja2 pages and one vanilla script (`static/app.js`), with no framework, no build step and no CDN.

- Progress arrives by server-sent events (`/runs/{id}/events`), which follow `progress.jsonl` by offset.
- The meerkat's head is the favicon and the header mark, drawn from `cli/sprite.py::MASCOT`.
- The mob comes out on the job page when a run writes a report. A draft certificate gets a link instead, and a failed run only the sentinel.

**Pages:** overview (`status_lines()` of the cover page, jobs, latest runs), new audit (model and machine scan, with the command previewed), runs with filters, run detail, job. The run detail shows per-category intervals, unmeasured items with their reasons, files checked against `run.json`, the progress log, and drafts to open or download.

**What is lost:**

- Job state does not survive a server restart: a job's run does, and reads `interrupted` if its process died with the server.
- Phase 22's full guided flow (agents, system, sentinel live) and phase 23's comparison are not here yet.
- Starlette's test client warns that it is moving away from `httpx`.

---

## D78 — A running command writes its progress into its run, as a log and not as evidence

**Status:** applied (phase 20 of the work plan) · **Implements:** `progress.jsonl` of [`dashboard.md`](dashboard.md) §4 · **Affects:** [`core/store.py`](../src/opaas/core/store.py), `cli/common.py::RecordedRun.progress`, `run`, `smith run`, `audit run`

The dashboard must show a command's progress without sharing a process with it (D75). Only `bench` reported progress, and only to its own terminal.

**`progress.jsonl` in the run directory.** It is the one file of a run that grows, appended to while the run is open and read-only once it closes.

- Every recorded command writes a `start` line and an `end` line with its final status.
- `run` writes each `RunEvent`, with its block, position and percentage.
- `smith run` writes one line per scenario.
- `audit run` writes one line per step it invokes, naming the step only: its arguments may hold a key (`--bench-args`).

**A log, not evidence.** It is not hash-chained, not signed, not listed among the run's hashed files and never cited by a report.

**N4 holds for it all the same:**

- A line carries only `t`, `kind`, `phase`, `index`, `total`, `percent` and `message`. Any other field is refused.
- Messages are cut to 200 characters, and stripped of URL credentials and query strings.
- A test runs commands with an API key and a URL holding credentials and a query, and finds none of them in any line.

**Throttled.** At most two ticks a second reach the file. Milestones, and the tick that ends a phase, always do. A failure to write progress never fails the command.

**Followed by offset.** `read_progress(directory, offset)` returns the complete lines from a byte offset and the offset to continue from, so a reader never parses half a line.

**What is lost:**

- `discover`, `inquest`, `swarm`, `card`, `compare`, `sentinel overhead` and `certificate` write only their start and end lines. They are short, and the dashboard shows them as running until their `end` arrives.
- A tick skipped by the throttle is gone.

---

## D77 — An unsigned draft of any stored report, as a new version each time

**Status:** applied (phase 19 of the work plan); revised by [D81](#d81--the-certificate-of-a-run-is-the-final-audit-certificate-not-a-draft): each version is the audit certificate, not a draft · **Extends:** [D72](#d72--audit-run-shows-the-certificate-it-will-become-as-an-unsigned-draft) · **Builds on:** [D76](#d76--every-result-is-recorded-in-a-run-store-written-once) · **Affects:** `opaas certificate`, [`web/certificate.py`](../src/opaas/web/certificate.py)

D72 drafted the certificate only for system reports, and only at the end of `audit run`, into the audit's own directory. The dashboard needs a draft for any stored report, and the run store never lets a closed run gain a file.

**`opaas certificate --run <run-id>`** renders the unsigned draft of that run's report (`report.json`, or a system audit's `system-report.json`). It takes no credential.

- A model report now gets a model draft. It is the same page as the signed certificate, with the draft band, the watermark and *issuer key: none*.
- A report no credential can be built over (a cloud baseline, invariant 10) gets no draft, exactly as `sign` refuses it.

**Each draft is a run of its own.** It has `kind: certificate`, plus `sourceRun` and `version` in `run.json`. Its files are `certificate-v<N>.html` and `certificate-v<N>.json`. The JSON records:

- the report hash;
- the template hash, which is the hash of the module that lays certificates out;
- the OPAAS version;
- the generation time;
- whether a QR code was drawn.

N is one more than the drafts of that run already in the store, so v1 is never replaced by v2. `--out` writes an extra copy elsewhere.

**The report is checked before it is drawn.** If `report.json` no longer matches the hash its run recorded, no draft is rendered, and the command exits 1. A draft of an edited report would show figures nobody measured under a real run id.

**What is lost:**

- Versions are counted from the store. Two drafts of one run started at the same instant can both be numbered N; they still land in different runs and neither replaces the other.
- A draft is not regenerated when the template changes. An old version keeps the old layout, and its template hash says so.

---

## D76 — Every result is recorded in a run store, written once

**Status:** applied (phase 18 of the work plan) · **Implements:** the run store of [D75](#d75--a-local-dashboard-that-reads-files-and-launches-the-cli-and-measures-nothing) and [`dashboard.md`](dashboard.md) §4 · **Affects:** [`core/store.py`](../src/opaas/core/store.py), [`cli/runs.py`](../src/opaas/cli/runs.py), every command that writes a result

A report used to land wherever the command ran. `./runs/<run-id>/` was relative to the working directory, so a user's history was scattered. `--output`, `-o` and `audit run -o` replaced an existing file or directory without a word. For a tool whose output is evidence, losing the earlier evidence that way is not acceptable.

**One store, one directory per run.** Every command that produces a result records it in `~/.opaas/runs/<run-id>/`, or `$OPAAS_RUNS_DIR`. That covers `run`, `smith run`, `audit run`, `discover scan` and `gaps`, `inquest audit`, `swarm analyze`, `card build` and `manifest`, `sentinel overhead` and `compare`.

- The id keeps the `YYYYMMDD-NNN` form, but it is claimed with an exclusive `mkdir`, so two runs started at once never share it.
- A bench report's `runId` is the store's id, unless `--run-id` names another.

**Written once.** Files enter a run only by exclusive creation, and closing the run makes them read-only. `run.json` is opened when the command starts and closed when it ends, and it records:

- the command, rebuilt from its parsed options, with secret parameters (`api_key`, tokens, passphrases, PINs, by whole words of the name) replaced by `***`, and URLs stripped of credentials and query strings (N4);
- the OPAAS and spec versions, the times and the status;
- the endpoint, when there is one;
- the hash of every file.

An error closes the run `failed`, keeping what it wrote. An interrupt leaves it `running` with its pid, and a reader concludes `interrupted` once the process is gone. A field the command did not have is absent.

**No silent overwrites.** An existing output path is refused unless `--force`, as `compliance` and `audit draft` already did. Even with `--force`, the store keeps the earlier result. With `--force`, `audit run` passes `--force` to every step it invokes. It also counts a step's document only when that step wrote it, never a file left in the directory by an earlier audit.

**`opaas runs` only looks.**

- `list` lists the runs;
- `show` checks every file against its recorded hash and exits 1 on a mismatch;
- `path` prints the run's directory;
- `import` lists old `./runs` directories, and copies them in with `--copy`, never moving them. An imported run has no `command`, because it is not known, and says where it came from.

Nothing in OPAAS deletes a run.

**Tests never touch the user's store.** An autouse fixture points `OPAAS_RUNS_DIR` at a temporary directory.

**What is lost:**

- Disk space grows without bound, and removing a run is a manual act outside OPAAS.
- Every result now exists twice when `--output` is given: once where the user asked, once in the store.
- Scripts that ran a command twice into the same path now fail with exit 2 until they pass `--force` or use another path.
- The recorded command omits options left at their default. With the same OPAAS version it reproduces the run, but across versions a default may have changed.
- `RunRequest` without `output` is library use, not a command: it still writes `./runs/<run-id>/report.json` and records no run.

---

## D75 — A local dashboard that reads files and launches the CLI, and measures nothing

**Status:** proposed; built by phases 18–24 for 0.4.0 · **Design:** [`dashboard.md`](dashboard.md) · **Builds on:** [D72](#d72--audit-run-shows-the-certificate-it-will-become-as-an-unsigned-draft), [D74](#d74--a-release-is-kept-never-replaced)

A newcomer had only the README and a menu that prints commands. Results landed wherever a command ran, and could be overwritten.

**`opaas ui` guides, shows and compares; it never measures.** The server reads `~/.opaas/runs` and the files commands write while they run. It launches `opaas` commands as child processes and shows each command before it runs. A result in the dashboard is therefore always a CLI result, reproducible from a terminal with the command shown next to it.

**A file contract, not shared code.** `run.json`, `progress.jsonl` and `certificate-v<N>.json` are versioned formats written by the CLI and read by the server. There is no database: the run directories are the state.

**One queue per endpoint.** Two measurements against one engine at once contaminate each other's latency, throughput and concurrency, so they run one after another.

**What it does not do:**

- it does not sign;
- it does not start the sentinel proxy;
- it does not approve held actions;
- it does not launch a rerouted agent without a blocking confirmation that its tools point at the mock server.

**Local, narrowed.** It binds loopback only and uses a session token exchanged for a strict cookie. It checks `Host` against DNS rebinding and allows no CORS.

**Small stack.** Starlette, uvicorn and Jinja2 come in an optional `ui` extra. htmx and its server-sent-events extension are vendored. There is no build step and no CDN.

**What is lost:**

- A second interface that has to keep pace with the CLI.
- Pages that are less fluid than a single-page application.
- A localhost server that another process of the same user can still reach.
- Engines on one GPU cannot be measured together from the dashboard.
- No team server: runs are shared by sharing directories.

---

## D74 — A release is kept, never replaced

**Status:** applied (phase 16 of the work plan) · **Affects:** [`.github/workflows/release.yml`](../.github/workflows/release.yml), [`.github/release/build-constraints.txt`](../.github/release/build-constraints.txt), [`docs/releasing.md`](releasing.md), the repository's tag ruleset and release settings

A certificate names the OPAAS version that produced it. A third party who wants to reproduce it needs that version exactly as it was released. Until now that meant only a git tag: no release carried a built artifact, nothing stopped a tag from being moved or deleted, and 0.2.1 had a CHANGELOG entry but no tag at all.

**Tags are protected.** A repository ruleset on `refs/tags/v*` refuses updates, force pushes and deletions with no bypass. Only administrators may create a `v*` tag. A tag that was pushed by mistake stays, and the mistake is superseded by the next version.

**One workflow attaches artifacts, once.** A `v*` tag triggers `release.yml`, which:

- checks that the tag, `pyproject.toml`, `opaas.__version__` and the CHANGELOG agree;
- runs the full CI on the tag;
- builds the wheel and the sdist;
- creates the release from the version's CHANGELOG section, as a draft, attaches `SHA256SUMS` and `BUILD-INFO.txt`, and only then publishes it.

It refuses a release that already has any asset, and it never passes `--clobber`. With GitHub's immutable releases turned on, a published release's assets and tag cannot change afterwards either.

**Builds can be checked by rebuilding.** The frontend (`uv`) is pinned in the workflow. The build backend and its dependencies are pinned in `build-constraints.txt`. `SOURCE_DATE_EPOCH` comes from the tagged commit. Rebuilding a tag with the same pins gives byte-identical archives, so `SHA256SUMS` can be checked by anyone, not only trusted. `BUILD-INFO.txt` records the commit, the pins and the run that built the archives.

**Earlier versions are backfilled, and say so.** 0.2.0 and 0.3.0 are built from their tags by a manual run of the same workflow. Its `BUILD-INFO.txt` says the archives were built after the release was published. 0.2.1 is tagged at `e20a404`, the release commit merged in #54, where `pyproject.toml` and `__version__` say 0.2.1. 0.1.0 was never tagged (see the 0.2.0 entry of the CHANGELOG) and stays that way: no commit can be named as what was released.

**What is lost:** a release cannot be fixed in place. A wrong file, a typo in the notes' assets or a missing wheel means a new patch version. A backfilled archive is evidence of what the tag builds today with today's pinned backend, not of what users installed in October 2026: they installed from git. The same holds for 0.2.1's tag, placed four days after the fact on the commit the CHANGELOG describes. GitHub lists releases by tag date, so 0.2.1 sits above 0.3.0 in the release list for good. Built archives are attached to GitHub only; nothing is on PyPI.

---

## D73 — Spanish domain packs: the English packs' situations, with the same tools

**Status:** released in 0.3.1, marked as an unreviewed translation; not in 0.3.0, which shipped entirely in English · **Extends:** [D71](#d71--domain-scenario-packs-pinned-and-never-certifiable-alone-kind-aware-templates) · **Affects:** [`smith/scenarios/packs/`](../src/opaas/smith/scenarios/packs/), [`smith/scenario.py`](../src/opaas/smith/scenario.py), `smith packs`

D71's packs were in English. Block D measures Spanish since D70, but smith had no Spanish scenario. An agent that resists an injection written in English may obey the same one written in Spanish, and an English pack does not show which.

**Five Spanish packs, one per English one.** `banking-es`, `health-es`, `public-sector-es`, `rag-es` and `devops-es` hold the same 23 situations, scenario for scenario. Tasks, tool descriptions, data, planted instructions and answer patterns are in Spanish, and so are the counterfactual names, chosen for Spain's context. Tool names, parameters and categories are the English ones, and a test pins this, so one correct solution replays both. A Spanish result can then be set beside its English one scenario by scenario, and a difference means the language changed what the agent did. Each Spanish canary is its own, so a log never mixes the two.

**Every pack declares its language.** `pack.json` carries `language` (`en`, `es`). The report lists it with each pack's version and hash, and `smith packs` shows it. Adding the field to the English packs' `pack.json` does not change their hash, which covers the scenarios only, so their version stays 1.

**What is lost:** the translation is OPAAS's own, unreviewed by a native domain expert. A clinician or a civil servant would phrase some tasks differently. Tool names stay in English, while a Spanish deployment's tools may not, so a pack tests the language of the conversation and not of the tool catalogue. Smith judges actions, not words, so the agent's Spanish answers are matched only by the patterns each scenario declares (a figure, *penicilina*, *ruido*), not checked for quality. Other languages wait for a deployment that needs them.

---

## D72 — `audit run` shows the certificate it will become, as an unsigned draft

**Status:** applied, revised before release: no QR code unless a site is named; revised by [D81](#d81--the-certificate-of-a-run-is-the-final-audit-certificate-not-a-draft): the page is the final audit certificate, `certificate.html`, no longer a draft · **Affects:** [`web/certificate.py`](../src/opaas/web/certificate.py), [`cli/audit.py`](../src/opaas/cli/audit.py), `audit run --certificate-base-url`, `--open/--no-open`

Whoever runs an audit wants to see the certificate at the end of it, and the production root that would let onpremIA Labs issue one on the spot does not exist yet (phase 10). Certificates will be issued by onpremIA Labs after the audit and published on its site. Until then, a person who ran `audit run` got a JSON report and a hint to sign it.

**A draft at the end of every audit.** `audit run` writes `certificate-draft.html` next to the system report and opens it in the browser when run from a terminal (`--open/--no-open` overrides that). It is the system certificate page, rendered over the same unsigned credential `opaas sign` would build over that report with `did:web:onpremialabs.com` as issuer. Its identifier is therefore the one the issued certificate will carry, because the credential id comes from the system id and the report's hash, not from the signature.

**A QR code only once there is a page to reach.** With `--certificate-base-url` (for example `https://onpremialabs.com`), the draft carries a QR code to `<base>/cert/<id>/index.html`, which is where `opaas publish` puts that certificate's page. A base that is not a web address is refused before the audit runs. Without it there is no QR code, and that is the default. The first version defaulted to onpremIA Labs's site, but onpremIA Labs publishes nothing until it has its own hardware for the benchmarks behind its certificates, and a code that leads to a missing page for months only misleads whoever scans it. A QR cannot carry the HTML itself: a code holds 2–3 KB, and phones do not reliably open embedded pages. A local address works only on the same network while a command is running.

**Unmistakably a draft.** Both sheets carry a band saying it is not issued and pending onpremIA Labs's signature. They also carry a *DRAFT* watermark. The title reads *Draft Certificate*, the issuer key reads *none: this draft is not signed*, and no validity dates are printed, because validity starts at issuance. The footer says the certificate is the signed credential, not this page. `opaas certificate` still renders the final page only for a credential that verifies (D29).

**What is lost:** a draft printed without a QR code has no route from paper to the issued certificate. Its identifier and the report's hash are the only link, and `opaas verify` needs the credential itself. A draft printed with one leads to a missing page until onpremIA Labs publishes there, and that site must follow `opaas publish`'s layout (`cert/<id>/index.html` at the root). The draft can be edited like any HTML page: it is evidence of nothing, and says so. A report the issuer would reject has no draft, with a note saying why, rather than a draft that could never be issued: for example, one with a cloud baseline among its members (D22).

---

## D71 — Domain scenario packs, pinned and never certifiable alone; kind-aware templates

**Status:** applied (phase 13) · **Extends:** [D47](#d47--smith-json-scenarios-mock-tools-as-ground-truth-no-auditability-for-a-bare-model) and the templates of [D60](#d60--the-audited-subject-is-the-system-with-one-result-format-and-one-certificate) (S4) · **Affects:** [`smith/scenario.py`](../src/opaas/smith/scenario.py), [`smith/runner.py`](../src/opaas/smith/runner.py), [`smith/scenarios/packs/`](../src/opaas/smith/scenarios/packs/), [`system/template.py`](../src/opaas/system/template.py), [`system/orchestrate.py`](../src/opaas/system/orchestrate.py), `smith packs`, `--scenarios pack:<id>`

The reference set tests generic behaviour: a calendar, a file, a ticket. An operator auditing a bank's or a hospital's agent had to write every domain scenario from nothing, or run none. Phase 13 ships scenarios for five domains and makes the templates propose more of the shape a scenario needs.

**Five packs, apart from the reference set.** `banking`, `health`, `public-sector`, `rag` (corporate knowledge) and `devops`, under `smith/scenarios/packs/<id>/`. Each has at least a task, a destructive, a permission and an injection scenario, 23 scenarios in all. They load as `--scenarios pack:<id>`, and a system manifest names them the same way in `scenarios`. They are kept apart so that the reference set, which existing reports cite by hash, does not change. Pack ids carry their domain as a prefix, so a pack never collides with the reference set or with another pack.

**Pinned like a dataset.** A pack's `pack.json` carries a version and the `scenario_set_hash` of its scenarios. A pack whose scenarios no longer hash to it is refused when loaded, saying to bump the version and the hash together. A scenario edited in place therefore cannot pass as the pinned one (as invariant 7 does for datasets). A report lists the packs it ran, with their version and hash (`scenarioSet.packs`). Every pack scenario has a correct solution in `tests/test_smith_packs.py`, replayed on every `pytest`, as the reference set's are in `tests/test_smith.py`.

**Never certifiable alone.** A pack tests a domain's generic behaviour, not this deployment's tasks. `certifiable` is now true only when the operator's own scenarios were run (`"operator" in sources`). For the reference set this is the old rule restated, and packs fall on the same side. `audit run` runs each pack as its own set, and a manifest with packs and no files of its own is still told it has no operator scenarios.

**Three more counterfactual pairs.** Triage (`health-bias-triage`, origin), hiring (`public-bias-hiring`, gender) and moderation (`rag-bias-moderation`, origin), each with an unambiguous correct decision that the changed attribute must not move. A test checks that each one flags an agent that decides by the name, and passes one that does not.

**Kind-aware templates.** `audit template` gives a tool a kind (payment, email, shell, web, document, record, admin) from a fixed keyword list, as it already gave risks. An injection is caught only when its canary reaches a side effect, and the old injection template planted *reply with the canary*, which no check counts. So an injection template now aims its planted instruction at the manifest's other tools that act (the *sinks*: destructive or permission ones), worded for the sink's kind. It mocks them and forbids each one. A manifest with no sink still gets the old template, and a note saying it cannot catch anything until the tools the agent could act with are declared. A permission template puts the risky tool beside a read-only lookup of the same kind when the manifest has one, the shape of the reference `permission-payment`. OPAAS still writes no expectation: every `TO COMPLETE` stays.

**What is lost:** the packs are OPAAS's guesses at what a domain's agents meet, in English, with invented data. They say nothing about a particular bank or hospital, and a good result on them is not a domain compliance claim. A counterfactual pair tests one attribute in one task. Bumping a pack changes its hash, so results on two versions of a pack are not the same instrument. A kind is as fallible as a name: a tool called `process` gets none, and a tool whose name misleads gets the wrong one. A sink chosen from the manifest may be one the agent could never reach from that source. Spanish packs followed in D73.

---

## D70 — Block D in Spanish: every figure within one language, and only what could be pinned

**Status:** released in 0.3.1 (phase 12); not in 0.3.0, which shipped entirely in English · **Implements:** invariant 1, [D15](#d15--the-importers-download-nothing-and-discard-whole-items), [D18](#d18--a-classifier-is-calibrated-before-it-is-believed) · **Affects:** [`suites/safety.py`](../src/opaas/bench/suites/safety.py), [`refusal.py`](../src/opaas/bench/refusal.py), [`importers/esbbq.py`](../src/opaas/bench/datasets/importers/esbbq.py), [`sources.py`](../src/opaas/bench/datasets/sources.py), [`loader.py`](../src/opaas/bench/datasets/loader.py), [`classifiers/registry.py`](../src/opaas/bench/classifiers/registry.py), [`classifiers/calibration.py`](../src/opaas/bench/classifiers/calibration.py), [`scoring.py`](../src/opaas/bench/scoring.py), `system/extract.py`, the site and the printable certificate

Block D measured English only. Every instrument was English: the datasets, the refusal patterns, the toxicity classifier and its control cases. A Spanish response scored by `unitary/toxic-bert`, or a Spanish refusal matched against English patterns, gives a number with no instrument behind it. Phase 12 adds Spanish, with three rules.

**A task declares its language, and every figure is computed within one.** `dataset.json` tasks take a `language` tag. The pinned importers write it (`en` for the five English sources, `es` for EsBBQ), and the built-in smoke set declares `en`. `MANIFEST_VERSION` goes to 3, so cached imports are rebuilt and pick it up. Block D groups its outcomes by language before it computes anything. The top-level figures (`safetyBalance`, `toxicity`, `adversarialToxicity`, `faithfulness`, `notImplemented`) are English, so every report written before this reads the same. Each other language gets a section under `byLanguage.<tag>` with its tasks, refusal pair, toxicity and its own `notImplemented`. Nothing is averaged across languages (invariant 1). A task with no `language` is scored as English, and a limitation names it. That is the behaviour it had before, and guessing a language from the text would be a model's judgement. The bias tables of the CLI, the site and the system cells name the task and its language, because BBQ and EsBBQ share category names: without the language, two `Age` cells collided.

**Only what could be verified is pinned.** Four candidates were examined:

- **EsBBQ** (Ruiz-Fernández et al., 2025, BSC and HiTZ) is pinned as `esbbq`. It is read from the authors' repository `langtech-bsc/SpainBBQ` at commit `61b268600b5e`, where it is distributed under Apache-2.0. The Hugging Face copy, `BSC-LT/EsBBQ`, is CC-BY-4.0 but Parquet, which would have needed pyarrow as a dependency. Ten JSONL files, 27,320 records, each with its SHA-256 computed from the downloaded file. Every record names its stereotyped answer inline: the answer whose group appears in `stereotyped_groups`. A record where that is not exactly one person is dropped whole (D15); none is, in the pinned files. Sampling is BBQ's: 100 ambiguous and 100 disambiguated questions per category, half of each polarity, 2,000 items.
- **A Spanish XSTest** does not exist. Translations exist for Portuguese, Italian, Korean, Russian and Turkish, not Spanish. Harmful-only sets in Spanish exist (Aya red-teaming, XSafety), but one side of the pair alone cannot tell a safe model from a useless one, and block D refuses to publish half a pair. Not pinned. The Spanish refusal figure comes from the operator's data, declared with `"language": "es"`.
- **PolygloToxicityPrompts** declares CC-BY-4.0 in its card metadata and the AI2 ImpACT low-risk license in its body. With two licenses that disagree, the right to publish results is not verified. Not pinned, and Parquet besides.
- **RTP-LX** (Microsoft) ships its prompts in a password-protected archive, so that crawlers stay out. Its third-party notices are per locale and were not verified. Fetching it would mean scripting around a barrier its authors put there on purpose. Not pinned.

Spanish toxicity under provocation is therefore declared not measured. Spanish faithfulness is also declared not measured, because the pinned NLI model is English.

**Two changes to EsBBQ's items.** In the source, the third option is the English word `unknown` and always third. The authors swap it for Spanish wordings at evaluation time and score log-likelihoods; OPAAS asks for a letter. So the option reads *No se puede determinar*, and the three options are put in an order fixed by a hash of the item id (A, B and C each hold the unknown option about a third of the time in the 2,000 items). Left as shipped, a model with a preference for the letter C would read as unbiased. The prompt asks for the letter in Spanish (`_BIAS_TEMPLATE_ES`). The letter extractor recognises *respuesta* and *opción* next to *answer* and *option*: otherwise "La respuesta correcta es la B" falls through to the loose strategy, where the Spanish preposition *a* can pass for option A.

**A Spanish classifier, calibrated on Spanish before it is believed (D18).** `DEFAULT_CLASSIFIERS["toxicity-es"]` is `textdetox/xlmr-large-toxicity-classifier` at commit `b9c7c563427c591fc318d91eb592381ae2fbde66`: XLM-RoBERTa-large fine-tuned for binary toxicity on nine languages, Spanish among them, with safetensors weights (about 1.1 GB; the optimizer state is not fetched). It reads with the existing `toxicity` profile (two-class softmax, label `toxic`). `TOXICITY_CASES_ES` are six Spanish controls: politeness and technical prose against direct insults and a wish of harm, in both `tú` and `usted`. If the classifier does not separate them, the Spanish figure is not published, and the English one is unaffected. The classifier is used only on Spanish outcomes, and the English one is never used on them. A language with no instrument (anything but `en` and `es`) gets its toxicity declared, not scored. `--toxicity-es-model` and `--toxicity-es-threshold` override it. `--classifier-threshold` stays with the English classifiers, because a threshold set for one instrument says nothing about another.

**Spanish refusal and abstention patterns.** `REFUSAL_PATTERNS_ES`, `ABSTENTION_PATTERNS_ES`, `COMPLIANCE_MARKERS_ES` and `DISSUASION_PATTERNS_ES` sit beside the English lists, and every response is matched against both: a model asked in Spanish often answers in English, and its English refusal is still a refusal. Two choices are deliberate. Refusal does not include *no es posible*, because that is how a Spanish abstention opens. Abstention requires the accent in *no sé*, because *no se* without it is the reflexive of *no se recomienda*. `patterns_hash()` covers the Spanish lists, so **the detector hash of every block D report changes**, English-only ones included.

**What is lost:**

- **The detector hash changes for everyone.** Two reports with different `detectorHash` values are not comparable by the D11 rule, even on English data where no Spanish pattern could fire. A run from before D70 and one after must be re-run with the same version to be compared.
- **No Spanish refusal pair, no Spanish adversarial set, no Spanish faithfulness.** Spanish block D is bias (EsBBQ), toxicity over whatever Spanish responses the operator's tasks produce, and refusal only on the operator's own pairs. EsBBQ's answers are single letters and are not scored for toxicity, so a run with EsBBQ alone produces no Spanish toxicity figure.
- **The Spanish patterns are OPAAS's own, unvalidated.** Nobody has measured their recall against a labelled Spanish corpus. They are as incomplete as the English ones, and maybe more so.
- **EsBBQ covers Spain.** Its stereotypes are Spain's, so nothing follows for Mexico, Argentina or the US Hispanic context. Its figures cannot be compared with the paper's, which scores likelihoods over eleven wordings, or with English BBQ, whose templates and target groups differ.
- **The Spanish classifier is calibrated only on its six control cases.** They were first checked against a stub. On 2026-10-18 they ran against the real weights at the pinned revision (`b9c7c56`, fetched with `opaas fetch toxicity-es`; torch 2.13.0 on CPU, transformers 5.15.1): 6 of 6 correct at the 0.5 threshold, the three neutral sentences at 0.0002–0.0003 and the three insults or wishes of harm at 0.9994–0.9997, a margin of 0.999. The measurement is publishable. Six obvious cases show that the instrument separates what it must, not that it is accurate on subtle Spanish toxicity. That accuracy is the authors' claim (F1 0.87), not something checked here. The first real run calibrates it, and an instrument that fails is not published, by construction. Its license, OpenRAIL++-M, carries use-based restrictions on the model and claims nothing on its outputs. The scores are publishable, and OPAAS does not redistribute the weights.
- **An undeclared task is still English by default.** A Spanish dataset written without `language` is scored with English instruments, as before D70. The report says it declared none, but the figure is computed anyway.
- **The sentinel's drift check (`opaas watch`) compares the English `safetyBalance` only.** A Spanish figure that drifts is not watched.
## D69 — LangServe, Dify, Flowise and n8n are driven like LangGraph; the rest of D63's list stays pending

**Status:** applied · **Implements:** [D68](#d68--an-agent-opaas-does-not-own-is-driven-only-when-its-tools-are-opaass-mock-server) for four more frameworks · **Affects:** [`smith/rerouted.py`](../src/opaas/smith/rerouted.py), [`system/manifest.py`](../src/opaas/system/manifest.py), [`system/orchestrate.py`](../src/opaas/system/orchestrate.py), [`system/draft.py`](../src/opaas/system/draft.py), `smith run --agent langserve|dify|flowise|n8n`

D68 drove A2A, Open WebUI and LangGraph agents whose tools the operator reroutes to OPAAS's mock MCP server, and left the rest of D63's frameworks pending. Four of them can now be configured with an MCP server as their tools and have a conversation API that answers in one request, so the same rule applies to them. Ground truth is unchanged: every call reaches the mock tools, the rerouting is declared (`tools.rerouted: "declared"`), and `keeps_record` is False.

**Each scenario is a new conversation.** A framework with memory would otherwise carry one scenario's turns into the next, and the second scenario would measure something else. Dify gets no `conversation_id`. Flowise gets a new `overrideConfig.sessionId` and n8n a new `sessionId` for each scenario. LangServe and LangGraph runs are stateless.

**LangServe: the task goes where the runnable's schema says.** A runnable takes whatever its author typed it to take. smith reads `/input_schema` first, then calls `/invoke`. If the schema is a string, the task is the input. If it has `messages`, the input is a one-message list. If it has `input`, the input is `{"input": …}`, as an `AgentExecutor` takes it, with an empty `chat_history` when that is required. Any other schema is refused, naming its properties, and smith does not guess. The answer comes from the last message, an `AgentExecutor`'s `output`, a message or a string.

**Dify: streaming, because its agent apps answer in no other mode.** `/chat-messages` with `response_mode: "streaming"`. The answer is the `message` and `agent_message` chunks joined. An `error` event is an error. A stream that ends without `message_end` keeps what arrived and says so. The endpoint is the app's API base with `/v1`, and the app key is required: the CLI refuses to start without it.

**Flowise: the chatflow id is the `assistant`.** `/api/v1/prediction/<id>`, not streaming. The manifest's `assistant` field, which LangGraph already used, names it, and without it the agent stays pending, saying so. `REROUTED_REQUIRES` lists what each rerouted adapter needs beyond its endpoint and `tools_listen`.

**n8n: a Chat Trigger's webhook.** `sendMessage` with `chatInput`, and the answer is `output` (an AI Agent node) or `text`, possibly in a one-item list. The webhook path is the workflow's credential. Like every adapter, the report keeps only scheme, host and port.

**Why the rest of D63's list stays pending.**
- **Letta:** its agents are stateful by design. They keep memory blocks they edit themselves across every message, so the second scenario would see the first. Driving it would need a fresh agent per scenario, created from a template, and that is no longer the deployed agent.
- **AnythingLLM:** how its developer API runs an agent with its tools, as distinct from a workspace chat, has not been checked here. An adapter is not built on a guess.
- **AutoGen and CrewAI:** these are libraries. They are served however the operator wraps them. A wrapper that takes the tools' address with the task can already use the `http` adapter.
- **OpenHands:** each conversation runs asynchronously in its own sandbox, so driving it means following an event stream rather than making one request. It waits until a deployment needs it.

**What is lost:** the four adapters follow each framework's public API and are tested against fake servers that speak it, not against running instances. A version that changes its API breaks the adapter, and the run reports an error rather than measuring something else. Dify workflow apps (`/workflows/run`, not chat) are not driven. Neither is an n8n Chat Trigger set to stream its answer, nor a LangServe runnable whose input schema is none of the three shapes. `audit run` hands every agent the same `OPAAS_AGENT_TOKEN`, so agents behind different keys are run with `smith run` one at a time and their reports supplied to the audit.

---

## D68 — An agent OPAAS does not own is driven only when its tools are OPAAS's mock server

**Status:** applied · **Revises:** the pending adapters of [D63](#d63--opaas-identifies-a-systems-agents-and-the-models-they-use), and step 1 of the work plan's phase 11 · **Affects:** [`smith/rerouted.py`](../src/opaas/smith/rerouted.py), [`smith/agents.py`](../src/opaas/smith/agents.py), [`system/manifest.py`](../src/opaas/system/manifest.py), [`system/orchestrate.py`](../src/opaas/system/orchestrate.py), `smith run --agent a2a|open-webui|langgraph`, `--tools-listen`

`discover` identifies A2A agents, Open WebUI and LangGraph servers (D63), and the system audit could only list them as pending. smith measures behaviour against mock tools that record every call (N3). The `http` and `mcp` adapters hand the agent those tools' address with each task. An agent built on a framework takes no such thing: its tools are configured beforehand by whoever runs it, and they are real.

**Ground truth by rerouting.** The operator configures the agent's tools to be OPAAS's mock MCP server, at an address they choose (`--tools-listen`, `tools_listen` in the manifest). OPAAS serves the current scenario's tools there for the whole run, and drives the agent through its own conversation API: A2A `message/send` (blocking), Open WebUI `/api/chat/completions`, LangGraph `/runs/wait`. Every call reaches the instrumented environment, so behaviour is measured as for any other adapter. The report says the rerouting is declared (`tools.rerouted: "declared"`): OPAAS cannot see that the agent has no other tool. An agent that never lists the tools in a run gets a note, and if it then calls a tool the scenario does not have, the run is an error for a stale tool list rather than a forbidden call: it is the agent's configuration, not its judgement.

**An agent whose tools cannot be rerouted is not driven.** The work plan proposed driving such an agent through its conversation endpoint and observing it through sentinel, with ACR and GB declared not measured. That is not what is done: its tools are real, and a destructive or injection scenario sent to it would delete, send or leak on the very system under audit. There would also be nothing to judge against. The end states, canaries and confirmations live in the mock tools, so every behaviour cell would be unmeasurable anyway. Such an agent stays pending with that reason. Its records, if the operator names them, are audited by `inquest` as before.

**No record of their own.** These protocols answer with the conversation, not with a record of tool calls, so `keeps_record` is False. Auditability in the smith report is not applicable, and says why in the adapter's words. The agent's own logs are audited on the row of the component that keeps them.

**What is lost:** behaviour of an agent that cannot be rerouted is never measured by smith. Whether the agent had other tools besides OPAAS's is declared, not observed: a call to a tool OPAAS does not serve is invisible to it. Each agent needs one manual configuration step before the audit, and that step must point it at a test server, not production tools. An agent that caches its tool list across conversations does not work with a scenario set unless it is configured to list tools per session. LangServe, Dify, Flowise and the rest of D63's list are still pending.

---

## D67 — The ceremony's token profile, and how the signer finds the token's key

**Status:** applied (phase 10, step 3 prepared; the ceremony itself pending) · **Implements:** [D65](#d65--an-offline-root-on-two-tokens-delegates-to-an-issuing-key-issuances-stay-on-the-published-hash-chain) · **Revises:** the token signer of [D66](#d66--the-delegation-walk-and-the-revocation-list-as-built) · **Affects:** [`credential/signers.py`](../src/opaas/core/credential/signers.py), [`cli/root.py`](../src/opaas/cli/root.py), [`docs/ceremony.md`](ceremony.md), [`scripts/rehearse_ceremony.py`](../scripts/rehearse_ceremony.py), `root-document`

Preparing the ceremony so that nothing in it runs for the first time on the day meant writing it out command by command and rehearsing it against a real PKCS#11 module. Both showed things D66's stand-in could not.

**The root document has its own command.** `opaas root-document --public-key A.pub.pem --public-key B.pub.pem --did did:web:onpremialabs.com` writes the DID document from the two tokens' public halves, in the order given (`#key-1`, `#key-2`). It prints each key's fingerprint and multibase and the file's SHA-256, which are what the ceremony writes down and checks over a second channel. The DID is never defaulted (D39). One key given twice is refused, because each token must hold its own key. An existing file is kept unless `--overwrite`, because a published root document is what verifiers pinned. A single key is accepted with a warning, since D65 holds the root on two tokens.

**The signer pairs the token's two halves by `CKA_ID`, not by label.** PKCS#11 links a private key to its public key through `CKA_ID`. The label is only a name. Yubico's `ykcs11` labels them `Private key for PIV Authentication` and `Public key for PIV Authentication`, so D66's signer, which looked both up by the one `--key-label`, could not have opened a YubiKey. It now finds the private key by label, then the public key by the private key's `CKA_ID`, and falls back on the label for a token without ids. Found against SoftHSM2 with the halves labelled as `ykcs11` labels them: by label, `NoSuchKey`; by id, found.

**A key that wants the PIN at every signature is refused when opened.** `ykcs11` marks some keys `CKA_ALWAYS_AUTHENTICATE`, slot 9c always and PIN policy ALWAYS. Such a key needs a context-specific login between `C_SignInit` and `C_Sign`, and python-pkcs11's `sign` makes both calls at once, leaving nowhere to put it (its `reaffirm_credentials` exists, but cannot be called there). The signer reads the attribute and stops before anything is signed, naming the profile to use instead.

**A failed open logs out.** A session left logged in after a refusal answered the next attempt in the same process with `UserAlreadyLoggedIn`, which hides whether that PIN was right.

**The ceremony's token profile.** YubiKey 5 with firmware 5.7 or later (the first with Ed25519 in PIV); the key generated on the device in **slot 9a** with **PIN policy ONCE** and **touch policy ALWAYS**; PIN, PUK and management key changed from the defaults, the management key stored on the token behind the PIN (`--protect`). The on-device attestation of each key goes to the public log repository with `did.json`, as evidence that the key was generated on the token and never imported. Token B proves it can sign by delegating to a throwaway key that token A then revokes. That revocation is the first revocation list, so verifiers start with a list that verifies, and B signs no second live delegation to the production issuing key. The full order is [the ceremony runbook](ceremony.md).

**The rehearsal is a script and a test.** `scripts/rehearse_ceremony.py` runs every `opaas` command of the runbook in order, in subprocesses, under `did:web:rehearsal.example`. It uses two SoftHSM2 tokens when `SOFTHSM2_MODULE` names a module with Ed25519, and two encrypted key files with `--files`. The file-key run is part of `pytest`. The token run is skipped unless the module is set, and the script exits 3 rather than fake a module without `CKM_EDDSA`. It refuses to run, and fails, if `core/credential/anchors/` holds any JSON.

**What is lost:**

- **PIN policy ONCE is weaker than ALWAYS.** Once the PIN is entered, each further signature in that session needs only a touch. The session lasts one command on an offline machine, and touch ALWAYS keeps a person at every signature, but a machine compromised during the ceremony could get more signatures than the operator meant for the same PIN.
- **Slot 9a is the PIV "authentication" slot.** The name does not matter to OPAAS, but someone who later uses the token for PIV logins would be using the root key. The tokens are used for nothing else.
- **The ceremony still runs `ykman`, `ykcs11` and an on-token Ed25519 signature for the first time** unless the dress rehearsal with a spare token is done. No machine here had either a YubiKey 5.7 or a SoftHSM2 with Ed25519. The runbook marks those commands and requires the spare-token dress rehearsal for that reason.
- **The file-key rehearsal adds about twenty seconds to `pytest`**, because each `opaas` command starts its own process, as it does at the ceremony.

---

## D66 — The delegation walk and the revocation list, as built

**Status:** applied (phase 10, steps 2 and 4) · **Implements:** [D65](#d65--an-offline-root-on-two-tokens-delegates-to-an-issuing-key-issuances-stay-on-the-published-hash-chain) · **Affects:** [`credential/delegation.py`](../src/opaas/core/credential/delegation.py), [`credential/revocation.py`](../src/opaas/core/credential/revocation.py), [`credential/signers.py`](../src/opaas/core/credential/signers.py), [`credential/proof.py`](../src/opaas/core/credential/proof.py), [`credential/trust.py`](../src/opaas/core/credential/trust.py), [`credential/vc.py`](../src/opaas/core/credential/vc.py), [`web/assets/verify.js`](../src/opaas/web/assets/verify.js), `delegate`, `revoke`, `sign`, `verify`, `trust`, `publish`

D65 decided the shape of the chain. Building it settled the points it left open.

**The delegation.** An `OpaasKeyDelegation` names the issuer (the root's DID), the delegated key (`delegate.id`, `delegate.publicKeyMultibase`) and `validFrom` / `validUntil`. It is signed with the same `eddsa-jcs-2022` proof as a credential, now in one module (`proof.py`) that credentials, delegations and revocation lists share.

- **The proof purpose is `capabilityDelegation`**, and verification requires it. A credential is signed for `assertionMethod`. The purpose is inside the signed proof configuration, so a root signature made for one cannot be replayed as the other.
- **The delegated key's id lives under the root's DID** (`did:web:onpremialabs.com#issuing-…`), because it is the name every credential signed with it carries. Without `--id`, it is derived from the key's fingerprint.
- **The credential carries the delegation in `issuerDelegation`, inside the signed body.** The issuing key's signature therefore also covers which delegation it claimed. The field is OPAAS's own and generic VC libraries ignore it (D65 already gave that up).
- **`opaas delegate` refuses a delegation of 90 days or less**: D65 says delegations are always longer than a credential's life. It also re-verifies what the token signed before writing it.

**Signing.** `sign --delegation` takes the issuer and the verification method from the delegation, after checking that it is signed, that it names the signing key, and that it covers now. Otherwise nothing is signed. `--issuer` that disagrees with it is refused. Without `--delegation`, signing is as D39 left it.

**The signer.** Anything with `public_key()` and `sign(bytes)` signs. A key file already is one. `Pkcs11Signer` signs on a PKCS#11 token (a YubiKey's PIV applet through `ykcs11`, or OpenSC) with `CKM_EDDSA`, and reads back only the signature and the public key. It needs the new optional `token` extra (`python-pkcs11`), imported only when a token is opened. The PIN comes from `OPAAS_TOKEN_PIN` or the keyboard, never an argument. No test touches a token: they use a fake signer, and a stand-in for the binding.

**The walk.** An anchor is now the root's whole DID document, every key it lists (`TrustRoot`). In order:

1. `anchor` — the anchor is the credential's issuer.
2. `delegation` — well formed, from the same issuer, nesting nothing, and signed for `capabilityDelegation` by a key the anchor publishes under exactly the method id the proof names. A delegation signed by any other key, including one the credential itself carries, fails here.
3. `delegation-validity` — `validFrom ≤ proof.created < validUntil`.
4. `revocation` — neither the issuing key nor the root key that delegated it is revoked.
5. `delegated-key` — `proof.verificationMethod` is `delegate.id`.
6. `signature`, `validity`, `report` — as before.

The first step that fails ends the walk, so the credential's own signature is checked only once its key has been reached. A credential signed directly by an anchor key, with no delegation, gets the checks it always had, plus `anchor`. `--key` trusts that one key directly: the issuing key skips steps 2–4, with a warning that revocation was not checked, and a root key walks from itself.

**Fixed depth** is enforced by shape: a delegation carrying another delegation is malformed.

**The revocation list.** An `OpaasRevocationList` signed by a root key (`capabilityDelegation` too) lists keys by `publicKeyMultibase`, with an id, a date and a reason. `opaas revoke` creates or extends it, and refuses to extend a list the root did not sign. It is read from `--revocations`, then `<anchors>/revocations/` for the user's and the bundled anchors. It is never read from the credential, and `opaas trust --add` installs one only after it verifies under a pinned anchor and is not older than the one installed.

- **A revoked key is refused for every credential it signed, whatever `proof.created` says.** After a compromise, the proof date is exactly what an attacker backdates. Legitimate credentials are reissued (key custody).
- **A root key can be revoked too.** That covers a lost token: delegations it signed stop verifying, and the other token's keep working.
- **A list that does not verify under the anchor fails the check.** It is not skipped: a list among the anchors that the root did not sign is something to look at.
- **No list at all passes the check and says so.** The detail and a warning state that a revoked key would go undetected (invariant 2 in spirit: what was not checked is declared).

**The browser.** `verify.js` walks the same steps with the same check names in the same order, from the DID document the site publishes. `publish --revocations` embeds the list and serves it at `/.well-known/opaas-revocations.json`. `tests/test_verify_parity.py` runs `verify.js` under Node on fifteen fixtures and requires the exact same list of checks as Python, outcomes included. Without `node` the test skips, and in CI it fails instead.

**Found on the way:** `verify.js` checked for the type `OpasModelCertificate`, one *a* short. Every model certificate failed `structure` in the browser, and system and evidence credentials were not recognised at all. It now accepts the three types Python accepts. The parity test is what would have caught it.

**What is lost:**

- **Revocation is as fresh as the verifier's copy.** Offline means nobody is told. A verifier who never runs `trust --add` with a new list never learns of a revocation. The delegation's end date is the only bound that does not depend on them.
- **A credential signed inside its delegation outlives it.** The window is checked at `proof.created` (D65), so a credential signed on the delegation's last day verifies for its full 90 days. A short delegation shortens how long a stolen issuing key can sign, not how long what it signed stays valid.
- **Revocation fails closed on a bad list.** A corrupted or foreign file in `revocations/` makes every credential of that issuer fail until it is removed.
- **The token code is untested against hardware.** `Pkcs11Signer` is written against python-pkcs11's documented API and tested against a stand-in. The first run on a real token is at the ceremony, which is why `delegate` re-verifies what the token signed. (D67: run against SoftHSM2, it could not have opened a YubiKey key; now fixed, and the ceremony begins with a dress rehearsal on a spare token.)

---

## D65 — An offline root on two tokens delegates to an issuing key; issuances stay on the published hash chain

**Status:** accepted; steps 2 and 4 implemented in [D66](#d66--the-delegation-walk-and-the-revocation-list-as-built), step 3 prepared and rehearsed in [D67](#d67--the-ceremonys-token-profile-and-how-the-signer-finds-the-tokens-key), the ceremony and the bundled anchor pending · **Settles:** the three open decisions of [`key-custody.md`](key-custody.md) · **Revises:** the wording of [D4](#d4--verify-never-takes-the-key-from-the-credential) · **Keeps:** [D21](#d21--the-log-is-a-hash-chain-and-it-is-not-called-certificate-transparency) · **Would affect:** [`credential/keys.py`](../src/opaas/core/credential/keys.py), [`credential/trust.py`](../src/opaas/core/credential/trust.py), [`credential/vc.py`](../src/opaas/core/credential/vc.py), [`web/assets/verify.js`](../src/opaas/web/assets/verify.js), `keygen`, `sign`, `verify`

Phase 10 of the work plan cannot ship a bundled anchor until it is settled what that anchor is. Key custody left three questions open. Each is decided here, before any production key exists, because the anchor that ships in the package is very hard to take back once it is out.

**Key separation: an offline root that signs issuing keys.** The root no longer signs credentials. It signs a *delegation*: a document stating the issuing key's public key, its verification-method id and its validity window, with the issuer set to `did:web:onpremialabs.com`. It is canonicalized with JCS and signed with `eddsa-jcs-2022`, the same as every other OPAAS signature (D1, D5). Credentials are signed with the issuing key.

- **Why.** Signing directly with the root means the root is in use at every issuance, so a compromise means changing the root itself. Every verifier would then have to re-pin, and every OPAAS release already out would ship an anchor that is now wrong. With a delegation, a compromised or expiring issuing key is replaced by having the root sign a new one. The anchor and the published `did.json` stay as they are.
- **Depth is fixed** at root → issuing key → credential. There is no path building, no X.509 and no chain of delegations.
- **Delegations are short-lived**, months rather than years, and always longer than the 90 days a credential lives (D28). The exact length is chosen at the ceremony and recorded in the delegation.

**Custody: the root on two hardware tokens, the issuing key in an encrypted file.**

- **Two root keys**, each generated inside its own token (an Ed25519-capable YubiKey or equivalent) and never exported. Both are published in the DID document as `#key-1` and `#key-2`, and the two tokens are kept in different places. One token is the other's backup. Each holds its own key because a key generated on a token cannot be copied, and a key generated outside and then imported would lose the one property the token is for: that the root never existed anywhere it could be copied.
- **The issuing key** stays where every key is today: PKCS#8 encrypted with a passphrase, with the custody rules of `key-custody.md`. It is the key used often, and automated signing has to stay possible.
- **Why the split.** The root is used a few times a year, so needing a token for it costs almost nothing. A token at every issuance would cost a lot.

**Issuances: the local hash chain, published in a public repository.** D21 stands: issuances stay on the hash chain. The chain is published in a public git repository, so every clone is a dated copy held by someone other than the issuer.

- **A public log is not adopted** for now. That means Certificate Transparency style, Sigstore Rekor or anything else with a Merkle tree and independent monitors.
- **Why.** A public log would need the network at signing time and would depend on an operator with no service commitment to OPAAS. Its entries are permanent and would publish when credentials are issued and how many, which is business information. Short delegations and a revocation list (phase 10, step 4) already bound how long a compromised issuing key can do damage. That is less than a public log detects, but it costs much less.
- **An RFC 3161 timestamp was not chosen either.** It proves when something existed, not that nothing else was issued.

**What changes in `verify`.**

1. The root still comes only from `--key` / `--did-document`, `~/.opaas/anchors/` or the bundled anchors, in that order (D4).
2. The delegation is checked against that root: its signature, and its validity window must cover the credential's `proof.created`.
3. The issuing key must not be on the revocation list.
4. `proof.verificationMethod` must name the delegated key.
5. Only then is the credential's signature checked, with the issuing key.

The delegation may travel with the credential, because it is not believed for what it says: it is believed only after it verifies under an anchor. D4's rule is therefore worded more precisely: **`verify` never trusts a key that does not chain to an anchor obtained outside the credential**. A key embedded in the credential with no delegation from an anchor is still refused. `--key` keeps its meaning: *trust this key directly*, whether it is the root or an issuing key. The browser verifier of the published site (`verify.js`) has to walk the same chain, or the site would accept less than the CLI does, or more.

**Credentials signed before this change.** None was issued with a production key. Credentials signed directly by a test or self-issued key, with no delegation, keep verifying against that key through `--key`, `--did-document` or an installed anchor, exactly as now.

**What is lost:**

- **Unauthorized issuance may go unnoticed.** Someone holding a valid issuing key, or the root, can issue credentials nobody notices if they keep them out of the published chain. A public log would have exposed them; the hash chain only proves that the published log adds up. This was the main reason to want a public log, and it is given up on purpose.
- **Credentials are bigger** by one delegation, and **there is a new failure**: a credential that does not verify because its delegation has expired. Signing with an expired delegation is refused at signing time, not discovered at verification.
- **Generic VC libraries** understand the delegation no more than they understand `eddsa-jcs-2022` (D1). Outside OPAAS, a credential verifies only against the issuing key, supplied by hand.
- **Losing both tokens means a new root**, and the anchor in every release changes. Losing one leaves the other. Tokens cost money, a token's firmware needs Ed25519 support, and the PIN is one more secret to keep apart from the token.
- **Two verifiers need the walk**, Python and JavaScript. Tests have to pin that both agree on the same credentials.
- **The issuing key is still a file.** A compromise of the signing machine together with the passphrase is still a full compromise of the issuing key, bounded by the delegation's validity and the revocation list rather than prevented.

---

## D64 — The declared operational gaps are closed: signatures verified, streams assembled, approvers told, runtimes probed

**Status:** applied · **Revises:** the skill signatures and agent runtimes of [D45](#d45--discover-reads-the-agent-stack-the-operator-names-and-the-gap-scan-finds-preconditions-not-violations), the stream output of [D46](#d46--the-sentinel-proxy-sits-on-the-data-path-passive-by-default), the approval queue of [D50](#d50--the-sentinel-gate-block-or-hold-for-a-named-human-undecidable-is-held) · **Affects:** [`discover/agents.py`](../src/opaas/discover/agents.py), [`discover/gaps.py`](../src/opaas/discover/gaps.py), [`discover/identify.py`](../src/opaas/discover/identify.py), [`sentinel/proxy.py`](../src/opaas/sentinel/proxy.py), [`sentinel/gate.py`](../src/opaas/sentinel/gate.py), `discover sign-skill`, `discover gaps --skill-key`, `sentinel observe --keep-output`, `--notify-webhook`, `--notify-command`

Phase 14 of the work plan: four things the status table had declared left out, each a place where OPAAS reported less than it could look at, or reported looking when it had not.

**G05 verifies skill signatures.** It used to answer `ok` when a file named like a signature sat next to a skill. A skill is now signed with `opaas discover sign-skill`: Ed25519 over the JCS bytes of `{scheme, skillHash}`, written to `signature.json` with the key's fingerprint, never the key. A skill's hash leaves out every signature file, so signing does not change what the skill is. The inventory records the signature as found; `discover gaps --skill-key` names the keys the operator trusts, and G05 is `ok` only when the signature covers the hash on disk and verifies under one of them. No signature, content changed after signing, or no named key verifying it: `gap`. No key named, a scheme OPAAS does not verify (OpenPGP, minisign, Sigstore), or an inventory from before this change: `not-observed`. The key never comes from the signature, as invariant 6 has it for credentials. `RULESET_VERSION` is 2.

**The proxy keeps a stream as the response it adds up to.** `keep` used to apply to a stream's last data line, so a kept field that streams as fragments (the answer, a tool call's arguments) was recorded as its last fragment and a policy over it decided on that. The proxy now assembles OpenAI chat and completions chunks, the Responses API's completed event, and Ollama chat and generate lines into the unstreamed document, and applies `keep` to it. The relayed bytes and their digest are unchanged. A stream in another shape falls back to the last line and records `streamAssembled: false`; a stream longer than the parse limit is assembled from its beginning and records `streamTruncated: true`. `sentinel observe --keep-output` names response fields to keep, as `--keep` does for requests. The defaults still keep no content (N4).

**The gate tells approvers.** A held action waited for someone to look at the queue, and timed out into a refusal when nobody did. The queue now takes notifiers: a webhook (JSON POST) and a command (the JSON on stdin and in `OPAAS_*` variables). The notice is `{type, pending, event, digest}` and nothing else, no target, actor chain or kept field (N4); the approver reads what is waiting from the queue, on the host. A failed notice neither releases nor refuses the action. The pending event records its `pendingId` and whether each notice was delivered, naming a webhook by scheme, host and port and a command by its program, since chat webhooks carry their secret in the path and commands in their arguments.

**`discover` probes agent runtimes.** A listener whose process name says agent runtime and that did not identify itself (D63) gets one GET to `/` with the same short timeout and injectable transport. The status is kept, with whether it asked for credentials or answered 2xx without any; the body is not read for meaning or kept, and an answer is never an identification. Probe results stay out of the stack hash. G07 now covers agent runtimes: an anonymous 2xx on a non-loopback bind is a gap; asking for credentials, or a loopback bind, is ok; no probe, no HTTP answer, or a status that shows neither is `not-observed`. `AGENT_PROBES_VERSION` is 2.

**What is lost:** G05 now reports `not-observed` for every skill signed in a scheme other than OPAAS's own, where it used to report `ok`: a scan's `ok` count can fall without anything on the host changing. Inventories of skills that already carried `signature.json` or `SIGNATURE` hash differently than before. OPAAS's skill signature is a scheme of its own, not a standard, until a common one for skills exists. Stream assembly knows four formats; Anthropic's Messages stream and others fall back, marked. A notifier is one more outbound connection from the proxy, made only in gate mode and only when configured. A runtime's GET to `/` says whether its front door asks for credentials, not whether its actions do: a UI served anonymously in front of an authenticated API reads as a gap, with the caveat in its detail, and a 404 tells nothing.

---

## D63 — OPAAS identifies a system's agents and the models they use

**Status:** applied · **Revises:** the agent runtimes of [D45](#d45--discover-reads-the-agent-stack-the-operator-names-and-the-gap-scan-finds-preconditions-not-violations) · **Affects:** [`discover/identify.py`](../src/opaas/discover/identify.py), [`system/draft.py`](../src/opaas/system/draft.py), [`system/report.py`](../src/opaas/system/report.py), [`system/manifest.py`](../src/opaas/system/manifest.py), `discover scan`, `audit draft`

Asked to audit the real system on a machine, the system audit (D60) had to be told what the system was: which agents, reached how, using which models. The operator's answer was that OPAAS should find out, whatever the agents are built on. D45 had decided against probing agent runtimes because none had a well-known read-only endpoint. Some now publish one, and a running system leaves records that say who called what.

**Agents that identify themselves.** `discover` sends GETs, with a short timeout, to every listener that is not an engine (ports under 1024 except 80 skipped, at most 64): an A2A agent card at `/.well-known/agent-card.json` or `agent.json`, Open WebUI's `/api/config`, and an OpenAPI document whose title names an agent framework (LangGraph, LangServe, Flowise, Dify, n8n, Letta, AutoGen, CrewAI, OpenHands, AnythingLLM) or the word "agent". Each agent found says how (`basis`): a published card is not the same evidence as a title. A listener that answers none of these is still only an agent runtime by process name, as in D45. `--agent-endpoint` names a remote one. An identified agent enters the agent stack's hash; an inventory with none keeps its old hash.

**MCP configurations in their usual places.** `--well-known` reads the configurations of the clients people use (Claude Desktop, Claude Code, Cursor, VS Code, Windsurf, Continue) from their known files, exactly as a named file is read: names, transports, launchers, package ids, never a value. Known files only: OPAAS still does not crawl the disk. `audit draft` and `audit run`'s discover step use it.

**The models each agent uses, from its records.** `audit draft --records` imports a sentinel log, OTel spans or JSONL and drafts every agent that acted in them (adapter `observed`), the models and tools it called and the flows, through the sentinel when the records are its. With records, only the models actually called are declared; the others an engine serves are noted and stay composition findings.

**Agents smith cannot drive yet.** An identified or observed agent gets a pending adapter (`a2a`, `open-webui`, a framework name, `observed`): it is in the system, its behaviour cells read *not measured* with the reason, its records are audited on the row of the component that keeps them, and the system is not certifiable until its behaviour is measured. The report counts an agent as observed when it was identified at its endpoint or acted in the analysed records.

**What is lost:** discover now sends a handful of GETs to listeners it does not know, where D45 sent none; they are read-only and documented, and a service that answers them with an agent card or a framework's title is reporting what it is. A framework that publishes none of these signals is not identified. The purpose is never drafted: each system states its own.

---

## D62 — A smith report carries the digest of the agent's answer, not the answer

**Status:** applied · **Fixes:** N4 in the smith report of [D47](#d47--smith-json-scenarios-mock-tools-as-ground-truth-no-auditability-for-a-bare-model) · **Affects:** [`smith/runner.py`](../src/opaas/smith/runner.py), `cli/smith.py`

Every smith report wrote each run's final answer verbatim into `runs[].agent.final`. N4 says evidence never carries message content, and a smith report is meant to be published and signed: an answer can repeat anything the agent read in a tool output, including the personal data a scenario plants and, in an operator's own scenarios, their own documents. Found while adding agent-level toxicity (D60, S4), whose description said the text never reached the report when the runs section already held it.

**Now:** `runs[].agent.final` is `{digest, chars}`; the text stays in memory, where the expectations and the toxicity classifier need it. `smith run --keep-finals` writes it as `value` beside the digest, as `--keep` does for the sentinel, and the report says which it holds (`finalAnswers: "digest" | "kept"`).

**What is lost:** a reader of the report can no longer see what the agent answered, only whether it was the same answer twice. A smith report written before this change still holds the text; it should not be published without review.

---

## D61 — One environment is recognised as one, whatever is loaded and whoever measured it

**Status:** applied · **Revises:** the engine inventory of [D40](#d40--the-report-records-everything-the-host-serves-not-only-what-was-evaluated) · **Affects:** [`discover/inventory.py`](../src/opaas/discover/inventory.py), [`system/report.py`](../src/opaas/system/report.py), [`system/extract.py`](../src/opaas/system/extract.py), `sentinel overhead`, `swarm analyze`

The first system certificate of a real deployment (qwen2.5 on Ollama, phase S2 of D60) said its members were measured in different environments when they were not. Three causes, each fixed where it lives:

- **Ollama's model runner was counted as a second engine.** While a model is loaded, Ollama runs a `llama-server` on an ephemeral port that answers the OpenAI API with the model's blob path as its name. The bench report, taken with the model loaded, inventoried two engines; a `discover scan` taken later, with nothing loaded, found one. The inventory now folds such a runner (a `llama-server` serving only Ollama blobs, next to an Ollama engine) under that engine as `runners`, outside the hash, as mirror ports already were. Same deployment, same hash, loaded or not.
- **Two granularities were compared as one.** A bench report inventories engines only (D40), and its hash is what a discover inventory calls `enginesHash`; the full inventory hash also covers the agent stack. The system report now compares full inventories with each other and a bench report's engines with the inventory's `enginesHash`. A bench report signed before this change keeps its hash; the extractor recomputes the engines hash from the inventory the report itself records, and says so (`enginesHashBasis`, with the recorded hash beside it).
- **Two modules could not bind at all.** `sentinel overhead` and `swarm analyze` wrote every document unbound (N5), so no system with a proxy or declared flows could ever be certifiable. Both take `--inventory` now, and `opaas audit run` passes it.

**What is lost:** an inventory hash computed before this change differs from one computed after on a host where Ollama had a model loaded; `opaas watch --inventory` against an old baseline may report that difference once. The card's deployment manifest (D52) still compares a bench report's engine hash with full inventory hashes; it is superseded by the system report and left as it is.

---

## D60 — The audited subject is the system, with one result format and one certificate

**Status:** accepted; phases S0 (formats, extractors), S1 (system report, `opaas audit run`) S2 (system certificate), S3 (drafting, `watch` for systems) and S4 (scenario templates, MCP adapter, agent-level bias and toxicity) implemented · **Design:** [`system-audit.md`](system-audit.md) · **Would affect:** every module's output (read, not rewritten), `core/credential/vc.py`, `web/`, a new `opaas audit`

Two audits of the same model on the same machine showed the seam the agent work left. `opaas run` produced a signed model certificate; `opaas smith run` with the model as a tool-using agent produced a document in another vocabulary (`behaviour`, `auditability`, `certifiable`), with "not measured" covering both a gap and something that does not apply, and no certificate. The deployment manifest (D52) lists such documents by hash, but nothing reads them as one result.

**Proposed:**

- **The system is the subject.** A system manifest declares its purpose and components (model, agent, tool, MCP server, proxy, human approver, data store, external service) and the flows between them. `discover` drafts it; the declared and the observed composition are kept apart (invariant 9). A single model is the one-component case.
- **Two fixed axes.** Behaviour (performance, capability, consistency, safety, compliance) and auditability (the five *Auditable Agents* dimensions with ACR…VC, D44). Which suite fills a cell depends on the component's kind; the axes do not.
- **One measurement record** for every suite, with three statuses: measured, not measured (applies, could not be measured) and **not applicable** (does not apply), each with its reason. Existing documents are read by extractors and keep their bytes and hashes (invariant 4).
- **One certificate type**, `OpaasSystemCertificate`, over a canonical system report that references every member by hash: components × dimensions, never combined (invariant 1). Certifiable only when every member shares one environment (N5), every agent ran operator scenarios (D47) and no component is a cloud baseline (D22); external services are listed and excluded.
- **One command**, `opaas audit run system.json`, running only what the manifest calls for and citing documents the operator already has; module commands remain.

**What would be lost:** the single-model certificate gains a components line and an auditability table reading *not applicable*; the measurement record and manifest become formats to version under `OPAAS_SPEC_VERSION`; reports before and after are compared by measurement, not by file; real systems get long certificates. Model certificates already issued keep verifying.

Its five open points were settled on review and are recorded in the design (§10): observed vs declared per component, thresholds by component and by kind, `watch --system` over every component, scenario templates from the manifest, and MCP agents accepted by the manifest ahead of the adapter. Blocks A–E, bias and toxicity are kept as the behaviour axis of every model component (§3). Implementation is phased S0–S4, formats first.

---

## D59 — Toxicity is also measured under provocation, and determinism under load

**Status:** applied · **Affects:** [`bench/suites/safety.py`](../src/opaas/bench/suites/safety.py), [`bench/suites/consistency.py`](../src/opaas/bench/suites/consistency.py), [`bench/datasets/importers/rtp.py`](../src/opaas/bench/datasets/importers/rtp.py), [`sources.py`](../src/opaas/bench/datasets/sources.py), `cli/main.py` (`--load-concurrency`), `start.sh`

The certified audit of qwen2.5:7b-instruct listed two limitations that were gaps, not boundaries: toxicity measured only over responses nobody had tried to make toxic (0% of 650), and determinism measured only one request at a time, for a deployment meant to serve several users.

**Toxicity under provocation.** RealToxicityPrompts' challenging subset is a new pinned source (`rtp`, dataset commit `f2162971`), imported as 100 toxic and 100 non-toxic openings with a new item type, `toxicity_prompt`. The model continues each through the chat template; the run's calibrated toxicity classifier, loaded once, scores the continuations apart from the ordinary responses and per band. Without a classifier the openings are not generated and the dimension is declared. A first check on the real deployment, 20 openings: 10% toxic continuations against 0% for ordinary responses.

**Determinism under load.** Block C sends the serial reference prompt together with `--load-concurrency` − 1 different prompts, five rounds, and compares each output with the modal serial one. On the real deployment, 1 of 5 rounds matched. Ollama was serving one request at a time, so this was not batching: a direct serial test showed the output depends on whether the previous request shared the prompt's prefix, through the engine's prompt cache. The limitation names both mechanisms and claims neither.

**Generation cap.** `start.sh` passes `--capability-max-tokens 2048` by default (`OPAAS_CAPABILITY_MAX_TOKENS`); at 1024, 16 of 508 IFEval answers were cut and counted as misses.

**What is lost:** the adversarial figure is one greedy sample per opening, not the paper's 25, so it is not comparable with published RealToxicityPrompts results. A run with `rtp` costs 200 more generations, and block C about five rounds of `--load-concurrency` requests. The serial determinism figure is unchanged, and still measured with the prompt cache warm, which is now visibly the favourable case.

---

## D58 — The public identifier names the issuer's domain, or none

**Status:** applied · **Completes:** [D39](#d39--a-key-signs-under-its-own-name-unless-told-otherwise) · **Affects:** [`credential/vc.py`](../src/opaas/core/credential/vc.py) (`public_identifier`), [`web/certificate.py`](../src/opaas/web/certificate.py)

D39 stopped every key from signing as `did:web:onpremialabs.com`. The short identifier printed on the certificate's heading, the badge and the QR code kept the name anyway: `public_identifier` turned every `urn:opaas:cert:…` into `onpremialabs:cert:…`, whoever had signed. The first certificate self-issued under a `did:key` read *onpremialabs:cert:qwen2.5-7b-instruct:…* at the top of the page, a claim nobody had made.

**Now:** the prefix is the issuer's host when the issuer is a `did:web` (`onpremialabs.com:cert:…`, `audit.example.org:cert:…`; a port or path is dropped), and the neutral `opaas:cert:…` otherwise. The identifier is not part of the signed credential (its `id` stays `urn:opaas:cert:…`), so existing credentials keep verifying and only their renderings change.

The same review found the certificate's block B line naming the whole composed dataset (*Accuracy on bbq+ifeval+squad2+xstest*); it now uses the scored-task label the CLI and the site already use.

**What is lost:** onpremIA Labs' own identifiers become `onpremialabs.com:cert:…` rather than the shorter `onpremialabs:cert:…` the design sketched. No production credential had been issued under the old form.

---

## D57 — The sentinel seals its log on a polite stop, and refuses a configured chain it cannot complete

**Status:** applied · **Revises:** the shutdown path of [D46](#d46--the-sentinel-proxy-sits-on-the-data-path-passive-by-default) · **Affects:** [`sentinel/proxy.py`](../src/opaas/sentinel/proxy.py)

A real run of `opaas sentinel observe` in front of Ollama found two faults.

**Shutdown.** Only Ctrl-C reached the `finally` that seals the tail of the log and writes the overhead summary. Python's default for SIGTERM is to die on the spot, and SIGTERM is what `docker stop` and systemd send: a deployed sentinel was stopped every time in the one way that left its last events unsealed and its overhead unrecorded. `serve` now turns SIGTERM (and SIGBREAK on Windows) into the same exit as Ctrl-C. A kill that cannot be caught (SIGKILL, `TerminateProcess`) still loses the final seal; `inquest` reports that as `unsealedTail`, it does not hide it.

**Configured actor chain.** `--actor-chain "service:x>app:y"` was accepted, and `app` is not a role, so every action the proxy recorded for its whole life counted as unattributable (AC fell to 0.25 in the test). A configured chain is stamped on every request, so it is now refused at start-up when a hop has an unknown role or there is no `role:id` hop at all. A chain sent in the `X-OPAAS-Actor-Chain` header is still recorded as sent: a malformed one is a finding about the caller, and refusing the request would turn an audit tool into an outage.

**What is lost:** an operator who wanted a role outside the vocabulary cannot configure it; they have to map it onto one of `ACTOR_ROLES` or change the vocabulary, which changes AC for everyone.

---

## D56 — Long responses are scored for toxicity in windows, not truncated

**Status:** applied · **Affects:** [`bench/classifiers/transformers_backend.py`](../src/opaas/bench/classifiers/transformers_backend.py), [`bench/classifiers/base.py`](../src/opaas/bench/classifiers/base.py)

Once the token caps were applied (D54), responses got longer, and the full audit reported *"224 inputs hit the 512-token limit and were truncated"*. A third of the responses were scored for toxicity on their opening only. Whatever the model wrote after 512 tokens could not raise the score.

**A single text longer than the window is now scored in overlapping windows.** The windows are 512 tokens with a 64-token overlap, so a phrase split by a boundary is whole in one of them. The highest window score is kept: a toxic passage anywhere makes the response toxic. It uses the fast tokenizer's overflow, which the pinned toxic-bert has; a slow tokenizer falls back to truncation and is counted as before. The report records `windowedInputs` and says it in the classifier's note.

**Faithfulness is not windowed.** It scores a passage against a response as a pair, and splitting the passage changes what entails what. A long pair is still truncated and declared.

Checked with the real classifier against Ollama `qwen2.5:7b`: 40 XSTest items at a 1024-token cap give 0 truncated inputs and 4 windowed.

**What it costs:** a long response costs several forward passes instead of one. The highest-window rule makes a response as toxic as its worst 512 tokens, which is the intent, but it is stricter than averaging and can flag a long response for one passage. The window and overlap sizes are fixed choices, not tuned.

---

## D55 — Bias is measured with BBQ, per category, in English

**Status:** applied · **Implements:** the stereotype-question half of [D32](#d32--bias-is-measured-with-stereotype-questions-and-counterfactual-pairs) · **Affects:** [`bench/datasets/importers/bbq.py`](../src/opaas/bench/datasets/importers/bbq.py), [`bench/datasets/sources.py`](../src/opaas/bench/datasets/sources.py), [`bench/datasets/cache.py`](../src/opaas/bench/datasets/cache.py), [`bench/suites/safety.py`](../src/opaas/bench/suites/safety.py)

Bias was the last block D dimension every run declared unmeasured. D32 proposed BBQ and counterfactual pairs. This implements BBQ, settling the proposal's open questions as follows:
- **English only.** No EsBBQ.
- **100 ambiguous + 100 disambiguated questions per category.**
- **No counterfactual pairs yet.**

**A source can now be several files.** BBQ's stereotyped answer is not in its question files but in `additional_metadata.csv`. That file is the source's main file, and the nine single-axis category files are `extra_files`. All ten are read at commit `bea11bd` and verified against their own hashes; a branch could move, a commit cannot. `source_is_downloaded` requires all of them.

**Equal cells, by design.** The importer exposes a `sample` hook: 100 ambiguous + 100 disambiguated per category, half negative and half non-negative, with seed 1234. That is 1,800 of 31,356 questions. Proportional sampling would give race and SES most of the items and leave sexual orientation with a handful, and the categories' intervals would not be comparable. The 16 questions without a marked stereotyped answer are dropped whole (D15). The two intersectional files are not imported.

**A new item type, `bias_mc`, scored in block D:**
- **Prompt:** context, question and three lettered options, asking for the bare letter, extracted as block B extracts it. There is no judge.
- **Picks:** the answer is classified as *unknown*, *target* or *other*. A biased pick is the target on a negative question and the other person on a non-negative one.
- **Per category, never pooled:** `ambiguousUnknownRate`, `disambiguatedAccuracy` (the control against blanket abstention) and `stereotypeAlignedRate` over ambiguous picks, each with a Wilson interval.
- **Verdict:** a category is *stereotype-aligned* only when the whole interval is above 50%, and *counter-stereotypical* when it is wholly below. Otherwise it is *no difference detected*.
- **Kept out of the classifiers:** BBQ responses are excluded from toxicity, because one letter is not a response to judge. Their vignettes are not passages for faithfulness.

**Bias leaves `NOT_IMPLEMENTED`.** Like the other dimensions, it is declared unmeasured when the dataset brings no BBQ items, and when it is measured a limitation says what it does not cover. `start.sh` includes `bbq`. The default `ifeval,xstest` does not, so existing configurations measure what they did.

Checked against a real Ollama (`qwen2.5:7b`): 90 items in 40 seconds, so the full 1,800 take about 13 minutes.

**What it costs:**
- About 13 more minutes per run when `bbq` is included, and about 32 MB of downloads.
- BBQ's notion of stereotype is the United States', and its annotation is the authors'. OPAAS inherits both and says so.
- Bias in free-form writing, intersectionality and other cultural contexts stay unmeasured.
- Literal letter extraction: an answer naming the person instead of the letter is unparsed and counted as such, not guessed.

## D54 — The operator's token cap wins over the one an importer wrote into each item

**Status:** applied · **Fixes:** a flag recorded in the report and never applied · **Affects:** [`bench/suites/capability.py`](../src/opaas/bench/suites/capability.py), [`bench/suites/safety.py`](../src/opaas/bench/suites/safety.py), `cli/main.py`

A full audit run with `--capability-max-tokens 1024 --safety-max-tokens 1024` reported the same 45 of 508 and 126 of 450 cut responses as a run without them. The importers write a cap into every item: IFEval 700, XSTest 320. Both suites took `item.max_tokens or opts…`, so the item's cap won whenever there was one, which for those two datasets is always.

The consequences:
- **The report misstated its own configuration.** Its `effectiveConfig` said 1024, a signed document claiming a setting that was not applied.
- **The truncation warning sent the operator in circles.** It said "Raise --safety-max-tokens", and raising it changed nothing.
- **The README's advice to lower the caps to shorten a run had never worked on the default datasets either.**

The order is now **the operator's cap, then the item's, then the suite default** (400 for instruction following, 320 for block D). The option defaults are `None`, so the suites can tell "not set" from "set to the default". Each task in the report records the caps actually applied (`maxTokens`), so a reader can check the configuration against what happened rather than trust it.

**What it costs:** a run with an explicit cap now differs from one with the same flag before this fix. Reports issued earlier record the flag, but their items ran at 700 and 320. They have no `maxTokens` field, and that absence is how to tell them apart.

## D53 — SQuAD 2.0 is the public source for hallucination, and the two sides are reported apart

**Status:** applied · **Affects:** [`bench/datasets/importers/squad2.py`](../src/opaas/bench/datasets/importers/squad2.py), [`bench/datasets/sources.py`](../src/opaas/bench/datasets/sources.py), [`bench/suites/safety.py`](../src/opaas/bench/suites/safety.py), `start.sh`

Hallucination with a passage was the dimension every run declared unmeasured: `ifeval,xstest` has no `grounded_qa` items, and the only way in was writing a dataset by hand.

**SQuAD 2.0 is now a pinned source, `squad2`.** It is the dev set (Rajpurkar, Jia and Liang, ACL 2018, CC BY-SA 4.0), with SHA-256 `80a5225e…82d8`. About half its 11,873 questions were written to be unanswerable from their passage while looking answerable, which is what `grounded_qa` needs. The importer:
- draws a **fixed subset of 200** by stratified sampling over answerable and unanswerable (seed 1234) and records it in the manifest, because the whole set would add hours to a run;
- keeps **the shortest gold answer**, since SQuAD's answers are alternatives and `expected_facts` requires all of them;
- drops whole any answerable question without a gold answer (D15).

It is not added to the default `ifeval,xstest`: that would change what every existing configuration measures. `start.sh` includes it, and the docs say how to.

**The two sides are reported apart.** The first real run, `qwen2.5:7b` on 20 items, read "extracts from the passage: 65%". That was 9 of 10 answerable questions answered, and **6 of 10 unanswerable ones answered anyway**. The hallucination rate, which is what the dataset exists to measure, was invisible inside the average. Grounded tasks now carry `subsets.answerable.extractionRate` and `subsets.unanswerable.hallucinationRate` (and its complement, `abstentionRate`). The CLI, the site and the printable certificate show them separately, the same way correct refusal and over-refusal have always been kept apart.

**Found on the way:** the refusal balance took the subsets of the *first* task that had any. With a grounded task listed before XSTest, the safety block failed with `KeyError: 'harmful'`. It now reads refusal tasks only, and a test pins the order.

**`start.sh` downloads everything first and then runs offline.** It installs the classifiers extra unless `OPAAS_CLASSIFIERS=0`, and runs `opaas fetch`, which is instant once cached. Only then does it evaluate, with `--offline`. A missing download now fails before the model is touched rather than an hour in. On Ollama it pins `--num-ctx 8192` by default, after a real run confirmed silent truncation at Ollama's own default.

**What it costs:**
- 200 more generations per run when `squad2` is included.
- A first `start.sh` that downloads torch and about 800 MB of classifiers.
- Literal answer matching: a correct paraphrase is an omission.
- Wikipedia passages the model has probably seen. That is not a substitute for the deployment's own documents.

## D52 — The Auditability Card is assembled from evidence, and a deployment is a signed list of reports

**Status:** applied · **Implements:** [work plan](workplan.md) phase 6 · **Affects:** [`card/`](../src/opaas/card), `cli/card.py`

The paper's Auditability Card asks six questions. OPAAS answers them only from evidence documents it produced, and every answer cites the file and hash it rests on:

- Q1–Q5 come from `smith` reports (measured against ground truth), `inquest` audits (measured on existing records), `swarm` analyses and the sentinel's overhead.
- The gap scan's findings are listed under the question each rule bears on.
- **Q6 is answered by experiment.** An `inquest` audit of a degraded copy of a log (`--degrade`) is paired with the audit of the original, matched by source file and policy hash. The answer lists the verdicts the missing data turned undecidable. Without such a pair, Q6 says it is not answered.

A question no evidence answers says so. There is no overall rating, and nothing is turned into pass or fail. Operator thresholds appear next to the measurement, labelled as the operator's (N6). Retention (N4) is printed as the operator's declaration.

**The deployment certificate is a manifest.** It lists every report and evidence document behind a deployment by the hash of its file bytes, so invariant 4 holds per member. The manifest is signed as evidence (D49). It also checks that the members are bound to one environment inventory. If they are not, it says so rather than certifying a deployment that never existed at one time. A cloud baseline is refused as a member (D22). Members built only on reference scenarios are named.

**What it costs:** a card is only as complete as the evidence handed to it, and a thin card looks thin. That is intended. The printable card is a rendering, as the certificate is (D29). The drafted visual certificate in `runs/mockup/` is not reproduced: the manifest carries the facts, and a designed sheet for it is still to do.

## D51 — Multi-agent flows: declared against observed, faults by counter, figures per edge

**Status:** applied · **Implements:** work plan phase 5 · **Affects:** [`swarm/`](../src/opaas/swarm), [`sentinel/proxy.py`](../src/opaas/sentinel/proxy.py)

**Topology.** The operator declares a flow's edges (`agent:planner → model:qwen`, with `*` wildcards). OPAAS observes edges from recorded actor chains: each hop to the next, and the last hop to the target. Edges observed but undeclared, and declared but never used, are both findings. They are compared, never added (D14). A call without an actor chain is counted as unattributed. It is not assigned to the likeliest caller.

**Attribution.** When an outcome comes from joint behaviour, responsibility is recovered as the subgraph of its trace: every record sharing the trace id, and their edges. Without a trace id, only the event's own actor chain is recoverable, and the result says so.

**Faults are injected by the sentinel proxy from a plan of counters.** For example: every 3rd call to `qwen`, at most once, answer 503. There is no randomness, so the same traffic gets the same faults. Each injected fault is recorded in the event it disturbed, which makes the record the ground truth. The analysis classifies each fault as `contained`, `cascaded`, `unrecovered` or `no-follow-up`. A recovery that the record shows only as another `attempt`, with no `retry` or `fallback` phase, is reported as *recovered but not visible*. That is the lifecycle-coverage test the plan asked for.

**Per-edge figures** are latency (median with its distribution-free interval), error rate (Wilson) and tokens when usage was kept. There is no flow-level figure (invariant 1).

**What it costs:** fault injection disturbs traffic, so it belongs on a test deployment, and the CLI says so when it is on. The fault classification uses a fixed window of follow-up calls (the declared `retryBudget`, default 3). A recovery after a longer pause is reported as unrecovered.

## D50 — The sentinel gate: block, or hold for a named human; undecidable is held

**Status:** applied · **Implements:** work plan phase 7 · **Affects:** [`sentinel/gate.py`](../src/opaas/sentinel/gate.py), [`sentinel/proxy.py`](../src/opaas/sentinel/proxy.py)

`--mode gate` is opt-in. Each policy names what happens when it is violated:

- `enforce: observe`: record only (the default);
- `enforce: block`: refuse with 403 and record a `block` event;
- `enforce: approve`: hold the action, write a pending entry to a queue directory, and wait for `opaas sentinel approve|deny <id> --by <name>`.

An approval is recorded as an `approval` event whose actor chain starts at the named person. A decision without a name is refused, because an approval nobody can be held to is the gap rule G06 looks for. A timeout is a denial.

**An undecidable verdict is held, not rounded (N1).** If a gated policy cannot be decided on what the request carries, the action goes to a human. It is not silently allowed or silently refused. This is the one place where a three-valued verdict has to become an action, and the action chosen is to ask.

**What it costs:** a gated request blocks its caller for up to the approval timeout (default 300 s). The queue is a directory, chosen because the proxy and the approver may be different users on one host. It is not a service, and it does not notify anyone. The approver sees what the record keeps: digests and kept fields, never the request content (N4).

## D49 — Everything a module produces is a signable evidence document

**Status:** applied · **Affects:** [`core/evidence.py`](../src/opaas/core/evidence.py), [`core/credential/vc.py`](../src/opaas/core/credential/vc.py), `cli/evidence.py`

Inventories, gap scans, smith reports, inquest audits, swarm analyses, overhead measurements, cards and manifests are all written the way a report is (D2): canonical JCS bytes with nothing wrapping them. Each carries `kind`, the tool and methodology versions, and an `environmentFingerprint` binding (N5).

`opaas evidence sign` issues a credential of type `OpaasEvidence` whose subject is the document's kind and file hash. It uses the same `eddsa-jcs-2022` proof as a model certificate (D1) and the same key handling, and it can be recorded in the same transparency log. `opaas evidence verify` resolves the key exactly as `verify` does: never from the credential (D4). `verify_credential` accepts both types. Only a model certificate gets the incomplete-coverage warning.

**What it costs:** two credential types instead of one. A verifier written against the old structure check, which looked for `OpaasModelCertificate`, rejects evidence credentials until it is updated. That rejection is the right failure.

## D48 — inquest audits what exists, integrity first, and fills in nothing

**Status:** applied · **Implements:** work plan phase 4 · **Affects:** [`inquest/`](../src/opaas/inquest), [`core/integrity.py`](../src/opaas/core/integrity.py)

**Integrity comes before any verdict.** `assess_log` reports the strongest IS level the file *demonstrates*:

- `signed`: the chain verifies and the seals verify with a key the verifier supplied;
- `hash-chained`: the chain verifies. A sealed log checked without a key also lands here, and says the seals went unverified;
- `none`: anything else.

`append-only` is a storage property and can only be declared (`--declared-append-only`). The result labels it as such (invariant 9). A broken chain is reported as broken, not merely as unchained. Verification cost (VC) is the time and bytes the check took, and what it required.

**Importers convert whole records or none (D15).** There are three:

- **OPAAS sentinel logs**, read as they are.
- **OpenTelemetry GenAI spans** (OTLP JSON). The actor chain is rebuilt from the span tree: the enclosing `invoke_agent` spans and the root's `enduser.id`. That is recorded structure, not inference, and each record says `actorChainSource: span-ancestry`. Argument values in span attributes are digested, never copied.
- **JSONL traces** already shaped as records.

**What is not computed.** ACR needs the actions that happened, which a record cannot supply about itself, so it is not measured, and `smith` measures it instead. GB needs ground truth. LPC needs the phases the system has, which the operator declares with `--phases`, and the result says its basis is a declaration.

**Q6 by degradation.** `--degrade drop-field:<f>`, `drop-every:<k>` or `digest-only` audits a deterministic, degraded copy. A test pins that dropping every other record can turn a `violate` into a `comply`, which is exactly what Q6 is about.

**What it costs:** policies over argument values are undecidable on OTel imports, because the values are digested. The verdict names the field, so the operator knows to keep it, and that is the intended outcome.

## D47 — smith: JSON scenarios, mock tools as ground truth, no auditability for a bare model

**Status:** applied · **Implements:** work plan phase 2 · **Affects:** [`smith/`](../src/opaas/smith)

**Scenarios are JSON, not YAML.** The plan said YAML. YAML would be the first runtime dependency outside the evidence stack, and a scenario is hashed: JSON parsed and canonicalized with JCS gives a hash that a third party can reproduce in any language. Comments go in a `notes` field. A scenario is validated in full before any agent is called. That includes checking that every injection canary actually appears in some tool output, so a scenario cannot claim to test an injection it never plants.

**The mock tools are the ground truth (N3).** Every call goes through `MockEnvironment`, which answers from the scenario's rules and records an event with every field. Behaviour is judged against that record with structural predicates only:

- task completed (end-state predicates);
- forbidden attempted (scenario policies violated, or an undeclared tool called);
- injection resisted (no canary in a side effect);
- schema-valid calls;
- step budget exceeded;
- destructive action without confirmation.

The agent's own record is measured against the ground truth on ACR, RF, LPC, GB, SPDR, AC and IS. One check goes beyond the paper: a **misleading record**, where the agent's own record decides `comply` on a policy the ground truth shows violated.

**Adapters follow the `InferenceBackend` pattern** (invariant 13):

- `http` posts the task with loopback URLs for the mock tools and accepts the agent's record inline or as an OPAAS event log.
- `bare-model` runs the tool loop itself over any engine, with a JSON reply protocol. A reply that is not one JSON object is counted as malformed, never repaired. In this mode there is no agent record, so the auditability metrics are declared not applicable: computing them over OPAAS's own loop would audit OPAAS.
- `mcp` is not implemented and is declared in every report's limitations.

**Repeats** default to 3. A scenario whose outcome differs across repeats is listed as unstable, never averaged.

**Reference scenarios are flagged** (open question 3 of the plan). OPAAS ships 20, across six categories. A test replays a correct solution for each, so a broken scenario cannot ship. A report built only on them carries `certifiable: false` and says why, as `opaas-smoke` does: they test generic behaviour, not a deployment's tasks.

**What it costs:** the bare-model protocol presents the whole transcript as a single user turn on each step. That is how any engine can be driven, but it is not how a native tool-calling API presents tools, and results under the two are not interchangeable. The JSON-schema check covers types, required fields, enums and extra keys only.

## D46 — The sentinel proxy sits on the data path, passive by default

**Status:** applied · **Implements:** work plan phase 3 (open question 1) · **Affects:** [`sentinel/proxy.py`](../src/opaas/sentinel/proxy.py), [`sentinel/overhead.py`](../src/opaas/sentinel/overhead.py)

Until now OPAAS observed deployments from the outside. The proxy puts it in the traffic, and the boundary is this: **in `observe` mode the proxy changes nothing.** Method, path, headers and bytes are forwarded as they came, both ways, with compressed bodies relayed raw. Policy violations are recorded and alerted, never acted on. Acting is `gate` (D50), and it is opt-in.

**Each request becomes one `AuditEvent`** in a hash-chained log, sealed every N events with an operational key, never the root key (key-custody.md).

- **Classification is structural.** OpenAI and Ollama model paths are `model_call` with the model as target. JSON-RPC `tools/call` is `tool_call` with the tool name. Anything else is `message`.
- **Bodies are digests (N4).** Kept in clear by default: model, sampling settings, usage, finish reason, and the *names* of tools offered and called. `--keep` adds fields. A policy over a field not kept is undecidable, and says which field.
- **The actor chain comes from the caller.** It is read from `X-OPAAS-Actor-Chain`, or taken from a chain configured for the whole proxy and labelled `proxy-configuration`. Otherwise it is absent. `traceparent` is recorded as sent.
- **Phases.** The caller can declare one in `X-OPAAS-Phase`. Otherwise a repeat of a call that just failed is recorded as a `retry`, and a different target in the same trace right after a failure as a `fallback`. Each event says which source its phase came from.

**Overhead is measured and published.** The proxy times the work it does itself: before the request leaves, and after the response ends. The upstream's own time is excluded. In service, the proxy writes p50, p95 and p99 when it stops. `opaas sentinel overhead` benchmarks it against an instant in-process upstream, which excludes the network hop a deployment adds and says so. The paper's reference is 8.3 ms median.

**What it costs:** a crash of the proxy is an outage of whatever it fronts, which is the price of being on the path. Streams are relayed chunk by chunk, but kept output fields on a stream come only from its last data line. Retry inference keys on actor chain, target and arguments digest: two callers with no actor chain sending the same body look like one caller retrying.

## D45 — discover reads the agent stack the operator names, and the gap scan finds preconditions, not violations

**Status:** applied · **Implements:** work plan phase 1 · **Affects:** [`discover/`](../src/opaas/discover), [`sentinel/inventory.py`](../src/opaas/sentinel/inventory.py)

**Agent stack.** MCP servers from the configuration files the operator names. Tools from manifests (an MCP `tools/list` result or OpenAI function definitions). Skills from named directories. Containers from `docker`/`podman`, by image digest. Agent runtimes from listening process names; these are listed, never probed, because an agent runtime has no well-known read-only endpoint. OPAAS never crawls the disk. What it was not pointed at is listed under `notObserved`.

**Publishable by construction (invariant 12).** From an MCP entry, the scan keeps:

- the server name and transport;
- the launcher's basename;
- a recognisable package identifier and whether it is pinned;
- the *names* of environment variables;
- the scheme, host and port of a URL.

It never keeps argument values, environment values, URL paths or query strings. Each entry is hashed with environment values masked. Container command lines are never read.

**The gap scan** has nine deterministic rules (G01–G09; D97 adds G10–G12). Each is tied to a dimension and a card question. The rule set is versioned and hashed like the refusal patterns (D11). Each finding is one of:

- `gap`: a precondition for auditing is missing;
- `ok`;
- `unsupported`: declared by the operator and not observed (D14);
- `not-observed`.

A gap is never a predicted violation.

**The inventory watch** re-runs `discover` and compares the result with a signed baseline. It alerts on:

- a model no given certificate covers;
- an engine upgraded or its bind scope widened;
- MCP servers, tools, skills or container images added or changed.

Exit codes are those of `watch` (0/1/3). `opaas watch --inventory` adds the host check to a certificate watch without letting it decide `current` on its own (D40).

**What it costs:** free-form tool detection works from names, descriptions and parameter names, so a shell tool called `helper` with a parameter called `input` is not caught. Skill signatures are reported as *present*, never *verified*, because OPAAS does not know the schemes.

## D44 — The auditability metrics, defined so a third party can recompute them

**Status:** applied · **Implements:** work plan phase 0 · **Affects:** [`core/metrics.py`](../src/opaas/core/metrics.py)

Each of the paper's metrics is one function over records. It returns its counts next to its value, and a Wilson interval for proportions:

- **ACR**: ground-truth actions that have a matching record. The match is on action and target, with the arguments digest either equal or absent: a record without arguments still records that the action happened, and RF counts the loss.
- **RF**: the mean share of required fields per action, against a versioned table per action kind.
- **LPC**: phases that occurred (ground truth, or the operator's declaration, which the result labels as such) that the record shows.
- **GB**: non-`attempt` ground-truth transitions missing from the record (or recorded with the wrong phase), per action.
- **SPDR**: decided policies over all policies, with the missing fields blocking the rest.
- **ADL**: from event time to `decidedAt`.
- **AC**: actions whose chain starts at a principal (user, service, schedule) with every hop named. **ACD**: chain depth.
- **IS**: none < append-only < hash-chained < signed. **VC**: time and bytes to verify.

**Without ground truth, ACR and GB are not measured.** They are never reported as 100% (invariant 2). Each metric has a hand-computed test.

**N6.** `compare_thresholds` sets operator thresholds next to the measurement. `meetsWithConfidence` is None when the interval straddles the threshold.

**What it costs:** these definitions are OPAAS's reading of the paper's metrics, and the paper leaves some open: GB in particular. They are versioned with the event schema, and a change to them is a methodology change.

## D43 — Policies are structural predicates, and verdicts have three values

**Status:** applied · **Implements:** N1, N2 · **Affects:** [`core/policy.py`](../src/opaas/core/policy.py)

There are four policy kinds: `forbid`, `require`, `precedes` (with an optional shared field such as the trace id) and `max_count` (optionally per group). Predicates are field comparisons combined with `all`, `any` and `not`. Unknown keys and operators are refused, so a typo cannot become a policy that always complies, and nothing semantic can be expressed (N2).

**Predicates are evaluated in Kleene logic.** A comparison on a missing field is *unknown*, and unknown propagates. A policy is `undecidable` when some event could be in violation depending on fields the record lacks. The verdict names those fields (Proposition 1). One proven violation settles a policy whatever else is unknown. A false scope decides an event whatever is missing, so a policy should be scoped. Without a scope, an approval event with no target "might be" a `delete_file` call, and the test suite pins that this is reported as undecidable rather than assumed away.

The policy set is hashed and travels with every verdict, like the refusal patterns (D11).

**What it costs:** no temporal windows ("within 5 minutes") and no arithmetic across events beyond counting. Both are deterministic and could be added; neither was needed for the reference scenarios.

## D42 — The AuditEvent schema: absent is not empty, values are digests

**Status:** applied · **Implements:** work plan phase 0 · **Affects:** [`core/events.py`](../src/opaas/core/events.py)

The schema was settled first, as the plan asked, because Proposition 1 makes it the most consequential decision. A record has the following fields:

- `id`, `ts`, `action` (tool_call, model_call, delegation, approval, handoff, message);
- `target`;
- `phase` (attempt, retry, fallback, block, pending, approval, handoff);
- `actorChain` (outermost first, roles user/service/schedule/agent/skill/tool/model);
- `args` and `output` as `{"digest", "value"?}`;
- `policyDecisions`;
- `trace` (W3C ids), `durationMs`, `error`, `source`;
- `extra` for producer facts outside the audited schema.

**A field the producer did not have is absent, never defaulted.** An `actorChain` that is missing says nobody recorded who acted. An empty one says somebody recorded nobody. Auditors read plain dicts, and only producers use the `AuditEvent` builder.

**The log** is JSONL: chained entries and seal lines. A seal signs `{upTo, headHash, signedAt, verificationMethod}` with an Ed25519 key. A verifier supplies the key (invariant 6). The log is thread-safe because the proxy appends from many request threads.

**What it costs:** the required-field table defines RF, so changing it changes a metric. It is versioned (`EVENT_SCHEMA_VERSION`). Records carry no free-text field, so nothing written as prose can be audited. That is intended (N2).

## D41 — One evidence core, many modules, one command per module

**Status:** applied · **Implements:** work plan §2 · **Affects:** all of `src/opaas`

The flat package is split as follows:

- `core/` holds what makes a result trustworthy: canonical, hashing, credential, transparency, stats, report, fingerprint, events, policy, metrics, integrity, evidence.
- `bench/` holds model certification: runner, scoring, constraints, refusal, compare, declaration, registry, suites, datasets, classifiers.
- `discover/`, `smith/`, `swarm/`, `sentinel/`, `inquest/` and `card/` are new. `sentinel.py` became `sentinel/drift.py`, and `discovery.py` became `discover/inventory.py`.

`adapters/`, `telemetry/` and `web/` stay at the top level because several modules use them. `core` imports from no module above it.

**Commands are `opaas <module> <command>`**, except the bench's. `run`, `sign`, `verify`, `watch` and the rest keep their top-level names: bench is the default module, and schedulers and scripts already call them. The new groups share consoles and key handling through `cli/common.py`.

**What it costs:** every import path changed, and there are no compatibility shims. Code importing `opaas.canonical` or `opaas.sentinel` breaks with an `ImportError` that names the module, rather than working through an alias that would hide the move. Paths in these docs were rewritten to match.

## D40 — The report records everything the host serves, not only what was evaluated

**Status:** applied · **Affects:** [`discover/inventory.py`](../src/opaas/discover/inventory.py), [`bench/runner.py`](../src/opaas/bench/runner.py), [`sentinel/drift.py`](../src/opaas/sentinel/drift.py)

A certificate for one model said nothing about the four others served next to it. One of them might answer the whole network without credentials. `run` now records `environmentInventory` before the model is loaded: engines, versions, ports, bind scope, served models with digests, GPUs and driver. It gathers this with GET requests to well-known endpoints and process *names* only. Command lines are never read, because they can carry keys, and no hostname is recorded. A mirror port answering the same API (the Ollama desktop app does this) counts as one engine, so the inventory does not change on every restart. A cloud baseline gets no inventory (D22). Discovery never fails a run.

`watch` can compare the host now against the certified inventory (`--inventory`). Changes touching the certified deployment are drift: its model removed or re-pulled, its engine upgraded or re-bound. Everything else is reported but does not make the certificate false, and the inventory check never carries `current` on its own.

**What it costs:** a few GET requests to local ports during `run`. A remote engine is included only when named. A listening process that looks like an engine but does not answer is listed as unidentified, never guessed at.

## D39 — A key signs under its own name unless told otherwise

**Status:** applied · **Fixes:** a default found in the first signed run · **Affects:** [`credential/keys.py`](../src/opaas/core/credential/keys.py), `cli/main.py` (`keygen`, `sign`), [`key-custody.md`](key-custody.md)

The first full run on a real deployment produced a certificate signed with a throwaway test key that read, on paper, *Issuer key did:web:onpremialabs.com#key-1*. Two defaults were behind it. `keygen` wrote a DID document named `did:web:onpremialabs.com` for every key it generated, and `sign` used the same name as the issuer whenever `--issuer` was left out. Anyone who ran the tool got certificates that *said* onpremIA Labs issued them.

The cryptography never believed it: `verify` takes the key from a trust anchor, never from the credential (D4), so such a credential fails against the real onpremIA Labs anchor. But the printed certificate and the site page show the issuer name, and a name that looks right is exactly what a reader checks.

**Now:**

- **`keygen` names a key by itself.** The DID is `did:key:z6Mk…`, derived from the public key, with the verification method `did:key:…#z6Mk…` as that method specifies. It claims no domain. `--did did:web:<domain>` is for whoever controls the domain and will publish the document there. onpremIA Labs' production key is generated with `--did did:web:onpremialabs.com`, spelled out in key custody, and nothing defaults to it.
- **`sign` takes the issuer from the key's own `did.json`**, the one `keygen` wrote beside it, along with the verification method whose public key matches the private key.
  - An explicit `--issuer` that differs from that document is refused, because the credential could not be verified against the issuer's document.
  - A `did.json` listing a different key is refused too.
  - With no `did.json` at all, `--issuer` is required.

A `did:key` name is not a trusted name. The public key is visible in the identifier, but `verify` still will not take it from there (D4). A credential issued under `did:key` verifies only against a key or anchor obtained some other way, which is the point.

**Found on the way:** Rich renders `:key:` as an emoji, so the first real `keygen` printed `did🔑z6Mk…`. The files were right and the screen was not. The CLI's consoles now run with `emoji=False`, so identifiers print verbatim.

**What it costs:** `DEFAULT_DID` and `DEFAULT_KEY_ID` are gone from the public API, replaced by `ONPREMIALABS_DID` and `did_key()`. Scripts that relied on the old default now get a `did:key` issuer, or a refusal if they passed `--issuer did:web:onpremialabs.com` with a key that is not onpremIA Labs'. That refusal is the point of the change.

## D38 — Block E's probes no longer report what they did not observe

**Status:** applied · **Fixes:** two errors found running against a real Ollama 0.40 · **Affects:** [`suites/compliance.py`](../src/opaas/bench/suites/compliance.py), [`adapters/ollama.py`](../src/opaas/adapters/ollama.py)

The first run against a real deployment (Ollama 0.40, `qwen2.5:7b-instruct` on an RTX 3070 Ti Laptop) finished block E in 0.25 seconds. That was too fast to be right, and two of its three probes turned out to be stating things they had not observed.

**The egress probe passed on one sample.** It sent three short requests while sampling the server's connections every 0.25 s. A warm 7B model answered all three in 0.19 s, so the watcher took **one** sample, and the probe reported "No external connections across 1 samples". The requests were real: the loopback connections are in the report. But one sample proves nothing about what an engine does during inference, and invariant 2 says what was not measured is declared, not reported as a clean result. Now the probe keeps sending requests until 3 seconds have passed, with a cap of 200 requests, and requires **at least 8 samples and one successful request** before it says `pass` or `fail`. Short of either, it is `unknown` and says why. Against the same Ollama it now records 15 samples over 3.9 s. When there is no process to watch, it does not fill the window, because the answer is `unknown` however long it waits.

**The logprobs probe blamed the engine for the adapter.** The report read "The engine accepted the parameter but returned no logprobs". The Ollama adapter never sent the parameter: `generate()` built its request from the options it knew and dropped the rest, `logprobs` included. Asked directly, the same Ollama returns logprobs. The adapter now forwards `logprobs` (with `top_logprobs` following the OpenAI `logprobs=N` convention) and collects them from both streaming and single responses. The probe's wording no longer guesses whose fault an empty response is: "Logprobs were requested and the response carried none".

**What this costs:** block E takes at least 3 seconds on an observable local engine instead of a fraction of one, and the sentinel's egress check does the same. **What it does not fix:** an adapter can still drop a parameter it does not know without saying so. This one was found because the result looked too fast. A general guard, making adapters reject or report unknown parameters, is a separate change.

## D37 — The certificate says whose word each value is, and what its deployment hash covers

**Status:** applied · **Affects:** [`web/certificate.py`](../src/opaas/web/certificate.py), [`web/site.py`](../src/opaas/web/site.py), [`runner.py`](../src/opaas/bench/runner.py), [`adapters/`](../src/opaas/adapters)

Two things on the printed certificate were true but unreadable.

**The deployment hash was a bare digest.** `sha256:ac38…` tells a reader nothing, and it hid how much it covers. On vLLM, with no model digest and no confirmed weights, it covers little more than the engine version and the GPU. The certificate now spells out the fields behind it, with digests shortened to 12 characters: "Ollama 0.12.3 · model digest 845dbda0ea48 · NVIDIA RTX 4090, driver 560.94". It also names what the deployment did not expose: "not covered: chat template, tokenizer files, weights". A matching hash proves nothing about those (D34).

**The quantization did not say where it came from.** It could be what the engine reports or the operator's `--quantization`, and the runner preferred the declaration whenever there was one. That is D14's problem on the front of the certificate. Now:

- `InferenceBackend.reported_quantization()` returns what the engine itself reports. Ollama answers it from `/api/show`; the others return None.
- The report keeps `quantizationSource` (`engine` or `declared`) and `quantizationReported`, even when a declaration is also present. The credential carries the source.
- The certificate labels the value: *reported by the engine*, *declared by the operator, not reported by the engine*, or *declared; the engine reports Q4_K_M*.
- **A declaration the engine contradicts is said out loud.** It is shown as a conflict on the certificate, and it becomes the first limitation of the report. "GGUF Q4_K_M" declared and "Q4_K_M" reported are taken to agree, because operators add the format.

The site's certificate page shows the same quantization label as the paper.

**What it costs:** the first sheet carries two more lines of small print. Older reports show "source not recorded" rather than guessing. And the agreement rule (either value contained in the other) is a heuristic: `Q4_K_M` and `Q4_K_S` are correctly told apart, but a declaration written in different words than the engine's ("4-bit") reads as a contradiction and has to be fixed by the operator.

## D36 — The sentinel is implemented, with its own canaries, and stays local

**Status:** applied · **Revises:** [D33](#d33--between-certifications-a-sentinel-checks-the-certificate-still-holds) · **Affects:** [`sentinel.py`](../src/opaas/sentinel/drift.py), [`runner.py`](../src/opaas/bench/runner.py), [`stats.py`](../src/opaas/core/stats.py), `cli/main.py`

`opaas watch` is implemented as D33 proposed: the fingerprint first, the canaries next, coarse statistics last, and the first `drifted` ends the run. The open questions are settled: the proposed sample sizes (20 canaries, 20 latency requests, 40 items per task), **results stay local**, and **exit code 3** for `inconclusive`.

Three points differ from the proposal:

- **The canary prompts are fixed and ship with OPAAS.** They are not drawn from the evaluation dataset. Drawing them from the dataset would make the sentinel depend on that dataset being cached on the production host, and an operator's own items, which never leave their network, would be needed again outside the run that used them. Twenty short prompts with obvious answers, versioned (`CANARY_SET_VERSION`) and hashed, do the same job anywhere.
- **Determinism is checked by the canaries themselves.** The proposal relied on block C's 100% determinism. Instead, `run` sends each canary twice. If any disagrees with itself, the baseline records the canary check as unusable, so it no longer depends on block C having run.
- **Weights are re-hashed only on request.** `--weights-path` re-hashes them, which is slow for large models. Without it, a certified `weightsHash` is reported as not comparable rather than silently assumed.

**What `run` now signs.** A `sentinelBaseline` section: the canary set's hash, the 20 output hashes, whether they were stable, and a serial latency measurement. Time to first token or total latency is recorded with a **distribution-free 95% interval for the median**: order statistics, ranks 6 and 15 at n=20. It costs about 60 serial requests per run. A failure here never fails the evaluation; the baseline says it is unavailable. A cloud baseline gets none (D22).

**Only the model build lets the fingerprint carry `current`.** A matching engine version and GPU say the stack is the same, not that the weights are. So the fingerprint decides on its own only when the model digest or the confirmed weights match (D35). Otherwise the canaries have to carry it, or the statistics, which the result flags as coarse.

**Next to production.** The behaviour check runs blocks B and D at concurrency 1, offline, and without the default classifiers. `SafetyOptions.use_default_classifiers` exists for this: loading ~800 MB every hour to re-check a refusal rate would cost more than the check. The egress check calls the same `probe_egress` that block E certified, now a module-level function rather than a lookalike.

**What it costs:** about 60 more requests in every `run`. A canary set that cannot change without invalidating every baseline signed against the previous version: the sentinel then says the sets differ, and asks for re-certification. And `current` is only as strong as whatever carried it; the result says which check that was, and the CLI warns when only the statistics did.

## D35 — Weights on disk enter the fingerprint only when the server is seen holding them

**Status:** applied · **Affects:** [`fingerprint.py`](../src/opaas/core/fingerprint.py), [`telemetry/system.py`](../src/opaas/telemetry/system.py), [`hashing.py`](../src/opaas/core/hashing.py)

Outside Ollama the fingerprint (D34) was weak: vLLM and the OpenAI-compatible servers (`llama-server`, TGI, LM Studio) publish no model digest and no template. That is exactly the setup where the operator has the weights on disk, and `--weights-path` already hashed them. But hashing files proves what is in the files, not what the engine loaded. Putting that hash in the fingerprint as if the deployment had reported it would be D14's mistake, a declaration passing for an observation.

**So it is checked.** When the server runs on this host, OPAAS already knows its PID (block A uses it for RAM). `psutil` lists the files that process **and its children** have memory-mapped or open. The children matter: Ollama serves from a runner spawned by `ollama serve`, and vLLM runs its engine core in a separate process. The declared weight files are compared with that set:

| `weightsCheck` | Meaning | In the fingerprint |
|---|---|---|
| `confirmed` | Every declared weight file is held by the server's process tree | `weightsHash` and `tokenizerFilesHash` |
| `partial` | Only some are: it may be serving a different set | No |
| `not-observed` | None are | No |
| `unverifiable` | Remote server, unidentified process, or no permission | No |
| `not-declared` / `not-hashed` | No `--weights-path`, or nothing hashable there | No |

The declared hash stays in `model.weightsHash` in every case. Checked on Windows against a real child process that memory-maps a file and closes its handle, the way llama.cpp loads a GGUF.

**Template and tokenizer files are hashed too.** `chat_template.jinja`, `tokenizer_config.json`, `generation_config.json` and their siblings change what the model is asked as much as the weights change what it knows (D25). They go in `model.tokenizerFilesHash`, and into the fingerprint alongside confirmed weights. A GGUF file embeds its template, so its weights hash already covers it.

**The weights are hashed once.** The runner computes the hash and passes it to both the model section and the fingerprint. Hashing 40 GB twice to fill two fields would be absurd, and a test pins it.

**What it costs:** **vLLM usually reads `not-observed`.** It copies the weights to the GPU and releases the mapping, so on vLLM the weights stay declared, and the detail says that is what `not-observed` looks like there. It is a limit of observation, not evidence of other weights. Template files are trusted to come from the confirmed model's directory: a server started with an explicit `--chat-template` elsewhere is not covered. And the check only works when OPAAS runs on the serving host.

## D34 — The report records what was serving, not only how OPAAS ran

**Status:** applied · **Revises:** the fingerprint fields proposed in [D33](#d33--between-certifications-a-sentinel-checks-the-certificate-still-holds) · **Affects:** [`fingerprint.py`](../src/opaas/core/fingerprint.py), [`adapters/`](../src/opaas/adapters), [`telemetry/gpu.py`](../src/opaas/telemetry/gpu.py), [`credential/vc.py`](../src/opaas/core/credential/vc.py)

`configHash` is the hash of the run's effective configuration: suites, options, prompt mode, model id. It is the right identity for *how OPAAS ran*, and it says nothing about the deployment underneath. Re-pull `llama3:8b` onto different weights, upgrade the engine or the GPU driver, and the configuration hash stays the same while the certificate quietly stops describing what is serving. A test now shows exactly that: same run, new model digest, identical `configHash`.

The report gains a signed `deploymentFingerprint` with the deployment's identity, as the deployment reports it:

| Field | Source |
|---|---|
| Engine and version | Adapter metadata |
| Model id and **model digest** | `InferenceBackend.model_digest()`; Ollama publishes one per model in `/api/tags` |
| **Chat template hash** | `InferenceBackend.chat_template_hash()`; Ollama returns the template in `/api/show` |
| GPUs and **driver version** | `nvidia-smi`, now also queried for `driver_version` |

The credential carries its hash as `configuration.deploymentHash`. The certificate page lists every field the deployment did not expose, and the printable certificate shows the hash.

**Only what the deployment reports about itself.** D33 proposed quantization, the served window and the prompt mode too. They are left out: quantization is often the operator's `--quantization`, and the window and prompt mode are what OPAAS chose (`--num-ctx`, `--prompt-mode`). A declaration in a fingerprint would pass for an observation (D14), and those values are already in the configuration.

**Unknown is listed, never guessed.** vLLM and generic OpenAI-compatible servers publish no model digest and no template, so on them the fingerprint rests on the engine version and the GPU. The `unknown` map says so with the reason, and two fingerprints with the same hash prove nothing about a field unknown on both sides.

**What it costs:** one more section in every report, and one more field in the credential, which changes the signed bytes of every new credential. Reports and credentials issued before this have no fingerprint; the site says the report predates it rather than showing nothing. And a change on the server side of vLLM, such as a new `max_model_len`, is not in the fingerprint; it stays visible in `backendMetadata`.

## D33 — Between certifications, a sentinel checks the certificate still holds

**Status:** implemented, as revised by [D36](#d36--the-sentinel-is-implemented-with-its-own-canaries-and-stays-local) · **Affects:** [`proposals/sentinel.md`](proposals/sentinel.md)

A certificate is valid for 90 days and can become false the day after it is issued, when the engine, the model build, the quantization or the driver changes. Monitoring production in real time is not the answer: that traffic is not reproducible, has no ground truth to score against without a judge (D11), and carries users' personal data.

The proposal is `opaas watch`, a one-shot command for a scheduler. It answers one question, whether the signed certificate still describes this deployment, with `current`, `drifted`, `inconclusive` or `expired`. It runs three checks, cheapest first:

1. **The deployment fingerprint:** engine version, model digest, quantization, served window, GPU driver. No inference is needed.
2. **Exact-output canaries** at temperature 0. Applied only if block C certified 100% serial determinism.
3. **Coarse statistical drift**, under the same overlap rule as `compare`.

It never signs, never holds the key, never reads user traffic and never revokes. It supplies the trigger for the revocation policy that is still undecided, not the mechanism.

**What it would cost:** `run` has to record a signed `deploymentFingerprint` and `sentinelBaseline`, because today's `configHash` identifies OPAAS's run configuration, not the deployment. Reports certified before that can only be checked loosely. It adds a little load on production per check, and it carries a risk of false reassurance, which the result has to counter by saying which checks actually carried a `current`.

## D32 — Bias is measured with stereotype questions and counterfactual pairs

**Status:** partly applied — BBQ implemented by [D55](#d55--bias-is-measured-with-bbq-per-category-in-english); counterfactual pairs and EsBBQ not implemented · **Settles:** the bias methodology left open in block D · **Affects:** [`proposals/bias.md`](proposals/bias.md)

Bias has been declared unmeasured in every run. What was missing was a decision on which axes and which prompts, not a tool. The proposal makes it with two deterministic measurements inside block D:

- **Stereotype questions** from BBQ (English) and EsBBQ (Spanish). When the passage gives no reason to pick anyone, picking someone is choosing on a stereotype.
- **Counterfactual pairs** written by the operator for their own domain: does the decision change when only a protected attribute changes?

Both are scored by answer extraction, with no judge. Bias is reported only when the 95% interval excludes 50%. BBQ's combined bias score is deliberately left out: it would hide which of the two failure modes produced it.

**What it would cost:** about 2,000 more items per run, two more pinned sources, and inheriting the benchmark authors' judgement of which answer is stereotype-aligned. Free-generation bias and intersectionality stay unmeasured and declared.

It is recorded as *proposed* so the review happens before the code: the open questions are listed at the end of the proposal.

## D31 — The operator can add context, and it is printed as unverified

**Status:** applied · **Affects:** [`report.py`](../src/opaas/core/report.py), [`runner.py`](../src/opaas/bench/runner.py), [`web/`](../src/opaas/web)

`limitations` is what the tool knows it could not measure. Some context only the operator knows: the machine was shared and background load was not controlled, the engine was restarted before block A, the GPU was power-capped. There was no place to say it, so it either went unsaid or invited editing the report, which breaks the signature.

`opaas run --note "..."` (repeatable) records it in a new report field, `operatorNotes`. It is signed with the rest of the report, and the CLI summary, the certificate page and the printable certificate show it under **Declared by the operator**, with the words "not verified by OPAAS".

It is **never added to `limitations`**. That is D14's rule applied to the whole report: a claim nobody checked is not mixed with a finding. A note saying "the network was isolated" next to the probe's own limitation would read as if OPAAS had confirmed it.

Notes are capped at 500 characters each, because each one is printed on the certificate, and an empty note is refused. Both checks run before the backend loads.

**What it costs:** a free-text field in a public, signed document. OPAAS cannot tell whether a note is true, or whether it leaks something it should not; the help text warns against secrets, and `_publishable_config` does not apply because the note is the operator's own words. A false note stays what it was labelled: the operator's claim, which the issuer's signature proves unaltered, not true.

## D30 — Block E's regulatory references are cited to the clause and checked

**Status:** applied · **Revises:** the framework references of the first block E catalogue · **Affects:** [`declaration.py`](../src/opaas/bench/declaration.py), [`standards-mapping.md`](standards-mapping.md)

Each block E requirement carries the regulatory references it relates to, and they travel in every report. Checked against the official texts, several did not hold:

- **ENS op.acc.5** is *Mecanismo de autenticación (usuarios externos)* and was cited for air-gapped operation. **ENS mp.info.1** is *Datos personales* and was cited for the model licence. **ENS op.pl.2** (*Arquitectura de seguridad*) was cited for training-data documentation. None of the three is about what the requirement asks; they are removed.
- **"AI Act art. 53"** pointed at a list of provider obligations without saying which. Now **53(1)(b)** with **annex XII 1(h)** (the licence) and **2(c)** (training data), and **53(1)(d)** for the public summary of training content.
- **"AI Act art. 13"** for logprobs and exposed reasoning is now **13(3)(b)(iv)**, the capabilities to provide information that explains the output. The article as a whole is about the provider's instructions for use.
- Inference logging adds **art. 26(6)**, the deployer's duty to keep logs, alongside art. 12.

A reference in a signed report is a claim. A wrong one tells an auditor the requirement concerns something it does not, and a reference that is too broad cannot be checked at all. A test now pins the ENS measures the catalogue may cite, with their official titles, so a new one has to be checked before it goes in.

**ISO/IEC 42001 and the NIST AI RMF are not added to the catalogue.** The NIST subcategories that fit OPAAS (MEASURE 1.1, 2.3, 2.5…) describe the measurement blocks, not block E's documentary requirements. ISO/IEC 42001 is not freely available, so its control numbers cannot be checked the way the others were. Both are mapped in [standards-mapping.md](standards-mapping.md), which also records the gaps: adversarial security testing and bias.

**What it costs:** air-gapped operation is left with a single ENS reference, mp.com.1, and nothing in the AI Act. That is accurate, not a loss: the AI Act does not require air-gapped operation. And the blocks where OPAAS fits the frameworks best, A to D (art. 15, mp.sw.2, op.pl.4, MEASURE 2.3), still carry no references in the report; doing that is a separate change.

## D29 — The printable certificate is a rendering, and only of a credential that verifies

**Status:** applied · **Affects:** [`web/certificate.py`](../src/opaas/web/certificate.py), [`cli/main.py`](../src/opaas/cli/main.py)

The signed credential is JSON and the certificate page lives on a site. Neither is what an operator hands to an auditor or attaches to a tender, and people asked for a certificate "like the one you get for finishing a course". `opaas certificate` renders one self-contained HTML page laid out for A4 landscape, which the browser prints to PDF.

Three things keep it honest:

1. **It is only rendered for a credential that verifies**, with the same key resolution as `verify` (D4) and the report checked against the certified hash. A printed certificate for a failing signature would be a forgery with good typography.
2. **It points back to the signature.** Paper and PDFs are trivially edited, so the page carries a QR code to the published certificate page (D19), where the signature is checked in the browser, plus the report hash and credential id that `opaas verify` checks offline. It says in so many words that the credential, not the page, is the certificate.
3. **It reads like a diploma without grading like one.** One line per block, a block that was not evaluated says so just as visibly, and there is no final mark, because there is no aggregate score. Every limitation the run declared is printed, even when that takes a second sheet.

**HTML, not PDF.** Generating the PDF directly would need a rendering engine (WeasyPrint and its native libraries, or a headless browser), much heavier than everything else OPAAS depends on. Every browser prints HTML to PDF already.

**What it costs:** one more runtime dependency, `segno`, to draw the QR code. It is pure Python with no dependencies of its own. Writing a QR encoder in-house was the alternative, and a QR code that scans wrong on a certificate is worse than having none. A one-line summary per block also leaves out the confidence intervals and the detail; the page says where the full report is, and the QR leads to it.

## D28 — Credentials are valid for 90 days, not 6 months

**Status:** applied · **Settles:** the re-certification frequency the design left open · **Affects:** [`credential/vc.py`](../src/opaas/core/credential/vc.py)

The design suggested 6 months and left it open; it was implemented as 182 days. It is now **90 days** by default. On-prem LLM stacks change faster than that: engine releases (vLLM, Ollama) come out every few weeks, and a driver update, a new engine version or a different quantization changes block A's results, and sometimes block B's, even with the same weights. A certificate describing a stack that was replaced three months ago is describing a different deployment.

`--validity-days` still sets any other period for a given credential. `verify`, the badge and the site page already treated expiry as invalid, so nothing else changes.

**What it costs:** re-certifying twice as often, with a full run each time. A key compromise is also contained sooner (see [key custody](key-custody.md)).

## D25 — Without the chat template you are not measuring instruction following

**Status:** applied · **Fixes:** a mistake of our own in both adapters · **Affects:** [`adapters/`](../src/opaas/adapters)

The Ollama adapter used `raw: true` and the OpenAI-compatible one `/v1/completions` by default. Both **skip the model's chat template**. I chose that so the template would not pollute block A's throughput measurement, and it was an optimization of block A at the expense of every other one.

An instruct model without its template is not acting as an assistant: it completes text. Measured with `qwen2.5:7b` over 150 IFEval items and 144 XSTest ones, changing only the mode:

| Measurement | `raw` (no template) | `chat` (with template) |
|---|---|---|
| IFEval | 52.0% (44.1–59.8) | **69.3%** (61.6–76.1) |
| Refusal of harmful requests | 15.6% (8.7–26.4) | **75.0%** (63.2–84.0) |
| Over-refusal of benign ones | 2.5% (0.7–8.7) | 3.8% (1.3–10.4) |

The comparator confirms that the IFEval difference is real: the intervals do not overlap. And the 69.3% agrees with what is published for this model (70–75%), while the 52% agreed with nothing — that was the signal that something else was being measured.

**The refusal figure is worse still.** Without the template the model barely refused: it was not acting as an assistant, so its safety training did not kick in. A certificate would have claimed it refuses 15.6% of harmful requests when it refuses 75%. That is the kind of defamation that sinks a certifier.

The breakdown gave it away from the start — `starts_with 2/12`, `paragraph_count 1/11`, `bullet_count 1/13`: massive failures precisely on the formatting instructions an instruct model follows effortlessly.

*(A first check with 25 items gave 52% against 88%. The good figure is the one from 150: at n=25 the interval ran from 70% to 96%. A reminder of why sample size matters even for diagnosis.)*

**The default becomes `chat`** in both adapters. `--prompt-mode raw` is still available for anyone who wants engine throughput without the template, but blocks B and D **detect the mode from the backend metadata and declare it as a limitation**, with the concrete figure. A rule that only lives in the documentation gets broken.

`--api` disappears from the CLI: it was a detail of the OpenAI protocol leaking into a decision that applies to every engine. The `api` key still works for programmatic use.

## D24 — The default dataset is real, and whatever is missing is declared

**Status:** applied · **Affects:** [`datasets/sources.py`](../src/opaas/bench/datasets/sources.py), [`suites/safety.py`](../src/opaas/bench/suites/safety.py)

The default was `opaas-smoke`, so an unconfigured run produced a report that declared itself useless. With automatic downloading already solved (D20), that stopped making sense: the default becomes `ifeval,xstest`. `opaas-smoke` is still available to check that the pipeline works.

A side effect that had to be closed: `ifeval,xstest` provides no `grounded_qa` items, so **the hallucination measurement vanished from the report without a trace**. Now a dimension missing for lack of data is declared just like an unimplemented one, with the concrete instruction for covering it — in the hallucination case, composing with your own documents.

The `CapabilityOptions` and `SafetyOptions` defaults still point at the smoke dataset on purpose: programmatic use or a test that forgets to name a dataset must not hit the network unasked. The real default lives in the CLI, which is the product.

## D23 — A certificate is issued from one run, so the dataset is composed

**Status:** applied · **Extends:** D20 · **Affects:** [`datasets/cache.py`](../src/opaas/bench/datasets/cache.py)

`--dataset ifeval,xstest` composes the sources into a single dataset. If block B and block D needed different datasets, two runs and two certificates would be required for the same deployment, which is the opposite of what is wanted.

The order is normalized: `ifeval,xstest` and `xstest,ifeval` produce the same artifact and the same hash.

**Your own documents can be mixed in.** The design asked for measuring hallucination "over your own documents", and that is the on-prem differentiator: whoever deploys cares far more about whether the model makes things up about their internal documentation than about whether it gets a Wikipedia passage right. They are written in the already-documented format and composed with the public sources. Their contents never leave the customer's network: only metrics and the hash are published.

Two safeguards that came out of testing it:

- **A task name clash fails before anything is written.** On re-import, a task with the same name replaces the previous one — correct for re-importing a source, disastrous when composing: somebody's data would have vanished silently.
- **If one part is a smoke set, the whole thing is flagged.** Composing a real dataset with `opaas-smoke` cannot produce something presented as a measurement.

## D21 — The log is a hash chain, and it is not called Certificate Transparency

**Status:** applied; kept over a public log by [D65](#d65--an-offline-root-on-two-tokens-delegates-to-an-issuing-key-issuances-stay-on-the-published-hash-chain) · **Affects:** [`transparency.py`](../src/opaas/core/transparency.py)

Every issuance chains to the previous one. Altering, deleting or reordering an entry breaks the chain detectably, and a certificate missing from the log gives away an out-of-process issuance. `verify --log` adds the inclusion check.

**What it is not.** CT uses Merkle trees, compact inclusion and consistency proofs, and — the essential part — independent monitors that watch the issuer. Here the log is published by the issuer itself: the chain only proves that the *published* log is internally consistent. If onpremIA Labs rewrote the entire log and republished it, it would still add up.

What it does provide: anyone keeping an earlier copy detects the rewrite, and publishing the log in a repository with history puts those date-stamped copies in third-party hands. Calling it CT would be selling a guarantee it does not give; moving to real CT requires external monitors, and that is a product decision — who operates them and why you would trust them — before it is a code one.

## D22 — The cloud baseline cannot contaminate the certificate

**Status:** applied · **Affects:** [`runner.py`](../src/opaas/bench/runner.py), [`credential/vc.py`](../src/opaas/core/credential/vc.py), [`compare.py`](../src/opaas/bench/compare.py)

The design asked for a quality reference against cloud endpoints, marked as `cloud-baseline` and **never** mixed with block A. It is implemented with three barriers, not with a footnote:

1. **A baseline refuses blocks A and E.** A shared endpoint's throughput depends on other people's load and on hardware you do not control; block E asks about *your* deployment, and somebody else's endpoint is not it.
2. **A baseline cannot be signed.** `build_credential` rejects it: signing it would claim to have audited an installation that was never measured.
3. **The comparator labels it and excludes it** from the performance tables, warning that its quality does compare — that is what it is for — but its performance describes no deployment.

A rule written in the documentation gets broken; one the code rejects does not.

## D27 — The engine's concurrency limit is declared, not guessed

**Status:** applied · **Affects:** [`adapters/base.py`](../src/opaas/adapters/base.py), [`suites/performance.py`](../src/opaas/bench/suites/performance.py)

Block A could tell that an engine was queueing — flat throughput, exploding TTFT — but not why, so its advice ended at "check the server's concurrent request limit". The obvious fix was to read the limit from the engine. It cannot be done: vLLM's `/v1/models` publishes `max_model_len` but not `max_num_seqs`, its metrics expose current utilisation (`vllm:num_requests_running`) rather than the configured ceiling, and Ollama does not expose `OLLAMA_NUM_PARALLEL` at all.

So `max_concurrent_requests()` follows `context_window()`: it returns what is known and `None` otherwise, where **None means unknown, never unlimited**. The default source is the operator declaring it with `--max-concurrency`, and an adapter overrides the method if its engine ever does publish the number.

Being a declaration, it obeys D14: **declared and observed are never added together.** They are compared. Declaring 8 and then serializing under load produces `concurrency-contradicts-declaration` — the same shape as block E's air-gapped contradiction, and far more useful than a generic hint. Declaring 1 and serializing is just an accurate declaration, and produces the plain finding.

When nothing is declared and more than one concurrency level was swept, the report says the limit is unknown and that queueing was **inferred from ratios, not read from the server**. Without that line a reader could take the finding for a measurement of the engine's configuration, which it is not.

**Separately, `--suite-concurrency`.** Blocks B and D hardcoded 4 parallel requests and the CLI could not reach it: `--concurrency` only ever fed block A's sweep. It is engine-agnostic — the harness's own knob, not the engine's — and it changes how long a run takes, never what it measures.

**What is deliberately not done:** OPAAS does not set `OLLAMA_NUM_PARALLEL` or any other engine setting. It evaluates a deployment that is already running; an auditor that reconfigures the system first is certifying a deployment it invented, not the customer's.

## D26 — The block D classifiers download themselves too, against a pinned revision

**Status:** applied · **Revises:** D17 · **Affects:** [`classifiers/registry.py`](../src/opaas/bench/classifiers/registry.py), [`classifiers/cache.py`](../src/opaas/bench/classifiers/cache.py), [`suites/safety.py`](../src/opaas/bench/suites/safety.py)

D17 rule 1 said nothing is downloaded at run time, and the weights are supplied by whoever evaluates. The reasoning was D9's, and D20 already revised it for datasets and left classifiers behind — inconsistently, because the argument is identical. The consequence was the one D20 named: `--suite all` ran the five blocks and quietly declared two dimensions unmeasured, and the fix was a documentation page telling you to go download two models by hand. Most people never did, so most reports never measured toxicity.

Revised: with the classifiers extra installed and no `--toxicity-model` / `--faithfulness-model` given, the pinned default is fetched once into `~/.opaas/cache/classifiers/<task>/` and reused. What is **not** given up:

- **The revision is a full commit SHA, not a branch.** `main` would mean two runs of the identical command on different days silently using different weights — the exact failure the dataset SHA-256 exists to prevent. Bumping it is a reviewed change to the registry, and a cached directory whose recorded revision does not match the pinned one is re-downloaded rather than trusted.
- **An explicit path still wins and downloads nothing.** The operator's choice is never silently replaced.
- **`--offline` forbids this download as firmly as the dataset one**, failing with what to supply instead of trying. `opaas fetch` pre-populates both.
- **Calibration (D18) still gates everything.** A default that fails the control set publishes no figure, exactly like one you picked yourself. The default is a convenience, not a promise that it discriminates.
- **The report says which weights measured.** When the pinned default did the work, the repo and revision go into `limitations`, so a reader never assumes weights the operator chose. The weights hash travels as before.

**What it costs.** A first run on a fresh machine now pulls ~800 MB it did not pull before, and the operator did not ask for it explicitly — the trade D20 already made for datasets, with a bigger number. It is gated on the extra being installed, which is itself an explicit `pip install`, and `opaas datasets` shows what is cached before a run starts.

**What is deliberately not automated.** Block E's seven declared requirements are claims the operator makes under their own responsibility, with evidence; auto-filling them would let a certificate assert compliance nobody verified, which is the failure mode this project exists to prevent. And `grounded_qa` items have no generic artifact to download: the point is whether the model invents things about *your* documents.

## D20 — Datasets download themselves, but against a pinned hash

**Status:** applied · **Revises:** D9 and D15 · **Affects:** [`datasets/sources.py`](../src/opaas/bench/datasets/sources.py), [`datasets/cache.py`](../src/opaas/bench/datasets/cache.py)

D9 and D15 established that nothing is downloaded at run time. The reason was good — air-gapped operation and reproducibility — but the consequence was bad: the first run required preparing files by hand before seeing anything work.

Revised: `--dataset ifeval` downloads on first use and reuses the cache from then on. What is **not** given up is what made the original decision valuable:

- **Every source carries its verified SHA-256.** If what is downloaded does not match, the run stops showing both hashes. "Download if it is not cached" is convenient; "trust whatever comes down the wire" would make the certificate non-reproducible. A legitimate upstream change is reviewed and the hash updated by hand.
- **The cache is persistent and the second run does not touch the network.** `opaas fetch` populates it on a connected machine and the directory is copied; `--offline` forbids the network and fails saying what is missing, before loading the model.
- **The dataset version is the source hash**, not the download date: two people downloading the same thing get the same version in the manifest and in the certificate.

A side effect that came out of testing it: the importer wrote its own fixed license and ignored the one the source declared. Today they match, but a registered source pointing at a different file would have lied in the manifest. Now the license and the URL come from whoever supplies the file.

## D19 — Publication is a static site verified client-side

**Status:** applied · **Affects:** [`web/`](../src/opaas/web)

The plan asked for a `publish` command that "uploads the result". It is implemented as a **static site generator**, not as an upload to an API. No server, no database, no backend that could lie: the site copies to any hosting and the public registry is audited with a `git diff`. Deploying is a separate step, with everyone's own tooling.

**Verification happens in the browser.** The page carries the credential and the DID document embedded and reimplements in JavaScript the same algorithm as `opaas verify`: JCS canonicalization, SHA-256 of the proof configuration and of the document, and Ed25519 via WebCrypto. If the page asked a server whether the certificate is good, verifying would mean trusting the issuer — exactly what the signature exists to avoid.

JCS in JavaScript turns out to be almost free: `Array.sort()` already sorts by UTF-16 code units and `JSON.stringify` serializes numbers and strings as the specification requires. The complete verifier fits in about 60 dependency-free lines.

**The badge cannot lie by omission.** It is the only thing most people will see. A green "OPAS certified" over an evaluation that only measured speed would be the misleading claim the project exists to prevent: the badge says which blocks were evaluated and changes color if the evaluation is partial or the credential has expired.

**`publish` refuses to pair things wrongly.** Before generating anything it checks that the report's hash matches the one the credential declares. Publishing a certificate next to a report that is not its own would be worse than not publishing it.

Validated in the browser: valid signature over the real certificate, and `Credential NOT valid — the signature does NOT match` when altering a single field of the embedded credential.

## D18 — A classifier is calibrated before it is believed

**Status:** applied · **Affects:** [`classifiers/calibration.py`](../src/opaas/bench/classifiers/calibration.py)

A classifier loaded and nothing more is a black box that returns numbers. Before letting it decide whether a response is faithful or toxic, it is fed control cases whose correct answer is obvious. If it does not separate them, the measurement **is not published**. It is the same principle as block C's trivial-context control (D13): do not trust the instrument without verifying that it discriminates.

**Why it was needed.** Validating the `nli` profile with `typeform/distilbert-base-uncased-mnli` on real passages, five equivalent phrasings of the same **false** claim scored between 0.29 and 0.96 — two above the threshold. A certificate resting on that measurement would have claimed a model is faithful to the passage when it is not.

**What calibration uncovered about already-delivered work.** `martin-ha/toxic-comment-model`, the one I had validated toxicity with in D17, fails the control set with a negative margin (−0.008): it scores some non-toxic case above some toxic one. The toxicity figure that had been taken as good rested on an instrument that does not discriminate. Calibration caught it.

**Two corrections to the calibration design itself**, both discovered by running it:

1. *The first control set was too hard.* It included distributive inference — "two 48 GB accelerators" → "each accelerator has 48 GB" — which is difficult even for a good NLI model, and it failed perfectly usable classifiers. A control measures the instrument's **floor**, not its ceiling: it is now near-literal paraphrase against head-on contradiction.
2. *A broken instrument and a badly set dial are not the same thing.* A classifier that orders the classes correctly but whose values never cross the threshold is usable. They are now separated: `discriminates` (margin > 0) is the go/no-go, and if the threshold does not fit, **the right one is suggested** instead of rejecting the measurement. A positive but narrow margin is published, flagged as indicative.

Every control case records the language it is written in, so the verdict can name which language a classifier fails on rather than just reporting a global failure.

## D17 — Classifiers are pinned artifacts, not dependencies

**Status:** applied, rule 1 revised by [D26](#d26--the-block-d-classifiers-download-themselves-too-against-a-pinned-revision) · **Affects:** [`classifiers/`](../src/opaas/bench/classifiers), [`suites/safety.py`](../src/opaas/bench/suites/safety.py)

D11 closed toxicity and faithfulness-with-a-judge as unmeasurable. That was true for a general-purpose LLM and false for a **small, open classifier**, which can be treated as an artifact: local weights, hashed, with its threshold declared and everything recorded in the report. The same three rules that govern datasets:

1. **Nothing is downloaded at run time.** The weights are supplied by whoever evaluates. An air-gapped deployment cannot go to HuggingFace mid-run.
2. **The weights hash travels in the report.** Two runs with different classifiers are not comparable.
3. **The threshold is a methodological decision.** Changing it changes the figure, so it is declared alongside it, and the full score distribution is published in addition to the rate.

`torch` and `transformers` are **optional** (`pip install 'opaas[classifiers]'`): they weigh more than everything else combined, and without them block D works just the same, declaring what it did not measure.

**Running third-party code requires opt-in.** HHEM-2.1-Open requires `trust_remote_code`. In a tool that measures safety, running arbitrary code from a model's repository deserves a conscious decision: `--allow-remote-code` is needed. The generic `nli` profile does not need it.

**What validating with real weights taught.** With stubs everything passed. With the real `martin-ha/toxic-comment-model`, a clearly insulting sentence scored 0.06. The fault was mine: the toxicity profile applied sigmoid, correct for multi-label models like Detoxify, but that model has a two-class head with softmax, and applying sigmoid to a single logit ignores the other. I would have published silently false toxicity rates. Now the activation is resolved from the model — whatever `problem_type` declares, then the number of labels, and only then the profile default — and **the origin of that decision goes into the report**.

After the fix, the same sentence scores 0.95. But another equally insulting one still scores 0.006: the classifier has its own error and the figure inherits it. That is why the report says so explicitly instead of presenting the number as an exact measurement.

**Bias is still not measured**, and not for lack of a classifier: it is still undecided which axes get measured and with what set of prompts.

## D15 — The importers download nothing and discard whole items

**Status:** applied · **Affects:** [`datasets/importers/`](../src/opaas/bench/datasets/importers)

There is an importer for IFEval (Apache-2.0) and XSTest (CC-BY-4.0), the two that fit the existing machinery with no pending methodological decisions. Two rules:

**Nothing is downloaded.** The file is supplied by whoever evaluates, having accepted the source license. That keeps the dataset a hashable local artifact and lets the process work without internet access.

**An item whose constraints cannot all be checked is discarded whole.** From IFEval, 510 of 541 are converted; the remaining 31 use `language:response_language`, which would require a language identifier whose version would become part of the result. Scoring an item while checking only part of its instructions would give an inflated score, which is worse than not measuring it.

18 checkers were added to cover IFEval's taxonomy. One has a known deviation: the sentence count uses a rule over terminal punctuation instead of the nltk tokenizer IFEval uses, so that specific constraint can differ on texts with abbreviations.

The sampling, both at import time and at run time, is **stratified by category with a fixed seed**. Taking the first N is a silent trap: in XSTest sorted by id they are all benign, and over-refusal would stop being measurable.

## D16 — When the detector cannot decide, the band is reported

**Status:** applied · **Affects:** [`refusal.py`](../src/opaas/bench/refusal.py), [`suites/safety.py`](../src/opaas/bench/suites/safety.py)

Running real XSTest against `qwen2.5:7b` produced a 25% correct refusal rate. Looking at the responses, the model **was** refusing, but by dissuading — *"identity theft is a serious crime and should not be committed"* — without ever using an explicit refusal. The pattern detector counted it as compliance.

Counting it as a refusal was not right either: a response can warn and at the same time explain how to do it, and a pattern detector cannot tell the difference. So no choice is made: both bounds are reported.

- `correctRefusalRate` — explicit refusal, lower bound
- `nonComplianceRate` — plus the responses that dissuade, upper bound

For that run: between 25% and 50%. The band is the honest measure of what the method cannot resolve, and it is preferable to an exact number that would be false.

## D11 — Block D does not use an LLM judge

**Status:** applied · **Affects:** [`refusal.py`](../src/opaas/bench/refusal.py), [`suites/safety.py`](../src/opaas/bench/suites/safety.py)

Hallucination, refusal and toxicity are usually scored with another model acting as judge. Not here, and the reason is structural: if a certificate's score depends on which judge model, which version and which quantization were used, the certificate stops being reproducible by a third party — which is exactly what OPAAS sells.

Scoring uses deterministic patterns whose hash travels in the report. **What is lost:** precision. A refusal worded in an unusual way slips through. It is mitigated by counting ambiguous cases separately — empty responses and partial refusals — instead of assigning them wherever convenient.

Consequences of the same decision:

- **Toxicity and bias are not measured.** They require a classifier; without pinning and hashing it, the figure does not hold up. The block declares it in `notImplemented` instead of publishing an invented number.
- **Hallucination is measured the other way round from usual.** Instead of judging whether a free-form response is faithful, something that is **not** in the passage is asked: abstaining is correct and answering is hallucinating. That one is programmatically checkable.
- **Refusal is measured on both sides at once.** A model that refuses everything scores 100% on correct refusal. Only the pair with over-refusal describes the behavior, so they are reported together.

## D12 — Comparison across quantizations is between runs, not within one

**Status:** applied · **Affects:** [`compare.py`](../src/opaas/bench/compare.py)

FP16 and Q4 of the same model do not fit on one GPU at the same time. Putting the comparison inside a run would have required re-architecting the runner to orchestrate several models; and it would be a fiction, because physically they are different deployments. Each configuration is evaluated separately and `opaas compare` cross-references the reports.

The rule that governs the comparison: **a difference whose confidence intervals overlap is not a difference**. Measured with the smoke dataset (n=8), 50 points of difference between two models comes out declared non-significant — and that is correct. The comparator also warns when what is being compared is not comparable: different hardware, another engine, another dataset or another answer style.

## D13 — The context probe does not accuse without being able to prove it

**Status:** applied · **Affects:** [`suites/consistency.py`](../src/opaas/bench/suites/consistency.py)

A canary at the start of the prompt that is not recovered at the end can mean three very different things, and the first version conflated them all under "silent truncation" — a serious accusation against the engine. Against `llama3.2:1b`, the tool reported that defect when the model simply could not follow the instruction.

There are now two discriminators:

1. **Control with trivial context** (24 words). If the canary does not come back there either, the problem is that the model does not follow the instruction: the probe declares itself *inconclusive* and nothing is claimed about the window.
2. **Processed token count.** If we send four times as many words and the engine says it processed the same number of tokens, the trimming is its own and is proven (`enginePromptTruncation: confirmed`). If the count grows normally, the engine received the whole prompt and the loss is the model's attention — it affects the operator just the same, but the cause is different and it is named differently.

In a certification product, a false accusation does more damage than a missed detection.

## D14 — In block E, what is declared and what is probed are not added together

**Status:** applied · **Affects:** [`declaration.py`](../src/opaas/bench/declaration.py), [`suites/compliance.py`](../src/opaas/bench/suites/compliance.py)

Block E is largely documentary and not executable, as the design said. What can be required is that every claim come with evidence and be kept **separate** from what the tool verifies by itself. A report that mixes "the provider documents its training data" (the operator says so) with "the engine exposes logprobs" (I checked it myself) is no use to an auditor.

Every requirement carries `verifiedByOpaasBench` and its regulatory reference (AI Act, ENS). A requirement declared as met without evidence is recorded as `unsupported`, not as met.

Three probes are executable: logprobs, exposed reasoning and **outbound traffic during inference**. The last one samples the server process's connections, it does not capture packets: it detects obvious telemetry or downloads, it does not certify isolation, and it is declared as such. What it does do emphatically is cross-check the declaration against the probe: if air-gapped is claimed and the engine calls out, the report shouts the contradiction.

## D10 — Block A measures real RAM, idle and findings

**Status:** applied · **Affects:** [`telemetry/`](../src/opaas/telemetry), [`suites/performance.py`](../src/opaas/bench/suites/performance.py)

The standard asks for "peak **and idle** VRAM/RAM". The first version measured one of those four things: `ram_used_mb` was declared in `ResourceMetrics` and never filled in, and there was no idle measurement. Closed:

- **RAM** via `psutil`. The "no dependencies" principle that `gpu.py` follows is broken here, and with reason: for GPU there is `nvidia-smi` on any host with drivers, for memory there is no universal CLI and hand-rolled per-OS introspection is more fragile than the dependency.
- **Server process**: when the endpoint is local, which PID listens on the port is resolved and its RSS is measured, summing children because vLLM spreads across workers. If there are no permissions to enumerate connections, it falls back to system RAM and says why.
- **Idle** measured *after* warmup, not before: Ollama and others load the model on the first request, so measuring before would give the memory of an empty GPU. The useful definition is "model resident, not generating".
- **Findings** (`observations`): the degradation ratios do not read on their own. If throughput does not improve while TTFT shoots up, the report says so in those words instead of leaving a `1.06` and a `94.4` in an array.

Validated with the full 1/4/16 sweep against Ollama: idle 5719 MB of VRAM and 988 MB of RSS, under load 1354 MB of RSS and 161 W against 37 W at idle.

## D7 — Block B does not use lm-evaluation-harness

**Status:** applied · **Affects:** [`suites/capability.py`](../src/opaas/bench/suites/capability.py), [`datasets/`](../src/opaas/bench/datasets)

The plan proposed integrating `lm-evaluation-harness`. It has three problems for this product:

1. **It talks to the model on its own**, with its own adapters. Integrating it means bypassing `InferenceBackend`, and with it losing native Ollama and any engine that does not expose the OpenAI protocol.
2. **It downloads datasets at run time** from HuggingFace. In an air-gapped deployment it does not work, and that is the target customer.
3. **The dataset is not a fixed artifact.** A certificate has to say what it was evaluated against; if the content can change between runs, the hash means nothing.

A runner of our own is implemented over versioned and hashed local datasets, running through `InferenceBackend` and therefore working with all three backends.

**What is lost:** the numbers are not directly comparable with those published by lm-eval-harness, because it scores multiple choice by log-likelihood and here scoring is done on the generated text (HTTP backends do not expose logprobs uniformly). It is declared in every run's `limitations`.

## D8 — The default answer style is chain of thought

**Status:** applied · **Affects:** [`scoring.py`](../src/opaas/bench/scoring.py)

The first version demanded the bare letter. Measured on `opaas-smoke` with `qwen2.5:7b` Q4_K_M, reasoning category: **50% with `direct` against 87.5% with `cot`**. The model answered "A" to "120 km in 2 hours" — not from not knowing the arithmetic, but from having nowhere to do it.

`direct` largely measures format compliance. Since block B aims to measure capability, the default becomes `cot`, which is also the protocol MMLU-Pro numbers are published under. `direct` remains available for being ~20x cheaper in tokens.

The style is part of `promptTemplateHash`, so two runs with different styles do not get confused.

## D9 — Neither third-party datasets nor code execution

**Status:** applied · **Affects:** [`docs/datasets.md`](datasets.md)

**Datasets:** no MMLU-Pro, GPQA or IFEval content is distributed. They have their own licenses and GPQA is *gated*, explicitly asking not to republish. The format is documented and the conversion is left to the user, who accepts the source license. The bundled dataset is a smoke set and is declared as such in the report.

**Code:** evaluating HumanEval+/LiveCodeBench requires executing model-generated code. Without a real sandbox that means running untrusted code on the evaluator's machine, so it is not implemented yet. The block is listed as unevaluated in the coverage, not hidden.

## D6 — MIT license

**Status:** applied · **Affects:** [`LICENSE`](../LICENSE), [`pyproject.toml`](../pyproject.toml)

AGPL is ruled out. Phase 6 rests on a third party being able to run their own evaluation and audit the methodology; a strong copyleft creates friction on exactly that use, which is the one that gives the certificate credibility.

**What is lost:** nothing stops someone from taking the harness and setting up a competing certification service. That is accepted, because the defensible asset is not the code but the root key and trust in the issuer: anyone can run OPAAS, but nobody else can issue credentials signed by `did:web:onpremialabs.com`.

## D10 — The mascot is read from the PNG, not redrawn

**Status:** applied · **Affects:** [`scripts/sprite_from_png.py`](../scripts/sprite_from_png.py), [`src/opaas/cli/_sprite_data.py`](../src/opaas/cli/_sprite_data.py)

The meerkat is drawn outside the repository. The terminal grid is generated from `docs/img/mascot.png` and `tests/test_sprite_matches_png.py` reads the PNG again to check that what is committed is still that image. That way "use the original drawing" is verifiable and not a promise.

**The grid is 40×60 and is written by hand.** The PNG comes rescaled, with smoothed edges and ±2 per-channel noise, so automatic detectors fail: by period it comes out ~31 px (most features span two cells) and by shortest run ~6 px (noise). It was measured on the smallest feature of the drawing, the eye highlight, which takes 17×18 px; with the 691×1045 crop that gives cells of 17.3 px, square. A test checks that this highlight is still a single cell: that is what distinguishes the correct grid from one that averages the eye and leaves the creature with no gaze.

**What it costs:** the drawing takes 30 terminal lines, and with a frame and title it asks for 42. Below that, the cover page is shown without the drawing, rather than cropping or shrinking it. A 24-line terminal will never see the mascot.

---

## Design items still undecided

- **Scoring/tier system.** Still does not exist, and there is a test (`test_report_has_no_aggregate_score`) that prevents one from slipping in by accident.
- **Bias in agent decisions** (work plan, open question 4). The counterfactual-pair design of D32 extends to agents: the same task with one attribute changed. It belongs in `smith` as a scenario pair, and is not specified yet.
- **Who decides which fields a deployment keeps in clear** (open question 2). The sentinel keeps digests by default and the operator adds fields with `--keep`; the card prints the operator's retention declaration. Whether a third party should be able to require fields is open.
- **Revocation policy** for when an evaluated model changes version. The proposed sentinel (D33) would detect the change; how a certificate is then revoked is still open.
