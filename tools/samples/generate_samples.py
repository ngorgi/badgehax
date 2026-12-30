#!/usr/bin/env python3
"""Generate 6 looping 44x11 4-bit (16-level) grayscale sample GIF animations.

Uses only the Python standard library and Pillow (no numpy required).
Each output GIF uses an exact 16-entry grayscale palette (0, 17, 34, ..., 255),
opaque full frames with disposal=2, loop=0, and embeds
BADGEMAGIC_DELAY_MS=<duration_ms> as a GIF comment so tools/send_gif.py picks up
exact timing automatically. Frames map 1:1 to Badge Magic 4-bit brightness
levels (0..15).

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
LEVELS = 64
GRAY_LEVELS = tuple(round(i * 255 / (LEVELS - 1)) for i in range(LEVELS))
PALETTE = [v for level in GRAY_LEVELS for v in (level, level, level)] + [0] * (256 - LEVELS) * 3
OUT_DIR = Path(__file__).resolve().parent


def blank_grid() -> list[list[int]]:
    return [[0] * COLS for _ in range(ROWS)]


def blank_buffer() -> list[list[float]]:
    return [[0.0] * COLS for _ in range(ROWS)]


def to_level(val: float) -> int:
    """Quantize a continuous [0.0, 1.0] intensity to a 4-bit level in 0..15."""
    return max(0, min(LEVELS - 1, round(val * (LEVELS - 1))))


def buffer_to_grid(buf: list[list[float]]) -> list[list[int]]:
    return [[to_level(buf[y][x]) for x in range(COLS)] for y in range(ROWS)]


def grid_to_frame(grid: list[list[int]]) -> Image.Image:
    """Convert a ROWS x COLS grid of levels in 0..15 to a paletted GIF frame."""
    img = Image.new("P", (COLS, ROWS))
    img.putpalette(PALETTE)
    flat = [max(0, min(LEVELS - 1, grid[y][x])) for y in range(ROWS) for x in range(COLS)]
    img.putdata(flat)
    return img


def save_gif(name: str, grids: list[list[list[int]]], duration_ms: int) -> Path:
    """Save frames as an opaque, infinitely looping 16-level grayscale GIF."""
    assert 60 <= len(grids) <= 130, f"{name}: frame count {len(grids)} out of 60..130 range"
    frames = [grid_to_frame(g) for g in grids]
    out_path = OUT_DIR / name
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
    return out_path


def make_brightness_test() -> tuple[str, list[list[list[int]]], int]:
    """64-level calibration ramp, zoomed dark ramp, gliding spark, and sine wave."""
    n_frames = 84
    duration_ms = 17
    grids = []
    for f in range(n_frames):
        phase = 2.0 * math.pi * f / n_frames
        g = blank_grid()

        # Rows 0..1: full 0..63 smooth horizontal ramp across 44 cols.
        for y in (0, 1):
            for x in range(COLS):
                g[y][x] = round(x * 63 / (COLS - 1))

        # Rows 2..3: zoomed dark-end ramp 0..21 (2 cols per step).
        for y in (2, 3):
            for x in range(COLS):
                g[y][x] = x // 2

        # Row 4: smooth 64-level anti-aliased gliding spark.
        dot_x = (f / n_frames) * COLS
        for x in range(COLS):
            d = min(abs(x - dot_x), COLS - abs(x - dot_x))
            if d < 2.6:
                g[4][x] = to_level(math.exp(-(d * d) / 1.3))

        # Rows 5..10: silky 64-level diagonal breathing sine wave (checks zero droop).
        breath = 0.5 + 0.5 * math.sin(phase)
        for y in range(5, ROWS):
            for x in range(COLS):
                wave = 0.5 + 0.5 * math.sin(
                    2.0 * math.pi * x / COLS * 1.5 - phase + (y - 5) * 0.32
                )
                g[y][x] = to_level(0.80 * wave + 0.20 * breath)

        grids.append(g)
    return "brightness_test.gif", grids, duration_ms


def make_matrix_rain() -> tuple[str, list[list[list[int]]], int]:
    """Matrix digital rain with sub-pixel glowing heads and continuous fading trails."""
    n_frames = 120
    duration_ms = 24
    rng = random.Random(42)

    # Every drop has an exact integer number of wraps across the loop for a seamless cycle.
    # Options: (wraps_per_loop, track_len, trail_len)
    profiles = (
        (2, 16, 6.5),
        (1, 24, 7.5),
        (1, 18, 6.0),
        (2, 22, 8.0),
        (1, 28, 8.5),
    )

    columns = []
    for x in range(COLS):
        wraps, track_len, trail_len = rng.choice(profiles)
        offset = rng.uniform(0.0, float(track_len))
        peak = rng.uniform(0.82, 1.0)
        drops = [(wraps, track_len, trail_len, offset, peak)]
        if track_len >= 18 and rng.random() < 0.55:
            offset2 = (offset + track_len * 0.5 + rng.uniform(-2.0, 2.0)) % track_len
            peak2 = rng.uniform(0.65, 1.0)
            drops.append((wraps, track_len, max(4.5, trail_len - 1.5), offset2, peak2))
        columns.append(drops)

    # Guarantee at least a few drops hit full peak 1.0 for crisp level-15 heads.
    columns[0][0] = (*columns[0][0][:4], 1.0)

    grids = []
    for f in range(n_frames):
        t = f / n_frames
        th = 2.0 * math.pi * t
        buf = blank_buffer()
        for x, drops in enumerate(columns):
            for wraps, track_len, trail_len, offset, peak in drops:
                head = (offset + t * wraps * track_len) % track_len
                for y in range(ROWS):
                    ahead = (y - head) % track_len
                    d = (head - y) % track_len
                    val = 0.0
                    if ahead < 0.85:
                        # Sub-pixel leading entry as the bright head glides into row y.
                        u = 1.0 - ahead / 0.85
                        val = peak * (u * u * (3.0 - 2.0 * u))
                    elif d < trail_len:
                        # Smooth bright head core merging into an exponential trail decay.
                        core = math.exp(-(d * d) / 0.45)
                        frac = 1.0 - d / trail_len
                        trail = 0.72 * (frac ** 1.55)
                        val = max(core, trail)
                        # Subtle continuous harmonic shimmer along the dim tail.
                        if d >= 0.8:
                            shimmer = 0.85 + 0.15 * math.sin(th * 3.0 + x * 1.7 + y * 2.1)
                            val *= shimmer
                        val *= peak

                    if val > buf[y][x]:
                        buf[y][x] = val
        grids.append(buffer_to_grid(buf))
    return "matrix_rain.gif", grids, duration_ms


def make_fire() -> tuple[str, list[list[list[int]]], int]:
    """Periodic cozy campfire flames with continuous 16-level heat and soft embers."""
    n_frames = 120
    duration_ms = 25
    rng = random.Random(1337)

    # Pre-generate deterministic spark particles with integer cycles per loop.
    sparks = []
    for _ in range(16):
        base_x = rng.uniform(4.5, COLS - 5.5)
        cycles = rng.choice((1, 2, 3))
        phase_u = rng.random()
        sway_amp = rng.uniform(0.8, 2.3)
        sway_freq = rng.choice((1, 2))
        sway_phase = rng.uniform(0.0, 2.0 * math.pi)
        max_rise = rng.uniform(8.2, 11.4)
        peak = rng.uniform(0.75, 1.0)
        sparks.append((base_x, cycles, phase_u, sway_amp, sway_freq, sway_phase, max_rise, peak))

    # Flame tongue anchors across the hearth.
    tongues = (
        (5.5, 0.74, 1.0, 0.4),
        (12.0, 0.98, 2.0, 1.7),
        (18.5, 0.86, 1.0, 3.1),
        (23.5, 1.06, 2.0, 0.9),
        (30.0, 0.96, 1.0, 4.2),
        (37.0, 0.80, 2.0, 2.5),
    )

    grids = []
    for f in range(n_frames):
        t_norm = f / n_frames
        t = 2.0 * math.pi * t_norm
        buf = blank_buffer()

        # Render layered continuous periodic flame field.
        for y in range(ROWS):
            h = ROWS - 1 - y  # 0 at bottom, 10 at top
            cool = max(0.0, 1.0 - h / 10.2) ** 1.12
            turb_fade = max(0.0, 1.0 - h / 11.5)
            ember_bed = math.exp(-(h * h) / 1.9)
            for x in range(COLS):
                nx = (x - (COLS - 1) / 2.0) / ((COLS - 2) / 2.0)
                base_profile = max(0.0, 1.0 - (nx ** 2) * 0.70)

                tongue_energy = 0.0
                for cx, amp, freq, ph in tongues:
                    sway = math.sin(t * freq + ph + h * 0.36) * (0.55 + 0.16 * h)
                    dx = (x - (cx + sway)) / 4.3
                    flicker = 0.76 + 0.24 * math.sin(t * (freq + 1) - h * 0.55 + ph)
                    tongue_energy += amp * flicker * math.exp(-(dx * dx))

                turb = (
                    0.16 * math.sin(x * 0.55 - t * 2.0 - h * 0.88)
                    + 0.13 * math.sin(x * 0.92 + t * 3.0 - h * 1.15)
                    + 0.09 * math.cos(x * 0.31 - t * 1.0 - h * 0.62)
                )

                heat = (0.46 * base_profile + 0.58 * min(1.38, tongue_energy)) * cool
                heat += 0.28 * base_profile * ember_bed
                heat += turb * turb_fade

                # Smooth continuous tone mapping across all 16 brightness levels.
                norm = max(0.0, min(1.0, (heat - 0.10) / 1.18))
                buf[y][x] = norm ** 1.08

        # Overlay rising glowing embers/sparks with sub-pixel Gaussian halos.
        for base_x, cycles, phase_u, sway_amp, sway_freq, sway_phase, max_rise, peak in sparks:
            u = (phase_u + t_norm * cycles) % 1.0
            sy = (ROWS - 1.4) - u * max_rise
            sx = base_x + math.sin(2.0 * math.pi * sway_freq * u + sway_phase) * sway_amp
            # Smooth fade-in at birth and fade-out as ember cools near the top.
            life = min(1.0, u / 0.08) * (max(0.0, 1.0 - u) ** 1.25)
            spark_amp = peak * life
            if spark_amp <= 0.02:
                continue
            iy0 = int(round(sy))
            ix0 = int(round(sx))
            for dy in range(-2, 3):
                iy = iy0 + dy
                if not (0 <= iy < ROWS):
                    continue
                for dx in range(-2, 3):
                    ix = ix0 + dx
                    if not (0 <= ix < COLS):
                        continue
                    dist2 = (ix - sx) ** 2 + (iy - sy) ** 2
                    if dist2 >= 2.6:
                        continue
                    glow = spark_amp * math.exp(-dist2 / 0.58)
                    cur = buf[iy][ix]
                    buf[iy][ix] = min(1.0, max(cur, glow) + 0.22 * min(cur, glow))

        grids.append(buffer_to_grid(buf))
    return "fire.gif", grids, duration_ms


def make_plasma() -> tuple[str, list[list[list[int]]], int]:
    """Smooth continuous sinusoidal interference plasma across all 16 levels."""
    n_frames = 128
    duration_ms = 24
    grids = []
    for f in range(n_frames):
        t = 2.0 * math.pi * f / n_frames
        cx = 21.5 + 10.5 * math.sin(t)
        cy = 5.0 + 2.6 * math.cos(t)
        buf = blank_buffer()
        for y in range(ROWS):
            for x in range(COLS):
                v1 = math.sin(x * 0.24 + t)
                v2 = math.sin(y * 0.52 - t * 2.0)
                v3 = math.sin((x * 0.17 + y * 0.38) + t)
                dist = math.hypot(x - cx, (y - cy) * 1.9)
                v4 = math.sin(dist * 0.56 - t * 2.0)
                norm = (v1 + v2 + v3 + v4) / 4.0  # roughly -1..1
                # Stretch slightly and smoothstep so all 16 levels render with silky contours.
                u = max(0.0, min(1.0, (norm + 0.68) / 1.36))
                buf[y][x] = u * u * (3.0 - 2.0 * u)
        grids.append(buffer_to_grid(buf))
    return "plasma.gif", grids, duration_ms


def make_heartbeat() -> tuple[str, list[list[list[int]]], int]:
    """Sub-pixel anti-aliased oscilloscope ECG heartbeat with exponential phosphor decay."""
    n_frames = 128
    duration_ms = 17

    # Continuous P-Q-R-S-T waveform control points (x, y) on the 44x11 display.
    ctrl = (
        (0.0, 6.8),
        (6.0, 6.8),
        (8.5, 4.9),    # P-wave crest
        (11.0, 6.8),
        (12.8, 6.8),
        (14.1, 8.3),   # Q dip
        (15.9, 0.4),   # R peak
        (17.9, 10.1),  # S trough
        (19.6, 7.2),
        (21.5, 6.8),
        (23.5, 6.8),
        (26.6, 4.0),   # T-wave crest
        (29.8, 6.8),
        (43.0, 6.8),
    )

    def ecg_y_at(qx: float) -> float:
        if qx <= ctrl[0][0]:
            return ctrl[0][1]
        if qx >= ctrl[-1][0]:
            return ctrl[-1][1]
        for i in range(len(ctrl) - 1):
            x0, y0 = ctrl[i]
            x1, y1 = ctrl[i + 1]
            if x0 <= qx <= x1:
                u = (qx - x0) / (x1 - x0)
                # Keep sharp QRS spike linear; gently ease P/T waves for organic look.
                if 12.8 <= x0 <= 19.6:
                    return y0 + (y1 - y0) * u
                s = u * u * (3.0 - 2.0 * u)
                return y0 + (y1 - y0) * s
        return 6.8

    # Sample the waveform densely into polyline segments for exact isotropic AA distance.
    samples_per_col = 4
    poly: list[tuple[float, float]] = []
    n_seg = (COLS - 1) * samples_per_col
    for i in range(n_seg + 1):
        px = i / samples_per_col
        poly.append((px, ecg_y_at(px)))

    # Precompute min distance from every pixel (x, y) to nearby waveform segments.
    dist_map = [[99.0] * COLS for _ in range(ROWS)]
    for i in range(len(poly) - 1):
        ax, ay = poly[i]
        bx, by = poly[i + 1]
        dx = bx - ax
        dy = by - ay
        seg_len2 = dx * dx + dy * dy
        x_lo = max(0, int(math.floor(min(ax, bx))) - 2)
        x_hi = min(COLS - 1, int(math.ceil(max(ax, bx))) + 2)
        y_lo = max(0, int(math.floor(min(ay, by))) - 2)
        y_hi = min(ROWS - 1, int(math.ceil(max(ay, by))) + 2)
        for y in range(y_lo, y_hi + 1):
            for x in range(x_lo, x_hi + 1):
                if seg_len2 > 0.0:
                    proj = ((x - ax) * dx + (y - ay) * dy) / seg_len2
                    proj = max(0.0, min(1.0, proj))
                else:
                    proj = 0.0
                cx = ax + proj * dx
                cy = ay + proj * dy
                d = math.hypot(x - cx, y - cy)
                if d < dist_map[y][x]:
                    dist_map[y][x] = d

    grids = []
    for f in range(n_frames):
        head_x = (f / n_frames) * COLS
        head_y = ecg_y_at(min(head_x, float(COLS - 1)))
        buf = blank_buffer()
        for x in range(COLS):
            age = (head_x - x) % COLS
            ahead = (x - head_x) % COLS
            if ahead < 0.85:
                u = 1.0 - ahead / 0.85
                decay = u * u * (3.0 - 2.0 * u)
                bloom = 0.35 * decay
            elif age < 38.0:
                decay = math.exp(-age / 13.5)
                # Smooth fade down to 0 before wrap-around seam.
                if age > 30.0:
                    decay *= max(0.0, (38.0 - age) / 8.0)
                bloom = 0.42 * math.exp(-age / 3.8)
            else:
                continue

            for y in range(ROWS):
                d = dist_map[y][x]
                if d >= 2.8:
                    continue
                core = decay * math.exp(-(d * d) / 0.52)
                halo = bloom * math.exp(-(d * d) / 1.9)
                val = max(core, halo)
                if val > buf[y][x]:
                    buf[y][x] = val

        # Bright glowing CRT beam spot centered on the active leading edge.
        for y in range(max(0, int(head_y) - 2), min(ROWS, int(head_y) + 3)):
            for dx in range(-2, 3):
                ix = int(round(head_x) + dx) % COLS
                wrap_dx = min(abs(ix - head_x), COLS - abs(ix - head_x))
                d2 = wrap_dx * wrap_dx + (y - head_y) ** 2
                if d2 < 4.2:
                    spot = min(1.0, 1.24 * math.exp(-d2 / 0.90))
                    if spot > buf[y][ix]:
                        buf[y][ix] = spot

        grids.append(buffer_to_grid(buf))
    return "heartbeat.gif", grids, duration_ms


def make_comet() -> tuple[str, list[list[list[int]]], int]:
    """Glowing comet on a Lissajous figure-8 orbit with soft twinkling stars."""
    n_frames = 128
    duration_ms = 24

    rng = random.Random(2026)
    # Sparse dim stars with integer harmonic twinkle frequencies for seamless looping.
    stars = []
    for _ in range(18):
        sx = rng.randrange(COLS)
        sy = rng.randrange(ROWS)
        freq = rng.choice((1, 2, 3))
        ph = rng.uniform(0.0, 2.0 * math.pi)
        peak = rng.uniform(0.20, 0.48)
        stars.append((sx, sy, freq, ph, peak))

    def orbit(theta: float) -> tuple[float, float]:
        x = 21.5 + 17.5 * math.sin(theta)
        y = 5.0 + 3.6 * math.sin(2.0 * theta)
        return x, y

    tail_steps = 84
    tail_arc = 1.85  # radians of trail behind the comet head

    grids = []
    for f in range(n_frames):
        theta_head = 2.0 * math.pi * f / n_frames
        buf = blank_buffer()

        # Draw smoothly twinkling background stars across subtle low levels.
        for sx, sy, freq, ph, peak in stars:
            twinkle = 0.5 + 0.5 * math.sin(theta_head * freq + ph)
            val = peak * (twinkle ** 1.6)
            if val > buf[sy][sx]:
                buf[sy][sx] = val

        # Draw soft continuous comet tail from farthest point to glowing nucleus.
        for s in range(tail_steps, -1, -1):
            frac = s / tail_steps  # 1.0 = tail tip, 0.0 = head
            cx, cy = orbit(theta_head - frac * tail_arc)
            strength = (1.0 - frac) ** 1.55
            radius = 0.65 + 1.35 * (1.0 - frac)
            sigma2 = radius * radius * 0.58
            r_ceil = int(math.ceil(radius * 1.9)) + 1
            for y in range(max(0, int(cy) - r_ceil), min(ROWS, int(cy) + r_ceil + 1)):
                for x in range(max(0, int(cx) - r_ceil), min(COLS, int(cx) + r_ceil + 1)):
                    d2 = (x - cx) ** 2 + (y - cy) ** 2
                    val = strength * math.exp(-d2 / sigma2)
                    if val > buf[y][x]:
                        buf[y][x] = val

        # Extra bright tight coma glow around the exact sub-pixel comet head.
        hx, hy = orbit(theta_head)
        for y in range(max(0, int(hy) - 2), min(ROWS, int(hy) + 3)):
            for x in range(max(0, int(hx) - 2), min(COLS, int(hx) + 3)):
                d2 = (x - hx) ** 2 + (y - hy) ** 2
                coma = min(1.0, 1.24 * math.exp(-d2 / 0.90))
                if coma > buf[y][x]:
                    buf[y][x] = coma

        grids.append(buffer_to_grid(buf))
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
