# Tasks

## 1. The observations

- [x] 1.1 Add `discover/supplychain.py`: classify a weights file by header (safetensors, GGUF, pickle-based, unknown) without loading it; verify with tests over small files in `tmp_path`, including a pickle renamed `.safetensors`
- [x] 1.2 Add the dependency reader: manifest, lockfile beside it and the lockfile hash, for Python and Node layouts; verify with tests for each pair, a manifest alone, and an empty folder

## 2. The rules and the scan

- [x] 2.1 Add G10, G11 and G12 to `RULES` and `_CHECKS`, accept the observations in `scan_gaps`, and raise `RULESET_VERSION` to 3; verify with tests for every status of each rule and that G01–G09 findings are unchanged
- [x] 2.2 Add `notMeasured` to the scan document and to the ruleset hash; verify that the list is always present and that editing it changes the hash
- [x] 2.3 Add `--weights-path` and `--project` to `opaas discover gaps`, and `modelDigest` to the declaration; verify with CLI tests that omitting them yields `not-observed` and that the document holds no file contents

## 3. The documents

- [ ] 3.1 Write D97 with what is lost, and update the guide, reference, methodology (what may not be claimed), CHANGELOG with an Upgrading note, and CLAUDE.md; verify with `tests/test_cli_experience.py`, the full suite, ruff and `uv lock --check`

## Workflow follow-up

- Sync the delta into `openspec/specs/agent-supply-chain/` and archive the change once merged.
