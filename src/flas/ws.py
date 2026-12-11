"""A minimal RFC 6455 WebSocket client (enough for MicroPython WebREPL; no extensions, no TLS)."""
from __future__ import annotations

import base64
import hashlib
import os
import socket
import struct
from urllib.parse import urlparse

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OP_CONT, OP_TEXT, OP_BIN, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 8, 9, 10


class WebSocketError(ConnectionError):
    pass


class WebSocket:
    """Frames are read as one byte stream, like webrepl_cli.py, because WebREPL splits records freely."""

    def __init__(self, url: str, timeout: float = 10.0) -> None:
        u = urlparse(url)
        if u.scheme != "ws":
            raise WebSocketError("only ws:// is supported (WebREPL has no TLS)")
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        self.buf = b""
        key = base64.b64encode(os.urandom(16)).decode()
        path = u.path or "/"
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {u.hostname}:{u.port or 80}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1024)
            if not chunk:
                raise WebSocketError("connection closed during the handshake")
            head += chunk
        head, self.buf = head.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        if " 101 " not in lines[0] + " ":
            raise WebSocketError(f"handshake refused: {lines[0]}")
        accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        headers = {k.strip().lower(): v.strip() for k, v in (ln.split(":", 1) for ln in lines[1:] if ":" in ln)}
        if headers.get("sec-websocket-accept") != accept:
            raise WebSocketError("bad Sec-WebSocket-Accept")
        self.stream = b""

    def send(self, data: bytes | str) -> None:
        op = OP_TEXT if isinstance(data, str) else OP_BIN
        payload = data.encode() if isinstance(data, str) else data
        mask = os.urandom(4)
        n = len(payload)
        if n < 126:
            hdr = struct.pack("!BB", 0x80 | op, 0x80 | n)
        elif n < 65536:
            hdr = struct.pack("!BBH", 0x80 | op, 0x80 | 126, n)
        else:
            hdr = struct.pack("!BBQ", 0x80 | op, 0x80 | 127, n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(hdr + mask + masked)

    def _raw(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise WebSocketError("connection closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _frame(self) -> None:
        b0, b1 = self._raw(2)
        op, n = b0 & 0x0F, b1 & 0x7F
        if n == 126:
            (n,) = struct.unpack("!H", self._raw(2))
        elif n == 127:
            (n,) = struct.unpack("!Q", self._raw(8))
        mask = self._raw(4) if b1 & 0x80 else None
        payload = self._raw(n)
        if mask:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        if op == OP_CLOSE:
            raise WebSocketError("closed by the device")
        if op == OP_PING:
            self._send_ctrl(OP_PONG, payload)
            return
        if op in (OP_TEXT, OP_BIN, OP_CONT):
            self.stream += payload

    def _send_ctrl(self, op: int, payload: bytes) -> None:
        mask = os.urandom(4)
        self.sock.sendall(struct.pack("!BB", 0x80 | op, 0x80 | len(payload)) + mask
                          + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def read(self, n: int) -> bytes:
        while len(self.stream) < n:
            self._frame()
        out, self.stream = self.stream[:n], self.stream[n:]
        return out

    def read_until(self, marker: bytes, limit: int = 1 << 20) -> bytes:
        while marker not in self.stream:
            if len(self.stream) > limit:
                raise WebSocketError("too much data before the expected prompt")
            self._frame()
        i = self.stream.index(marker) + len(marker)
        out, self.stream = self.stream[:i], self.stream[i:]
        return out

    def close(self) -> None:
        try:
            self._send_ctrl(OP_CLOSE, b"")
        except OSError:
            pass
        self.sock.close()
