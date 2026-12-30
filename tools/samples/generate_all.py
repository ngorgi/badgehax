#!/usr/bin/env python3
"""Generate ALL 66 silky-smooth 6-bit (64-level, 0..63) 44x11 looping animations
into tools/samples/.

Each GIF uses an exact 64-entry grayscale palette, <= 86 frames (fitting inside
G64A's 86-frame / 31,744-byte Data-Flash limit), and embeds
comment=b"BADGEMAGIC_DELAY_MS=<ms> BADGEMAGIC_LEVELS=64" so tools/send_gif.py
picks up exact timing and 64-level encoding automatically.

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
LEVELS = 64
MAX_LEVEL = LEVELS - 1
GRAY_LEVELS = tuple(round(i * 255 / MAX_LEVEL) for i in range(LEVELS))
PALETTE = [v for level in GRAY_LEVELS for v in (level, level, level)] + [0] * (256 - LEVELS) * 3
MIN_FRAMES = 48
TARGET_FRAMES = 84
MAX_FRAMES = 86
MIN_DELAY_MS = 17
MAX_DELAY_MS = 60
MIN_DISTINCT_LEVELS = 24
G64A_HDR_BYTES = 16
G64A_FRAME_RECORD = 365
G64A_FLASH_MAX = 0x7C00  # 31,744 bytes

MODULES = (
    "generate_samples",
    "pack_a",
    "pack_b",
    "pack_c",
    "pack_d",
    "pack_e",
    "pack_f",
)


def _resample_if_needed(
    grids: list[list[list[int]]], duration_ms: int
) -> tuple[list[list[list[int]]], int]:
    orig_n = len(grids)
    if orig_n <= MAX_FRAMES:
        return grids, duration_ms
    idxs = [int(i * orig_n / TARGET_FRAMES) for i in range(TARGET_FRAMES)]
    new_ms = max(MIN_DELAY_MS, min(MAX_DELAY_MS, round(duration_ms * orig_n / TARGET_FRAMES)))
    return [grids[i] for i in idxs], new_ms


def _save_gif(
    out_dir: Path,
    name: str,
    grids: list[list[list[int]]],
    duration_ms: int,
) -> tuple[int, int, int]:
    grids, duration_ms = _resample_if_needed(grids, duration_ms)
    n_frames = len(grids)
    assert MIN_FRAMES <= n_frames <= MAX_FRAMES, (
        f"{name}: frame count {n_frames} out of {MIN_FRAMES}..{MAX_FRAMES}"
    )
    assert MIN_DELAY_MS <= duration_ms <= MAX_DELAY_MS, (
        f"{name}: duration_ms={duration_ms} out of {MIN_DELAY_MS}..{MAX_DELAY_MS}"
    )

    flash_bytes = G64A_HDR_BYTES + n_frames * G64A_FRAME_RECORD
    assert flash_bytes <= G64A_FLASH_MAX, (
        f"{name}: G64A size {flash_bytes} exceeds {G64A_FLASH_MAX}"
    )

    # Resampling 128->84 frames can skip a single-frame peak (leaving max 61..62);
    # rescale gently to keep full 0..63 dynamic range.
    cur_max = max(v for g in grids for row in g for v in row)
    if 60 <= cur_max < MAX_LEVEL:
        scale = MAX_LEVEL / cur_max
        grids = [[[min(MAX_LEVEL, round(v * scale)) for v in row] for row in g] for g in grids]

    frames = []
    used: set[int] = set()
    for f, g in enumerate(grids):
        assert len(g) == ROWS, f"{name} frame {f}: bad rows {len(g)}"
        flat: list[int] = []
        for y, row in enumerate(g):
            assert len(row) == COLS, f"{name} frame {f} row {y}: bad cols {len(row)}"
            for x, v in enumerate(row):
                assert isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_LEVEL, (
                    f"{name} frame {f} ({x},{y}) = {v!r} not int in 0..{MAX_LEVEL}"
                )
                flat.append(v)
                used.add(v)
        img = Image.new("P", (COLS, ROWS))
        img.putpalette(PALETTE)
        img.putdata(flat)
        frames.append(img)

    assert 0 in used, f"{name}: missing level 0 (used={sorted(used)})"
    assert MAX_LEVEL in used, f"{name}: missing level {MAX_LEVEL} (max={max(used)})"
    assert len(used) >= MIN_DISTINCT_LEVELS, (
        f"{name}: only {len(used)} distinct levels (< {MIN_DISTINCT_LEVELS})"
    )

    out_path = out_dir / name
    frames[0].save(
        out_path,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=duration_ms,
        comment=f"BADGEMAGIC_DELAY_MS={duration_ms} BADGEMAGIC_LEVELS=64".encode("ascii"),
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

    print(f"{'Module':<18} {'GIF':<28} {'Frm':>3} {'ms':>3} {'Lvl':>5} {'G64A B':>7} {'GIF B':>7}")
    print("-" * 78)
    for mod_name, name, n_frm, ms, n_lvl, flash_b, gif_b in sorted(all_rows, key=lambda r: (r[0], r[1])):
        print(f"{mod_name:<18} {name:<28} {n_frm:>3} {ms:>3} {n_lvl:>2}/64 {flash_b:>7} {gif_b:>7}")
    print("-" * 78)
    print(f"Generated {len(all_rows)} 64-level GIFs in {SAMPLES_DIR}")


if __name__ == "__main__":
    main()
