#!/usr/bin/env python3
"""Generate 6 looping 44x11 sample GIFs using ONLY brightness levels {0, 1, 3}.

Pixel values are strictly from {0, 85, 255} (no level-2 / 170 pixels).
Uses the same 4-entry palette (0, 85, 170, 255) so indices map 1:1 to
Badge Magic 2-bit brightness levels in tools/send_gif.py.

Usage:
    python3 tools/samples/levels_013/generate_013.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image

OUT_DIR = Path(__file__).resolve().parent
PARENT_DIR = OUT_DIR.parent
sys.path.insert(0, str(PARENT_DIR))

import generate_samples as gs  # noqa: E402


def save_gif_013(name: str, grids: list[list[list[int]]], duration_ms: int) -> Path:
    """Save frames strictly containing levels in {0, 1, 3}."""
    assert 120 <= len(grids) <= 240, f"{name}: frame count {len(grids)} out of 120..240 range"
    for f, g in enumerate(grids):
        for y in range(gs.ROWS):
            for x in range(gs.COLS):
                assert g[y][x] in (0, 1, 3), f"{name} frame {f} ({x},{y}) = {g[y][x]}"

    frames = []
    for g in grids:
        img = Image.new("P", (gs.COLS, gs.ROWS))
        img.putpalette(gs.PALETTE)
        flat = [g[y][x] for y in range(gs.ROWS) for x in range(gs.COLS)]
        img.putdata(flat)
        frames.append(img)

    out_path = OUT_DIR / name
    frames[0].save(
        out_path,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=duration_ms,
        comment=b"BADGEMAGIC_DELAY_MS=17",
        loop=0,
        disposal=2,
        optimize=True,
    )
    return out_path


def make_brightness_test_013() -> tuple[str, list[list[list[int]]], int]:
    """Three calibration bars (levels 0, 1, 3) plus a 3-level breathing wave."""
    n_frames = 198
    duration_ms = 17
    grids = []
    for f in range(n_frames):
        t = f / n_frames
        phase = 2.0 * math.pi * t
        g = gs.blank_grid()

        # Rows 0..4: three solid calibration bars (0: 15 cols, 1: 15 cols, 3: 14 cols).
        for y in range(5):
            for x in range(gs.COLS):
                if x < 15:
                    g[y][x] = 0
                elif x < 30:
                    g[y][x] = 1
                else:
                    g[y][x] = 3

        # Row 5: clean 1-pixel dark separator with a smoothly gliding tick (3 head, 1 tail).
        tick_pos = t * gs.COLS
        for x in range(gs.COLS):
            dist_behind = (tick_pos - x) % gs.COLS
            dist_ahead = (x - tick_pos) % gs.COLS
            if dist_behind < 0.72:
                g[5][x] = 3
            elif dist_behind < 2.1 or dist_ahead < 0.45:
                g[5][x] = 1

        # Rows 6..10: smooth breathing wave quantized into {0, 1, 3}.
        breath = 0.5 + 0.5 * math.sin(phase)
        for y in range(6, gs.ROWS):
            for x in range(gs.COLS):
                wave = 0.5 + 0.5 * math.sin(
                    2.0 * math.pi * x / gs.COLS * 1.5 - phase + (y - 6) * 0.35
                )
                val = 0.72 * wave + 0.28 * breath
                if val >= 0.67:
                    g[y][x] = 3
                elif val >= 0.33:
                    g[y][x] = 1
                else:
                    g[y][x] = 0

        grids.append(g)
    return "brightness_test.gif", grids, duration_ms


def remap_2_to_1(grids: list[list[list[int]]]) -> list[list[list[int]]]:
    """Remap brightness level 2 -> 1 while preserving 0, 1, and 3."""
    return [
        [[1 if v == 2 else v for v in row] for row in g]
        for g in grids
    ]


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    items = [make_brightness_test_013()]
    for gen in (
        gs.make_matrix_rain,
        gs.make_fire,
        gs.make_plasma,
        gs.make_heartbeat,
        gs.make_comet,
    ):
        name, grids, duration_ms = gen()
        items.append((name, remap_2_to_1(grids), duration_ms))

    print(f"Generating {{0, 1, 3}}-only sample GIFs in {OUT_DIR}:")
    for name, grids, duration_ms in items:
        path = save_gif_013(name, grids, duration_ms)
        size = path.stat().st_size
        print(f"  {name:<22} {len(grids):3d} frames  {duration_ms:2d} ms/frame  {size:5d} bytes")


if __name__ == "__main__":
    main()
