"""UF2 container (https://github.com/microsoft/uf2): convert raw binaries and inspect .uf2 files."""
from __future__ import annotations

import struct
from dataclasses import dataclass

MAGIC_START0 = 0x0A324655
MAGIC_START1 = 0x9E5D5157
MAGIC_END = 0x0AB16F30
FLAG_FAMILY_ID = 0x00002000
FLAG_NOT_MAIN_FLASH = 0x00000001
BLOCK = 512
PAYLOAD = 256

#: Family IDs from the UF2 registry (uf2families.json).
FAMILIES: dict[str, int] = {
    "rp2040": 0xE48BFF56,
    "rp2350-arm-s": 0xE48BFF59,
    "rp2350-riscv": 0xE48BFF5A,
    "rp2350-arm-ns": 0xE48BFF5B,
    "samd21": 0x68ED2B88,
    "samd51": 0x55114460,
    "nrf52840": 0xADA52840,
    "nrf52833": 0x621E937A,
    "nrf52": 0x1B57745F,
    "stm32f4": 0x57755A57,
    "stm32f1": 0x5EE21072,
    "stm32l4": 0x00FF6919,
    "stm32h7": 0x6DB66082,
    "esp32s2": 0xBFDD4EEE,
    "esp32s3": 0xC47E5767,
    "esp32c3": 0xD42BA06C,
    "esp32c6": 0x540DDF62,
    "esp32": 0x1C5F21B0,
    "imxrt10xx": 0x4FB2D5BD,
    "lpc55": 0x2ABC77EC,
}

#: Default flash base address per family, used when converting a raw .bin.
DEFAULT_BASE: dict[str, int] = {
    "rp2040": 0x10000000, "rp2350-arm-s": 0x10000000, "rp2350-riscv": 0x10000000, "rp2350-arm-ns": 0x10000000,
    "samd21": 0x2000, "samd51": 0x4000, "nrf52840": 0x26000, "nrf52833": 0x26000, "nrf52": 0x26000,
    "stm32f4": 0x08010000, "stm32f1": 0x08000000, "stm32l4": 0x08000000, "stm32h7": 0x08000000,
    "esp32s2": 0x0, "esp32s3": 0x0, "esp32c3": 0x0, "esp32c6": 0x0, "esp32": 0x0,
    "imxrt10xx": 0x60000000, "lpc55": 0x0,
}


def family_id(family: str | int) -> int:
    if isinstance(family, int):
        return family
    key = family.lower()
    if key in FAMILIES:
        return FAMILIES[key]
    try:
        return int(family, 0)
    except ValueError:
        raise ValueError(f"unknown UF2 family {family!r}; known: {', '.join(sorted(FAMILIES))}") from None


def from_bin(data: bytes, base: int, family: str | int) -> bytes:
    """Wrap a raw image at `base` into UF2 blocks of 256 payload bytes."""
    fid = family_id(family)
    chunks = [data[i:i + PAYLOAD] for i in range(0, len(data), PAYLOAD)] or [b""]
    out = bytearray()
    for n, chunk in enumerate(chunks):
        header = struct.pack("<8I", MAGIC_START0, MAGIC_START1, FLAG_FAMILY_ID, base + n * PAYLOAD,
                             PAYLOAD, n, len(chunks), fid)
        body = chunk.ljust(476, b"\x00")
        out += header + body + struct.pack("<I", MAGIC_END)
    return bytes(out)


@dataclass(frozen=True)
class Uf2Info:
    blocks: int
    family_ids: tuple[int, ...]
    start: int
    end: int

    @property
    def families(self) -> list[str]:
        names = {v: k for k, v in FAMILIES.items()}
        return [names.get(f, hex(f)) for f in self.family_ids]


def inspect(data: bytes) -> Uf2Info:
    """Validate every block and report families and the address range."""
    if not data or len(data) % BLOCK:
        raise ValueError("not a UF2 file: size is not a multiple of 512")
    fams: list[int] = []
    lo, hi = None, 0
    for off in range(0, len(data), BLOCK):
        m0, m1, flags, addr, size, _no, _total, fam = struct.unpack_from("<8I", data, off)
        (mend,) = struct.unpack_from("<I", data, off + BLOCK - 4)
        if (m0, m1, mend) != (MAGIC_START0, MAGIC_START1, MAGIC_END):
            raise ValueError(f"not a UF2 file: bad magic in block {off // BLOCK}")
        if size > 476:
            raise ValueError(f"bad UF2 payload size {size} in block {off // BLOCK}")
        if flags & FLAG_NOT_MAIN_FLASH:
            continue
        if flags & FLAG_FAMILY_ID and fam not in fams:
            fams.append(fam)
        lo = addr if lo is None else min(lo, addr)
        hi = max(hi, addr + size)
    return Uf2Info(len(data) // BLOCK, tuple(fams), lo or 0, hi)


def to_bin(data: bytes) -> tuple[int, bytes]:
    """Back to a flat image: (base address, bytes); gaps are filled with 0xFF."""
    info = inspect(data)
    image = bytearray(b"\xff" * (info.end - info.start))
    for off in range(0, len(data), BLOCK):
        _m0, _m1, flags, addr, size, *_ = struct.unpack_from("<8I", data, off)
        if not flags & FLAG_NOT_MAIN_FLASH:
            image[addr - info.start:addr - info.start + size] = data[off + 32:off + 32 + size]
    return info.start, bytes(image)
