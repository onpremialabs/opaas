# Proposal

## Why

`smith` drives an agent with mock tools, so it says how the agent behaves against
OPAAS's simulation of its tools, not what the deployed harness, tools and code do
(D68 forbids pointing scenarios at real tools). Running the real agent in a
disposable replica is the first slice of the sandbox-and-proxy architecture, and
the one that shows whether operators can package an agent at all.

## What Changes

- A **replica**: the operator's agent and its test services, started from a clean
  copy for every run, inside containers on a sandboxed runtime, with no network
  except a declared gateway to the already running model engine.
- **Replica scenarios**: seed data, a task, and expectations over the state the run
  actually left (tickets, files, test mailbox), plus structural policies over the
  records captured outside the agent.
- A new command, `opaas replica run`, that runs the scenarios with repetitions and
  writes a report with per-category results, intervals and what was not measured.
- The help desk lab as the worked example.

Out of scope: microVMs, attacks against live systems, the host agent, IAM,
credential revocation, frontier-risk and supply-chain measurements.

## Capabilities

### New Capabilities

- `replica-isolation`: how an agent is started, confined, reset and torn down.
- `replica-evaluation`: how a run in a replica is judged and reported.

### Modified Capabilities

None: no specification exists yet under `openspec/specs/`.

## Impact

- New package `src/opaas/replica/` and CLI module `cli/replica.py`.
- Reuses the `http` and `mcp` agent adapters, the policy language, the sentinel
  proxy, the run store and `core/stats.py`.
- Needs Docker with the gVisor `runsc` runtime on Linux (WSL2 on Windows). No new
  Python dependency. `smith` and its reports are unchanged.
