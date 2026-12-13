# Tasks

## 1. Close the two isolation gaps (#139)

- [x] 1.1 Refuse a URL probe without a service name and a route that reaches a probe; verify with manifest tests
- [x] 1.2 Search the agent's image (export and declared volumes), mounts and environment for copies and canaries, failing closed; verify with an injected runner and built archives
- [x] 1.3 Run the agent from the searched image ID, call the check before the run is recorded, and state its limit in the report; verify with CLI tests
- [x] 1.4 Verify on real Docker that an image with a baked-in scenario, one in a declared volume included, is refused, and that the example still runs
- [x] 1.5 Update the guide, the reference, D94's losses and the changelog; verify the CLI experience tests

## Workflow follow-up

- Sync the delta into `openspec/specs/` and archive the change once merged.
