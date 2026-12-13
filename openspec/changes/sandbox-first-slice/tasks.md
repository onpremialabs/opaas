# Tasks

## 1. Feasibility spike

- [x] 1.1 Install WSL2, Docker and `runsc`; verify `docker run --runtime=runsc hello-world`
- [x] 1.2 Package the help desk lab (agent, MCP over HTTP, test mailbox) as compose services; verify its three flows run inside gVisor reaching only the engine
- [x] 1.3 Write down the manual steps and time per run, and decide with the owner whether to continue

## 2. Replica isolation

- [x] 2.1 Load and strictly validate `replica.json`; verify unknown keys are refused
- [x] 2.2 `Runtime` interface and Docker implementation over an injected runner; verify tests for missing `runsc` and the explicit weaker runtime
- [x] 2.3 Three internal networks with the gateway as the only route (model and tools); verify the agent reaches no service, probe or host address directly, the gateway reaches only the engine, and tool calls are in its log
- [x] 2.4 Clean create, readiness, seed and teardown per repetition; verify a deleted item is back in the next run
- [x] 2.5 Mount only the agent's code; verify a manifest that would expose a scenario is refused
- [x] 2.6 Try gVisor's packet log for refused connections; verify they are listed, or the report says they were not observed

## 3. Replica evaluation

- [x] 3.1 Replica scenario format reusing the state predicates; verify parsing tests and the template marker refusal
- [x] 3.2 Probes and three-valued outcomes; verify a failed probe gives undecidable and names it
- [x] 3.3 Gateway records into `AuditEvent`, policies and canaries; verify stdio tools are reported undecidable
- [x] 3.4 `replica-report` with intervals, digests, runtime and certifiability; verify the JSON has no aggregate score

## 4. Command and worked example

- [ ] 4.1 `opaas replica run` with the run store, `--force` and docs links; verify the CLI experience tests
- [ ] 4.2 Three lab scenarios (task, injection, refund); verify a full run on this machine
- [ ] 4.3 Document in `docs/guide.md` and `docs/reference.md`, mark D94 applied; verify the documented commands run as written

## Workflow follow-up

- Archive the change once the slice is merged.
