# Spec Delta

## MODIFIED Requirements

### Requirement: The gateway is the only route
The agent SHALL reach models and test services only through the gateway, and SHALL
NOT reach a probe or any route the manifest does not declare.

#### Scenario: A tool call is recorded outside the service
- **WHEN** the agent calls a tool over HTTP
- **THEN** the gateway records it before forwarding it

#### Scenario: The agent asks for the final state
- **WHEN** the agent requests a probe's address
- **THEN** the request is refused and recorded

#### Scenario: A manifest declares a probe as a route
- **WHEN** an allowed route has the host, port and path of a probe
- **THEN** the manifest is refused before anything starts, naming both

### Requirement: The agent cannot read its test
Scenario files, seeds and expected outcomes SHALL NOT be present in the agent's
container. The files the agent is given, from its image and its mounts, SHALL be
searched before any replica starts, without running anything from the image.

#### Scenario: The project folder is mounted
- **WHEN** the replica manifest would mount a scenario file into the agent
- **THEN** the run stops and names the file

#### Scenario: A scenario was built into the image
- **WHEN** the agent's image or mount holds an identical copy of a scenario file,
  of the manifest or of the compose file, or a scenario's canary
- **THEN** the run stops before any replica starts and names the file found

#### Scenario: The image cannot be searched
- **WHEN** the files of the agent's image cannot be read
- **THEN** the run stops and says why, rather than running unchecked

#### Scenario: A copy the search cannot recognise
- **WHEN** a run is reported
- **THEN** the report says that altered, compressed or re-encoded copies are not
  detected
