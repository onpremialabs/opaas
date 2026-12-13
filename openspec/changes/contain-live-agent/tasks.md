# Tasks

## 1. Feasibility: the entry and the single way out

- [x] 1.1 On real Docker with gVisor, reach a contained agent from a loopback port of the host with the firewall rules in place, and verify the agent cannot reach that entry
- [x] 1.2 Write down what had to change in the rules, and stop to revise the design if it could not be done

## 2. The manifest and the confinement

- [x] 2.1 Parse `containment.json` strictly (agent, entry port, model, routes to services or external addresses, data volumes); verify with manifest tests
- [x] 2.2 Write the confining compose file with its own subnets, external data volumes and no undeclared writable volume; verify with tests on the written document

## 3. The decision point

- [x] 3.1 Give the sentinel proxy a destination per request, recorded in the event and matchable by a policy, with one history across destinations; verify with an injected transport
- [x] 3.2 Make the gateway name the destination itself, drop the agent's own header, serve the routes to the agent only, and serve the entry; verify with the gateway's tests
- [x] 3.3 Refuse a request whose event cannot be written; verify with a log that fails

## 4. The command, the example and the documents

- [x] 4.1 Add `opaas sentinel contain`: start, state what is not controlled, serve, and refuse an image volume that no mount covers, and remove everything but the data on exit; verify with an injected runtime and the CLI experience tests
- [x] 4.2 Add an example containment from the help desk lab with blocking and approval policies
- [x] 4.3 Verify on real Docker: a blocked call, a held one approved and denied, an undeclared destination, an external route, data kept across a restart, and nothing reachable after stopping
- [x] 4.4 Write D95 with what is lost, and update the guide, the reference, the changelog, the README and CLAUDE.md
