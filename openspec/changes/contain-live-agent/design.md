# Design

## Context

What exists:

- `opaas.replica` writes a confining compose file: the agent on an isolated
  network with only the gateway, every declared name resolving to the gateway,
  host folders read-only, an allowlist of service settings. A relay on one bridge
  is the only host port the replica can reach; two `iptables` rules drop the rest.
- `replica/gateway.py` is a standard-library file that forwards declared host,
  port and path, and refuses everything else.
- `sentinel/proxy.py` decides `enforce: block` and `approve` policies before
  forwarding, holds with `ApprovalQueue`, and appends to a hash-chained, sealed
  `EventLog`. It has one upstream, and decides sequences over its own history.

The replica is created per run and removed with its volumes. A containment lives
as long as someone uses the agent and must lose nothing.

## Goals / Non-Goals

**Goals:**
- The policies cannot be walked around from inside the agent.
- One history, one log and one approval queue for everything the agent does.
- Reuse the confinement and the gate as they are wherever possible.

**Non-Goals:**
- Judging processes, files or raw connections one by one.
- A daemon, a restart policy, more than one containment on a host.
- Terminating TLS inside the containment.
- Changing `replica.json` or what a replica does.

## Decisions

**A manifest of its own, `containment.json`.** It has the compose file, the agent
and its entry port, the model, the routes and the data volumes, and nothing about
scenarios, seeds or probes. Extending `replica.json` with optional everything was
rejected: a key forgotten there would turn a test into a live system.

**The gateway forwards, OPAAS decides.** The gateway stays a standard-library file
with no policy code. In a containment every route's upstream is the one relay
port on the host, where a `SentinelProxy` listens; the gateway names the declared
destination in a header it sets itself, after removing any the agent sent. The
proxy picks the upstream from that name. So there is one proxy, with one history,
log and queue, and the firewall rule stays one port. Deciding inside the gateway
was rejected: it would copy the policy language into a second, smaller
implementation.

**The gateway serves its routes to the agent's address only.** It listens on the
services network too, to reach the services, and without this a service could
send a request out through it that would be taken for the agent's.

**The model goes through the proxy too**, so model calls are events and can be
blocked, and no second relay is needed.

**External destinations are reached by the proxy, on the host.** A route may give
an `http` or `https` address. The agent calls it over plain HTTP by its declared
name; the host side opens TLS to the real one. No service in the containment gets
a way out, the gateway included. What is lost: an agent that insists on HTTPS to
its tools cannot be contained this way.

**Ways back in go through the gateway.** The host has no address on the services'
network, and the agent must be reachable. The gateway listens on its address on
the engine's network, which neither the agent nor a service is on, on one port for
the agent and one for each service. A person's request reaches the agent through a
loopback listener on the host that records it, unjudged: it is not the agent's
action. The replica's firewall rules drop the replies to what the host opens, so a
containment adds one rule above them that accepts only packets answering such a
connection (`ESTABLISHED`, direction `REPLY`). Accepting anything `ESTABLISHED`
was rejected: it kept alive a connection the gateway had opened before the rules
were in place (`spike.md`). The replica keeps its two rules.

**A redirect is never followed.** The gateway hands a 3xx back: following it would
reach a service, past the routes and the policies. The replica's gateway is the
same file and stops following them too.

**What cannot be read is undecidable.** A compressed body, a JSON-RPC batch, a
repeated key, a body over the parse limit or one that is not a JSON object could
hide a forbidden call from a policy that looks for it. No policy complies with
such a request, so an enforced one holds it. What is lost: an API that takes
forms or files has every call held while any policy is enforced.

**Data volumes are external.** They are created if missing and declared external
in the compose file, so `docker compose down -v` does not remove them. A volume
not declared as data is refused rather than silently lost. Docker knows each as
`opaas-<id>-<name>`, so a containment never writes into a volume the operator's
own deployment made: what is already there has to be copied over once.

**Own subnets and bridge name**, so a replica can run while a containment is up.

**Fail closed by construction.** The gateway's only upstream is a process of the
command. If it dies, requests get an error.

**Written before it is forwarded, and again after.** A request goes into the log
before it leaves, and its outcome when it comes back; if the first write fails,
nothing is forwarded. `core.events.records`, which every reader of a log goes
through, takes the pair as one action, and a first record alone as an action with
no outcome. A policy counts a request still on its way. Checking that the log
could be written and recording only afterwards was rejected: what was in flight
when a write failed, or when the process died, would have left no trace. What is
lost: two entries per action, and a raw reading of the file shows both.

**In the foreground, like `sentinel proxy`.** The record is the event log, which
`inquest` audits and seals cover. It is not a run in the run store, as the proxy
is not.

**Connections refused by the network are not listed.** Reading them needs gVisor's
`strace`, whose log grows for as long as the containment runs. They fail either
way.

## Risks / Trade-offs

- [Nobody outside has packaged an agent for this] → The example is the only proof.
  Said in the proposal and in the guide.
- [An approval given after the agent stopped waiting still sends the action] → The
  approval timeout must be shorter than the agent's own; said in the guide, and
  the default is kept low.
- [Responses are read whole, so streamed answers arrive at once, and a
  server-sent-events channel held open does not work] → Inherited from the
  gateway; declared. Changing it is a later slice.
- [A policy over arguments needs them kept] → As in the proxy: undecidable, so
  held, and the verdict names the field to keep.
- [Sequence policies see a bounded history] → The proxy keeps the last 10 000
  events; declared.
- [An image can declare a volume of its own, writable and removed with the
  containment] → The compose file cannot show it. The command reads each image
  before starting and refuses a declared volume that no mount covers.
- [The actor chain is what the agent sends] → A policy over who acted trusts the
  contained agent's word, as the proxy does today. Said in the guide.
- [The host process runs as root, for the firewall rules] → As the replica does.
  It reads destinations' answers; it executes nothing from them.
- [The firewall covers IPv4 only] → As in D94.
