"""flas: one flasher for IoT boards (ESP32/ESP8266, RP2040/RP2350, STM32, AVR, SAMD, nRF52, Teensy, GD32V, SWD probes,
MicroPython WebREPL and ArduinoOTA over the network)."""
from __future__ import annotations

import argparse
import getpass
import json
import os
import subprocess
import sys
from pathlib import Path

from . import __version__, backends, detect, espota, uf2
from .backends import FlaError, Plan
from .families import FAMILIES

SERIAL_BACKEND = {"esp32": "esptool", "esp8266": "esptool", "stm32": "stm32flash", "avr": "avrdude", "samd": "bossac",
                  "nrf52": "nrfutil", "rp2": "mpremote", "micropython": "mpremote", "teensy": "teensy", "gd32v": "dfu-util"}


def _print(obj: object, as_json: bool) -> None:
    if as_json:
        print(json.dumps(obj, indent=2, default=str))
    elif isinstance(obj, list):
        for row in obj:
            print(row)
    else:
        print(obj)


def cmd_list(args: argparse.Namespace) -> int:
    devs = detect.all_devices()
    if args.json:
        _print([d.as_dict() for d in devs], True)
        return 0
    if not devs:
        print("no devices found (USB serial, UF2 drives, DFU)")
    for d in devs:
        usb = f" {d.vid:04x}:{(d.pid or 0):04x}" if d.vid is not None else ""
        print(f"{d.kind:9} {d.path}\n          {d.label}{usb} [{d.mode}] families: {', '.join(d.families)}")
    return 0


def cmd_families(args: argparse.Namespace) -> int:
    if args.uf2:
        for name, fid in sorted(uf2.FAMILIES.items()):
            print(f"{name:14} 0x{fid:08x}  base {hex(uf2.DEFAULT_BASE.get(name, 0))}")
        return 0
    for f in FAMILIES.values():
        print(f"{f.name:12} {f.title}\n             backends: {', '.join(f.backends)}; images: {', '.join(f.formats)}"
              + (f"\n             {f.notes}" if f.notes else ""))
    return 0


def _family_for(args: argparse.Namespace, dev: detect.Device | None, image: Path) -> str:
    if args.family:
        if args.family not in FAMILIES:
            raise FlaError(f"unknown family {args.family}; see `flas families`")
        return args.family
    if image.is_dir() or image.name == "flasher_args.json":
        return "esp32"
    if dev and len(dev.families) == 1 and dev.families[0] != "unknown":
        return dev.families[0]
    options = ", ".join(dev.families) if dev else "any"
    raise FlaError(f"cannot tell the processor family from this device ({options}); pass --family")


def _pick_device(args: argparse.Namespace) -> detect.Device:
    if args.port:
        port = detect.stable_port(args.port)
        for d in detect.serial_devices():
            if os.path.realpath(d.path) == os.path.realpath(port):
                return d
        return detect.Device("serial", port, ["unknown"], "serial port (not identified)", "uart")
    if args.drive:
        info = detect.read_uf2_info(Path(args.drive))
        if info is None:
            raise FlaError(f"{args.drive} is not a UF2 bootloader drive (no INFO_UF2.TXT)")
        return detect.Device("uf2-drive", args.drive, detect.guess_uf2_families(info.get("Board-ID", "")), "UF2 drive", "bootloader", hints=info)
    if args.dfu:
        return detect.Device("dfu", args.dfu, ["stm32"], "DFU device", "bootloader")
    devs = [d for d in detect.all_devices() if not args.family or args.family in d.families]
    if not devs:
        raise FlaError("no device found; connect one or pass --port / --drive / --dfu / --host")
    if len(devs) > 1:
        listing = "\n".join(f"  {d.kind}: {d.path} ({d.label})" for d in devs)
        raise FlaError(f"{len(devs)} devices match; choose one with --port / --drive / --dfu:\n{listing}")
    if not (args.yes or args.dry_run):
        raise FlaError(f"one device found: {devs[0].path} ({devs[0].label}); confirm with --yes or name it with --port")
    return devs[0]


def build_plan(args: argparse.Namespace) -> Plan:
    image = Path(args.image)
    if not image.exists():
        raise FlaError(f"{image} does not exist")
    if args.host:
        backend = args.backend or ("webrepl" if args.family == "micropython" else "espota")
        if backend == "webrepl":
            return Plan("webrepl", native="webrepl", target=args.host, image=str(image))
        if backend != "espota":
            raise FlaError("--host supports --backend espota or webrepl")
        return Plan("espota", native="espota", target=args.host, image=str(image))
    dev = _pick_device(args)
    if dev.kind == "uf2-drive" or args.backend == "uf2":
        fam = args.uf2_family or dev.hints.get("uf2_family") or (FAMILIES[args.family].uf2 if args.family else None)
        return plan_with_notes(backends.plan_uf2_copy(image, dev.path, fam, args.address), dev)
    if dev.kind == "dfu" or args.backend == "dfu-util":
        return backends.plan_dfu(image, dev.path if dev.kind == "dfu" else None, args.address)
    family = _family_for(args, dev, image)
    backend = args.backend or SERIAL_BACKEND.get(family) or FAMILIES[family].backends[0]
    if dev.mode == "probe" and not args.backend:
        backend = "pyocd"
    plan = {
        "esptool": lambda: backends.plan_esptool(image, dev.path, args.chip or ("esp8266" if family == "esp8266" else "auto"),
                                                 args.address, args.baud, args.extra),
        "stm32flash": lambda: backends.plan_stm32flash(image, dev.path, args.address),
        "avrdude": lambda: backends.plan_avrdude(image, dev.path, dev.hints, args.mcu, args.programmer, args.baud),
        "bossac": lambda: backends.plan_bossac(image, dev.path, dev.hints, args.address),
        "nrfutil": lambda: backends.plan_nrfutil(image, dev.path),
        "picotool": lambda: backends.plan_picotool(image),
        "mpremote": lambda: backends.plan_mpremote(image, dev.path, args.dest),
        "teensy": lambda: backends.plan_teensy(image, args.mcu),
        "pyocd": lambda: backends.plan_pyocd(image, args.target, args.address),
        "openocd": lambda: backends.plan_openocd(image, [c for c in (args.openocd_config or "").split(",") if c], args.address),
    }.get(backend)
    if plan is None:
        raise FlaError(f"backend {backend} does not apply to a {dev.kind} device")
    return plan_with_notes(plan(), dev)


def plan_with_notes(plan: Plan, dev: detect.Device) -> Plan:
    plan.notes.insert(0, f"device: {dev.path} ({dev.label})")
    return plan


def _password(args: argparse.Namespace, env: str, prompt: str) -> str:
    if args.password_env:
        value = os.environ.get(args.password_env)
        if value is None:
            raise FlaError(f"environment variable {args.password_env} is not set")
        return value
    if os.environ.get(env):
        return os.environ[env]
    return getpass.getpass(prompt) if sys.stdin.isatty() else ""


def _progress(done: int, total: int) -> None:
    print(f"\r  {done * 100 // max(total, 1):3d}% {done}/{total} bytes", end="", file=sys.stderr, flush=True)
    if done >= total:
        print(file=sys.stderr)


def run_plan(plan: Plan, args: argparse.Namespace) -> int:
    image = Path(plan.image)
    if plan.native == "uf2-copy":
        data = image.read_bytes()
        if plan.uf2_family:
            data = uf2.from_bin(data, plan.uf2_base or 0, plan.uf2_family)
        uf2.inspect(data)
        dest = Path(plan.target) / (image.stem + ".uf2")
        with open(dest, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        print(f"copied {len(data)} bytes to {dest}; the board reboots into the new firmware")
        return 0
    if plan.native == "espota":
        port = args.ota_port or espota.DEFAULT_PORTS.get(args.family or "esp32", 3232)
        espota.upload(plan.target, image.read_bytes(), port=port, password=_password(args, "FLAS_OTA_PASSWORD", "OTA password: "),
                      filename=image.name, filesystem=args.filesystem, progress=_progress)
        print(f"OTA upload to {plan.target}:{port} done; the device reboots")
        return 0
    if plan.native == "webrepl":
        from .webrepl import WebRepl

        with WebRepl(plan.target, _password(args, "FLAS_WEBREPL_PASSWORD", "WebREPL password: ")) as repl:
            repl.put(image.read_bytes(), args.dest or image.name, _progress)
        print(f"sent {image.name} to {plan.target}:{args.dest or image.name}")
        return 0
    if plan.touch1200:
        print(f"1200-baud touch on {plan.touch1200} to enter the bootloader", file=sys.stderr)
        before = {d.path for d in detect.serial_devices()}
        backends.touch_1200(plan.touch1200)
        fresh = [d.path for d in detect.serial_devices() if d.path not in before]
        if len(fresh) == 1:
            plan.command = [fresh[0] if a == plan.touch1200 else a for a in plan.command]
    return subprocess.call(plan.command)


def cmd_flash(args: argparse.Namespace) -> int:
    plan = build_plan(args)
    for note in plan.notes:
        print(f"# {note}", file=sys.stderr)
    print(plan.describe())
    if args.dry_run:
        return 0
    return run_plan(plan, args)


def cmd_uf2(args: argparse.Namespace) -> int:
    data = Path(args.input).read_bytes()
    if args.action == "info":
        info = uf2.inspect(data)
        _print({"blocks": info.blocks, "families": info.families, "start": hex(info.start), "end": hex(info.end)}, True)
        return 0
    if args.action == "convert":
        if not args.output or not args.family:
            raise FlaError("usage: flas uf2 convert IN.bin OUT.uf2 --family rp2040 [--base 0x10000000]")
        base = int(args.base, 0) if args.base else uf2.DEFAULT_BASE.get(args.family, 0)
        Path(args.output).write_bytes(uf2.from_bin(data, base, args.family))
        print(f"{args.output}: {args.family} @ {hex(base)}")
        return 0
    base, image = uf2.to_bin(data)
    Path(args.output or Path(args.input).with_suffix(".bin")).write_bytes(image)
    print(f"base {hex(base)}, {len(image)} bytes")
    return 0


def cmd_webrepl(args: argparse.Namespace) -> int:
    from .webrepl import WebRepl

    with WebRepl(args.host, _password(args, "FLAS_WEBREPL_PASSWORD", "WebREPL password: "), port=args.ws_port) as repl:
        if args.action == "version":
            print(repl.version())
        elif args.action == "put":
            local = Path(args.paths[0])
            repl.put(local.read_bytes(), args.paths[1] if len(args.paths) > 1 else local.name, _progress)
        elif args.action == "get":
            data = repl.get(args.paths[0])
            Path(args.paths[1] if len(args.paths) > 1 else Path(args.paths[0]).name).write_bytes(data)
        else:
            out, err = repl.exec(" ".join(args.paths))
            sys.stdout.write(out)
            sys.stderr.write(err)
            return 1 if err else 0
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="flas", description=__doc__)
    p.add_argument("--version", action="version", version=f"flas {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list", help="detected devices: USB serial, UF2 drives, DFU")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_list)
    s = sub.add_parser("families", help="supported processor families (or UF2 family IDs with --uf2)")
    s.add_argument("--uf2", action="store_true")
    s.set_defaults(func=cmd_families)

    f = sub.add_parser("flash", help="flash an image (.bin/.hex/.uf2/.elf/.zip or an ESP-IDF build dir)")
    f.add_argument("image")
    where = f.add_argument_group("target (one of)")
    where.add_argument("--port", help="serial port, best a /dev/serial/by-id/... path")
    where.add_argument("--drive", help="UF2 bootloader drive (mount point)")
    where.add_argument("--dfu", help="DFU device vid:pid")
    where.add_argument("--host", help="network device: ArduinoOTA (default) or WebREPL (--backend webrepl)")
    f.add_argument("--family", choices=sorted(FAMILIES))
    f.add_argument("--backend", choices=["esptool", "uf2", "dfu-util", "stm32flash", "avrdude", "bossac", "picotool",
                                         "pyocd", "openocd", "nrfutil", "teensy", "mpremote", "espota", "webrepl"])
    f.add_argument("--address", help="flash address for raw .bin images")
    f.add_argument("--chip", help="esptool --chip (default auto)")
    f.add_argument("--baud")
    f.add_argument("--mcu", help="avrdude -p / teensy --mcu")
    f.add_argument("--programmer", help="avrdude -c")
    f.add_argument("--target", help="pyocd target")
    f.add_argument("--openocd-config", help="comma-separated openocd -f files")
    f.add_argument("--uf2-family", help="UF2 family for a raw image on a UF2 drive")
    f.add_argument("--dest", help="remote file name (WebREPL, mpremote)")
    f.add_argument("--ota-port", type=int)
    f.add_argument("--filesystem", action="store_true", help="ArduinoOTA: upload a filesystem image")
    f.add_argument("--password-env", help="read the OTA / WebREPL password from this environment variable")
    f.add_argument("--yes", action="store_true", help="flash the only detected device")
    f.add_argument("--dry-run", action="store_true", help="print the command, flash nothing")
    f.add_argument("extra", nargs="*", help="extra arguments for the tool, after --")
    f.set_defaults(func=cmd_flash)

    u = sub.add_parser("uf2", help="UF2 files: info, convert (bin->uf2), extract (uf2->bin)")
    u.add_argument("action", choices=["info", "convert", "extract"])
    u.add_argument("input")
    u.add_argument("output", nargs="?")
    u.add_argument("--family")
    u.add_argument("--base")
    u.set_defaults(func=cmd_uf2)

    w = sub.add_parser("webrepl", help="MicroPython WebREPL: version | put LOCAL [REMOTE] | get REMOTE [LOCAL] | exec CODE")
    w.add_argument("host")
    w.add_argument("action", choices=["version", "put", "get", "exec"])
    w.add_argument("paths", nargs="*")
    w.add_argument("--ws-port", type=int, default=8266)
    w.add_argument("--password-env")
    w.set_defaults(func=cmd_webrepl)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (FlaError, OSError, ValueError, RuntimeError) as e:
        print(f"flas: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
