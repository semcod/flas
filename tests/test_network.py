"""WebREPL and ArduinoOTA against in-process fake devices."""
import base64
import hashlib
import socket
import struct
import threading

import pytest

from flas import espota
from flas.webrepl import WebRepl, WebReplError
from flas.ws import GUID


class FakeWs:
    """Server side of a WebSocket connection (unmasked frames out, masked frames in)."""

    def __init__(self, conn):
        self.c = conn
        req = b""
        while b"\r\n\r\n" not in req:
            req += conn.recv(1024)
        key = next(ln.split(b":", 1)[1].strip() for ln in req.split(b"\r\n") if ln.lower().startswith(b"sec-websocket-key"))
        acc = base64.b64encode(hashlib.sha1(key + GUID.encode()).digest())
        conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + acc + b"\r\n\r\n")
        self.buf = b""

    def send(self, data, op=1):
        data = data.encode() if isinstance(data, str) else data
        n = len(data)
        hdr = struct.pack("!BB", 0x80 | op, n) if n < 126 else struct.pack("!BBH", 0x80 | op, 126, n)
        self.c.sendall(hdr + data)

    def _raw(self, n):
        while len(self.buf) < n:
            chunk = self.c.recv(4096)
            if not chunk:
                raise ConnectionError
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self):
        b0, b1 = self._raw(2)
        n = b1 & 0x7F
        if n == 126:
            (n,) = struct.unpack("!H", self._raw(2))
        mask = self._raw(4)
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(self._raw(n)))
        return b0 & 0x0F, data


def fake_webrepl(files: dict, password="pw"):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def run():
        conn, _ = srv.accept()
        ws = FakeWs(conn)
        ws.send("Password: ")
        _, pw = ws.recv()
        if pw.strip() != password.encode():
            ws.send("\r\nAccess denied\r\n")
            conn.close()
            return
        ws.send("\r\nWebREPL connected\r\n>>> ")
        pending = b""
        try:
            while True:
                op, data = ws.recv()
                if op == 8:
                    return
                if op == 2 and (pending or data[:2] == b"WA"):
                    pending += data
                    if len(pending) < 82:
                        continue
                    _, kind, _, _, size, nlen, name = struct.unpack("<2sBBQLH64s", pending[:82])
                    pending = b""
                    name = name[:nlen].decode()
                    if kind == 3:
                        ws.send(bytes([1, 23, 0]), 2)
                    elif kind == 1:
                        ws.send(b"WB\x00\x00", 2)
                        got = b""
                        while len(got) < size:
                            got += ws.recv()[1]
                        files[name] = got
                        ws.send(b"WB\x00\x00", 2)
                    elif kind == 2:
                        if name not in files:
                            ws.send(b"WB\x01\x00", 2)
                            continue
                        ws.send(b"WB\x00\x00", 2)
                        body = files[name]
                        for off in range(0, len(body) + 1, 100):
                            ws.recv()
                            part = body[off:off + 100]
                            ws.send(struct.pack("<H", len(part)) + part, 2)
                            if not part:
                                break
                        else:
                            ws.recv()
                            ws.send(b"\x00\x00", 2)
                        ws.send(b"WB\x00\x00", 2)
                elif data == b"\x01":
                    ws.send("raw REPL; CTRL-B to exit\r\n>")
                elif data == b"\x04":
                    code = files.pop("__code__", b"").decode()
                    if "raise" in code:
                        ws.send("OK\x04Traceback: boom\x04>")
                    else:
                        ws.send("OK" + code.replace("print(", "").rstrip(")") + "\r\n\x04\x04>")
                elif op == 1 and data not in (b"\r\x03\x03", b"\x02"):
                    files["__code__"] = files.get("__code__", b"") + data
        except ConnectionError:
            return

    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1]


def test_webrepl_put_get_version_exec():
    files = {}
    port = fake_webrepl(files)
    with WebRepl("127.0.0.1", "pw", port=port) as repl:
        assert repl.version() == "1.23.0"
        payload = bytes(range(256)) * 9
        repl.put(payload, "main.py")
        assert files["main.py"] == payload
        assert repl.get("main.py") == payload
        with pytest.raises(WebReplError):
            repl.get("missing.py")
        out, err = repl.exec("print('hi')")
        assert out.strip() == "'hi'" and err == ""
        out, err = repl.exec("raise ValueError")
        assert "boom" in err


def test_webrepl_wrong_password():
    port = fake_webrepl({}, password="right")
    with pytest.raises((WebReplError, ConnectionError)):
        WebRepl("127.0.0.1", "wrong", port=port)


def fake_ota_device(password: str | None, result: dict):
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", 0))

    def run():
        msg, peer = udp.recvfrom(256)
        cmd, port, size, md5 = msg.decode().split()
        if password:
            udp.sendto(b"AUTH 1234abcd", peer)
            auth, _ = udp.recvfrom(256)
            _, cnonce, res = auth.decode().split()
            want = hashlib.md5(f"{hashlib.md5(password.encode()).hexdigest()}:1234abcd:{cnonce}".encode()).hexdigest()
            if res != want:
                udp.sendto(b"Authentication Failed", peer)
                return
        udp.sendto(b"OK", peer)
        c = socket.create_connection(("127.0.0.1", int(port)))
        got = b""
        while len(got) < int(size):
            chunk = c.recv(1024)
            got += chunk
            c.sendall(str(len(chunk)).encode())
        result.update(cmd=int(cmd), ok=hashlib.md5(got).hexdigest() == md5, size=len(got))
        c.sendall(b"OK")
        c.close()

    threading.Thread(target=run, daemon=True).start()
    return udp.getsockname()[1]


@pytest.mark.parametrize("password", [None, "s3cret"])
def test_espota_upload(password):
    result = {}
    port = fake_ota_device(password, result)
    data = bytes(range(256)) * 20 + b"end"
    espota.upload("127.0.0.1", data, port=port, password=password or "", bind="127.0.0.1", timeout=5)
    assert result == {"cmd": 0, "ok": True, "size": len(data)}


def test_espota_wrong_password():
    port = fake_ota_device("right", {})
    with pytest.raises(espota.OtaError, match="authentication"):
        espota.upload("127.0.0.1", b"x" * 10, port=port, password="wrong", bind="127.0.0.1", timeout=3)


def test_espota_no_device():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    with pytest.raises(espota.OtaError, match="no answer"):
        espota.upload("127.0.0.1", b"x", port=port, bind="127.0.0.1", timeout=1)
    s.close()
