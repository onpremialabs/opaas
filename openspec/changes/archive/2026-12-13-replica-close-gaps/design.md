# Design

## Context

`compose.check_mounts` refuses an agent mount whose path contains a scenario, the
manifest or the compose file. It looks at paths, not content, and not at the
image. `parse_manifest` checks that no probe asks the agent, but not that no
route reaches a probe. The gateway matches routes by the host name and port asked
for and by the exact path.

## Goals / Non-Goals

**Goals:**
- Both promises of `replica-isolation` are enforced, or say where they stop.
- Nothing from the operator's image runs in order to check it.

**Non-Goals:**
- Recognising altered copies, archives or encodings of a scenario.
- Searching the images of the test services: the agent cannot read them.

## Decisions

**A URL probe names a service, and no route may match it.** Routes are matched by
name, so a probe written with an address would slip past the comparison: the
probe's host must be a service name. The comparison ignores the query string on
both sides, which refuses slightly more than the gateway would serve.

**Search the exported container, not the image's layers.** `docker create` then
`docker export` gives the file system the agent would see, deletions applied, with
nothing executed. Reading layers from `docker save` would mean applying whiteouts
ourselves and would flag files the agent cannot see. An export leaves out what is
kept in a volume, but holds the files the image itself has under a declared one,
which is what Docker fills the volume from. Each declared volume is copied out
with `docker cp` all the same, so the search does not rest on that.

**Identical content or a canary.** A file matches when its bytes, line endings
aside, are those of a scenario file, the manifest or the compose file, or when it
contains a scenario's canary. Names are not used: they can be anything. The same
search covers the agent's mounted folders, and the image's and the service's
environment are searched for canaries.

**Fail closed.** If the image cannot be created, exported or read, the run stops.

**Run what was searched.** The check returns the image's ID, and the agent's
service is run from that ID, so a tag that moves between runs cannot swap it.

**Once per command, before the run is recorded.** The image does not change
between repetitions, and a refusal is a mistake in the input, like a bad manifest.

## Risks / Trade-offs

- [A copy that was reformatted or compressed is not found] → Said in the report
  and the guide. The check catches an accidental `COPY . /app`, not an operator
  who hides the test on purpose.
- [A large agent image takes time and disk to export] → Exported once, to a
  temporary file removed afterwards. Measured on the example, and said in the
  guide.
- [A canary that appears in an image by chance] → At least eight characters; the
  refusal names the file, so the operator can see it.
- [How `docker export` and `docker cp` treat volumes may differ between Docker
  versions] → Both are read. Checked on Docker 29.1.3 with a file baked into a
  declared volume.
