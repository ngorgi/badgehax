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
    tools/flash.py --all build/badgemagic-ch582.bin
    tools/flash.py --watch build/badgemagic-ch582.bin
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

BADGE_VID = 0x0416
BADGE_PID = 0x5020
BOOT_MAGIC = b"G16BOOT!"
STAT_MAGIC = b"G16STAT?"
ISP_VENDORS = {"4348", "1a86"}
ISP_PRODUCT = "55e0"
UID_RE = re.compile(r"Chip UID:\s*([0-9A-Fa-f-]+)")
MAC_RE = re.compile(r"\bmac=([0-9a-fA-F]{12})\b")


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


def wait_for_bootloader_exit(timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while in_bootloader():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.15)
    return True


def probe_badge_mac(port: str) -> str | None:
    """Query G16STAT? on a badge CDC port to obtain a stable unique MAC ID."""
    try:
        import serial
    except ImportError:
        return None
    try:
        with serial.Serial(port, baudrate=115200, timeout=0.3, write_timeout=0.3) as ser:
            ser.reset_input_buffer()
            ser.write(STAT_MAGIC)
            ser.flush()
            line = ser.readline().decode("utf-8", errors="replace").strip()
            m = MAC_RE.search(line)
            if m:
                return m.group(1).lower()
    except OSError:
        pass
    return None


def find_all_badge_ports(probe_mac: bool = True) -> list[tuple[str, str]]:
    """Return list of (device_path, unique_id) for all connected 0416:5020 badges."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    found: list[tuple[str, str]] = []
    for info in sorted(list_ports.comports(), key=lambda p: p.device):
        if info.vid != BADGE_VID or info.pid != BADGE_PID:
            continue
        ident: str | None = None
        if probe_mac:
            mac = probe_badge_mac(info.device)
            if mac:
                ident = f"mac:{mac}"
        if not ident and info.serial_number:
            ident = f"sn:{info.serial_number.strip()}"
        if not ident and info.location:
            ident = f"loc:{info.location.strip()}"
        if not ident:
            ident = f"dev:{info.device}"
        found.append((info.device, ident))
    return found


def find_badge_port(explicit_port: str | None) -> str | None:
    if explicit_port:
        return explicit_port
    ports = find_all_badge_ports(probe_mac=False)
    return ports[0][0] if ports else None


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


def flash_one_bootloader(wchisp: str, firmware: str) -> tuple[int, str | None]:
    time.sleep(0.5)

    info = subprocess.run([wchisp, "--usb", "info"], capture_output=True, text=True)
    combined = (info.stdout + info.stderr).strip()
    print(combined)
    if info.returncode != 0:
        print("Can not read the chip, nothing changed.", file=sys.stderr)
        return 1, None
    if "Chip: CH582[" not in combined:
        print("This is not a CH582, nothing changed.", file=sys.stderr)
        return 1, None

    uid_m = UID_RE.search(combined)
    uid = uid_m.group(1).upper() if uid_m else None
    if firmware == "info":
        return 0, uid

    for cmd in ([wchisp, "--usb", "config", "reset"], [wchisp, "--usb", "flash", firmware]):
        res = subprocess.run(cmd)
        if res.returncode != 0:
            return res.returncode, uid

    print(f"Done{f' (UID {uid})' if uid else ''}, the badge restarts.")
    return 0, uid


def flash_port(
    wchisp: str,
    firmware: str,
    port: str,
    no_boot_cmd: bool = False,
) -> tuple[int, str | None]:
    if not no_boot_cmd:
        if not send_boot_command(port):
            return 1, None
        print("Waiting for WCH ISP bootloader...")
        if not wait_for_bootloader(timeout=4.0):
            print(f"Badge on {port} did not enter bootloader automatically.")
            return 1, None
    elif not wait_for_bootloader(timeout=4.0):
        print(f"No WCH ISP bootloader detected for {port}.")
        return 1, None

    rc, uid = flash_one_bootloader(wchisp, firmware)
    wait_for_bootloader_exit(timeout=5.0)
    return rc, uid


def _record_rebooted_ids(flashed_ids: set[str], known_before: set[str], timeout: float = 2.8) -> None:
    """Wait briefly for a rebooted badge to re-enumerate and record its stable ID."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.35)
        for _dev, ident in find_all_badge_ports(probe_mac=True):
            if ident not in known_before:
                flashed_ids.add(ident)
                return


def run_flash_all(wchisp: str, firmware: str, no_boot_cmd: bool) -> int:
    flashed_ids: set[str] = set()
    flashed_uids: set[str] = set()
    attempted_ids: set[str] = set()
    ok_count = 0
    fail_count = 0

    if in_bootloader():
        print("\n=== Flashing badge already in ISP bootloader ===")
        known_before = {ident for _d, ident in find_all_badge_ports(probe_mac=True)}
        rc, uid = flash_one_bootloader(wchisp, firmware)
        wait_for_bootloader_exit(timeout=5.0)
        if rc == 0:
            ok_count += 1
            if uid:
                flashed_uids.add(uid)
            _record_rebooted_ids(flashed_ids, known_before)
        else:
            fail_count += 1

    # Snapshot initial targets so we only flash badges present at start of --all
    initial = find_all_badge_ports(probe_mac=True)
    if not initial and ok_count == 0 and fail_count == 0:
        print("No connected CH582 badges found (/dev/ttyACM* or ISP bootloader).")
        return 1

    # Track unique IDs we saw at startup (minus the one just rebooted if already flashed)
    target_ids = {ident for _d, ident in initial} - flashed_ids
    total_targets = len(target_ids) + ok_count + fail_count

    while True:
        ports = find_all_badge_ports(probe_mac=True)
        next_item = None
        for dev, ident in ports:
            if ident in target_ids and ident not in flashed_ids and ident not in attempted_ids:
                next_item = (dev, ident)
                break
        if next_item is None:
            break

        dev, ident = next_item
        attempted_ids.add(ident)
        print(f"\n=== Flashing {dev} ({ident}) ===")
        known_before = {id_ for _d, id_ in ports if id_ != ident}
        rc, uid = flash_port(wchisp, firmware, dev, no_boot_cmd=no_boot_cmd)
        if rc == 0:
            ok_count += 1
            flashed_ids.add(ident)
            if uid:
                flashed_uids.add(uid)
            _record_rebooted_ids(flashed_ids, known_before, timeout=2.0)
        else:
            fail_count += 1

    print(f"\nFlashed {ok_count}/{total_targets} badge(s)" + (f" ({fail_count} failed)." if fail_count else "."))
    return 0 if fail_count == 0 else 1


def run_watch(wchisp: str, firmware: str, no_boot_cmd: bool) -> int:
    flashed_ids: set[str] = set()
    flashed_uids: set[str] = set()
    skipped_logged: set[str] = set()
    count = 0

    print(f"Watching for badges to flash {firmware} (Ctrl+C to stop)...")
    try:
        while True:
            if in_bootloader():
                print("\n=== Detected badge in ISP bootloader ===")
                known_before = {ident for _d, ident in find_all_badge_ports(probe_mac=True)}
                rc, uid = flash_one_bootloader(wchisp, firmware)
                wait_for_bootloader_exit(timeout=5.0)
                if rc == 0 and uid and uid in flashed_uids:
                    print(f"Re-flashed UID {uid}.")
                elif rc == 0:
                    count += 1
                    if uid:
                        flashed_uids.add(uid)
                    print(f"Batch count: {count} badge(s) flashed.")
                _record_rebooted_ids(flashed_ids, known_before, timeout=2.5)
                time.sleep(0.5)
                continue

            ports = find_all_badge_ports(probe_mac=True)
            present_ids = {ident for _d, ident in ports}
            # Clear one-time skip notice once unplugged so replug logs cleanly again
            skipped_logged &= present_ids

            did_flash = False
            for dev, ident in ports:
                if ident in flashed_ids:
                    if ident not in skipped_logged:
                        print(f"Skipping already-flashed badge {ident} on {dev}")
                        skipped_logged.add(ident)
                    continue
                if no_boot_cmd:
                    continue

                print(f"\n=== Detected new badge {ident} on {dev} ===")
                known_before = present_ids - {ident}
                rc, uid = flash_port(wchisp, firmware, dev, no_boot_cmd=False)
                if rc == 0:
                    count += 1
                    flashed_ids.add(ident)
                    if uid:
                        flashed_uids.add(uid)
                    print(f"Batch count: {count} badge(s) flashed.")
                    _record_rebooted_ids(flashed_ids, known_before, timeout=2.5)
                else:
                    print(f"Failed to flash {dev}; will not retry until unplugged/replugged.")
                    flashed_ids.add(ident)
                did_flash = True
                break

            time.sleep(0.3 if did_flash else 0.5)
    except KeyboardInterrupt:
        print(f"\nStopped. Flashed {count} badge(s) this session.")
        return 0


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
    mode_grp = parser.add_mutually_exclusive_group()
    mode_grp.add_argument(
        "--all",
        action="store_true",
        help="Flash all currently connected CH582 badges sequentially",
    )
    mode_grp.add_argument(
        "--watch",
        action="store_true",
        help="Continuously monitor and flash newly connected badges (Ctrl+C to stop)",
    )
    args = parser.parse_args()

    firmware = args.firmware
    if firmware != "info":
        fw_path = Path(firmware)
        if not fw_path.is_file() or fw_path.stat().st_size == 0:
            print(f"No such file: {firmware}", file=sys.stderr)
            return 2

    wchisp = find_wchisp()

    if args.all:
        if firmware == "info":
            print("--all cannot be used with 'info'.", file=sys.stderr)
            return 2
        return run_flash_all(wchisp, firmware, no_boot_cmd=args.no_boot_cmd)

    if args.watch:
        if firmware == "info":
            print("--watch cannot be used with 'info'.", file=sys.stderr)
            return 2
        return run_watch(wchisp, firmware, no_boot_cmd=args.no_boot_cmd)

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

    rc, _uid = flash_one_bootloader(wchisp, firmware)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
