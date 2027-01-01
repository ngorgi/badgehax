#!/usr/bin/env python3
"""Convert a grayscale/color GIF to the Badge Magic 4-bit (16-level) grayscale format
("G16A") and upload it over USB CDC serial (/dev/ttyACM*), stream live RAM-only
"G16F" frames, or launch the interactive webcam streamer GUI.

Usage:
    tools/send_gif.py animation.gif
    tools/send_gif.py animation.gif --preview
    tools/send_gif.py animation.gif --stream --fps 58
    tools/send_gif.py --webcam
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
LEVELS = 16
MAX_LEVEL = LEVELS - 1               # 15
MAGIC = b"G16A"
LIVE_MAGIC = b"G16F"
MAGIC_64 = b"G64A"
LIVE_MAGIC_64 = b"G64F"
WALL_MAGIC_64 = b"G64W"
WALL_MAGIC_16 = b"G16W"
WALL_MAGIC_04 = b"G04W"
WALL_MAGIC_H4 = b"GH4W"
WALL_MAGIC_01 = b"G01W"
WALL_CTRL_MAGIC = b"GWAL"
WALL_CMD_MAGIC = b"GWC!"
WALL_ASSIGN_MAGIC = b"GWA!"
WALL_FLAG_COMMIT = 0x01
LEVELS_64 = 64
MAX_LEVEL_64 = LEVELS_64 - 1         # 63
VERSION = 1
HDR_FMT = "<4sBBHHHI"
HDR_SIZE = struct.calcsize(HDR_FMT)  # 16
FRAME_BYTES = COLS * ROWS * 4 // 8   # 242 (4bpp packed, 22 bytes/row)
FRAME_RECORD = 2 + FRAME_BYTES       # 244
LIVE_PACKET_SIZE = 4 + FRAME_BYTES   # 246
FRAME_BYTES_64 = COLS * ROWS * 6 // 8  # 363 (6bpp packed, 4 pixels / 3 bytes)
FRAME_RECORD_64 = 2 + FRAME_BYTES_64   # 365
LIVE_PACKET_SIZE_64 = 4 + FRAME_BYTES_64  # 367
MIN_DELAY_MS = 17                    # ~58.8 FPS
MAX_DELAY_MS = 10000
FLASH_MAX_BYTES = 0x7C00             # 31744, strictly below offlog @ 0x7C00
MAX_FRAMES = (FLASH_MAX_BYTES - HDR_SIZE) // FRAME_RECORD        # 130
MAX_FRAMES_64 = (FLASH_MAX_BYTES - HDR_SIZE) // FRAME_RECORD_64  # 86

USB_VID = 0x0416
USB_PID = 0x5020

SHADES = " .,:;-=+*oO#%░▒█"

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


def quantize_levels(img: Image.Image, max_level: int, gamma: float, dither: str, invert: bool) -> list[int]:
    """Quantize a 44x11 'L' image to row-major integer levels in 0..max_level."""
    raw = list(img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata())
    inv_gamma = 1.0 / gamma if gamma > 0 else 1.0

    vals = []
    for p in raw:
        v = p / 255.0
        if invert:
            v = 1.0 - v
        v = max(0.0, min(1.0, v)) ** inv_gamma
        vals.append(v * float(max_level))

    if dither == "none":
        return [max(0, min(max_level, round(v))) for v in vals]

    if dither == "bayer":
        out = []
        for y in range(ROWS):
            for x in range(COLS):
                t = (BAYER_4X4[y & 3][x & 3] + 0.5) / 16.0 - 0.5
                q = round(vals[y * COLS + x] + t)
                out.append(max(0, min(max_level, q)))
        return out

    # Atkinson (6/8 error spread) or Floyd-Steinberg error diffusion
    buf = vals[:]
    out = [0] * (COLS * ROWS)
    for y in range(ROWS):
        for x in range(COLS):
            idx = y * COLS + x
            old = buf[idx]
            new = max(0, min(max_level, round(old)))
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


def quantize_16level(img: Image.Image, gamma: float, dither: str, invert: bool) -> list[int]:
    """Quantize a 44x11 'L' image to row-major 4-bit levels in 0..15."""
    return quantize_levels(img, MAX_LEVEL, gamma, dither, invert)


# Keep backwards-compatible alias
quantize_4level = quantize_16level


def pack_pixels(levels: list[int]) -> bytes:
    """Pack 44x11 4-bit levels into 242-byte row-major 4bpp (LSB-first nibbles)."""
    pixels = bytearray(FRAME_BYTES)
    row_bytes = COLS // 2  # 22
    for y in range(ROWS):
        row_off = y * row_bytes
        for x in range(COLS):
            v = levels[y * COLS + x] & 0x0F
            pixels[row_off + (x >> 1)] |= v << ((x & 1) * 4)
    return bytes(pixels)


def pack_pixels_64(levels: list[int]) -> bytes:
    """Pack 44x11 6-bit levels (0..63) into 363-byte row-major 6bpp (4 pixels per 3 bytes)."""
    out = bytearray(FRAME_BYTES_64)
    for i in range(0, COLS * ROWS, 4):
        v = (
            (levels[i] & 0x3F)
            | ((levels[i + 1] & 0x3F) << 6)
            | ((levels[i + 2] & 0x3F) << 12)
            | ((levels[i + 3] & 0x3F) << 18)
        )
        j = (i // 4) * 3
        out[j] = v & 0xFF
        out[j + 1] = (v >> 8) & 0xFF
        out[j + 2] = (v >> 16) & 0xFF
    return bytes(out)


def pack_frame(levels: list[int], delay_ms: int) -> bytes:
    """Pack 44x11 4-bit levels into 2-byte LE delay + 242-byte row-major 4bpp."""
    delay = max(MIN_DELAY_MS, min(MAX_DELAY_MS, int(delay_ms)))
    return struct.pack("<H", delay) + pack_pixels(levels)


def pack_frame_64(levels: list[int], delay_ms: int) -> bytes:
    """Pack 44x11 6-bit levels into 2-byte LE delay + 363-byte row-major 6bpp."""
    delay = max(MIN_DELAY_MS, min(MAX_DELAY_MS, int(delay_ms)))
    return struct.pack("<H", delay) + pack_pixels_64(levels)


def pack_live_frame(levels: list[int]) -> bytes:
    """Pack 44x11 4-bit levels into a 246-byte RAM-only G16F live packet."""
    return LIVE_MAGIC + pack_pixels(levels)


def pack_live_frame_64(levels: list[int]) -> bytes:
    """Pack 44x11 6-bit levels into a 367-byte RAM-only G64F live packet."""
    return LIVE_MAGIC_64 + pack_pixels_64(levels)


def pack_wall_frame_64(slot: int, seq: int, levels: list[int], commit: bool = False) -> bytes:
    """Pack 44x11 6-bit levels into a 370-byte G64W multi-badge wall packet."""
    flags = WALL_FLAG_COMMIT if commit else 0
    return struct.pack("<4sBBB", WALL_MAGIC_64, slot & 0x0F, seq & 0xFF, flags) + pack_pixels_64(levels)


def pack_wall_frame_16(slot: int, seq: int, levels16: list[int], commit: bool = False) -> bytes:
    """Pack 44x11 4-bit levels (0..15) into a 249-byte G16W single-RF-packet wall frame."""
    flags = WALL_FLAG_COMMIT if commit else 0
    return struct.pack("<4sBBB", WALL_MAGIC_16, slot & 0x1F, seq & 0xFF, flags) + pack_pixels(levels16)


def _pack_pixels_2bpp(levels4: list[int]) -> bytes:
    """Pack 484 values (0..3) into 121 bytes, 4 pixels/byte LSB-first."""
    out = bytearray(121)
    for i in range(121):
        base = i * 4
        out[i] = (
            (int(levels4[base]) & 0x03)
            | ((int(levels4[base + 1]) & 0x03) << 2)
            | ((int(levels4[base + 2]) & 0x03) << 4)
            | ((int(levels4[base + 3]) & 0x03) << 6)
        )
    return bytes(out)


def pack_wall_frame_4(
    seq: int, s0: int, levels4_0: list[int], s1: int, levels4_1: list[int]
) -> bytes:
    """Pack two 44x11 2-bit (4-level) frames into a 249-byte G04W packet."""
    return (
        struct.pack("<4sBBB", WALL_MAGIC_04, seq & 0xFF, s0 & 0xFF, s1 & 0xFF)
        + _pack_pixels_2bpp(levels4_0)
        + _pack_pixels_2bpp(levels4_1)
    )


def _pack_pixels_h4(levels16: list[int]) -> bytes:
    """Downsample 44x11 -> 22x11 horizontally and pack 4bpp into 121 bytes."""
    out = bytearray(121)
    for row in range(ROWS):
        rbase = row * COLS
        for pair in range(COLS // 4):
            c0 = rbase + pair * 4
            p0 = (int(levels16[c0]) + int(levels16[c0 + 1]) + 1) >> 1
            p1 = (int(levels16[c0 + 2]) + int(levels16[c0 + 3]) + 1) >> 1
            out[row * 11 + pair] = (min(15, max(0, p0)) & 0x0F) | (
                (min(15, max(0, p1)) & 0x0F) << 4
            )
    return bytes(out)


def pack_wall_frame_h4(
    seq: int, s0: int, levels16_0: list[int], s1: int, levels16_1: list[int]
) -> bytes:
    """Pack two 22x11 4-bit (16-level) frames into a 249-byte GH4W packet."""
    return (
        struct.pack("<4sBBB", WALL_MAGIC_H4, seq & 0xFF, s0 & 0xFF, s1 & 0xFF)
        + _pack_pixels_h4(levels16_0)
        + _pack_pixels_h4(levels16_1)
    )


def pack_wall_frame_1(seq: int, slots_and_bits: list[tuple[int, list[int]]]) -> bytes:
    """Pack up to four 44x11 1-bit frames (0/1) into a 251-byte G01W packet."""
    slots = [0xFF, 0xFF, 0xFF, 0xFF]
    bits = bytearray(242)
    for k, (slot, lv1) in enumerate(slots_and_bits[:4]):
        slots[k] = slot & 0xFF
        base = k * (ROWS * COLS)
        for i, v in enumerate(lv1):
            if v:
                sb = base + i
                bits[sb >> 3] |= 1 << (sb & 7)
    return (
        struct.pack(
            "<4sBBBBB", WALL_MAGIC_01, seq & 0xFF, slots[0], slots[1], slots[2], slots[3]
        )
        + bytes(bits)
    )


def pack_wall_ctrl(
    slot: int, phy: int = 0xFF, channel: int = 0xFF, gap_ticks: int = 0, blank_rx: bool = False
) -> bytes:
    """Build an 8-byte GWAL control packet (slot 0..31, 0xFD dedicated TX, 0xFE hybrid TX, 0xFF exit)."""
    flags = (gap_ticks & 0x0F) | (0x10 if blank_rx else 0)
    return struct.pack(
        "<4sBBBB", WALL_CTRL_MAGIC, slot & 0xFF, phy & 0xFF, channel & 0xFF, flags
    )


def pack_wall_cmd(
    seq: int,
    cmd: int,
    arg: int = 0,
    next_ch: int = 0xFF,
    next_phy: int = 0xFF,
    repeat: int = 4,
) -> bytes:
    """Build a 10-byte GWC! broadcast fiducial/control command packet."""
    return struct.pack(
        "<4sBBBBBB",
        WALL_CMD_MAGIC,
        seq & 0xFF,
        cmd & 0xFF,
        arg & 0xFF,
        next_ch & 0xFF,
        next_phy & 0xFF,
        max(1, min(255, int(repeat))),
    )


def pack_wall_assign(
    seq: int,
    epoch: int,
    slot: int,
    mac_bytes: bytes,
) -> bytes:
    """Build a 13-byte GWA! ALOHA slot assignment packet (raw LE MAC[0..5])."""
    if len(mac_bytes) != 6:
        raise ValueError(f"Expected 6-byte MAC, got {len(mac_bytes)} bytes")
    return struct.pack(
        "<4sBBB6s",
        WALL_ASSIGN_MAGIC,
        seq & 0xFF,
        epoch & 0xFF,
        slot & 0xFF,
        mac_bytes,
    )


def detect_gif_is64(path: Path) -> bool:
    """Return True if a GIF advertises BADGEMAGIC_LEVELS=64 in its comment."""
    with Image.open(path) as im:
        raw_comment = im.info.get("comment", b"")
    comment = raw_comment.decode("utf-8", errors="ignore") if isinstance(raw_comment, (bytes, bytearray)) else str(raw_comment)
    return re.search(r"BADGEMAGIC_LEVELS=64\b", comment) is not None


def load_gif_frames(path: Path, args: argparse.Namespace) -> tuple[list[tuple[list[int], int]], int]:
    """Load, composite, resize, subsample, and quantize GIF frames."""
    im = Image.open(path)
    frames: list[tuple[list[int], int]] = []
    override_delay = None
    is64 = getattr(args, "use_64", False)
    max_lvl = MAX_LEVEL_64 if is64 else MAX_LEVEL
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
        levels = quantize_levels(fitted, max_lvl, args.gamma, args.dither, args.invert)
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


def build_g16a(frames: list[tuple[list[int], int]], default_delay: int) -> bytes:
    """Assemble the complete 4-bit G16A binary payload."""
    body = b"".join(pack_frame(levels, delay) for levels, delay in frames)
    total = HDR_SIZE + len(body)
    if total > FLASH_MAX_BYTES:
        raise ValueError(f"Payload too large: {total} > {FLASH_MAX_BYTES} bytes")
    hdr = struct.pack(HDR_FMT, MAGIC, VERSION, 0, len(frames), default_delay, 0, total)
    return hdr + body


def build_g64a(frames: list[tuple[list[int], int]], default_delay: int) -> bytes:
    """Assemble the complete 6-bit (64-level) G64A binary payload."""
    body = b"".join(pack_frame_64(levels, delay) for levels, delay in frames)
    total = HDR_SIZE + len(body)
    if total > FLASH_MAX_BYTES:
        raise ValueError(f"Payload too large: {total} > {FLASH_MAX_BYTES} bytes")
    hdr = struct.pack(HDR_FMT, MAGIC_64, VERSION, 0, len(frames), default_delay, 0, total)
    return hdr + body


build_gm4a = build_g16a


def print_preview(frames: list[tuple[list[int], int]], max_show: int, is64: bool = False) -> None:
    """Print shaded terminal preview of animation frames."""
    count = min(len(frames), max_show)
    for idx in range(count):
        levels, delay = frames[idx]
        print(f"Frame {idx + 1}/{len(frames)} ({delay} ms):")
        print("+" + "-" * COLS + "+")
        for y in range(ROWS):
            if is64:
                line = "".join(SHADES[(levels[y * COLS + x] & 0x3F) >> 2] for x in range(COLS))
            else:
                line = "".join(SHADES[levels[y * COLS + x] & 0x0F] for x in range(COLS))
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
    """Stream G16A payload over USB CDC serial in 64-byte chunks."""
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
            if "G16A OK" in text:
                return True
            if "G16A ERR" in text:
                return False

        print("Warning: timed out waiting for G16A OK/ERR response.", file=sys.stderr)
        return False


def stream_serial(frames: list[tuple[list[int], int]], port: str, loops: int, is64: bool = False) -> None:
    """Stream 4-bit (G16F) or 6-bit (G64F) frames live to RAM (zero flash wear)."""
    import serial

    packer = pack_live_frame_64 if is64 else pack_live_frame
    label = "6-bit" if is64 else "4-bit"
    packets = [(packer(levels), delay / 1000.0) for levels, delay in frames]
    print(f"Streaming {len(packets)} {label} frame(s) live to {port} (Ctrl+C to stop)...")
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
                    for off in range(0, len(pkt), 64):
                        ser.write(pkt[off : off + 64])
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
        description="Convert a GIF to 4-bit (16-level) grayscale (G16A) and send over USB serial."
    )
    p.add_argument("gif", type=Path, nargs="?", default=None, help="Input GIF or image file")
    p.add_argument(
        "--webcam",
        action="store_true",
        help="Launch interactive GUI to crop and stream your webcam live to the badge (G16F)",
    )
    p.add_argument(
        "--video",
        type=Path,
        default=None,
        help="Launch interactive GUI to crop, tune, and stream an arbitrary video file live to the badge (G16F)",
    )
    p.add_argument(
        "--shader",
        nargs="?",
        const="ripple+sweep",
        default=None,
        choices=("ripple+sweep", "ripple", "sweep", "interference", "plasma", "spiral", "radar"),
        help="Launch interactive GUI with a built-in shader demo (default: ripple+sweep)",
    )
    p.add_argument(
        "--camera",
        default="auto",
        help="V4L2 webcam device path for --webcam / calibration (default: auto, prefers external USB cam)",
    )
    p.add_argument(
        "--badges",
        type=int,
        default=1,
        help="Number of stacked badges for --webcam/--video wall mode (1..8, default: 1)",
    )
    p.add_argument("--port", default=None, help="Serial port (default: auto-detect 0416:5020)")
    p.add_argument("--ports", default=None, help="Comma-separated TX serial ports for Multi-TX")
    p.add_argument(
        "--tx-mode",
        choices=("auto", "G64W", "G16W", "G04W", "GH4W", "G01W"),
        default="auto",
        help="RF wall packet format (default: auto)",
    )
    p.add_argument(
        "--phy",
        choices=("1M", "2M", "S8", "S2"),
        default="S2",
        help="RF PHY for wall mode (default: S2)",
    )
    p.add_argument("--channel", type=int, default=23, help="RF channel 0..39 (default: 23)")
    p.add_argument(
        "--dedicated-tx",
        action="store_true",
        help="Run TX dongle(s) without local LED display",
    )
    p.add_argument(
        "--stream",
        action="store_true",
        help="Stream frames live to RAM (G16F, no flash wear, no 130-frame limit)",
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
    p.add_argument(
        "--64",
        dest="use_64",
        action="store_true",
        help="Encode as 6-bit (64-level) G64A/G64F (auto-enabled if GIF has BADGEMAGIC_LEVELS=64)",
    )
    p.add_argument("--preview", action="store_true", help="Print shaded terminal preview and exit")
    p.add_argument(
        "--preview-frames",
        type=int,
        default=6,
        help="Number of frames to show with --preview (default: 6)",
    )
    p.add_argument("--save-bin", type=Path, default=None, help="Save packed G16A binary to file")
    p.add_argument("--no-wait-ack", action="store_true", help="Do not wait for G16A OK/ERR reply")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    if args.webcam or args.video is not None or args.shader is not None:
        if args.video is not None and not args.video.is_file():
            print(f"Error: video file not found: {args.video}", file=sys.stderr)
            return 2
        import webcam_gui

        ports = [x.strip() for x in args.ports.split(",") if x.strip()] if args.ports else None
        return webcam_gui.run_gui(
            camera=args.camera,
            video=args.video,
            shader=args.shader,
            port=args.port,
            ports=ports,
            tx_mode=args.tx_mode,
            dedicated_tx=args.dedicated_tx,
            rf_phy=args.phy,
            rf_channel=args.channel,
            dither=args.dither or "bayer",
            gamma=args.gamma,
            invert=args.invert,
            fps=args.fps if args.fps is not None else 30.0,
            badges=max(1, min(8, args.badges)),
        )

    if args.dither is None:
        args.dither = "none"

    if args.gif is None:
        print("Error: specify a GIF path, --video PATH, --webcam, or --shader [NAME].", file=sys.stderr)
        return 2
    if not args.gif.is_file():
        print(f"Error: file not found: {args.gif}", file=sys.stderr)
        return 2

    if not args.use_64 and detect_gif_is64(args.gif):
        args.use_64 = True

    max_f = MAX_FRAMES_64 if args.use_64 else MAX_FRAMES
    if args.max_frames is None and not args.stream:
        args.max_frames = max_f
    elif args.max_frames is not None and not args.stream:
        args.max_frames = min(args.max_frames, max_f)

    frames, default_delay = load_gif_frames(args.gif, args)
    if args.stream:
        pkt_sz = LIVE_PACKET_SIZE_64 if args.use_64 else LIVE_PACKET_SIZE
        bits_lbl = "6-bit G64F" if args.use_64 else "4-bit G16F"
        print(f"{args.gif}: {len(frames)} frame(s) ({len(frames) * pkt_sz} B live {bits_lbl} stream)")
    else:
        payload = build_g64a(frames, default_delay) if args.use_64 else build_g16a(frames, default_delay)
        fmt_lbl = "6-bit G64A" if args.use_64 else "4-bit G16A"
        print(f"{args.gif}: {len(frames)} frame(s), {len(payload)} / {FLASH_MAX_BYTES} bytes ({fmt_lbl})")
        if args.save_bin is not None:
            args.save_bin.write_bytes(payload)
            print(f"Saved {fmt_lbl} binary to {args.save_bin}")

    if args.preview:
        print_preview(frames, args.preview_frames, is64=args.use_64)
        return 0

    port = args.port or find_serial_port()
    if not port:
        print("Error: could not find Badge Magic serial port (/dev/ttyACM*).", file=sys.stderr)
        return 1

    if args.stream:
        stream_serial(frames, port, args.loops, is64=args.use_64)
        return 0

    ok = upload_serial(payload, port, not args.no_wait_ack)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
