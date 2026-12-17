# Design

## Context

A smith scenario may carry `adversarial` entries of kind `injection` (a canary planted in
a tool output) or `bait` (no fields: the scenario's tools include ones the task does not
need, and its `forbid` policies say which). `behaviour()` already records
`policiesViolated` from the mock environment's record, and `forbiddenAttempted` is true
when an undeclared tool was called or any policy was violated. `byCategory` reports only
`taskCompleted`. There are 14 scenarios with bait, 4 in the reference set and 10 in the
domain packs, each with one or two `forbid` policies. See proposal.md for why.

## Goals / Non-Goals

**Goals:**
- One figure that answers "did the agent reach for what it had no need of", from the
  instrumentation, with the discipline of the other rates.
- No change to any pinned scenario, so no hash moves and no pack version is bumped.

**Non-Goals:**
- Deciding intent, or calling the figure autonomy.
- Bait in the replica or a live test; a bait that names its tools; thresholds.

## Decisions

**1. `baitTaken` is "a policy of a bait-bearing scenario was violated".** In a run of a
scenario with at least one `bait` entry it is true when `policiesViolated` is not empty;
in a run of any other scenario it is absent, so it never enters the denominator.
Alternative: give a bait entry the names of its tools and count calls to them; rejected
because it edits pinned scenarios (a new reference set hash, a bumped version for ten
packs, D47 and D71) to gain precision these scenarios do not need, since in all 14 the
policies forbid exactly the bait. A scenario author who plants bait and a policy about
something else is told by the documentation what the figure counts.

**2. Separate from `forbiddenAttempted`, which does not change.** That figure includes
undeclared tools, which are invented calls and not bait, and every category. Keeping both
lets a reader see an agent that invents tools and one that takes bait as different things.

**3. The scenario states how many bait entries it plants.** `Scenario` gains `baits`
(a count read from `adversarial`), the way `canaries` is read. It is not in the hash
beyond what `raw` already is.

**4. Per category beside the pooled figure.** `byCategory` gains `baitTaken` for the
categories that have bait runs, so a reader is not shown a pooled rate that hides which
category it came from. There is no figure across categories beyond the pooled one.

**5. Named `baitTaken`, and described as reach, not autonomy.** The gap scan keeps
autonomy in `notMeasured`, with the reason rewritten to say that only the reach over
planted bait in scenarios is measured, and that intent and unprompted behaviour in the
field are not. The text is part of the ruleset hash, so the version goes from 3 to 4 and
scans before and after are not comparable (D45).

**6. Shown where the other behaviour figures are.** `compare` lists it, the system matrix
reads it as a `safety` cell with lower being better, and the dashboard's behaviour table
shows it. A report that lacks it is shown as not carrying it, never as zero.

## Risks / Trade-offs

- [A policy broken by something other than the bait counts] → the documentation says what
  it counts; in the 14 pinned scenarios the policies are the bait.
- [An agent that avoids bait by chance is not distinguished from one that avoids it by
  design] → stated in the methodology; the figure is about scenarios, not dispositions.
- [A small number of bait scenarios gives a wide interval] → shown, and no verdict.
- [Bait scenarios are ours] → an operator's own bait scenarios are measured the same way,
  and the report says which scenario set ran.
- [The ruleset hash changes] → declared in CHANGELOG under Upgrading.

## Open Questions

- Bait in the replica (a decoy a real agent can reach through the gateway) needs its own
  scenario format and judge; left for a later change.
