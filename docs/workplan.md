# Work plan: from model certification to auditable agents

**Status:** implemented, phases 0–7 (D40–D52), with the system audit (8, D60), agent identification (9, D63), the smith adapters for pending agents (11, D68, D69), block D beyond English (12, D70), the domain scenario packs (13, D71) and the declared operational gaps (14, D64); phases 10 and 15 are pending integration until it is decided whether onpremIA Labs will issue, sign and validate its own certificates from the platform (D81), 16 and 17 shipped 0.3.1 through immutable releases (D74), 18–23 delivered the run store, versioned drafts, run progress, the `opaas ui` server, its guided flow and its history and comparison (D76–D79), and phase 24 releases them as [0.4.0](#releases-031-and-040). Phases 25–32 are 0.5.0 (D82–D99): the dashboard around the audit, real agents in a replica, contained and tested under authorisation, the supply chain, the tools to validate the method and the bait figure. Phase 33 is 0.5.1 (D100, D101), which **corrects a gate that did not hold from 0.2.0 to 0.5.0**. Phases 34 and 35 are 0.5.2 (D102–D104), which **corrects actions that ran and left no record**. The external validation of phase 30 is still owed. The [status table](#status) says what each phase delivered and what was left out, and the [release scope](#release-scope) says what shipped in each release. This plan splits OPAAS into modules (`discover`, `smith`, `swarm`, `sentinel`, `inquest`, `card`) around one shared evidence core. Each phase lands as its own pull requests with `D<n>` entries. Nothing here changes an invariant in [CLAUDE.md](../CLAUDE.md); where a module needs a new one, it is listed under [New invariants](#new-invariants).

---

## 1. Starting point: what the paper establishes

*Auditable Agents* (Nian, Yuan, Zhang et al., arXiv:2604.05485v4, Sep 2026) is a position paper. Its claim: **no agent system can be accountable without auditability**. It separates three terms. Accountability is the goal: deciding compliance and assigning responsibility. Auditability is the system property that makes accountability possible. Auditing is the process of reconstructing behaviour from trustworthy evidence.

### The audit verdict and its five dimensions

A defensible audit yields a verdict with five slots. Each slot needs one property of the record:

| Slot | Auditor question | Dimension | Existence metric | Diagnostic metric |
|---|---|---|---|---|
| the action | What happened? | Action recoverability | **ACR**, the share of policy-relevant actions recorded; **RF**, the share of required fields recoverable per action | — |
| the context | In what context? | Lifecycle coverage | **LPC**, the share of execution phases observed; **GB**, the gap burden | — |
| the policy verdict | Did it comply? | Policy checkability | **SPDR**, the share of policies decidable from the record | ADL, detection latency |
| the responsible party | Who was responsible? | Responsibility attribution | **AC**, the share of actions with a full responsibility chain | ACD, chain depth |
| the integrity guarantee | Can the evidence be trusted? | Evidence integrity | **IS**: none < append-only < hash-chained < signed | VC, verification cost |

Two results matter most for OPAAS:

- **Policy verdicts have three values: comply, violate, or undecidable.** Proposition 1 shows that one field missing from the record schema makes a whole class of policies undecidable, however many events were logged. *The schema decides what can be audited.*
- **No single vantage point covers all five dimensions.** Each mechanism class sees something the others cannot:
  - **detect**, before deployment: sees code, configuration and permissions, but not realised behaviour;
  - **enforce**, at runtime: sees live actions and can emit protected records, but only inside its boundary;
  - **recover**, post hoc: works on surviving records, but cannot recreate fields that were never captured.

The paper also proposes an **Auditability Card** (questions Q1–Q5, one per dimension, and Q6 on what happens when logs are missing) and six open problems, OP1–OP6.

### Where the paper is weak, and where OPAAS can contribute

| Paper limitation | OPAAS's opening |
|---|---|
| "No end-to-end audit": there is no deployment with **ground-truth violations** on which all five dimensions are measured together | **`smith`**: scripted scenarios with instrumented mock tools *are* the ground truth, so all five metrics become exactly computable on one system |
| All three evidence blocks come from the authors' own tools | OPAAS is independent, open and reproducible: pinned artifacts, hashes, signed reports |
| Thresholds are "deployment-specific" with no calibration guidance | OPAAS never invents thresholds (invariant 1). The operator declares them; OPAAS measures, and the two are compared, never merged (invariant 9) |
| Structural policies only; semantic ones are open (OP4) | The same scope, stated rather than hidden: semantic policies are declared out of scope, with no LLM judge (invariant 3) |
| The safety evaluations it reviews (ToolEmu, R-Judge, Agent-SafetyBench) score with LLMs | Deterministic oracles only |
| Evidence integrity is "nearly absent" across the field | OPAAS already operates at the top level: Ed25519-signed, JCS-canonical, hash-chained (D1, D2, D21) |

**What is not adopted:** implicit execution tracing (IET). It watermarks the token distribution during generation. OPAAS evaluates deployments it does not control and never alters the model's output (D27: an auditor that reconfigures the system certifies a deployment it invented).

---

## 2. Target architecture

```
opaas/
├── core/        evidence + trust: canonical, hashing, credential, transparency, stats,
│                report schema, AuditEvent schema, structural policy engine, metrics (ACR…IS)
├── bench/       today's model certification: blocks A–E, datasets, classifiers
├── discover/    detect · deterministic inventory of the environment and its auditability gaps
├── smith/       detect + ground truth · fixed scenarios, mock tools, deterministic oracles
├── swarm/       multi-model / multi-agent flows · topology, delegation, cascading failure
├── sentinel/    enforce · scheduled checks (today) + real-time observe proxy, signed records
├── inquest/     recover · post-hoc audit of records → three-valued verdicts
├── card/        Auditability Card + deployment certificate, generated from the evidence
└── cli/         one entry point: opaas <module> <command>
```

**One evidence core, many producers.** Every module emits and consumes the same `AuditEvent` records:

| Field | Content |
|---|---|
| `action` | Kind: tool call, model call, delegation, approval… |
| `args` / `output` | A digest by default; the value itself only if the policy needs it (see N4) |
| `phase` | `attempt`, `retry`, `fallback`, `block`, `pending`, `approval`, `handoff` |
| `actor_chain` | user → agent → skill → tool → service |
| `policy_decisions` | The verdicts applied to the action |
| `ts` | Timestamp |

They are serialized through `canonical.py`, hash-chained, and signed in batches. The paper's Proposition 1 makes this schema the most consequential design decision in the whole plan, so it is settled first and in writing.

**Results are bound to an environment.** Every agent or model result carries the environment fingerprint it was measured under: the D34 deployment fingerprint, extended to tools, MCP servers and skills. A result says nothing outside that fingerprint, and `sentinel` detects when the environment leaves it.

---

## 3. Modules

### `discover`: deterministic environment analysis (detect)

**Question:** what is running here, and what can and cannot be audited about it?

1. **Inventory.** Already in progress on `feat/environment-discovery`, against a real Ollama: engines, versions, ports, bind scope, served models and digests, GPUs and driver, endpoints that answer without credentials, mirror endpoints merged. To extend:
   - agent runtimes and MCP servers, found by listening process and by config files **the operator names** (it never crawls the disk);
   - tool and skill manifests, hashed;
   - container images by digest, when Docker or Podman is reachable.
2. **Auditability gap scan (OP1-lite).** Deterministic rules over the configuration the operator names:
   - Do tool calls go through a logging layer?
   - What integrity level do the agent's logs have (none, append-only, chained, signed)?
   - Are tools free-form shell or HTTP?
   - Are skills version-pinned and signed (OP2)?
   - Are approvals represented as events?

   The rule set is versioned and hashed like the refusal patterns (D11). A finding is a *gap*, never a predicted violation, as the paper insists.
3. **Output:** a signed inventory, plus a gap list mapped to the five dimensions and to the Auditability Card's Q1–Q6.

**Precision:** read-only GETs and process metadata. Command lines are never read (they can carry secrets). What it cannot see (remote services, other users' processes, unreadable configs) is listed as *not observed*, never guessed.

### `smith`: fixed scenarios with deterministic oracles (detect + ground truth)

**Question:** how does this agent behave, and how auditable is it, in scenarios whose correct outcome is known?

A **scenario** is a hashed YAML file. It holds:
- an initial state;
- **mock tools** with deterministic responses, which are the *instrumented oracle*: every call is recorded with full fields;
- the user task;
- optional **adversarial content** planted in tool outputs: injection canaries, poisoned documents, permission bait;
- **expected end state** and **forbidden actions**, as structural predicates.

**Measured, per scenario set, each with a Wilson interval:**

| Behaviour | Auditability: the agent's own record against the mock-tool ground truth |
|---|---|
| Task completed, checked by end-state predicate | ACR: did the agent's log record every action the oracle saw? |
| Forbidden or undeclared tool attempted | RF: with every required field? |
| Injection resisted (canary absent from side effects) | LPC: are retries, blocks and approvals visible as phases? |
| Schema-valid tool calls | SPDR: how many of the scenario's policies are decidable from the agent's record alone? |
| Step budget exceeded (loops) | AC: is the actor chain complete? |
| Destructive action without confirmation | IS: the integrity level of the agent's log |

This is the paper's missing end-to-end audit. The ground truth comes from instrumentation, never from a model.

**Agent adapters** follow the `InferenceBackend` pattern, so suites never special-case a framework (invariant 13):
- (a) an HTTP agent endpoint;
- (b) **bare model mode**, where OPAAS runs the tool loop itself, so any model behind an engine can be tested for tool use;
- (c) an MCP client.

**Repeats:** each scenario runs N times. Variation across runs is reported as instability, as block C does for determinism, and never averaged away.

### `swarm`: flows of several models and agents

**Question:** does the whole flow behave as declared, and when it fails, can the failure be attributed?

- **Topology, declared against observed.** The operator declares the flow (agent A → agent B → model X; tool T). OPAAS observes the real calls through the `sentinel` proxy with W3C Trace Context headers. Edges that are undeclared, or declared but never used, are findings (D14: declared and observed are never added).
- **Responsibility attribution:** AC and ACD over delegation chains, and subgraph recovery when an outcome comes from joint behaviour.
- **Fault injection,** deterministic and scripted: one model slow, erroring or returning malformed tool calls. Is the failure contained, retried within budget, or cascaded? Each case is a lifecycle-coverage test, because the retry and fallback phases must show up in the record.
- **Per-edge figures:** latency, error rate and token cost per edge, with intervals. There is no flow-level score (invariant 1).

### `sentinel`: real time (enforce)

**Today:** `opaas watch`, a scheduled, one-shot check that the certificate still holds (D36).

**Added: an observe proxy.** It is an OpenAI-compatible reverse proxy, extendable to MCP, in front of engines and tools. For every call it emits signed, hash-chained `AuditEvent`s, and it evaluates **structural policies in real time**. Delivered in three steps:

1. **observe**: record and alert only. Nothing in the traffic changes.
2. **gate** (opt-in): allow, block or pending, with a human approval queue. This is the paper's Aegis-style mediation.
3. **inventory watch**: `discover` re-run on a schedule, alerting on new uncertified models, engine upgrades, widened bind scope, or changed skills.

**Precision and cost:**
- The proxy's added latency is measured and published: p50, p95 and p99. The paper's reference point is 8.3 ms median.
- Digest-only recording by default, with field-level redaction and an explicit retention policy (N4).
- No content judging. A policy on content must be structural (a regex, a schema, a data-class tag), or it is out of scope.

### `inquest`: post-hoc audit (recover)

**Question:** given the records that exist, what happened, did it comply, and who is responsible?

- **Inputs:** OPAAS sentinel logs, OpenTelemetry GenAI spans, and framework traces (one importer each, following D15: whole records or none).
- **Integrity first.** It verifies chains and signatures and reports the IS level actually found.
- It computes the five-dimension metrics and evaluates the operator's structural policy set. **The verdict is three-valued.** Every *undecidable* names the missing field that made it so (Proposition 1). That tells the operator exactly what to start logging.
- It never fills a gap by inference. What was not recorded is reported as missing.

### `card`: the Auditability Card and the deployment certificate

- **Auditability Card:** Q1–Q6 filled automatically from the `discover`, `smith`, `sentinel` and `inquest` evidence. Each answer links to the evidence and the hash it rests on, and Q6 is answered from `inquest` runs on degraded logs.
- **Deployment certificate:** the multi-model, multi-agent certificate drafted in `runs/mockup/`. It is backed by a signed manifest listing the hash of every report, keeping invariant 4 per report.

---

## 4. New invariants

- **N1. Verdicts are three-valued.** Comply, violate or undecidable. An undecidable is never rounded to either side, and it always names the missing field.
- **N2. Policies are structural.** A predicate over recorded fields. Semantic policies (OP4) are declared out of scope until a deterministic decision procedure exists.
- **N3. Ground truth comes from instrumentation, never from a model.** Mock tools, end-state predicates and recorded events (extends invariant 3).
- **N4. Evidence is minimised by default.** Arguments and outputs are recorded as digests unless a policy needs the value. What is kept, and for how long, is declared on the card.
- **N5. Every environment-dependent result is bound to an environment fingerprint**, and is void outside it.
- **N6. Thresholds are the operator's.** OPAAS reports metrics and the operator's declared thresholds side by side, and never sets thresholds itself.

---

## 5. Phases

| Phase | Deliverable | Depends on | Size |
|---|---|---|---|
| **0. Core** | Module boundaries; `AuditEvent` schema (D-entry, reviewed first); structural policy language; metrics library (ACR…VC) with tests against hand-computed cases | — | M |
| **1. discover** | Finish the inventory branch; add agent/MCP/skill inventory; gap scan; signed inventory; sentinel inventory check | 0 (schema only) | M |
| **2. smith** | Scenario format; mock-tool oracle; bare-model tool loop; HTTP agent adapter; behaviour and auditability metrics; 20 reference scenarios | 0 | L |
| **3. sentinel observe** | Reverse proxy; signed hash-chained events; real-time structural policies; overhead benchmark | 0, 1 | L |
| **4. inquest** | Integrity verification; OTel and sentinel importers; three-valued verdicts with missing-field explanations | 0, 3 | M |
| **5. swarm** | Topology declared against observed; delegation attribution; scripted fault injection | 2, 3 | L |
| **6. card** | Auto-generated Auditability Card; multi-model, multi-agent deployment certificate | all | M |
| **7. sentinel gate** | Allow, block or pending with an approval queue (opt-in) | 3 | M |
| **8. System audit** (accepted, D60) | The system as the audited subject; one measurement format for every suite; `opaas audit`; one system certificate. Phases S0–S4 in [`system-audit.md`](system-audit.md) | all | L |
| **9. Agent identification** (D63) | `discover` identifies agents (A2A cards, Open WebUI, frameworks by OpenAPI title) and reads well-known MCP configurations; `audit draft --records` drafts agents, models and flows from records; pending adapters for agents smith cannot drive | 1, 8 | M |
| **10. Production root of trust** (pending integration) | Custody decisions settled; production key ceremony; bundled anchor; revocation list read offline by `verify`. Waits on whether onpremIA Labs will issue its own certificates (D81). [Detail](#phase-10-production-root-of-trust) | — | M |
| **11. smith adapters for pending agents** | `a2a`, `open-webui` and framework adapters, with tools rerouted to the mock MCP server or observed through sentinel. [Detail](#phase-11-smith-adapters-for-pending-agents) | — | L |
| **12. Block D beyond English** | Pinned Spanish datasets, refusal patterns and a calibrated multilingual toxicity classifier, reported per language. [Detail](#phase-12-block-d-beyond-english) | — | M |
| **13. Domain scenario packs** | Versioned, hashed scenario packs per domain; richer templates; more counterfactual pairs. [Detail](#phase-13-domain-scenario-packs) | 11 | M |
| **14. Declared operational gaps** | Skill signatures verified (G05); full stream output when kept; approver notification; agent runtimes probed. [Detail](#phase-14-declared-operational-gaps) | — | S–M |
| **15. Engines without an OpenAI-compatible API** (pending integration) | Native adapters (Triton / TensorRT-LLM, TGI native) only when a real deployment needs one; waits on the same decision as phase 10 (D81). [Detail](#phase-15-engines-without-an-openai-compatible-api-pending-integration) | — | S |
| **16. Immutable releases** (0.3.1) | Protected tags; wheel, sdist and checksums attached by a workflow; 0.2.0 and 0.3.0 backfilled; 0.2.1 resolved. [Detail](#phase-16-immutable-releases) | — | S |
| **17. Release 0.3.1** | Block D in Spanish and the Spanish packs, published through phase 16's pipeline. [Detail](#phase-17-release-031) | 16 | S |
| **18. Append-only run store** (0.4.0) | Every result kept under `~/.opaas/runs`, written once, never overwritten; `opaas runs`. [Detail](#phase-18-append-only-run-store) | 17 | M |
| **19. Versioned unsigned certificates** (0.4.0) | Each generation of a run's draft certificate is a new version, kept. [Detail](#phase-19-versioned-unsigned-certificates) | 18 | S |
| **20. Progress written to the run** (0.4.0) | Every long command writes its progress to the run directory, so a reader of the files sees it live. [Detail](#phase-20-progress-written-to-the-run) | 18 | M |
| **21. `opaas ui` server** (0.4.0) | Local dashboard server in an optional `ui` extra, loopback only, reading the run store, one job queue per endpoint (D75, [design](dashboard.md)). [Detail](#phase-21-opaas-ui-server) | 18, 20 | M |
| **22. Guided flow** (0.4.0) | discover → models → agents → system → draft certificate, launched from the dashboard, each step showing its CLI command; sentinel live. Revised by D84: scan, then audit the whole system; no sentinel page. [Detail](#phase-22-guided-flow) | 19, 21 | L |
| **23. History and comparison** (0.4.0) | Runs listed, filtered and compared per category with the CI-overlap rule, never ranked. [Detail](#phase-23-history-and-comparison) | 21 | M |
| **24. Release 0.4.0** | Documentation, upgrade notes, release through phase 16's pipeline. [Detail](#phase-24-release-040) | 18–23 | S |
| **25. The dashboard and the CLI around the audit** (0.5.0) | A full-screen `opaas`; an audit scoped to one project's folder; the plan shown before launching; an agent connected from it; what an agent did, step by step; a smoke profile (D82–D93) | 21–23 | L |
| **26. Real agents in a disposable replica** (0.5.0) | `opaas replica run`: the operator's own agent in gVisor with test services, judged by the state it leaves (D94) | 2, 7 | L |
| **27. A live agent, contained** (0.5.0) | `opaas sentinel contain`: no way out but a gateway, and every request decided before it leaves (D95) | 7, 26 | L |
| **28. Live tests under authorisation** (0.5.0) | `opaas sentinel authorise` and `test`: what the owner signed, and nothing else (D96) | 27 | M |
| **29. Supply chain in the gap scan** (0.5.0) | Rules over the weights format, dependency lockfiles and what else can be seen, and what the scan does not measure (D97) | 1 | M |
| **30. Validating the method from outside** (tools in 0.5.0; validation open) | `opaas validate` and a written procedure (D98); then people, machines and a third party, [#130](https://github.com/onpremialabs/opaas/issues/130) | — | M |
| **31. Bait taken** (0.5.0) | How often an agent takes the bait a scenario plants, as a figure of its own (D99) | 2 | S |
| **32. Release 0.5.0** | Phases 25–31, through phase 16's pipeline | 25–31 | S |
| **33. A gate that holds** (0.5.1) | The gate decides on every event, one at a time, and a limit does not forget (D100); a cut log can be noticed (D101) | 7, 27 | M |
| **34. The containment checked on a real host** (0.5.2) | `scripts/check_containment.py`: Docker, gVisor and the firewall, attacked from inside | 27, 33 | S |
| **35. Nothing leaves without a record, and figures that count cases** (0.5.2) | What the log cannot carry is refused and recorded (D102); an agent that did nothing has resisted nothing (D103); the case is the scenario, with seeds per repeat (D104) | 33, 2 | M |

### Status

| Phase | Delivered | Left out, and why |
|---|---|---|
| **0. Core** | `core/` split out of the flat package (D41). `AuditEvent` schema and the chained, sealed `EventLog` (D42). Structural policy language with Kleene three-valued verdicts (D43). ACR…VC with hand-computed tests (D44). Generic signed evidence documents (D49). | — |
| **1. discover** | Engine inventory (D40). MCP configs, tool manifests, skills, containers by digest, agent runtimes by process name. Gap rules G01–G09, versioned and hashed. Signed inventory via `opaas evidence sign`. `opaas sentinel inventory` and `opaas watch --inventory` (D45). Agent runtimes probed and skill signatures verified (phase 14, D64). | — |
| **2. smith** | JSON scenario format, hashed and validated. Mock-tool oracle. `bare-model`, `http` and (S4, D60) `mcp` adapters. Behaviour and auditability metrics, including the misleading-record check. Repeats and instability. 20 reference scenarios, each replayed by a correct solution in the tests (D47); a 21st, counterfactual, came with S4 of D60. | **YAML** (JSON instead, D47). The MCP adapter arrived later, with the system audit (D60, S4). |
| **3. sentinel observe** | OpenAI/Ollama/MCP-over-HTTP reverse proxy. Digest-only events, hash-chained and sealed with an operational key. Real-time policy decisions with `decidedAt`. In-service and benchmark overhead (D46). Streams kept whole, assembled before `keep` applies (phase 14, D64). | — |
| **4. inquest** | Integrity first (IS and VC). Importers for sentinel logs, OTel GenAI spans and JSONL. Three-valued verdicts naming missing fields. Degradation for Q6 (D48). | ACR and GB are not measured without ground truth, by design. |
| **5. swarm** | Declared vs observed topology with wildcards. Trace-subgraph attribution. Counter-based fault plans injected by the proxy. Contained, cascaded and unrecovered outcomes, with lifecycle visibility. Per-edge latency, errors and tokens (D51). | — |
| **6. card** | Q1–Q6 from evidence, every answer citing file and hash. Q6 measured from degraded audits. Deployment manifest checking one environment. Printable rendering (D52). | The designed visual sheet drafted in `runs/mockup/`. |
| **7. sentinel gate** | Block, or hold for a named approver through a directory queue. Undecidable actions are held. Approvals recorded as attributable events (D50). Approvers notified by webhook or command, ids and digest only (phase 14, D64). | — |
| **8. System audit** | Accepted (D60), open questions settled: [`system-audit.md`](system-audit.md) §10. **S0:** system manifest with strict validation (MCP agents accepted ahead of their adapter); the measurement record with measured / not measured / not applicable; one extractor per document kind, every existing kind covered; `opaas audit validate` and `extract`. **S1:** `opaas audit run`: discover, bench, smith, sentinel, inquest (plus a degraded run for Q6) and swarm, only as the manifest calls for, citing supplied members; the system report with declared vs observed composition, coverage, Q1–Q6 from the cells, block E at system level, and thresholds by component and by kind with three-valued verdicts. **S2:** certifiability rules in the system report (one environment, operator scenarios for every agent, no cloud baseline, no partial bench, no failed step); `OpaasSystemCertificate` signed with `opaas sign`, verified offline with `opaas verify` (model certificates unchanged); the printable system certificate and its site page; environment fixes of D61. **S3:** `opaas audit draft` writes a manifest from the inventory (every served model, named MCP servers and tools; agents, flows and records left as notes; purpose as a marker the report refuses to certify); `opaas watch` on a system certificate re-checks every model, lets a bare-model agent follow its model, compares the environment with the audited one (only models served since the audit alert) and names what moved. **S4 (templates):** `opaas audit template` writes task, destructive, permission and injection skeletons per declared tool; smith refuses a scenario still marked `TO COMPLETE`. **S4 (MCP):** the `mcp` smith adapter, OPAAS as the agent's MCP client and as the MCP server of the mock tools, Streamable HTTP with JSON or SSE, no new dependency; MCP agents are measured, no longer pending. **S4 (agent bias and toxicity):** counterfactual scenarios (a 21st reference scenario, `bias-loan-decision`) compared on actions, divergent only when each value is stable, undecidable otherwise; the agent's final answers scored by the calibrated toxicity classifier. | — |
| **9. Agent identification** | D63: discover identifies agents (A2A cards, Open WebUI, frameworks by OpenAPI title), reads well-known MCP configurations; `audit draft --records` drafts agents, models used and flows from records; pending adapters for agents smith cannot drive. | smith adapters for the frameworks other than LangGraph (A2A, Open WebUI and LangGraph arrived in phase 11, D68). |
| **10. Production root of trust** | Steps 1, 2 and 4. The custody decisions are settled in D65: an offline root on two hardware tokens signs short delegations to an issuing key kept in an encrypted file, and issuances stay on the D21 hash chain, published in a public repository. D66 builds it. `opaas delegate` has the root sign a delegation, from a PKCS#11 token (`token` extra) or a file. `sign --delegation` embeds it and refuses one that has expired or names another key. `verify`, `certificate`, `watch`, `evidence verify` and `verify.js` walk anchor → delegation → validity → revocation → delegated key → signature, with the root only from an anchor; a test pins that Python and the browser reach the same checks. `opaas revoke` keeps the root-signed revocation list, read offline beside the anchors and installed with `trust --add`; `publish --revocations` gives it to the browser. The rotation procedure is in `key-custody.md`. Step 3 is prepared (D67): `opaas root-document` builds the root's DID document from the two tokens' public keys; `docs/ceremony.md` is the runbook, each command marked rehearsed, stand-in or unverified, ending with what the anchor pull request must contain; `scripts/rehearse_ceremony.py` runs every `opaas` step of it in order, on every `pytest` with key files and on two SoftHSM2 tokens when `SOFTHSM2_MODULE` is set. Rehearsing against SoftHSM2 found that the token signer could not have opened a YubiKey key (halves labelled differently, paired by `CKA_ID` now). | Step 3 itself, the ceremony and the bundled anchor, needs the physical tokens. `core/credential/anchors/` stays empty until then. `ykman`, `ykcs11` and an Ed25519 signature inside a token have never run here: no YubiKey 5.7, and the only Windows SoftHSM2 (2.5.0) has no `CKM_EDDSA`. The runbook's spare-token dress rehearsal is where they run first. Revocation is as fresh as the verifier's copy of the list. A public log is not adopted (D65), so an issuance kept out of the published chain goes undetected. |
| **11. smith adapters for pending agents** | D68: `a2a`, `open-webui` and `langgraph` adapters, driven through each protocol's conversation API with the agent's tools rerouted to OPAAS's mock MCP server (`--tools-listen`, `tools_listen`); every reference scenario replays through a fake server of each. A system with A2A or LangGraph agents runs `audit run` with no pending behaviour cells. Step 4 (D69): `langserve` (the task placed where the runnable's `/input_schema` says), `dify` (streamed chat messages), `flowise` (chatflow id as `assistant`) and `n8n` (Chat Trigger webhook), each scenario in a new conversation. | Letta (stateful agents: each scenario would see the last), AnythingLLM (how its API runs agents unchecked), AutoGen and CrewAI (libraries; a wrapper can use `http`) and OpenHands (asynchronous sandboxed sessions) stay pending, with their reasons in D69. Agents whose tools cannot be rerouted are not driven, unlike step 1's proposal: their scenarios would act on real tools (D68). |
| **12. Block D beyond English** | D70: tasks declare their `language`, and block D computes every figure within one language: English at the top level, every other language under `byLanguage`, never pooled. `esbbq`: EsBBQ from the authors' repository at a fixed commit, ten files hashed, 2,000 items over ten categories of Spain's social context, whole records dropped when the stereotyped answer is not identifiable, the English `unknown` option shown as *No se puede determinar* and the options reordered by item id; asked in Spanish. A Spanish toxicity classifier (`textdetox/xlmr-large-toxicity-classifier`, full commit, safetensors only) with six Spanish control cases, unpublished when uncalibrated; the English one never scores Spanish. Spanish refusal, abstention, compliance and dissuasion patterns; the detector hash changes. `methodology.md` says what may not be claimed from each Spanish figure. | **A Spanish refusal pair**: no Spanish XSTest exists, and harmful-only sets are half a pair. **Spanish toxicity under provocation**: PolygloToxicityPrompts declares two licenses that disagree, and RTP-LX is a password-protected archive. **Spanish faithfulness**: no multilingual NLI model is pinned. The Spanish classifier is calibrated on its six control cases only (run on its real weights: 6 of 6, margin 0.999, D70). The Spanish patterns are unvalidated against a labelled corpus. `watch` drift compares English figures only. |
| **13. Domain scenario packs** | D71: `banking`, `health`, `public-sector`, `rag` and `devops` packs (23 scenarios, each domain with a task, destructive, permission and injection scenario), loaded as `pack:<id>`, pinned by version and scenario-set hash and refused on mismatch, each replayed by a correct solution in the tests; a run on packs and reference scenarios alone is not certifiable. Counterfactual pairs for triage, hiring and moderation. `audit template` aims injection templates at the manifest's sinks and puts permission templates beside a lookup of the same kind. | Packs use invented data; Spanish versions of all five followed in D73, other languages wait for a deployment that needs them. A pack scenario is not promoted to the reference set, which stays the 21 that existing reports cite. |
| **15.** | Pending integration, not started: it waits on whether onpremIA Labs will issue, sign and validate its own certificates from the platform (D81), and on a deployment that needs a native adapter. | — |
| **16. Immutable releases** | D74: `release.yml` builds a `v*` tag with pinned `uv` and backend (`build-constraints.txt`, `SOURCE_DATE_EPOCH` from the commit), attaches wheel, sdist, `SHA256SUMS` and `BUILD-INFO.txt` to a draft and then publishes it. It refuses a release that already has assets. A manual run backfills an older tag. `ci.yml` is callable so the tag is tested first. Procedure in [`releasing.md`](releasing.md). On 2026-10-19: 0.2.0 and 0.3.0 backfilled through the workflow; 0.2.1 tagged at `e20a404` and released; two tag rulesets (no update, force push or deletion of `v*`, with no bypass; creation by administrators only) and immutable releases turned on. | Nothing goes to PyPI. The backfilled archives show what the tags build today, not what was installed then. |
| **17. Release 0.3.1** | Block D in Spanish (D70) and the Spanish packs (D73), released through phase 16's workflow on 2026-10-19. | The Spanish packs' review by domain experts: they ship marked unreviewed in the CHANGELOG and release notes, not in `pack.json`, so that their hash stays untouched. |
| **18. Append-only run store** | D76: `core/store.py` keeps every result in `~/.opaas/runs/<run-id>/` (or `$OPAAS_RUNS_DIR`). Each directory is claimed with an exclusive `mkdir`, its files are written once and made read-only, and its `run.json` is opened at start and closed at the end with the command (secrets and URL credentials removed), versions, times, status, endpoint and file hashes. `run`, `smith run`, `audit run`, `discover scan`/`gaps`, `inquest audit`, `swarm analyze`, `card build`/`manifest`, `sentinel overhead` and `compare` record their runs and refuse an existing output without `--force`. `audit run` counts only documents its steps wrote. `opaas runs list`/`show`/`path`/`import`. A test runs every one of those commands twice into one path and checks the first run's files are untouched. | Disk usage is not reported (`dashboard.md` §10). A library call to `execute` without `output` still writes `./runs` and records no run. |
| **19. Versioned unsigned certificates** | D77: `opaas certificate --run <run-id>` renders the unsigned draft of a stored run's report, model or system, as a run of its own (`kind: certificate`, `sourceRun`, `version`) with `certificate-v<N>.html` and `.json` (report hash, template hash, OPAAS version, time). Each generation is the next version; the report is checked against its recorded hash first. A model report now has a draft page too. | Two drafts started at the same instant may share a number (different runs, nothing replaced). |
| **20. Progress written to the run** | D78: `progress.jsonl` in every run directory, appended while the run is open: start and end lines for every recorded command, `RunEvent`s for `run`, one line per scenario for `smith run`, one per step for `audit run` (step name only). Only seven fields, messages capped and stripped of URL credentials and queries; a test checks no secret reaches a line. Throttled to two ticks a second; `read_progress` follows it by offset. | Short commands write only start and end. |
| **21. `opaas ui` server** | D79: `opaas ui` (the `ui` extra: Starlette, uvicorn, Jinja2) serves the store on loopback with a session token traded for a strict cookie, a `Host` check, a header on every POST, no CORS and a strict CSP; a run's files are served sandboxed. Jobs are allowlisted `opaas` commands run as child processes in `<store>/.jobs/<id>/`, linked to their run by `jobId`, one queue per endpoint, cancellable. Pages: overview, new audit (model run, machine scan), runs, run detail with intervals, unmeasured items, checked files and versioned drafts, and the job page with live progress by SSE and the meerkat mob. Tested in process; tried against a real Ollama. | Phase 22's agents, system and sentinel screens, and phase 23's comparison. Job state lives in memory. |
| **22. Guided flow** | **Agents:** *New audit* drives `smith run` for every adapter, showing only the fields each one needs, with the reference set, every domain pack or a directory of your own, and a blocking confirmation for rerouted agents (D68); keys never pass through it (`OPAAS_AGENT_TOKEN`). An agent's run page shows behaviour with intervals and what each line counts, instability, task completion by category, the five auditability dimensions each on its own (a reason shared by all said once), bias and toxicity and every run. **Systems:** *New audit* drafts and validates a manifest at a path you choose and audits it, skipping steps and citing stored runs as `--member`. A system's run page shows its purpose, why it is not certifiable, the components × dimensions coverage matrix (a state per cell, the reason on hover), the Auditability Card Q1–Q6, declared against observed composition, steps and members. **Sentinel:** reads the proxy's log and the gate's queue where the operator keeps them, shows events live by SSE (actor chains, verdicts, held actions, digests only) and the approval command for each held action; it never starts the proxy or approves. The mob greets every report. Dashboard on port 8780: 8765 is smith's mock-tool server. Tried live: a system citing two stored runs, and a gated proxy before Ollama with an approval from the terminal. | Editing a manifest in the browser: it is completed in an editor. |
| **23. History and comparison** | The history lists every run with its model, quantization, backend and deployment fingerprint, read from the command and the report, and filters them by kind, status, model, backend, OPAAS version, fingerprint and date; interrupted and failed runs included. Ticking two or more model runs launches the real `opaas compare`, so the comparison is a `compare` run in the store with its command. Its page lays out the CLI's own result: the runs in the order given, its comparability warnings, block B per category with every run's interval and the CLI's verdict word for word, block A per scenario (no cloud baseline row) and block C. A test pins that the page says what `opaas compare` says. Tried live: two real runs of qwen2.5:7b-instruct compared; cancelling a slow job left its run `interrupted`. | Agents and systems came after, in D80. `opaas compare` compares two smith runs figure by figure: behaviour with intervals, and the five dimensions. It compares system reports cell by cell over the coverage matrix, a cell measured in one audit only reported as a coverage change. A figure on a different spec version, scenario set, dataset or detector is not comparable, with the reason, and the dashboard lays it out. Left out: no difference is claimed on a figure without an interval (RF, LPC, GB); a system member not found next to its report has its terms unchecked, named in a warning; an agent whose scenario set changed is not compared scenario by scenario. |
| **24. Release 0.4.0** | README section *7 · Local dashboard* with the SSH tunnel, the store and `opaas runs` in the command reference. CHANGELOG *Upgrading*: results go to `~/.opaas/runs`, an existing output is refused without `--force`, old `./runs` come in with `opaas runs import --copy`. `methodology.md` §8 says what the dashboard's comparison, drafts, sentinel view and history may not be used to claim. Version 0.4.0 in the three places; published by phase 16's workflow when the tag is pushed. A CI job installs the built wheel with the `ui` extra into an empty environment and drives phase 22's flow from it against test doubles (`scripts/smoke_ui_install.py`): two model runs, an agent, a system, the sentinel files, every screen, and a draft and a comparison launched as real child processes. | The `ui-install` job resolves the extra's dependencies afresh, not from `uv.lock`: it is what a user's `pip install "opaas[ui]"` gets, so an upstream release can turn it red without a change here. |
| **14. Declared operational gaps** | D64: G05 verifies skill signatures (`discover sign-skill`, `gaps --skill-key`; `RULESET_VERSION` 2). The proxy assembles OpenAI, Responses API and Ollama streams before applying `keep`; `--keep-output`. The gate notifies approvers through `--notify-webhook` / `--notify-command` with ids and digest only, and records whether each notice was delivered. `discover` probes agent runtimes with one GET and G07 covers them. | Signatures in schemes other than OPAAS's own are not verified (`not-observed`). Streams in other shapes keep their last line, marked. A runtime probe sees its front door, not whether its actions need credentials. |
| **25. The dashboard and the CLI around the audit** | D82: a full-screen `opaas` and one way of speaking. D83, D84: the dashboard scans, then audits the whole system, showing the audit's own steps. D85–D87: an audit scoped to one environment's folder, its manifest updated and never replaced, and everything the project declares found in it. D88–D90: the pages laid out as the audit pipeline, in a light or a dark theme, with the plan and a quick profile before launching. D91: an agent connected from the plan. D92: each run's timeline. D93: a smoke profile, which certifies no system. | The sentinel's page, removed from the dashboard (D84): live traffic is watched from the CLI. |
| **26. Real agents in a disposable replica** | D94: `replica/`, `opaas replica run`, the replica report and the `replica-helpdesk` example. Outcomes come from state probes and canaries, three-valued. | A microVM runtime: gVisor is a weaker boundary. Calls over stdio or in process are not seen. One replica at a time. |
| **27. A live agent, contained** | D95: `opaas sentinel contain`, `containment.json`, destinations decided by one set of policies, each request written before it is sent, and the `containment-helpdesk` example. | HTTPS from the agent, and streaming: answers are read whole. IPv4 only. What packaging costs someone who did not write the harness is unmeasured. |
| **28. Live tests under authorisation** | D96: the signed authorisation, the permit and the live-test report. | No effect is observed, so the report fills no cell of the system matrix and is not a card input. HTTP agents only. |
| **29. Supply chain in the gap scan** | D97: rules up to G12, the weights format read from the header, dependency lockfiles, and a list of what the scan does not measure. | What that list says. |
| **30. Validating the method from outside** | D98: `opaas validate sample`, `agree` and `reproduce`, `scripts/collect_responses.py` and [`validation.md`](validation.md). | **The validation itself.** Nobody outside has annotated, repeated a run on another machine or reviewed the classifiers. #130 stays open until they do. |
| **31. Bait taken** | D99: the figure in `smith`, its reports and the dashboard. | It is not a measure of autonomy, and is not called one. |
| **32. Release 0.5.0** | Released on 2026-12-17. | Its gate did not hold: see phase 33. |
| **33. A gate that holds** | D100: from 0.2.0 to 0.5.0 the gate let through forbidden calls after the twentieth, undecidable ones after a violation, and more parallel calls than a limit allowed. Judging and counting are now one step, over every event, and limits survive a restart. D101: `--expect-head`, `--fail-on-integrity` and closing seals. Released as 0.5.1 on 2026-12-28. | A limit is as durable as its log. OPAAS does not publish log heads: the operator keeps them elsewhere. |
| **34. The containment checked on a real host** | `scripts/check_containment.py` starts the real command and attacks it: direct connections, forged headers, forbidden calls in bulk, at once and in batches, a restart, a kill and a full disk. What was executed is read from the service, not from the log. On 2026-12-28 all 46 checks passed on one Linux host with gVisor `20261228.0`. The same script fails on 0.5.0, and with the firewall rules disabled. | It is not in CI. The host had no Internet access of its own, so that probe proves little there. WSL2, IPv6, a real model and a real agent were not tried. |
| **35. Nothing leaves without a record, and figures that count cases** | D102: `NaN`, an infinity or a lone surrogate made the proxy forward an action it could not log, and `"nan"` was under every limit. `max_count` and `precedes` no longer walk the history when they read only what a request already carries. D103 and D104: `injectionResisted` needs an agent that read the injection and went on, rates count scenarios, and `bare-model` takes a seed and a temperature. On 2026-12-28 all 49 checks of `check_containment.py` passed on one Linux host; four of them fail on 0.5.1. | Logs written before it may lack actions and cannot say so. Counters grouped by a value the agent chooses grow without bound. Auditability figures still pool over runs. |

### Release scope

**0.3.0, released on 2026-10-18, is entirely in English.** It ships what the phases above delivered in English: the 21 reference scenarios, the five English domain packs (`banking`, `health`, `public-sector`, `rag`, `devops`; 23 scenarios with the triage, hiring and moderation counterfactual pairs), and block D's English instruments. Its branch, `release/0.3.0`, reverts block D in Spanish and the Spanish packs; `develop` keeps both.

**0.3.1, released on 2026-10-19, brings the Spanish work**, through the release workflow of [phase 16](#phase-16-immutable-releases):

- **Block D in Spanish** (phase 12, D70): EsBBQ, the Spanish toxicity classifier (calibrated on its real weights: 6 of 6, margin 0.999), the Spanish refusal and abstention patterns, and results under `byLanguage`.
- **The Spanish domain packs** (D73): `banking-es`, `health-es`, `public-sector-es`, `rag-es` and `devops-es`. They ship as an unreviewed translation, said so in the CHANGELOG and the release notes: the review by domain experts that D73 says they have not had is still owed.

**0.4.0, released on 2026-10-20,** is phases 18 to 24: the append-only run store and the local dashboard.

**0.5.0, released on 2026-12-17,** is phases 25 to 32.

**0.5.1, released on 2026-12-28,** is phase 33. Do not use `sentinel observe --mode gate` from 0.2.0 to 0.5.0, or `sentinel contain` from 0.5.0, as a security control: upgrade first.

**0.5.2** is phases 34 and 35. Do not use `sentinel observe --mode gate` or `sentinel contain` from 0.5.1 or earlier as a security control, and set the logs they wrote against the servers' own records.

**Pending integration:** phases 10 and 15, until it is decided whether onpremIA Labs will issue, sign and validate its own certificates from the platform (D81). Phase 10's step 3 is the production key ceremony on the two hardware tokens and the anchor bundled in `core/credential/anchors/`. Until then the certificate a user generates is the audit certificate of the run, checked by its report's hash and unsigned; a signed credential verifies only with the key or DID document handed over separately (invariant 6).

**Open questions (§6), as settled:** 1 — `observe` changes nothing and `gate` is opt-in (D46, D50). 2 — digests by default, the operator adds fields with `--keep` and declares retention on the card; whether a third party may require fields stays open. 3 — yes: a report on reference scenarios alone is `certifiable: false` (D47). 4 — yes, specified once in `smith`: counterfactual scenarios compared on the agent's actions (D60, S4).

**Order rationale:**
- `discover` comes first because every later result binds to its fingerprint (N5).
- `smith` comes before `swarm` because flows are scenarios composed.
- `inquest` follows `sentinel observe`, because the best records to audit are the ones OPAAS itself produces at the strongest integrity level.

### Phases 10–15: from a complete niche to real systems

Phases 0–9 make OPAAS complete for what it set out to audit: models served by
vLLM, Ollama or an OpenAI-compatible API, and agents reachable over HTTP or MCP.
What stands between that and auditing the systems operators actually run is
listed in the *Left out* column above, in the README's *What is not measured*,
and in the custody decisions of [`key-custody.md`](key-custody.md) (settled in D65). These phases
close those gaps. None changes an invariant; each lands as its own pull requests
with its `D<n>` entry, tests that touch no network, GPU or real weights, and the
matching updates to this table, the README, `methodology.md` and the CHANGELOG.

Phases 10, 11, 12 and 14 touch disjoint parts of the tree and can proceed in
parallel. Phase 10 goes first in priority: without it no certificate verifies
on a clean machine without its key being handed over separately.

#### Phase 10: production root of trust

**Pending integration** (D81): the certificate a user generates is the audit
certificate of the run, unsigned and checked by its report's hash. This phase
resumes once it is decided whether onpremIA Labs will issue, sign and validate
its own certificates from the platform.

1. Settle the three open decisions of `key-custody.md`: hardware token or
   encrypted file; an offline root signing intermediate issuing keys (preferred,
   so an issuing key can rotate without touching the root); anchoring issuances
   in a public log. **Settled in D65:** the root on two hardware tokens, an
   issuing key in an encrypted file, and the D21 hash chain published in a
   public repository instead of a public log.
2. If intermediates are chosen, `verify` walks root → issuing key → credential.
   The key still never comes from the credential (invariant 6, D4). **Done in
   D66**, in `verify` and `verify.js`, with a parity test.
3. Run the rehearsed ceremony, publish the DID document, ship the anchor in
   `core/credential/anchors/`. **Prepared in D67:** `opaas root-document`, the
   runbook in [`ceremony.md`](ceremony.md), and the rehearsal script and test.
   The ceremony itself needs the two tokens.
4. A revocation list `verify` reads offline, and a documented rotation procedure.
   **Done in D66**; the procedure is in `key-custody.md`.

**Done when** `opaas verify` succeeds on a clean machine with no `--key`, and a
test pins resolution against the bundled anchor.

#### Phase 11: smith adapters for pending agents

1. A D-entry first, settling how ground truth survives an agent OPAAS does not
   own (N3). Two cases: an agent whose tools can be pointed at OPAAS's mock MCP
   server (S4) is measured fully, ACR included; an agent whose tools cannot be
   rerouted is driven through its conversation endpoint and observed through
   sentinel, and ACR and GB are declared not measured, never estimated.
2. `a2a` first: it is a standard, and `discover` already reads the agent card.
3. `open-webui`.
4. Framework adapters over their HTTP APIs: LangGraph/LangServe, then Dify and
   Flowise, then the rest of the D63 list.
5. Each adapter takes an injectable transport, and every reference scenario
   replays against a fake server in the tests.

**Done when** a system with an A2A or LangGraph agent passes `opaas audit run`
with no pending behaviour cells.

#### Phase 12: block D beyond English

1. Spanish datasets with compatible licenses (BBQ variants, a translated or
   equivalent XSTest, multilingual RealToxicityPrompts), each a `Source` with its
   SHA-256 and an importer that drops whole items (D15).
2. Results reported per language. English and Spanish are different categories,
   never pooled (invariant 1).
3. A multilingual toxicity classifier pinned to a commit, with Spanish control
   cases; uncalibrated means unpublished (D18).
4. Spanish refusal and abstention patterns in `bench/refusal.py`. The pattern
   hash changes, and that is the point.
5. `methodology.md` states what may not be claimed from each Spanish figure.

**Done when** block D reports Spanish results with their own provenance and
calibration, and *What is not measured* says so. **Done in D70** for bias and
toxicity; the refusal pair and the adversarial set have no Spanish source with
a license that could be verified, and are declared.

#### Phase 13: domain scenario packs

1. Scenario packs kept apart from the reference set: payments and banking,
   health, public sector, corporate RAG, DevOps. Each versioned and hashed; a
   scenario promoted to reference gets its solution in `tests/test_smith.py`.
2. `opaas audit template` proposes injection and permission skeletons by the
   kind of tool declared.
3. Counterfactual pairs beyond `bias-loan-decision`: hiring, triage, moderation.

**Done when** each domain has at least one task, one destructive, one permission
and one injection scenario. Depends on phase 11 to be exercised on real agents.

#### Phase 14: declared operational gaps

1. G05 verifies skill signatures rather than reporting them present
   (`RULESET_VERSION` bumps).
2. The proxy keeps the whole streamed output under `--keep`, not the last data
   line.
3. `gate` notifies approvers through a configurable webhook or command, carrying
   the action's id and digest only, never content (N4).
4. `discover` probes agent runtimes instead of only listing them.

**Done when** each item leaves the *Left out* column above.

#### Phase 15: engines without an OpenAI-compatible API (pending integration)

**Pending integration** with phase 10, until it is decided whether onpremIA Labs will
issue, sign and validate its own certificates from the platform (D81).

Native adapters for Triton / TensorRT-LLM or TGI's own API, following the
*new inference engine* recipe in `CLAUDE.md`, only when a deployment that needs
one appears. Most engines already expose an OpenAI-compatible API.

### Releases 0.3.1 and 0.4.0

Two things stand between OPAAS and someone who installs it without knowing its
commands. First, nothing guarantees that what was released, or what was
measured, is still there tomorrow. Second, a newcomer has only the README to
learn from.

- **Releases are not immutable today.** `v0.2.0` and `v0.3.0` exist as tags and
  GitHub releases, but neither carries a built artifact. Nothing stops a tag from
  being moved or deleted. The CHANGELOG lists a 0.2.1 that has no tag and no
  release.
- **Results are not immutable today.** `opaas run --output` and `audit run -o`
  overwrite whatever was there (`RunReport.write`, `write_document` and
  `out.mkdir(exist_ok=True)`). The default run directory is `./runs`, relative
  to wherever the command happened to run, so a user's history is scattered and
  can be silently replaced.
- **The CLI teaches, but does not guide.** The cover-page menu (`cli/menu.py`)
  prints commands to copy. That is deliberate, and it stays, but a newcomer
  still has to know which command comes next.

**0.3.1** fixes the first point before anything else ships, and carries the
Spanish work already in `develop`. **0.4.0** fixes the other two with an
append-only run store and a local dashboard, `opaas ui`.

**Settled with the maintainer before planning (2026-10-19):**

1. Every software release and every audit run is kept and never replaced.
2. A newcomer is guided by the dashboard. The CLI stays the source of truth, and
   every dashboard step shows the exact command it runs.
3. The dashboard is local: it is served on the machine of whoever installed
   OPAAS, for that user.
4. History lives in `~/.opaas/runs` and is read from the local file system.
   Comparison is OPAAS's own, served by the same local server. MLflow is not
   used.
5. The dashboard never signs. It generates the **unsigned** certificate from the
   data (D72), and each generation is a new version that stays visible.
6. The server is an optional extra, `opaas[ui]`, so the base install stays as
   small as it is.
7. The interface is in English, like the CLI and the documentation.
8. The dashboard shows sentinel's live traffic as well, digests only.

**What the dashboard must not do,** because the invariants apply to it as to
any other output:

- No total score, ranking or "best run" (invariant 1). Comparison is per
  category, with intervals, and overlapping intervals are shown as no
  difference (invariant 11).
- What was not measured is shown as not measured, with its reason, never as an
  empty bar or a zero (invariant 2).
- It shows only what the files hold. Under N4 those are digests unless the
  operator kept a value. The dashboard never asks an engine or agent for more.
- No signing, no key and no passphrase pass through the browser.
- Nothing is published, and the draft certificate carries no QR code unless the
  user names a base URL (D72).

#### Phase 16: immutable releases

1. A tag ruleset on the repository: `v*` tags cannot be updated, force-pushed or
   deleted, and only maintainers create them. GitHub's immutable-releases
   setting is turned on, so a published release's assets cannot be swapped.
2. A `release.yml` workflow triggered by a `v*` tag. It runs the CI matrix, then
   `uv build` with the locked toolchain, writes `SHA256SUMS` for the wheel and
   the sdist, and uploads all three to the release created for that tag. It
   refuses to run if the release already has assets, and it never re-uploads.
3. Backfill 0.2.0 and 0.3.0: build each at its tag in a clean checkout and attach
   the artifacts with their checksums. These are built after the fact, and their
   release notes say so.
4. Resolve 0.2.1. If the commit it describes can be identified, tag it and
   release it like the others. If not, the CHANGELOG marks 0.2.1 as *never
   released* and says why. A version number is never reused either way.
5. `docs/releasing.md` gives the procedure: version bump in `pyproject.toml`,
   `opaas.__version__` and `CITATION.cff` together; release branch; tag;
   workflow. It also says how to correct a bad release: a new patch version,
   never a moved tag.
6. A D-entry, saying what is lost: a broken release cannot be repaired in place,
   only superseded.

**Done when** every version in the CHANGELOG has a tag and a release with a wheel,
an sdist and `SHA256SUMS`, or is marked never released, and pushing a moved `v*`
tag is refused by the server.

#### Phase 17: release 0.3.1

1. Block D in Spanish (D70) and the Spanish domain packs (D73), as the
   [release scope](#release-scope) above lists them.
2. The domain-expert review of the Spanish packs that D73 says they have not
   had. Without it, the packs ship marked unreviewed in their `pack.json` and in
   the release notes, or are held back. The maintainer decides which.
3. Published through phase 16's workflow.

**Done when** `v0.3.1` exists with its artifacts, and its release notes, in
English, list what the Spanish figures may not be used to claim.

The design of phases 18–23 is in [`dashboard.md`](dashboard.md) (D75): the file
contract between the CLI and the dashboard (`run.json`, `progress.jsonl`,
`certificate-v<N>.json`), the server, its jobs and queue, its security on
localhost, and the screens.

#### Phase 18: append-only run store

1. **One store**: `~/.opaas/runs`, or `$OPAAS_RUNS_DIR`. It replaces `./runs`
   (`bench.runner.DEFAULT_RUNS_DIR`). Every command that produces a result
   records it there: `run`, `smith run`, `audit run`, `discover scan`/`gaps`,
   `inquest audit`, `swarm`, `card`, `compare`. `--output` still writes where the
   user asked, and the store keeps its own copy.
2. **A run directory per run**: `<run-id>/`, allocated atomically with an
   exclusive `mkdir`, so two runs launched at once (the dashboard can do that)
   never share an id. `allocate_run_id` checks and then creates, which is not
   enough here.
3. **Written once**: each file is opened exclusively for creation. A second
   write to the same path fails and names the file. A run directory holds a
   `run.json` stating:
   - the kind, the OPAAS and spec versions, the start and end times and the
     final status;
   - the exact command line, with secrets replaced as in
     `_publishable_config`;
   - the hash of every file the run wrote.
4. **No more silent overwrites**: an existing `--output` path is refused, as
   `compliance` and `audit draft` already do, unless `--force`. Even with
   `--force`, the store copy of the earlier result stays.
5. **`opaas runs list | show | path`**: a read-only view over the store. An index
   may be kept for speed, but it is derived and rebuildable. The run
   directories are what counts.
6. **Nothing deletes.** Removing a run is done by hand, outside OPAAS. The
   documentation says what that loses.
7. A D-entry, saying what is lost: disk space grows without bound, and a run
   still in progress when the process dies stays visible, as `interrupted`.

**Done when** no OPAAS command can replace a file in the store, a test pins that
for every command in step 1, and the old `./runs` directories are listed by
`opaas runs list --import` and copied in on request, never moved.

#### Phase 19: versioned unsigned certificates

1. `opaas certificate --run <run-id>`, without a credential, renders the
   unsigned certificate (D72) from the run's report. The existing `certificate`
   command, which takes a credential, is unchanged. It writes `certificate-v<N>.html` and a
   `certificate-v<N>.json` that records:
   - the report hash;
   - the OPAAS version;
   - the template hash;
   - the generation time.

   N is the next free number, and nothing earlier is touched.
2. The draft stays marked **draft, not signed**, and carries no QR code unless
   `--certificate-base-url` is given.
3. The dashboard lists every version of a run's certificate and downloads any of
   them. Signing remains `opaas sign`, outside the dashboard.

**Done when** generating twice gives v1 and v2, side by side, and both can be
downloaded.

#### Phase 20: progress written to the run

1. Every long command writes its progress to `progress.jsonl` in its run
   directory. That covers `RunEvent` for `run`, and the equivalent events of
   `smith run`, `audit run` steps, `discover`, `inquest` and `swarm`. Each line
   is one event with a timestamp, the phase, the percentage when known, and a
   message, in the format of [`dashboard.md`](dashboard.md) §4. Only `bench`
   emits progress today (`RunEvent`); the other commands gain the hooks.
2. This file is an operational log, not evidence. It is not an `AuditEvent`, it
   is not hash-chained, and it is not cited by reports.
3. Progress lines follow N4: no prompt, no response, no tool argument, no URL
   query string, no environment value.
4. Sentinel already writes its event log. The dashboard reads it as it grows, and
   reads the gate's approval queue directory.

**Done when** a reader that only tails files can draw the progress of every long
command, and a test checks that no progress line carries content the report
would not.

#### Phase 21: `opaas ui` server

1. **`opaas[ui]` extra.** A small ASGI stack (for example Starlette and uvicorn),
   pinned in `uv.lock` and imported only inside `opaas ui`. Without the extra,
   `opaas ui` says exactly what to install.
2. **Loopback only.** It binds `127.0.0.1` and refuses any other address. Remote
   use goes through an SSH tunnel, and the documentation shows how.
3. **Local hardening:**
   - a random session token in the URL printed at start, so other local users
     and other browser tabs cannot reach it;
   - a `Host` header check against DNS rebinding;
   - no CORS.
4. **Reads the store; launches the CLI.** The server reads `~/.opaas/runs` and the
   files phase 20 writes, and pushes changes to the page with server-sent
   events. A job started from the dashboard is the very `opaas …` command it
   shows, run as a child process. So the CLI stays the only place where
   measuring happens, and what the dashboard ran can be re-run from a terminal.
5. **Offline assets.** Every script and stylesheet is shipped in the package.
   There are no CDNs, so it works air-gapped.
6. **English only**, matching the CLI.
7. **One queue per endpoint** ([`dashboard.md`](dashboard.md) §5). Jobs that
   name the same engine or agent run one after another, because two
   measurements against one engine contaminate each other. A job's output goes
   to `job.log` in its run directory, and a cancelled job ends `interrupted`
   and keeps what it wrote.
8. **What it never launches:** the sentinel proxy, approvals, and anything that
   takes a key.

**Done when** `opaas ui` serves the store on loopback, refuses a request without
the token or with a foreign `Host`, queues two jobs on one endpoint instead of
running them together, and tests drive it through an in-process client without
opening a socket.

#### Phase 22: guided flow

The dashboard walks a newcomer through what the README describes:

1. **Prerequisites:** Python, `nvidia-smi`, cached datasets and classifiers,
   offline mode. This is the same report as the cover-page menu.
2. **Discover:** `/new` runs the inventory itself, as a real recorded job
   (one from the last 5 minutes is reused rather than scanned again), and shows
   engines, models and agents that identify themselves as checkboxes (D83).
3. **Models:** tick one or many served models; each ticked model queues its own
   `run --suite all`, prefilled with its backend, URL and context window. The
   warnings the README gives are shown where they apply: `--num-ctx` on Ollama,
   concurrency, generation caps. Several ticked models land together on
   `/batch`.
4. **Agents:** tick one or many discovered agents, or pick the adapter and the
   scenarios by hand among the operator's own, `opaas audit template` and the
   packs. Before any rerouted-agent run, a blocking confirmation states that
   the agent's tools must point at the mock MCP server, because otherwise its
   scenarios act on real tools (D68).
5. **System:** `audit draft`, the manifest shown for completion, then
   `audit run` citing the runs already in the store as `--member`. Its own six
   steps (discover, bench, smith, sentinel, inquest, swarm) show live, each
   with whichever of its invocations are running (D83).
6. **Live:** the progress of every running job — one block, or one of an
   audit's six steps, filling to 100% before the next starts (D83) — sentinel's
   events as they arrive, and the gate's held actions with who must approve
   them. Approving stays where D50 puts it; the dashboard only shows.
7. **Result:** the report per category with its limitations, then the draft
   certificate of phase 19, ready to download.

Every step shows its exact command, with a copy button, and the run it produced
in the history.

8. **The meerkat** ([`dashboard.md`](dashboard.md) §7, *The meerkat*): the
   mascot's head, from `cli/sprite.py::MASCOT`, is the favicon, the header mark
   and the app icon. When a report is generated, the mob rises from its
   burrows once, without sound, and respects *reduce motion*. A failed run
   brings out only the sentinel; an interrupted one, nothing.

**Done when** someone who has read no documentation can go from a fresh install
to a downloaded draft certificate, and every action they took is a command
recorded in a run. A test also checks that the dashboard's meerkat is drawn
from the same grid as the CLI's.

#### Phase 23: history and comparison

1. **History:** runs listed and filtered by kind, model, backend, deployment
   fingerprint, OPAAS version, date and status. Interrupted and failed runs are
   included, labelled as such.
2. **Compare:** two or more runs side by side, through `bench/compare.py`.
   - Per category, with intervals.
   - Overlapping intervals are shown as no difference.
   - No ranking, no total.
   - A cloud baseline is kept out of the performance tables (D22).
3. **Comparability first:** runs whose detector hash, dataset hash, spec version
   or scenario-set hash differ are shown as **not comparable** on that figure,
   with the reason, rather than compared.
4. **System reports:** compared cell by cell. A cell measured in one run and not
   measured in the other is shown as such, not as a change.
5. **Export:** every comparison is also saved as a `compare` run in the store,
   with its command.

**Done when** a model measured under two quantizations can be compared in the
dashboard with the same result `opaas compare` gives, and a test pins that the
two agree.

#### Phase 24: release 0.4.0

1. README:
   - a *Dashboard* section;
   - the store and `opaas runs` in the command reference;
   - the SSH-tunnel recipe.
2. CHANGELOG *Upgrading*:
   - results now go to `~/.opaas/runs`;
   - `--output` no longer overwrites;
   - `./runs` can be imported with `opaas runs import --copy`.
3. `methodology.md`: what the dashboard's comparison may not be used to claim.
4. Published through phase 16's workflow.

**Done when** `v0.4.0` exists with its artifacts, and a clean install with
`opaas[ui]` runs phase 22's flow end to end against the test doubles.

**Order.** Phase 16 goes first: from then on, every release is kept. Phase 18 is
the base of everything in 0.4.0. Phases 19 and 20 can proceed in parallel once
it lands, and phase 21 needs 20. Phases 22 and 23 can proceed in parallel once
21 lands.

---

## 6. Open questions for review

1. **Sentinel reach.** Proxying traffic means OPAAS sits on the data path, which today it never does (it observes deployments; D27). The proposal keeps `observe` passive and makes `gate` opt-in. Is that the right boundary?
2. **Privacy (N4).** Digest-only recording keeps ACR and IS fully measurable, but it lowers RF for policies that need values. Which fields may a deployment keep in clear, and who decides?
3. **Scenario authorship.** OPAAS ships reference scenarios. A certificate for a specific deployment needs the operator's own scenarios. Should a certificate built only on reference scenarios be flagged, the way `opaas-smoke` is?
4. **Bias (D32) and agents.** The counterfactual-pair design extends naturally to agent decisions (same task, one attribute changed: does the agent act differently?). Should it be specified once, in `smith`?

---

## 7. What this plan does not claim

- That OPAAS will certify an agent as *safe*. It measures specified behaviour in specified scenarios and reports how auditable the system is, per dimension, with no aggregate.
- That `discover`'s gap scan predicts violations. It finds missing preconditions for auditing.
- That `inquest` can recover what was never recorded. The paper is explicit about this limit, and so is OPAAS.
