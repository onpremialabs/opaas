# Design

## Context

Block D scores refusal and abstention with deterministic patterns, hashed as `detectorHash`
(D11); its precision against people has never been measured, and the methodology says so.
A report keeps at most five failure excerpts per task, so it cannot be the source of a
sample. `compare` already applies the rule that overlapping intervals are not a
difference, and every evidence document is an `envelope(kind, ...)` written as canonical
bytes. See proposal.md for why.

## Goals / Non-Goals

**Goals:**
- Two tools whose output a third party can recompute from named files and hashes.
- No judge anywhere: people's labels are the reference, declared as such.

**Non-Goals:**
- Capturing responses during a run: the operator supplies a JSONL of responses (id,
  detector, prompt, response). Reports stay minimal and public.
- Validating the calibrated classifiers, which have thresholds and calibration (D18).
- Any threshold or pass mark for agreement (N6).

## Decisions

**1. One `validate` group with three commands** (`sample`, `agree`, `reproduce`),
registered like the other module groups, each recorded in the run store. Alternative:
two groups; rejected because both answer one question, whether the method holds up
outside its authors.

**2. The sheet is blind, the verdict is recomputed.** `sample` writes id, prompt and
response only. `agree` runs `classify_refusal` or `classify_abstention` again over the
same responses file, so the detector's verdict never travels with the sheet and is bound
by the file hash and `patterns_hash()`. Alternative: store the verdicts in a sidecar;
rejected because it adds a file that can drift from the patterns.

**3. Natural sample by default, balanced on request.** A simple seeded draw keeps the
natural frequencies, so precision and recall both mean something. A balanced draw gives
rare labels enough items but breaks recall and prevalence; the document records the
sampling and does not compute what it invalidates (declared, not zero).

**4. Consensus only by unanimity.** With several annotators an item enters the
comparison only if they all gave one label; otherwise it is `undecidable` (N1) and listed
by id. Majority vote is not used because it hides exactly the items where the label is
contested.

**5. Statistics in `core/stats.py`.** Wilson already exists; add `cohen_kappa` over two
label lists, returning `None` with the reason when chance agreement is total. Kappa
between the detector and the people, and pairwise between annotators.

**6. Reproduction is `compare` plus a terms check.** `reproduce` loads both reports with
`compare.load_reports`, reads the hash terms (`configHash`, dataset hashes,
`promptTemplateHash`, `detectorHash`, classifier hashes, `weightsHash`,
`specVersion`), and maps `compare`'s per-figure statuses (`no-difference`, `difference`,
`no-interval`, `not-measured`, `not-comparable`) to `reproduced`, `differs`, and the
others unchanged. It does not reimplement the interval rule.

**7. Evidence kinds `detector-agreement` and `reproduction`.** Both are added to
`EVIDENCE_KINDS` and extracted as documents that fill no cell of the system matrix,
as `live-test` is.

**8. The procedure is a document.** `docs/validation.md` says who annotates, what a
third party does step by step, and lists what has not been done: no annotators, no
third party, no second machine. It does not claim any.

## Risks / Trade-offs

- [Agreement with a handful of annotators on one sample says little] → the interval is
  shown, and the document lists what it does not show; no verdict.
- [Annotators who see the prompt may infer the detector's behaviour] → the sheet omits
  the verdict and the patterns; independence and qualification are declared unverified.
- [A reproduction on the same machine looks like confirmation] → the document says when
  the environments are the same, and that independence is not verified.
- [Responses in the sample can hold sensitive text] → they stay in the operator's files;
  the document carries hashes and ids only.
- [`compare` statuses may change] → the mapping is pinned by tests over each status.

## Open Questions

- Which response sets to recommend as the first sample (a public refusal dataset's items
  answered by a reference model) can be decided when the first sample is drawn.
