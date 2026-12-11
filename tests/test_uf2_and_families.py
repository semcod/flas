import struct
from pathlib import Path

import pytest

from flas import detect, uf2
from flas.families import match_usb


def test_uf2_roundtrip_and_layout():
    data = bytes(range(256)) * 3 + b"tail"
    blob = uf2.from_bin(data, 0x10000000, "rp2040")
    assert len(blob) == 4 * 512
    m0, m1, flags, addr, size, no, total, fam = struct.unpack_from("<8I", blob, 512)
    assert (m0, m1, flags, addr, size, no, total, fam) == (uf2.MAGIC_START0, uf2.MAGIC_START1, uf2.FLAG_FAMILY_ID,
                                                           0x10000100, 256, 1, 4, 0xE48BFF56)
    info = uf2.inspect(blob)
    assert info.families == ["rp2040"] and info.start == 0x10000000
    base, back = uf2.to_bin(blob)
    assert base == 0x10000000 and back[:len(data)] == data


def test_uf2_rejects_garbage_and_unknown_family():
    with pytest.raises(ValueError):
        uf2.inspect(b"x" * 512)
    with pytest.raises(ValueError):
        uf2.from_bin(b"1", 0, "z80")
    assert uf2.family_id("0x1234") == 0x1234


def test_usb_ids_prefer_exact_product():
    assert match_usb(0x303A, 0x1001).families == ("esp32",)
    assert match_usb(0x2341, 0x0042).hints["avr_mcu"] == "atmega2560"
    assert match_usb(0x2341, 0x9999).label == "Arduino board"
    assert match_usb(0xFFFF, 1) is None


def test_uf2_drive_detection(tmp_path: Path):
    drive = tmp_path / "RPI-RP2"
    drive.mkdir()
    (drive / "INFO_UF2.TXT").write_text("UF2 Bootloader v3.0\nModel: Raspberry Pi RP2\nBoard-ID: RPI-RP2\n")
    (tmp_path / "USBSTICK").mkdir()
    found = detect.uf2_drives([tmp_path])
    assert [(d.path, d.families) for d in found] == [(str(drive), ["rp2"])]


def test_stable_port_prefers_by_id(tmp_path: Path):
    dev = tmp_path / "ttyACM7"
    dev.write_text("")
    by_id = tmp_path / "by-id"
    by_id.mkdir()
    (by_id / "usb-Espressif_X-if00").symlink_to(dev)
    assert detect.stable_port(str(dev), str(by_id)) == str(by_id / "usb-Espressif_X-if00")
    assert detect.stable_port("/dev/none", str(by_id)) == "/dev/none"
