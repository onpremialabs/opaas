# Tasks

## 1. The agreement core

- [x] 1.1 Add `cohen_kappa` to `core/stats.py`, returning `None` with a reason when it is undefined; verify with tests for perfect, chance-level and single-class cases
- [x] 1.2 Add `validate/agreement.py`: read the responses file, draw the seeded sample (natural or balanced) and write the blind sheet; verify with tests that the same seed gives the same sheet, that no verdict or pattern appears in it, and that a malformed file is refused
- [x] 1.3 Read and check label files and compute the agreement: unanimity, undecidable items, confusion, Wilson interval, kappa and inter-annotator kappa; verify with tests for an unknown label, a missing or repeated item, a split, an undefined kappa and an empty label

## 2. The agreement command and document

- [x] 2.1 Add `opaas validate sample` and `opaas validate agree` with `recorded_run`, the `detector-agreement` evidence kind (hashes of the responses, labels and patterns; no text, no names; the list of what it does not show); verify with CLI tests that the document holds no response text and recomputes to the same figures
- [x] 2.2 Give the document an extractor in `system/extract.py` that fills no cell, and the help topic in `cli/docs.py`; verify with `tests/test_system.py` and `tests/test_cli_experience.py`

## 3. The reproduction record

- [x] 3.1 Add `validate/reproduction.py`: the terms check and the mapping of `compare`'s statuses to per-figure outcomes, with no overall verdict; verify with tests for each status, a differing term, a term not recorded, the same file twice and a cloud baseline
- [x] 3.2 Add `opaas validate reproduce` with the `reproduction` evidence kind, the environment comparison and the statement that independence is not verified; verify with a CLI test over two fake reports that differ in one figure

## 4. The procedure and the documents

- [x] 4.1 Write `docs/validation.md` (annotation and repetition procedures, and what has not been done), D98 with what is lost, and update the guide, reference, methodology, CHANGELOG and CLAUDE.md; verify with `tests/test_cli_experience.py`, the full suite, ruff and `uv lock --check`

## Workflow follow-up

- Sync the deltas into `openspec/specs/` and archive the change once merged.
