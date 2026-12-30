#!/usr/bin/env python3
"""Convert a grayscale/color GIF to the Badge Magic 4-level grayscale format
("GM4A") and upload it over USB CDC serial (/dev/ttyACM*).

Usage:
    tools/send_gif.py animation.gif
    tools/send_gif.py animation.gif --preview
    tools/send_gif.py animation.gif --dither bayer --gamma 1.2 --port /dev/ttyACM0
"""

import argparse
import re
import struct
import sys
import time
from pathlib import Path

from PIL import Image, ImageSequence

COLS = 44
ROWS = 11
MAGIC = b"GM4A"
LIVE_MAGIC = b"GM4F"
VERSION = 1
HDR_FMT = "<4sBBHHHI"
HDR_SIZE = struct.calcsize(HDR_FMT)  # 16
FRAME_BYTES = COLS * ROWS * 2 // 8   # 121
FRAME_RECORD = 2 + FRAME_BYTES       # 123
MIN_DELAY_MS = 17                    # ~58 FPS hardware scan rate
MAX_DELAY_MS = 10000
FLASH_MAX_BYTES = 0x7C00             # 31744, strictly below offlog @ 0x7C00
MAX_FRAMES = (FLASH_MAX_BYTES - HDR_SIZE) // FRAME_RECORD  # 257

USB_VID = 0x0416
USB_PID = 0x5020

SHADES = (" ", "░", "▒", "█")

BAYER_4X4 = (
    ( 0,  8,  2, 10),
    (12,  4, 14,  6),
    ( 3, 11,  1,  9),
    (15,  7, 13,  5),
)

try:
    RESAMPLE = Image.Resampling.LANCZOS
except AttributeError:
    RESAMPLE = Image.LANCZOS


def fit_image(img: Image.Image, mode: str) -> Image.Image:
    """Resize/crop/letterbox a grayscale 'L' image to exactly 44x11."""
    w, h = img.size
    if (w, h) == (COLS, ROWS):
        return img
    if mode == "stretch":
        return img.resize((COLS, ROWS), RESAMPLE)
    if mode == "cover":
        scale = max(COLS / w, ROWS / h)
        nw, nh = max(COLS, round(w * scale)), max(ROWS, round(h * scale))
        resized = img.resize((nw, nh), RESAMPLE)
        left = (nw - COLS) // 2
        top = (nh - ROWS) // 2
        return resized.crop((left, top, left + COLS, top + ROWS))
    # contain (letterbox on black)
    scale = min(COLS / w, ROWS / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    resized = img.resize((nw, nh), RESAMPLE)
    canvas = Image.new("L", (COLS, ROWS), 0)
    canvas.paste(resized, ((COLS - nw) // 2, (ROWS - nh) // 2))
    return canvas


def quantize_4level(img: Image.Image, gamma: float, dither: str, invert: bool) -> list[int]:
    """Quantize a 44x11 'L' image to row-major levels in {0, 1, 2, 3}."""
    raw = list(img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata())
    inv_gamma = 1.0 / gamma if gamma > 0 else 1.0

    vals = []
    for p in raw:
        v = p / 255.0
        if invert:
            v = 1.0 - v
        v = max(0.0, min(1.0, v)) ** inv_gamma
        vals.append(v * 3.0)

    if dither == "none":
        return [max(0, min(3, round(v))) for v in vals]

    if dither == "bayer":
        out = []
        for y in range(ROWS):
            for x in range(COLS):
                t = (BAYER_4X4[y & 3][x & 3] + 0.5) / 16.0 - 0.5
                q = round(vals[y * COLS + x] + t)
                out.append(max(0, min(3, q)))
        return out

    # Atkinson (6/8 error spread) or Floyd-Steinberg error diffusion
    buf = vals[:]
    out = [0] * (COLS * ROWS)
    for y in range(ROWS):
        for x in range(COLS):
            idx = y * COLS + x
            old = buf[idx]
            new = max(0, min(3, round(old)))
            out[idx] = new
            if dither == "atkinson":
                err = (old - new) * 0.125
                if x + 1 < COLS:
                    buf[idx + 1] += err
                if x + 2 < COLS:
                    buf[idx + 2] += err
                if y + 1 < ROWS:
                    if x > 0:
                        buf[idx + COLS - 1] += err
                    buf[idx + COLS] += err
                    if x + 1 < COLS:
                        buf[idx + COLS + 1] += err
                if y + 2 < ROWS:
                    buf[idx + 2 * COLS] += err
            else:
                err = old - new
                if x + 1 < COLS:
                    buf[idx + 1] += err * (7.0 / 16.0)
                if y + 1 < ROWS:
                    if x > 0:
                        buf[idx + COLS - 1] += err * (3.0 / 16.0)
                    buf[idx + COLS] += err * (5.0 / 16.0)
                    if x + 1 < COLS:
                        buf[idx + COLS + 1] += err * (1.0 / 16.0)
    return out


def pack_pixels(levels: list[int]) -> bytes:
    """Pack 44x11 2-bit levels into 121-byte row-major 2bpp (LSB-first)."""
    pixels = bytearray(FRAME_BYTES)
    for y in range(ROWS):
        row_off = y * (COLS * 2 // 8)
        for x in range(COLS):
            v = levels[y * COLS + x] & 0x03
            pixels[row_off + (x >> 2)] |= v << ((x & 3) * 2)
    return bytes(pixels)


def pack_frame(levels: list[int], delay_ms: int) -> bytes:
    """Pack 44x11 2-bit levels into 2-byte LE delay + 121-byte row-major 2bpp."""
    delay = max(MIN_DELAY_MS, min(MAX_DELAY_MS, int(delay_ms)))
    return struct.pack("<H", delay) + pack_pixels(levels)


def pack_live_frame(levels: list[int]) -> bytes:
    """Pack 44x11 2-bit levels into a 125-byte RAM-only GM4F live packet."""
    return LIVE_MAGIC + pack_pixels(levels)


def load_gif_frames(path: Path, args: argparse.Namespace) -> tuple[list[tuple[list[int], int]], int]:
    """Load, composite, resize, subsample, and quantize GIF frames."""
    im = Image.open(path)
    frames: list[tuple[list[int], int]] = []
    override_delay = None
    if args.fps is not None:
        override_delay = max(MIN_DELAY_MS, min(MAX_DELAY_MS, round(1000.0 / args.fps)))
    elif args.delay_ms is not None:
        override_delay = max(MIN_DELAY_MS, min(MAX_DELAY_MS, args.delay_ms))
    else:
        raw_comment = im.info.get("comment", b"")
        comment = raw_comment.decode("utf-8", errors="ignore") if isinstance(raw_comment, (bytes, bytearray)) else str(raw_comment)
        m = re.search(r"BADGEMAGIC_DELAY_MS=(\d+)", comment)
        if m:
            override_delay = max(MIN_DELAY_MS, min(MAX_DELAY_MS, int(m.group(1))))

    for frame in ImageSequence.Iterator(im):
        rgba = frame.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
        comp = Image.alpha_composite(bg, rgba).convert("L")
        fitted = fit_image(comp, args.fit)
        levels = quantize_4level(fitted, args.gamma, args.dither, args.invert)
        delay = override_delay if override_delay is not None else frame.info.get("duration", im.info.get("duration", 100))
        if not delay or delay <= 0:
            delay = 100
        delay = max(MIN_DELAY_MS, min(MAX_DELAY_MS, int(delay)))
        frames.append((levels, delay))

    if not frames:
        raise ValueError(f"No frames found in {path}")

    limit = args.max_frames
    if limit is not None and len(frames) > limit:
        total_ms = sum(d for _, d in frames)
        idxs = [int(i * len(frames) / limit) for i in range(limit)]
        avg_delay = max(MIN_DELAY_MS, min(MAX_DELAY_MS, round(total_ms / limit)))
        frames = [(frames[i][0], override_delay if override_delay is not None else avg_delay) for i in idxs]

    default_delay = frames[0][1]
    return frames, default_delay


def build_gm4a(frames: list[tuple[list[int], int]], default_delay: int) -> bytes:
    """Assemble the complete GM4A binary payload."""
    body = b"".join(pack_frame(levels, delay) for levels, delay in frames)
    total = HDR_SIZE + len(body)
    if total > FLASH_MAX_BYTES:
        raise ValueError(f"Payload too large: {total} > {FLASH_MAX_BYTES} bytes")
    hdr = struct.pack(HDR_FMT, MAGIC, VERSION, 0, len(frames), default_delay, 0, total)
    return hdr + body


def print_preview(frames: list[tuple[list[int], int]], max_show: int) -> None:
    """Print terminal shaded preview of animation frames."""
    count = min(len(frames), max_show)
    for idx in range(count):
        levels, delay = frames[idx]
        print(f"Frame {idx + 1}/{len(frames)} ({delay} ms):")
        print("+" + "-" * COLS + "+")
        for y in range(ROWS):
            line = "".join(SHADES[levels[y * COLS + x]] for x in range(COLS))
            print(f"|{line}|")
        print("+" + "-" * COLS + "+")
    if len(frames) > count:
        print(f"... ({len(frames) - count} more frame(s) not shown)")


def find_serial_port() -> str | None:
    """Auto-detect the Badge Magic USB CDC port (VID 0416, PID 5020)."""
    import serial.tools.list_ports

    for port in serial.tools.list_ports.comports():
        if port.vid == USB_VID and port.pid == USB_PID:
            return port.device
    default = Path("/dev/ttyACM0")
    return str(default) if default.exists() else None


def upload_serial(payload: bytes, port: str, wait_ack: bool) -> bool:
    """Stream GM4A payload over USB CDC serial in 64-byte chunks."""
    import serial

    print(f"Opening {port} and sending {len(payload)} bytes...")
    with serial.Serial(
        port=port,
        baudrate=115200,
        timeout=0.5,
        write_timeout=5.0,
        dsrdtr=False,
        rtscts=False,
    ) as ser:
        ser.reset_input_buffer()
        sent = 0
        next_page_pause = 256
        while sent < len(payload):
            chunk = payload[sent : sent + 64]
            ser.write(chunk)
            ser.flush()
            sent += len(chunk)
            if sent >= next_page_pause:
                time.sleep(0.008)
                next_page_pause += 256
        print(f"Sent {sent} bytes.")

        if not wait_ack:
            return True

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            line = ser.readline()
            if not line:
                continue
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            print(f"Badge: {text}")
            if "GM4A OK" in text:
                return True
            if "GM4A ERR" in text:
                return False

        print("Warning: timed out waiting for GM4A OK/ERR response.", file=sys.stderr)
        return False


def stream_serial(frames: list[tuple[list[int], int]], port: str, loops: int) -> None:
    """Stream frames live to RAM via GM4F (zero flash wear, unlimited frames)."""
    import serial

    packets = [(pack_live_frame(levels), delay / 1000.0) for levels, delay in frames]
    print(f"Streaming {len(packets)} frame(s) live to {port} (Ctrl+C to stop)...")
    sent_frames = 0
    start_t = time.monotonic()
    next_t = start_t
    loop_idx = 0

    with serial.Serial(
        port=port,
        baudrate=115200,
        timeout=0.1,
        write_timeout=5.0,
        dsrdtr=False,
        rtscts=False,
    ) as ser:
        try:
            while loops == 0 or loop_idx < loops:
                for pkt, delay_s in packets:
                    ser.write(pkt[:64])
                    ser.write(pkt[64:])
                    ser.flush()
                    sent_frames += 1
                    next_t += delay_s
                    sleep_s = next_t - time.monotonic()
                    if sleep_s > 0:
                        time.sleep(sleep_s)
                    elif sleep_s < -0.25:
                        next_t = time.monotonic()
                loop_idx += 1
        except KeyboardInterrupt:
            pass

    elapsed = max(1e-6, time.monotonic() - start_t)
    print(f"Stopped after {sent_frames} frames ({sent_frames / elapsed:.1f} FPS avg).")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Convert a GIF to 4-level grayscale (GM4A) and send over USB serial."
    )
    p.add_argument("gif", type=Path, nargs="?", default=None, help="Input GIF or image file")
    p.add_argument(
        "--webcam",
        action="store_true",
        help="Launch interactive GUI to crop and stream your webcam live to the badge (GM4F)",
    )
    p.add_argument(
        "--camera",
        default="/dev/video0",
        help="V4L2 webcam device path for --webcam (default: /dev/video0)",
    )
    p.add_argument("--port", default=None, help="Serial port (default: auto-detect 0416:5020)")
    p.add_argument(
        "--stream",
        action="store_true",
        help="Stream frames live to RAM (GM4F, no flash wear, no 257-frame limit)",
    )
    p.add_argument(
        "--loops",
        type=int,
        default=0,
        help="Number of loops in --stream mode (0 = infinite until Ctrl+C)",
    )
    p.add_argument(
        "--fit",
        choices=("contain", "cover", "stretch"),
        default="contain",
        help="Resize mode when input is not 44x11 (default: contain)",
    )
    p.add_argument("--gamma", type=float, default=1.0, help="Gamma correction (default: 1.0)")
    p.add_argument(
        "--dither",
        choices=("none", "bayer", "floyd", "atkinson"),
        default=None,
        help="Quantization dithering (default: none for GIF, bayer for --webcam)",
    )
    p.add_argument("--invert", action="store_true", help="Invert brightness")
    delay_grp = p.add_mutually_exclusive_group()
    delay_grp.add_argument("--fps", type=float, default=None, help="Override frame rate (FPS, up to ~58)")
    delay_grp.add_argument("--delay-ms", type=int, default=None, help=f"Override frame delay (ms, min {MIN_DELAY_MS})")
    p.add_argument(
        "--max-frames",
        type=int,
        default=None,
        help=f"Maximum number of frames (default: {MAX_FRAMES} for flash upload, unlimited for --stream)",
    )
    p.add_argument("--preview", action="store_true", help="Print shaded terminal preview and exit")
    p.add_argument(
        "--preview-frames",
        type=int,
        default=6,
        help="Number of frames to show with --preview (default: 6)",
    )
    p.add_argument("--save-bin", type=Path, default=None, help="Save packed GM4A binary to file")
    p.add_argument("--no-wait-ack", action="store_true", help="Do not wait for GM4A OK/ERR reply")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    if args.webcam:
        import webcam_gui

        return webcam_gui.run_gui(
            camera=args.camera,
            port=args.port,
            dither=args.dither or "bayer",
            gamma=args.gamma,
            invert=args.invert,
            fps=args.fps if args.fps is not None else 30.0,
        )

    if args.dither is None:
        args.dither = "none"

    if args.gif is None:
        print("Error: specify a GIF path or pass --webcam.", file=sys.stderr)
        return 2
    if not args.gif.is_file():
        print(f"Error: file not found: {args.gif}", file=sys.stderr)
        return 2

    if args.max_frames is None and not args.stream:
        args.max_frames = MAX_FRAMES
    elif args.max_frames is not None and not args.stream:
        args.max_frames = min(args.max_frames, MAX_FRAMES)

    frames, default_delay = load_gif_frames(args.gif, args)
    if args.stream:
        print(f"{args.gif}: {len(frames)} frame(s) ({len(frames) * (4 + FRAME_BYTES)} B live stream)")
    else:
        payload = build_gm4a(frames, default_delay)
        print(f"{args.gif}: {len(frames)} frame(s), {len(payload)} / {FLASH_MAX_BYTES} bytes")
        if args.save_bin is not None:
            args.save_bin.write_bytes(payload)
            print(f"Saved GM4A binary to {args.save_bin}")

    if args.preview:
        print_preview(frames, args.preview_frames)
        return 0

    port = args.port or find_serial_port()
    if not port:
        print("Error: could not find Badge Magic serial port (/dev/ttyACM*).", file=sys.stderr)
        return 1

    if args.stream:
        stream_serial(frames, port, args.loops)
        return 0

    ok = upload_serial(payload, port, not args.no_wait_ack)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
