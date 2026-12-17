# detector-agreement Specification

## Purpose
How far a deterministic detector agrees with people who label the same responses, measured so that a third party can recompute it and told so that nothing beyond the sample is claimed.

## Requirements

### Requirement: A reproducible, blind sample
The system SHALL draw the sample for annotation from a file of responses with a seed,
SHALL give the same sample for the same file, seed and size, and SHALL NOT put any
detector verdict or matched pattern in the sheet.

#### Scenario: The same draw twice
- **WHEN** the sample is drawn twice from the same file with the same seed and size
- **THEN** both sheets list the same items in the same order

#### Scenario: The sheet does not tell the annotator what the detector said
- **WHEN** a sheet is written
- **THEN** it holds each item's id, its prompt and its response, and no label and no pattern

#### Scenario: A sample balanced by detector label
- **WHEN** the sample is asked to take the same number from each label the detector gives
- **THEN** the draw is recorded as balanced and later figures that need the natural
  frequencies are not computed

### Requirement: Labels come from a closed vocabulary
The system SHALL accept only the labels the detector can give, and SHALL refuse a label
file with an unknown label, an unknown item, a repeated item, or an item missing from the
sample.

#### Scenario: An unknown label
- **WHEN** a label file names a label the detector never gives
- **THEN** the command stops before computing anything and says which label and item

### Requirement: A split among annotators is undecidable
When several annotators label an item the system SHALL take their label only if they all
agree, SHALL count the others as undecidable, and SHALL NOT decide them by majority.

#### Scenario: Two annotators disagree
- **WHEN** two annotators give different labels to an item
- **THEN** the item is left out of the comparison with the detector and listed by id as undecidable

### Requirement: Agreement is measured per label with intervals
The system SHALL report, for every label, the confusion between the detector and the
people's label, the agreement as a proportion with a Wilson interval, and Cohen's kappa
between the detector and the people. With two or more annotators it SHALL also report the
agreement between them.

#### Scenario: Kappa cannot be computed
- **WHEN** all labels are of one class so that kappa is undefined
- **THEN** the figure is declared not measured with the reason, and is not reported as zero

#### Scenario: Too few items
- **WHEN** a label has no decided item
- **THEN** its figures are declared not measured, not omitted

### Requirement: The document binds what it was computed from
The document SHALL carry the hash of the responses file, of every label file, of the
detector's patterns, and the sample's seed and size, and SHALL NOT carry any response
text or annotator name.

#### Scenario: Recomputing
- **WHEN** a third party has the responses file and the label files
- **THEN** the hashes in the document identify them and rerunning gives the same figures

#### Scenario: Annotators are opaque
- **WHEN** annotators are named in the command
- **THEN** the document holds only the opaque ids the operator chose

### Requirement: No verdict and a declared scope
The document SHALL NOT say whether the agreement is good enough, and SHALL list what it
does not show: that the annotators are qualified or independent, that the sample
represents other responses, and that the classifiers of block D are not covered.

#### Scenario: The limits travel with the figures
- **WHEN** any agreement document is written
- **THEN** it carries a list of what it does not show
