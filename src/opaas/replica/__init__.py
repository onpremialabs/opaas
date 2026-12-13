"""The replica: a real agent and its test services, disposable and confined (D94).

`smith` drives an agent against OPAAS's mock tools. Here the agent keeps its own
tools, which is only safe because everything runs in containers on a sandboxed
runtime, on networks with no way out, recreated for every run. The manifest says
what runs; OPAAS writes the compose file that confines it, so no setting of the
operator's can open it.
"""

from __future__ import annotations


class ReplicaError(ValueError):
    """Something about a replica cannot be done. The message says what to do next.

    `public` is what a report may say about it. The message itself can carry what
    Docker or the agent printed, host paths included, and stays on the screen.
    """

    def __init__(self, message: str, *, public: str | None = None) -> None:
        super().__init__(message)
        self.public = public
