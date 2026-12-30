"""Procedural 44x11 LED badge animation generators (pack B).

Pure Python stdlib module exporting:
  - COLS = 44, ROWS = 11
  - blank_grid() -> list[list[int]]
  - GENERATORS: tuple of 10 no-arg functions returning (filename, grids, duration_ms)

All animations use true 4-bit (16-level, 0..15) continuous float shading with
smooth gradients, sub-pixel anti-aliasing, soft halos/trails, phosphor decay,
and ambient lighting. Every generator fits G16A's 130-frame / 31,744-byte
Data-Flash limit and loops seamlessly.
"""

from __future__ import annotations

import math
import random

COLS = 44
ROWS = 11
LEVELS = 64
MAX_LEVEL = 63
FPS_DURATION_MS = 17


def blank_grid() -> list[list[int]]:
    """Return an 11x44 grid initialized to 0."""
    return [[0] * COLS for _ in range(ROWS)]


def _blank_fbuf() -> list[list[float]]:
    """Return an 11x44 float buffer initialized to 0.0."""
    return [[0.0] * COLS for _ in range(ROWS)]


def _clamp01(v: float) -> float:
    if v <= 0.0:
        return 0.0
    if v >= 1.0:
        return 1.0
    return v


def _smoothstep(t: float) -> float:
    t = _clamp01(t)
    return t * t * (3.0 - 2.0 * t)


def _fset_max(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > buf[y][x]:
        buf[y][x] = 1.0 if val > 1.0 else val


def _fadd_clamped(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > 0.0:
        nv = buf[y][x] + val
        buf[y][x] = 1.0 if nv > 1.0 else nv


def _float_to_level(v: float, gamma: float = 1.0, floor: float = 0.0) -> int:
    """Continuously map float [0.0, 1.0] to integer brightness level 0..15."""
    if v <= floor:
        return 0
    if floor > 0.0:
        v = (v - floor) / (1.0 - floor)
    if v >= 1.0:
        return MAX_LEVEL
    if gamma != 1.0:
        v = v**gamma
    lvl = int(round(v * MAX_LEVEL))
    if lvl < 0:
        return 0
    if lvl > MAX_LEVEL:
        return MAX_LEVEL
    return lvl


def _quantize_buf(
    buf: list[list[float]],
    gamma: float = 1.0,
    floor: float = 0.0,
) -> list[list[int]]:
    """Continuously quantize an 11x44 float buffer into 0..15 integer levels."""
    g = blank_grid()
    inv_span = 1.0 / (1.0 - floor) if floor > 0.0 else 1.0
    for y in range(ROWS):
        row = buf[y]
        grow = g[y]
        for x in range(COLS):
            v = row[x]
            if v <= floor:
                continue
            if floor > 0.0:
                v = (v - floor) * inv_span
            if v >= 1.0:
                grow[x] = MAX_LEVEL
                continue
            if gamma != 1.0:
                v = v**gamma
            lvl = int(round(v * MAX_LEVEL))
            if lvl > MAX_LEVEL:
                grow[x] = MAX_LEVEL
            elif lvl > 0:
                grow[x] = lvl
    return g


def _splat_max(
    buf: list[list[float]],
    fx: float,
    fy: float,
    peak: float,
    radius: float = 1.25,
    power: float = 1.4,
    wrap_x: bool = False,
    wrap_y: bool = False,
) -> None:
    """Sub-pixel radial max-splat with smooth continuous falloff."""
    if peak <= 0.0 or radius <= 0.0:
        return
    r_int = int(math.ceil(radius))
    cx = int(round(fx))
    cy = int(round(fy))
    inv_r = 1.0 / radius
    for dy in range(-r_int, r_int + 1):
        py = cy + dy
        if wrap_y:
            py %= ROWS
            ddy = (py - fy + ROWS * 0.5) % ROWS - ROWS * 0.5
        elif 0 <= py < ROWS:
            ddy = py - fy
        else:
            continue
        if abs(ddy) > radius:
            continue
        for dx in range(-r_int, r_int + 1):
            px = cx + dx
            if wrap_x:
                px %= COLS
                ddx = (px - fx + COLS * 0.5) % COLS - COLS * 0.5
            elif 0 <= px < COLS:
                ddx = px - fx
            else:
                continue
            d2 = ddx * ddx + ddy * ddy
            if d2 < radius * radius:
                w = 1.0 - math.sqrt(d2) * inv_r
                val = peak * (w**power)
                if val > buf[py][px]:
                    buf[py][px] = 1.0 if val > 1.0 else val


def _splat_add(
    buf: list[list[float]],
    fx: float,
    fy: float,
    peak: float,
    radius: float = 1.5,
    power: float = 1.8,
    wrap_x: bool = False,
    wrap_y: bool = False,
) -> None:
    """Sub-pixel radial additive bloom splat clamped to 1.0."""
    if peak <= 0.0 or radius <= 0.0:
        return
    r_int = int(math.ceil(radius))
    cx = int(round(fx))
    cy = int(round(fy))
    inv_r = 1.0 / radius
    for dy in range(-r_int, r_int + 1):
        py = cy + dy
        if wrap_y:
            py %= ROWS
            ddy = (py - fy + ROWS * 0.5) % ROWS - ROWS * 0.5
        elif 0 <= py < ROWS:
            ddy = py - fy
        else:
            continue
        if abs(ddy) > radius:
            continue
        for dx in range(-r_int, r_int + 1):
            px = cx + dx
            if wrap_x:
                px %= COLS
                ddx = (px - fx + COLS * 0.5) % COLS - COLS * 0.5
            elif 0 <= px < COLS:
                ddx = px - fx
            else:
                continue
            d2 = ddx * ddx + ddy * ddy
            if d2 < radius * radius:
                w = 1.0 - math.sqrt(d2) * inv_r
                val = peak * (w**power)
                nv = buf[py][px] + val
                buf[py][px] = 1.0 if nv > 1.0 else nv


# ---------------------------------------------------------------------------
# 1. Fireworks
# ---------------------------------------------------------------------------


def make_fireworks() -> tuple[str, list[list[list[int]]], int]:
    """Rockets launching from the bottom and bursting into glowing sparks & smoke."""
    rng = random.Random(20260101)
    n_frames = 128
    duration_ms = 24  # ~3.07 s multi-burst choreography
    orig_frames = 64.0
    time_scale = orig_frames / n_frames

    # Six staggered bursts spanning the 44x11 display
    specs = [
        (0.0, 7.5, 3.0, 9.0, 18, 0.48),
        (10.67, 35.5, 3.1, 9.0, 18, 0.47),
        (21.33, 21.5, 2.5, 10.0, 22, 0.54),
        (32.0, 13.0, 3.4, 8.0, 17, 0.45),
        (42.67, 30.5, 2.7, 9.0, 20, 0.50),
        (53.33, 21.5, 3.2, 8.0, 18, 0.46),
    ]

    rockets = []
    for t0, bx, by, rise_len, n_sparks, speed_base in specs:
        sparks = []
        for i in range(n_sparks):
            ang = (2.0 * math.pi * i / n_sparks) + rng.uniform(-0.14, 0.14)
            spd = speed_base * rng.uniform(0.76, 1.22)
            life = rng.uniform(18.0, 26.0)
            twinkle_phase = rng.uniform(0.0, 2.0 * math.pi)
            vx = math.cos(ang) * spd * 1.65
            vy = math.sin(ang) * spd * 0.85
            sparks.append((vx, vy, life, twinkle_phase))
        rockets.append((t0, bx, by, rise_len, sparks))

    gravity = 0.022
    drag = 0.90
    inv_one_minus_drag = 1.0 / (1.0 - drag)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_fbuf()
        t_cur = f * time_scale

        for t0, bx, by, rise_len, sparks in rockets:
            age = (t_cur - t0) % orig_frames

            # Rising rocket phase with sub-pixel deceleration, soft halo & ember ribbon
            if age < rise_len:
                u = age / rise_len
                ease = 1.0 - (1.0 - u) * (1.0 - u)
                ry = (ROWS - 0.3) + (by - (ROWS - 0.3)) * ease
                rx = bx + 0.45 * math.sin(u * math.pi * 2.0)

                # Soft atmospheric launch plume glow
                _splat_add(buf, rx, ry, 0.22 * (1.0 - 0.4 * u), radius=2.3, power=2.0)
                # Crisp bright rocket head
                _splat_max(buf, rx, ry, 1.0, radius=1.15, power=1.35)

                # Continuous fading ember ribbon behind rising rocket
                for k in range(1, 16):
                    uk = u - k * 0.032
                    if uk < 0.0:
                        break
                    ek = 1.0 - (1.0 - uk) * (1.0 - uk)
                    ty = (ROWS - 0.3) + (by - (ROWS - 0.3)) * ek
                    tx = bx + 0.45 * math.sin(uk * math.pi * 2.0)
                    strength = 0.82 * ((1.0 - k / 16.0) ** 1.55)
                    _splat_max(buf, tx, ty, strength, radius=0.95, power=1.5)
                continue

            # Burst phase
            dt = age - rise_len
            if dt > 30.0:
                continue

            # Expanding hot flash bloom with smooth radial Gaussian-like decay
            if dt < 4.5:
                flash_u = dt / 4.5
                flash_rad = 1.6 + 3.6 * flash_u
                flash_peak = (1.0 - flash_u) ** 1.35
                _splat_add(buf, bx, by, flash_peak * 0.95, radius=flash_rad, power=1.7)
                if dt < 1.6:
                    _splat_max(buf, bx, by, 1.0, radius=1.35 * (1.0 - dt / 2.2), power=1.2)
            # Lingering faint volumetric smoke glow drifting gently upward
            if 1.0 <= dt < 14.0:
                smoke_u = (dt - 1.0) / 13.0
                smoke_val = 0.16 * math.sin(math.pi * smoke_u)
                _splat_add(buf, bx, by - smoke_u * 1.1, smoke_val, radius=4.2 + 2.5 * smoke_u, power=1.9)

            for vx, vy, life, tw in sparks:
                if dt > life:
                    continue
                s = (1.0 - drag**dt) * inv_one_minus_drag
                sx = bx + vx * s
                sy = by + vy * s + 0.5 * gravity * dt * dt

                frac = dt / life
                # Continuous cooling curve: white-hot core -> warm ember -> dying ash
                if frac < 0.28:
                    base_val = 1.0 - 0.14 * (frac / 0.28)
                else:
                    fade_u = (frac - 0.28) / 0.72
                    base_val = 0.86 * ((1.0 - fade_u) ** 1.45)

                # Smooth late crackle/twinkle
                if 0.30 <= frac < 0.92:
                    tw_wave = max(0.0, math.sin(dt * 2.5 + tw))
                    base_val += 0.24 * (tw_wave**3)

                peak = _clamp01(base_val)
                # Tiny soft glow halo + bright core
                _splat_add(buf, sx, sy, peak * 0.20, radius=1.55, power=2.0)
                _splat_max(buf, sx, sy, peak, radius=1.12, power=1.3)

                # Dense continuous fading ember tail behind each spark
                for step_back, trail_mul in (
                    (0.35, 0.84),
                    (0.75, 0.68),
                    (1.20, 0.54),
                    (1.75, 0.40),
                    (2.40, 0.27),
                    (3.15, 0.16),
                ):
                    bt = dt - step_back
                    if bt >= 0.0:
                        sb = (1.0 - drag**bt) * inv_one_minus_drag
                        tx = bx + vx * sb
                        ty = by + vy * sb + 0.5 * gravity * bt * bt
                        tval = peak * trail_mul
                        if tval > 0.04:
                            _splat_max(buf, tx, ty, tval, radius=0.92, power=1.5)

        grids.append(_quantize_buf(buf, gamma=0.95, floor=0.02))

    return ("fireworks.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 2. Knight Rider Scanner
# ---------------------------------------------------------------------------


def make_knight_rider() -> tuple[str, list[list[list[int]]], int]:
    """Smooth KITT/Cylon scanner sweeping back and forth with a lush 16-level tail."""
    n_frames = 128
    duration_ms = FPS_DURATION_MS
    cx = (COLS - 1) / 2.0
    amp = 19.2
    tail_span = 0.20

    def head_pos(u: float) -> float:
        phase = 2.0 * math.pi * (u % 1.0)
        s = (2.0 / math.pi) * math.asin(0.97 * (-math.cos(phase)))
        return cx + amp * (s / ((2.0 / math.pi) * math.asin(0.97)))

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        u = f / float(n_frames)
        phase = 2.0 * math.pi * u
        hx = head_pos(u)
        buf = _blank_fbuf()

        # Subtle bezel/housing sheen along top & bottom rows reacting to beam position
        for x in range(COLS):
            d_beam = abs(x - hx)
            if d_beam < 9.5:
                sheen = 0.18 * ((1.0 - d_beam / 9.5) ** 2.1)
                _fset_max(buf, x, 0, sheen)
                _fset_max(buf, x, ROWS - 1, sheen)

        # Recessed housing end-caps catching the approaching beam
        left_glow = _clamp01((12.0 - hx) / 12.0) ** 1.4
        right_glow = _clamp01((hx - (COLS - 1 - 12.0)) / 12.0) ** 1.4
        cap_pulse = 0.04 * math.sin(phase * 4.0 + 0.9)
        for ey in (3, 4, 5, 6, 7):
            base = 0.09 if ey in (3, 7) else (0.16 if ey in (4, 6) else 0.11)
            l_val = base + 0.42 * left_glow + cap_pulse
            r_val = base + 0.42 * right_glow - cap_pulse
            _fset_max(buf, 0, ey, l_val)
            _fset_max(buf, COLS - 1, ey, r_val)

        # Continuous multi-sample phosphor comet tail with exponential decay
        samples = 64
        for k in range(samples, -1, -1):
            frac = k / float(samples)
            tx = head_pos(u - frac * tail_span)
            decay = (1.0 - frac) ** 1.75
            x_lo = max(0, int(math.floor(tx - 2.1)))
            x_hi = min(COLS - 1, int(math.ceil(tx + 2.1)))
            for x in range(x_lo, x_hi + 1):
                dx = abs(x - tx)
                if dx > 2.05:
                    continue
                wx = (1.0 - dx / 2.05) ** 1.25
                half_h = 2.05 + 1.85 * decay
                for y in range(1, ROWS - 1):
                    dy = abs(y - 5.0)
                    if dy > half_h:
                        continue
                    wy = (1.0 - dy / half_h) ** 0.85
                    val = 0.86 * decay * wx * wy
                    if val > buf[y][x]:
                        buf[y][x] = val

        # Bright sub-pixel scanner lens head with smooth radial glow halo
        core_breath = 0.96 + 0.08 * math.sin(phase * 6.0 + 0.7)
        x_lo = max(0, int(math.floor(hx - 4.5)))
        x_hi = min(COLS - 1, int(math.ceil(hx + 4.5)))
        for x in range(x_lo, x_hi + 1):
            dx = abs(x - hx)
            for y in range(1, ROWS - 1):
                dy = abs(y - 5.0)
                r_core = math.sqrt((dx / 2.35) ** 2 + (dy / 2.05) ** 2)
                if r_core < 1.65:
                    w = 1.0 - r_core / 1.65
                    core_val = min(1.0, core_breath * (w**0.92) * 1.18)
                    if core_val > buf[y][x]:
                        buf[y][x] = core_val
                # Soft wide ambient reflection inside scanner slot
                if dx < 4.4 and dy < 4.2:
                    halo = 0.34 * ((1.0 - dx / 4.4) ** 1.7) * ((1.0 - dy / 4.2) ** 1.4)
                    if halo > buf[y][x]:
                        buf[y][x] = halo

        grids.append(_quantize_buf(buf, gamma=0.92, floor=0.015))

    return ("knight_rider.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 3. Perspective Tunnel
# ---------------------------------------------------------------------------


def make_tunnel() -> tuple[str, list[list[list[int]]], int]:
    """Demoscene pulsing 3D perspective tunnel zooming into (21.5, 5.0)."""
    n_frames = 128
    duration_ms = FPS_DURATION_MS
    cx, cy = 21.5, 5.0

    geom = []
    for y in range(ROWS):
        dy = (y - cy) * 1.38
        row_g = []
        for x in range(COLS):
            dx = (x - cx) * 0.62
            r_euc = math.sqrt(dx * dx + dy * dy)
            r_box = max(abs(dx) * 0.85, abs(dy))
            r_base = 0.68 * r_euc + 0.32 * r_box
            ang = math.atan2(dy, dx)
            row_g.append((r_base, ang))
        geom.append(row_g)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        u = f / float(n_frames)
        phase = 2.0 * math.pi * u
        # Exactly 2 ring periods per 2.176 s loop (~1.09 s/ring, silky 58.8 FPS)
        zoom = 2.0 * u
        pulse = 1.0 + 0.14 * math.sin(phase)
        rib_twist = phase
        center_spark = 0.5 + 0.5 * math.sin(phase * 2.0)
        g = blank_grid()

        for y in range(ROWS):
            row_g = geom[y]
            grow = g[y]
            for x in range(COLS):
                r_base, ang = row_g[x]
                r = r_base / pulse

                if r < 1.15:
                    # Deep dark vanishing point with soft breathing pinprick
                    if r < 0.85:
                        pin = (1.0 - r / 0.85) ** 1.6 * (0.04 + 0.24 * center_spark)
                        grow[x] = _float_to_level(pin, floor=0.03)
                    else:
                        grow[x] = 0
                    continue

                z_static = 9.0 / (r + 1.0)
                z = z_static - zoom
                ring_wave = 0.5 + 0.5 * math.cos(2.0 * math.pi * z)
                rib_wave = 0.5 + 0.5 * math.cos(6.0 * ang + z_static * 1.45 - rib_twist)

                # Smooth depth fog: faint deep core -> lush mid -> luminous edge
                dist_norm = _clamp01((r - 1.15) / 9.2)
                depth_gain = 0.20 + 0.86 * (dist_norm**0.90)

                ring_profile = ring_wave**1.45
                rib_profile = (rib_wave**3.6) * (0.38 + 0.42 * dist_norm)
                # Subtle floor sheen between rings for true 16-level depth
                trough = 0.10 * (1.0 - ring_wave) * dist_norm
                intensity = (max(ring_profile, rib_profile) + trough) * depth_gain

                grow[x] = _float_to_level(intensity, gamma=0.95, floor=0.02)

        grids.append(g)

    return ("tunnel.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 4. Game of Life (exact periodic torus showcase with continuous phosphor decay)
# ---------------------------------------------------------------------------


def make_game_of_life() -> tuple[str, list[list[list[int]]], int]:
    """Toroidal Conway's Game of Life: 30 states x 4 smooth phosphor sub-frames."""
    n_states = 30  # lcm(pentadecathlon=15, beacon=2, blinker=2) = 30 exact!
    sub_frames = 4
    duration_ms = 25  # 100 ms/gen (matches classic readable pace)

    def step_torus(alive: set[tuple[int, int]]) -> set[tuple[int, int]]:
        counts: dict[tuple[int, int], int] = {}
        for x, y in alive:
            for dy in (-1, 0, 1):
                ny = (y + dy) % ROWS
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nx = (x + dx) % COLS
                    key = (nx, ny)
                    counts[key] = counts.get(key, 0) + 1
        nxt: set[tuple[int, int]] = set()
        for cell, cnt in counts.items():
            if cnt == 3 or (cnt == 2 and cell in alive):
                nxt.add(cell)
        return nxt

    penta_h = [
        (0, 1), (1, 1), (2, 0), (2, 2), (3, 1), (4, 1),
        (5, 1), (6, 1), (7, 0), (7, 2), (8, 1), (9, 1),
    ]
    beacon = [(0, 0), (1, 0), (0, 1), (3, 2), (2, 3), (3, 3)]
    blinker_h = [(0, 0), (1, 0), (2, 0)]

    seed: set[tuple[int, int]] = {(3 + dx, 4 + dy) for dx, dy in penta_h}
    penta2 = {(21 + dx, 4 + dy) for dx, dy in penta_h}
    for _ in range(5):
        penta2 = step_torus(penta2)
    seed |= penta2

    for dx, dy in beacon:
        seed.add((36 + dx, 1 + dy))
    for dx, dy in blinker_h:
        seed.add((36 + dx, 8 + dy))

    states: list[set[tuple[int, int]]] = []
    cur = seed
    for _ in range(n_states):
        states.append(cur)
        cur = step_torus(cur)
    assert cur == states[0], "Game of Life configuration must loop in 30 states"

    # Continuous multi-generation phosphor decay curve across 4 sub-frames/gen
    birth_ramp = (0.40, 0.60, 0.86, 0.95)
    death_ramps = (
        (0.93, 0.80, 0.67, 0.53),  # died 1 gen ago (smooth 14 -> 12 -> 10 -> 8)
        (0.45, 0.36, 0.28, 0.21),  # died 2 gens ago (smooth 7 -> 5 -> 4 -> 3)
        (0.15, 0.11, 0.08, 0.05),  # died 3 gens ago (smooth 2 -> 2 -> 1 -> 1)
        (0.04, 0.025, 0.016, 0.00),  # died 4 gens ago
    )

    grids: list[list[list[int]]] = []
    for s in range(n_states):
        s_now = states[s]
        prev = [states[(s - k) % n_states] for k in range(1, 5)]

        births = s_now - prev[0]
        survivors = s_now & prev[0]

        seen = set(s_now)
        died_layers: list[set[tuple[int, int]]] = []
        for pset in prev:
            layer = pset - seen
            died_layers.append(layer)
            seen |= pset

        for sub in range(sub_frames):
            buf = _blank_fbuf()

            # Soft ambient phosphor bleed from living cells onto immediate neighbors
            for x, y in survivors:
                for dy in (-1, 0, 1):
                    ny = (y + dy) % ROWS
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx = (x + dx) % COLS
                        bleed = 0.09 if (dx == 0 or dy == 0) else 0.04
                        _fadd_clamped(buf, nx, ny, bleed)

            b_val = birth_ramp[sub]
            for x, y in births:
                for dy in (-1, 0, 1):
                    ny = (y + dy) % ROWS
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx = (x + dx) % COLS
                        bleed = (0.08 if (dx == 0 or dy == 0) else 0.03) * b_val
                        _fadd_clamped(buf, nx, ny, bleed)

            # Multi-generation phosphor afterglow trails (oldest to newest)
            for gen_idx in range(len(death_ramps) - 1, -1, -1):
                d_val = death_ramps[gen_idx][sub]
                if d_val > 0.0:
                    for x, y in died_layers[gen_idx]:
                        _fset_max(buf, x, y, d_val)

            # Rising births and luminous surviving cores
            for x, y in births:
                _fset_max(buf, x, y, b_val)
            for x, y in survivors:
                buf[y][x] = 1.0

            grids.append(_quantize_buf(buf, gamma=1.0, floor=0.015))

    return ("game_of_life.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 5. Parallax Snowfall
# ---------------------------------------------------------------------------


def make_snowfall() -> tuple[str, list[list[list[int]]], int]:
    """Multi-layer parallax winter snowfall with soft halos, gusts, and snowdrifts."""
    rng = random.Random(20260505)
    n_frames = 128
    duration_ms = 26  # ~3.33 s calm winter pace

    # Four depth layers: (count, peak, vertical_wraps, wind_amp, drift_wraps, radius)
    layers_spec = [
        (16, 0.24, 1, 1.0, 0, 0.85),  # very distant mist flakes
        (14, 0.45, 1, 1.8, 0, 0.94),  # far flakes
        (12, 0.72, 2, 3.0, 0, 1.05),  # mid flakes
        (9, 1.00, 3, 4.5, 1, 1.28),   # bright foreground flakes with soft halo
    ]
    flakes = []
    for count, peak, vwraps, wamp, dwraps, radius in layers_spec:
        for _ in range(count):
            x0 = rng.uniform(0.0, COLS)
            y0 = rng.uniform(0.0, ROWS)
            ph = rng.uniform(0.0, 2.0 * math.pi)
            sway = rng.uniform(0.35, 0.95)
            flakes.append((x0, y0, peak, vwraps, wamp, dwraps, ph, sway, radius))

    drift_h = [
        1.55
        + 0.58 * math.sin(2.0 * math.pi * x / COLS + 0.6)
        + 0.32 * math.cos(4.0 * math.pi * x / COLS - 0.5)
        for x in range(COLS)
    ]
    twinkles = [(rng.randrange(COLS), rng.uniform(0.0, 2.0 * math.pi)) for _ in range(14)]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        u = f / float(n_frames)
        phase = 2.0 * math.pi * u
        gust = math.sin(phase) + 0.45 * math.sin(2.0 * phase + 0.8)
        buf = _blank_fbuf()

        # Soft moonlight ambient glow sweeping subtly along upper-left horizon
        moon_x = 10.0 + 2.5 * math.sin(phase)
        for y in range(4):
            for x in range(22):
                d = math.sqrt(((x - moon_x) / 9.5) ** 2 + ((y - 0.5) / 4.2) ** 2)
                if d < 1.0:
                    val = 0.14 * ((1.0 - d) ** 2.0)
                    if val > buf[y][x]:
                        buf[y][x] = val

        # Smooth shaded anti-aliased snowdrifts along the bottom
        for x in range(COLS):
            crest_y = ROWS - drift_h[x]
            y_start = max(0, int(math.floor(crest_y - 1.1)))
            for y in range(y_start, ROWS):
                below = y - crest_y
                if below >= 0.9:
                    val = 0.20 + 0.08 * math.sin(2.0 * math.pi * x / COLS)
                elif below >= 0.0:
                    # Bright sunlit rim just under crest fading into interior shade
                    rim = 1.0 - below / 0.9
                    val = 0.24 + 0.44 * (rim**1.3)
                elif below >= -0.95:
                    # Soft anti-aliased upper drift edge
                    cov = 1.0 - (-below) / 0.95
                    val = 0.68 * (cov**1.25)
                else:
                    val = 0.0
                if val > buf[y][x]:
                    buf[y][x] = val

        # Smooth pulsing diamond sparkles along snowdrift crests
        for tx, tp in twinkles:
            top_y = max(0, min(ROWS - 1, int(round(ROWS - drift_h[tx]))))
            tw = math.sin(phase * 2.0 + tp)
            if tw > 0.25:
                spark_val = 0.45 + 0.55 * ((tw - 0.25) / 0.75) ** 1.4
                _splat_max(buf, float(tx), float(top_y), spark_val, radius=1.05, power=1.5)

        # Snowflakes back-to-front with sub-pixel AA and soft motion wakes
        for x0, y0, peak, vwraps, wamp, dwraps, ph, sway, radius in flakes:
            x = (x0 + dwraps * COLS * u + wamp * gust + sway * math.sin(phase * 2.0 + ph)) % COLS
            y = (y0 + vwraps * ROWS * u) % ROWS
            if peak > 0.9:
                # Foreground halo & delicate wind-swept wake
                _splat_add(buf, x, y, 0.20, radius=1.85, power=2.0, wrap_x=True, wrap_y=True)
                for k, mul in ((0.65, 0.48), (1.30, 0.26), (1.95, 0.13)):
                    _splat_max(
                        buf,
                        (x - k * (0.7 + 0.25 * gust)) % COLS,
                        (y - k * 0.42) % ROWS,
                        peak * mul,
                        radius=0.88,
                        power=1.6,
                        wrap_x=True,
                        wrap_y=True,
                    )
            _splat_max(buf, x, y, peak, radius=radius, power=1.4, wrap_x=True, wrap_y=True)

        grids.append(_quantize_buf(buf, gamma=0.95, floor=0.02))

    return ("snowfall.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 6. Intertwined Sine Ribbons
# ---------------------------------------------------------------------------


def make_sine_ribbons() -> tuple[str, list[list[list[int]]], int]:
    """Three intertwined phase-shifted sine ribbons with continuous z-depth shading."""
    n_frames = 128
    duration_ms = FPS_DURATION_MS

    # (phase_offset, time_cycles, spatial_cycles, amplitude, z_phase)
    ribbon_defs = [
        (0.0, 2, 2.0, 3.65, 0.0),
        (2.0 * math.pi / 3.0, 1, 2.5, 3.45, 2.0 * math.pi / 3.0),
        (4.0 * math.pi / 3.0, -1, 1.8, 3.25, 4.0 * math.pi / 3.0),
    ]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        u = f / float(n_frames)
        t_ang = 2.0 * math.pi * u
        g = blank_grid()

        for x in range(COLS):
            xn = x / float(COLS - 1)
            col_ribbons = []
            for p0, t_cyc, s_cyc, amp, z0 in ribbon_defs:
                arg = 2.0 * math.pi * s_cyc * xn + t_cyc * t_ang + p0
                ry = 5.0 + amp * math.sin(arg)
                rz = math.cos(2.0 * math.pi * xn + t_ang + z0)  # -1 (back) .. +1 (front)
                col_ribbons.append((rz, ry))

            col_ribbons.sort(key=lambda item: item[0])
            shimmer = 0.88 + 0.12 * math.sin(2.0 * math.pi * xn * 2.0 - t_ang * 2.0)

            for y in range(ROWS):
                best = 0.0
                accum = 0.0
                overlap = 0.0
                for rank, (rz, ry) in enumerate(col_ribbons):
                    d = abs(y - ry)
                    if d < 2.25:
                        # Continuous depth factor mapped from back (~0.28) to front (~0.98)
                        depth_t = 0.5 + 0.5 * rz
                        peak = (0.28 + 0.66 * (depth_t**0.95)) * (shimmer if rank == 2 else 1.0)
                        w = 1.0 - d / 2.25
                        # Crisp luminous core with soft wide silk aura
                        profile = (w**1.35) * (0.72 + 0.28 * (1.0 - min(1.0, d / 1.1)))
                        val = peak * profile
                        if val > best:
                            best = val
                        accum += val * 0.34
                        if d < 1.15:
                            overlap += 1.0 - d / 1.15

                total = best + accum * 0.38
                if overlap > 0.60:
                    total = max(total, 0.55 + 0.45 * _clamp01((overlap - 0.60) / 0.80))

                g[y][x] = _float_to_level(total, gamma=0.95, floor=0.025)

        grids.append(g)

    return ("sine_ribbons.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 7. Breathing Sci-Fi Eyes
# ---------------------------------------------------------------------------


def make_breathing_eyes() -> tuple[str, list[list[list[int]]], int]:
    """Expressive glowing sci-fi eyes that blink, glance, and breathe smoothly."""
    n_frames = 128
    duration_ms = 26  # ~3.33 s calm expressive loop
    orig_frames = 64.0
    eye_centers = (12.5, 30.5)
    eye_cy = 5.0

    def eye_state(t: float) -> tuple[float, float, float]:
        u = t / orig_frames
        breath = 0.5 + 0.5 * math.sin(2.0 * math.pi * 2.0 * u)

        if t < 14.0:
            gaze_x = 0.0
        elif t < 22.0:
            gaze_x = 2.6 * _smoothstep((t - 14.0) / 8.0)
        elif t < 30.0:
            gaze_x = 2.6
        elif t < 38.0:
            gaze_x = 2.6 - 5.2 * _smoothstep((t - 30.0) / 8.0)
        elif t < 48.0:
            gaze_x = -2.6
        elif t < 56.0:
            gaze_x = -2.6 * (1.0 - _smoothstep((t - 48.0) / 8.0))
        else:
            gaze_x = 0.0

        openness = 1.0
        for b_start, b_mid, b_end in ((23.0, 26.0, 29.0), (56.0, 59.0, 62.0)):
            if b_start <= t <= b_mid:
                openness = min(openness, 1.0 - _smoothstep((t - b_start) / (b_mid - b_start)))
            elif b_mid < t <= b_end:
                openness = min(openness, _smoothstep((t - b_mid) / (b_end - b_mid)))
        return openness, gaze_x, breath

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f * orig_frames / n_frames
        u_loop = f / float(n_frames)
        phase = 2.0 * math.pi * u_loop
        openness, gaze_x, breath = eye_state(t)
        rx = 7.4 + 0.38 * breath
        ry = max(0.32, (3.95 + 0.28 * breath) * openness)
        buf = _blank_fbuf()

        for eye_idx, ecx in enumerate(eye_centers):
            ix = ecx + gaze_x
            iy = eye_cy + 0.18 * math.sin(phase * 2.0)
            iris_spin = phase * 6.0 if eye_idx == 0 else -phase * 6.0

            for y in range(ROWS):
                dy = y - iy
                for x in range(COLS):
                    dx = x - ecx
                    if abs(dx) > rx + 2.8:
                        continue
                    nx = dx / rx
                    if abs(nx) <= 1.0:
                        half_h = ry * math.pow(max(0.0, 1.0 - nx * nx), 0.72)
                    else:
                        half_h = -1.0

                    edge_gap = half_h - abs(dy)
                    if edge_gap >= -0.25:
                        # Closed blink slit glows sharply inside a soft feathered halo
                        if openness < 0.24:
                            slit_y = _clamp01(1.0 - abs(dy) / 1.35) ** 1.6
                            slit_x = _clamp01(1.12 - abs(nx)) ** 0.75
                            slit_pulse = 0.12 * math.sin(phase * 8.0 + dx * 0.55)
                            val = slit_y * slit_x * (0.98 + slit_pulse)
                            if val > buf[y][x]:
                                buf[y][x] = min(1.0, val)
                            continue

                        idx = (x - ix) / 1.18
                        idy = dy
                        ir = math.sqrt(idx * idx + idy * idy)

                        if ir < 0.88:
                            # Stark dark sci-fi pupil core
                            val = 0.0
                        elif ir < 2.55:
                            # Soft glowing iris ring with breathing & counter-rotating shimmer
                            ring_w = _clamp01(1.0 - abs(ir - 1.56) / 0.99)
                            ang = math.atan2(idy, idx)
                            shimmer = 0.18 * math.cos(2.0 * ang + iris_spin)
                            inner_edge = _smoothstep((ir - 0.88) / 0.32)
                            val = inner_edge * (
                                (0.34 + 0.24 * breath + shimmer)
                                + 0.44 * (ring_w**1.2) * (0.72 + 0.28 * breath)
                            )
                        elif edge_gap < 1.15:
                            # Smooth almond eyelid rim brighter along upper lid
                            rim_w = _clamp01(1.0 - edge_gap / 1.15)
                            upper_boost = 0.20 * _clamp01(-dy / 2.2) * _clamp01(1.0 - abs(nx))
                            val = 0.16 + (0.42 + upper_boost + 0.12 * breath) * (rim_w**1.15)
                        else:
                            # Soft inner sclera glow gently falling off away from iris
                            sclera_falloff = _clamp01(1.0 - (ir - 2.55) / 5.2)
                            val = 0.12 + 0.14 * breath + 0.16 * sclera_falloff

                        if val > buf[y][x]:
                            buf[y][x] = min(1.0, val)
                    elif edge_gap >= -1.85 and abs(nx) < 1.18:
                        # Soft ambient breathing aura around eye socket
                        aura_w = _clamp01(1.0 - (-edge_gap) / 1.85) ** 1.75
                        aura_wave = 0.10 * math.sin(phase * 8.0 + dx * 0.60 - (0.0 if eye_idx == 0 else math.pi))
                        aura_val = (0.14 + 0.22 * breath + aura_wave) * aura_w * (1.0 - 0.35 * abs(nx))
                        if aura_val > buf[y][x]:
                            buf[y][x] = aura_val

            # Crisp dual sub-pixel specular glints tracking gaze
            if openness >= 0.28:
                glint_fade = _clamp01((openness - 0.28) / 0.30)
                _splat_max(buf, ix - 0.65, iy - 1.05 * openness, 1.0 * glint_fade, radius=1.22, power=1.45)
                _splat_max(buf, ix + 1.25, iy + 0.80 * openness, 0.72 * glint_fade, radius=0.98, power=1.5)

        grids.append(_quantize_buf(buf, gamma=0.95, floor=0.015))

    return ("breathing_eyes.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 8. Pac-Man Chase
# ---------------------------------------------------------------------------


def make_pacman_chase() -> tuple[str, list[list[list[int]]], int]:
    """Arcade chase across a shaded 44x11 corridor with smooth trails & shockwave."""
    n_frames = 128
    duration_ms = 22  # ~2.82 s snappy arcade pace
    orig_frames = 60.0

    def draw_pacman(
        buf: list[list[float]], cx: float, cy: float, facing: int, chomp: float
    ) -> None:
        r = 3.25
        x_lo = max(0, int(math.floor(cx - r - 1.2)))
        x_hi = min(COLS - 1, int(math.ceil(cx + r + 1.2)))
        for y in range(1, ROWS - 1):
            dy = y - cy
            if abs(dy) > r + 1.0:
                continue
            for x in range(x_lo, x_hi + 1):
                dx = x - cx
                dist = math.sqrt(dx * dx + dy * dy)
                if dist > r + 0.85:
                    continue
                edge_cov = _clamp01((r + 0.65 - dist) / 1.05)
                # Subtle spherical 3D shading so center glows 15 while edge tapers smoothly
                shade = 0.74 + 0.26 * _clamp01(1.0 - (dist / r) ** 1.6)
                mouth_cov = 1.0
                if dx * facing > 0.0:
                    ang = abs(math.atan2(dy, dx * facing))
                    if ang < chomp + 0.16:
                        mouth_cov = _clamp01((ang - (chomp - 0.12)) / 0.28)
                val = shade * edge_cov * mouth_cov
                if val > buf[y][x]:
                    buf[y][x] = val
        # Soft ambient glow around Pac-Man
        _splat_add(buf, cx, cy, 0.16, radius=4.8, power=2.2)

    def draw_ghost(
        buf: list[list[float]],
        cx: float,
        cy: float,
        t_step: float,
        frightened: bool,
        facing: int,
    ) -> None:
        x_lo = max(0, int(math.floor(cx - 4.2)))
        x_hi = min(COLS - 1, int(math.ceil(cx + 4.2)))
        if frightened:
            body_peak = 0.42 + 0.28 * (0.5 + 0.5 * math.sin(t_step * 2.1))
        else:
            body_peak = 0.68

        for y in range(2, ROWS - 2):
            dy = y - cy
            if dy < -3.3 or dy > 3.3:
                continue
            if dy < -1.0:
                half_w = math.sqrt(max(0.0, 10.5 - (dy + 1.0) ** 2 * 2.1))
            else:
                half_w = 3.15
            for x in range(x_lo, x_hi + 1):
                dx = x - cx
                if abs(dx) > half_w + 0.75:
                    continue
                wx = _clamp01((half_w + 0.60 - abs(dx)) / 1.05)
                # Subtle dome illumination gradient (brighter top/center, softer edges)
                vert_shade = 1.0 - 0.24 * _clamp01((dy + 2.8) / 5.8)
                if dy > 2.0:
                    skirt = 0.5 + 0.5 * math.sin((dx + t_step * 1.1) * math.pi)
                    wy = _clamp01(0.14 + 0.86 * skirt)
                else:
                    wy = 1.0
                val = body_peak * wx * wy * vert_shade
                if val > buf[y][x]:
                    buf[y][x] = val

        # Luminous eyes tracking travel direction
        eye_shift = 0.65 if facing > 0 else -0.65
        for ex in (-1.1, 1.1):
            _splat_max(buf, cx + ex + eye_shift, cy - 1.0, 0.98, radius=0.95, power=1.4)
        if frightened:
            for mx in (-1.0, 1.0):
                _splat_max(buf, cx + mx, cy + 1.0, 0.88, radius=0.85, power=1.4)

    pellet_xs = (6, 11, 16, 21, 26, 31, 36)
    power_x = 40.0

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        u_loop = f / float(n_frames)
        t = f * orig_frames / n_frames
        buf = _blank_fbuf()

        if t < 28.0:
            u = t / 28.0
            pac_x = 12.0 + 28.0 * u
            g1_x = pac_x - 10.5
            g2_x = pac_x - 19.5
            facing = 1
            frightened = False
            for px in pellet_xs:
                fade = _clamp01((px - (pac_x + 1.0)) / 1.8)
                if fade > 0.0:
                    _splat_max(buf, float(px), 5.0, 0.66 * fade, radius=1.15, power=1.5)
            p_pulse = 0.65 + 0.35 * (0.5 + 0.5 * math.sin(2.0 * math.pi * u_loop * 12.0))
            _splat_add(buf, power_x, 5.0, 0.25 * p_pulse, radius=2.6, power=2.0)
            _splat_max(buf, power_x, 5.0, p_pulse, radius=1.65, power=1.35)
        elif t < 32.0:
            flash = t - 28.0
            pac_x = 40.0
            g1_x = 29.5 - flash * 0.4
            g2_x = 20.5 - flash * 0.4
            facing = -1 if flash >= 2.0 else 1
            frightened = True
            rad = 1.6 + flash * 2.3
            ring_peak = 1.0 * (1.0 - 0.14 * flash)
            for y in range(1, ROWS - 1):
                dy = (y - 5.0) / 0.62
                for x in range(COLS):
                    dx = x - power_x
                    dist = math.sqrt(dx * dx + dy * dy)
                    dr = abs(dist - rad)
                    if dr < 1.55:
                        rval = ring_peak * ((1.0 - dr / 1.55) ** 1.45)
                        if rval > buf[y][x]:
                            buf[y][x] = rval
        else:
            u = (t - 32.0) / 28.0
            pac_x = 40.0 - 28.0 * u
            g1_x = pac_x - 10.5
            g2_x = pac_x - 19.5
            facing = -1
            frightened = True
            for px in pellet_xs:
                resp = _clamp01((px - (pac_x + 4.0)) / 5.0)
                if resp > 0.0:
                    _splat_max(buf, float(px), 5.0, 0.66 * resp, radius=1.15, power=1.5)
            if u > 0.65:
                pp_resp = _clamp01((u - 0.65) / 0.35)
                p_pulse = (0.65 + 0.35 * (0.5 + 0.5 * math.sin(2.0 * math.pi * u_loop * 12.0))) * pp_resp
                _splat_add(buf, power_x, 5.0, 0.25 * p_pulse, radius=2.6, power=2.0)
                _splat_max(buf, power_x, 5.0, p_pulse, radius=1.65, power=1.35)

        # Arcade corridor rails with gentle proximity glow from Pac-Man
        for x in range(COLS):
            base_rail = 0.38 if (x % 8 in (0, 1)) else 0.16
            prox = 0.24 * (_clamp01(1.0 - abs(x - pac_x) / 9.0) ** 1.8)
            rail = min(1.0, base_rail + prox)
            _fset_max(buf, x, 0, rail)
            _fset_max(buf, x, ROWS - 1, rail)

        # Soft multi-sample fading speed trails behind ghosts
        trail_dir = -facing
        for gx in (g1_x, g2_x):
            for k in (3.6, 4.4, 5.2, 6.0, 6.8, 7.6):
                fade = _clamp01(1.0 - (k - 3.4) / 4.6) ** 1.4
                tx = gx + trail_dir * k
                _splat_max(buf, tx, 5.0, 0.36 * fade, radius=1.05, power=1.5)
                _splat_max(buf, tx, 4.0, 0.22 * fade, radius=0.9, power=1.6)
                _splat_max(buf, tx, 6.0, 0.22 * fade, radius=0.9, power=1.6)

        draw_ghost(buf, g1_x, 5.0, t * 0.55, frightened, facing)
        draw_ghost(buf, g2_x, 5.0, t * 0.55 + 0.9, frightened, facing)
        # Integer number of half-cycles (10) so chomp loops seamlessly at f=0
        chomp = 0.08 + 0.62 * abs(math.sin(10.0 * math.pi * u_loop))
        draw_pacman(buf, pac_x, 5.0, facing, chomp)

        grids.append(_quantize_buf(buf, gamma=0.95, floor=0.015))

    return ("pacman_chase.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 9. Pendulum Wave
# ---------------------------------------------------------------------------


def make_pendulum_wave() -> tuple[str, list[list[list[int]]], int]:
    """Harmonic wave pendulums across 44 columns with glowing rods & phosphor trails."""
    n_frames = 128
    duration_ms = FPS_DURATION_MS
    base_cycles = 2.0  # exact same ~1.09 s swing period as original at 58.8 FPS

    def bob_y(x: int, u: float) -> float:
        uu = u % 1.0
        xn = (x - 21.5) / 21.5
        fan = 2.65 * math.pi * xn * math.sin(2.0 * math.pi * uu)
        phase = 2.0 * math.pi * base_cycles * uu + fan
        return 5.0 + 4.15 * math.sin(phase)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        u = f / float(n_frames)
        buf = _blank_fbuf()

        for x in range(COLS):
            y_cur = bob_y(x, u)

            # Subtle suspension rail anchor ticks along top row
            if x % 2 == 0:
                buf[0][x] = 0.22
            else:
                buf[0][x] = 0.08

            # Delicate faint pendulum wire fading down toward bob
            y_top_end = max(1, int(math.floor(y_cur)))
            for y in range(1, y_top_end):
                rod_fade = 0.05 + 0.09 * (y / max(1.0, y_cur))
                if rod_fade > buf[y][x]:
                    buf[y][x] = rod_fade

            # Continuous bridged glowing phosphor trail spanning ~0.065 of loop
            y_prev = y_cur
            steps = 14
            for k in range(1, steps + 1):
                frac = k / float(steps)
                yk = bob_y(x, u - frac * 0.065)
                strength = 0.72 * ((1.0 - frac) ** 1.45)
                lo = min(y_prev, yk)
                hi = max(y_prev, yk)
                y_int_lo = max(0, int(math.floor(lo - 0.7)))
                y_int_hi = min(ROWS - 1, int(math.ceil(hi + 0.7)))
                for y in range(y_int_lo, y_int_hi + 1):
                    if y < lo:
                        d = lo - y
                    elif y > hi:
                        d = y - hi
                    else:
                        d = 0.0
                    if d < 1.15:
                        val = strength * ((1.0 - d / 1.15) ** 1.25)
                        if val > buf[y][x]:
                            buf[y][x] = val
                y_prev = yk

            # Soft ambient halo + crisp sub-pixel glowing bob core
            _splat_add(buf, float(x), y_cur, 0.20, radius=1.6, power=2.1)
            y_int_lo = max(0, int(math.floor(y_cur - 1.35)))
            y_int_hi = min(ROWS - 1, int(math.ceil(y_cur + 1.35)))
            for y in range(y_int_lo, y_int_hi + 1):
                d = abs(y - y_cur)
                if d < 1.35:
                    w = 1.0 - d / 1.35
                    val = min(1.0, 1.05 * (w**1.15))
                    if val > buf[y][x]:
                        buf[y][x] = val

        grids.append(_quantize_buf(buf, gamma=0.95, floor=0.015))

    return ("pendulum_wave.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 10. Black Hole Accretion Disk
# ---------------------------------------------------------------------------


def make_black_hole() -> tuple[str, list[list[list[int]]], int]:
    """Swirling relativistic accretion disk around a stark dark event horizon."""
    rng = random.Random(20261010)
    n_frames = 128
    duration_ms = FPS_DURATION_MS
    cx, cy = 21.5, 5.0
    tilt = -0.10
    cos_t = math.cos(tilt)
    sin_t = math.sin(tilt)

    stars = []
    while len(stars) < 20:
        sx = rng.randrange(COLS)
        sy = rng.randrange(ROWS)
        dx = sx - cx
        dy = sy - cy
        if (dx / 13.5) ** 2 + (dy / 4.0) ** 2 > 1.0:
            stars.append((sx, sy, rng.uniform(0.0, 2.0 * math.pi), rng.uniform(0.28, 0.65)))

    geom = []
    for y in range(ROWS):
        dy = y - cy
        row_g = []
        for x in range(COLS):
            dx = x - cx
            eh_r = math.sqrt((dx / 4.35) ** 2 + (dy / 2.05) ** 2)
            lens_r = math.sqrt((dx / 5.75) ** 2 + (dy / 3.25) ** 2)
            ang_l = math.atan2(dy / 3.25, dx / 5.75)
            ang_p = math.atan2(dy * 1.9, dx)
            rx = dx * cos_t - dy * sin_t
            ry = dx * sin_t + dy * cos_t
            disk_r = math.sqrt((rx / 21.5) ** 2 + (ry / 2.95) ** 2)
            disk_in = math.sqrt((rx / 4.45) ** 2 + (ry / 1.32) ** 2)
            ang_d = math.atan2(ry * 4.2, rx)
            beaming = -dx / 5.0
            doppler = 0.24 * (-rx / 21.5)
            row_g.append((dx, dy, eh_r, lens_r, ang_l, ang_p, disk_r, disk_in, ang_d, beaming, doppler))
        geom.append(row_g)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        phase = 2.0 * math.pi * f / n_frames
        buf = _blank_fbuf()

        # Softly twinkling distant stardust in deep space
        for sx, sy, sp, peak in stars:
            tw = 0.5 + 0.5 * math.sin(phase * 2.0 + sp)
            val = peak * (tw**2.2)
            if val > 0.05:
                _fset_max(buf, sx, sy, val)

        for y in range(ROWS):
            row_g = geom[y]
            brow = buf[y]
            for x in range(COLS):
                dx, dy, eh_r, lens_r, ang_l, ang_p, disk_r, disk_in, ang_d, beaming, doppler = row_g[x]

                # Event horizon void stays strictly dark 0
                if eh_r < 0.98:
                    brow[x] = 0.0
                    continue

                val = brow[x]

                # Gravitational lensing arch curving smoothly over top & bottom
                if 0.80 <= lens_r <= 1.35 and abs(dx) < 7.8 and abs(dy) >= 1.35:
                    arch_w = _clamp01(1.0 - abs(lens_r - 1.05) / 0.30) ** 1.3
                    swirl_l = 0.5 + 0.5 * math.cos(2.0 * ang_l - phase * 2.0)
                    l_val = arch_w * (0.24 + 0.52 * swirl_l)
                    if l_val > val:
                        val = l_val

                # Razor-bright Doppler-beamed photon ring framing the event horizon
                if 0.98 <= eh_r <= 1.50:
                    ring_w = _clamp01(1.0 - (eh_r - 0.98) / 0.52) ** 1.15
                    ring_mod = 0.5 + 0.5 * math.cos(2.0 * ang_p - phase * 2.0)
                    p_val = (0.54 + 0.32 * ring_mod + 0.34 * beaming) * (0.58 + 0.42 * ring_w)
                    if p_val > val:
                        val = p_val

                # Wide tilted swirling accretion disk (2 spiral arms + fine filament harmonic)
                if disk_in >= 0.88 and disk_r <= 1.06:
                    twist = 2.0 * ang_d - 3.2 * disk_r + phase * 2.0
                    spiral = 0.5 + 0.5 * math.cos(twist)
                    filament = 0.5 + 0.5 * math.cos(4.0 * ang_d - 5.4 * disk_r + phase * 4.0)
                    radial_fade = (1.0 - disk_r / 1.06) ** 0.78
                    outer_soft = _clamp01((1.06 - disk_r) / 0.22)
                    inner_soft = _clamp01((disk_in - 0.88) / 0.20)
                    d_val = (
                        (0.18 + 0.62 * (spiral**1.2) + 0.18 * filament) * radial_fade + doppler * outer_soft
                    ) * outer_soft * inner_soft
                    if d_val > val:
                        val = d_val

                brow[x] = 1.0 if val > 1.0 else (0.0 if val < 0.0 else val)

        g = _quantize_buf(buf, gamma=0.92, floor=0.02)

        # Keep the deepest event-horizon core stark dark 0
        for sy in (4, 5, 6):
            for sx in range(18, 26):
                if ((sx - cx) / 4.0) ** 2 + ((sy - cy) / 1.80) ** 2 < 1.0:
                    g[sy][sx] = 0

        grids.append(g)

    return ("black_hole.gif", grids, duration_ms)


GENERATORS = (
    make_fireworks,
    make_knight_rider,
    make_tunnel,
    make_game_of_life,
    make_snowfall,
    make_sine_ribbons,
    make_breathing_eyes,
    make_pacman_chase,
    make_pendulum_wave,
    make_black_hole,
)
