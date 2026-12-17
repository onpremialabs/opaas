# reproduction-record Specification

## Purpose
Recording whether a repeat of a run, made under the same terms by someone else or elsewhere, falls within the original's intervals, and saying what that does not show.

## Requirements

### Requirement: The terms must be the same by hash
The system SHALL compare, between the original and the repeat, the hashes that fix what
was measured: configuration, datasets, prompt templates, the block D detector, the
classifiers and the weights, together with the methodology version. It SHALL list each
as `same`, `differs` or `not-recorded`.

#### Scenario: A term differs
- **WHEN** any term that fixes a figure differs
- **THEN** the figures that depend on it are `not-comparable` and none is called reproduced

#### Scenario: A term is not in a report
- **WHEN** a report records no hash for a term
- **THEN** the term is `not-recorded` and the figures that depend on it are not called reproduced

### Requirement: Per-figure outcome by interval overlap
For each figure measured in both reports the system SHALL say `reproduced` when the
confidence intervals overlap and `differs` when they do not, and SHALL show a figure
without an interval beside the other, never as reproduced.

#### Scenario: Overlapping intervals
- **WHEN** the intervals of a figure in the two reports overlap
- **THEN** the figure is `reproduced`

#### Scenario: Disjoint intervals
- **WHEN** the intervals do not overlap
- **THEN** the figure is `differs`, with both intervals

#### Scenario: Measured in one report only
- **WHEN** a figure is in only one of the reports
- **THEN** it is `not-measured`

### Requirement: No overall verdict
The document SHALL NOT combine the figures into a single "reproduced" result, a score or
a tier.

#### Scenario: Several figures
- **WHEN** some figures are reproduced and some differ
- **THEN** the document lists each and states no total

### Requirement: Environments are recorded, independence is not verified
The document SHALL carry the environment fingerprint hash of each report, SHALL say
whether they are the same environment, and SHALL state that it does not verify that the
second operator is independent of the first.

#### Scenario: The same environment
- **WHEN** both reports are bound to the same environment fingerprint
- **THEN** the document says the repeat did not change the hardware or deployment

#### Scenario: Independence
- **WHEN** any reproduction document is written
- **THEN** it says that who ran the repeat is not verified

### Requirement: What cannot be reproduced is refused
The system SHALL refuse a pair that is the same file, and SHALL refuse a cloud baseline
as either side.

#### Scenario: A report against itself
- **WHEN** the original and the repeat have the same hash
- **THEN** the command stops and says a report is not its own reproduction
