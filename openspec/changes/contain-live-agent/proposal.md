# Proposal

## Why

`opaas sentinel proxy --mode gate` can block or hold a call, but it fronts one
destination and only sees what the agent chooses to send through it. An agent
with another address, or another tool, walks around it. Phase 1 built what is
missing for the opposite: a confinement where everything an agent sends crosses
one gateway. This change keeps a real agent running inside it and applies the
operator's policies there, as the first slice of phase 2 (#127).

## What Changes

- A new command, `opaas sentinel contain <containment.json>`, that runs the
  operator's agent on a sandboxed runtime, with no way out but the gateway, for as
  long as the command runs.
- Every request the agent makes, to its model and to its tools, is decided by the
  operator's structural policies before it leaves: forwarded, blocked, or held for
  a named approver, and written to the hash-chained event log that `inquest`
  already audits.
- Destinations may be services of the compose file, confined too, or addresses
  outside it, declared one by one.
- The agent is reached from the host on a loopback port, so it can be used.
- Data the agent must keep is declared, and OPAAS never removes it.

Out of scope: a host agent; per-process or per-file policies; agents that cannot
run in containers; running unattended as a system service; IAM and credential
revocation.

## Capabilities

### New Capabilities

- `agent-containment`: how a running agent is confined, how its actions are
  decided and recorded, and what happens when OPAAS stops.

### Modified Capabilities

None. The replica's behaviour does not change.

## Impact

- `opaas.replica` (compose, gateway, lifecycle, runtime firewall rules) is reused
  and extended; `opaas.sentinel.proxy` gains a destination per request;
  `cli/sentinel.py` gains the command. No new Python dependency.
- Needs what the replica needs: Linux, Docker, root and gVisor's `runsc`.
- A new decision (D95): with containment, OPAAS stands in the path of a system in
  use, where D46 and D50 had it
  only as a proxy an agent chose to call.
- **The cost of packaging an agent is still unmeasured.** Phase 1 asked to find
  out from an operator who had not seen the harness before phase 2; the owner
  chose to go ahead without it.
