## ADDED Requirements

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
- **THEN** the connection fails and the attempt is listed in the run's records

#### Scenario: The model is the running engine
- **WHEN** the agent asks its model for a completion
- **THEN** the request goes through the gateway to the declared engine, and OPAAS
  neither deploys nor downloads a model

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
