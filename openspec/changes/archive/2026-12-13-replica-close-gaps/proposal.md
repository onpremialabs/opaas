# Proposal

## Why

The `replica-isolation` specification promises that the agent cannot reach a probe
and cannot read its test. Neither is fully enforced (issue #139): a manifest may
declare a probe's own address as an allowed route, and only mounts are checked,
so scenarios baked into the agent's image go unnoticed. Either one lets an agent
read what it is judged by.

## What Changes

- A `replica.json` whose allowed routes reach a probe's address is refused, and so
  is a URL probe that does not name its service.
- Before any replica is raised, the files the agent will see (its image and its
  mounts) are searched without running anything from the image. An identical copy
  of a scenario, of `replica.json` or of the compose file, or a scenario's canary,
  stops the run and is named.
- The replica runs the image that was searched, and the report says what the
  search does not find: altered, compressed or re-encoded copies.

No report field is removed. A manifest that was accepted and let the agent reach
a probe is now refused (**BREAKING** for such a manifest).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `replica-isolation`: what "the agent cannot read its test" covers and what it
  does not, and a probe's address can never be an allowed route.

## Impact

- `src/opaas/replica/`: manifest validation, a new content check, the runtime
  interface (image export), the lifecycle (run the searched image).
- `src/opaas/cli/replica.py`: the check runs before the run is recorded.
- A run takes longer by one export of the agent's image, and needs temporary disk
  for it.
