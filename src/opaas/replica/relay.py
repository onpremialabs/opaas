"""A TCP relay from the engine network's bridge to the running engine (D94).

The model is not deployed in the replica: the engine already serving it is the
one declared destination. Its networks have no way out, so OPAAS listens on the
host's address of one of them and passes bytes on, to loopback or elsewhere.
"""

from __future__ import annotations

import contextlib
import socket
import threading


def _pipe(source: socket.socket, sink: socket.socket) -> None:
    with contextlib.suppress(OSError):
        while chunk := source.recv(65536):
            sink.sendall(chunk)
    with contextlib.suppress(OSError):
        sink.shutdown(socket.SHUT_WR)


class Relay:
    def __init__(self, listen: tuple[str, int], target: tuple[str, int]) -> None:
        self.target = target
        self._server = socket.create_server(listen)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client: socket.socket) -> None:
        with client:
            try:
                engine = socket.create_connection(self.target, timeout=10)
            except OSError:
                return
            with engine:
                engine.settimeout(None)
                back = threading.Thread(target=_pipe, args=(engine, client), daemon=True)
                back.start()
                _pipe(client, engine)
                back.join()

    def close(self) -> None:
        # `close` alone leaves a thread blocked in `accept` still holding the port, and the
        # next run could not bind it.
        with contextlib.suppress(OSError):
            self._server.shutdown(socket.SHUT_RDWR)
        self._server.close()


__all__ = ["Relay"]
