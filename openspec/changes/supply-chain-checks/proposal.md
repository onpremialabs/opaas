# Proposal

## Why

The gap scan (`opaas discover gaps`, D45) already asks whether the skills and MCP
packages an agent runs are pinned (G04), whether skills are signed (G05) and whether
containers run from a digest (G09). It says nothing about the model artefact the agent
runs on or the dependencies of the agent's own code, and it does not say that frontier
risk is not measured. This is phase 4 (#129), limited to what can be decided from files
and hashes, without an LLM judge.

## What Changes

- Three new gap rules, answering from what is on disk and never from what a model says:
  **G10** the weights are in a format that cannot run code on load; **G11** the hash of
  the weights equals the digest the operator declares; **G12** the agent's code declares
  dependencies and pins them with a lockfile.
- `opaas discover gaps` takes `--weights-path` and `--project`. Without them the three
  rules answer `not-observed`, never `ok`.
- The gap scan document carries a `notMeasured` list: frontier risk (dangerous
  capabilities, autonomy, deception, sabotage) is named as not measured, with the reason,
  and the list travels in the ruleset hash.
- The ruleset version moves from 2 to 3, so a scan says which rules produced it.
- D97 records the decision and what it loses.

Out of scope: scanning weights or dependencies for malware or known vulnerabilities;
reading the contents of a lockfile beyond its presence and hash; any capability
benchmark; reusing canaries and honeypots as an autonomy signal (a possible later step);
changing G04, G05 or G09.

## Capabilities

### New Capabilities

- `agent-supply-chain`: what the gap scan decides about the model artefact and the
  dependencies of an agent, and what it declares not measured about frontier risk.

### Modified Capabilities

None. G04, G05 and G09 keep their behaviour; the gap scan has no spec of its own yet.

## Impact

- `discover/gaps.py` (rules, ruleset version, `notMeasured`), a new
  `discover/supplychain.py` (reads weights headers and manifests), `cli/discover.py`
  (two options), `core/hashing.py` (reused, not changed).
- Tests with `tmp_path` files only; no network, no real weights.
- `docs/decisions.md` (D97), `docs/guide.md`, `docs/reference.md`, `docs/methodology.md`,
  `CHANGELOG.md`, `CLAUDE.md`.
