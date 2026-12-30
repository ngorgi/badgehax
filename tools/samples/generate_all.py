#!/usr/bin/env python3
"""Generate ALL 66 silky-smooth 58 FPS (17 ms/frame) looping 44x11 animations
in BOTH brightness variants (132 GIFs total):
  - 4-level {0, 1, 2, 3} (0, 85, 170, 255) -> tools/samples/
  - 3-level {0, 1, 3}    (0, 85, 255)      -> tools/samples/levels_013/

Each GIF is saved with duration=17 and comment=b"BADGEMAGIC_DELAY_MS=17" so
tools/send_gif.py automatically uses exact 17 ms (~58.8 FPS) timing without
needing --fps 58 on the command line.

Usage:
    python3 tools/samples/generate_all.py
"""

from __future__ import annotations

import concurrent.futures
import importlib
import sys
from pathlib import Path

from PIL import Image

SAMPLES_DIR = Path(__file__).resolve().parent
DIR_013 = SAMPLES_DIR / "levels_013"
COLS, ROWS = 44, 11
GRAY_LEVELS = (0, 85, 170, 255)
PALETTE = [v for level in GRAY_LEVELS for v in (level, level, level)] + [0] * (256 - 4) * 3
COMMENT_17 = b"BADGEMAGIC_DELAY_MS=17"
MIN_FRAMES = 120
MAX_FRAMES = 240
TARGET_MS = 17

MODULES = (
    "generate_samples",
    "pack_a",
    "pack_b",
    "pack_c",
    "pack_d",
    "pack_e",
    "pack_f",
)


def _save_gif(
    out_dir: Path,
    name: str,
    grids: list[list[list[int]]],
    duration_ms: int,
    allowed: tuple[int, ...],
) -> int:
    assert MIN_FRAMES <= len(grids) <= MAX_FRAMES, (
        f"{name}: frame count {len(grids)} out of {MIN_FRAMES}..{MAX_FRAMES}"
    )
    assert duration_ms == TARGET_MS, f"{name}: duration_ms={duration_ms} != {TARGET_MS}"

    frames = []
    used = set()
    for f, g in enumerate(grids):
        assert len(g) == ROWS, f"{name} frame {f}: bad rows {len(g)}"
        flat = []
        for y, row in enumerate(g):
            assert len(row) == COLS, f"{name} frame {f} row {y}: bad cols {len(row)}"
            for x, v in enumerate(row):
                assert v in allowed, f"{name} frame {f} ({x},{y}) = {v} not in {allowed}"
                flat.append(v)
                used.add(v)
        img = Image.new("P", (COLS, ROWS))
        img.putpalette(PALETTE)
        img.putdata(flat)
        frames.append(img)

    assert used == set(allowed), f"{name}: used levels {sorted(used)} != {sorted(allowed)}"

    out_path = out_dir / name
    frames[0].save(
        out_path,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=duration_ms,
        comment=f"BADGEMAGIC_DELAY_MS={duration_ms}".encode("ascii"),
        loop=0,
        disposal=2,
        optimize=True,
    )
    return out_path.stat().st_size


def _remap_2_to_1(grids: list[list[list[int]]]) -> list[list[list[int]]]:
    return [[[1 if v == 2 else v for v in row] for row in g] for g in grids]


def _run_module(mod_name: str) -> list[tuple[str, str, int, int, int]]:
    sys.path.insert(0, str(SAMPLES_DIR))
    mod = importlib.import_module(mod_name)
    results = []
    for gen in mod.GENERATORS:
        name, grids, duration_ms = gen()
        s4 = _save_gif(SAMPLES_DIR, name, grids, duration_ms, (0, 1, 2, 3))
        if name == "brightness_test.gif" and mod_name == "generate_samples":
            sys.path.insert(0, str(DIR_013))
            g013 = importlib.import_module("generate_013")
            n3, grids3, d3 = g013.make_brightness_test_013()
            assert n3 == name
            s3 = _save_gif(DIR_013, name, grids3, d3, (0, 1, 3))
        else:
            s3 = _save_gif(DIR_013, name, _remap_2_to_1(grids), duration_ms, (0, 1, 3))
        results.append((mod_name, name, len(grids), s4, s3))
    return results


def main() -> None:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    DIR_013.mkdir(parents=True, exist_ok=True)

    all_rows: list[tuple[str, str, int, int, int]] = []
    with concurrent.futures.ProcessPoolExecutor() as pool:
        for chunk in pool.map(_run_module, MODULES):
            all_rows.extend(chunk)

    print(f"Generated {len(all_rows)} animations x 2 variants = {len(all_rows) * 2} GIFs @ 17 ms (~58.8 FPS):")
    print(f"{'Module':<17} {'Animation':<24} {'Frames':>6} {'4-lvl':>8} {'3-lvl':>8}")
    print("-" * 68)
    for mod_name, name, nframes, s4, s3 in all_rows:
        print(f"{mod_name:<17} {name:<24} {nframes:>6d} {s4:>7d}B {s3:>7d}B")


if __name__ == "__main__":
    main()
