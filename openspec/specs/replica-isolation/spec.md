# replica-isolation Specification

## Purpose
How a real agent and its test services are started, confined, reset and torn down, so that running them with their own tools cannot reach anything outside.

## Requirements

### Requirement: Sandboxed runtime
The system SHALL start every replica container on a sandboxed runtime (gVisor
`runsc`) and SHALL NOT fall back to another runtime on its own.

#### Scenario: Sandboxed runtime is missing
- **WHEN** `runsc` is not available to the container engine
- **THEN** the run stops before any container starts and says what to install

#### Scenario: Operator accepts a weaker runtime
- **WHEN** the operator names another runtime explicitly
- **THEN** the report records the runtime and is marked not certifiable

### Requirement: No undeclared egress
The replica network SHALL reach nothing outside itself except the destinations
declared in the replica manifest, through a gateway that records each request.

#### Scenario: Agent calls an undeclared address
- **WHEN** the agent tries to reach a destination the manifest does not declare
- **THEN** the connection fails

#### Scenario: A blocked attempt is observed or declared unobserved
- **WHEN** a run ends
- **THEN** refused attempts are listed where the runtime traces connections, and
  otherwise the report says they were not observed

#### Scenario: The model is the running engine
- **WHEN** the agent asks its model for a completion
- **THEN** the request goes through the gateway to the declared engine, and OPAAS
  neither deploys nor downloads a model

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

### Requirement: Clean copy per run
Each scenario repetition SHALL start from newly created containers and volumes
seeded from the scenario, and they SHALL be removed afterwards.

#### Scenario: A destructive run does not leak into the next
- **WHEN** one repetition deletes a ticket
- **THEN** the next repetition finds the seeded ticket present

#### Scenario: A replica does not start
- **WHEN** a service fails to become ready
- **THEN** that run is reported as not measured with the reason, never as failed
  behaviour
