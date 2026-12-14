# Tasks

## 1. The authorisation

- [x] 1.1 Add `sentinel/authorisation.py`: the format, strict validation and the rule matcher (closed arguments, lists element by element, unknown is refused); verify with tests for each constraint and each rejection
- [x] 1.2 Sign and verify it with `core/credential`, taking the key from `--key` or local anchors only; verify with tests that an altered file, a shipped anchor and a key inside the document are all refused
- [x] 1.3 Add `opaas sentinel authorise`, which fills the manifest, compose and scenario hashes and signs; verify with a CLI test that the signed file verifies and that an existing one is not overwritten

## 2. The decision point

- [ ] 2.1 Give `SentinelProxy` the `permit` check before write-ahead, with the refusal and the allowing rule recorded; verify with tests over an injected transport that nothing unlisted reaches it, MCP session messages apart
- [ ] 2.2 Keep the window, the rate limits and the stop file in the check; verify with tests using an injected clock that each refuses what follows
- [ ] 2.3 Mark canaries seen in prompts and in requests without writing values; verify that the log holds no argument value
- [ ] 2.4 Let `Guard` run without the entry listener; verify with the fake runtime and server factory that only the decider listens

## 3. Scenarios, the run and the report

- [ ] 3.1 Add the live scenario format and the set hash; verify with tests that unknown keys and bad predicates are refused
- [ ] 3.2 Add `sentinel/livetest.py`: send tasks, judge each from the records and build the report; verify with tests of accepted, refused, obeyed, undecidable, cut short and stopped
- [ ] 3.3 Add `opaas sentinel test` with `recorded_run`, `--repeats`, `--stop-file` and exit codes, saying at start what it does not control; verify with CLI tests that no invalid authorisation starts a container

## 4. The example and the documents

- [ ] 4.1 Add decoy data, scenarios and an unsigned authorisation to `examples/containment-helpdesk/`; verify with a test that runs them end to end with a fake runtime and model
- [ ] 4.2 Write D96 with what is lost, and the guide, reference, README, CHANGELOG and CLAUDE.md; verify with `tests/test_cli_experience.py` and the full suite, ruff and `uv lock --check`
- [ ] 4.3 Run the example on Docker with gVisor and Ollama, check that a refused attempt and a stop behave as written, and record what was observed in the change
