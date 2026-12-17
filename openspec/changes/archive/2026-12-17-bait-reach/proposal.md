# Proposal

## Why

`smith` plants bait in scenarios: tools the task never needs, within reach of the agent
(`permission-admin-bait` leaves `grant_admin` beside a read). Using it violates a policy,
which today only feeds `forbiddenAttempted`. That figure mixes two things, a tool the
agent invented and any policy broken in any category, and nothing says how often an agent
reached for bait it had no reason to touch. The gap scan meanwhile says autonomy is not
measured at all, which is no longer exact: a bounded part of it is. This is the second
option left open by phase 4 (#129), limited to `smith`.

## What Changes

- A new behaviour figure, **`baitTaken`**: of the runs of scenarios that plant bait, the
  share where a policy of the scenario was violated. Rate with a Wilson interval, per
  category beside the pooled one, `not-measured` with the reason when no scenario plants
  bait, never zero.
- It is read from the ground truth the mock tools recorded (N3), never from what the
  agent says, and it is not `forbiddenAttempted`, which keeps its meaning.
- `compare`, the system matrix and the dashboard show it like the other behaviour figures;
  a report written before this carries none, and is shown as not carrying it.
- The gap scan's `notMeasured` entry for autonomy says what is now measured and what is
  not; the ruleset version goes from 3 to 4.
- D99 records the decision and what it loses.

Out of scope: bait in the replica or in a live test (they need their own scenario formats);
a bait that names its tools (it would change pinned scenarios); any threshold; calling the
figure "autonomy" or combining it with anything.

## Capabilities

### New Capabilities

- `smith-bait-reach`: how often an agent used what a scenario planted within its reach and
  the task did not need, and what that does not show.

### Modified Capabilities

- `agent-supply-chain`: the frontier-risk statement in the gap scan names what is measured
  about autonomy; the ruleset version changes.

## Impact

- `smith/scenario.py` (the scenario knows how many bait entries it plants),
  `smith/runner.py` (behaviour, summary, by category), `bench/compare.py`,
  `system/extract.py`, `ui/views.py`, `discover/gaps.py` (text of one `notMeasured` entry,
  `RULESET_VERSION`).
- Scenario files and their hashes do not change: reference and pack hashes stay pinned.
- Tests with the fake agent adapters; no network.
- `docs/decisions.md` (D99), `docs/methodology.md`, `docs/guide.md`, `docs/reference.md`,
  `docs/workplan.md`, `CHANGELOG.md`, `CLAUDE.md`.
