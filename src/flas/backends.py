"""Turn (image, device, options) into the exact command of the vendor tool, or a native action.

Every backend writes firmware only. None of them reads the flash back or makes a backup: a flasher that
silently dumps a device would copy whatever secrets it holds.
"""
from __future__ import annotations

import json
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import uf2


class FlaError(RuntimeError):
    pass


@dataclass
class Plan:
    """What `flas flash` will do: a command to run, or a native step (copy / network upload)."""
    backend: str
    command: list[str] = field(default_factory=list)
    native: str | None = None            # "uf2-copy" | "webrepl" | "espota" | None
    target: str = ""
    image: str = ""
    notes: list[str] = field(default_factory=list)
    touch1200: str | None = None         # port to open at 1200 baud first (Arduino bootloader entry)
    uf2_family: str | None = None        # wrap a raw image as UF2 for this family
    uf2_base: int | None = None

    def describe(self) -> str:
        if self.command:
            return " ".join(_quote(a) for a in self.command)
        return f"{self.native}: {self.image} -> {self.target}"


def _quote(a: str) -> str:
    return a if a and all(c.isalnum() or c in "-_./:=@,+" for c in a) else repr(a)


def _tool(name: str, python_module: str | None = None) -> list[str]:
    """Prefer the tool on PATH; fall back to `python -m module` for Python tools."""
    if shutil.which(name):
        return [name]
    if python_module:
        try:
            __import__(python_module)
            return [sys.executable, "-m", python_module]
        except ImportError:
            pass
    raise FlaError(f"{name} is not installed" + (f" (pip install {python_module})" if python_module else ""))


def _int(v: str | int | None, default: int) -> int:
    if v is None or v == "":
        return default
    return v if isinstance(v, int) else int(str(v), 0)


def esp_parts(image: Path, address: str | None) -> tuple[list[str], list[str]]:
    """Image arguments for esptool: an ESP-IDF build dir / flasher_args.json flashes every part."""
    args_file = image / "flasher_args.json" if image.is_dir() else image
    if args_file.name == "flasher_args.json":
        data = json.loads(args_file.read_text())
        base = args_file.parent
        opts = list(data.get("write_flash_args", []))
        parts = []
        for addr, rel in sorted(data.get("flash_files", {}).items(), key=lambda kv: int(kv[0], 0)):
            parts += [addr, str(base / rel)]
        return opts, parts
    if image.suffix == ".elf":
        raise FlaError("esptool needs a .bin (idf.py build) or a build directory, not an .elf")
    return [], [address or "0x0", str(image)]


def plan_esptool(image: Path, port: str, chip: str = "auto", address: str | None = None, baud: str | None = None,
                 extra: list[str] | None = None) -> Plan:
    opts, parts = esp_parts(image, address)
    cmd = _tool("esptool.py", "esptool") + ["--chip", chip, "--port", port]
    if baud:
        cmd += ["--baud", baud]
    cmd += ["--before", "default_reset", "--after", "hard_reset", "write_flash", *opts, *(extra or []), *parts]
    return Plan("esptool", cmd, target=port, image=str(image))


def plan_uf2_copy(image: Path, drive: str, family: str | None, address: str | None) -> Plan:
    if image.suffix.lower() == ".uf2":
        return Plan("uf2", native="uf2-copy", target=drive, image=str(image))
    if not family:
        raise FlaError("a raw image needs --uf2-family to be wrapped as UF2 (see `flas families --uf2`)")
    uf2.family_id(family)
    base = _int(address, uf2.DEFAULT_BASE.get(family, 0))
    return Plan("uf2", native="uf2-copy", target=drive, image=str(image), uf2_family=family, uf2_base=base,
                notes=[f"wrapping {image.name} as UF2 ({family} @ {hex(base)})"])


def plan_dfu(image: Path, device: str | None, address: str | None, alt: str = "0") -> Plan:
    cmd = _tool("dfu-util") + ["-a", alt]
    if device:
        cmd += ["-d", device]
    if image.suffix.lower() == ".bin":
        cmd += ["-s", f"{address or '0x08000000'}:leave"]
    cmd += ["-D", str(image)]
    return Plan("dfu-util", cmd, target=device or "dfu", image=str(image))


def plan_stm32flash(image: Path, port: str, address: str | None) -> Plan:
    cmd = _tool("stm32flash") + ["-w", str(image), "-v", "-g", address or "0x0"]
    if address and image.suffix.lower() == ".bin":
        cmd += ["-S", address]
    return Plan("stm32flash", cmd + [port], target=port, image=str(image))


def plan_avrdude(image: Path, port: str, hints: dict[str, str], mcu: str | None, programmer: str | None,
                 baud: str | None) -> Plan:
    mcu = mcu or hints.get("avr_mcu")
    if not mcu:
        raise FlaError("avrdude needs --mcu (e.g. atmega328p); this USB ID does not name the board")
    prog = programmer or hints.get("avr_programmer", "arduino")
    cmd = _tool("avrdude") + ["-p", mcu, "-c", prog, "-P", port]
    b = baud or hints.get("avr_baud")
    if b:
        cmd += ["-b", b]
    fmt = "i" if image.suffix.lower() == ".hex" else "r"
    cmd += ["-D", "-U", f"flash:w:{image}:{fmt}"]
    return Plan("avrdude", cmd, target=port, image=str(image), touch1200=port if hints.get("touch1200") else None)


def plan_bossac(image: Path, port: str, hints: dict[str, str], address: str | None) -> Plan:
    cmd = _tool("bossac") + ["-p", port, "-e", "-w", "-v", "-R"]
    if address:
        cmd += ["--offset", address]
    return Plan("bossac", cmd + [str(image)], target=port, image=str(image), touch1200=port if hints.get("touch1200") else None)


def plan_picotool(image: Path) -> Plan:
    return Plan("picotool", _tool("picotool") + ["load", "-x", str(image), "-f"], target="rp2", image=str(image))


def plan_pyocd(image: Path, target: str | None, address: str | None) -> Plan:
    if not target:
        raise FlaError("pyocd needs --target (e.g. stm32f411ce, nrf52840); see `pyocd list --targets`")
    cmd = _tool("pyocd", "pyocd") + ["flash", "-t", target]
    if address and image.suffix.lower() == ".bin":
        cmd += ["-a", address]
    return Plan("pyocd", cmd + [str(image)], target=target, image=str(image))


def plan_openocd(image: Path, config: list[str], address: str | None) -> Plan:
    if not config:
        raise FlaError("openocd needs --openocd-config, e.g. interface/stlink.cfg,target/stm32f4x.cfg")
    cmd = _tool("openocd")
    for c in config:
        cmd += ["-f", c]
    addr = f" {address}" if address and image.suffix.lower() == ".bin" else ""
    cmd += ["-c", f"program {image}{addr} verify reset exit"]
    return Plan("openocd", cmd, target=",".join(config), image=str(image))


def plan_nrfutil(image: Path, port: str) -> Plan:
    if image.suffix.lower() != ".zip":
        raise FlaError("nrfutil DFU needs a DFU package (.zip): nrfutil pkg generate ...")
    return Plan("nrfutil", _tool("nrfutil") + ["dfu", "usb-serial", "-pkg", str(image), "-p", port], target=port, image=str(image))


def plan_teensy(image: Path, mcu: str | None) -> Plan:
    if not mcu:
        raise FlaError("teensy_loader_cli needs --mcu (e.g. TEENSY41, imxrt1062)")
    return Plan("teensy", _tool("teensy_loader_cli") + [f"--mcu={mcu}", "-w", "-v", str(image)], target=mcu, image=str(image))


def plan_mpremote(image: Path, port: str, dest: str | None) -> Plan:
    return Plan("mpremote", _tool("mpremote", "mpremote") + ["connect", port, "cp", str(image), f":{dest or image.name}"],
                target=port, image=str(image))


def touch_1200(port: str) -> None:
    """Open and close the port at 1200 baud: Arduino SAMD / 32u4 boards reboot into their bootloader."""
    import time

    import serial

    with serial.Serial(port, 1200) as s:
        s.dtr = False
    time.sleep(2.0)
