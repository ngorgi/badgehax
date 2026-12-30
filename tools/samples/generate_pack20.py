#!/usr/bin/env python3
"""Generate 20 new looping 44x11 animations in BOTH brightness variants:
  - 4-level {0, 1, 2, 3} (0, 85, 170, 255) -> tools/samples/
  - 3-level {0, 1, 3}    (0, 85, 255)      -> tools/samples/levels_013/

Usage:
    python3 tools/samples/generate_pack20.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

SAMPLES_DIR = Path(__file__).resolve().parent
DIR_013 = SAMPLES_DIR / "levels_013"
sys.path.insert(0, str(SAMPLES_DIR))

import generate_samples as gs  # noqa: E402
import pack_a  # noqa: E402
import pack_b  # noqa: E402


def save_variant(
    out_dir: Path,
    name: str,
    grids: list[list[list[int]]],
    duration_ms: int,
    allowed: tuple[int, ...],
) -> Path:
    assert 24 <= len(grids) <= 72, f"{name}: frame count {len(grids)} out of 24..72"
    assert 40 <= duration_ms <= 80, f"{name}: duration {duration_ms} out of 40..80"

    frames = []
    for f, g in enumerate(grids):
        assert len(g) == gs.ROWS, f"{name} frame {f}: bad rows {len(g)}"
        flat = []
        for y, row in enumerate(g):
            assert len(row) == gs.COLS, f"{name} frame {f} row {y}: bad cols {len(row)}"
            for x, v in enumerate(row):
                assert v in allowed, f"{name} frame {f} ({x},{y}) = {v} not in {allowed}"
                flat.append(v)
        img = Image.new("P", (gs.COLS, gs.ROWS))
        img.putpalette(gs.PALETTE)
        img.putdata(flat)
        frames.append(img)

    out_path = out_dir / name
    frames[0].save(
        out_path,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=duration_ms,
        loop=0,
        disposal=2,
        optimize=True,
    )
    return out_path


def remap_2_to_1(grids: list[list[list[int]]]) -> list[list[list[int]]]:
    return [[[1 if v == 2 else v for v in row] for row in g] for g in grids]


def main() -> None:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    DIR_013.mkdir(parents=True, exist_ok=True)

    generators = (*pack_a.GENERATORS, *pack_b.GENERATORS)
    assert len(generators) == 20, f"Expected 20 generators, got {len(generators)}"

    print(f"Generating 20 animations in {SAMPLES_DIR} and {DIR_013}:")
    print(f"{'Animation':<22} {'Frames':>6} {'ms/f':>5} {'4-lvl GIF':>10} {'3-lvl GIF':>10}")
    print("-" * 58)
    for gen in generators:
        name, grids, duration_ms = gen()
        p4 = save_variant(SAMPLES_DIR, name, grids, duration_ms, (0, 1, 2, 3))
        p3 = save_variant(DIR_013, name, remap_2_to_1(grids), duration_ms, (0, 1, 3))
        print(
            f"{name:<22} {len(grids):>6d} {duration_ms:>5d} "
            f"{p4.stat().st_size:>9d}B {p3.stat().st_size:>9d}B"
        )


if __name__ == "__main__":
    main()
