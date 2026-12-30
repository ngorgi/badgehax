#!/usr/bin/env python3
"""Generate ONLY the 4-bit (16-level) lightning storm GIF:
    tools/samples/lightning_4bit.gif

Upgrades the forked lightning animation from tools/samples/pack_a.py to use all
16 brightness levels (0..15) with volumetric storm clouds, sub-pixel
anti-aliased rain, pre-strike cloud rumble, stepped downward leaders, plasma
halos, sheet-lightning bloom, ground-impact glow, secondary restrikes, and
smooth exponential ionized afterglow decay.

Uses 128 frames at 17 ms (~58.8 FPS, 31,248 / 31,744 bytes in G16A flash) and
embeds comment=b"BADGEMAGIC_DELAY_MS=17" so tools/send_gif.py picks up exact
17 ms timing automatically.

Usage:
    python3 tools/samples/generate_lightning_4bit.py
"""

from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image

COLS = 44
ROWS = 11
LEVELS = 16
GRAY_LEVELS = tuple(round(i * 255 / (LEVELS - 1)) for i in range(LEVELS))  # 0, 17, ..., 255
PALETTE = [v for level in GRAY_LEVELS for v in (level, level, level)] + [0] * (256 - LEVELS) * 3
OUT_PATH = Path(__file__).resolve().parent / "lightning_4bit.gif"
N_FRAMES = 128
DURATION_MS = 17


def _set_max(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > buf[y][x]:
        buf[y][x] = val


def _add_clamped(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS:
        nv = buf[y][x] + val
        buf[y][x] = 15.0 if nv > 15.0 else nv


def _add_bilinear(buf: list[list[float]], x: float, y: float, intensity: float) -> None:
    x0 = math.floor(x)
    y0 = math.floor(y)
    fx = x - x0
    fy = y - y0
    for dy in (0, 1):
        wy = (1.0 - fy) if dy == 0 else fy
        py = y0 + dy
        if not (0 <= py < ROWS):
            continue
        for dx in (0, 1):
            wx = (1.0 - fx) if dx == 0 else fx
            px = (x0 + dx) % COLS
            val = intensity * wx * wy
            if val > buf[py][px]:
                buf[py][px] = val


def _build_bolt_path(
    rng: random.Random, start_x: int, start_y: int, end_y: int
) -> tuple[list[tuple[int, int]], list[tuple[int, int]], list[tuple[int, int]]]:
    main_pts: list[tuple[int, int]] = []
    fork1: list[tuple[int, int]] = []
    fork2: list[tuple[int, int]] = []
    x = start_x
    fork1_dir = rng.choice((-1, 1))
    fork1_y = rng.randint(4, 5)
    fork2_y = rng.randint(6, 7)

    for y in range(start_y, end_y + 1):
        main_pts.append((x, y))
        if y == fork1_y:
            fx = x
            for fy in range(y, min(end_y + 1, y + 4)):
                fx += fork1_dir if rng.random() < 0.85 else 0
                fx = max(1, min(COLS - 2, fx))
                fork1.append((fx, fy))
        if y == fork2_y:
            fx = x
            for fy in range(y, min(end_y + 1, y + 3)):
                fx += -fork1_dir
                fx = max(1, min(COLS - 2, fx))
                fork2.append((fx, fy))
        nx = max(2, min(COLS - 3, x + rng.choice((-2, -1, 1, 2))))
        if abs(nx - x) == 2:
            main_pts.append(((x + nx) // 2, y))
        x = nx

    return main_pts, fork1, fork2


def _draw_bolt_with_halo(
    buf: list[list[float]],
    pts: list[tuple[int, int]],
    core: float,
    halo_scale: float,
    taper: bool = False,
) -> None:
    n = len(pts)
    for idx, (bx, by) in enumerate(pts):
        if taper and n > 1:
            frac = idx / (n - 1)
            c = core * (1.0 - 0.50 * frac)
        else:
            c = core
        _set_max(buf, bx, by, c)
        if halo_scale > 0.0:
            h1 = c * 0.68 * halo_scale
            h2 = c * 0.28 * halo_scale
            h3 = c * 0.12 * halo_scale
            for ox, val in ((-1, h1), (1, h1), (-2, h2), (2, h2), (-3, h3), (3, h3)):
                _set_max(buf, bx + ox, by, val)
            if h2 > 0.5:
                _set_max(buf, bx, by - 1, h2)
                _set_max(buf, bx, by + 1, h2)


def make_frames() -> list[Image.Image]:
    rng = random.Random(909)
    orig_frames = 36.0  # strike-age units over the loop

    # Three dramatic forked strikes well spaced across the 2.18 s loop and 44-col sky
    strikes = [
        (0.06, *_build_bolt_path(rng, 10, 2, 10)),
        (0.40, *_build_bolt_path(rng, 26, 2, 10)),
        (0.74, *_build_bolt_path(rng, 36, 2, 10)),
    ]

    # Seamless sub-pixel diagonal rain streaks strictly behind lightning bolts
    rain_rng = random.Random(910)
    raindrops = [
        (
            rain_rng.uniform(0.0, float(COLS)),
            rain_rng.random(),
            rain_rng.choice((2, 3)),  # integer wraps/loop for seamless loop
            rain_rng.uniform(1.6, 3.2),
        )
        for _ in range(20)
    ]

    frames: list[Image.Image] = []
    for f in range(N_FRAMES):
        t = f / N_FRAMES
        th = 2.0 * math.pi * t
        buf = [[0.0] * COLS for _ in range(ROWS)]

        # Volumetric drifting storm cloud deck (rows 0..3, levels 1..5)
        for x in range(COLS):
            xn = 2.0 * math.pi * x / COLS
            puff1 = 0.5 + 0.5 * math.sin(xn * 2.0 - th)
            puff2 = 0.5 + 0.5 * math.sin(xn * 3.0 + 2.0 * th + 0.9)
            puff3 = 0.5 + 0.5 * math.sin(xn * 5.0 - 3.0 * th + 2.1)
            density = 0.50 * puff1 + 0.32 * puff2 + 0.18 * puff3

            # Row 0: dense upper cloud deck (2..5)
            buf[0][x] = 1.6 + 3.4 * density
            # Row 1: mid thunderhead (1..4.5)
            if density > 0.12:
                buf[1][x] = max(0.0, (density - 0.12) / 0.88 * 4.5)
            # Row 2: billowing underside (0..2.8)
            if density > 0.42:
                buf[2][x] = max(0.0, (density - 0.42) / 0.58 * 2.8)
            # Row 3: wispy fringes (0..1.4)
            if density > 0.68:
                buf[3][x] = max(0.0, (density - 0.68) / 0.32 * 1.4)

        # Sub-pixel anti-aliased diagonal drizzle (levels 1..3)
        for x0, phase, wraps, bright in raindrops:
            u = (phase + t * wraps) % 1.0
            ry = 2.0 + u * 9.5
            rx = (x0 - u * 5.0) % COLS
            _add_bilinear(buf, rx, ry, bright)
            # Soft faint rain tail behind drop
            _add_bilinear(buf, (rx + 0.42) % COLS, ry - 0.8, bright * 0.48)

        # Forked lightning strikes with rumble, leader, restrike, bloom & afterglow
        for t0, main_pts, fork1, fork2 in strikes:
            # Signed wrapped age in units of orig_frames (allows pre-strike rumble < 0)
            dt = (t - t0 + 0.5) % 1.0 - 0.5
            age = dt * orig_frames
            sx = main_pts[0][0]
            gx = main_pts[-1][0]

            # Pre-strike internal cloud rumble glow inside thunderhead (-2.2 <= age < 0)
            if -2.2 <= age < 0.0:
                p = 1.0 - abs(age) / 2.2
                pulse = p * p * (0.65 + 0.35 * math.sin(age * 9.0))
                for ox in range(-6, 7):
                    for oy in (0, 1, 2):
                        d = math.hypot(ox * 0.72, (oy - 0.8) * 1.2)
                        if d < 5.0:
                            glow = 4.2 * pulse * math.exp(-(d * d) / 4.8)
                            _add_clamped(buf, sx + ox, oy, glow)
                continue

            if not (0.0 <= age <= 10.5):
                continue

            # Envelope for sheet-lightning bloom, bolt core, forks, and plasma halo
            bloom = 0.0
            core = 0.0
            halo = 0.0
            fork_core = 0.0
            ground_glow = 0.0

            if age < 0.85:
                # Rapidly stepping downward leader extending to ground
                frac = age / 0.85
                reach = max(1, int(round(1 + frac * (len(main_pts) - 1))))
                leader_core = 9.0 + 4.5 * frac
                _draw_bolt_with_halo(buf, main_pts[:reach], leader_core, 0.55)
                head_x, head_y = main_pts[reach - 1]
                _set_max(buf, head_x, head_y, min(15.0, leader_core + 2.0))
                bloom = 0.45 * frac
            elif age < 1.9:
                # Primary blinding main strike
                core = 15.0
                halo = 1.0
                fork_core = 14.0
                bloom = 1.0
                ground_glow = 1.0
            elif age < 2.7:
                # Brief dim flicker between primary strike and restrike
                dip = (age - 1.9) / 0.8
                core = 9.0 - 2.5 * dip
                halo = 0.55
                fork_core = 6.5 - 2.0 * dip
                bloom = 0.35 - 0.10 * dip
                ground_glow = 0.45
            elif age < 3.65:
                # Secondary restrike
                core = 15.0
                halo = 0.92
                fork_core = 12.0
                bloom = 0.88
                ground_glow = 0.85
            else:
                # Smooth exponential ionized afterglow decay (15 -> 1 -> 0)
                decay_t = age - 3.65
                env = math.exp(-decay_t / 2.25)
                core = 14.0 * env
                halo = 0.78 * math.exp(-decay_t / 1.45)
                fork_core = 10.0 * math.exp(-decay_t / 1.65)
                bloom = 0.72 * math.exp(-decay_t / 1.85)
                ground_glow = 0.75 * math.exp(-decay_t / 1.5)

            # Radial sheet-lightning bloom inside the cloud deck above the strike
            if bloom > 0.03:
                for ox in range(-9, 10):
                    for oy in (0, 1, 2, 3):
                        d = math.hypot(ox * 0.60, oy * 1.15)
                        if d < 6.0:
                            cloud_flash = 14.0 * bloom * math.exp(-(d * d) / 6.5)
                            _set_max(buf, sx + ox, oy, cloud_flash)

            # Main bolt + forks (only after leader completes)
            if age >= 0.85:
                if core > 0.4:
                    _draw_bolt_with_halo(buf, main_pts, core, halo)
                if fork_core > 0.4:
                    _draw_bolt_with_halo(buf, fork1, fork_core, halo * 0.72, taper=True)
                    _draw_bolt_with_halo(buf, fork2, fork_core * 0.92, halo * 0.65, taper=True)

            # Soft ground-impact glow spreading along row 10 (and faintly row 9)
            if ground_glow > 0.04:
                for ox in range(-5, 6):
                    g10 = 11.5 * ground_glow * math.exp(-(ox * ox) / 4.2)
                    g9 = 5.5 * ground_glow * math.exp(-(ox * ox) / 3.2)
                    _set_max(buf, gx + ox, 10, g10)
                    _set_max(buf, gx + ox, 9, g9)

        # Quantize smoothly to 0..15
        img = Image.new("P", (COLS, ROWS))
        img.putpalette(PALETTE)
        data = [max(0, min(15, round(buf[y][x]))) for y in range(ROWS) for x in range(COLS)]
        img.putdata(data)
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
