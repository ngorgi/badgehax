#!/usr/bin/env python3
"""Generate ONLY the 4-bit (16-level) brightness calibration test GIF:
    tools/samples/brightness_test_4bit.gif

Uses an exact 16-entry grayscale palette (0, 17, 34, ..., 255), 120 frames
at 17 ms (~58.8 FPS, fits comfortably in G16A's 130-frame flash limit), and
embeds comment=b"BADGEMAGIC_DELAY_MS=17" so tools/send_gif.py picks up exact
17 ms timing automatically.

Usage:
    python3 tools/samples/generate_brightness_test_4bit.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image

COLS = 44
ROWS = 11
LEVELS = 16
GRAY_LEVELS = tuple(round(i * 255 / (LEVELS - 1)) for i in range(LEVELS))  # 0, 17, ..., 255
PALETTE = [v for level in GRAY_LEVELS for v in (level, level, level)] + [0] * (256 - LEVELS) * 3
OUT_PATH = Path(__file__).resolve().parent / "brightness_test_4bit.gif"
N_FRAMES = 120
DURATION_MS = 17


def make_frames() -> list[Image.Image]:
    frames: list[Image.Image] = []
    for f in range(N_FRAMES):
        phase = 2.0 * math.pi * f / N_FRAMES
        grid = [[0] * COLS for _ in range(ROWS)]

        # Rows 0..4: 16 distinct vertical calibration bars (levels 0..15 across 44 cols).
        for y in range(5):
            for x in range(COLS):
                grid[y][x] = (x * LEVELS) // COLS

        # Row 5: smooth anti-aliased gliding dot across all 44 columns.
        dot_x = (f / N_FRAMES) * COLS
        for x in range(COLS):
            d = min(abs(x - dot_x), COLS - abs(x - dot_x))
            if d < 2.2:
                val = math.exp(-(d * d) / 1.1)
                grid[5][x] = max(0, min(15, round(val * 15.0)))

        # Rows 6..10: silky 16-level breathing sine gradient wave.
        breath = 0.5 + 0.5 * math.sin(phase)
        for y in range(6, ROWS):
            for x in range(COLS):
                wave = 0.5 + 0.5 * math.sin(
                    2.0 * math.pi * x / COLS * 1.5 - phase + (y - 6) * 0.30
                )
                val = 0.78 * wave + 0.22 * breath
                grid[y][x] = max(0, min(15, round(val * 15.0)))

        img = Image.new("P", (COLS, ROWS))
        img.putpalette(PALETTE)
        img.putdata([grid[y][x] for y in range(ROWS) for x in range(COLS)])
        frames.append(img)

    return frames


def main() -> None:
    frames = make_frames()
    frames[0].save(
        OUT_PATH,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=DURATION_MS,
        comment=f"BADGEMAGIC_DELAY_MS={DURATION_MS}".encode("ascii"),
        loop=0,
        disposal=2,
        optimize=True,
    )
    print(f"Generated {OUT_PATH}: {len(frames)} frames, {DURATION_MS} ms/frame, {OUT_PATH.stat().st_size} bytes")


if __name__ == "__main__":
    main()
