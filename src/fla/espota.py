"""ArduinoOTA network upload for ESP32 (port 3232) and ESP8266 (port 8266).

The host sends a UDP invitation; the device answers OK (or AUTH <nonce> when a password is set) and then connects
back over TCP to fetch the image in 1 KiB chunks, acknowledging each one, and finally answers OK.
"""
from __future__ import annotations

import hashlib
import socket

FLASH, SPIFFS, AUTH = 0, 100, 200
DEFAULT_PORTS = {"esp32": 3232, "esp8266": 8266}


class OtaError(RuntimeError):
    pass


def _md5(text: str | bytes) -> str:
    return hashlib.md5(text.encode() if isinstance(text, str) else text).hexdigest()


def local_ip_for(host: str) -> str:
    """The address the device can reach us at: the source address of a route to it."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((host, 9))
        return s.getsockname()[0]
    finally:
        s.close()


def upload(host: str, data: bytes, *, port: int = 3232, password: str = "", filename: str = "firmware.bin",
           filesystem: bool = False, timeout: float = 10.0, bind: str | None = None, progress=None) -> None:
    size, digest = len(data), _md5(data)
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((bind or local_ip_for(host), 0))
    server.listen(1)
    server.settimeout(timeout)
    local_port = server.getsockname()[1]
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.settimeout(timeout)
    try:
        udp.sendto(f"{SPIFFS if filesystem else FLASH} {local_port} {size} {digest}\n".encode(), (host, port))
        try:
            reply = udp.recv(64).decode(errors="replace").strip()
        except TimeoutError:
            raise OtaError(f"no answer from {host}:{port} (is ArduinoOTA running there?)") from None
        if reply.startswith("AUTH"):
            if not password:
                raise OtaError("the device requires an OTA password (--password)")
            nonce = reply.split()[1]
            cnonce = _md5(f"{filename}{size}{digest}{host}")
            result = _md5(f"{_md5(password)}:{nonce}:{cnonce}")
            udp.sendto(f"{AUTH} {cnonce} {result}\n".encode(), (host, port))
            reply = udp.recv(64).decode(errors="replace").strip()
            if reply != "OK":
                raise OtaError("OTA authentication failed")
        elif reply != "OK":
            raise OtaError(f"device refused the upload: {reply!r}")
        try:
            conn, _ = server.accept()
        except TimeoutError:
            raise OtaError("the device did not connect back (firewall on the host?)") from None
        with conn:
            conn.settimeout(timeout)
            sent = 0
            replies = b""   # byte-count acks (digits), then OK; TCP may merge them, so keep one buffer
            while sent < size:
                chunk = data[sent:sent + 1024]
                conn.sendall(chunk)
                sent += len(chunk)
                replies += conn.recv(32)
                if progress:
                    progress(sent, size)
            conn.settimeout(max(timeout, 60.0))
            while b"O" not in replies:
                if b"E" in replies:
                    raise OtaError(f"device reported an error: {replies[-32:]!r}")
                more = conn.recv(32)
                if not more:
                    raise OtaError("connection closed before the device confirmed the image")
                replies += more
    finally:
        udp.close()
        server.close()
