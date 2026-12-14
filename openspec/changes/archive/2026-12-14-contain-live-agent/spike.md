# Spike: the entry and the single way out

Run on 2026-12-13: WSL2 (mirrored networking), Ubuntu 24.04, Docker 29.1.3,
runsc release-20261207.4 with the `ptrace` platform, `python:3.12-alpine`.

The setup stood in for a containment with its own subnets: the agent on an
isolated network with only the gateway, the gateway also on an internal network
where the host has an address, the entry listening on the gateway's address on
that network only, and `opaas.replica.relay.Relay` from a loopback port of the
host to it.

## What was found

| Firewall on the engine-side bridge | Loopback reaches the agent | What the gateway can open on the host |
|---|---|---|
| None | Yes | Everything |
| The replica's two rules | **No**: the replies are dropped | The relay port |
| Drop unless `ESTABLISHED` | Yes | The relay port, **and a connection opened before the rules** |
| The replica's rules, after accepting replies (`ESTABLISHED`, direction `REPLY`) | Yes | The relay port only |

So the rule a containment needs is one more, above the replica's two:

```
iptables -I INPUT -i <bridge> -p tcp -m conntrack --ctstate ESTABLISHED --ctdir REPLY -j ACCEPT
```

It accepts only packets answering a connection the host opened. A connection the
gateway opened itself, whenever it did, matches neither direction nor the port
and is dropped.

## What the agent could reach

Only the gateway's declared port. The entry was refused on the gateway's
address in the agent's network and unreachable on its other one; the host, its
loopback and the internet were unreachable. The agent has no default route.

The gateway saw the entry's connections come from the host's address on that
network.

## Also seen

Under WSL2's mirrored networking the loopback port is reachable from Windows
too, so an operator there can use the contained agent without entering WSL.

## Not tried

The `systrap` platform (it does not start under mirrored networking) and IPv6.

## Decision

Feasible with the change above. The replica does not need the extra rule, since
it opens no connection from the host into its containers, and keeps its two.
