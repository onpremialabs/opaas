# Proposal

## Why

The method has never been checked from outside (#130). Two of its three parts can be
helped by tools: how far the deterministic detectors of block D agree with people who
read the same responses, and whether someone else who repeats a run gets the same
figures. Without these tools a validation, if anyone does one, has no common format and
nothing a third party can recompute. The third part, several models and machines with a
published configuration, needs hardware and publication, which are decided elsewhere,
and is left as a written procedure.

## What Changes

- `opaas validate sample` draws a seeded, reproducible sample of responses for people to
  label. The sheet carries no detector verdict.
- `opaas validate agree` reads the people's labels and the same responses, runs the
  pattern detectors (refusal, abstention) and writes a `detector-agreement` document: the
  confusion of detector against people per label, agreement with a Wilson interval,
  Cohen's kappa, and agreement between annotators. Items the annotators split on are
  counted as undecidable, never decided by majority.
- `opaas validate reproduce` takes an original report and a repeat of it, checks that
  the terms that fix the figures are the same by hash, and writes a `reproduction`
  document: per figure, whether the intervals overlap, built on `compare`.
- Two new evidence kinds, `detector-agreement` and `reproduction`, recorded in the run
  store like any other result.
- `docs/validation.md` describes the procedure for what tools cannot do: who annotates,
  how a third party repeats a run, and what is not yet done.

Out of scope: validating the calibrated classifiers (toxicity, faithfulness, bias),
which have thresholds of their own; capturing responses during a run; recruiting
annotators; a threshold for "good enough agreement" (N6); publishing anything on the
site; running on several machines.

## Capabilities

### New Capabilities

- `detector-agreement`: measuring how far a deterministic detector agrees with human
  labels on the same responses, and saying what that does not show.
- `reproduction-record`: recording that a repeat of a run was or was not within the
  original's intervals, under the same terms.

### Modified Capabilities

None. `compare` keeps its behaviour and is used as it is.

## Impact

- New package `src/opaas/validate/` (sampling and agreement, reproduction), a `kappa`
  helper in `core/stats.py`, `cli/validate.py` registered in `cli/main.py`.
- `core/credential/vc.py` (two evidence kinds), `system/extract.py` (the two documents
  fill no cell), `cli/docs.py` (a topic), `bench/compare.py` used, not changed.
- Tests with `tmp_path` files only: no network, GPU or model.
- `docs/decisions.md` (D98), `docs/validation.md`, guide, reference, methodology,
  `CHANGELOG.md`, `CLAUDE.md`.
