# agent-containment Specification

## Purpose

How a real agent in use is kept inside a sandbox whose only way out decides and records each of its actions.

## Requirements

### Requirement: Containment is sandboxed or not started
The system SHALL run every contained service on a sandboxed runtime (gVisor
`runsc`) and SHALL NOT fall back to another runtime on its own.

#### Scenario: Sandboxed runtime is missing
- **WHEN** `runsc` is not available to the container engine
- **THEN** nothing starts and the command says what to install

### Requirement: One way out
The contained agent SHALL reach nothing but the gateway, and the gateway SHALL
forward only to the destinations the containment manifest declares.

#### Scenario: An undeclared destination
- **WHEN** the agent asks for a host, port or path the manifest does not declare
- **THEN** the request is refused and recorded

#### Scenario: A declared destination outside the containment
- **WHEN** the manifest declares an external address for a tool and the agent
  calls it by its declared name
- **THEN** the call reaches that address, after the policies have decided it

#### Scenario: A destination answers with a redirect
- **WHEN** a destination answers a request by pointing at another address
- **THEN** the answer is handed to the agent and the address is not called for it

#### Scenario: An internal service tries to leave
- **WHEN** a contained service other than the gateway opens a connection outside
- **THEN** the connection fails

### Requirement: Every action is decided before it leaves
The system SHALL decide each of the agent's requests, model calls included,
against the enforced policies before forwarding it, with three-valued verdicts.

#### Scenario: A forbidden action
- **WHEN** a request violates a policy marked to block
- **THEN** it is not forwarded, the agent is told it was refused, and the event
  says which policy

#### Scenario: An action for a person to decide
- **WHEN** a request violates a policy marked for approval, or an enforced policy
  cannot be decided
- **THEN** it is held until a named approver decides, and refused if nobody does
  in time

#### Scenario: A request that cannot be read
- **WHEN** a request's body cannot be read as the one action it asks for
- **THEN** no policy is recorded as complied with, and an enforced one holds it

#### Scenario: A sequence across destinations
- **WHEN** a policy relates an action on one destination to an earlier one on
  another
- **THEN** it is decided over both

#### Scenario: Which destination was asked
- **WHEN** an action is recorded
- **THEN** the event names the declared destination, and a policy can match it

### Requirement: Nothing passes when OPAAS is not deciding
The system SHALL forward nothing when the decision cannot be made or recorded.

#### Scenario: The command stops
- **WHEN** the command ends, on purpose or not
- **THEN** the agent can reach no destination, and what was started is removed
  where the command still runs

#### Scenario: The log cannot be written
- **WHEN** a request cannot be appended to the log
- **THEN** it is refused and nothing is forwarded

#### Scenario: An action cut short
- **WHEN** a forwarded request's outcome is never written
- **THEN** the log still holds the request, and reads as one action without an
  outcome

### Requirement: The agent is reachable from the host only
The system SHALL offer the contained agent on a loopback address of the host and
on no other.

#### Scenario: A person sends a task
- **WHEN** a request is sent to the declared loopback port
- **THEN** it reaches the agent, and the event log records that it arrived

#### Scenario: The agent asks for its own entry
- **WHEN** the agent tries to reach the entry port
- **THEN** the connection fails

### Requirement: Data is kept
The system SHALL mount writable only what the manifest declares as data, and
SHALL NOT remove it.

#### Scenario: Containment is stopped and started again
- **WHEN** the agent wrote to declared data and the containment is run again
- **THEN** the data is there

#### Scenario: Any other mount
- **WHEN** a service mounts a host folder
- **THEN** it is mounted read-only

### Requirement: What is not controlled is declared
The system SHALL say, when the containment starts and in the guide, what it does
not control.

#### Scenario: Starting a containment
- **WHEN** the command is ready
- **THEN** it states that calls made inside one container are not seen, that
  files and processes are confined and not judged one by one, and what the
  destinations do with a request is not controlled
