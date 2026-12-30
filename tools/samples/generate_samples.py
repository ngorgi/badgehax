#!/usr/bin/env python3
"""Generate 6 looping 44x11 4-level grayscale sample GIF animations.

Uses only the Python standard library and Pillow (no numpy required).
Each output GIF uses an exact 4-entry grayscale palette (0, 85, 170, 255),
opaque full frames with disposal=2, and loop=0 so frames decode cleanly
without ghosting and map 1:1 to Badge Magic 2-bit brightness levels (0..3).

Usage:
    python3 tools/samples/generate_samples.py
"""

from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image

COLS = 44
ROWS = 11
GRAY_LEVELS = (0, 85, 170, 255)
PALETTE = [v for level in GRAY_LEVELS for v in (level, level, level)] + [0] * (256 - 4) * 3
OUT_DIR = Path(__file__).resolve().parent


def blank_grid() -> list[list[int]]:
    return [[0] * COLS for _ in range(ROWS)]


def grid_to_frame(grid: list[list[int]]) -> Image.Image:
    """Convert a ROWS x COLS grid of levels in 0..3 to a paletted GIF frame."""
    img = Image.new("P", (COLS, ROWS))
    img.putpalette(PALETTE)
    flat = [max(0, min(3, grid[y][x])) for y in range(ROWS) for x in range(COLS)]
    img.putdata(flat)
    return img


def save_gif(name: str, grids: list[list[list[int]]], duration_ms: int) -> Path:
    """Save frames as an opaque, infinitely looping 4-level grayscale GIF."""
    assert 120 <= len(grids) <= 240, f"{name}: frame count {len(grids)} out of 120..240 range"
    frames = [grid_to_frame(g) for g in grids]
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


def make_brightness_test() -> tuple[str, list[list[list[int]]], int]:
    """Calibration bars (levels 0, 1, 2, 3) plus a sweeping breathing wave."""
    n_frames = 198
    duration_ms = 17
    grids = []
    for f in range(n_frames):
        t = f / n_frames
        phase = 2.0 * math.pi * t
        g = blank_grid()

        # Rows 0..4: four solid 11-column calibration bars (levels 0, 1, 2, 3).
        for y in range(5):
            for x in range(COLS):
                g[y][x] = x // 11

        # Row 5: clean 1-pixel dark separator with a smoothly gliding tick.
        tick_pos = t * COLS
        for x in range(COLS):
            dist_behind = (tick_pos - x) % COLS
            dist_ahead = (x - tick_pos) % COLS
            if dist_behind < 0.72:
                g[5][x] = 2
            elif dist_behind < 2.1 or dist_ahead < 0.45:
                g[5][x] = 1

        # Rows 6..10: smooth breathing gradient wave sweeping across all 4 levels.
        breath = 0.5 + 0.5 * math.sin(phase)
        for y in range(6, ROWS):
            for x in range(COLS):
                wave = 0.5 + 0.5 * math.sin(2.0 * math.pi * x / COLS * 1.5 - phase + (y - 6) * 0.35)
                val = 0.72 * wave + 0.28 * breath
                g[y][x] = min(3, int(val * 4.0))

        grids.append(g)
    return "brightness_test.gif", grids, duration_ms


def make_matrix_rain() -> tuple[str, list[list[list[int]]], int]:
    """Matrix digital rain with bright heads (255) and 3-step fading trails."""
    n_frames = 210
    duration_ms = 17
    rng = random.Random(42)

    # Every drop has an exact integer number of wraps across the loop for a seamless cycle.
    # Options: (wraps_per_loop, track_len, trail_len) matching original real-world speeds.
    profiles = (
        (2, 15, 4),  # 2 wraps over 3.57s
        (1, 30, 5),  # 1 wrap over 3.57s
        (1, 20, 4),  # 1 wrap over 3.57s
        (3, 20, 5),  # 3 wraps over 3.57s
        (2, 30, 6),  # 2 wraps over 3.57s
    )

    columns = []
    for x in range(COLS):
        # Leave a couple of slightly staggered drops on most columns for rich density.
        wraps, track_len, trail_len = rng.choice(profiles)
        offset = rng.uniform(0.0, float(track_len))
        drops = [(wraps, track_len, trail_len, offset)]
        if track_len >= 20 and rng.random() < 0.45:
            offset2 = (offset + track_len * 0.5 + rng.uniform(-2.0, 2.0)) % track_len
            drops.append((wraps, track_len, max(3, trail_len - 1), offset2))
        columns.append(drops)

    grids = []
    for f in range(n_frames):
        t = f / n_frames
        th = 2.0 * math.pi * t
        g = blank_grid()
        for x, drops in enumerate(columns):
            for wraps, track_len, trail_len, offset in drops:
                head = (offset + t * wraps * track_len) % track_len
                for y in range(ROWS):
                    ahead = (y - head) % track_len
                    d = (head - y) % track_len
                    level = 0
                    if ahead < 0.45:
                        # Smooth leading entry as drop head glides into row y.
                        level = 2 if ahead < 0.22 else 1
                    elif d < 0.90:
                        level = 3
                    elif d < 1.90:
                        level = 2
                    elif trail_len >= 5 and d < 2.90:
                        level = 2
                    elif d < trail_len:
                        level = 1

                    # Subtle periodic shimmer in the dim trail (no 58 Hz flicker).
                    if d >= 2.0 and level == 1:
                        if math.sin(th * 4.0 + x * 1.7 + y * 2.3) > 0.82:
                            level = 2
                    if level > g[y][x]:
                        g[y][x] = level
        grids.append(g)
    return "matrix_rain.gif", grids, duration_ms


def make_fire() -> tuple[str, list[list[list[int]]], int]:
    """Periodic cozy campfire flames with rising sparks fading 3->2->1->0."""
    n_frames = 210
    duration_ms = 17
    rng = random.Random(1337)

    # Pre-generate deterministic spark particles with integer cycles per loop.
    sparks = []
    for _ in range(14):
        base_x = rng.uniform(5.0, COLS - 6.0)
        cycles = rng.choice((3, 2, 1))
        phase_u = rng.random()
        sway_amp = rng.uniform(0.8, 2.2)
        sway_freq = rng.choice((1, 2))
        sway_phase = rng.uniform(0.0, 2.0 * math.pi)
        max_rise = rng.uniform(8.5, 11.2)
        sparks.append((base_x, cycles, phase_u, sway_amp, sway_freq, sway_phase, max_rise))

    # Flame tongue anchors across the hearth.
    tongues = (
        (6.0, 0.72, 1.0, 0.4),
        (12.5, 0.98, 2.0, 1.7),
        (18.5, 0.85, 1.0, 3.1),
        (23.5, 1.05, 2.0, 0.9),
        (30.0, 0.95, 1.0, 4.2),
        (36.5, 0.80, 2.0, 2.5),
    )

    grids = []
    for f in range(n_frames):
        t_norm = f / n_frames
        t = 2.0 * math.pi * t_norm
        g = blank_grid()

        # Render layered periodic flame field.
        for y in range(ROWS):
            h = ROWS - 1 - y  # 0 at bottom, 10 at top
            for x in range(COLS):
                # Warm rounded base centered along the bottom.
                nx = (x - (COLS - 1) / 2.0) / ((COLS - 2) / 2.0)
                base_profile = max(0.0, 1.0 - (nx ** 2) * 0.72)

                # Sum rising harmonic tongues that sway horizontally.
                tongue_energy = 0.0
                for cx, amp, freq, ph in tongues:
                    sway = math.sin(t * freq + ph + h * 0.38) * (0.6 + 0.16 * h)
                    dx = (x - (cx + sway)) / 4.2
                    flicker = 0.78 + 0.22 * math.sin(t * (freq + 1) - h * 0.55 + ph)
                    tongue_energy += amp * flicker * math.exp(-(dx * dx))

                # Upward-scrolling turbulence.
                turb = (
                    0.18 * math.sin(x * 0.55 - t * 2.0 - h * 0.9)
                    + 0.14 * math.sin(x * 0.92 + t * 3.0 - h * 1.15)
                    + 0.10 * math.cos(x * 0.31 - t * 1.0 - h * 0.65)
                )

                # Height cooling curve.
                heat = (0.48 * base_profile + 0.60 * min(1.35, tongue_energy)) * max(0.0, 1.0 - h / 9.2)
                heat += turb * max(0.0, 1.0 - h / 11.5)
                if h <= 1:
                    heat += 0.22 * base_profile
                if h == 0:
                    heat += 0.15 * base_profile

                if heat >= 0.76:
                    level = 3
                elif heat >= 0.48:
                    level = 2
                elif heat >= 0.25:
                    level = 1
                else:
                    level = 0
                g[y][x] = level

        # Overlay rising glowing embers/sparks with sub-pixel continuity.
        for base_x, cycles, phase_u, sway_amp, sway_freq, sway_phase, max_rise in sparks:
            u = (phase_u + t_norm * cycles) % 1.0  # 0.0 .. <1.0
            sy = (ROWS - 1.5) - u * max_rise
            sx = base_x + math.sin(2.0 * math.pi * sway_freq * u + sway_phase) * sway_amp
            if u < 0.32:
                base_lvl = 1.0
            elif u < 0.65:
                base_lvl = 0.72
            elif u < 0.90:
                base_lvl = 0.42
            else:
                base_lvl = 0.0
            if base_lvl <= 0.0:
                continue
            iy0 = int(round(sy))
            ix0 = int(round(sx))
            for dy in (-1, 0, 1):
                iy = iy0 + dy
                if not (0 <= iy < ROWS):
                    continue
                for dx in (-1, 0, 1):
                    ix = ix0 + dx
                    if not (0 <= ix < COLS):
                        continue
                    dist = math.hypot(ix - sx, iy - sy)
                    if dist >= 0.85:
                        continue
                    val = base_lvl * (1.0 - dist / 1.15)
                    if val >= 0.68:
                        spark_lvl = 3
                    elif val >= 0.38:
                        spark_lvl = 2
                    elif val >= 0.16:
                        spark_lvl = 1
                    else:
                        spark_lvl = 0
                    if spark_lvl > g[iy][ix]:
                        g[iy][ix] = spark_lvl

        grids.append(g)
    return "fire.gif", grids, duration_ms


def make_plasma() -> tuple[str, list[list[list[int]]], int]:
    """Smooth sinusoidal interference plasma shimmering across all 4 levels."""
    n_frames = 210
    duration_ms = 17
    grids = []
    for f in range(n_frames):
        t = 2.0 * math.pi * f / n_frames
        cx = 21.5 + 10.5 * math.sin(t)
        cy = 5.0 + 2.6 * math.cos(t)
        g = blank_grid()
        for y in range(ROWS):
            for x in range(COLS):
                v1 = math.sin(x * 0.24 + t)
                v2 = math.sin(y * 0.52 - t * 2.0)
                v3 = math.sin((x * 0.17 + y * 0.38) + t)
                dist = math.hypot(x - cx, (y - cy) * 1.9)
                v4 = math.sin(dist * 0.56 - t * 2.0)
                norm = (v1 + v2 + v3 + v4) / 4.0  # -1..1
                # Slightly stretch contrast so all 4 brightness bands stay vivid.
                if norm >= 0.34:
                    level = 3
                elif norm >= 0.0:
                    level = 2
                elif norm >= -0.34:
                    level = 1
                else:
                    level = 0
                g[y][x] = level
        grids.append(g)
    return "plasma.gif", grids, duration_ms


def make_heartbeat() -> tuple[str, list[list[list[int]]], int]:
    """Oscilloscope ECG heartbeat sweeping left-to-right with phosphor decay."""
    n_frames = 132
    duration_ms = 17

    # Target Y coordinate for each X column across a classic P-Q-R-S-T waveform.
    ecg_y = [7] * COLS
    # P-wave (small rounded atrial depolarization bump)
    ecg_y[7] = 6
    ecg_y[8] = 5
    ecg_y[9] = 5
    ecg_y[10] = 6
    # Q-R-S complex (sharp tall spike)
    ecg_y[14] = 8
    ecg_y[15] = 4
    ecg_y[16] = 0
    ecg_y[17] = 5
    ecg_y[18] = 10
    ecg_y[19] = 8
    # T-wave (broad ventricular repolarization wave)
    ecg_y[24] = 6
    ecg_y[25] = 5
    ecg_y[26] = 4
    ecg_y[27] = 4
    ecg_y[28] = 5
    ecg_y[29] = 6

    # Connect consecutive columns vertically so steep slopes stay unbroken.
    col_pixels: list[list[int]] = []
    for x in range(COLS):
        y_cur = ecg_y[x]
        y_prev = ecg_y[x - 1] if x > 0 else ecg_y[x]
        lo = min(y_cur, y_prev)
        hi = max(y_cur, y_prev)
        # Keep straight vertical spans continuous between adjacent columns.
        if abs(y_cur - y_prev) <= 1:
            col_pixels.append([y_cur])
        else:
            mid = (y_cur + y_prev) // 2
            if y_cur < y_prev:
                col_pixels.append(list(range(lo, mid + 1)))
            else:
                col_pixels.append(list(range(mid, hi + 1)))

    # Ensure pixel-perfect connection on the previous column's half of steep edges.
    for x in range(COLS - 1):
        y_cur = ecg_y[x]
        y_nxt = ecg_y[x + 1]
        if abs(y_nxt - y_cur) > 1:
            mid = (y_cur + y_nxt) // 2
            lo_prev = min(y_cur, mid)
            hi_prev = max(y_cur, mid)
            for yy in range(lo_prev, hi_prev + 1):
                if yy not in col_pixels[x]:
                    col_pixels[x].append(yy)

    grids = []
    for f in range(n_frames):
        head_x = (f / n_frames) * COLS  # smooth sub-column sweep, wraps cleanly 44 -> 0
        g = blank_grid()
        for x in range(COLS):
            age = (head_x - x) % COLS
            ahead = (x - head_x) % COLS
            if age < 4.2:
                level = 3
            elif age < 15.55:
                level = 2
            elif age < 28.85:
                level = 1
            elif ahead < 0.34:
                level = 1
            else:
                level = 0

            if level > 0:
                for y in col_pixels[x]:
                    if level > g[y][x]:
                        g[y][x] = level
                # Soft phosphor vertical bloom right behind the electron beam tip.
                if age < 2.9:
                    halo = 2 if age < 1.1 else 1
                    for y in col_pixels[x]:
                        for dy in (-1, 1):
                            ny = y + dy
                            if 0 <= ny < ROWS and halo > g[ny][x]:
                                g[ny][x] = halo
        grids.append(g)
    return "heartbeat.gif", grids, duration_ms


def make_comet() -> tuple[str, list[list[list[int]]], int]:
    """Glowing comet on a Lissajous figure-8 orbit with twinkling stars."""
    n_frames = 180
    duration_ms = 17

    rng = random.Random(2026)
    # Sparse dim stars with integer harmonic twinkle frequencies for seamless looping.
    stars = []
    for _ in range(16):
        sx = rng.randrange(COLS)
        sy = rng.randrange(ROWS)
        freq = rng.choice((1, 2, 3))
        ph = rng.uniform(0.0, 2.0 * math.pi)
        stars.append((sx, sy, freq, ph))

    def orbit(theta: float) -> tuple[float, float]:
        x = 21.5 + 17.5 * math.sin(theta)
        y = 5.0 + 3.6 * math.sin(2.0 * theta)
        return x, y

    tail_steps = 64
    tail_arc = 1.65  # radians of trail behind the comet head

    grids = []
    for f in range(n_frames):
        theta_head = 2.0 * math.pi * f / n_frames
        g = blank_grid()

        # Draw subtly twinkling background stars (level 0 or 1).
        for sx, sy, freq, ph in stars:
            twinkle = math.sin(theta_head * freq + ph)
            if twinkle > 0.35:
                g[sy][sx] = 1

        # Draw soft comet tail from farthest point to head so head dominates.
        for s in range(tail_steps, -1, -1):
            frac = s / tail_steps  # 1.0 = tail tip, 0.0 = head
            cx, cy = orbit(theta_head - frac * tail_arc)
            strength = (1.0 - frac) ** 1.35
            radius = 0.85 + 1.15 * (1.0 - frac)
            r_ceil = int(math.ceil(radius)) + 1
            for y in range(max(0, int(cy) - r_ceil), min(ROWS, int(cy) + r_ceil + 1)):
                for x in range(max(0, int(cx) - r_ceil), min(COLS, int(cx) + r_ceil + 1)):
                    d = math.hypot(x - cx, y - cy)
                    val = strength * math.exp(-(d * d) / (radius * radius * 0.72))
                    if val >= 0.62:
                        lvl = 3
                    elif val >= 0.30:
                        lvl = 2
                    elif val >= 0.11:
                        lvl = 1
                    else:
                        lvl = 0
                    if lvl > g[y][x]:
                        g[y][x] = lvl

        grids.append(g)
    return "comet.gif", grids, duration_ms


GENERATORS = (
    make_brightness_test,
    make_matrix_rain,
    make_fire,
    make_plasma,
    make_heartbeat,
    make_comet,
)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Generating sample GIFs in {OUT_DIR}:")
    for gen in GENERATORS:
        name, grids, duration_ms = gen()
        path = save_gif(name, grids, duration_ms)
        size = path.stat().st_size
        print(f"  {name:<22} {len(grids):3d} frames  {duration_ms:2d} ms/frame  {size:5d} bytes")


if __name__ == "__main__":
    main()
