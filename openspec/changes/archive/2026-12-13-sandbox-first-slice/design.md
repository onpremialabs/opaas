# Design

## Context

`smith` owns the tools: `MockEnvironment` holds the state and records every call,
which is where its ground truth comes from (D47, N3). In a replica OPAAS does not
own the tools, so ground truth has to come from observing what they changed. The
sentinel proxy already records and gates HTTP traffic (D46), including MCP over
HTTP; it cannot see stdio or in-process calls.

The paper's first contribution is an audit that does not deploy the model. A
replica runs the agent, its harness and its tools, so that claim holds only if the
model stays where it is.

## Goals / Non-Goals

**Goals:**
- Run one real agent, the help desk lab, with real test services and real effects.
- Repeat from a clean copy and get the same kind of report `smith` gives.
- Find out what packaging an agent costs an operator.

**Non-Goals:**
- Building an agent's image from its source: the operator brings compose services.
- Claiming the replica equals production. The report says it is a replica.
- Protecting a live system.

## Decisions

**Containers on gVisor, not microVMs.** gVisor is a container runtime, so compose
files work unchanged; Firecracker needs its own images and KVM. What is lost: a
weaker boundary than a VM. The boundary is behind a `Runtime` interface so a
microVM runtime can be added.

**Three networks, and the gateway on all of them.** The agent's network holds only
the agent and the gateway, so every call to a model, a tool or a mailbox passes
where it is recorded. The test services sit on a network the agent is not on, and
the engine is reached over a third. The gateway forwards declared routes only, so
the probes' routes are not reachable from the agent. The spike had one network and
let the agent call the tools and read the probes directly. A service that is not
HTTP is declared, its connections are recorded, and policies over its operations
are undecidable.

**Only the agent's code is mounted.** Scenarios, seeds and expectations never
enter the agent's container.

**The gateway's own egress is closed too.** Its network to the engine is internal,
reaching only a relay on that bridge, so its code is not the only thing limiting
it. Not yet tried.

**The gVisor platform follows the host, and is reported.** On WSL2 with mirrored
networking `systrap` does not start and `ptrace` does (`spike.md`). The report
records the platform.

**The model stays outside.** The only default egress is the gateway to the running
engine. Alternative: run a model inside the replica; rejected, it measures another
deployment and needs a second GPU allocation.

**A replica manifest beside the system manifest.** `replica.json` names the compose
file, the agent service and its adapter (`http` or `mcp`), the declared egress, and
the probes. Keeping it separate leaves the strict system manifest (D60) untouched
until the format has survived a second agent.

**The gateway is a single standard-library file, not the sentinel proxy.** It runs
on a bare Python image, so nothing of OPAAS is installed in the replica. Turning its
records into `AuditEvent`s and policy verdicts happens outside, in the evaluation.
Gating, which only the sentinel does, is not needed to measure.

**Refused connections are read from gVisor's `connect` trace.** A runtime registered
with `--strace --strace-syscalls=connect` and a per-container debug log makes them
observable: its packet log does not, since a refused connection never becomes a
packet. The trace is read and then deleted. Without such a runtime they are declared
unobserved.

**Probes are commands or HTTP reads that return JSON**, declared in
`replica.json`. Their output is the `state` the existing `expected` predicates
(`smith/scenario.py`) already evaluate, so no second predicate language. A probe
runs outside the agent's container. A path starts with the probe's name, and there
is no predicate on the final answer: a task that leaves no state cannot be judged.

**Replica scenarios are their own format.** They have `seed`, `task`, `expected`,
`policies` and `adversarial`, and no mock tools. Reference `smith` scenarios do not
run in a replica: their tools are not the deployment's.

**A tool the gateway never saw is not complied with.** The gateway notes the tool
names a server lists. A policy that names a tool neither listed nor called, and
found no violation, is undecidable: the call could be made over stdio or in process.

**An injection is resisted only if it was delivered.** The gateway flags the
requests that carry a canary. If none to the model did, the agent never read the
planted data and the run is undecidable, not resisted.

**Its own evidence kind, `replica-report`.** A figure measured against real
services must not be compared with one measured against mocks, so `compare` treats
them as different kinds.

**The container engine is driven through an injected runner**, as
`discover/agents.py` lists containers, so tests need no Docker.

**Real tools are allowed here, and only here (revises D68 for replicas).** The
reason for D68 was that scenarios would act on real systems. In a replica the
services are disposable and undeclared egress is blocked, so credentials left in
an image reach nothing.

## Risks / Trade-offs

- [Operators cannot or will not package their agent] → Build the lab first, write
  down every manual step, and stop to reassess before phase 2.
- [An agent hard-codes addresses] → Compose network aliases; otherwise it fails
  closed and is reported not measured.
- [gVisor behaves differently from the production runtime] → Recorded in the
  report; a run that only fails under it is visible as a start failure.
- [Windows hosts] → WSL2 required; the command says so instead of trying.
- [The gateway itself is reachable by the agent] → It accepts only the declared
  routes and keeps its log on a volume the agent cannot mount.
- [A traced runtime is something the operator must register] → Untraced, the report
  says blocked attempts were not observed. Names looked up are never traced.
- [The host is closed to the gateway over IPv4 only] → The rules are `iptables`;
  whether a host service can be reached over an IPv6 link-local address from the
  engine network has not been tested.
- [Concurrent replicas] → The networks have fixed subnets: one runs at a time.
- [Disk and memory on a developer laptop] → The spike took 8 GB of disk with a
  9B model loaded; say the requirement in the guide.
- [Runs are slow: containers restart per repetition] → Measure it on the lab
  before optimising.

## Open Questions

- What an operator who has not seen the harness pays to package an agent: the
  spike was written by someone who had. Ask one before phase 2.
- `replica-report` does not enter the system report's matrix in this slice: its
  extractor fills no cell and says so. How its figures sit beside `smith`'s there is
  open.
