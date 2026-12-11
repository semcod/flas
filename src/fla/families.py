"""Processor families, the USB IDs that reveal them, and the tools that flash them."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Family:
    name: str
    title: str
    backends: tuple[str, ...]          # preferred first
    formats: tuple[str, ...]           # accepted image formats
    uf2: str | None = None             # UF2 family key, when a UF2 bootloader exists
    notes: str = ""


FAMILIES: dict[str, Family] = {f.name: f for f in [
    Family("esp32", "Espressif ESP32 / S2 / S3 / C2 / C3 / C5 / C6 / H2 / P4", ("esptool", "espota", "webrepl", "uf2"),
           (".bin", ".elf", "flasher_args.json"), "esp32",
           "esptool picks the chip; an ESP-IDF build dir (flasher_args.json) flashes every part"),
    Family("esp8266", "Espressif ESP8266 / ESP8285", ("esptool", "espota", "webrepl"), (".bin",)),
    Family("rp2", "Raspberry Pi RP2040 / RP2350", ("uf2", "picotool", "mpremote", "openocd"), (".uf2", ".bin", ".elf"), "rp2040",
           "hold BOOTSEL while plugging in for the RPI-RP2 / RP2350 drive"),
    Family("stm32", "STMicro STM32", ("dfu-util", "stm32flash", "pyocd", "openocd", "uf2"), (".bin", ".hex", ".elf"), "stm32f4",
           "DFU: BOOT0 high + reset; serial: stm32flash over USART1"),
    Family("avr", "Microchip AVR (Arduino Uno / Nano / Mega / Leonardo)", ("avrdude",), (".hex",)),
    Family("samd", "Microchip SAMD21 / SAMD51 (Arduino Zero, Adafruit M0/M4)", ("uf2", "bossac"), (".uf2", ".bin"), "samd21",
           "double-tap reset for the UF2 drive"),
    Family("nrf52", "Nordic nRF52 / nRF53", ("uf2", "nrfutil", "pyocd"), (".uf2", ".hex", ".zip"), "nrf52840"),
    Family("teensy", "PJRC Teensy", ("teensy",), (".hex",)),
    Family("gd32v", "GigaDevice GD32VF103 (RISC-V)", ("dfu-util",), (".bin",)),
    Family("swd", "Any Cortex-M behind a CMSIS-DAP / ST-Link / J-Link probe", ("pyocd", "openocd"), (".hex", ".bin", ".elf")),
    Family("micropython", "Any board running MicroPython (files, not firmware)", ("mpremote", "webrepl"), (".py", ".mpy", "*")),
]}


@dataclass(frozen=True)
class UsbId:
    vid: int
    pid: int | None                    # None: any product of this vendor
    families: tuple[str, ...]
    label: str
    mode: str = "app"                  # app | bootloader | probe | uart
    hints: dict[str, str] = field(default_factory=dict)


USB_IDS: list[UsbId] = [
    UsbId(0x303A, 0x1001, ("esp32",), "Espressif USB-Serial/JTAG (C3/C5/C6/H2/S3/P4)", "uart"),
    UsbId(0x303A, 0x0002, ("esp32",), "Espressif S2/S3 USB-OTG ROM download", "bootloader"),
    UsbId(0x303A, None, ("esp32", "micropython"), "Espressif native USB (TinyUSB app)", "app"),
    UsbId(0x10C4, 0xEA60, ("esp32", "esp8266", "stm32", "avr"), "Silicon Labs CP210x USB-UART", "uart"),
    UsbId(0x1A86, 0x7523, ("esp32", "esp8266", "avr", "stm32"), "WCH CH340 USB-UART", "uart",
          {"avr_mcu": "atmega328p", "avr_programmer": "arduino", "avr_baud": "57600"}),
    UsbId(0x1A86, 0x55D4, ("esp32", "esp8266", "stm32"), "WCH CH9102 USB-UART", "uart"),
    UsbId(0x1A86, 0x55D3, ("esp32", "esp8266", "stm32"), "WCH CH343 USB-UART", "uart"),
    UsbId(0x067B, 0x2303, ("esp8266", "esp32", "stm32", "avr"), "Prolific PL2303 USB-UART", "uart"),
    UsbId(0x067B, 0x2323, ("esp8266", "esp32", "stm32", "avr"), "Prolific PL2303GT USB-UART", "uart"),
    UsbId(0x0403, 0x6001, ("esp32", "esp8266", "avr", "stm32"), "FTDI FT232R USB-UART", "uart"),
    UsbId(0x0403, 0x6010, ("esp32", "swd"), "FTDI FT2232 (ESP-Prog / JTAG)", "uart"),
    UsbId(0x0403, 0x6015, ("esp32", "esp8266"), "FTDI FT231X USB-UART", "uart"),
    UsbId(0x2E8A, 0x0003, ("rp2",), "RP2040 BOOTSEL", "bootloader", {"uf2_family": "rp2040"}),
    UsbId(0x2E8A, 0x000F, ("rp2",), "RP2350 BOOTSEL", "bootloader", {"uf2_family": "rp2350-arm-s"}),
    UsbId(0x2E8A, 0x0005, ("rp2", "micropython"), "MicroPython on RP2", "app"),
    UsbId(0x2E8A, 0x000C, ("swd",), "Raspberry Pi Debug Probe (CMSIS-DAP)", "probe"),
    UsbId(0x0483, 0xDF11, ("stm32",), "STM32 ROM DFU", "bootloader"),
    UsbId(0x0483, 0x3748, ("stm32", "swd"), "ST-Link/V2", "probe"),
    UsbId(0x0483, 0x374B, ("stm32", "swd"), "ST-Link/V2-1", "probe"),
    UsbId(0x0483, 0x374E, ("stm32", "swd"), "ST-Link/V3", "probe"),
    UsbId(0x0483, 0x374F, ("stm32", "swd"), "ST-Link/V3", "probe"),
    UsbId(0x0483, 0x5740, ("stm32", "micropython"), "STM32 virtual COM (app / MicroPython pyboard)", "app"),
    UsbId(0x2341, 0x0043, ("avr",), "Arduino Uno", "app", {"avr_mcu": "atmega328p", "avr_programmer": "arduino", "avr_baud": "115200"}),
    UsbId(0x2341, 0x0001, ("avr",), "Arduino Uno (old)", "app", {"avr_mcu": "atmega328p", "avr_programmer": "arduino", "avr_baud": "115200"}),
    UsbId(0x2341, 0x0042, ("avr",), "Arduino Mega 2560", "app", {"avr_mcu": "atmega2560", "avr_programmer": "wiring", "avr_baud": "115200"}),
    UsbId(0x2341, 0x0010, ("avr",), "Arduino Mega 2560", "app", {"avr_mcu": "atmega2560", "avr_programmer": "wiring", "avr_baud": "115200"}),
    UsbId(0x2341, 0x8036, ("avr",), "Arduino Leonardo", "app", {"avr_mcu": "atmega32u4", "avr_programmer": "avr109", "avr_baud": "57600", "touch1200": "1"}),
    UsbId(0x2341, 0x0036, ("avr",), "Arduino Leonardo bootloader", "bootloader", {"avr_mcu": "atmega32u4", "avr_programmer": "avr109", "avr_baud": "57600"}),
    UsbId(0x2341, 0x8037, ("avr",), "Arduino Micro", "app", {"avr_mcu": "atmega32u4", "avr_programmer": "avr109", "avr_baud": "57600", "touch1200": "1"}),
    UsbId(0x2341, 0x804D, ("samd",), "Arduino Zero / MKR (SAMD21)", "app", {"touch1200": "1", "uf2_family": "samd21"}),
    UsbId(0x2341, 0x004D, ("samd",), "Arduino Zero bootloader", "bootloader", {"uf2_family": "samd21"}),
    UsbId(0x2341, None, ("avr", "samd"), "Arduino board", "app"),
    UsbId(0x239A, None, ("samd", "nrf52", "rp2", "esp32", "micropython"), "Adafruit board (UF2 / CircuitPython)", "app"),
    UsbId(0x2886, None, ("samd", "nrf52", "rp2", "esp32"), "Seeed Studio board", "app"),
    UsbId(0x1915, 0x521F, ("nrf52",), "Nordic nRF52840 Dongle DFU", "bootloader"),
    UsbId(0x1366, None, ("swd", "nrf52"), "SEGGER J-Link", "probe"),
    UsbId(0x0D28, 0x0204, ("swd",), "Arm DAPLink (CMSIS-DAP)", "probe"),
    UsbId(0x1D50, 0x6018, ("swd",), "Black Magic Probe", "probe"),
    UsbId(0x16C0, 0x0478, ("teensy",), "Teensy HalfKay bootloader", "bootloader"),
    UsbId(0x16C0, 0x0483, ("teensy",), "Teensy (serial)", "app"),
    UsbId(0x28E9, 0x0189, ("gd32v",), "GD32V DFU", "bootloader"),
    UsbId(0x1209, None, ("rp2", "samd", "nrf52", "micropython"), "pid.codes open-hardware board", "app"),
]


def match_usb(vid: int | None, pid: int | None) -> UsbId | None:
    """The most specific USB ID entry for a vendor/product pair."""
    if vid is None:
        return None
    exact = [u for u in USB_IDS if u.vid == vid and u.pid == pid]
    if exact:
        return exact[0]
    vendor = [u for u in USB_IDS if u.vid == vid and u.pid is None]
    return vendor[0] if vendor else None
