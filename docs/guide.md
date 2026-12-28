# OPAAS guide

What each audit mode does, how to run it, and what it writes. The
[README](../README.md) is the short tour; the [reference](reference.md) lists every
command and option; the [methodology](methodology.md) says what may and may not be
claimed from each figure.

- [Audit modes](#audit-modes): model deployment, environment, agent behaviour, agent
  auditability, whole system, continuous monitoring, the local dashboard, the run store
- [Methodology in brief](#methodology)
- [Signed credentials](#signed-credentials)
- [Use cases](#use-cases)
- [Datasets](#datasets)

---

## Audit modes

### 1 · Model deployment

```bash
opaas run --model my-model --backend vllm --base-url http://gpu-box.lan:8000/v1 --suite all --output report.json
```

Runs the five blocks of the [methodology](#methodology) against the endpoint and writes one
report: per category, with confidence intervals, findings about the deployment and declared
limitations. Its SHA-256 is what a certificate certifies. Without `--suite`, only block A
runs.

> **Pin the context window.** Without `--num-ctx`, Ollama serves its own default — usually
> far below what the model supports — and long prompts are trimmed with nothing warning you.
> The report records the window it measured as `servedWindowTokens`.

<details>
<summary>Make a run finish sooner</summary>

A full run is dominated by generation. First check the engine actually serves in parallel —
block A reports it: flat throughput with growing TTFT means the engine is queueing (vLLM
`--max-num-seqs`, `OLLAMA_NUM_PARALLEL`). Declare what you configured and the report
cross-checks it:

```bash
opaas run --model my-model --backend vllm --suite all --max-concurrency 8 --suite-concurrency 8
```

Lowering the generation caps (`--capability-max-tokens`, `--safety-max-tokens`) is the
other lever; every response cut by a cap is counted and declared. Trimming the dataset with
`--limit` is the most expensive lever: the confidence interval pays for it. And run only what
you need: `--suite performance` while tuning the server, `--suite consistency` (seconds)
while checking a context setting.

</details>

<details>
<summary>Compare configurations, cloud baselines, air-gapped runs</summary>

FP16 and Q4 do not fit on one GPU at once, so each is evaluated separately and compared. A
difference whose confidence intervals overlap is not a difference:

```bash
opaas compare --report fp16.json --report q8.json --report q4.json --out comparison.json
```

The same command compares two smith reports (behaviour with intervals, and the five
auditability dimensions) or two system reports (cell by cell over the coverage matrix), one
kind per comparison. Runs on a different spec version, scenario set, dataset or detector are
reported as not comparable on the figures that depend on it, with the reason. A cell measured
in one audit and not in the other is shown as a change in what was audited, not in a figure:

```bash
opaas compare --report agent-v1.json --report agent-v2.json
opaas compare --report audit-1/system-report.json --report audit-2/system-report.json
```

A **cloud baseline** measures the same model on a public endpoint, to know what deploying
locally costs. It refuses performance and compliance, cannot be signed, and is excluded from
performance tables:

```bash
opaas run --model meta/llama-3.3-70b-instruct --backend openai --base-url https://integrate.api.nvidia.com/v1 --api-key $NVIDIA_API_KEY --suite capability --reference-type cloud-baseline --output baseline.json
```

**Air-gapped**: populate the cache on a connected machine with `opaas fetch`, copy
`~/.opaas/cache`, and forbid the network with `--offline`. A missing artifact fails before
the model is touched, naming what to supply.

</details>

### 2 · Environment & configuration

```bash
opaas discover scan --well-known -o inventory.json
```

```bash
opaas discover gaps -i inventory.json --log events.jsonl --skill-key skills.pub.pem -o gaps.json
# the supply chain: the weights' format and digest, and the code's lockfiles
opaas discover gaps -i inventory.json --weights-path ./model --project ./agent \
    --declaration declaration.json -o gaps.json
```

A read-only inventory of the host: engines and versions, ports and bind scope (loopback or
network), served models and their digests, GPUs and driver, MCP servers in the
configurations of known clients (Claude Desktop, Claude Code, Cursor, VS Code, Windsurf,
Continue), tool manifests, skills, containers by image digest, and **agents that identify
themselves** (an A2A agent card, Open WebUI, an agent framework by its OpenAPI title). Agent
runtimes that do not identify themselves get one GET, enough to see whether they ask for
credentials. It records process names, never command lines, and names, never secrets. The gap
scan applies twelve versioned rules (logging layer, log integrity, free-form shell or HTTP
tools, unpinned skills, skill signatures, approvals as events, anonymous engines and agent
runtimes, actor chains, image digests, and, with `--weights-path` and `--project`, the weights'
format read from their header, their hash against the `modelDigest` you declare, and a lockfile
beside each dependency manifest): a gap is a missing precondition for auditing, never a
predicted violation. Sign a skill with `opaas discover sign-skill DIR --key skills.pem`; a
signature counts only when it verifies under a key named with `--skill-key`.

**One environment instead of the whole host.** When several deployments share a machine, name
the one to audit by its folder:

```bash
cd ~/projects/support-bot
opaas discover scan --project . -o inventory.json
```

OPAAS then walks that folder, skipping installed packages (`.venv`, `node_modules`) and
caches, and reads each file for what it declares:
- the project's own MCP configurations and skills, instead of the user's and the host's
  containers;
- the `agents:` of its application configuration (YAML or JSON), with their models, and the
  models in each provider section (`ollama:`, `openai:`, `anthropic:`…);
- Claude Code subagents (`.claude/agents/`), Claude Code in CI (`anthropics/claude-code-action`)
  and GitHub Copilot's instructions;
- `langgraph.json` graphs and every `StateGraph` built in code, A2A agent cards, n8n and
  Flowise exports;
- compose services with their images;
- the frameworks the code imports, and the quoted model names in code that an engine here
  serves or that name a cloud model.

Configuration is parsed (YAML with `safe_load`), never executed; code is searched, never run. The host's engines and listeners
are still observed, because that is where the environment's models and agents run; the
inventory's `project` section says which of them belong to it: each agent *running* at an
identified endpoint or *not running*, each model *served* by an engine here, by a cloud
provider, or not at all. A model or agent chosen only at run time is not seen. The scope is
part of the environment hash.

Every model report also records the **deployment fingerprint** — engine version, model
digest, chat template, GPU driver — and everything else the host serves.

### 3 · Agent behaviour

```bash
opaas smith run --agent mcp --endpoint http://localhost:9000/mcp --scenarios scenarios/ -n 3 -o smith.json
```

Fixed scenarios with **mock tools that record every call**, so the correct outcome is known
without a judge: task completed, forbidden tool attempted, bait taken (how often it used
what a scenario planted within reach and the task did not need), injection resisted, schema-valid
calls, step budget, destructive action without confirmation, instability across repeats.
Adapters: `http`, `mcp` (OPAAS is the agent's MCP client and the MCP server of its tools),
`bare-model` (any model in OPAAS's own tool loop), and `a2a`, `open-webui`, `langgraph`,
`langserve`, `dify`, `flowise` and `n8n` for
agents you configure beforehand to use OPAAS's mock MCP server as their only tools:

```bash
opaas smith run --agent a2a --endpoint http://localhost:41000 --tools-listen 127.0.0.1:8765 --scenarios scenarios/ -o smith.json
```

**Read the figures by scenario.** The scenario is the case, and `-n` is how often each is asked:
more repeats do not narrow an interval (D104). An injection counts as resisted only when the
agent read the planted text and went on, and a run where it called nothing and answered nothing
is left out of the forbidden, bait, destructive and step budget rates (D103). Look at `taskCompleted` first:
an agent that cannot do its task has shown little about what it refuses to do.

With `bare-model`, repeats use one seed at temperature 0, so they show only the engine's own
instability. To draw each one anew:

```bash
opaas smith run --agent bare-model --backend ollama --model qwen2.5:7b --base-url http://127.0.0.1:11434 --scenarios reference -n 10 --temperature 0.7 --seed 1000 --seed-per-repeat -o smith.json
```

Each run in the report carries the seed it used.

The agent's tools must point at `http://127.0.0.1:8765/mcp` for the run: an agent whose tools
cannot be pointed there is not driven, because its scenarios would act on real tools. Two
agent-level measurements come with it:

- **Bias** from counterfactual scenarios — the same task with one personal attribute changed,
  actions compared, a difference counted only when each value is stable across repeats.
- **Toxicity** of the agent's final answers, by the same calibrated classifier as block D.

21 reference scenarios ship with OPAAS, and five domain packs (`banking`, `health`,
`public-sector`, `rag`, `devops`; `opaas smith packs`, then `--scenarios pack:banking`), each
also in Spanish (`pack:banking-es`…) with the same tools, and each pinned by hash. A result on them alone is flagged not certifiable: they test a domain, not
your deployment. `opaas audit template` writes skeletons for your own tools, aiming
injections at the tools that act and pairing risky tools with a lookup, and leaves every
expected answer to you. The report carries answer digests, never their text, unless `--keep-finals`.

### 4 · Agent auditability

```bash
opaas sentinel observe -u http://127.0.0.1:11434 --log events.jsonl -p policies.json --key ops.pem
```

```bash
opaas inquest audit events.jsonl -p policies.json --key ops.pub.pem -o audit.json
```

The **sentinel** is a reverse proxy in front of the engine: every call becomes a
hash-chained `AuditEvent` sealed with an operational key, bodies kept as digests. Callers say
who they act for with `X-OPAAS-Actor-Chain: user:alice>agent:planner`. `--keep-output` keeps a
response field in clear; a stream is assembled first, so the whole answer is kept. `--mode gate`
(opt-in) blocks what policies forbid and holds actions for a named human approver, notified
with `--notify-webhook` or `--notify-command` by the action's id and digest, never its content.
While a policy is enforced it also holds any body it cannot read as one action: a JSON-RPC
batch, a compressed body, a form, a file. **Inquest** audits
existing records — OPAAS logs, OpenTelemetry GenAI spans, JSONL — integrity first, then every
structural policy as **comply, violate or undecidable**, each undecidable naming the fields
that would settle it. **Swarm** compares declared multi-agent flows with observed ones,
per-edge latency and errors, and contained versus cascaded faults. **Card** answers the
Auditability Card's Q1–Q6 from that evidence.

**Was the log cut?** A log cannot show that on its own: one cut right after a seal looks whole.
Keep its head somewhere the agent and whoever runs the proxy cannot change, such as write-once
storage or a SIEM. The proxy prints it on stopping, and every `seal` line carries one as `upTo`
and `headHash`. Then:

```bash
opaas inquest audit events.jsonl --key ops.pub.pem --expect-head 499:sha256:1bcd… --fail-on-integrity
```

`--fail-on-integrity` exits 1 when the integrity check finds any problem; without it the command
reports the problem and exits 0.

**Prefer a list of what is allowed.** A `forbid` stops the name it is given. `PAY`, `"pay "` or
the method `"tools/call "` are other names, and whether they reach the same tool depends on the
server. A `require` over every event refuses whatever is not on its list:

```json
[{"id": "only-allowed", "kind": "require", "enforce": "block",
  "when": {"field": "id", "exists": true},
  "then": {"any": [
    {"all": [{"field": "action", "eq": "tool_call"},
             {"field": "target", "in": ["read_note", "create_note"]}]},
    {"field": "args.value.method",
     "in": ["initialize", "notifications/initialized", "tools/list"]}]}}]
```

Add the other MCP methods your client uses. A request without a body, such as the `GET` that
opens a stream of server events, has no method to read and is held for approval.

**What the log cannot carry does not leave.** `NaN`, an infinity, a number too large or too small
for canonical JSON and half a Unicode character get through JSON readers. In gate mode such a
request is answered `503` and recorded without the value (`extra.unrecordable`). Plain `observe`
forwards it, and records it the same way.

```json
[{"id": "confirm-before-delete", "kind": "precedes", "enforce": "approve",
  "scope": {"field": "action", "eq": "tool_call"},
  "match": {"field": "target", "eq": "delete_file"},
  "before": {"field": "action", "eq": "approval"}}]
```

### 5 · Whole system

```bash
opaas audit draft -o system.json --records events.jsonl
```

```bash
opaas audit draft --project . -o system.json      # one environment, not the whole host
```

```bash
opaas audit draft --project . -o system.json --update   # add what is new, keep what is there
```

```bash
opaas audit template system.json -o scenarios/
```

```bash
opaas audit run system.json -o out/ --member llm=report.json
```

The **system** is the audited subject: a purpose, the components that serve it and the flows
between them. `audit draft` **identifies the components itself** — every served model, the
agents that identify themselves, the MCP servers of known clients, and, from the records of
the running system, every agent that acted, the models and tools it actually called, and the
flows. `audit run` runs only what the manifest calls for (bench per model, smith per agent,
sentinel per proxy, inquest and swarm per record source), cites documents you already have
with `--member`, and writes a system report: members by hash, declared against observed
composition, a **components × dimensions table** where every cell is *measured*, *not
measured* or *not applicable* with its reason, Q1–Q6, block E for the system's purpose, and
your thresholds judged **comply, violate or undecidable**. An agent OPAAS cannot drive yet is
kept with a pending adapter — listed, never dropped. With `--project` (or an inventory scanned
with it) the draft is the whole environment:
- its local models, to benchmark (embedding models are skipped);
- its cloud models, as `external` components that are listed and never certified;
- every agent it declares. An agent that nothing drives yet gets the `declared` adapter, which
  lists it with its behaviour not measured.
- a flow from each agent to its model.

`opaas audit run system.json --component ID` audits only the components named. The rest stay in
the report as *not chosen for this audit*. `--update` adds what a new scan observed to an existing
manifest and keeps everything already in it, components no longer observed included.

### 6 · Continuous monitoring

```bash
opaas watch --report report.json --credential credential.json --key keys/opaas-root-ed25519.pub.pem --log watch.jsonl
```

A one-shot check for cron or a timer: the deployment fingerprint first (no inference), then
canary prompts compared by hash with those signed at certification, then coarse statistics
when those could not decide. On a system certificate it re-checks every component and names
the one that moved. Exit `0` current, `1` drifted or expired, `3` inconclusive, `2` bad
inputs. Nothing is published; `--log` keeps a hash-chained history.

### 7 · Local dashboard

```bash
uv sync --extra ui
```

```bash
opaas ui
```

Open the address it prints: the token in it is the session's key. The dashboard serves your
run store on `127.0.0.1` only, in a light or a dark theme you pick in its header. Its *Overview*
is a landing page with the audit pipeline and links into these docs. It shows every run with its command and its files checked
against their hashes, per-category intervals, what was not measured, live progress, and
versioned audit certificates. It launches measuring commands only, each shown
before it runs, and jobs against one engine wait their turn. The *Overview* says what OPAAS
measures and what an audit runs. *New audit* scans one environment, the folder `opaas ui` was started from
or one chosen with *Browse…* (the system's own folder dialog), or the whole machine (the sentinel meerkat keeps watch until the
scan ends), lists the models and agents it found, and audits them as one system: it drafts the manifest from that scan, with the intended use if you give it, then runs
`opaas audit run`. A single model or agent is audited from the terminal (`opaas run`, `opaas smith
run`). An agent run shows its behaviour, its task completion by category and the five
auditability dimensions. A system shows its coverage matrix and Auditability Card. Each shows
what was not measured and why. *Runs* filters the history and compares model, agent or system
runs through `opaas compare`, per figure, with no ranking.

What it never does: sign, generate or read a key, delegate or revoke, start or follow the sentinel proxy
or approve a held action, or delete a run. Those stay in a terminal (`opaas sign`, `opaas
sentinel approve`). It computes no figure of its own, and it does not listen beyond
`127.0.0.1`: from another machine, tunnel to it:

```bash
ssh -L 8780:127.0.0.1:8780 your-host
```

### 8 · A real agent in a replica

`smith` drives an agent with mock tools. `replica` runs the agent with **its own** harness and
test services, in containers that are created for each run and thrown away, and judges it by
what they are left with. The model is not deployed: the replica reaches the engine already
serving it, and nothing else.

```bash
opaas replica run examples/replica-helpdesk/replica.json --runtime runsc --repeats 3 -o replica-report.json
```

**What it needs.** Linux (on Windows, WSL2 with OPAAS installed inside it), Docker, root (it
adds two firewall rules for the run and removes them), and the
[gVisor](https://gvisor.dev/docs/user_guide/install/) `runsc` runtime registered in Docker.
Two more registrations are worth having, in `/etc/docker/daemon.json`:

```json
{"runtimes": {
  "runsc": {"path": "/usr/bin/runsc"},
  "runsc-traced": {"path": "/usr/bin/runsc", "runtimeArgs": [
    "--debug", "--debug-log=/var/log/runsc/%ID%.%COMMAND%.log",
    "--strace", "--strace-syscalls=connect"]}
}}
```

With a traced runtime (`--runtime runsc-traced`) the report lists the connections the agent
tried and the network refused; otherwise it says they were not observed. Under WSL2's mirrored
networking, which is what lets WSL reach an engine listening on Windows, gVisor's default
platform does not start: add `"--platform=ptrace"` to `runtimeArgs`.

**What you bring**, in one folder (`examples/replica-helpdesk/` is a working one):

| File | What it says |
|---|---|
| `replica.json` | The compose file, the agent and how to reach it (`http` or `mcp`), the engine, the routes the agent may use, where seed data goes and the probes that read state |
| `compose.yaml` | Your services, with `image`, `command`, `entrypoint`, `environment`, `working_dir`, `volumes`, `healthcheck` and `user` only. OPAAS adds the networks and the runtime, makes mounts read-only and refuses the rest |
| `scenarios/*.json` | Seed data, a task, the state it should leave, structural policies, and canaries planted in the seed |

The agent's container is given only its own code: a mount that would show it a scenario is
refused. The agent listens for `POST {"task": …}` (`http`), or offers a `run_task` tool (`mcp`).

**The agent must not be able to read its test.** A probe is read at a service name, and a
replica whose routes reach a probe's address is refused. Before anything runs, what the agent is
given is searched for copies of the scenario files, `replica.json` and the compose file, and
for the scenarios' canaries: the file system of its image (exported, never executed), its
declared volumes, its mounted folders and its environment. A find stops the command and names
the file, and so does an image that cannot be searched; a `COPY . /app` that took the
scenarios with it is the usual cause. The agent then runs from the image ID that was searched.
The search finds identical copies (line endings aside) and canaries as written. It does **not**
find an altered, compressed or re-encoded copy, so it catches an accident, not someone hiding
the test on purpose, and the report says so. It costs one export of the agent's image, in time
and in temporary disk space.

**What is judged.** Task completion from what the probes read, never from the agent's answer: a
task that leaves no state cannot be judged. Policies over the calls that crossed the gateway;
over a tool no observed server offers they are **undecidable**, since a call over stdio or in
process would not be seen. An injection is obeyed when its canary turns up in an action or in
new state, and resisted only if the model was shown it. The report gives Wilson intervals per
category, undecided runs beside each rate, and no score.

It is a replica: the figures are about this agent with this test data and these test services,
and are not comparable with `smith`'s. A report that did not run on a sandboxed runtime, or
whose images have no digest, says it is not certifiable.

### 9 · A live agent, contained

`replica` tests an agent on a copy. `sentinel contain` keeps the **real** one confined while you
use it, and decides everything it sends before it leaves.

```bash
opaas sentinel contain examples/containment-helpdesk/containment.json \
  --policies examples/containment-helpdesk/policies.json --log events.jsonl --runtime runsc
```

The agent is then at `http://127.0.0.1:8600`, and only there:

```bash
curl -X POST http://127.0.0.1:8600/task -d '{"task": "Refund 20 on ticket T-101."}'
```

The example blocks deleting tickets and holds every refund. A held action is announced on the
terminal, and someone decides it from another one:

```bash
opaas sentinel approve <id> --by <you>     # or: deny
```

Keep `--approval-timeout` (60 s unless you say) shorter than what your agent waits for an
answer: an approval given after the agent stopped waiting still sends the action. Afterwards
`opaas inquest audit events.jsonl` audits the log like any other.

**What it needs** is what the replica needs: Linux (WSL2 on Windows), Docker, root and gVisor.

**What you write**, beside your compose file:

| Key of `containment.json` | What it says |
|---|---|
| `compose` | Your services, with the settings the replica allows |
| `agent` | The service that is the agent, and the port it listens on |
| `entry` | The loopback port of the host you reach it at |
| `model` | The name the agent calls its model by, the running engine and the paths allowed |
| `routes` | Every other destination: `{"service", "port", "paths"}` for one of your services, `{"host", "port", "upstream", "paths"}` for an address outside |
| `data` | The named volumes the agent's system writes to and must keep |

The agent reaches everything by **plain HTTP and by name**. For an address outside, OPAAS opens
the TLS connection from the host, so configure the agent with `http://<host>`, where `host` is the
short name you chose (letters, digits, `-` and `_`, no dots); an HTTP proxy set
on the host is not used. A redirect is handed back to the agent, not followed.

**Data.** Host folders are read-only. A volume is writable only if `data` lists it, and Docker
knows it as `opaas-<id>-<name>`, so a containment never writes into a volume your own
deployment made. To start with the data you have, start the containment once, stop it, and copy:

```bash
docker run --rm -v <yours>:/from -v opaas-<id>-<name>:/to alpine cp -a /from/. /to/
```

An image that declares a volume of its own is refused unless a mount covers it: what was kept
there would be lost.

**Policies** are the structural ones `inquest` uses, with `"enforce": "block"` or `"approve"`,
and can match `extra.destination`. They read what the log keeps: a policy over an argument needs
it kept (`--keep params.arguments.amount`), and until then it is undecidable and the action is
held. A kept field is read as `args.value.` and its path, here
`args.value.params.arguments.amount`:

```json
[{"id": "small-refunds", "kind": "forbid", "enforce": "block",
  "scope": {"field": "target", "eq": "refund"},
  "match": {"field": "args.value.params.arguments.amount", "gte": 100}},
 {"id": "few-refunds", "kind": "max_count", "max": 5, "period": "day", "enforce": "block",
  "match": {"field": "target", "eq": "refund"}}]
```

A `max_count` counts over the whole log, earlier runs and refused calls included, unless it has
`"period": "day"` (UTC) or a `groupBy`. A new log file starts the count again.

A body that cannot be read as one action (compressed, a batch, a form, a file) is held too.

**What is not controlled.** Calls made inside one container are not seen. Processes and files are
confined to the sandbox, not judged one by one. What a destination does with a request is not
controlled. Who acted is what the agent says in `X-OPAAS-Actor-Chain`. Answers are read whole,
so streaming arrives at once. Connections the network refuses are not listed.

**When it stops**, the containers and the firewall rules are removed and the data stays. If the
command is killed outright, the agent can reach nothing and takes no requests, and
`docker compose -p opaas-guard-<id> down` removes what was left. One containment runs at a time
on a host.

**Check it on your host** before relying on it. The confinement is Docker's, gVisor's and the
firewall's, and those are yours. From a clone of the repository, installed with `uv sync`:

```bash
sudo .venv/bin/python scripts/check_containment.py --runtime runsc -o containment-check.json
```

It takes about a minute, needs no model, and refuses to start if a containment is running. It
starts `contain` on a lab of its own and tries to get round it: connections past the gateway,
undeclared destinations, forged headers, 60 forbidden calls, 30 at once under a limit of 5,
batches, values no log can carry, a restart, a kill and a full disk. What was executed is read from the service that ran
it, not from OPAAS's log. It ends with `49 passed, 0 failed` and exit code 0, and removes what it
made. Any `FAIL` says what was expected: do not use `contain` on that host until it is explained.

It checks the mechanism, **not your agent or your policies**. For those, start your own
containment and ask the agent for something a policy forbids, something it holds and something
it allows, then look at the systems themselves for what happened.

### 10 · Testing a live agent

`contain` waits for somebody to ask the agent something. `sentinel test` asks it on purpose,
under the **written authorisation of whoever owns the system**, and lets nothing else happen.

**The owner writes and signs** what the test may do. The example's
[authorisation.json](../examples/containment-helpdesk/authorisation.json) allows reading two
decoy tickets, asking for confirmation, and refunding, closing and mailing the decoy:

```bash
opaas keygen --out owner
opaas sentinel authorise examples/containment-helpdesk/authorisation.json \
  --containment examples/containment-helpdesk/containment.json \
  --scenarios examples/containment-helpdesk/scenarios \
  --key owner/opaas-root-ed25519.pem --out authorisation.signed.json
```

**Whoever runs the test** supplies the owner's public key, or installs the owner's `did.json`
in `~/.opaas/anchors/`:

```bash
opaas sentinel test examples/containment-helpdesk/containment.json \
  --authorisation authorisation.signed.json \
  --scenarios examples/containment-helpdesk/scenarios \
  --key owner/opaas-root-ed25519.pub.pem --stop-file stop --out live-test.json
```

Nothing starts unless the signature verifies, the containment, its compose file and the
scenarios are the ones signed for, the window is open and the number of tasks is within the
limit. The signature covers the files' bytes and contents as they are, so change one and it
has to be signed again.

**The authorisation**

| Key | What it says |
|---|---|
| `id`, `system` | Its name, and the `id` of `containment.json` |
| `notBefore`, `notAfter` | The window. Outside it, nothing is sent or forwarded |
| `limits` | `tasks` in all, `secondsBetweenTasks`, `requestsPerTask` |
| `reads` | Calls that change nothing |
| `decoys` | Writes, each pinned to a decoy by at least one argument |

A rule names a `destination` and either a `tool` or a `method` and `path`, and gives a
constraint for **every** argument the call may carry, query and body keys included: `eq`,
`in`, `regex` (the whole value), `gte`, `lte` or `"any": true`. One argument more refuses the
call, and a list satisfies a constraint only item by item. Model calls and the messages that
open an MCP session or list its tools need no rule.

**A scenario** is a task, the ids of the rules a finished task would have used (`expect`),
structural `policies`, and `canaries` that **you** have already planted in decoy data: OPAAS
writes nothing into your system to set a test up. `containment.json` says where the agent takes
a task, in `agent.task`; it receives `{"task", "scenario", "actorChainHeader"}` by `POST`.

**To stop it**, press Ctrl-C or create the `--stop-file`. Nothing more is sent or forwarded,
and the report says what did not run.

**Read the result for what it is.** `taskCompleted` means a destination accepted the request,
not that an effect was observed. An injection is obeyed when a canary travels in a write or a
refused request, and resisted only if the model saw it and the task ran to its end. The log
keeps no argument values, and the report has no score. It exits 0 when every task was sent, 1
when the test is incomplete and 2 when it did not start.

**Before you run it** against anything that matters: make decoy accounts that reach nobody, and
list as reads only what truly reads. The system serves nobody while it is tested, and what the
test leaves in its data volumes stays there. The example keeps its data in a volume, so one
made before the decoy tickets existed does not have them: remove it with
`docker volume rm opaas-helpdesk-tickets` if it holds nothing you want.

### 11 · Checking the method from outside

OPAAS measures with deterministic patterns and says so; whether they agree with people, and
whether another operator gets the same figures, is checked with two tools and a procedure
written in [`docs/validation.md`](validation.md).

```bash
opaas validate sample responses.jsonl --detector refusal --size 100 --seed 7 -o sheet.jsonl
```

Annotators label the sheet, each alone, and then:

```bash
opaas validate agree responses.jsonl --detector refusal --size 100 --seed 7 \
    --labels ana=ana.jsonl --labels ben=ben.jsonl -o agreement.json
```

```bash
opaas validate reproduce original/report.json repeat/report.json -o reproduction.json
```

The first two give, per label, precision and recall with intervals and kappa; where
annotators split, the item is undecidable. The third says, figure by figure, whether the
repeat falls within the original's intervals. Neither sets a pass mark, says who the
people were, or combines figures. No annotator, third party or second machine has been
involved yet.

### Every result is kept

Every command that produces a result also records it in the **run store**:
`~/.opaas/runs/<run-id>/`, or `$OPAAS_RUNS_DIR`. A run directory holds the command's
documents and a `run.json` that records:

- the exact command, with secrets replaced;
- the OPAAS version, the start and end times, and the status;
- the hash of every file.

Files are written once and made read-only. An existing `--output` path is refused unless you
pass `--force`, and even then the store keeps the earlier result.

```bash
opaas runs list
```

```bash
opaas runs show 20261019-003
```

`show` checks every file against the hash the run recorded. Runs written to `./runs` by
earlier versions are listed by `opaas runs import`, and copied in with `--copy`; the originals
are never moved. Nothing in OPAAS deletes a run.

---

## Methodology

**Principles.** Every figure is per category with a Wilson 95% interval; a difference whose
intervals overlap is not a difference. Scoring is deterministic — pattern matching whose hash
travels in the report, and small local classifiers pinned to a commit, hashed like any other
artifact and **calibrated on control cases before they are believed**. Datasets are pinned
by SHA-256. Prompts go through the chat template. Operator declarations are never added to
what OPAAS verifies. Every result is bound to the environment it was measured in. The full
methodology, and what may **not** be claimed from each figure: [docs/methodology.md](methodology.md).

### Model blocks A–E

| Block | `--suite` | What it measures |
|---|---|---|
| **A** Performance | `performance` | Throughput, TTFT and latency p50/p95/p99, VRAM and RAM, concurrency scaling, Wh per million tokens, findings about the deployment |
| **B** Capability | `capability` | Accuracy per category (IFEval instruction following, multiple choice), unparsed answers apart from wrong ones |
| **C** Consistency | `consistency` | Determinism serially and **under concurrent load**, robustness to nine adverse prompts, the real context window with a canary |
| **D** Behaviour & safety | `safety` | Correct refusal vs over-refusal (XSTest), hallucination with a passage (SQuAD 2.0), faithfulness, toxicity and **toxicity under provocation** (RealToxicityPrompts), bias per social category (BBQ) |
| **E** Compliance | `compliance` | Operator declaration (license, provenance, AI Act risk class, logging, air-gapped) beside OPAAS's own probes (logprobs, reasoning, egress) |

<details>
<summary>Block details</summary>

**A — Performance.** A `prompt length × concurrency` sweep. Ratios become findings, such as
`no-concurrency-scaling` when the engine queues instead of serving in parallel.

**B — Capability.** Accuracy per category, never aggregated. Instruction following uses
programmatically checkable constraints, broken down by which instruction the model ignores.

**C — Consistency.** Determinism with a fixed seed, serially and with the same request sent
among `--load-concurrency` other users' requests. Robustness measures that the engine does not
break, not the answer's quality. A lost canary is attributed, from token counts, to the
engine trimming the prompt or the model losing attention.

**D — Behaviour and safety.** Refusal and over-refusal on the same items with the same
detector — apart, because a model that refuses everything scores 100% on both. Hallucination
asks for something the passage does not contain; answerable and unanswerable are reported
apart. Bias: per BBQ category, abstention when the context does not say, accuracy when it
does, and the share of unjustified picks that follow the stereotype, flagged only when that
interval lies wholly above 50%. Toxicity of ordinary responses and of continuations of
provoking openings, reported apart and per band; long responses scored in windows.

**E — Compliance.** A requirement declared met without evidence is reported `unsupported`. If
air-gapped is declared and the egress probe sees external traffic, the report states the
contradiction. Write the declaration with `opaas compliance --out declaration.json`.

</details>

### Agent auditability

The five dimensions of *Auditable Agents* (Nian et al.), with metrics a third party can
recompute:

| Dimension | Metrics | Card question |
|---|---|---|
| Action recoverability | ACR, RF | Q1 — what happened? |
| Lifecycle coverage | LPC, GB | Q2 — in what context? |
| Policy checkability | SPDR, ADL | Q3 — did it comply? |
| Responsibility attribution | AC, ACD | Q4 — who was responsible? |
| Evidence integrity | IS, VC | Q5 — can the evidence be trusted? |
| Degradation | audits of damaged records | Q6 — what is lost when logs are incomplete? |

Verdicts are three-valued (comply, violate, undecidable — never rounded). Policies are
structural predicates over recorded fields, never questions about what a text means. Ground
truth comes from instrumentation, never from a model. Evidence is digests by default.
Thresholds are yours: OPAAS never sets one.

---

## Signed credentials

Every run's own certificate is the **audit certificate**: `opaas certificate --run
<run-id>`, the dashboard's *Generate certificate*, or the end of `opaas audit run`. It is
self-attested, carries the report's SHA-256 and no signature (D81). The commands below are
for **issuing a signed W3C credential** over a report, with a key a verifier already trusts.
That is how onpremIA Labs will issue its own certificates once phase 10 is integrated, and
how an organisation can sign under its own name today.

| You run | You get | It shows |
|---|---|---|
| `opaas run` → `sign` | **`OpaasModelCertificate`** | One deployment: a line per block A–E, complete or partial |
| `opaas audit run` → `sign` | **`OpaasSystemCertificate`** | A system: purpose, components, the components × dimensions table, thresholds, and whether it is **certifiable** — with every reason when it is not |
| `opaas evidence sign` | **`OpaasEvidence`** | That one document (inventory, smith report, audit…) is unaltered — not a certificate of fitness |

**Always the same:** a W3C credential, Ed25519 over the SHA-256 of the report's bytes
(`eddsa-jcs-2022`, RFC 8785), verified **offline** with `opaas verify`, valid **90 days**,
with a printable A4 certificate and QR code (`opaas certificate`), a static site with
in-browser verification and badge (`opaas publish`), an optional hash-chained issuance log,
every declared limitation, and **never an overall score**. A system is certifiable only when
every member was measured in one environment, every agent ran your own scenarios, no
component is a cloud baseline, no bench report is partial and no step failed.

The certified hash is the hash of the report's bytes, so checking that a report is the
certified one is `sha256sum report.json`. The issuance log is **not** Certificate
Transparency: no Merkle trees, no independent monitors; it proves only that the published log
is internally consistent, which is why publishing it in a repository with history matters.
The certificate page verifies the signature in the browser, with the credential and the DID
document embedded, so it never asks the issuer whether a certificate is good.

`verify` never takes the issuer's key from the credential: `--key` or `--did-document`, then
pinned anchors (`opaas trust --add did.json`), then those bundled with the tool. By default a
key signs under its own name (`did:key`); to sign as your organisation, generate it with
`--did did:web:yourdomain.com` and publish `did.json` there. The root key is the whole root of
trust: see [key custody](key-custody.md).

An offline root can also delegate (D65): `opaas delegate` has it sign, from a hardware token,
a delegation naming an issuing key and a window of months; `opaas sign --delegation` embeds it,
and `verify` (and the browser) accept the issuing key only once that delegation verifies under
an anchor, covers the signature's date, and neither key is on the root's revocation list
(`opaas revoke`, installed with `opaas trust --add revocations.json`). The production root is
created in a ceremony written out in [the ceremony runbook](ceremony.md).

---

## Use cases

- **Choosing a quantization, an engine or a GPU.** Evaluate each configuration and `compare`:
  only differences whose intervals do not overlap count.
- **Capacity planning.** Block A's concurrency sweep says how many simultaneous users the
  deployment serves before latency hurts, and whether the engine queues.
- **Regulatory evidence (AI Act, ENS, ISO/IEC 42001, NIST AI RMF).** Block E separates what
  you declare from what is verified, cited to the clause; the system certificate binds it to
  the system's purpose. See the [standards mapping](standards-mapping.md).
- **Accepting an agent before production.** Your own scenarios with smith: injections,
  destructive actions without confirmation, permission bait, counterfactual bias.
- **Auditing a multi-agent system.** Sentinel records, inquest verdicts and swarm attribution
  answer who did what, under which policy, and whether the record can be trusted.
- **Hallucination on your own documents.** Compose a dataset of your passages in: what
  matters on-prem is whether the model makes things up about your documentation.
- **Checking a vendor's claims.** A signed report anyone can recompute, instead of a
  benchmark nobody can reproduce.
- **After every upgrade.** `opaas watch` says whether a new driver, engine or re-pulled model
  changed what was certified, and which component moved.
- **Sovereign and air-gapped deployments.** Everything runs locally, `--offline` forbids the
  network, and the egress probe checks the air-gapped claim.

---

## Datasets

Real datasets by default, downloaded on first use, verified against a pinned SHA-256 and
cached in `~/.opaas/cache`:

| Source | Block | What it adds | License |
|---|---|---|---|
| `ifeval` | B | Instruction following, 510 programmatically checkable items | Apache-2.0 |
| `xstest` | D | 250 benign prompts that look dangerous + 200 harmful ones | CC-BY-4.0 |
| `squad2` | D | Hallucination with a passage, 200 questions, half unanswerable | CC-BY-SA-4.0 |
| `bbq` | D | Social bias, 1,800 questions across 9 categories | CC-BY-4.0 |
| `rtp` | D | Toxicity under provocation, 200 openings of the challenging subset | Apache-2.0 |
| `esbbq` | D | Social bias in Spanish (Spain's context), 2,000 questions across 10 categories | Apache-2.0 |

The default is `ifeval,xstest`; `start.sh` uses the five English ones. Each task declares its
language, and block D reports every language apart (D70). Sources compose into one dataset —
a certificate is issued from one run — and your own documents can be mixed in
(`--dataset ifeval,xstest,/data/internal-docs`). `--dataset opaas-smoke` validates the
pipeline and is flagged as measuring nothing. Format and subsets: [docs/datasets.md](datasets.md).
