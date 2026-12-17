# Tasks

## 1. The figure in smith

- [x] 1.1 Make `Scenario` carry how many bait entries it plants, and have `behaviour()` set `baitTaken` only for those scenarios, from `policiesViolated`; verify with tests for a run that takes the bait, one that does not, a scenario without bait and an undeclared tool, and that every reference and pack scenario keeps its hash
- [x] 1.2 Summarise it as a rate with a Wilson interval, pooled and per category, and `not-measured` with the reason when no run applies; verify with tests over the reference `permission` scenarios and over a set without bait

## 2. Where it is shown

- [ ] 2.1 Add `baitTaken` to `compare`, the system extractor and the dashboard's behaviour table; verify with tests that an older report is shown as not carrying it and that the system matrix gets a `safety` cell with lower being better
- [ ] 2.2 Rewrite the autonomy entry of `NOT_MEASURED` and raise `RULESET_VERSION` to 4; verify that the ruleset hash changes and the findings of G01–G12 do not

## 3. The documents

- [ ] 3.1 Write D99 with what is lost, and update the methodology (what may not be claimed), guide, reference, workplan, CHANGELOG with an Upgrading note and CLAUDE.md; verify with `tests/test_cli_experience.py`, the full suite, ruff and `uv lock --check`

## Workflow follow-up

- Sync the deltas into `openspec/specs/` and archive the change once merged.
