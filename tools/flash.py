#!/usr/bin/env python3
"""Flash CH582 Badge Magic firmware, automatically triggering USB bootloader mode.

Sends the 8-byte "G16BOOT!" command to a running badge (0416:5020) over USB
CDC serial so it jumps directly into the WCH USB ISP bootloader (4348:55e0 /
1a86:55e0) without holding KEY2. Falls back to waiting for a manual KEY2 hold
if no badge serial port is found or if the running firmware predates G16BOOT!.

Usage:
    tools/flash.py info
    tools/flash.py build/badgemagic-ch582.bin
    tools/flash.py --port /dev/ttyACM0 build/badgemagic-ch582.bin
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

BADGE_VID = 0x0416
BADGE_PID = 0x5020
BOOT_MAGIC = b"G16BOOT!"
ISP_VENDORS = {"4348", "1a86"}
ISP_PRODUCT = "55e0"


def find_wchisp() -> str:
    wchisp = shutil.which("wchisp")
    if wchisp:
        return wchisp
    fallback = Path.home() / ".cargo" / "bin" / "wchisp"
    if fallback.is_file():
        return str(fallback)
    sys.exit("wchisp is missing: https://github.com/ch32-rs/wchisp")


def in_bootloader() -> bool:
    for prod_path in Path("/sys/bus/usb/devices").glob("*/idProduct"):
        try:
            if prod_path.read_text().strip().lower() != ISP_PRODUCT:
                continue
            vid = (prod_path.parent / "idVendor").read_text().strip().lower()
            if vid in ISP_VENDORS:
                return True
        except OSError:
            continue
    return False


def find_badge_port(explicit_port: str | None) -> str | None:
    if explicit_port:
        return explicit_port
    try:
        from serial.tools import list_ports
    except ImportError:
        return None
    for info in list_ports.comports():
        if info.vid == BADGE_VID and info.pid == BADGE_PID:
            return info.device
    return None


def send_boot_command(port: str) -> bool:
    try:
        import serial
    except ImportError:
        print("pyserial not installed; skipping automatic G16BOOT! command.")
        return False

    print(f"Sending G16BOOT! to {port}...")
    try:
        with serial.Serial(port, baudrate=115200, timeout=1.0, write_timeout=1.0) as ser:
            ser.write(BOOT_MAGIC)
            ser.flush()
    except OSError as exc:
        print(f"Could not open/write {port}: {exc}")
        return False
    return True


def print_manual_instructions() -> None:
    print("Plug in the badge, switch it on and hold KEY2 until a single pixel is on, that takes about 3 s.")
    print("The first time, or if nothing happens: hold KEY2 and short C3 for a moment.")
    print("Waiting, stop with Ctrl+C.")


def wait_for_bootloader(timeout: float | None = None) -> bool:
    deadline = None if timeout is None else (time.monotonic() + timeout)
    while not in_bootloader():
        if deadline is not None and time.monotonic() >= deadline:
            return False
        time.sleep(0.2)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Flash CH582 Badge Magic firmware with automatic G16BOOT! entry."
    )
    parser.add_argument(
        "firmware",
        help="Firmware .bin file to flash, or 'info' to read chip info only",
    )
    parser.add_argument(
        "--port",
        help="Badge CDC serial port (default: auto-detect 0416:5020)",
    )
    parser.add_argument(
        "--no-boot-cmd",
        action="store_true",
        help="Do not send G16BOOT!; wait for manual bootloader entry",
    )
    args = parser.parse_args()

    firmware = args.firmware
    if firmware != "info":
        fw_path = Path(firmware)
        if not fw_path.is_file() or fw_path.stat().st_size == 0:
            print(f"No such file: {firmware}", file=sys.stderr)
            return 2

    wchisp = find_wchisp()

    if not in_bootloader():
        entered_auto = False
        if firmware != "info" and not args.no_boot_cmd:
            port = find_badge_port(args.port)
            if port and send_boot_command(port):
                print("Waiting for WCH ISP bootloader...")
                if wait_for_bootloader(timeout=4.0):
                    entered_auto = True
                else:
                    print("Badge did not enter bootloader automatically (firmware may predate G16BOOT!).")
        if not entered_auto:
            print_manual_instructions()
            try:
                wait_for_bootloader()
            except KeyboardInterrupt:
                print("\nCancelled.")
                return 130

    time.sleep(0.5)

    info = subprocess.run([wchisp, "--usb", "info"], capture_output=True, text=True)
    combined = (info.stdout + info.stderr).strip()
    print(combined)
    if info.returncode != 0:
        print("Can not read the chip, nothing changed.", file=sys.stderr)
        return 1
    if "Chip: CH582[" not in combined:
        print("This is not a CH582, nothing changed.", file=sys.stderr)
        return 1
    if firmware == "info":
        return 0

    for cmd in ([wchisp, "--usb", "config", "reset"], [wchisp, "--usb", "flash", firmware]):
        res = subprocess.run(cmd)
        if res.returncode != 0:
            return res.returncode

    print("Done, the badge restarts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
