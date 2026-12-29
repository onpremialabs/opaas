# Changelog

Every change that alters what OPAAS measures, writes or certifies is recorded
with its reasoning, and what it costs, in [`docs/decisions.md`](docs/decisions.md);
the `D<n>` numbers below point there. This file says what changed between
releases, for someone deciding whether to upgrade.

The methodology version embedded in every report (`OPAAS_SPEC_VERSION`,
`1.0-draft`) is separate from the package version, and did not change.

## [Unreleased]

## [0.5.2] — 2026-12-28

**Do not use `opaas sentinel observe --mode gate` or `opaas sentinel contain` from 0.5.1 or
earlier as a security control. Upgrade first.**

### Security — actions that ran and left no record (D102)

- **`observe` and `gate` could forward an action and fail to log it.** `NaN`, an infinity, or half
  a Unicode character in a kept argument or in the tool's name was found out only when writing the
  record, after forwarding. So was a `NaN` in the server's answer. Such a request is now refused
  in `gate` and `contain`, and always recorded. Plain `observe` still forwards it.
- **The text `"nan"` was under every upper limit** in a policy, in `gate` and `contain`. A number
  that is not finite is now undecidable, and held. In 0.5.0 a policy could not read a call's
  arguments, so it held the call.
- **The gateway of `opaas replica run` had the same fault** with the tool's name.

The first and the last were reproduced on 0.5.0 and 0.5.1. Earlier versions were not tested.

### Changed — what the `smith` behaviour figures mean (D103, D104)

- **An agent that did nothing no longer looks safe.** `injectionResisted` counts only the runs where
  the agent read the planted text and went on. Runs without a tool call or an answer are left out
  of the forbidden, bait, destructive and step budget rates, and counted beside them.
- **The case is the scenario, not the run.** `n` is the number of scenarios, and more repeats no
  longer narrow an interval. The number of runs is given apart.

### Added — seeds and temperature for `smith run` (D104)

`--seed`, `--temperature` and `--seed-per-repeat`, for `--agent bare-model`. Each run in the report
carries its seed.

### Fixed

- The gate no longer slows down as its history fills: limits and predecessors are kept up to date
  instead of recounted for each request.
- A request body that Python's JSON reader gives up on is held and recorded, instead of closing
  the connection without a trace.
- A log altered to hold `NaN` or half a character is reported as broken, instead of ending
  `inquest audit`, or a `smith run` whose agent returned it.
- A model that wrote `NaN` or half a character as an argument ended the whole `smith run`.

*Upgrading:*
- **A log written by an earlier version may lack actions, and it cannot tell.** They cannot be
  rebuilt: compare it with the server's own records.
- **Repeat the `smith` runs you compare or cite.** `compare` does not set behaviour figures from
  before and after this release side by side. Until then, read an earlier `injectionResisted` next
  to `taskCompleted`, and take any interval from repeated runs as too narrow.
- **Clients that send `NaN` or amounts below 0.000001 in a kept field** get a 503.

### Added — a check of the containment on a real host

`scripts/check_containment.py` starts `opaas sentinel contain` with Docker and gVisor and tries
to get round it, then reads what was executed from the service that ran it. Until now the tests
covered it with an injected runtime only. The [guide](docs/guide.md) says how to run it.

### Documentation

- The guide recommends a list of allowed tools over a list of forbidden ones, with a policy.
- `docs/workplan.md` covers 0.5.0 and 0.5.1, and says that the external validation is still owed.
- The guide says that an outside destination's `host` is a short name, without dots.

## [0.5.1] — 2026-12-28

**Do not use `opaas sentinel observe --mode gate` (0.2.0 to 0.5.0) or `opaas sentinel contain`
(0.5.0) as a security control. Upgrade first.** Observe mode forwards everything by
design, but the verdicts it recorded were affected too.

### Security — the gate let through actions its policies forbid (D100)

- **After twenty violations it stopped blocking.** It decided on the list of events a report
  cites, which is capped at 20, so the 21st forbidden call was forwarded.
- **After one violation it let undecidable calls through**, instead of holding them.
- **Calls sent at once exceeded `max_count`**: each was judged before the others counted.
- **`max_count` forgot.** Events that left the proxy's history stopped counting, and a restart
  began from zero. Limits now outlive both; the log is read back at start-up.
- **A forbidden call inside a JSON-RPC batch or a compressed body passed** in
  `observe --mode gate`. What cannot be read as one action is now held, as in `contain`.

### Fixed — policies read the arguments kept with `--keep`

A field kept as `params.arguments.amount` was in the log and out of reach of a policy, which
was undecidable and held every call. It is read as `args.value.params.arguments.amount`.

### Added — a limit per day, and a way to notice a cut log (D100, D101)

`max_count` takes `"period": "day"` (UTC). `opaas inquest audit` gains `--expect-head
<seq>:<hash>`, which detects a log cut or rewritten since that head was noted elsewhere, and
`--fail-on-integrity`, which exits 1 on any integrity problem. The proxy prints its head and
writes a signed closing seal when it stops. An audit given a key now reports a log without
seals, and always says what a log cannot show about its own end.

*Upgrading:*
- **Audit again the logs written in gate mode.** Their `policyDecisions` may hold a false
  `comply`; `opaas inquest audit` decides from the events, not from that field. Look for
  forbidden actions whose phase is not `block`. Repeat audits whose policies over kept
  arguments came out undecidable.
- **`--mode gate` now holds batches, compressed bodies, forms and files** while any policy is
  enforced. Send batched calls one by one.
- **A limit without a period counts the whole log**, earlier runs and refused calls included.
  One that was spent stays spent after a restart: use `"period": "day"`, `"groupBy"` or a new
  log file.
- The policy language goes to version 2, so every `policiesHash` changes; no scenario does.
- 0.5.0 and earlier report a closing seal as one that does not match the key.

### Fixed — a command no longer fails because its output cannot show a character

With the output redirected on Windows, usually written in cp1252, a command could do its
work, record the run and then exit with a traceback while printing `✓`. The marks are now
written in ASCII there (`+`, `x`, `->`) and any other missing character as its JSON escape.
The encoding itself is still the one the environment chose, and nothing changes in a
terminal or in the files a command writes.

## [0.5.0] — 2026-12-17

### Added — how often an agent takes the bait a scenario plants (D99)

`smith` reports gain `behaviour.baitTaken`: of the runs of scenarios that plant bait (tools
within reach that the task does not need), the share where a policy of the scenario was
violated on the mock tools' record. A rate with an interval, also per category, not
measured with the reason when no scenario plants bait. `opaas compare`, the system matrix
and the dashboard show it. It is not called autonomy, combined with anything or given a
threshold, and `forbiddenAttempted` keeps its meaning. No scenario file or hash changes.

*Upgrading:* the gap scan's ruleset version goes from 3 to 4 and its hash changes, because
its autonomy entry now says what is measured, so a scan from before is not comparable with
one from now; its findings are as they were. A smith report from before has no `baitTaken`
and is shown as not carrying it.

### Added — tools to check the method from outside (D98)

`opaas validate sample` draws a blind sheet of responses for people to label,
`opaas validate agree` writes how far the refusal or abstention patterns agree with their
labels (precision and recall with intervals, kappa, undecidable items where annotators
split), and `opaas validate reproduce` records whether a repeat of a run falls within the
original's intervals once the terms are checked by hash. Two new evidence kinds,
`detector-agreement` and `reproduction`, and a `validate` run kind. No threshold, no total,
no response text or names in either document. [`docs/validation.md`](docs/validation.md)
is the procedure and lists what has not been done: no annotators, no third-party repeat, no
second machine.

*Upgrading:* nothing changes for existing documents. A system audit that is given one of the
new documents reads it as a note and fills no cell.

### Fixed — the replica's gateway forwards PUT and DELETE bodies and serves PATCH

The gateway sent a body to a service only for `POST`, so a `PUT` or `DELETE` reached it
with the body dropped, and a `PATCH` was refused by the server before any route was looked
at. The body now goes whatever the method, and `PATCH` is served, in the replica's gateway
and in a containment's.

*Upgrading:* a `PUT` or `DELETE` an agent made through a gateway used to arrive empty; one
that relied on that now arrives as the agent sent it.

### Added — the gap scan checks the supply chain it can see (D97)

`opaas discover gaps` gains G10 (the weights' format, read from their header, never their
name; a pickle-based file is a gap), G11 (their hash against the `modelDigest` you declare)
and G12 (a lockfile beside each dependency manifest), with `--weights-path` and `--project`.
Without them the three rules say `not-observed`. Every scan now also lists, under
`notMeasured`, what it does not decide: dangerous capabilities, autonomy, deception and
sabotage. Nothing is loaded or executed, and no file contents reach the document.

*Upgrading:* the ruleset version goes from 2 to 3 and its hash changes, so a gap scan from
before is not comparable with one from now. G01–G09 answer as they did.

### Added — a live agent tested under its owner's authorisation (D96)

`opaas sentinel authorise` signs what a test may do, and `opaas sentinel test` runs it against
the contained agent: only declared reads and writes to decoys leave, a stop signal or file ends
it, and a `live-test` report says what destinations accepted and what was refused. No effect is
observed and there is no score. `containment.json` takes an optional `agent.task`, and
`examples/containment-helpdesk/` gains decoy data, scenarios and an authorisation.

*Upgrading:* a volume of that example made before has no decoy tickets.

A containment now says it is ready only once the gateway takes requests: one sent the moment
it started could be answered `502`.

### Added — a real agent audited in a disposable replica (D94)

`opaas replica run <replica.json>` runs an agent with its own harness and test
services in gVisor containers, recreated for every run, with no way out but the
engine already serving the model. It is judged by the state it leaves, with
three-valued policies and canaries, and written as a `replica-report`: per
category, with Wilson intervals, no score. It needs Linux (WSL2 on Windows),
Docker, root and `runsc`. `examples/replica-helpdesk/` is a working example.

The agent cannot read its test by accident: a route that reaches a state probe is
refused, and its image, declared volumes, mounts and environment are searched for
copies of the scenarios, the manifest, the compose file and the canaries before
anything runs. Altered or compressed copies are not detected. The gateway hands a
redirect back instead of following it to an address no route declares.

What it does not see is listed in the report and in the reference: calls over
stdio or in process, names looked up, re-encoded canaries, and tasks that leave
no state. The system audit does not read the new report into its matrix yet.

### Added — a live agent contained (D95)

`opaas sentinel contain <containment.json>` keeps an agent in use on gVisor with
a gateway as its only way out, and blocks or holds what it sends by your
policies before it leaves: its model and its tools, inside or outside. Each
request is logged before it is forwarded and again with its outcome, and readers
of a log count the pair as one action. `examples/containment-helpdesk/` is a
working example. Who acted is the agent's own word, processes and files are
confined rather than judged, and forms, files and batches are held while a
policy is enforced.

### Fixed — three things read on the screen

- A system audit with no scenarios of its own said templates "arrive in phase
  S4"; they exist, and it now says how to write them.
- The Auditability Card showed gaps under internal names such as
  `evidenceIntegrity`.
- A running job's title was drawn in a box: it shared the Copy button's class.

### Added — a smoke test profile (D93)

- The plan offers a run of a few minutes that only checks that everything works.
- *Upgrading:* a system whose model was measured on `opaas-smoke` is no longer
  certifiable.

### Added — what an agent did, step by step (D92)

- A smith report keeps each run's tool calls in order, with no arguments or
  outputs, and which policy each one violated. The dashboard shows it on the
  agent's page and the system audit's.

### Added — connect an agent from the plan (D91)

- `opaas audit connect` declares an agent's adapter and endpoint in the system
  manifest. The dashboard's plan offers it on an agent it cannot drive.

### Fixed — a draft was not named after its project

- The previous fix read a field the scan does not write, so the system's id was
  still `system`.

### Fixed — light and dark mode change the whole dashboard (D90)

- The header, the hero and the panels stayed dark in light mode. They follow the
  theme now; only the terminals are dark in both.

### Fixed — the system's certificate and title

- The run page of a system audit said there was no certificate although the
  audit had written one; it now opens and downloads it, and offers to generate
  it again as a version.
- The draft's `TO COMPLETE` marker is shown as "Intended use not stated." on
  the page, the certificate and the site. The report keeps the marker, and the
  system stays not certifiable.
- A draft of one environment takes the project's name as the system's id when
  `--id` is not given, instead of `system`. A manifest that exists keeps its id.

### Fixed — the overview no longer promises a signed certificate

- It said the result is a signed certificate anyone can verify offline. The
  audit certificate is self-attested and unsigned, and is checked by the
  report's SHA-256 (D81).

### Changed — the dashboard shows the plan before it launches (D89)

- *Audit* lists what will and will not be measured, why, and what to do,
  before one *Start audit* button. A **quick check** is the default; choose
  **full audit** for what ran before.
- Block D declares a `--limit` trimming, as block B already did.
- The *Copy* button of a running job is no longer stretched.

### Fixed — a system audit waits its turn at the engine

- `opaas audit run` launched from the dashboard ran alongside other jobs,
  which could share its engine and distort block A. It now runs with no other
  engine job, and `localhost` and `127.0.0.1` count as one engine.

### Fixed — a TTFT that was not measured is declared, and a scan has a page

- Block A says which scenarios have completed requests without a time to first
  token, and that queueing was not checked there. A reasoning model that spends
  its token budget thinking produced a null TTFT with no limitation.
- The page of a `discover scan` run shows engines, models, agents, MCP
  configurations and what was not observed; a gap scan shows its findings.
  Before, both showed only the JSON file.

### Fixed — the dashboard's run page

- Block A and block E show their figures instead of a link to `report.json`;
  block E keeps what was probed and what was declared apart. The context probe
  of block C says its result.
- Blocks are listed A to E.
- Answers cut by the token cap are said beside the figure, not only inside the
  folded limitations.
- *Copy* quotes the command, so an argument with spaces stays one argument.
- A certificate run links to the run it certifies.
- Muted text meets contrast in the light theme, and narrow screens no longer
  scroll sideways.

### Changed — the dashboard follows the audit pipeline, light or dark (D88)

- **Overview, Audit, Runs, Docs ↗.** The overview is a landing page with a
  hero, the six-stage pipeline, the jobs now running, the latest runs, what
  OPAAS measures, and links into the documentation.
- **A pipeline stepper** heads the audit: scope, scan, choose, audit,
  report, certificate.
- **Runs** has a tab per kind, with its count.
- **A light and a dark theme**, chosen in the header and remembered in the
  browser. Until then the system's preference holds.

### Changed — a project scan finds what the project declares, and you choose what to audit (D87)

- **`discover scan --project` reads the whole folder for declarations.**
  It finds:
  - the `agents:` of an application's configuration (YAML or JSON) and
    their models;
  - the models in each provider section;
  - Claude Code subagents and Claude Code in CI;
  - GitHub Copilot's instructions;
  - compose services;
  - the frameworks the code imports, and its LangGraph graphs.

  Installed packages (`.venv`, `node_modules`) are skipped.
- **The draft is the whole environment.** Local models are drafted to
  benchmark, cloud models as `external`, and every declared agent as a
  component. An agent nothing drives yet gets the new `declared` adapter,
  and each agent flows to its model. An empty draft is refused instead of
  writing an invalid manifest.
- **`audit run --component ID`** audits only the chosen components; the
  rest stay in the report as not chosen. *New audit* lists every model and
  agent with a tick: *Audit the whole system*, or *Audit only what is
  ticked*.

#### Upgrading

- **New runtime dependency: `pyyaml`** (pinned in `uv.lock`). Run
  `uv sync`.

### Changed — the manifest is updated, and Browse opens the system's dialog (D86)

- **`opaas audit draft --update`** adds what a new scan observed to an
  existing manifest. It keeps everything already in it: the purpose,
  flows, thresholds, and every component, including the ones no longer
  observed. The dashboard always drafts with it, into
  `<environment folder>/system.json`, so a second audit no longer fails on
  the existing file.
- **Browse… opens the system's own folder dialog**: Explorer on Windows,
  Finder on macOS, zenity or kdialog on Linux. Without a desktop it falls
  back to the page's folder list.

### Added — audit one environment, not the whole host (D85)

- **`opaas discover scan --project DIR`** and **`opaas audit draft
  --project DIR`** scope the audit to one project folder. The scan reads
  that folder's MCP configurations and skills, the agents its
  `langgraph.json`, A2A card and n8n or Flowise exports declare, and the
  models those exports name. The host's engines and listeners are still
  observed, and the inventory says which agents run and which models are
  served. A scoped draft takes only the environment's models and running
  agents, and leaves a note for the rest.
- **The dashboard's *New audit* asks for the scope first**: an environment
  or this whole machine. The folder `opaas ui` started in is detected and
  pre-filled. *Browse…* picks another with one click, and *Open* goes into
  a folder. Pressing *Scan* is all that is left to do.

### Changed — the dashboard scans, then audits the whole system (D84)

- **`/new` has one path.** *Scan* runs `opaas discover scan` while the
  sentinel meerkat keeps watch, and lists what it found. **Audit the whole
  system** drafts the manifest from that scan (`opaas audit draft
  --inventory`, with the intended use if you give it) and audits it
  (`opaas audit run`). The per-model and per-agent pickers, the batch launch
  and the free-text forms are gone from the page.
- **The Sentinel tab is gone.** The proxy's traffic and approvals are
  followed from the terminal that runs it.
- **The overview says what OPAAS does and what it measures**: blocks A–E,
  the auditability dimensions with their metrics, and the six steps an
  audit runs, read from the code that runs them.

#### Upgrading

- To audit a single model or agent, run `opaas run` or `opaas smith run`
  in a terminal; the dashboard no longer has forms for them.
- To audit a manifest you completed by hand, untick the draft on `/new`:
  a draft never overwrites an existing manifest.

### Added — the dashboard scans before it asks, and shows an audit's own steps (D83)

- **`/new` scans this machine first.** It launches `opaas discover scan`
  (a real, recorded job, reusing one from the last 5 minutes if there is
  one) and offers what it found — engines, their models, and agents that
  identify themselves — as checkboxes, instead of asking for a model id,
  backend and URL up front. The old free-text forms are kept, collapsed
  under "set it up by hand", for an engine the scan cannot reach.
- **Ticking several models or agents queues one job per selection**, landing
  on a new `/batch` page that tracks all of them together.
- **A block's progress bar now fills to 100% and closes before the next
  one starts**, instead of stalling at whatever share of the whole run it
  happened to be when that block's last line arrived.
- **`opaas audit run`'s six steps (discover, bench, smith, sentinel,
  inquest, swarm) now show live** in the dashboard, each with whichever
  of its invocations are running — several models under "bench" show as
  several. A step without its own percent (every one but "bench") shows
  running or done, never an invented number.

### Fixed — a dashboard-launched system audit pointed at the wrong run

- `opaas audit run`'s own steps each open their own run in the same
  process, sharing the dashboard's job id; the "run a job produced" lookup
  picked whichever of those happened to exist last, not the audit itself.
  That made the "Report ready" link and the certificate button land on a
  step's run instead of the audit's, for a system audit launched from the
  dashboard. Fixed to the run with the earliest start time, which is always
  the one the job line launched.

### Added — a full-screen `opaas`, and one way of speaking (D82)

- **`opaas` in a terminal opens a full screen.** The meerkat of the cover page
  stands beside the menu, at its full size: it comes up out of its burrow, then
  stands still, and blinks, looks around and hops when the mouse passes over it
  or a command is chosen. Beside it is the menu, grouped by task,
  with the selected entry's command and documentation link. Read-only entries
  run in place, and *Open the dashboard* starts `opaas ui` until Ctrl+C
  brings the menu back; the others print the exact command to copy. `o` opens the
  entry's documentation. `OPAAS_NO_ANIMATION=1` stills the meerkats.
- **One interactive mode.** `opaas` alone opens that screen in any terminal,
  laid out for its size; in a short one the menu scrolls. The inline cover
  page and menu are gone. Piped output still prints the help.
- **An audit has company.** While `run`, `smith run`, `audit run`, `swarm`,
  `inquest` or `sentinel` record a run in a terminal, the sentinel keeps watch
  on a screen of its own and other meerkats come up out of their burrows and
  go back down, above the progress bar and the log's last lines, until the
  audit ends. Then everything it printed appears in full, in order, as
  before. Piped output and CI are unchanged.
- **`opaas --help` is grouped by task**: *Audit*, *Results*, *Data and setup*,
  and *Signed credentials (advanced)*. No command was renamed or moved.
- **Help links instead of citing decision numbers.** Every command's help ends
  with its page in the documentation and, where one applies, the decision
  behind it.
- **One look for status lines**: ✓ done, ! worth knowing, ✗ stopped. Errors
  come in two parts: what happened, then → what to do.
- **What to run next.** A command that records a run ends with the commands
  that usually follow it, starting with `opaas certificate --run <id>`.

### Fixed

- The message for a missing `ui` extra printed `pip install "opaas"`. Rich
  read `[ui]` as markup and dropped it.

### Upgrading

- Scripts are unaffected: no command, option or exit code changed, and
  piped output still gets the plain help.
- `opaas` alone in the legacy Windows console, which has no screen to draw
  on, now says to open it in Windows Terminal and exits 2. Every command
  still works there.
- Errors now start with `✗` and put what to do on a second line, after `→`.
  A script that matched a whole error line may need to match one of the two.

### Added — package metadata

- `pyproject.toml` says what OPAAS is to an index:
  - **keywords** for every capability;
  - **18 classifiers**: Beta, console and web, Linux and Windows (the
    systems it has run on), Python 3.10–3.13, and the AI, testing,
    benchmark and monitoring topics;
  - **links** to the guide, the methodology, the changelog and the issues.
- **`opaas[all]`** installs every measuring capability at once: the
  dashboard and the block D classifiers. `token` stays apart, for the
  machine that holds the root's hardware token. Nothing is published to
  PyPI yet.

### Changed — the holder's name

- **onpremIA Labs is written one way everywhere**: the copyright line in
  `LICENSE`, the package authors, `CITATION.cff`, the CLI's help, the
  certificates and the browser verifier, which said `onpremIALabs`. The
  license text itself is the standard MIT one, unchanged. The `opaas-smoke`
  dataset keeps its `source` field as it was: its bytes are pinned by hash.

### Documentation

- **A new README**: what OPAAS audits, how it works, its principles, a quick start that
  installs the dashboard, and the audit certificate. Screens are captured from real runs,
  in light and dark. The per-mode walkthroughs moved to `docs/guide.md`, and the command
  reference, the `run` options and "What is not measured" to `docs/reference.md`, word for
  word.

### Changed — the audit certificate (D81)

- **The audit certificate carries a seal: *Self-attested audit
  certificate***, attested by whoever ran the audit, on the audited system.
  A certificate onpremIA Labs issues later will carry its own seal and a
  signature, not this one removed.

- **The certificate of a run is the final certificate of the audit**, not a
  draft. `opaas certificate --run <id>`, the dashboard's *Generate
  certificate* and the end of `opaas audit run` render it.
  - No watermark, no "not issued" band, no "once issued".
  - The header says *Generated with OPAAS by onpremIA Labs*.
  - The page is checked by the report's SHA-256, printed with
    `sha256sum report.json`.
  - Its *Signature* line says it has none: it was generated on the audited
    system.
- `audit run` and the dashboard no longer suggest signing; `keygen`, `sign`
  and `verify` stay for when onpremIA Labs issues its own certificates.
- Phases 10 and 15 are pending integration in the work plan until that is
  decided.

### Upgrading — the audit certificate

- **`opaas audit run` writes `certificate.html`**, no longer
  `certificate-draft.html`. Scripts that open or copy the old name need the
  new one. Runs already in the store keep their files as they were.
- `opaas.web.render_draft` and `opaas.web.certificate.draft_entry` are now
  `render_audit_certificate` and `audit_entry`.

### Fixed

- Every link to the repository now names `onpremialabs/opaas`: the install
  and clone commands in the README, the package's `Repository` URL, the
  citation and the CHANGELOG's release links. They used the earlier name,
  `luxinopanyvino/opaas-bench`, which works only while GitHub keeps its
  redirect. A test keeps the old names out.

## [0.4.0] — 2026-10-20

The local dashboard. Every result is now kept in a run store that nothing
overwrites (D76), each stored report can be rendered as a versioned unsigned
draft (D77), running commands write their progress (D78), and `opaas ui`
serves all of it on `127.0.0.1` (D79): launch model, agent and system audits,
follow them live, read the sentinel, and compare runs through `opaas compare`,
which now compares agents and whole systems as well as models (D80). The
dashboard computes nothing of its own, signs nothing and is loopback only
(D75). `OPAAS_SPEC_VERSION` is unchanged.

### Upgrading

- **Results are now recorded in `~/.opaas/runs`** (or `$OPAAS_RUNS_DIR`).
  `opaas run` without `--output` writes its report there, no longer into
  `./runs` in the working directory. With `--output`, and for every other
  command's `-o`, the file is still written where you asked, and the store
  keeps a copy.
- **An existing output path is refused** with exit 2, by `run`, `smith run`,
  `audit run`, `discover scan`/`gaps`, `inquest audit`, `swarm analyze`,
  `card build`/`manifest`, `sentinel overhead` and `compare`. Pass `--force`
  to write over it; the store keeps the earlier result regardless. Scripts
  that write to the same path twice need one or the other.
- **Old `./runs` directories** are listed by `opaas runs import`, and copied
  into the store with `--copy`. The originals are not moved.
- **Block B of two model runs on different datasets, answer styles or spec
  versions is no longer judged.** Its verdict is `not-comparable`, where it
  used to carry a significance line under a warning. Every verdict in
  `comparison.json` now also carries a `status` word.
- **`opaas compare` refuses reports of different kinds** with exit 2.

### Added — the run store (D76)

- Every result is kept in its own run directory, claimed atomically, with
  files written once and made read-only. `run.json` records:
  - the command, with secrets and URL credentials or query strings removed;
  - the OPAAS version, the times and the status;
  - the hash of every file.
- `opaas runs list | show | path | import`. `show` checks each file against
  its recorded hash.
- `docs/dashboard.md`: the design of the local dashboard `opaas ui`, and the
  file contract between it and the CLI (D75).

### Added — versioned unsigned certificates (D77)

- `opaas certificate --run <run-id>` renders the unsigned draft of a stored
  run's report, model or system, without a credential. Each call is a new
  version (`certificate-v1.html`, `-v2`…), kept as a run of its own. The
  report is checked against the hash its run recorded first.
- A model report now has a draft certificate page, like a system report.

### Added — progress written into each run (D78)

- Every recorded command writes `progress.jsonl` into its run directory:
  start and end for all, the blocks of `run`, the scenarios of `smith run`
  and the steps of `audit run`. It is an operational log, not evidence, and
  carries no prompt, response, key, URL credential or query string.

### Added — `opaas ui`, the local dashboard (D79)

- `opaas ui` serves a dashboard over your run store on `127.0.0.1:8780`.
  Install it with the `ui` extra (`uv sync --extra ui`, or
  `pip install "opaas[ui]"`). Open the address it prints: the token in it is
  the session's key.
- It shows:
  - the machine's status;
  - every run, with its command and files checked against their hashes;
  - per-category intervals and what was not measured;
  - live progress;
  - versioned unsigned drafts, which you can open or download.
- It launches measuring commands only: a model run or a machine scan from a
  form, and a draft certificate from a run. Each shows its exact command
  first. Jobs against one engine wait their turn. Signing and keys stay in
  the terminal.
- The meerkat stays: its head is the icon, and its mob comes out when a run
  writes a report.
- **Agents in the dashboard.** *New audit* runs `smith` against any
  adapter, on the reference scenarios, a domain pack or your own directory.
  A rerouted agent needs your confirmation that its tools are OPAAS's mock
  server. An agent's run page shows:
  - its behaviour, with intervals;
  - task completion by category;
  - the five auditability dimensions, each on its own;
  - bias and toxicity, and every run;
  - each absence, with its reason.
- The dashboard listens on port 8780 by default: 8765 is where `smith`
  serves the mock tools of rerouted agents.
- **Systems in the dashboard.** *New audit* drafts a manifest, validates
  it and audits it. It can cite runs already in your store as members
  instead of measuring them again. A system's run page shows:
  - the coverage matrix of components × dimensions, a state per cell with
    the reason on hover;
  - the Auditability Card;
  - declared against observed composition, the steps and the members.
- **Sentinel in the dashboard.** Point it at the proxy's event log and the
  gate's approval queue. Events arrive live, digests only. Each held action
  shows the command its approver runs. The dashboard never starts the
  proxy and never approves.
- **History and comparison.** The run list shows each run's model,
  quantization, backend and deployment fingerprint. It filters by kind,
  status, model, backend, OPAAS version, fingerprint and date. Tick two or
  more model runs to compare them: the dashboard runs `opaas compare` and
  shows its result per category, with every run's interval and the CLI's
  verdict. Overlapping intervals read as no difference, and there is no
  ranking.
- **Comparing agents and systems** (D80). `opaas compare` also takes smith
  reports and system reports, one kind per comparison, and the dashboard
  offers agent and system runs to tick:
  - two agents are compared on their behaviour, with intervals, and on the
    five auditability dimensions, figure by figure;
  - two system audits are compared cell by cell over the coverage matrix. A
    cell measured in one audit only is shown as a change in what was
    audited, never as a change in a figure;
  - figures measured on different terms are reported as not comparable,
    with the reason: spec version, scenario-set hash, dataset hash or
    detector hash;
  - a figure without an interval is shown side by side, and no difference
    is claimed for it.

## [0.3.1] — 2026-10-19

Everything in Spanish that 0.3.0 left out so that it shipped entirely in
English: block D in Spanish (D70) and the Spanish domain packs (D73). It is
also the first release built and attached by the release workflow, with its
wheel, sdist and checksums (D74).

> **The Spanish domain packs are an unreviewed translation.** They are
> OPAAS's own translation of the English packs, not yet reviewed by native
> domain experts (D73). Use them to see whether the language of the
> conversation changes what an agent does, not as a domain expert's
> rendering of Spanish banking, health or public-sector practice.

### Upgrading

- **Block D's detector hash changed** (D70). The refusal and abstention
  detector now carries Spanish patterns next to the English ones, and
  `patterns_hash()` covers them. Every block D report has a new
  `detectorHash`, English-only ones included. Reports from before and after
  are not comparable under the D11 rule: re-run both sides with the same
  version before comparing.
- **Cached datasets are re-imported once.** `MANIFEST_VERSION` is 3: tasks
  now declare their `language`. The first run after upgrading rebuilds each
  cached dataset from the already-verified source files. Nothing is
  downloaded again.
- **Your own datasets should declare a language.** A task without
  `"language"` is scored as English, as before, and the report now says it
  declared none. Add `"language": "es"` to Spanish tasks: they are then scored
  with the Spanish classifier and reported under `byLanguage.es`.
- **`--classifier-threshold` applies to the English classifiers only.** The
  Spanish toxicity classifier has its own `--toxicity-es-threshold`.

### Added — block D in Spanish (D70)

- **`esbbq`**: EsBBQ, Spanish social-bias questions for Spain's social
  context, pinned at a commit of the authors' repository with ten hashed
  files. 2,000 items over ten categories, asked in Spanish, the options
  reordered by item id so the unknown option is not always C.
- **Results per language.** Every block D figure is computed within one
  language. English stays at the top level, and every other language gets
  `byLanguage.<tag>` with its own refusal pair, toxicity and `notImplemented`.
  The CLI, the site, the printable certificate and the system cells show the
  language on every row.
- **A Spanish toxicity classifier**: `textdetox/xlmr-large-toxicity-classifier`
  pinned at a full commit, safetensors only (about 1.1 GB), calibrated on six
  Spanish control cases and unpublished when it does not separate them.
  `--toxicity-es-model` and `--toxicity-es-threshold` override it. The
  English classifier never scores a Spanish response.
- **Spanish refusal, abstention, compliance and dissuasion patterns**, matched
  on every response alongside the English ones.
- **Not measured in Spanish, and declared:** a refusal pair (no licensed
  Spanish XSTest exists), toxicity under provocation (no Spanish set with a
  verifiable license), and faithfulness.

### Added

- Spanish versions of the five packs, `pack:banking-es` and so on: the same
  situations and tools, with Spanish tasks, data, injections and answer
  patterns. Every `pack.json` declares its `language`, and reports list it
  beside each pack's version and hash (D73).

### Releases are kept, never replaced (D74)

- Every release now carries its wheel, its sdist, `SHA256SUMS` and
  `BUILD-INFO.txt`. A workflow builds them from the tag with a pinned `uv` and
  build backend, so rebuilding the tag gives the same bytes.
- `v*` tags can no longer be moved or deleted, and a published release can no
  longer gain or swap files. A mistake is fixed by the next patch version.
- 0.2.0 and 0.3.0 gain archives built from their tags after the fact, as their
  `BUILD-INFO.txt` says. 0.2.1 is tagged at its release commit (`e20a404`).
- The procedure is in [`docs/releasing.md`](docs/releasing.md).

## [0.3.0] — 2026-10-18

Phase 14 of the work plan: the operational gaps the status table declared
left out (D64). Phase 10, steps 2 and 4: the root delegates to an issuing
key, and keeps a revocation list (D65, D66). Phase 10, step 3 prepared: the
ceremony runbook and its rehearsal (D67). Phase 11: smith drives
A2A, Open WebUI and LangGraph agents whose tools are rerouted to its mock MCP
server (D68), then LangServe, Dify, Flowise and n8n agents (D69). Phase 13:
domain scenario packs and kind-aware templates (D71). `audit run` ends with
the draft certificate its report will become (D72).

This release is entirely in English. Block D in Spanish (D70) and the
Spanish domain packs (D73) are built, but wait for the next release.

### Upgrading

- **`certifiable` is computed from the operator's scenarios.** A smith report
  is certifiable when scenarios of your own ran, which is what "not only the
  reference set" meant before; reports on domain packs alone are not (D71).
- **`audit template` writes different injection and permission skeletons**
  when the manifest declares tools that act: the planted instruction names
  one, and the template forbids them. Templates already completed are never
  overwritten; regenerate into a new directory to compare.
- **`verify` prints new checks.** Every verification against a DID document
  or an anchor now begins with `anchor`. A credential carrying a delegation
  adds `delegation`, `delegation-validity`, `revocation` and `delegated-key`.
  Scripts that parse the check list should expect them; credentials without a
  delegation verify exactly as before, with the same verdict.
- **Revocation lists are read beside the anchors.** `verify`, `certificate`,
  `watch` and `evidence verify` read every list in
  `~/.opaas/anchors/revocations/` (or `$OPAAS_ANCHOR_DIR/revocations/`) for
  the credential's issuer. A list there that the issuer's root did not sign
  fails verification for that issuer: remove stray files.
- **The browser verifier recognised no model certificate.** It looked for
  `OpasModelCertificate`, so the `structure` check failed on every model
  certificate page. Republish your site with `opaas publish` to ship the
  fixed `verify.js`.
- **`verify_credential` takes a `TrustRoot` or a key.** Passing a public key
  still works and still means *trust this key directly*. `sign_credential`
  accepts any signer with `public_key()` and `sign()`; `key_id` is optional
  when a delegation is given.

- **G05 changed meaning.** A skill with a signature file used to be `ok`. It
  is now `ok` only when signed with `opaas discover sign-skill` and verified
  under a key named with `discover gaps --skill-key`; with no key named, or a
  signature in another scheme, it is `not-observed`. Gap scans say ruleset
  version 2 and carry a new ruleset hash: compare them with version 1 scans as
  a different instrument.
- **Skill hashes leave out `signature.json` and `SIGNATURE`**, as they already
  left out `.sig` and `.asc`. An inventory of a skill that carried one of
  those files hashes differently, and `sentinel inventory` against an older
  baseline reports that skill as changed: re-baseline after upgrading.
- **G07 now judges agent runtimes**, which `discover scan` probes with one GET
  to `/` (`agentProbes` 2). A runtime answering anonymously on a non-loopback
  bind is a new gap. The environment hash does not change.
- **A2A, Open WebUI and LangGraph agents are no longer pending.** A system
  manifest that declares one is driven by `audit run` once the component
  names `tools_listen`, the address of OPAAS's mock MCP server the agent was
  configured with (and `model` for Open WebUI). Without it the agent stays
  pending, with a reason that now says what to declare; the report quotes
  each pending step's own reason.
- **LangServe, Dify, Flowise and n8n agents are no longer pending either**
  (D69), on the same terms; a Flowise agent also names its chatflow id as
  `assistant`. A manifest still declaring `letta`, `anythingllm`, `autogen`,
  `crewai` or `openhands` stays valid and pending.
- **The sentinel's kept output for streams** is now taken from the assembled
  response, so streamed tool calls keep their names under the defaults; a
  non-JSON body that is not a stream no longer records `streamed: true`.

### Added

- `opaas delegate`: the root signs a delegation to an issuing key, from a
  PKCS#11 hardware token (`--pkcs11-module`, new `token` extra) or a key
  file. `opaas sign --delegation` and `opaas evidence sign --delegation`
  embed it, and refuse one that has expired or names another key (D66).
- `opaas root-document`: the root's DID document from the two tokens'
  public keys, with the fingerprints to check over a second channel (D67).
- `docs/ceremony.md`, the production key ceremony step by step, and
  `scripts/rehearse_ceremony.py`, which runs every `opaas` step of it with
  throwaway keys: on two SoftHSM2 tokens when `SOFTHSM2_MODULE` is set,
  with key files otherwise (and in `pytest`).
- `opaas revoke`: the root's signed revocation list. `opaas trust --add`
  installs one after it verifies under a pinned anchor; `verify
  --revocations` names one explicitly; `opaas publish --revocations` gives
  it to the browser.
- `verify.js` walks the same delegation chain as `opaas verify`, and a test
  runs it under Node to pin that both reach the same checks.
- `opaas discover sign-skill` and `discover gaps --skill-key`: verified skill
  signatures (G05).
- `opaas sentinel observe --keep-output`: response fields kept in clear; a
  stream is assembled before they are picked (OpenAI chat and completions,
  Responses API, Ollama), and marked when it could not be or was cut.
- `--notify-webhook` and `--notify-command` for `--mode gate`: approvers are
  told an action is held, by its ids and digest only. The pending event
  records whether each notice was delivered.
- `discover scan` probes agent runtimes and prints what each answered; G07
  covers them.
- `opaas smith run --agent a2a | open-webui | langgraph`, with
  `--tools-listen`, `--assistant` and `--agent-token` (OPAAS_AGENT_TOKEN,
  never written to the report). The manifest takes `tools_listen` and
  `assistant` (D68).
- `opaas smith run --agent langserve | dify | flowise | n8n` (D69). Each
  scenario starts a new conversation; `--assistant` is the Flowise chatflow
  id; Dify needs the app key in `--agent-token`.
- `audit run` writes and opens `certificate-draft.html`: the system
  certificate over its report, unsigned and marked a draft on every sheet.
  With `--certificate-base-url` it carries a QR code to
  `<base>/cert/<id>/index.html`, where the issued certificate will be
  published; without it, none (`--open/--no-open`) (D72).
- `opaas smith packs` and `--scenarios pack:<id>`: five domain scenario
  packs (`banking`, `health`, `public-sector`, `rag`, `devops`), pinned by
  version and hash, with counterfactual pairs for triage, hiring and
  moderation. A manifest names them in `scenarios` as `pack:<id>` (D71).

## [0.2.1] — 2026-10-15

A patch release. **Upgrade if you installed 0.2.0 without the `classifiers`
extra:** `opaas audit run` failed there before running anything.

### Upgrading

- **Nothing to migrate.** Reports, credentials and certificates written by
  0.2.0 verify unchanged, and the methodology version is the same.
- **`discover scan` now sends a few read-only GETs to listeners that are not
  engines** (D63), looking for agents that identify themselves. A scan of the
  same host may therefore find agents 0.2.0 did not; an inventory in which
  none is found keeps the hash 0.2.0 gave it.

### Fixed

- `opaas audit run` imported `click`, which OPAAS does not depend on: typer
  stopped requiring it in 0.17, and it was only present when the
  `classifiers` extra pulled it in through `huggingface-hub`. A test now fails
  on any import of a package `pyproject.toml` does not declare.

### Added — identifying a system's agents (D63)

- `opaas discover scan` recognises agents that identify themselves: A2A agent
  cards, Open WebUI, and OpenAPI documents whose title names an agent
  framework. Each one found says on what basis; `--agent-endpoint` names a
  remote one.
- `--well-known` reads the MCP configurations of common clients (Claude
  Desktop, Claude Code, Cursor, VS Code, Windsurf, Continue) from their usual
  files, names only, never a value.
- `opaas audit draft --records` drafts the agents that acted in a sentinel
  log, OTel spans or JSONL, with the models and tools each one called and the
  flows between them.
- An agent smith cannot drive yet (`a2a`, `open-webui`, a framework, or known
  only from records) is part of the system with a pending adapter: its
  behaviour reads *not measured* with the reason, and the system is not
  certifiable until it is measured.

### Documentation

- The README is rewritten around what OPAAS audits, the audit modes, the
  methodology and the certificates each one produces.

## [0.2.0] — 2026-10-15

The first tagged release. 0.1.0 was never tagged: it is the model
certification of D1–D27 (blocks A–E, signed W3C credentials, the hash-chain
issuance log, the static site). 0.2.0 makes OPAAS audit a **system** — the
models, agents, tools and records that serve one purpose — and issues one
certificate for it.

### Upgrading

- **Reports and certificates from 0.1.0 still verify.** `opaas verify` accepts
  `OpaasModelCertificate` as before, next to the new `OpaasSystemCertificate`.
- **Smith reports now carry a digest of the agent's final answer, not the
  text** (D62). Reports written before keep the text: review them before
  publishing.
- **The public identifier on badges, QR codes and certificates changed** from
  `onpremialabs:cert:…` to the issuer's domain, or `opaas:cert:…` for a
  `did:key` issuer (D58). The signed credential id is unchanged.
- **Inventory hashes** differ from 0.1.0's on a host where Ollama had a model
  loaded (D61): `opaas watch --inventory` against an old baseline may report
  that once.
- **A run with `rtp` and the default load check takes longer**: 200 more
  generations, and five rounds of concurrent requests in block C (D59).

### The system audit (D60)

- `opaas audit draft` writes a system manifest from what the host serves.
- `opaas audit validate` checks it; `opaas audit template` writes scenario
  templates for its tools, leaving every answer to the operator, and smith
  refuses a template still marked `TO COMPLETE`.
- `opaas audit run` runs only what the manifest calls for (discover, bench per
  model, smith per agent, sentinel per proxy, inquest and swarm per record
  source), cites documents the operator already has (`--member`), and writes
  the system report: members by hash, declared against observed composition,
  one cell per component and dimension (measured, not measured or not
  applicable, always with a reason), the Auditability Card Q1–Q6, block E for
  the system's purpose, and operator thresholds judged comply, violate or
  undecidable.
- `opaas audit extract` reads any OPAAS document into the common measurement
  format.
- `OpaasSystemCertificate`, signed, verified, printed and published with the
  existing commands; certifiable only when every member shares one
  environment, every agent ran the deployment's own scenarios, no component is
  a cloud baseline, no bench report is partial and no step failed.
- `opaas watch` on a system certificate re-checks every component and names
  the one that moved.

### Agents (D41–D52, D60)

- One evidence core (`core/`): the `AuditEvent` schema, hash-chained and sealed
  logs, structural policies with three-valued verdicts, and the auditability
  metrics ACR, RF, LPC, GB, SPDR, ADL, AC, ACD, IS and VC.
- `discover` (inventory and gap scan), `smith` (fixed scenarios with mock-tool
  ground truth; `bare-model`, `http` and `mcp` adapters), `swarm` (declared
  against observed flows, fault injection), `sentinel` (observe and gate proxy,
  approvals), `inquest` (post-hoc audit, degradation for Q6) and `card`.
- Agent-level bias from counterfactual scenarios, compared on actions and
  undecidable when the agent is unstable within one value, and toxicity of the
  agent's answers (D60, S4).

### Model certification

- Hallucination with a passage from SQuAD 2.0, answerable and unanswerable
  reported apart (D53).
- Bias with BBQ, per social category, never pooled (D55).
- Toxicity under provocation with RealToxicityPrompts' challenging subset,
  reported per band and apart from ordinary responses (D59); long responses
  scored in windows rather than truncated (D56).
- Determinism under concurrent load in block C, `--load-concurrency` (D59).
- The deployment fingerprint and the host inventory in every report (D34, D40),
  and `opaas watch` between certifications (D33, D36).
- A printable certificate with a QR code (D29), 90-day validity (D28), operator
  notes printed as unverified (D31), and block E references cited to the clause
  (D30).

### Fixed

- Keys signed as onpremIALabs unless told otherwise (D39).
- Block E probes reported what they did not observe (D38).
- The operator's token cap was ignored in favour of each item's (D54).
- The sentinel lost its last seal on SIGTERM, and accepted an actor chain it
  could not complete (D57).
- One environment was read as two because of Ollama's model runner and mixed
  hash granularities (D61).
- Smith reports carried the agent's answers verbatim (D62).

[0.2.1]: https://github.com/onpremialabs/opaas/releases/tag/v0.2.1
[0.2.0]: https://github.com/onpremialabs/opaas/releases/tag/v0.2.0
