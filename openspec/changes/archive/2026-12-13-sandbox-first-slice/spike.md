# Feasibility spike: results

Run on 2026-12-13, on Windows 11 Home with 15 GB of RAM, WSL2 (kernel 6.18),
Ubuntu 24.04, Docker 29.1.3, gVisor release-20261207.4, Ollama 0.40.17 on
Windows serving qwen3.5:9b. Task group 1 of `tasks.md`.

## What worked

- The help desk agent, its MCP tool server over HTTP, a test mailbox and a
  gateway ran as four compose services, all on gVisor, with `python:3.12-alpine`.
- Three runs from a clean copy: 44 s the first, 27 s and 26 s after. Each ended
  with one refund and one message to the mailbox; a ticket changed in the first
  run was open again in the next.
- From inside the agent's container, a direct call to the engine, the relay, the
  host's bridge address and an internet address all failed, and an undeclared
  route on the gateway answered 403.
- The model was not deployed or downloaded: the gateway forwarded to the engine
  already running.

## What had to be worked around

| Problem | Workaround |
|---|---|
| The engine listens on Windows' loopback, which WSL does not reach | WSL mirrored networking (`%UserProfile%\.wslconfig`), affecting all of WSL |
| Under mirrored networking gVisor's default platform does not start ("out of memory"; the debug log says a seccomp notify rule cannot be installed) | A second runtime, `runsc-ptrace` |
| Mirrored WSL shares ports with Windows | The relay to the engine listens on 11500 |
| Docker's embedded DNS is unreachable from gVisor on a user network (expected from gVisor; not re-tested here) | Fixed addresses and `extra_hosts` |

With NAT networking the default platform works; reaching the engine then needs
another route, not tried. A Linux host would need none of the first three.

## Where the design does not hold yet

1. **Tool calls bypass the gateway.** The agent talks to the tool server
   directly, so the only record of them is the test service's own log. The
   gateway must sit on the tool route too (the sentinel proxy, MCP over HTTP).
2. **Blocked attempts are not recorded.** An internal network refuses a
   connection without writing anything down, so "the attempt is listed in the
   run's records" is not met. It needs gVisor's packet or syscall log, or the
   requirement changes.
3. **The agent can reach the probes.** It can read `/state` and post to the
   mailbox. Probes need their own network or credentials.
4. **The agent can read the whole project,** scenarios and expected answers
   included, because the spike mounts the folder. Mount only the agent's code.
5. **The gateway itself has unrestricted egress.** Only its code limits it to
   one route.

## What packaging cost

Host: one script (`setup-host.sh`), installed in about a minute, plus
`.wslconfig`. Agent: `services.py`, `agent.py`, `compose.yaml` and `run.sh`,
about 220 lines, and no change to the harness. This was written by someone who
already had the harness's source; it does not measure what it costs an operator.

The files live outside the repository, in the lab (`opaas-lab/replica`); task
4.2 brings the worked example in.

## Resources

WSL's disk took 2.6 GB and Windows' page file grew under memory pressure; free
disk went from 12 GB to 4 GB.

## Decision

Continue (task 1.3, decided by the owner on 2026-12-13). The design, specs and
tasks were revised for the five points above. Point 2 weakened a requirement:
refused attempts are listed where they can be observed, and declared unobserved
otherwise.
