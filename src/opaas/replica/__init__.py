"""The replica: a real agent and its test services, disposable and confined (D94).

`smith` drives an agent against OPAAS's mock tools. Here the agent keeps its own
tools, which is only safe because everything runs in containers on a sandboxed
runtime, on networks with no way out, recreated for every run. The manifest says
what runs; OPAAS writes the compose file that confines it, so no setting of the
operator's can open it.
"""

from __future__ import annotations


class ReplicaError(ValueError):
    """A replica that cannot be built or run, with what to do instead."""
