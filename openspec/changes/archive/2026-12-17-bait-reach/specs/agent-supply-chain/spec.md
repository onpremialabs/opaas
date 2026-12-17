# Spec Delta

## MODIFIED Requirements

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
