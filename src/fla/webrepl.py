"""MicroPython WebREPL: put / get files, read the version and run code, over ws://<host>:8266."""
from __future__ import annotations

import struct
from typing import Self

from .ws import WebSocket, WebSocketError

PUT, GET, VERSION = 1, 2, 3


class WebReplError(RuntimeError):
    pass


def _record(op: int, name: str = "", size: int = 0) -> bytes:
    fname = name.encode()
    if len(fname) > 64:
        raise WebReplError("WebREPL file names are limited to 64 bytes")
    return struct.pack("<2sBBQLH64s", b"WA", op, 0, 0, size, len(fname), fname)


class WebRepl:
    def __init__(self, host: str, password: str, port: int = 8266, timeout: float = 10.0) -> None:
        self.ws = WebSocket(f"ws://{host}:{port}/", timeout=timeout)
        self.ws.read_until(b"Password: ")
        self.ws.send(password + "\r")
        reply = self.ws.read_until(b"\r\n", limit=4096) + self.ws.read_until(b"\r\n", limit=4096)
        if b"WebREPL connected" not in reply:
            raise WebReplError("WebREPL refused the password")
        self.ws.read_until(b">>> ", limit=4096)   # the friendly REPL prompt that follows the greeting

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.ws.close()

    def _status(self) -> None:
        sig, code = struct.unpack("<2sH", self.ws.read(4))
        if sig != b"WB":
            raise WebReplError(f"unexpected WebREPL reply {sig!r}")
        if code != 0:
            raise WebReplError(f"WebREPL error {code} (missing file, full flash or bad path)")

    def version(self) -> str:
        self.ws.send(_record(VERSION))
        return ".".join(str(b) for b in self.ws.read(3))

    def put(self, data: bytes, remote: str, progress=None) -> None:
        rec = _record(PUT, remote, len(data))
        self.ws.send(rec[:10])
        self.ws.send(rec[10:])
        self._status()
        for off in range(0, len(data), 1024):
            self.ws.send(data[off:off + 1024])
            if progress:
                progress(min(off + 1024, len(data)), len(data))
        self._status()

    def get(self, remote: str) -> bytes:
        self.ws.send(_record(GET, remote))
        self._status()
        out = bytearray()
        while True:
            self.ws.send(b"\x00")
            (n,) = struct.unpack("<H", self.ws.read(2))
            if n == 0:
                break
            out += self.ws.read(n)
        self._status()
        return bytes(out)

    def exec(self, code: str, timeout: float = 30.0) -> tuple[str, str]:
        """Run code in the raw REPL; returns (stdout, stderr)."""
        self.ws.sock.settimeout(timeout)
        self.ws.send("\r\x03\x03")         # interrupt whatever runs
        self.ws.send("\x01")               # raw REPL
        self.ws.read_until(b"raw REPL; CTRL-B to exit\r\n>")
        for off in range(0, len(code), 256):
            self.ws.send(code[off:off + 256])
        self.ws.send("\x04")
        if self.ws.read(2) != b"OK":
            raise WebReplError("the raw REPL did not accept the code")
        out = self.ws.read_until(b"\x04")[:-1].decode(errors="replace")
        err = self.ws.read_until(b"\x04")[:-1].decode(errors="replace")
        self.ws.read_until(b">")
        self.ws.send("\x02")               # back to the friendly REPL
        return out, err


__all__ = ["WebRepl", "WebReplError", "WebSocketError"]
