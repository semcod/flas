# fla


## AI Cost Tracking

![PyPI](https://img.shields.io/badge/pypi-costs-blue) ![Version](https://img.shields.io/badge/version-0.1.2-blue) ![Python](https://img.shields.io/badge/python-3.9+-blue) ![License](https://img.shields.io/badge/license-Apache--2.0-green)
![AI Cost](https://img.shields.io/badge/AI%20Cost-$0.19-orange) ![Human Time](https://img.shields.io/badge/Human%20Time-1.0h-blue) ![Model](https://img.shields.io/badge/Model-openrouter%2Fqwen%2Fqwen3--coder--next-lightgrey)

- 🤖 **LLM usage:** $0.1939 (3 commits)
- 👤 **Human dev:** ~$100 (1.0h @ $100/h, 30min dedup)

Generated on 2026-12-11 using [openrouter/qwen/qwen3-coder-next](https://openrouter.ai/qwen/qwen3-coder-next)

---

One flasher for IoT boards. `fla` finds the board and picks the right tool: USB serial, a UF2 bootloader drive, DFU, a debug probe or the network. You get one command for:

| family | how `fla` flashes it |
|---|---|
| Espressif ESP32 / S2 / S3 / C2 / C3 / C5 / C6 / H2 / P4 | `esptool` (an ESP-IDF build directory flashes every part from `flasher_args.json`), ArduinoOTA over Wi-Fi, UF2 |
| Espressif ESP8266 | `esptool`, ArduinoOTA |
| Raspberry Pi RP2040 / RP2350 | UF2 drive (BOOTSEL), `picotool`, `mpremote` |
| STM32 | ROM DFU (`dfu-util`), USART bootloader (`stm32flash`), ST-Link (`pyocd` / `openocd`), UF2 |
| AVR (Arduino Uno / Nano / Mega / Leonardo) | `avrdude`, board settings from the USB ID, 1200-baud reset for 32u4 |
| SAMD21 / SAMD51 | UF2 drive, `bossac` |
| nRF52 / nRF53 | UF2 drive, `nrfutil` DFU package, `pyocd` |
| Teensy | `teensy_loader_cli` |
| GD32VF103 | DFU |
| any Cortex-M behind CMSIS-DAP / ST-Link / J-Link | `pyocd`, `openocd` |
| MicroPython boards | WebREPL (`ws://host:8266`), `mpremote` |

The UF2 container, MicroPython WebREPL and the ArduinoOTA protocol are built in, in pure Python. The vendor tools are called when they are installed; `fla` names the missing one.

## Install

```bash
pip install flas           # pyserial only (the command is `fla`)
pip install "flas[all]"    # + esptool, pyocd, mpremote
```

## Use

```bash
fla list                                   # USB serial ports, UF2 drives, DFU devices, with their families
fla families                               # what is supported; `fla families --uf2` lists UF2 family IDs

fla flash build/ --port /dev/serial/by-id/usb-Espressif_...   # ESP-IDF build dir: bootloader, table, app
fla flash firmware.bin --port COM5 --address 0x10000
fla flash blink.uf2 --drive /media/$USER/RPI-RP2
fla flash app.bin --drive /media/$USER/RPI-RP2 --uf2-family rp2040    # raw .bin wrapped as UF2
fla flash app.bin --dfu 0483:df11                                     # STM32 ROM DFU at 0x08000000
fla flash sketch.hex --port /dev/ttyACM0 --family avr                 # board settings from the USB ID
fla flash app.hex --backend pyocd --target nrf52840 --port /dev/ttyACM1
fla flash firmware.bin --host 192.168.1.50                            # ArduinoOTA (ESP32 :3232)
fla flash main.py --host 192.168.1.60 --backend webrepl --family micropython

fla webrepl 192.168.1.60 put boot.py
fla webrepl 192.168.1.60 exec "import os; print(os.listdir())"
fla uf2 convert app.bin app.uf2 --family rp2040
fla uf2 info app.uf2
```

`--dry-run` prints the exact command and flashes nothing. Arguments after `--` go to the tool (e.g. `-- --encrypt`).

## Safety

- `fla` never chooses one of several connected boards. With one board it still asks for `--yes` (or an explicit `--port`).
- Ports are reported by their persistent `/dev/serial/by-id` name, so a renumbered `ttyACM` cannot redirect a flash.
- `fla` only writes firmware. It never reads the flash back or makes a "backup" dump: a dump of a board copies whatever secrets it holds.
- Passwords (WebREPL, OTA) come from a prompt, `FLA_WEBREPL_PASSWORD` / `FLA_OTA_PASSWORD`, or `--password-env NAME`, never from the command line.

## License

Licensed under Apache-2.0.
