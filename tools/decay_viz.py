#!/usr/bin/env python3
"""Live CLI visualizer for nearby-LED illuminated reverse-bias optical sensing.

Protocol (CH582M firmware src/decaydiag.c):
  Request (10 B): b"G16D" + uint8 flags + uint8 chg_us_div10 + uint32_le max_val
    flags bit 0: 0 = PB19 cathode-only 22-zone, 1 = dcol 22-column
    flags bit 1: 1 = illuminate nearby LEDs at 100% DC during decay
    flags bit 2: 0 = 5 mA clamped neighbor drive, 1 = 20 mA drive
    flags bit 3: 0 = tight CPU loop count, 1 = 60 MHz TMR1 ticks
    flags bit 4: pb19 mode: 0 = 4-pin local cluster, 1 = all 21 non-illum pins
  Response:       b"DEC4" + uint16_le count(22) + uint8 flags + uint8 chg_us_div10
                  + 22 * uint32_le readings
"""

import argparse
import glob
import select
import statistics
import struct
import sys
import termios
import time
import tty

import serial
from serial.tools import list_ports

FLAG_COL_MODE = 1 << 0
FLAG_ILLUM = 1 << 1
FLAG_ILLUM_20MA = 1 << 2
FLAG_TIMER_TICKS = 1 << 3
FLAG_WIDE_SENSE = 1 << 4

DCOLS = 22


def find_port() -> str:
    for p in list_ports.comports():
        if p.vid == 0x0416 and p.pid == 0x5020:
            return p.device
    matches = sorted(glob.glob("/dev/ttyACM*"))
    return matches[0] if matches else "/dev/ttyACM0"


def read_exact(ser: serial.Serial, n: int, timeout_s: float = 6.0) -> bytes:
    deadline = time.monotonic() + timeout_s
    buf = bytearray()
    while len(buf) < n and time.monotonic() < deadline:
        chunk = ser.read(n - len(buf))
        if chunk:
            buf.extend(chunk)
    return bytes(buf)


def request_frame(
    ser: serial.Serial, flags: int, on_us: int, max_val: int
) -> tuple[int, int, int, list[int]]:
    on_div10 = max(0, min(255, round(on_us / 10)))
    req = struct.pack("<4sBBI", b"G16D", flags, on_div10, max(1, min(0xFFFFFFFF, max_val)))
    ser.reset_input_buffer()
    ser.write(req)
    ser.flush()

    win = bytearray()
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        b = ser.read(1)
        if not b:
            continue
        win += b
        if len(win) > 4:
            del win[:-4]
        if bytes(win) == b"DEC4":
            break
    else:
        raise TimeoutError("timed out waiting for DEC4 header")

    meta = read_exact(ser, 4, timeout_s=2.0)
    if len(meta) != 4:
        raise TimeoutError("short DEC4 header")
    count, rx_flags, rx_on10 = struct.unpack("<HBB", meta)
    raw = read_exact(ser, count * 4, timeout_s=8.0)
    if len(raw) != count * 4:
        raise TimeoutError(f"short frame: got {len(raw)}/{count * 4} bytes")
    vals = list(struct.unpack(f"<{count}I", raw))
    return count, rx_flags, rx_on10 * 10, vals


def fmt_short(v: int) -> str:
    av = abs(v)
    if av < 100:
        return f"{v:2d}"
    if av < 1000:
        return f"{v // 100}h" if v >= 0 else f"-{av // 100}"
    if av < 10000:
        return f"{v // 1000}k" if v >= 0 else f"-{av // 1000}"
    if av < 100000:
        return f"{av // 1000:2d}"
    return "++"


def ansi_heat(val: float, vmax: float, ch: str, use_color: bool) -> str:
    if not use_color:
        return ch
    t = 0.0 if vmax <= 0 else max(0.0, min(1.0, val / vmax))
    if t < 0.02:
        return f"\x1b[38;5;236m{ch}\x1b[0m"
    if t < 0.25:
        return f"\x1b[38;5;27m{ch}\x1b[0m"
    if t < 0.50:
        return f"\x1b[38;5;45m{ch}\x1b[0m"
    if t < 0.75:
        return f"\x1b[38;5;226m{ch}\x1b[0m"
    return f"\x1b[38;5;196m{ch}\x1b[0m"


def render_frame(
    vals: list[int],
    baseline: list[int] | None,
    flags: int,
    on_us: int,
    max_val: int,
    fps: float,
    delta_mode: bool,
    numeric: bool,
    use_color: bool,
) -> str:
    is_col = bool(flags & FLAG_COL_MODE)
    is_illum = bool(flags & FLAG_ILLUM)
    is_20ma = bool(flags & FLAG_ILLUM_20MA)
    is_timer = bool(flags & FLAG_TIMER_TICKS)
    is_wide = bool(flags & FLAG_WIDE_SENSE)
    unit = "ticks" if is_timer else "iters"

    if delta_mode and baseline and len(baseline) == len(vals):
        disp = [v - b for v, b in zip(vals, baseline)]
        mag = [abs(d) for d in disp]
        scale = max(max(mag), 10)
    else:
        disp = vals
        mag = vals
        scale = max(vals) if max(vals) > 0 else 1

    vmin = min(vals)
    vmax = max(vals)
    vmed = statistics.median(vals)
    sat = sum(1 for v in vals if v >= max_val)
    peak_idx = max(range(len(mag)), key=lambda i: mag[i])

    centroid = None
    pos_str = ""
    if delta_mode and baseline and len(baseline) == len(vals):
        max_mag = max(mag) if mag else 0
        thr = max(15000, max_mag // 4) if max_mag > 0 else 15000
        active = [(i, m) for i, m in enumerate(mag) if m > thr]
        if active:
            wsum = sum(m for _, m in active)
            centroid = sum(i * m for i, m in active) / wsum
            pos_str = f"  pos=dcol {centroid:.1f} (x={centroid * 2.0 + 1.0:.1f}/43)"
        else:
            pos_str = "  pos=none"

    mode_s = "COL" if is_col else ("PB19-WIDE" if is_wide else "PB19-BOT")
    ill_s = ("ILLUM-20mA" if is_20ma else "ILLUM-5mA") if is_illum else "ILLUM-OFF"
    view_s = "DELTA" if (delta_mode and baseline) else "RAW"

    lines = [
        f"Optical Rev-Bias | {mode_s} | {ill_s} | chg={on_us}us | max={max_val} {unit} | {view_s} | {fps:4.1f} fps",
        f"min={vmin}  med={vmed:.1f}  max={vmax}  sat={sat}/{len(vals)}  peak=dcol{peak_idx}={disp[peak_idx]}{pos_str}",
        "",
    ]

    if numeric:
        lines.append(" ".join(f"{d:7d}" for d in disp[:11]))
        lines.append(" ".join(f"{i:7d}" for i in range(11)))
        lines.append(" ".join(f"{d:7d}" for d in disp[11:]))
        lines.append(" ".join(f"{i:7d}" for i in range(11, 22)))
    else:
        row_h = 10
        for r in range(row_h, 0, -1):
            thr = (r - 1) / row_h
            cells = []
            for m in mag:
                frac = m / scale if scale > 0 else 0.0
                if frac >= thr + 0.08:
                    cells.append(ansi_heat(m, scale, "██", use_color))
                elif frac >= thr + 0.02:
                    cells.append(ansi_heat(m, scale, "▄▄", use_color))
                else:
                    cells.append("  ")
            lines.append(" ".join(cells))
        if delta_mode and baseline and len(baseline) == len(vals):
            if centroid is not None:
                ptr_idx = max(0, min(len(vals) - 1, round(centroid)))
                ptr_cells = [" ▲" if i == ptr_idx else "  " for i in range(len(vals))]
                lines.append(" ".join(ptr_cells))
            else:
                lines.append("")
        lines.append(" ".join(f"{i:2d}" for i in range(len(vals))))
        lines.append(" ".join(fmt_short(d) for d in disp))

    lines.append("")
    lines.append("Keys: [c]al [d]elta [n]um [i]llum [h]5/20mA [w]ide [m]pb19/col [t]timer [+/-]chg [[/]]max [q]uit")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Nearby-LED illuminated reverse-bias optical diagnostic.")
    ap.add_argument("--port", default=None, help="Serial port (default: auto-detect 0416:5020)")
    ap.add_argument("--mode", choices=["pb19", "col"], default="pb19")
    ap.add_argument("--no-illum", action="store_true", help="Disable nearby-LED illumination during decay")
    ap.add_argument("--low-drive", action="store_true", help="Drive nearby illuminators at 5 mA instead of 20 mA")
    ap.add_argument("--wide", action="store_true", help="In pb19 mode, ground all 21 non-illum pins")
    ap.add_argument("--on-us", type=int, default=50, help="Reverse-bias charge pulse width in us (0..2550)")
    ap.add_argument("--max-iters", type=int, default=500000, help="Max poll iterations or TMR1 ticks")
    ap.add_argument("--timer", action="store_true", help="Measure 60 MHz TMR1 ticks instead of CPU loop count")
    ap.add_argument("--delta", action="store_true", help="Start in baseline-subtracted delta mode")
    ap.add_argument("--numeric", action="store_true", help="Print numeric values instead of bar chart")
    ap.add_argument("--once", action="store_true", help="Capture one frame, print, and exit")
    args = ap.parse_args()

    port = args.port or find_port()
    flags = 0
    if args.mode == "col":
        flags |= FLAG_COL_MODE
    if not args.no_illum:
        flags |= FLAG_ILLUM
        if not args.low_drive:
            flags |= FLAG_ILLUM_20MA
    if args.timer:
        flags |= FLAG_TIMER_TICKS
    if args.wide:
        flags |= FLAG_WIDE_SENSE

    on_us = max(0, min(2550, args.on_us))
    max_val = max(1, min(2000000, args.max_iters))

    ser = serial.Serial(port, 115200, timeout=0.2)
    try:
        if args.once:
            t0 = time.monotonic()
            _, rx_flags, rx_on_us, vals = request_frame(ser, flags, on_us, max_val)
            dt = max(time.monotonic() - t0, 1e-6)
            print(
                render_frame(
                    vals,
                    None,
                    rx_flags,
                    rx_on_us,
                    max_val,
                    1.0 / dt,
                    False,
                    args.numeric,
                    sys.stdout.isatty(),
                )
            )
            return 0

        is_tty = sys.stdin.isatty() and sys.stdout.isatty()
        old_termios = None
        if is_tty:
            old_termios = termios.tcgetattr(sys.stdin.fileno())
            tty.setcbreak(sys.stdin.fileno())

        baseline = None
        delta_mode = args.delta
        numeric = args.numeric
        fps = 0.0
        try:
            if is_tty:
                sys.stdout.write("\x1b[2J\x1b[?25l")
                sys.stdout.flush()
            while True:
                t0 = time.monotonic()
                _, rx_flags, rx_on_us, vals = request_frame(ser, flags, on_us, max_val)
                dt = max(time.monotonic() - t0, 1e-6)
                inst_fps = 1.0 / dt
                fps = inst_fps if fps == 0.0 else (fps * 0.7 + inst_fps * 0.3)

                if delta_mode and (baseline is None or len(baseline) != len(vals)):
                    baseline = list(vals)

                frame_txt = render_frame(
                    vals,
                    baseline,
                    rx_flags,
                    rx_on_us,
                    max_val,
                    fps,
                    delta_mode,
                    numeric,
                    is_tty,
                )
                if is_tty:
                    sys.stdout.write("\x1b[H" + frame_txt + "\x1b[J\n")
                else:
                    sys.stdout.write(frame_txt + "\n\n")
                sys.stdout.flush()

                if is_tty and select.select([sys.stdin], [], [], 0.0)[0]:
                    ch = sys.stdin.read(1)
                    if ch in ("q", "Q", "\x03"):
                        break
                    elif ch in ("c", "C"):
                        baseline = list(vals)
                    elif ch in ("d", "D"):
                        if baseline is None or len(baseline) != len(vals):
                            baseline = list(vals)
                        delta_mode = not delta_mode
                    elif ch in ("n", "N"):
                        numeric = not numeric
                    elif ch in ("i", "I"):
                        flags ^= FLAG_ILLUM
                        baseline = None
                    elif ch in ("h", "H"):
                        flags ^= FLAG_ILLUM_20MA
                        baseline = None
                    elif ch in ("w", "W"):
                        flags ^= FLAG_WIDE_SENSE
                        baseline = None
                    elif ch in ("m", "M"):
                        flags ^= FLAG_COL_MODE
                        baseline = None
                    elif ch in ("t", "T"):
                        flags ^= FLAG_TIMER_TICKS
                        baseline = None
                    elif ch in ("+", "="):
                        on_us = min(2550, on_us + 20)
                        baseline = None
                    elif ch == "-":
                        on_us = max(0, on_us - 20)
                        baseline = None
                    elif ch == "]":
                        max_val = min(2000000, max_val * 2)
                        baseline = None
                    elif ch == "[":
                        max_val = max(200, max_val // 2)
                        baseline = None
        finally:
            if is_tty:
                sys.stdout.write("\x1b[?25h\n")
                sys.stdout.flush()
            if old_termios is not None:
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_termios)
    finally:
        ser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
