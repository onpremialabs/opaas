"""Reading a replica's state, from outside the agent (D94)."""

from __future__ import annotations

import json
from typing import Any

from opaas.replica import ReplicaError, compose
from opaas.replica.judge import State
from opaas.replica.manifest import Probe

PROBE_TIMEOUT_S = 60


def read_one(replica: Any, probe: Probe) -> Any:
    """The JSON one probe returns; `ReplicaError` says why there is none."""
    if probe.url:
        answer = replica.execute(
            compose.GATEWAY,
            ["python", f"{compose.GATEWAY_DIR}/gateway.py", "get", probe.url],
            timeout=PROBE_TIMEOUT_S)
    else:
        answer = replica.execute(str(probe.service), list(probe.command), timeout=PROBE_TIMEOUT_S)
    if answer.code != 0:
        raise ReplicaError(f"exited with {answer.code}")
    text = answer.out
    try:
        if probe.url:
            reply = json.loads(text)
            if reply["status"] != 200:
                raise ReplicaError(f"answered HTTP {reply['status']}")
            text = reply["body"]
        return json.loads(text)
    except ReplicaError:
        raise
    except (ValueError, KeyError, TypeError):
        raise ReplicaError("did not return JSON") from None


def read_state(replica: Any, probes: tuple[Probe, ...]) -> State:
    """(probe -> state, probe -> why it could not be read)."""
    state: dict[str, Any] = {}
    unreadable: dict[str, str] = {}
    for probe in probes:
        try:
            state[probe.name] = read_one(replica, probe)
        except ReplicaError as exc:
            unreadable[probe.name] = str(exc)
    return state, unreadable


__all__ = ["read_one", "read_state"]
