"""Procedural 44x11 LED badge animation generators (pack B).

Pure Python stdlib module exporting:
  - COLS = 44, ROWS = 11
  - blank_grid() -> list[list[int]]
  - GENERATORS: tuple of 10 no-arg functions returning (filename, grids, duration_ms)

All animations run at true 58 FPS (duration_ms = 17), use brightness levels
{0, 1, 2, 3} with smooth sub-pixel anti-aliasing, loop seamlessly, and are
designed so that a {0, 1, 3} remap (2 -> 1) stays crisp and recognizable.
"""

from __future__ import annotations

import math
import random

COLS = 44
ROWS = 11
FPS_DURATION_MS = 17


def blank_grid() -> list[list[int]]:
    """Return an 11x44 grid initialized to 0."""
    return [[0] * COLS for _ in range(ROWS)]


def _blank_fbuf() -> list[list[float]]:
    """Return an 11x44 float buffer initialized to 0.0."""
    return [[0.0] * COLS for _ in range(ROWS)]


def _set_max(grid: list[list[int]], x: int, y: int, val: int) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > grid[y][x]:
        grid[y][x] = val


def _fset_max(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > buf[y][x]:
        buf[y][x] = val


def _clamp_level(v: int) -> int:
    if v < 0:
        return 0
    if v > 3:
        return 3
    return v


def _clamp01(v: float) -> float:
    if v <= 0.0:
        return 0.0
    if v >= 1.0:
        return 1.0
    return v


def _smoothstep(t: float) -> float:
    t = _clamp01(t)
    return t * t * (3.0 - 2.0 * t)


def _float_to_level(v: float, t1: float = 0.16, t2: float = 0.42, t3: float = 0.72) -> int:
    if v >= t3:
        return 3
    if v >= t2:
        return 2
    if v >= t1:
        return 1
    return 0


def _quantize_buf(
    buf: list[list[float]],
    t1: float = 0.16,
    t2: float = 0.42,
    t3: float = 0.72,
) -> list[list[int]]:
    g = blank_grid()
    for y in range(ROWS):
        row = buf[y]
        grow = g[y]
        for x in range(COLS):
            v = row[x]
            if v >= t3:
                grow[x] = 3
            elif v >= t2:
                grow[x] = 2
            elif v >= t1:
                grow[x] = 1
    return g


def _splat_max(
    buf: list[list[float]],
    fx: float,
    fy: float,
    peak: float,
    radius: float = 1.05,
    wrap_x: bool = False,
    wrap_y: bool = False,
) -> None:
    """Sub-pixel radial max-splat into a float buffer."""
    if peak <= 0.0:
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
            d = math.sqrt(ddx * ddx + ddy * ddy)
            if d < radius:
                w = 1.0 - d * inv_r
                # Slightly fuller falloff so moving sub-pixel dots stay crisp
                val = peak * (w * (1.25 - 0.25 * w))
                if val > buf[py][px]:
                    buf[py][px] = val


# ---------------------------------------------------------------------------
# 1. Fireworks
# ---------------------------------------------------------------------------


def make_fireworks() -> tuple[str, list[list[list[int]]], int]:
    """Rockets launching from the bottom and bursting into gravity-bent sparks."""
    rng = random.Random(20260101)
    n_frames = 204
    duration_ms = FPS_DURATION_MS
    # Preserve original 64 * 55 ms real-world physics speed
    orig_frames = 64.0
    time_scale = orig_frames / n_frames

    # Six evenly staggered bursts across the 44-col span for lush continuous action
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
            life = rng.uniform(18.0, 25.0)
            twinkle_phase = rng.uniform(0.0, 2.0 * math.pi)
            # Aspect-correct horizontal spread for wide 44x11 matrix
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

            # Rising rocket phase with sub-pixel smooth deceleration & glowing tail
            if age < rise_len:
                u = age / rise_len
                ease = 1.0 - (1.0 - u) * (1.0 - u)
                ry = (ROWS - 0.3) + (by - (ROWS - 0.3)) * ease
                rx = bx + 0.45 * math.sin(u * math.pi * 2.0)
                _splat_max(buf, rx, ry, 1.0, radius=1.05)

                # Continuous fading ember ribbon behind rising rocket
                for k in range(1, 13):
                    uk = u - k * 0.038
                    if uk < 0.0:
                        break
                    ek = 1.0 - (1.0 - uk) * (1.0 - uk)
                    ty = (ROWS - 0.3) + (by - (ROWS - 0.3)) * ek
                    tx = bx + 0.45 * math.sin(uk * math.pi * 2.0)
                    strength = 0.72 * ((1.0 - k / 13.0) ** 1.35)
                    _splat_max(buf, tx, ty, strength, radius=0.92)
                continue

            # Burst phase
            dt = age - rise_len
            if dt > 29.0:
                continue

            # Smooth expanding burst flash over ~3.4 original units (~11 frames)
            if dt < 3.4:
                flash_u = dt / 3.4
                flash_rad = 1.25 + 2.55 * flash_u
                flash_peak = 1.22 * (1.0 - flash_u * 0.65)
                _splat_max(buf, bx, by, flash_peak, radius=flash_rad)

            for vx, vy, life, tw in sparks:
                if dt > life:
                    continue
                s = (1.0 - drag**dt) * inv_one_minus_drag
                sx = bx + vx * s
                sy = by + vy * s + 0.5 * gravity * dt * dt

                frac = dt / life
                # Continuous fade curve from bright core (1.08) down through 2 -> 1 -> 0
                if frac < 0.42:
                    base_val = 1.08 - 0.20 * (frac / 0.42)
                else:
                    fade_u = (frac - 0.42) / 0.58
                    base_val = 0.88 * ((1.0 - fade_u) ** 1.15)

                # Smooth late sparkle twinkle
                if 0.34 <= frac < 0.90:
                    tw_wave = max(0.0, math.sin(dt * 2.3 + tw))
                    base_val += 0.28 * (tw_wave**3)

                _splat_max(buf, sx, sy, min(1.2, max(0.0, base_val)), radius=1.08)

                # Dense continuous ember trail behind each spark
                for step_back, trail_mul in ((0.45, 0.80), (0.95, 0.64), (1.55, 0.48), (2.25, 0.34)):
                    bt = dt - step_back
                    if bt >= 0.0:
                        sb = (1.0 - drag**bt) * inv_one_minus_drag
                        tx = bx + vx * sb
                        ty = by + vy * sb + 0.5 * gravity * bt * bt
                        tval = base_val * trail_mul
                        if tval >= 0.16:
                            _splat_max(buf, tx, ty, tval, radius=0.92)

        grids.append(_quantize_buf(buf))

    return ("fireworks.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 2. Knight Rider Scanner
# ---------------------------------------------------------------------------


def make_knight_rider() -> tuple[str, list[list[list[int]]], int]:
    """Smooth KITT/Cylon scanner sweeping back and forth with a lush comet tail."""
    n_frames = 144
    duration_ms = FPS_DURATION_MS
    cx = (COLS - 1) / 2.0
    amp = 19.2
    # Match original 48-frame trail length in continuous normalized units
    tail_span = 0.165

    def head_pos(u: float) -> float:
        phase = 2.0 * math.pi * (u % 1.0)
        # Smooth rounded-triangle sweep: steady glide with brisk classic turns
        s = (2.0 / math.pi) * math.asin(0.97 * (-math.cos(phase)))
        return cx + amp * (s / ((2.0 / math.pi) * math.asin(0.97)))

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        u = f / float(n_frames)
        phase = 2.0 * math.pi * u
        hx = head_pos(u)
        buf = _blank_fbuf()

        # Subtle recessed housing end-caps that faintly catch the approaching beam
        left_glow = _clamp01((10.5 - hx) / 10.5)
        right_glow = _clamp01((hx - (COLS - 1 - 10.5)) / 10.5)
        cap_pulse = 0.08 * math.sin(phase * 4.0 + 0.9)
        for ey in (4, 5, 6):
            l_val = (0.24 if ey in (4, 6) else 0.12) + 0.34 * left_glow + cap_pulse
            r_val = (0.24 if ey in (4, 6) else 0.12) + 0.34 * right_glow - cap_pulse
            _fset_max(buf, 0, ey, l_val)
            _fset_max(buf, COLS - 1, ey, r_val)

        # Sample continuous comet trail behind the head with smooth sub-pixel AA
        samples = 48
        for k in range(samples, -1, -1):
            frac = k / float(samples)  # 0 at head, 1 at tail tip
            tx = head_pos(u - frac * tail_span)
            decay = (1.0 - frac) ** 1.48

            x_lo = max(0, int(math.floor(tx - 1.8)))
            x_hi = min(COLS - 1, int(math.ceil(tx + 1.8)))
            for x in range(x_lo, x_hi + 1):
                dx = abs(x - tx)
                if dx > 1.75:
                    continue
                wx = _clamp01(1.0 - dx / 1.75)
                for y in range(1, ROWS - 1):
                    dy = abs(y - 5.0)
                    wy = _clamp01(1.0 - dy / (3.35 * (0.52 + 0.48 * decay)))
                    val = 0.88 * decay * wx * (wy**0.72)
                    if val > buf[y][x]:
                        buf[y][x] = val

        # Crisp bright sub-pixel core head block + soft vertical reflection halo
        core_breath = 1.15 + 0.14 * math.sin(phase * 6.0 + 0.7)
        x_lo = max(0, int(math.floor(hx - 3.6)))
        x_hi = min(COLS - 1, int(math.ceil(hx + 3.6)))
        for x in range(x_lo, x_hi + 1):
            dx = abs(x - hx)
            for y in range(1, ROWS - 1):
                dy = abs(y - 5.0)
                # Slightly elongated bright scanner lens bar
                r_core = math.sqrt((dx / 2.25) ** 2 + (dy / 1.95) ** 2)
                if r_core < 1.55:
                    core_val = core_breath * (1.0 - r_core / 1.55)
                    if core_val > buf[y][x]:
                        buf[y][x] = core_val
                # Soft vertical housing reflection halo
                if dx < 2.2 and dy < 3.6:
                    halo_val = 0.36 * (1.0 - dx / 2.2) * (1.0 - dy / 3.6)
                    if halo_val > buf[y][x]:
                        buf[y][x] = halo_val

        grids.append(_quantize_buf(buf, t1=0.17, t2=0.43, t3=0.70))

    return ("knight_rider.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 3. Perspective Tunnel
# ---------------------------------------------------------------------------


def make_tunnel() -> tuple[str, list[list[list[int]]], int]:
    """Demoscene pulsing 3D perspective tunnel zooming into (21.5, 5.0)."""
    n_frames = 180
    duration_ms = FPS_DURATION_MS
    cx, cy = 21.5, 5.0

    # Precompute pixel polar geometry relative to vanishing point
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
        # Exactly 3 ring periods per 3.06 s loop (~1.02 s/ring, matches original)
        zoom = 3.0 * u
        pulse = 1.0 + 0.14 * math.sin(phase)
        rib_twist = phase
        center_spark = 0.5 + 0.5 * math.sin(phase * 3.0)
        g = blank_grid()

        for y in range(ROWS):
            row_g = geom[y]
            grow = g[y]
            for x in range(COLS):
                r_base, ang = row_g[x]
                r = r_base / pulse

                if r < 1.15:
                    # Deep dark vanishing point with gently breathing center spark
                    if r < 0.72 and center_spark > 0.58:
                        grow[x] = 1
                    else:
                        grow[x] = 0
                    continue

                z_static = 9.0 / (r + 1.0)
                z = z_static - zoom
                ring_wave = 0.5 + 0.5 * math.cos(2.0 * math.pi * z)
                rib_wave = 0.5 + 0.5 * math.cos(6.0 * ang + z_static * 1.45 - rib_twist)

                # Smooth distance brightness envelope: dim deep -> mid -> bright edge
                dist_norm = _clamp01((r - 1.15) / 9.2)
                depth_gain = 0.36 + 0.74 * (dist_norm**0.88)

                # Crisp ring bands + gentle twisting radial ribs in gaps
                ring_profile = ring_wave**1.55
                rib_profile = (rib_wave**4.2) * (0.48 + 0.32 * dist_norm)
                intensity = max(ring_profile, rib_profile) * depth_gain

                grow[x] = _float_to_level(intensity, t1=0.20, t2=0.45, t3=0.73)

        grids.append(g)

    return ("tunnel.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 4. Game of Life (exact periodic torus showcase with phosphor fade ramps)
# ---------------------------------------------------------------------------


def make_game_of_life() -> tuple[str, list[list[list[int]]], int]:
    """Toroidal Conway's Game of Life: 30 states x 6 smooth fade sub-frames."""
    n_states = 30  # lcm(pentadecathlon=15, beacon=2, blinker=2) = 30 exact!
    sub_frames = 6
    duration_ms = FPS_DURATION_MS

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

    # Classic period-15 pentadecathlons (active bbox 16x9)
    penta_h = [
        (0, 1), (1, 1), (2, 0), (2, 2), (3, 1), (4, 1),
        (5, 1), (6, 1), (7, 0), (7, 2), (8, 1), (9, 1),
    ]
    # Period-2 oscillators filling the right showcase bay (cols 36..39)
    beacon = [(0, 0), (1, 0), (0, 1), (3, 2), (2, 3), (3, 3)]
    blinker_h = [(0, 0), (1, 0), (2, 0)]

    # Penta 1 occupies x=0..15, Penta 2 occupies x=18..33 (phase-shifted by 5 steps)
    seed: set[tuple[int, int]] = {(3 + dx, 4 + dy) for dx, dy in penta_h}
    penta2 = {(21 + dx, 4 + dy) for dx, dy in penta_h}
    for _ in range(5):
        penta2 = step_torus(penta2)
    seed |= penta2

    # Beacon (y=1..4) and blinker (y=7..9 across phases) with clean buffers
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

    # Continuous 6-sub-frame phosphor ramps (every sub-frame index 0..5 triggers a shift):
    #   birth (dead->alive): 1, 1, 2, 2, 3, 3  (steps at sub 0, 2, 4)
    #   surviving alive:     3, 3, 3, 3, 3, 3
    #   died 1 gen ago:      3, 2, 2, 2, 2, 1  (steps at sub 1, 5)
    #   died 2 gens ago:     1, 1, 1, 0, 0, 0  (steps at sub 3)
    birth_ramp = (1, 1, 2, 2, 3, 3)
    death1_ramp = (3, 2, 2, 2, 2, 1)
    death2_ramp = (1, 1, 1, 0, 0, 0)

    grids: list[list[list[int]]] = []
    for s in range(n_states):
        s_now = states[s]
        s_prev1 = states[(s - 1) % n_states]
        s_prev2 = states[(s - 2) % n_states]

        births = s_now - s_prev1
        survivors = s_now & s_prev1
        died1 = s_prev1 - s_now
        died2 = s_prev2 - s_prev1 - s_now

        for sub in range(sub_frames):
            g = blank_grid()
            d2_lvl = death2_ramp[sub]
            if d2_lvl > 0:
                for x, y in died2:
                    _set_max(g, x, y, d2_lvl)
            d1_lvl = death1_ramp[sub]
            for x, y in died1:
                _set_max(g, x, y, d1_lvl)
            b_lvl = birth_ramp[sub]
            for x, y in births:
                _set_max(g, x, y, b_lvl)
            for x, y in survivors:
                g[y][x] = 3
            grids.append(g)

    return ("game_of_life.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 5. Parallax Snowfall
# ---------------------------------------------------------------------------


def make_snowfall() -> tuple[str, list[list[list[int]]], int]:
    """Multi-layer parallax winter snowfall with wind gusts and snowdrifts."""
    rng = random.Random(20260505)
    n_frames = 220
    duration_ms = FPS_DURATION_MS

    # Three parallax layers: (count, peak, vertical_wraps, wind_amp, drift_wraps, radius)
    layers_spec = [
        (20, 0.36, 1, 1.4, 0, 0.85),  # distant slow flakes (level 1)
        (13, 0.64, 2, 2.8, 0, 0.96),  # mid flakes (level 2)
        (10, 1.00, 3, 4.4, 1, 1.12),  # bright foreground flakes (level 3 + halo)
    ]
    flakes = []
    for count, peak, vwraps, wamp, dwraps, radius in layers_spec:
        for _ in range(count):
            x0 = rng.uniform(0.0, COLS)
            y0 = rng.uniform(0.0, ROWS)
            ph = rng.uniform(0.0, 2.0 * math.pi)
            sway = rng.uniform(0.35, 0.95)
            flakes.append((x0, y0, peak, vwraps, wamp, dwraps, ph, sway, radius))

    # Gentle continuous snowdrift profile along bottom rows
    drift_h = [
        1.40
        + 0.55 * math.sin(2.0 * math.pi * x / COLS + 0.6)
        + 0.30 * math.cos(4.0 * math.pi * x / COLS - 0.5)
        for x in range(COLS)
    ]
    twinkles = [(rng.randrange(COLS), rng.uniform(0.0, 2.0 * math.pi)) for _ in range(12)]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        u = f / float(n_frames)
        phase = 2.0 * math.pi * u
        gust = math.sin(phase) + 0.45 * math.sin(2.0 * phase + 0.8)
        buf = _blank_fbuf()

        # Paint smooth anti-aliased snowdrifts along the bottom first
        for x in range(COLS):
            crest_y = ROWS - drift_h[x]
            y_start = max(0, int(math.floor(crest_y - 0.8)))
            for y in range(y_start, ROWS):
                below = y - crest_y
                if below >= 0.6:
                    val = 0.28
                elif below >= -0.45:
                    val = 0.58 * (1.0 - max(0.0, -below) / 0.45)
                else:
                    val = 0.0
                if val > buf[y][x]:
                    buf[y][x] = val

        # Smooth pulsing sparkles along the snowdrift crests
        for tx, tp in twinkles:
            top_y = max(0, min(ROWS - 1, int(round(ROWS - drift_h[tx]))))
            tw = math.sin(phase * 2.0 + tp)
            if tw > 0.35:
                spark_val = 0.48 + 0.52 * ((tw - 0.35) / 0.65)
                _fset_max(buf, tx, top_y, spark_val)

        # Paint snowflakes back-to-front with sub-pixel AA
        for x0, y0, peak, vwraps, wamp, dwraps, ph, sway, radius in flakes:
            x = (x0 + dwraps * COLS * u + wamp * gust + sway * math.sin(phase * 2.0 + ph)) % COLS
            y = (y0 + vwraps * ROWS * u) % ROWS
            _splat_max(buf, x, y, peak, radius=radius, wrap_x=True, wrap_y=True)
            # Subtle motion-wind soft wake on bright foreground flakes
            if peak > 0.9:
                _splat_max(buf, (x - 0.85) % COLS, (y - 0.35) % ROWS, 0.32, radius=0.82, wrap_x=True, wrap_y=True)

        grids.append(_quantize_buf(buf, t1=0.16, t2=0.44, t3=0.73))

    return ("snowfall.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 6. Intertwined Sine Ribbons
# ---------------------------------------------------------------------------


def make_sine_ribbons() -> tuple[str, list[list[list[int]]], int]:
    """Three intertwined phase-shifted sine ribbons with depth-sorted shading."""
    n_frames = 168
    duration_ms = FPS_DURATION_MS

    # (phase_offset, time_cycles, spatial_cycles, amplitude, z_phase)
    ribbon_defs = [
        (0.0, 2, 2.0, 3.65, 0.0),
        (2.0 * math.pi / 3.0, 1, 2.5, 3.45, 2.0 * math.pi / 3.0),
        (4.0 * math.pi / 3.0, -1, 1.8, 3.25, 4.0 * math.pi / 3.0),
    ]
    base_peaks = (0.38, 0.68, 1.00)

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
                rz = math.cos(2.0 * math.pi * xn + t_ang + z0)
                col_ribbons.append((rz, ry))

            # Sort back-to-front by z so front ribbon ranks highest
            col_ribbons.sort(key=lambda item: item[0])
            shimmer = 0.92 + 0.08 * math.sin(2.0 * math.pi * xn * 2.0 - t_ang * 2.0)

            for y in range(ROWS):
                best = 0.0
                overlap = 0.0
                for rank, (_, ry) in enumerate(col_ribbons):
                    d = abs(y - ry)
                    if d < 1.55:
                        w = 1.0 - d / 1.55
                        profile = w * (1.28 - 0.28 * w)
                        peak = base_peaks[rank] * (shimmer if rank == 2 else 1.0)
                        val = peak * profile
                        if val > best:
                            best = val
                        if d < 1.05:
                            overlap += (1.0 - d / 1.05)

                # Smoothly brighten crossings where two or more ribbons intertwine
                if overlap > 0.72:
                    best = max(best, _clamp01(0.62 + 0.36 * (overlap - 0.72)))

                g[y][x] = _float_to_level(best, t1=0.16, t2=0.43, t3=0.72)

        grids.append(g)

    return ("sine_ribbons.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 7. Breathing Sci-Fi Eyes
# ---------------------------------------------------------------------------


def make_breathing_eyes() -> tuple[str, list[list[list[int]]], int]:
    """Expressive glowing sci-fi eyes that blink, glance, and breathe smoothly."""
    n_frames = 220
    duration_ms = FPS_DURATION_MS
    orig_frames = 64.0
    eye_centers = (12.5, 30.5)
    eye_cy = 5.0

    def eye_state(t: float) -> tuple[float, float, float]:
        """Return (openness 0..1, gaze_x, breath 0..1) looping smoothly over 64."""
        u = t / orig_frames
        breath = 0.5 + 0.5 * math.sin(2.0 * math.pi * 2.0 * u)

        # Smooth glance left / right choreography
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

        # Smooth blink envelopes at original times 23..29 and 56..62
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
            # Smooth counter-rotating sci-fi energy pulse around the glowing irises
            iris_spin = phase * 8.0 if eye_idx == 0 else -phase * 8.0
            for y in range(ROWS):
                dy = y - iy
                for x in range(COLS):
                    dx = x - ecx
                    if abs(dx) > rx + 2.4:
                        continue
                    nx = dx / rx
                    if abs(nx) <= 1.0:
                        half_h = ry * math.pow(max(0.0, 1.0 - nx * nx), 0.72)
                    else:
                        half_h = -1.0

                    edge_gap = half_h - abs(dy)
                    if edge_gap >= -0.20:
                        # Closed blink slit glows crisp 3 inside soft outer halo
                        if openness < 0.24:
                            slit = _clamp01(1.0 - abs(dy) / 1.05) * _clamp01(1.15 - abs(nx))
                            slit_pulse = 0.14 * math.sin(phase * 10.0 + dx * 0.55)
                            val = slit * ((1.15 if abs(dy) < 0.55 and abs(nx) < 0.85 else 0.72) + slit_pulse)
                            if val > buf[y][x]:
                                buf[y][x] = val
                            continue

                        idx = (x - ix) / 1.18
                        idy = dy
                        ir = math.sqrt(idx * idx + idy * idy)

                        if ir < 0.92:
                            # Stark dark sci-fi pupil core
                            val = 0.0
                        elif ir < 2.42:
                            # Smooth glowing iris ring modulated by breathing & rotating energy wave
                            ring_center = 1.56
                            ring_w = _clamp01(1.0 - abs(ir - ring_center) / 0.92)
                            ang = math.atan2(idy, idx)
                            shimmer = 0.24 * math.cos(2.0 * ang + iris_spin)
                            val = (0.48 + 0.28 * breath + shimmer) + 0.36 * ring_w * (0.70 + 0.30 * breath)
                        elif edge_gap < 0.90:
                            # Crisp anti-aliased almond eyelid rim
                            rim_w = _clamp01(1.0 - edge_gap / 0.90)
                            upper_boost = 0.16 if (dy < 0 and abs(nx) < 0.82) else 0.0
                            val = 0.24 + (0.28 + upper_boost + 0.10 * breath) * rim_w
                        else:
                            # Soft inner eye glow
                            val = 0.20 + 0.16 * breath

                        if val > buf[y][x]:
                            buf[y][x] = val
                    elif edge_gap >= -1.35 and abs(nx) < 1.12:
                        # Continuous traveling breathing aura around eye socket
                        aura_w = _clamp01(1.0 - (-edge_gap) / 1.35)
                        aura_wave = 0.20 * math.sin(phase * 13.0 + dx * 0.65 - (0.0 if eye_idx == 0 else math.pi))
                        aura_val = (0.14 + 0.25 * breath + aura_wave) * aura_w * (1.0 - 0.30 * abs(nx))
                        if aura_val > buf[y][x]:
                            buf[y][x] = aura_val

            # Smooth sub-pixel specular glint dots tracking gaze when open
            if openness >= 0.30:
                glint_fade = _clamp01((openness - 0.30) / 0.30)
                gx = ix - 0.65
                gy = iy - 1.05 * openness
                _splat_max(buf, gx, gy, 1.05 * glint_fade, radius=1.18)
                _splat_max(buf, ix + 1.25, iy + 0.80 * openness, 0.68 * glint_fade, radius=0.95)

        grids.append(_quantize_buf(buf, t1=0.16, t2=0.43, t3=0.73))

    return ("breathing_eyes.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 8. Pac-Man Chase
# ---------------------------------------------------------------------------


def make_pacman_chase() -> tuple[str, list[list[list[int]]], int]:
    """Arcade chase across the 44x11 corridor, reversing cleanly for a loop."""
    n_frames = 180
    duration_ms = FPS_DURATION_MS
    orig_frames = 60.0

    def draw_pacman(
        buf: list[list[float]], cx: float, cy: float, facing: int, chomp: float
    ) -> None:
        r = 3.25
        x_lo = max(0, int(math.floor(cx - r - 1.0)))
        x_hi = min(COLS - 1, int(math.ceil(cx + r + 1.0)))
        for y in range(1, ROWS - 1):
            dy = y - cy
            if abs(dy) > r + 0.9:
                continue
            for x in range(x_lo, x_hi + 1):
                dx = x - cx
                dist = math.sqrt(dx * dx + dy * dy)
                if dist > r + 0.65:
                    continue
                # Smooth radial edge AA
                edge_cov = _clamp01((r + 0.55 - dist) / 0.95)
                # Smooth angular mouth cutout AA along facing direction
                mouth_cov = 1.0
                if dx * facing > 0.0:
                    ang = abs(math.atan2(dy, dx * facing))
                    if ang < chomp + 0.14:
                        mouth_cov = _clamp01((ang - (chomp - 0.10)) / 0.24)
                val = 1.05 * edge_cov * mouth_cov
                if val > buf[y][x]:
                    buf[y][x] = val

    def draw_ghost(
        buf: list[list[float]],
        cx: float,
        cy: float,
        t_step: float,
        frightened: bool,
        facing: int,
    ) -> None:
        x_lo = max(0, int(math.floor(cx - 4.0)))
        x_hi = min(COLS - 1, int(math.ceil(cx + 4.0)))
        if frightened:
            # Smooth pulse between dim and mid while fleeing
            body_peak = 0.44 + 0.24 * (0.5 + 0.5 * math.sin(t_step * 2.1))
        else:
            body_peak = 0.66

        for y in range(2, ROWS - 2):
            dy = y - cy
            if dy < -3.2 or dy > 3.2:
                continue
            # Dome width tapers smoothly at top
            if dy < -1.0:
                half_w = math.sqrt(max(0.0, 10.5 - (dy + 1.0) ** 2 * 2.1))
            else:
                half_w = 3.15
            for x in range(x_lo, x_hi + 1):
                dx = x - cx
                if abs(dx) > half_w + 0.6:
                    continue
                wx = _clamp01((half_w + 0.55 - abs(dx)) / 0.95)
                # Animated continuous wavy skirt along bottom row
                if dy > 2.2:
                    skirt = 0.5 + 0.5 * math.sin((dx + t_step * 1.1) * math.pi)
                    wy = _clamp01(0.15 + 0.85 * skirt)
                else:
                    wy = 1.0
                val = body_peak * wx * wy
                if val > buf[y][x]:
                    buf[y][x] = val

        # Bright eyes tracking travel direction with sub-pixel AA
        eye_shift = 0.65 if facing > 0 else -0.65
        for ex in (-1.1, 1.1):
            _splat_max(buf, cx + ex + eye_shift, cy - 1.0, 1.02, radius=0.92)
        if frightened:
            for mx in (-1.0, 1.0):
                _splat_max(buf, cx + mx, cy + 1.0, 0.92, radius=0.82)

    pellet_xs = (6, 11, 16, 21, 26, 31, 36)
    power_x = 40.0

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        u_loop = f / float(n_frames)
        t = f * orig_frames / n_frames
        buf = _blank_fbuf()

        # Subtle arcade corridor rails along top & bottom edges
        for x in range(COLS):
            rail = 0.48 if (x % 8 == 0 or x % 8 == 1) else 0.24
            buf[0][x] = rail
            buf[ROWS - 1][x] = rail

        if t < 28.0:
            u = t / 28.0
            pac_x = 12.0 + 28.0 * u
            g1_x = pac_x - 10.5
            g2_x = pac_x - 19.5
            facing = 1
            frightened = False
            # Uneaten pellets ahead of Pac-Man
            for px in pellet_xs:
                fade = _clamp01((px - (pac_x + 1.0)) / 1.5)
                if fade > 0.0:
                    _fset_max(buf, px, 5, 0.62 * fade)
                    _fset_max(buf, px, 4, 0.28 * fade)
            # Smoothly pulsing power pellet on the right
            p_pulse = 0.68 + 0.34 * (0.5 + 0.5 * math.sin(2.0 * math.pi * u_loop * 14.0))
            _splat_max(buf, power_x, 5.0, p_pulse, radius=1.55)
        elif t < 32.0:
            # Brief power-pellet flash & smooth reversal at right end
            flash = t - 28.0
            pac_x = 40.0
            g1_x = 29.5 - flash * 0.4
            g2_x = 20.5 - flash * 0.4
            facing = -1 if flash >= 2.0 else 1
            frightened = True
            rad = 1.6 + flash * 2.1
            ring_peak = 1.02 * (1.0 - 0.16 * flash)
            for y in range(1, ROWS - 1):
                dy = (y - 5.0) / 0.62
                for x in range(COLS):
                    dx = x - power_x
                    dist = math.sqrt(dx * dx + dy * dy)
                    dr = abs(dist - rad)
                    if dr < 1.15:
                        rval = ring_peak * (1.0 - dr / 1.15)
                        if rval > buf[y][x]:
                            buf[y][x] = rval
        else:
            # Return pass: Pac-Man chases frightened ghosts back left
            u = (t - 32.0) / 28.0
            pac_x = 40.0 - 28.0 * u
            g1_x = pac_x - 10.5
            g2_x = pac_x - 19.5
            facing = -1
            frightened = True
            # Pellets respawn smoothly behind Pac-Man
            for px in pellet_xs:
                resp = _clamp01((px - (pac_x + 4.0)) / 4.5)
                if resp > 0.0:
                    _fset_max(buf, px, 5, 0.62 * resp)
                    if resp > 0.45:
                        _fset_max(buf, px, 4, 0.28 * ((resp - 0.45) / 0.55))
            # Softly respawn power pellet as Pac-Man moves left
            if u > 0.65:
                pp_resp = _clamp01((u - 0.65) / 0.35)
                p_pulse = (0.68 + 0.34 * (0.5 + 0.5 * math.sin(2.0 * math.pi * u_loop * 14.0))) * pp_resp
                _splat_max(buf, power_x, 5.0, p_pulse, radius=1.55)

        # Soft fading speed trails behind ghosts
        trail_dir = -facing
        for gx in (g1_x, g2_x):
            for k in (3.8, 4.7, 5.6, 6.5):
                fade = _clamp01(1.0 - (k - 3.6) / 3.4)
                tx = gx + trail_dir * k
                _splat_max(buf, tx, 5.0, 0.34 * fade, radius=0.92)
                if k < 5.0:
                    _splat_max(buf, tx, 4.0, 0.22 * fade, radius=0.78)
                    _splat_max(buf, tx, 6.0, 0.22 * fade, radius=0.78)

        # Draw ghosts then Pac-Man on top
        draw_ghost(buf, g1_x, 5.0, t * 0.55, frightened, facing)
        draw_ghost(buf, g2_x, 5.0, t * 0.55 + 0.9, frightened, facing)
        # Integer number of half-cycles (14) so chomp loops seamlessly at f=0
        chomp = 0.08 + 0.62 * abs(math.sin(14.0 * math.pi * u_loop))
        draw_pacman(buf, pac_x, 5.0, facing, chomp)

        grids.append(_quantize_buf(buf, t1=0.16, t2=0.43, t3=0.72))

    return ("pacman_chase.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 9. Pendulum Wave
# ---------------------------------------------------------------------------


def make_pendulum_wave() -> tuple[str, list[list[list[int]]], int]:
    """Harmonic wave pendulums across 44 columns with traveling waves and sync."""
    n_frames = 192
    duration_ms = FPS_DURATION_MS
    base_cycles = 3.0

    def bob_y(x: int, u: float) -> float:
        uu = u % 1.0
        # Smooth phase fan-out returning to perfect sync at u = 0 and u = 0.5
        xn = (x - 21.5) / 21.5
        fan = 2.65 * math.pi * xn * math.sin(2.0 * math.pi * uu)
        phase = 2.0 * math.pi * base_cycles * uu + fan
        return 5.0 + 4.15 * math.sin(phase)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        u = f / float(n_frames)
        buf = _blank_fbuf()

        for x in range(COLS):
            # Subtle glowing suspension wire tick along top row
            if x % 2 == 0:
                buf[0][x] = 0.24

            # Dense continuous glowing vertical trail spanning ~0.055 of loop (~3.5 orig frames)
            y_prev = bob_y(x, u)
            steps = 12
            for k in range(1, steps + 1):
                frac = k / float(steps)
                yk = bob_y(x, u - frac * 0.055)
                strength = 0.68 * ((1.0 - frac) ** 1.22)
                # Bridge fast crossings cleanly between consecutive trail samples
                lo = min(y_prev, yk)
                hi = max(y_prev, yk)
                y_int_lo = max(0, int(math.floor(lo - 0.5)))
                y_int_hi = min(ROWS - 1, int(math.ceil(hi + 0.5)))
                for y in range(y_int_lo, y_int_hi + 1):
                    # Distance from pixel center y to segment [lo, hi]
                    if y < lo:
                        d = lo - y
                    elif y > hi:
                        d = y - hi
                    else:
                        d = 0.0
                    if d < 1.05:
                        val = strength * (1.0 - d / 1.05)
                        if val > buf[y][x]:
                            buf[y][x] = val
                y_prev = yk

            # Bright sub-pixel anti-aliased pendulum bob
            y_cur = bob_y(x, u)
            y_int_lo = max(0, int(math.floor(y_cur - 1.15)))
            y_int_hi = min(ROWS - 1, int(math.ceil(y_cur + 1.15)))
            for y in range(y_int_lo, y_int_hi + 1):
                d = abs(y - y_cur)
                if d < 1.18:
                    w = 1.0 - d / 1.18
                    val = 1.08 * (w * (1.35 - 0.35 * w))
                    if val > buf[y][x]:
                        buf[y][x] = val

        grids.append(_quantize_buf(buf, t1=0.16, t2=0.42, t3=0.72))

    return ("pendulum_wave.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 10. Black Hole Accretion Disk
# ---------------------------------------------------------------------------


def make_black_hole() -> tuple[str, list[list[list[int]]], int]:
    """Swirling accretion disk around a stark dark central event horizon."""
    rng = random.Random(20261010)
    n_frames = 168
    duration_ms = FPS_DURATION_MS
    cx, cy = 21.5, 5.0
    tilt = -0.10
    cos_t = math.cos(tilt)
    sin_t = math.sin(tilt)

    # Sparse background stars outside the disk halo
    stars = []
    while len(stars) < 18:
        sx = rng.randrange(COLS)
        sy = rng.randrange(ROWS)
        dx = sx - cx
        dy = sy - cy
        if (dx / 14.0) ** 2 + (dy / 4.2) ** 2 > 1.0:
            stars.append((sx, sy, rng.uniform(0.0, 2.0 * math.pi)))

    # Precompute static polar coordinates for all 44x11 pixels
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
            disk_r = math.sqrt((rx / 21.0) ** 2 + (ry / 2.85) ** 2)
            disk_in = math.sqrt((rx / 4.55) ** 2 + (ry / 1.35) ** 2)
            ang_d = math.atan2(ry * 4.2, rx)
            beaming = -dx / 4.8
            doppler = 0.22 * (-rx / 21.0)
            row_g.append((dx, dy, eh_r, lens_r, ang_l, ang_p, disk_r, disk_in, ang_d, beaming, doppler))
        geom.append(row_g)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        phase = 2.0 * math.pi * f / n_frames
        buf = _blank_fbuf()

        # Softly twinkling distant stardust in deep space corners
        for sx, sy, sp in stars:
            tw = math.sin(phase * 3.0 + sp)
            if tw > 0.30:
                buf[sy][sx] = 0.14 + 0.26 * ((tw - 0.30) / 0.70)

        for y in range(ROWS):
            row_g = geom[y]
            brow = buf[y]
            for x in range(COLS):
                dx, dy, eh_r, lens_r, ang_l, ang_p, disk_r, disk_in, ang_d, beaming, doppler = row_g[x]

                # Event horizon void stays strictly dark 0
                if eh_r < 1.0:
                    brow[x] = 0.0
                    continue

                val = brow[x]

                # Gravitational lensing arch curving smoothly over top & bottom
                if 0.84 <= lens_r <= 1.28 and abs(dx) < 7.0 and abs(dy) >= 1.40:
                    arch_w = _clamp01(1.0 - abs(lens_r - 1.05) / 0.24)
                    swirl_l = 0.5 + 0.5 * math.cos(2.0 * ang_l - phase * 3.0)
                    l_val = arch_w * (0.28 + 0.42 * swirl_l)
                    if l_val > val:
                        val = l_val

                # Crisp thin photon ring immediately framing the event horizon
                # Doppler beamed brighter on the approaching left limb
                if 1.0 <= eh_r <= 1.38:
                    ring_w = _clamp01(1.0 - (eh_r - 1.0) / 0.38)
                    ring_mod = 0.5 + 0.5 * math.cos(2.0 * ang_p - phase * 2.0)
                    p_val = (0.52 + 0.32 * ring_mod + 0.28 * beaming) * (0.72 + 0.28 * ring_w)
                    if p_val > val:
                        val = p_val

                # Tilted wide swirling accretion disk (2 symmetric spiral arms)
                if disk_in >= 0.90 and disk_r <= 1.04:
                    twist = 2.0 * ang_d - 3.0 * disk_r + phase * 3.0
                    spiral = 0.5 + 0.5 * math.cos(twist)
                    radial_fade = 1.0 - 0.65 * (disk_r**1.15)
                    outer_soft = _clamp01((1.04 - disk_r) / 0.16)
                    d_val = ((0.30 + 0.72 * spiral) * radial_fade + doppler) * outer_soft
                    if d_val > val:
                        val = d_val

                brow[x] = val

        g = _quantize_buf(buf, t1=0.17, t2=0.40, t3=0.66)

        # Ensure the deepest inner center stays stark dark 0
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
