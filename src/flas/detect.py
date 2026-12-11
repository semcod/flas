"""Find flashable devices: USB serial ports, UF2 mass-storage drives and DFU devices. Reads nothing from flash."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .families import match_usb


@dataclass
class Device:
    kind: str                       # serial | uf2-drive | dfu
    path: str                       # port, mount point or dfu "vid:pid"
    families: list[str]
    label: str
    mode: str = "app"
    vid: int | None = None
    pid: int | None = None
    serial: str | None = None
    hints: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        out: dict[str, object] = {"kind": self.kind, "path": self.path, "families": self.families,
                                  "label": self.label, "mode": self.mode}
        if self.vid is not None:
            out["usb"] = f"{self.vid:04x}:{(self.pid or 0):04x}"
        if self.serial:
            out["serial"] = self.serial
        if self.hints:
            out["hints"] = self.hints
        return out


def stable_port(device: str, by_id_dir: str = "/dev/serial/by-id") -> str:
    """Prefer the persistent /dev/serial/by-id name, so a flash never lands on a renumbered port."""
    base = Path(by_id_dir)
    if base.is_dir():
        for link in sorted(base.iterdir()):
            try:
                if os.path.realpath(link) == os.path.realpath(device):
                    return str(link)
            except OSError:
                continue
    return device


def serial_devices() -> list[Device]:
    try:
        from serial.tools import list_ports
    except ImportError:  # pragma: no cover - pyserial is a dependency
        return []
    found = []
    for p in list_ports.comports():
        if p.vid is None:
            continue
        usb = match_usb(p.vid, p.pid)
        found.append(Device(
            kind="serial", path=stable_port(p.device),
            families=list(usb.families) if usb else ["unknown"],
            label=usb.label if usb else (p.description or "USB serial"),
            mode=usb.mode if usb else "uart", vid=p.vid, pid=p.pid, serial=p.serial_number,
            hints=dict(usb.hints) if usb else {},
        ))
    return found


def mount_roots() -> list[Path]:
    system = platform.system()
    if system == "Darwin":
        return [Path("/Volumes")]
    if system == "Windows":
        return [Path(f"{d}:\\") for d in "DEFGHIJKLMNOPQRSTUVWXYZ"]
    user = os.environ.get("USER", "")
    return [Path("/media") / user, Path("/run/media") / user, Path("/media"), Path("/mnt")]


def read_uf2_info(mount: Path) -> dict[str, str] | None:
    info = mount / "INFO_UF2.TXT"
    try:
        text = info.read_text(errors="replace")
    except OSError:
        return None
    out = {}
    for line in text.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def uf2_drives(roots: list[Path] | None = None) -> list[Device]:
    found = []
    seen = set()
    for root in roots if roots is not None else mount_roots():
        candidates = [root] if (root / "INFO_UF2.TXT").exists() else []
        try:
            candidates += [p for p in root.iterdir() if p.is_dir()]
        except OSError:
            pass
        for mount in candidates:
            info = read_uf2_info(mount)
            if info is None or str(mount) in seen:
                continue
            seen.add(str(mount))
            board = info.get("Board-ID", info.get("Model", mount.name))
            fams = guess_uf2_families(board)
            found.append(Device(kind="uf2-drive", path=str(mount), families=fams,
                                label=f"UF2 bootloader: {board}", mode="bootloader", hints=info))
    return found


def guess_uf2_families(board: str) -> list[str]:
    b = board.lower()
    for key, fam in (("rp2350", "rp2"), ("rp2", "rp2"), ("rpi", "rp2"), ("samd", "samd"), ("same5", "samd"),
                     ("nrf52", "nrf52"), ("esp32", "esp32"), ("stm32", "stm32")):
        if key in b:
            return [fam]
    return ["unknown"]


def dfu_devices() -> list[Device]:
    if not shutil.which("dfu-util"):
        return []
    try:
        out = subprocess.run(["dfu-util", "-l"], capture_output=True, text=True, timeout=10, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found, seen = [], set()
    for line in out.splitlines():
        if not line.startswith("Found DFU: ["):
            continue
        ids = line.split("[", 1)[1].split("]", 1)[0]
        if ids in seen:
            continue
        seen.add(ids)
        vid, pid = (int(x, 16) for x in ids.split(":"))
        usb = match_usb(vid, pid)
        found.append(Device(kind="dfu", path=ids, families=list(usb.families) if usb else ["unknown"],
                            label=usb.label if usb else "DFU device", mode="bootloader", vid=vid, pid=pid))
    return found


def all_devices() -> list[Device]:
    return serial_devices() + uf2_drives() + dfu_devices()
