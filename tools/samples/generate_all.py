#!/usr/bin/env python3
"""Generate ALL 66 silky-smooth 4-bit (16-level, 0..15) 44x11 looping animations
into tools/samples/.

Each GIF uses an exact 16-entry grayscale palette (0, 17, 34, ..., 255),
60..130 frames (fitting inside G16A's 130-frame / 31,744-byte Data-Flash limit),
and embeds comment=b"BADGEMAGIC_DELAY_MS=<ms>" so tools/send_gif.py picks up
exact timing automatically.

Usage:
    PYTHONDONTWRITEBYTECODE=1 python3 tools/samples/generate_all.py
"""

from __future__ import annotations

import concurrent.futures
import importlib
import sys
from pathlib import Path

from PIL import Image

SAMPLES_DIR = Path(__file__).resolve().parent
COLS, ROWS = 44, 11
LEVELS = 16
GRAY_LEVELS = tuple(round(i * 255 / (LEVELS - 1)) for i in range(LEVELS))  # 0, 17, ..., 255
PALETTE = [v for level in GRAY_LEVELS for v in (level, level, level)] + [0] * (256 - LEVELS) * 3
MIN_FRAMES = 60
MAX_FRAMES = 130
MIN_DELAY_MS = 17
MAX_DELAY_MS = 34
MIN_DISTINCT_LEVELS = 12
G16A_HDR_BYTES = 16
G16A_FRAME_RECORD = 244
G16A_FLASH_MAX = 0x7C00  # 31,744 bytes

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
) -> tuple[int, int, int]:
    n_frames = len(grids)
    assert MIN_FRAMES <= n_frames <= MAX_FRAMES, (
        f"{name}: frame count {n_frames} out of {MIN_FRAMES}..{MAX_FRAMES}"
    )
    assert MIN_DELAY_MS <= duration_ms <= MAX_DELAY_MS, (
        f"{name}: duration_ms={duration_ms} out of {MIN_DELAY_MS}..{MAX_DELAY_MS}"
    )

    flash_bytes = G16A_HDR_BYTES + n_frames * G16A_FRAME_RECORD
    assert flash_bytes <= G16A_FLASH_MAX, (
        f"{name}: G16A size {flash_bytes} exceeds {G16A_FLASH_MAX}"
    )

    frames = []
    used: set[int] = set()
    for f, g in enumerate(grids):
        assert len(g) == ROWS, f"{name} frame {f}: bad rows {len(g)}"
        flat: list[int] = []
        for y, row in enumerate(g):
            assert len(row) == COLS, f"{name} frame {f} row {y}: bad cols {len(row)}"
            for x, v in enumerate(row):
                assert isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 15, (
                    f"{name} frame {f} ({x},{y}) = {v!r} not int in 0..15"
                )
                flat.append(v)
                used.add(v)
        img = Image.new("P", (COLS, ROWS))
        img.putpalette(PALETTE)
        img.putdata(flat)
        frames.append(img)

    assert 0 in used, f"{name}: missing level 0 (used={sorted(used)})"
    assert 15 in used, f"{name}: missing level 15 (used={sorted(used)})"
    assert len(used) >= MIN_DISTINCT_LEVELS, (
        f"{name}: only {len(used)} distinct levels {sorted(used)} (< {MIN_DISTINCT_LEVELS})"
    )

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
    return len(used), flash_bytes, out_path.stat().st_size


def _run_module(mod_name: str) -> list[tuple[str, str, int, int, int, int, int]]:
    sys.path.insert(0, str(SAMPLES_DIR))
    mod = importlib.import_module(mod_name)
    results = []
    for gen in mod.GENERATORS:
        name, grids, duration_ms = gen()
        n_lvl, flash_b, gif_b = _save_gif(SAMPLES_DIR, name, grids, duration_ms)
        results.append((mod_name, name, len(grids), duration_ms, n_lvl, flash_b, gif_b))
    return results


def main() -> None:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

    all_rows: list[tuple[str, str, int, int, int, int, int]] = []
    with concurrent.futures.ProcessPoolExecutor() as pool:
        for chunk in pool.map(_run_module, MODULES):
            all_rows.extend(chunk)

    print(f"{'Module':<18} {'GIF':<28} {'Frm':>3} {'ms':>3} {'Lvl':>5} {'G16A B':>7} {'GIF B':>7}")
    print("-" * 78)
    for mod_name, name, n_frm, ms, n_lvl, flash_b, gif_b in sorted(all_rows, key=lambda r: (r[0], r[1])):
        print(f"{mod_name:<18} {name:<28} {n_frm:>3} {ms:>3} {n_lvl:>2}/16 {flash_b:>7} {gif_b:>7}")
    print("-" * 78)
    print(f"Generated {len(all_rows)} 4-bit GIFs in {SAMPLES_DIR}")


if __name__ == "__main__":
    main()
