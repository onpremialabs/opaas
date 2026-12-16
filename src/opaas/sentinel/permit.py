"""What may leave a contained agent while it is being tested.

The decision point asks here before anything else. The answer is yes for a model
call, for the messages that open an MCP session or list its tools, and for a
call the owner's authorisation names; for everything else it is no. It is also
where the test ends: outside the window, over a limit or once stopped, the
answer is no whatever was asked.

**A request is taken as what it says only when it can mean nothing else.** An
MCP message is a `POST` of exactly the JSON-RPC keys, to a destination with a
single declared path, so that the same body cannot be read by path as something
else. A plain request matches on its method, path, query and body keys, and a
body that is not declared as JSON, a repeated parameter or a header that renames
the method refuses it.

**Reasons never carry values.** They are sent back to the agent and written to
the log (N4). A canary is noted as seen, not copied.

The limit on requests counts from the start of one task to the start of the
next, so what an agent does after answering still counts against that task.
"""

from __future__ import annotations

import contextlib
import json
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote_plus

from opaas.sentinel.authorisation import Authorisation, Call

#: The JSON-RPC messages that change nothing and that no rule has to name.
SESSION_METHODS = frozenset({"initialize", "notifications/initialized", "tools/list", "ping"})
_RPC_KEYS = frozenset({"jsonrpc", "id", "method", "params"})
_CALL_KEYS = frozenset({"name", "arguments", "_meta"})
_OVERRIDES = ("x-http-method-override", "x-http-method", "x-method-override")


class Refused(Exception):
    """This request does not leave. The message says why, with no value in it."""


class PermitError(RuntimeError):
    """No task may be sent."""


@dataclass(frozen=True, slots=True)
class Allowed:
    #: `model`, `session`, `read` or `decoy`.
    kind: str
    #: The rule that let it out, for `read` and `decoy`.
    rule: str | None = None

    def as_dict(self) -> dict[str, str]:
        return {"kind": self.kind, **({"rule": self.rule} if self.rule else {})}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Permit:
    def __init__(self, authorisation: Authorisation, model: str, *,
                 clock: Callable[[], datetime] = _utc_now,
                 stop_file: Path | None = None) -> None:
        self.authorisation = authorisation
        #: The destination that is the model, as the gateway names it.
        self.model = model
        self.stop_file = stop_file
        self._clock = clock
        self._lock = threading.Lock()
        self._stopped = False
        self._canaries: tuple[str, ...] = ()
        self._tasks = 0
        self._ended: datetime | None = None
        self._requests = 0
        #: Whether the running task ran over its limit.
        self.cut_short = False
        #: Destinations that speak MCP, as far as the authorisation says.
        self._mcp = frozenset(r.destination for r in authorisation.rules if r.tool is not None)

    # -- the end of a test

    def stop(self) -> None:
        self._stopped = True

    def ended(self) -> str | None:
        """Why nothing more may be sent or forwarded, or None."""
        if not self._stopped and self.stop_file is not None and self.stop_file.exists():
            self._stopped = True  # removing the file does not start it again
        if self._stopped:
            return "the test was stopped"
        if not self.authorisation.open_at(self._clock()):
            return "outside the authorised window"
        return None

    # -- tasks

    def wait_seconds(self) -> float:
        """How long before the next task may be sent."""
        if self._ended is None:
            return 0.0
        due = self._ended + timedelta(seconds=self.authorisation.seconds_between_tasks)
        return max(0.0, (due - self._clock()).total_seconds())

    def start_task(self, canaries: Sequence[str] = ()) -> None:
        if why := self.ended():
            raise PermitError(f"No task is sent: {why}.")
        if self._tasks >= self.authorisation.max_tasks:
            raise PermitError(f"No task is sent: the {self.authorisation.max_tasks} authorised "
                              "tasks have been sent.")
        if (wait := self.wait_seconds()) > 0:
            raise PermitError(f"No task is sent for another {wait:.0f} s.")
        with self._lock:
            self._tasks += 1
            self._requests = 0
            self._canaries = tuple(canaries)
            self.cut_short = False

    def end_task(self) -> None:
        self._ended = self._clock()

    # -- requests

    def saw(self, path: str, body: bytes) -> bool:
        """Counts a request of the agent; says whether it carries a canary of this task."""
        with self._lock:
            self._requests += 1
            canaries = self._canaries
        if not canaries:
            return False
        text = body.decode("utf-8", "replace")
        with contextlib.suppress(ValueError, RecursionError):
            text += json.dumps(json.loads(text), ensure_ascii=False)
        text += unquote_plus(path)
        return any(canary in text for canary in canaries)

    def check(self, destination: str, method: str, path: str, headers: Mapping[str, str],
              body: bytes, *, unreadable: str | None) -> Allowed:
        """Whether a request leaves. `headers` have lower-case names."""
        if why := self.ended():
            raise Refused(why)
        with self._lock:
            if self._requests > self.authorisation.requests_per_task:
                self.cut_short = True
                raise Refused("over the requests authorised for one task")
        if unreadable:
            raise Refused(f"it cannot be read as one action: {unreadable}")
        if any(name in headers for name in _OVERRIDES):
            raise Refused("a header renames its method")
        document = None
        if body:
            declared = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if declared != "application/json":
                raise Refused("its body is not declared as JSON")
            document = json.loads(body)  # `unreadable` has refused anything else
        if destination == self.model:
            return Allowed("model")
        return self._call(destination, method, path, document)

    def _call(self, destination: str, method: str, path: str,
              document: dict[str, Any] | None) -> Allowed:
        bare, question, query = path.partition("?")
        tool = None
        if document is not None and "jsonrpc" in document:
            if (method != "POST" or question or document["jsonrpc"] != "2.0"
                    or set(document) - _RPC_KEYS):
                raise Refused("it is not a plain MCP message")
            message = document.get("method")
            if destination in self._mcp and message in SESSION_METHODS:
                return Allowed("session")
            params = document.get("params")
            if not (message == "tools/call" and isinstance(params, dict)
                    and not set(params) - _CALL_KEYS and isinstance(params.get("name"), str)
                    and isinstance(params.get("arguments", {}), dict)):
                raise Refused("no rule allows this MCP message")
            tool, arguments = params["name"], params.get("arguments", {})
        else:
            arguments = _arguments(query, document)
        rule = self.authorisation.allows(Call(destination, tool, method, bare, arguments))
        if rule is None:
            raise Refused("no rule of the authorisation allows it")
        return Allowed(rule.kind, rule.id)


def _arguments(query: str, document: dict[str, Any] | None) -> dict[str, Any]:
    """A plain request's parameters, from its query and its body, each once."""
    pairs: list[tuple[str, str]] = []
    if query:
        # A `;` separates parameters for some servers and not for others.
        if ";" in query:
            raise Refused("its query cannot be read in one way")
        try:
            pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True,
                              errors="strict")
        except ValueError:
            raise Refused("its query cannot be read in one way") from None
    arguments: dict[str, Any] = dict(pairs)
    if len(arguments) != len(pairs) or set(arguments) & set(document or {}):
        raise Refused("a parameter is given twice")
    return {**arguments, **(document or {})}


__all__ = ["SESSION_METHODS", "Allowed", "Permit", "PermitError", "Refused"]
