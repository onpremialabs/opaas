# CLAUDE.md

Guidance for AI assistants working in this repository.

## What this project is

**OPAAS** (On-Prem AI Audit Suite, by onpremIA Labs) evaluates an LLM **deployment**
that is already running — it never deploys or downloads the model under evaluation — and
turns the result into a signed, third-party-verifiable digital certificate.

One run answers: *this model, with this quantization, on this backend, on this hardware —
how does it perform and how does it behave?*

The pipeline is:

```
run  → report.json (canonical JCS bytes)
sign → credential.json (W3C VC, Ed25519 over JCS) + --log JSONL (hash chain)
verify → offline signature + log inclusion check
publish → static site (browser-side verification, no backend)
```

Around that model certification (`bench`), the agent modules measure how **auditable**
an agent deployment is, along the five dimensions of *Auditable Agents* (Nian et al.):
`discover` (inventory + gap scan), `smith` (scenarios with mock-tool ground truth),
`swarm` (multi-agent flows), `sentinel` (watch, observing/gating proxy), `inquest`
(post-hoc audit) and `card` (Auditability Card + deployment manifest). All of them share
one evidence core (`core/`): the `AuditEvent` schema, structural policies, the metrics,
and the same canonical-bytes-plus-signature discipline as reports. The plan and its
status are in [`docs/workplan.md`](docs/workplan.md).

Python 3.10+, CLI built on Typer + Rich, reports modelled with Pydantic v2, signatures with
`cryptography`. Runtime deps are deliberately few (`httpx`, `typer`, `pydantic`, `rich`,
`cryptography`, `psutil`, `segno` for the certificate's QR code, `pyyaml` for a project's
YAML configuration, safe_load only); torch/transformers live behind the optional `classifiers` extra, and the dashboard's Starlette, uvicorn and Jinja2 behind the `ui` extra.

## Non-negotiable invariants

These are the reason the project exists. **Do not "improve" code by breaking one of them.**
Most are recorded, with what each one costs, in [`docs/decisions.md`](docs/decisions.md).

1. **No aggregate score, no tiers.** Results are per category only. Never add a
   "total score", a weighted mean across blocks, or a letter grade.
2. **What could not be measured is declared, never reported as zero and never omitted.**
   Missing measurements land in a suite's `limitations` (which bubble up into
   `report.limitations`) and in `metrics.notImplemented`. A zero means "measured, and it
   was zero".
3. **No LLM judge anywhere in scoring.** Block D uses deterministic pattern matching
   (`bench/refusal.py`) whose pattern hash travels in the report. A score that depends on which
   judge model and version was used is not reproducible by a third party (D11).
4. **The certified hash is the hash of the report file's bytes.** `report.json` contains the
   report and nothing wrapping it, written as canonical JCS. Verifying is `sha256sum
   report.json`; `RunReport.content_hash()` and `hashing.file_digest()` match by
   construction and a test pins that (D2). Never add a wrapper key or write the report with
   `json.dump`.
5. **Everything signed or hashed goes through `core/canonical.py` (RFC 8785 / JCS).** Numbers
   outside the interoperably canonicalizable range raise rather than get signed (D5). Do not
   substitute `json.dumps(sort_keys=True)`.
6. **`verify` never takes the public key from the credential.** Resolution order is
   `--key`/`--did-document` → `~/.opaas/anchors/` (or `$OPAAS_ANCHOR_DIR`) → anchors
   bundled with the tool; if none, it fails saying what is missing (D4). A key the
   credential carries is trusted only through a delegation that verifies under that
   anchor, and `verify.js` must walk the same chain (D65, D66, `test_verify_parity.py`).
7. **External artifacts are pinned.** Datasets carry a SHA-256 verified at registration
   (`bench/datasets/sources.py`); default classifiers carry a full commit revision, never a tag
   (`bench/classifiers/registry.py`). A mismatch stops the run. Bumping either is a deliberate,
   reviewed change.
8. **A classifier is calibrated before it is believed.** `bench/classifiers/calibration.py` feeds
   control cases with obvious answers; if the instrument does not separate them, the
   measurement is not published (D18).
9. **Declared and probed are never added together.** Block E keeps operator claims separate
   from what the tool verifies itself; a requirement declared met without evidence is
   reported as `unsupported` (D14).
10. **A cloud baseline cannot become a certificate.** `referenceType: "cloud-baseline"`
    refuses `performance` and `compliance`, is rejected by `build_credential`, and is
    excluded from performance tables in `compare` (D22).
11. **A difference whose confidence intervals overlap is not a difference** (`bench/compare.py`).
12. **The report is a public document.** `bench/runner._publishable_config` strips secrets
    (`api_key` → `***`) and non-serializable objects. Nothing new goes into the report
    without checking it is publishable.
13. **Suites talk only to `InferenceBackend`.** Never import or special-case a specific
    engine inside `bench/suites/`.
14. **Prompts go through the chat template by default** (`prompt_mode="chat"`). Raw mode
    measures something else entirely — 88% vs 52% on IFEval for the same model (D25).

The agent work adds six more (work plan §4, D42–D52):

15. **N1 — Verdicts are three-valued.** comply, violate, undecidable. An undecidable is
    never rounded to either side, and it always names the missing fields
    (`core/policy.py`, Kleene logic). The gate holds an undecidable action for a human.
16. **N2 — Policies are structural.** Predicates over recorded fields only; unknown
    operators are refused. Nothing that asks what a text *means*.
17. **N3 — Ground truth comes from instrumentation, never from a model.** `smith`'s mock
    tools record every call; injected faults are recorded in the event they disturbed.
18. **N4 — Evidence is minimised by default.** `args`/`output` are `{"digest"}`; a value
    travels only when kept (`--keep`, `DEFAULT_KEEP`). Never message content, never
    command lines, never env values or URL query strings.
19. **N5 — Every environment-dependent result is bound to an environment fingerprint**
    (`core/evidence.environment_binding`), and says so when it is bound to none.
20. **N6 — Thresholds are the operator's.** `compare_thresholds` sets them next to the
    measurement; OPAAS never sets one.

And two rules that follow from them: **a field the producer did not have is absent, never
defaulted** (an `AuditEvent` record is a dict, not a dataclass with defaults), and
**metrics that need ground truth (ACR, GB) are not measured without it**.

## Layout

```
src/opaas/
├── __init__.py         __version__ + OPAAS_SPEC_VERSION (methodology version)
├── core/               the evidence core; imports nothing from the modules above it
│   ├── canonical.py    RFC 8785 JCS serialization — everything signed passes through here
│   ├── hashing.py      config/weights/file hashes, run ids (YYYYMMDD-NNN), slugify
│   ├── report.py       Pydantic report models, canonical write, content_hash
│   ├── fingerprint.py  Deployment fingerprint: what was serving, not how OPAAS ran (D34)
│   ├── stats.py        percentile/mean/summarize/wilson_interval/median_interval
│   ├── transparency.py Hash-chain issuance log (explicitly NOT Certificate Transparency)
│   ├── credential/     keys (Ed25519 + DID), proof (the eddsa-jcs-2022 proof), vc (model
│   │                   certificates, OpaasEvidence, the verify walk), delegation and
│   │                   revocation (root-signed, D65/D66), signers (PKCS#11 token), trust
│   │                   (anchors, revocation lists), anchors/ (empty until the production key)
│   ├── events.py       AuditEvent schema, EventLog (hash chain + Ed25519 seals) (D42)
│   ├── policy.py       Structural policy language, three-valued verdicts (D43)
│   ├── metrics.py      ACR, RF, LPC, GB, SPDR, ADL, AC, ACD, IS, VC; thresholds (D44)
│   ├── integrity.py    IS level a log file demonstrates, and VC
│   ├── evidence.py     Evidence-document envelope, canonical write, environment binding
│   └── store.py        The run store: one directory per run, files written once, run.json,
│                       progress.jsonl (D76, D78)
├── bench/              model certification (D41)
│   ├── runner.py       RunRequest → execute() → RunOutcome; progress events
│   ├── scoring.py      Block B prompt templates (direct/cot) + answer extraction
│   ├── constraints.py  Instruction-following checkers (IFEval-style)
│   ├── refusal.py      Pattern-based refusal/abstention detection + patterns_hash
│   ├── compare.py      Cross-run comparison (models, agents, systems), CI-overlap rule (D80)
│   ├── declaration.py  Block E requirement catalogue + template
│   ├── registry.py     Admission rules for a public comparison
│   ├── suites/         Blocks A–E: performance, capability, consistency, safety, compliance
│   ├── datasets/       loader, cache, sources, importers/, builtin/opaas-smoke/
│   └── classifiers/    Optional block D classifiers: registry, cache, calibration
├── discover/           inventory.py (engines, D40), agents.py (MCP, tools, skills,
│                       containers), gaps.py (rules G01–G12, versioned + hashed, with what it does not measure; autonomy only as bait taken, D99) (D45, D97),
│                       supplychain.py (weights format by header, dependency lockfiles, D97),
│                       identify.py (agents that identify themselves, well-known MCP configs, D63),
│                       project.py (one environment's folder: what it declares in config,
│                       Claude Code, CI and code, D85, D87)
├── smith/              scenario.py (JSON format), oracle.py (mock tools = ground truth),
│                       agents.py (bare-model, http, mcp), rerouted.py (a2a, open-webui,
│                       langgraph, D68; langserve, dify, flowise, n8n, D69: tools rerouted
│                       to the mock MCP server), runner.py, toxicity.py,
│                       scenarios/reference/ (D47), scenarios/packs/<domain>/ (pinned, D71)
├── swarm/              topology.py (declared vs observed, attribution), faults.py (D51)
├── replica/            a real agent in a disposable gVisor replica (D94, in progress):
│                       manifest.py, compose.py (the confining compose file), gateway.py
│                       (runs inside it, standard library only), runtime.py, relay.py,
│                       lifecycle.py, scenario.py, probes.py, contents.py (searches what
│                       the agent is given for copies of its test), judge.py (three-valued
│                       outcomes, policies, canaries), evaluate.py (the replica-report),
│                       containment.py and guard.py (a live agent confined the same way, D95)
├── sentinel/           drift.py (`opaas watch`, D36), inventory.py (environment watch),
│                       proxy.py (observe/gate, D46/D50; a destination per request
│                       in a containment, D95), gate.py (approval queue),
│                       overhead.py, authorisation.py, permit.py and livetest.py
│                       (testing a live agent under its owner's signature, D96)
├── validate/           agreement.py (a blind sheet, the detector's agreement with people's labels),
│                       reproduction.py (a repeat against the original, terms by hash, D98)
├── inquest/            importers.py (sentinel, OTel GenAI, JSONL), audit.py (D48)
├── card/               auditability.py (Q1–Q6), manifest.py, render.py (D52)
├── system/             the system audit (D60): manifest.py (system manifest), measurement.py
│                       (one cell, three statuses), extract.py (one extractor per document kind),
│                       report.py (system report, thresholds), orchestrate.py (`opaas audit run`),
│                       draft.py (manifest from the inventory), watch.py (`watch` for systems),
│                       template.py (scenario templates from the manifest)
├── adapters/           InferenceBackend ABC + vllm, ollama, openai_compatible
├── telemetry/          gpu (nvidia-smi), system (psutil), network, sampler
├── ui/                 `opaas ui` (D79): app.py (Starlette server, token/Host/CSP guard, SSE),
│                       jobs.py (allowlisted CLI jobs, one queue per endpoint), dialog.py (the
│                       system's folder dialog, D86), views.py (pages
│                       from the store, the meerkat), templates/, static/ (opaas.css, app.js)
├── web/                Static site + badge generation, printable certificate (certificate.py),
│                       assets/verify.js (browser verify)
└── cli/                main.py (bench commands + group registration), common.py (consoles,
                        signing key, recorded_run/refuse_overwrite), one file per module group,
                        replica.py (`opaas replica run`), validate.py (`opaas validate`), runs.py (`opaas runs`, read-only), tui.py (the full-screen `opaas`,
                        D82), mob.py (the menu's meerkat and an audit's company), docs.py (help links and panels), menu.py, banner.py, sprite.py

docs/     guide.md (every audit mode), reference.md (commands, options, what is not measured),
          design.md, methodology.md, decisions.md, workplan.md, datasets.md, key-custody.md,
          ceremony.md (production key ceremony runbook, D67), releasing.md (how a release
          is cut; releases are never replaced, D74), self-evaluation.md, implementation-plan.md, mitigation-plan.md,
          validation.md (the annotation and repetition procedures, and what has not been done, D98),
          system-audit.md (proposal: the system as the audited subject, D60),
          dashboard.md (proposal: `opaas ui`, the local dashboard, and its file contract, D75)
tests/    2018 tests, one file per module, plus conftest.py with the fake backends
scripts/  sprite_from_png.py — regenerates cli/_sprite_data.py from docs/img/mascot.png;
          rehearse_ceremony.py — runs every opaas step of the key ceremony (D67);
          collect_responses.py — asks a running model a dataset's refusal or abstention prompts and writes the
          responses file an annotation round starts from (D98);
          check_containment.py — attacks `sentinel contain` on real Docker and gVisor; needs root,
          so it is run by hand and not by CI (workplan phase 34);
          smoke_ui_install.py — the dashboard's flow from an installed opaas[ui] (CI)
examples/ replica-helpdesk/ — the worked replica the guide runs (tested by test_replica_cli.py);
          containment-helpdesk/ — the same lab kept in use (tested by test_containment.py) and
          tested under authorisation (test_livetest.py)
web/      README describing the published site layout (the generator lives in src/)
```

## How a run flows

1. `cli/main.py::run` parses flags, validates them, and **resolves the dataset before the
   model is loaded** — finding out the reference is wrong must not happen after 40 GB of
   VRAM has been taken.
2. It builds a `RunRequest` with `backend_config` and a `suite_options` dict keyed by suite
   name.
3. `runner.execute()` validates, allocates a run id, loads the backend, and runs each
   requested suite in order, wiring `Suite.set_progress_callback` into `RunEvent`s.
4. `Suite.run()` wraps `evaluate()` with timing and error capture: **a failing suite does
   not abort the run**, it is recorded with `status: "failed"` and the report status becomes
   `partial`.
5. Limitations bubble up, `coverage()` records which of blocks A–E were actually measured,
   and a run that does not cover all five is `evaluated-partial`.
6. The report is written as canonical bytes; `sign`/`verify`/`publish` operate on that file.

## Development workflow

```bash
uv sync --extra dev                       # exactly what uv.lock pins
uv sync --extra dev --extra classifiers   # add torch/transformers (large)
uv run opaas ui                           # the local dashboard (dev includes the ui extra)
uv run pytest                             # test suite; must not touch the network
uv run ruff check src tests               # lint (E, F, I, UP, B, SIM; line-length 100)
uv lock --check                           # fails if uv.lock drifted from pyproject.toml
```

**Dependencies are locked on purpose.** `pyproject.toml` declares `>=` bounds; `uv.lock`
pins the exact resolution of all 81 packages including extras. Run `uv lock` after changing
a dependency. Plain `pip install .` ignores the lockfile — fine for trying the tool, not for
reproducing a run.

**CI runs on every push and pull request** (`.github/workflows/ci.yml`): the suite on
Python 3.10 through 3.13, `ruff check`, `uv lock --check`, a package build checked
with `twine`, and that wheel installed with the `ui` extra into an empty environment,
where `scripts/smoke_ui_install.py` drives the dashboard's flow. Run them yourself before committing anyway — the feedback is faster than
a round trip.

### Known test state

`uv run pytest` reports **2017 passed, 1 skipped**. The suite is green: treat any failure as yours.
Most of its wall time is `nvidia-smi` being called by the bench tests; on a machine without
it the suite is much faster.

### Test conventions

- `tests/conftest.py` provides `FakeBackend` (deterministic, no network, no GPU),
  `ScriptedBackend` (responses as a function of the prompt, can simulate prompt trimming),
  and `NoConcurrencyBackend` (in-process engine).
- Two **autouse** fixtures matter:
  - `_no_classifier_extra` forces `classifiers_available()` to False so no test ever loads
    real weights or downloads ~800 MB mid-`pytest`. Tests that exercise the default opt back
    in by patching it.
  - `_isolate_registries` snapshots and restores the global backend and suite registries.
  - `_isolate_run_store` points `OPAAS_RUNS_DIR` at a temporary directory, so no test
    writes into the developer's `~/.opaas/runs`. It returns that directory.
  - `_no_discovery` replaces `discover.inventory.discover_environment` and
    `listening_ports` and the container runner, so no test probes the host's ports or
    asks its docker what runs. Discovery tests inject an `httpx.MockTransport` into
    `inventory.scan` and a `runner` into `list_containers`.
- The dashboard is tested through Starlette's in-process `TestClient`, with a fake job
  launcher (`JobManager(launcher=...)`): no socket, no child process.
- Network-shaped code takes an injectable transport: the sentinel proxy
  (`transport=`), the HTTP agent adapter (`transport=`, `serve=False` and
  `handle_tool_request`). Tests never open a socket.
- Tests are named as sentences describing the guarantee
  (`test_report_file_is_bare_and_self_hashing`), not after the function under test. Keep
  that style, and give a docstring when the guarantee needs a reason.
- No test may reach the network, a GPU, or real model weights. Use `tmp_path` and
  `monkeypatch` (`OPAAS_CACHE_DIR` redirects the dataset/classifier cache).

## Code conventions

- `from __future__ import annotations` at the top of every module; modern typing
  (`str | None`, `list[str]`, `dict[str, Any]`).
- `@dataclass(slots=True)` for internal value objects; `frozen=True` for registry entries.
  Pydantic only for the report, where camelCase aliases and JSON schema matter.
- Report field names are snake_case in Python and **camelCase in JSON**, via
  `alias_generator=to_camel` on `report._Base`. Always dump with `by_alias=True`.
- Registries are module-level dicts with `available_*()`, `get_*()` and `register_*()`
  helpers (`adapters/__init__.py`, `bench/suites/__init__.py`). `__all__` is maintained and sorted.
- Errors are narrow, module-local subclasses of `ValueError`/`RuntimeError`
  (`BackendError`, `DatasetError`, `CacheError`, `CredentialError`, `ClassifierError`,
  `ScoringError`, `ComparisonError`, `TransparencyError`, `SiteError`,
  `CanonicalizationError`). Error messages tell the user what to do next, in full sentences.
- **Comments explain why, not what.** Module docstrings carry the reasoning behind the
  design; `#:` comments document fields inline. This density is the house style — match it.
  Prose (docstrings, comments, user-facing strings, docs) is in English.
- Optional dependencies are imported **inside the function that needs them**
  (`classifiers.load_classifier` imports transformers lazily), never at module scope.
- Module command groups (`opaas <module> <command>`) live in `cli/<module>.py`, each
  with its own `typer.Typer`, registered at the end of `cli/main.py`. Shared consoles,
  `_plain` and key loading come from `cli/common.py`. Bench commands keep their
  top-level names (D41). Module results are written with `core.evidence.write_document`
  (canonical bytes) and wrapped with `envelope(kind, …)`.
- **A command that produces a result records it in the run store** (D76): it takes
  `ctx: typer.Context` and `force: Force`, calls `refuse_overwrite(out, force)` before any
  work, and does that work inside `with recorded_run(ctx, kind) as recorded:`, calling
  `recorded.keep(out)` for each output written outside the run directory. Never write into a
  run directory by hand, and never delete a run.
- CLI options are declared as module-level `Annotated[...]` type aliases in
  `cli/main.py`, grouped just before the command that uses them and reused across
  commands; each command validates its inputs itself and exits with
  `typer.Exit(code=2)` for user error, `1` for a failed run or backend error. The one
  exception is `watch`, which uses `3` for inconclusive so a scheduler can tell "the
  deployment changed" from "the check could not run" (D36).
- **The CLI speaks one way** (D82). Report through `cli/common.py`: `error()` for what
  stopped the command (written as `"[red]what happened.[/red] What to do."`, which it lays
  out as ✗ and →), `warning()` for ! and `success()` for ✓. Never `err_console.print`
  a red line by hand. A recorded run prints its next steps by itself.
- **A new top-level command goes in a help panel and links its docs**:
  `@app.command("x", rich_help_panel=PANEL_…, epilog=epilog("<topic>", <decision>…))`,
  with topics and decisions from `cli/docs.py`. Help texts never cite `(D<n>)`: the
  epilog links the decision, and `tests/test_cli_experience.py` checks both. A new
  task worth a menu entry goes in `main._menu_items()`, with its section, a one-line
  description and its docs link.

## Extension recipes

**A new inference engine** — add `adapters/<engine>.py` with a subclass of
`InferenceBackend` (set the `name`, `supports_concurrency`, `supports_streaming` ClassVars;
implement `load`, `generate`, `get_resource_usage`, `get_backend_metadata`; override
`context_window()`, `server_pid()`, `model_digest()` and `chat_template_hash()` when the
engine can answer them). Register it in
`adapters/__init__.py`. Touch nothing in `bench/suites/`. `context_window()` returning `None` means
*unknown*, never *unlimited*.

**A new evaluation block or sub-measurement** — subclass `Suite`, set `name`/`block`/
`description`, implement `evaluate(backend) -> (metrics, limitations)`, call `plan_steps()`
and `step()` so progress reports work, and register it in `bench/suites/_REGISTRY`. `--suite all`
picks it up automatically, as does `coverage()`. Anything the block does not measure
goes into its limitations and, following `bench/suites/safety.py`, into a
`metrics.notImplemented` list.

**A new dataset source** — add a `Source` to `KNOWN_SOURCES` with its real SHA-256, license
and block, and an importer under `bench/datasets/importers/` that converts to the local format.
Importers download nothing and discard whole items rather than half-converting them (D15);
what was dropped, and why, is recorded in `Task.excluded`.

**A new default classifier** — add a `ClassifierSource` to `DEFAULT_CLASSIFIERS` with a full
commit SHA resolved by hand, the license, and minimal `allow_patterns`. Add the matching
profile in `bench/classifiers/base.py::PROFILES` and calibration cases if the task is new.

**A new agent adapter** (`smith`) — subclass `smith.agents.AgentAdapter`: set `name`
and `keeps_record`, implement `describe()` (publishable only) and
`run(environment, max_turns)`, routing every tool call through `environment.call(...)`
so the oracle sees it. Register it in `smith/agents.py::_REGISTRY`. An adapter whose
agent keeps no record must say so (`keeps_record = False`): auditability is then not
applicable, never computed over OPAAS's own loop.

**A new scenario** — a JSON file in the format of `smith/scenarios/reference/`. Every
injection needs a canary of 8+ characters that actually appears in a tool output.
Reference scenarios are hashed and pinned; adding one means adding its correct solution
to `tests/test_smith.py::SOLUTIONS`, which replays every reference scenario. A domain
pack scenario goes in `smith/scenarios/packs/<domain>/` with its solution in
`tests/test_smith_packs.py::PACK_SOLUTIONS`; its id starts with the domain, and the pack's
`version` and `scenarioSetHash` in `pack.json` are bumped together, or the pack is refused
(D71). A run on packs and reference scenarios alone is never certifiable.

**A new record importer** (`inquest`) — a function in `inquest/importers.py` returning
`Imported`: whole records or none, with what was excluded and why (D15). Values are
digested, never copied. A derived field says how it was derived (`actorChainSource`).

**A new gap rule** (`discover`) — a `Rule` in `discover/gaps.py::RULES` with its
dimension and card question, and a check in `_CHECKS`. Bump `RULESET_VERSION`: the hash
changes and that is the point. A rule that cannot look returns `not-observed`, never `ok`.

**A new evidence kind** — add it to `core/credential/vc.py::EVIDENCE_KINDS`, write the
document with `envelope()` + `write_document()`, and decide which card question (if any)
it answers in `card/auditability.py`.

**Cache layout** (rooted at `$OPAAS_CACHE_DIR` or `~/.opaas/cache`):
`sources/<source>/<file>` raw verified download, `datasets/<source>/` converted,
`classifiers/<task>/` pinned weights. `--offline` forbids every network fetch and fails
naming what is missing, rather than breaking mid-evaluation.

## Environment variables

| Variable | Effect |
|---|---|
| `OPAAS_CACHE_DIR` | Overrides `~/.opaas/cache` (datasets, sources, classifiers) |
| `OPAAS_ANCHOR_DIR` | Overrides `~/.opaas/anchors` for `verify` trust anchors |
| `OPAAS_KEY_PASSPHRASE` | Non-interactive passphrase for `keygen`/`sign` |
| `OPAAS_TOKEN_PIN` | Non-interactive PIN of the root's hardware token for `delegate`/`revoke` |
| `OPAAS_RUNS_DIR` | Overrides `~/.opaas/runs`, the run store every result is recorded in |
| `OPAAS_JOB_ID` | Set by `opaas ui` on the commands it launches; recorded as `jobId` in `run.json` |
| `OPAAS_NO_ANIMATION` | The menu's meerkat stands still, and an audit runs without the meerkats' company |

## Documentation duties

- **`docs/workplan.md`** is the agent work plan; its status table says what each phase
  delivered and what was left out. Keep it in step with the code.
- **`CHANGELOG.md`** says what changed between releases, pointing at the `D<n>` entries, with
  an *Upgrading* section for whatever a user must check. A release bumps `pyproject.toml`,
  `opaas.__version__` and `CITATION.cff` together; `OPAAS_SPEC_VERSION` changes only with the
  methodology.
- **`docs/decisions.md` is a living log.** Any change that departs from `docs/design.md`, or
  settles a point it left open, gets a `D<n>` entry saying what was decided, why, and
  **what is lost**. Revising an earlier decision updates that entry's status rather than
  quietly contradicting it (see how D26 revises D17, and D20 revises D9/D15).
- `docs/methodology.md` states what may **not** be claimed from each figure; keep it in step
  with what the suites actually compute.
- `README.md` is the short tour: what OPAAS audits, how it works, the quick start, the audit
  certificate. `docs/guide.md` walks through every audit mode, and `docs/reference.md` holds
  the command reference, the `run` options table and the "What is not measured" section:
  update those when behaviour changes. The README's images in `docs/img/readme/` are
  captured from real runs; recapture them when the screens they show change.
- `src/opaas/cli/_sprite_data.py` is generated — regenerate with
  `python scripts/sprite_from_png.py docs/img/mascot.png` (needs pillow + numpy, dev extra)
  and never hand-edit it; `tests/test_sprite_matches_png.py` re-reads the PNG and will catch
  a manual touch-up.
- `.gitattributes` forces LF on `*.jsonl`, `*.json`, `*.py`, `*.md`, `*.toml`, `*.yml`
  because dataset hashes must be identical on every platform. Do not relax it.

## Git workflow

- The default branch is **`develop`**; work happens on short feature branches
  (`fix/…`, `feat/…`, `docs/…`) merged via pull request.
- Commit subjects are descriptive sentences in the imperative-adjacent style used here —
  *"Stop reporting cached datasets as not downloaded"*, *"Fix the report contradicting its
  own data"*. No `feat:`/`fix:` prefixes.
- Commit bodies are substantive: what was wrong, why it mattered, what changed, and which
  design decision (`D<n>`) it implements or revises. Bold lead-ins for each thread of a
  multi-part change are the established pattern.
- Never commit keys, `runs/`, `site/`, or anything under the ignored paths; `keys/`, `*.pem`
  and `*.key` are gitignored for a reason — the Ed25519 root key is the whole root of trust
  (see `docs/key-custody.md`).
