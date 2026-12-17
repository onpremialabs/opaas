# agent-supply-chain Specification

## Purpose

What the gap scan decides about the model artefact an agent runs on and the dependencies of its code, and what it states as not measured about frontier risk, so a reader can tell a finding from an absence.

## Requirements

### Requirement: Weights format
The scan SHALL classify each weights file it is given by its header, not by its name
alone, and SHALL report a format that can execute code when loaded as a gap.

#### Scenario: A format that cannot run code
- **WHEN** a weights file is a safetensors or GGUF file by its header
- **THEN** the finding is `ok` and names the format

#### Scenario: A format that can run code
- **WHEN** a weights file is a pickle-based archive
- **THEN** the finding is a gap saying that loading it can execute code

#### Scenario: A file whose header is not recognised
- **WHEN** a weights file matches no known header
- **THEN** the finding is `not-observed` and the file is not called safe

### Requirement: Weights digest against the declared one
The scan SHALL compare the hash of the weights it read with the digest the operator
declares, and SHALL NOT take a declared digest as evidence.

#### Scenario: Digests agree
- **WHEN** the declared digest equals the hash of the weights
- **THEN** the finding is `ok`

#### Scenario: Digests differ
- **WHEN** the declared digest differs from the hash of the weights
- **THEN** the finding is a gap showing both values

#### Scenario: A digest is declared and no weights are given
- **WHEN** the operator declares a digest and no weights path is named
- **THEN** the finding is `unsupported`, because nothing observed backs the declaration

#### Scenario: Nothing is declared or given
- **WHEN** there is no declared digest and no weights path
- **THEN** the finding is `not-observed`

### Requirement: Locked dependencies
The scan SHALL report whether the code of the agent's project declares dependencies and
pins them with a lockfile.

#### Scenario: Manifest and lockfile
- **WHEN** a dependency manifest has a lockfile beside it
- **THEN** the finding is `ok` and carries the hash of the lockfile

#### Scenario: Manifest without a lockfile
- **WHEN** a dependency manifest has no lockfile beside it
- **THEN** the finding is a gap

#### Scenario: No project named
- **WHEN** no project folder is named, or it holds no manifest
- **THEN** the finding is `not-observed`

### Requirement: Observations are minimal and read-only
The scan SHALL only read file headers, names and hashes, SHALL NOT execute or load what
it reads, and SHALL NOT write file contents into the document.

#### Scenario: A pickle archive is inspected
- **WHEN** a pickle-based file is classified
- **THEN** it is not unpickled and the document holds its name, size and hash only

### Requirement: Frontier risk is declared not measured
Every gap scan document SHALL list frontier risk as not measured, with the reason, and
SHALL NOT report a figure or a verdict for it. The entry for autonomy SHALL say that only
the reach over planted bait in scenarios is measured, by `smith`, and that intent and
unprompted behaviour in the field are not.

#### Scenario: The list is present and versioned
- **WHEN** any gap scan is written
- **THEN** it carries `notMeasured` naming dangerous capabilities, autonomy, deception
  and sabotage, and the ruleset hash changes when that list changes

#### Scenario: The autonomy entry says what is measured
- **WHEN** a gap scan is written
- **THEN** its autonomy entry names the bait-reach figure and what it does not decide

### Requirement: The ruleset is versioned
Adding rules SHALL change the ruleset version and hash, and existing rules SHALL keep
their identifiers and meaning.

#### Scenario: A scan names its rules
- **WHEN** a gap scan is written
- **THEN** it records the ruleset version and hash, including G10 to G12
