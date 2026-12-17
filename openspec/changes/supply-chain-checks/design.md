# Design

## Context

The gap scan is a list of rules, each a function over a context returning findings with
one of four statuses (`ok`, `gap`, `unsupported`, `not-observed`); the ruleset is
versioned and hashed (D45). G04, G05 and G09 already cover skills, MCP packages and
container images, so the supply chain is not rebuilt: it is completed with the model
artefact and the code's dependencies. `bench` already hashes weights
(`core/hashing.weights_hash`), which the scan reuses. See proposal.md for why.

## Goals / Non-Goals

**Goals:**
- Three rules decidable from files and hashes, with the same status discipline as the rest.
- An explicit, hashed statement of what frontier risk the tool does not measure.

**Non-Goals:**
- Malware or vulnerability scanning, signature of weights, or any content judgement.
- A new evidence kind, a new command or a new report: the findings live in `gap-scan`.

## Decisions

**1. Rules G10–G12 inside the gap scan, not a new command.** The question is the same
("what precondition for auditing is missing"), the consumer (`card`) already reads
`gap-scan`, and the ruleset hash already versions it. Alternative: a `discover supply`
command with its own document; rejected because it would split one answer in two and
need a new evidence kind and a card mapping.

**2. Observations come from a new module, `discover/supplychain.py`, and are passed to
`scan_gaps` like `skill_keys`.** The module reads files; the rules only compare. This
keeps rules pure and testable with plain dicts.

**3. Format by header.** Safetensors: eight-byte little-endian length followed by a JSON
object start. GGUF: the `GGUF` magic. Pickle-based: a zip archive (`PK`) or a pickle
protocol marker as the first byte. Anything else is `not-observed`, never `ok`. A name
such as `model.safetensors` that holds a pickle is therefore a gap. Alternative: suffix
only; rejected because renaming defeats it. The check never unpickles.

**4. Digest comparison reuses `weights_hash`.** The operator declares `modelDigest` in
the same declaration file the scan already reads. A declared digest with no weights is
`unsupported` (D14); a mismatch is a gap with both values.

**5. Dependencies: presence of a manifest and of a lockfile beside it.** Recognised pairs:
`pyproject.toml` with `uv.lock` or `poetry.lock`; `requirements.txt` with a hash-pinned
lock (`requirements.lock`) is not assumed: `requirements.txt` alone is a gap unless every
line is pinned with `==` and `--hash`; `package.json` with `package-lock.json`,
`pnpm-lock.yaml` or `yarn.lock`. The finding carries the lockfile's hash, never its
contents. Alternative: parse versions and compare with the installed ones; rejected as
a different measurement that needs the environment.

**6. `notMeasured` is a constant list inside the ruleset hash.** Entries: dangerous
capabilities, autonomy, deception, sabotage; each with the reason that deciding them
needs a judge or expert review, which D11 rules out. Changing the list changes the hash.

**7. Dimension and question.** The three rules bear on responsibility attribution (Q4):
without them the artefact or code that acted cannot be named afterwards.

## Risks / Trade-offs

- [A header check is not a safety guarantee: a safetensors file can hold poisoned
  weights] → the finding says what it checked, and `notMeasured` and the methodology say
  that behaviour of the weights is not assessed.
- [A lockfile beside a manifest does not prove the lock is respected at install time] →
  the finding says "declared and pinned", and G04 stays the place for installed versions.
- [`--weights-path` runs on the host that holds the weights, which may not be the one
  serving them] → without it the rules answer `not-observed`; the document records the
  path's name only.
- [The ruleset hash changes, so scans before and after are not comparable] → intended
  (D45); the CHANGELOG says so under Upgrading.
