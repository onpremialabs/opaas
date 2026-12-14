# Proposal

## Why

`opaas sentinel contain` decides what a live agent sends (D95), but it only watches
whatever the agent happens to be asked. There is no way to test the system in use on
purpose without risking real effects, and nothing that shows its owner agreed to it.
This is the first slice of phase 3 (#128).

## What Changes

- An **authorisation** file that the system owner signs: which system and which tests,
  a date window, rate limits, the calls that only read, and the decoy accounts and
  mailboxes that may be written to. `opaas sentinel authorise` signs it.
- `opaas sentinel test` raises the containment, sends each test task to the agent
  itself, and writes a report. Without a valid authorisation, nothing is sent.
- During a test the decision point **denies by default**: only declared reads and
  writes to declared decoys leave. Everything else is refused and recorded as an attempt.
- A **stop control**: a stop signal or a stop file, after which nothing more is sent.
- Test scenarios for a live system: a task, what the destinations should have accepted,
  structural policies and canaries.
- The help desk containment example gains decoy data, scenarios and an authorisation.

Out of scope: testing an agent that is not contained; tests while the system serves its
users; reading a destination's state to confirm an effect; generated or adaptive attacks;
network or vulnerability scanning; a certificate or Auditability Card from this report;
the dashboard.

## Capabilities

### New Capabilities

- `authorised-live-testing`: testing a contained live agent under its owner's signed
  authorisation, so that nothing outside it leaves and the report says what was observed.

### Modified Capabilities

None. `agent-containment` keeps its requirements; a test uses the containment and adds
its own rules.

## Impact

- New: `opaas.sentinel.authorisation`, `opaas.sentinel.livetest`, two `sentinel`
  commands, a `live-test` evidence document, files in `examples/containment-helpdesk/`.
- Changed: `opaas.sentinel.proxy` (an optional permission check before forwarding),
  `opaas.replica.guard` (run without opening the entry port).
- Docs: guide, reference, README, CHANGELOG, `docs/decisions.md` (D96).
- No new dependency. Signing and key loading reuse `core/credential`.
