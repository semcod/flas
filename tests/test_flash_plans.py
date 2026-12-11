import json

import pytest

from flas import backends, cli, detect


def dev(path="/dev/serial/by-id/x", families=("esp32",), mode="uart", hints=None):
    return detect.Device("serial", path, list(families), "test", mode, hints=hints or {})


@pytest.fixture
def no_tools(monkeypatch):
    monkeypatch.setattr(backends, "_tool", lambda name, mod=None: [name])


def flash(argv, monkeypatch, devices, capsys):
    monkeypatch.setattr(detect, "all_devices", lambda: devices)
    monkeypatch.setattr(detect, "serial_devices", lambda: [d for d in devices if d.kind == "serial"])
    code = cli.main(["flash", *argv])
    return code, capsys.readouterr()


def test_esp_idf_build_dir_flashes_every_part(tmp_path, monkeypatch, capsys, no_tools):
    (tmp_path / "flasher_args.json").write_text(json.dumps({
        "write_flash_args": ["--flash_mode", "dio"],
        "flash_files": {"0x8000": "pt.bin", "0x0": "bootloader.bin", "0x20000": "app.bin"}}))
    code, out = flash([str(tmp_path), "--port", "/dev/serial/by-id/x", "--dry-run"], monkeypatch, [dev()], capsys)
    assert code == 0
    cmd = out.out.split()
    assert cmd[:5] == ["esptool.py", "--chip", "auto", "--port", "/dev/serial/by-id/x"]
    tail = cmd[cmd.index("write_flash") + 1:]
    assert tail == ["--flash_mode", "dio", "0x0", f"{tmp_path}/bootloader.bin", "0x8000", f"{tmp_path}/pt.bin",
                    "0x20000", f"{tmp_path}/app.bin"]


def test_never_guesses_between_devices(tmp_path, monkeypatch, capsys, no_tools):
    img = tmp_path / "fw.bin"
    img.write_bytes(b"x")
    code, out = flash([str(img)], monkeypatch, [dev("/dev/a"), dev("/dev/b")], capsys)
    assert code == 2 and "2 devices match" in out.err
    code, out = flash([str(img)], monkeypatch, [dev("/dev/a")], capsys)
    assert code == 2 and "confirm with --yes" in out.err
    code, out = flash([str(img), "--yes", "--dry-run"], monkeypatch, [dev("/dev/a")], capsys)
    assert code == 0 and "--port /dev/a" in out.out


def test_ambiguous_uart_needs_family(tmp_path, monkeypatch, capsys, no_tools):
    img = tmp_path / "fw.hex"
    img.write_text(":00000001FF\n")
    uart = dev("/dev/u", ("esp32", "esp8266", "avr"), hints={"avr_mcu": "atmega328p", "avr_programmer": "arduino", "avr_baud": "57600"})
    code, out = flash([str(img), "--port", "/dev/u", "--dry-run"], monkeypatch, [uart], capsys)
    assert code == 2 and "pass --family" in out.err
    code, out = flash([str(img), "--port", "/dev/u", "--family", "avr", "--dry-run"], monkeypatch, [uart], capsys)
    assert code == 0 and out.out.split() == ["avrdude", "-p", "atmega328p", "-c", "arduino", "-P", "/dev/u", "-b", "57600",
                                             "-D", "-U", f"flash:w:{img}:i"]


def test_dfu_and_probe_plans(tmp_path, no_tools):
    img = tmp_path / "fw.bin"
    img.write_bytes(b"x")
    assert backends.plan_dfu(img, "0483:df11", None).command == ["dfu-util", "-a", "0", "-d", "0483:df11", "-s", "0x08000000:leave", "-D", str(img)]
    assert backends.plan_pyocd(img, "nrf52840", "0x1000").command == ["pyocd", "flash", "-t", "nrf52840", "-a", "0x1000", str(img)]
    with pytest.raises(backends.FlaError):
        backends.plan_pyocd(img, None, None)


def test_raw_image_to_uf2_drive(tmp_path, monkeypatch, capsys):
    drive = tmp_path / "RPI-RP2"
    drive.mkdir()
    (drive / "INFO_UF2.TXT").write_text("Board-ID: RPI-RP2\n")
    img = tmp_path / "app.bin"
    img.write_bytes(b"\x01" * 600)
    assert cli.main(["flash", str(img), "--drive", str(drive), "--uf2-family", "rp2040"]) == 0
    from flas import uf2
    info = uf2.inspect((drive / "app.uf2").read_bytes())
    assert info.families == ["rp2040"] and info.start == 0x10000000 and info.blocks == 3


def test_missing_tool_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(backends.shutil, "which", lambda name: None)
    with pytest.raises(backends.FlaError, match="dfu-util is not installed"):
        backends.plan_dfu(tmp_path / "x.bin", None, None)
