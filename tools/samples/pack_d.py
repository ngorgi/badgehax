"""Pack D: Arcade, Sci-Fi & Cyberpunk — 10 silky-smooth 4-bit (16-level, 0..15)
looping 44x11 LED badge animations (pure Python stdlib only).

All generators return ``(filename, grids, duration_ms)`` where:
  - ``filename`` is a ``.gif`` name
  - ``grids`` is a list of 124..128 frames, each an 11x44 list of lists of ints
    strictly in ``0..15``
  - ``duration_ms`` is ``17..24`` (fits 4-bit G16A flash budgets cleanly)
"""

from __future__ import annotations

import math
import random

COLS = 44
ROWS = 11
TARGET_MS = 17
MAX_LVL = 63


def blank_grid() -> list[list[int]]:
    """Return an 11x44 grid filled with 0s (grid[y][x])."""
    return [[0] * COLS for _ in range(ROWS)]


def _blank_float() -> list[list[float]]:
    return [[0.0] * COLS for _ in range(ROWS)]


def _fset_max(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > buf[y][x]:
        buf[y][x] = 1.0 if val > 1.0 else val


def _fadd(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > 0.0:
        nv = buf[y][x] + val
        buf[y][x] = 1.0 if nv > 1.0 else nv


def _quantize16(buf: list[list[float]], gamma: float = 1.0) -> list[list[int]]:
    """Convert a float buffer [0..1] into a smooth 16-level {0..15} grid."""
    out = blank_grid()
    for y in range(ROWS):
        src = buf[y]
        dst = out[y]
        for x in range(COLS):
            v = src[x]
            if v <= 0.002:
                continue
            if v >= 1.0:
                dst[x] = MAX_LVL
            else:
                if gamma != 1.0:
                    v = v ** gamma
                q = int(round(v * MAX_LVL))
                if q > MAX_LVL:
                    q = MAX_LVL
                elif q < 0:
                    q = 0
                dst[x] = q
    return out


def _splat_soft(
    buf: list[list[float]],
    x: float,
    y: float,
    val: float,
    radius: float = 1.25,
    softness: float = 1.0,
) -> None:
    """Sub-pixel smooth radial splat with continuous 16-level falloff."""
    if val <= 0.0:
        return
    r_ceil = int(math.ceil(radius))
    ix0 = max(0, int(math.floor(x)) - r_ceil)
    ix1 = min(COLS - 1, int(math.ceil(x)) + r_ceil)
    iy0 = max(0, int(math.floor(y)) - r_ceil)
    iy1 = min(ROWS - 1, int(math.ceil(y)) + r_ceil)
    inv_r = 1.0 / radius
    for py in range(iy0, iy1 + 1):
        dy = py - y
        for px in range(ix0, ix1 + 1):
            dx = px - x
            d = math.hypot(dx, dy) * inv_r
            if d < 1.0:
                t = 1.0 - d
                if softness == 1.0:
                    w = t * t * (3.0 - 2.0 * t)
                else:
                    w = t ** softness
                _fset_max(buf, px, py, val * w)


def _splat_glow(
    buf: list[list[float]],
    x: float,
    y: float,
    val: float,
    radius: float = 2.4,
    power: float = 2.2,
) -> None:
    """Additive soft bloom for flashes, halos, explosions, and beams."""
    if val <= 0.0:
        return
    r_ceil = int(math.ceil(radius))
    ix0 = max(0, int(math.floor(x)) - r_ceil)
    ix1 = min(COLS - 1, int(math.ceil(x)) + r_ceil)
    iy0 = max(0, int(math.floor(y)) - r_ceil)
    iy1 = min(ROWS - 1, int(math.ceil(y)) + r_ceil)
    inv_r = 1.0 / radius
    for py in range(iy0, iy1 + 1):
        dy = py - y
        for px in range(ix0, ix1 + 1):
            dx = px - x
            d = math.hypot(dx, dy) * inv_r
            if d < 1.0:
                _fadd(buf, px, py, val * ((1.0 - d) ** power))


def _splat_bilinear(buf: list[list[float]], px: float, py: float, val: float) -> None:
    """Razor-sharp sub-pixel bilinear scatter for crisp anti-aliased dots/lines."""
    if val <= 0.0:
        return
    fx = math.floor(px)
    fy = math.floor(py)
    tx = px - fx
    ty = py - fy
    _fset_max(buf, fx, fy, val * (1.0 - tx) * (1.0 - ty))
    _fset_max(buf, fx + 1, fy, val * tx * (1.0 - ty))
    _fset_max(buf, fx, fy + 1, val * (1.0 - tx) * ty)
    _fset_max(buf, fx + 1, fy + 1, val * tx * ty)


def _draw_line_f(
    buf: list[list[float]],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    v0: float,
    v1: float | None = None,
    thickness: float = 0.85,
) -> None:
    """Anti-aliased sub-pixel line segment with optional intensity gradient."""
    if v1 is None:
        v1 = v0
    dist = math.hypot(x1 - x0, y1 - y0)
    steps = max(1, int(math.ceil(dist * 3.0)))
    for i in range(steps + 1):
        t = i / steps
        px = x0 + (x1 - x0) * t
        py = y0 + (y1 - y0) * t
        val = v0 + (v1 - v0) * t
        if thickness <= 0.85:
            _splat_bilinear(buf, px, py, val)
        else:
            _splat_soft(buf, px, py, val, thickness)


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _ease_in_out(t: float) -> float:
    t = _clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


# ---------------------------------------------------------------------------
# 1. Space Invaders
# ---------------------------------------------------------------------------
def make_space_invaders() -> tuple[str, list[list[list[int]]], int]:
    """Marching squad of classic mini aliens with glowing eyes while a defender
    glides below firing laser bolts and detonating glowing shaded bursts."""
    rng = random.Random(401)
    n_frames = 128
    duration_ms = 24

    # Classic mini-alien archetypes (5x3 and 5x2) with continuous float shading
    squid_a = (
        (0.0, 0.72, 0.0, 0.72, 0.0),
        (0.64, 1.00, 0.68, 1.00, 0.64),
        (0.0, 0.42, 0.0, 0.42, 0.0),
    )
    squid_b = (
        (0.0, 0.72, 0.0, 0.72, 0.0),
        (0.64, 1.00, 0.68, 1.00, 0.64),
        (0.42, 0.0, 0.46, 0.0, 0.42),
    )
    crab_a = (
        (0.62, 1.00, 0.66, 1.00, 0.62),
        (0.40, 0.0, 0.56, 0.0, 0.40),
    )
    crab_b = (
        (0.62, 1.00, 0.66, 1.00, 0.62),
        (0.0, 0.44, 0.0, 0.44, 0.0),
    )

    # Multi-depth twinkling starfield
    stars = [
        (rng.uniform(0.0, COLS - 1.0), rng.uniform(0.0, 8.2), rng.uniform(0.0, math.tau), rng.uniform(0.14, 0.42))
        for _ in range(16)
    ]

    # Formation: 5 top squids + 4 staggered bottom crabs = 9 aliens
    aliens = []
    for i in range(5):
        aliens.append({"kind": "squid", "bx": i * 7.0, "by": 0.0, "id": i})
    for i in range(4):
        aliens.append({"kind": "crab", "bx": i * 7.0 + 3.0, "by": 4.0, "id": 5 + i})

    # Smooth horizontal march across ~10.2 columns, 2 sweeps per loop
    def march_x(f: int) -> float:
        phase = (f / n_frames) * 2.0 * math.tau + 0.08
        return 5.5 + 5.1 * math.cos(phase)

    def march_y(f: int) -> float:
        phase = (f / n_frames) * 2.0 * math.tau
        return 0.42 * (0.5 - 0.5 * math.cos(phase * 2.0))

    # Scheduled hits: (alien_id, hit_frame, respawn_start)
    # Respawn completes cleanly before n_frames so f=0 is intact.
    events = [
        (6, 16, 100),
        (1, 31, 104),
        (7, 46, 108),
        (3, 62, 111),
        (5, 77, 114),
        (2, 91, 117),
    ]
    fire_lead = 9

    def alien_center(a: dict, f: int) -> tuple[float, float]:
        mx = march_x(f)
        my = march_y(f)
        h = 3.0 if a["kind"] == "squid" else 2.0
        return mx + a["bx"] + 2.0, my + a["by"] + h * 0.5

    shots = []
    for aid, hf, rf in events:
        tx, ty = alien_center(aliens[aid], hf)
        shots.append({"aid": aid, "sf": hf - fire_lead, "hf": hf, "rf": rf, "fx": tx, "ty": ty})

    def defender_x(f: int) -> float:
        wps = [(0, 21.5)]
        for s in shots:
            wps.append((s["sf"], s["fx"]))
        wps.append((n_frames, 21.5))
        for i in range(len(wps) - 1):
            f0, x0 = wps[i]
            f1, x1 = wps[i + 1]
            if f0 <= f <= f1:
                t = (f - f0) / max(1, f1 - f0)
                return x0 + (x1 - x0) * _ease_in_out(t)
        return 21.5

    burst_sparks = []
    for _ in events:
        sp = []
        for k in range(12):
            ang = k * (math.tau / 12.0) + rng.uniform(-0.20, 0.20)
            spd = rng.uniform(0.24, 0.54)
            sp.append((math.cos(ang) * spd, math.sin(ang) * spd * 0.72, rng.uniform(0.75, 1.0)))
        burst_sparks.append(sp)

    enemy_drops = [(0, 36, 12), (4, 68, 12), (8, 96, 12)]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames
        mx = march_x(f)
        my = march_y(f)

        # Twinkling deep-space starfield with soft halo
        for idx_s, (sx, sy, sp, base_b) in enumerate(stars):
            harm = 3.0 + (idx_s % 5)
            tw = 0.5 + 0.5 * math.sin(math.tau * u * harm + sp)
            b = base_b * (0.28 + 0.72 * tw)
            _splat_bilinear(buf, sx, sy, b)
            if tw > 0.65:
                _splat_glow(buf, sx, sy, 0.14 * (tw - 0.65) / 0.35, 1.4, power=2.4)

        # Alien status lookup
        status: dict[int, tuple[str, int]] = {}
        for aid, hf, rf in events:
            if hf <= f < rf:
                status[aid] = ("dead", f - hf)
            elif rf <= f < rf + 8:
                status[aid] = ("spawn", f - rf)

        leg_toggle = (f // 6) % 2 == 1
        eye_pulse = 0.88 + 0.12 * math.sin(math.tau * u * 10.0)
        for a in aliens:
            st, dt = status.get(a["id"], ("alive", 0))
            if st == "dead":
                continue
            sprite = (squid_b if leg_toggle else squid_a) if a["kind"] == "squid" else (crab_b if leg_toggle else crab_a)
            bob = 0.18 * math.sin(math.tau * u * 4.0 + a["id"] * 0.9)
            ax = mx + a["bx"]
            ay = my + a["by"] + bob

            spawn_alpha = 1.0
            if st == "spawn":
                spawn_alpha = _clamp(dt / 7.0, 0.12, 1.0)
                scan_y = ay + (1.0 - spawn_alpha) * 2.1
                _draw_line_f(buf, ax - 0.2, scan_y, ax + 4.2, scan_y, 0.92 * (1.0 - spawn_alpha * 0.45), thickness=0.8)
                _splat_glow(buf, ax + 2.0, scan_y, 0.28 * (1.0 - spawn_alpha), 2.2, power=2.0)

            for r_idx, row in enumerate(sprite):
                for c_idx, val in enumerate(row):
                    if val <= 0.0:
                        continue
                    px = ax + c_idx
                    py = ay + r_idx
                    if val >= 0.99:
                        lv = eye_pulse * spawn_alpha
                        _splat_bilinear(buf, px, py, lv)
                        _splat_glow(buf, px, py, 0.22 * lv, 1.45, power=2.2)
                    else:
                        lv = val * spawn_alpha
                        if st == "spawn" and dt < 2:
                            lv = min(1.0, lv + 0.35)
                        _splat_bilinear(buf, px, py, lv)

        # Enemy drop bolts with soft fading trails
        for aid, df0, dur in enemy_drops:
            dt = f - df0
            if 0 <= dt < dur:
                ax, ay = alien_center(aliens[aid], df0)
                by = ay + 0.8 + (dt / dur) * 8.6
                _draw_line_f(buf, ax, by - 2.2, ax, by, 0.06, 0.86, thickness=0.75)
                _splat_glow(buf, ax, by, 0.28, 1.35, power=2.2)

        # Player laser bolts with bright core & soft bloom trail
        for s in shots:
            if s["sf"] <= f < s["hf"]:
                t = (f - s["sf"]) / max(1, s["hf"] - s["sf"])
                ly = 8.4 + (s["ty"] - 8.4) * t
                lx = s["fx"]
                _draw_line_f(buf, lx, ly + 2.6, lx, ly, 0.08, 1.0, thickness=0.75)
                _splat_glow(buf, lx, ly, 0.42, 1.8, power=2.1)

        # Shaded multi-stage alien explosions (flash + ring + smoke + sparks)
        for idx, s in enumerate(shots):
            dt = f - s["hf"]
            if 0 <= dt <= 12:
                et = dt / 12.0
                cx, cy = s["fx"], s["ty"]
                # Hot expanding core flash
                if et < 0.35:
                    fl = 1.0 - et / 0.35
                    _splat_glow(buf, cx, cy, 0.92 * fl, 2.2 + et * 5.0, power=1.7)
                    _splat_soft(buf, cx, cy, 1.0, 1.45 + et * 1.4)
                else:
                    # Fading smoke ember core
                    sm = (1.0 - (et - 0.35) / 0.65)
                    _splat_glow(buf, cx, cy, 0.32 * sm, 2.6 + et * 2.5, power=2.0)
                # Expanding soft shock ring
                ring_r = 0.8 + et * 3.8
                ring_v = (1.0 - et) * 0.68
                for k in range(20):
                    a = math.tau * k / 20.0
                    _splat_soft(buf, cx + math.cos(a) * ring_r * 1.25, cy + math.sin(a) * ring_r * 0.78, ring_v, 0.88)
                # Flying shaded sparks with tiny tails
                fade = (1.0 - et) ** 1.15
                for vx, vy, sb in burst_sparks[idx]:
                    sx = cx + vx * (dt + 0.9)
                    sy = cy + vy * (dt + 0.9)
                    tx = cx + vx * max(0.0, dt - 0.8)
                    ty = cy + vy * max(0.0, dt - 0.8)
                    _draw_line_f(buf, tx, ty, sx, sy, 0.12 * fade * sb, fade * sb, thickness=0.72)

        # Defender ship with metallic shading, exhaust shimmer & pulsing beacons
        dx = defender_x(f) + 0.42 * math.sin(math.tau * u * 6.0)
        thr = 0.18 + 0.38 * (0.5 + 0.5 * math.sin(math.tau * u * 18.0))
        _splat_glow(buf, dx, 10.65, thr, 1.55, power=2.0)
        # Beveled hull wings
        _draw_line_f(buf, dx - 2.2, 9.95, dx + 2.2, 9.95, 0.42, 0.42, thickness=0.80)
        _draw_line_f(buf, dx - 1.4, 9.90, dx + 1.4, 9.90, 0.72, 0.72, thickness=0.82)
        _splat_soft(buf, dx, 9.85, 0.98, 1.05)
        # Nose cannon
        _splat_soft(buf, dx, 8.92, 1.0, 0.92)
        # Outer pulsing wing-tip beacons
        wing_pulse = 0.14 + 0.86 * (0.5 + 0.5 * math.sin(math.tau * u * 14.0 + 0.9))
        _splat_soft(buf, dx - 2.4, 10.0, wing_pulse, 0.92)
        _splat_soft(buf, dx + 2.4, 10.0, wing_pulse, 0.92)
        _splat_glow(buf, dx - 2.4, 10.0, 0.24 * wing_pulse, 1.5, power=2.2)
        _splat_glow(buf, dx + 2.4, 10.0, 0.24 * wing_pulse, 1.5, power=2.2)

        # Muzzle flash on firing
        for s in shots:
            dt = f - s["sf"]
            if 0 <= dt <= 2:
                mf = 1.0 - dt * 0.32
                _splat_glow(buf, dx, 8.35, 0.72 * mf, 2.2, power=1.9)
                _splat_soft(buf, dx, 8.35, mf, 1.05)

        grids.append(_quantize16(buf))

    return ("space_invaders.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 2. Warp Hyperspace
# ---------------------------------------------------------------------------
def make_warp_hyperspace() -> tuple[str, list[list[list[int]]], int]:
    """Full-throttle hyperspace jump with continuous-gradient radial streaks
    accelerating outward from a glowing pulsing singularity."""
    rng = random.Random(402)
    n_frames = 124
    duration_ms = TARGET_MS
    cx, cy = (COLS - 1) * 0.5, (ROWS - 1) * 0.5

    # 58 golden-angle warp rays biased horizontally for 44x11 aspect
    stars = []
    for i in range(58):
        ang = (i * 2.399963229728653) + rng.uniform(-0.08, 0.08)
        phase = rng.random()
        speed_mult = 1 if i % 4 != 0 else 2
        dir_x = math.cos(ang) * 2.35
        dir_y = math.sin(ang) * 0.95
        bright = rng.uniform(0.76, 1.0)
        stars.append((dir_x, dir_y, phase, speed_mult, bright))

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames

        surge = 0.5 + 0.5 * math.sin(math.tau * u * 2.0)
        flash = math.pow(max(0.0, math.sin(math.tau * u * 2.0 - 0.5)), 6.0)

        # Subtle outer-to-center deep-space vignette aura around singularity
        for y in range(ROWS):
            dy = (y - cy) / 5.5
            for x in range(COLS):
                dx = (x - cx) / 22.0
                d = math.hypot(dx, dy)
                if d < 1.15:
                    aura = (0.14 + 0.14 * surge + 0.24 * flash) * math.exp(-d * d * 3.8)
                    _fadd(buf, x, y, aura)

        # Glowing warp singularity core at center
        _splat_glow(buf, cx, cy, 0.34 + 0.24 * surge + 0.52 * flash, 2.8 + 2.2 * flash, power=1.9)
        _splat_soft(buf, cx, cy, 0.52 + 0.22 * surge + 0.36 * flash, 1.45 + 0.5 * flash)

        # Two expanding elliptical hyperspace shock rings
        for ring_idx in range(2):
            ring_p = (u * 2.0 + ring_idx * 0.5) % 1.0
            if ring_p < 0.80:
                rp = ring_p / 0.80
                rrx = 1.4 + rp * 23.5
                rry = 0.65 + rp * 6.4
                fade = math.sin(math.pi * rp)
                ring_val = fade * (0.28 + 0.26 * flash)
                if ring_val > 0.04:
                    for k in range(52):
                        a = math.tau * k / 52.0
                        _splat_soft(buf, cx + math.cos(a) * rrx, cy + math.sin(a) * rry, ring_val, 0.92)

        # Exponentially accelerating radial streaks with smooth tail->head gradient
        k_exp = 3.85
        exp_norm = math.exp(k_exp) - 1.0
        for dir_x, dir_y, phase, speed_mult, bright in stars:
            t = (phase + u * speed_mult) % 1.0
            r_head = 0.65 + 13.0 * ((math.exp(k_exp * t) - 1.0) / exp_norm)
            streak = 0.35 + 6.8 * (t * t) * (0.85 + 0.45 * surge)
            r_tail = max(0.30, r_head - streak)

            x0 = cx + dir_x * r_tail
            y0 = cy + dir_y * r_tail
            x1 = cx + dir_x * r_head
            y1 = cy + dir_y * r_head

            head_val = min(1.0, (0.14 + 0.96 * math.pow(t, 0.55)) * bright + 0.22 * flash)
            tail_val = min(head_val, 0.04 + 0.22 * t)
            if t < 0.18:
                _splat_soft(buf, x1, y1, head_val, 0.92)
            else:
                _draw_line_f(buf, x0, y0, x1, y1, tail_val, head_val, thickness=0.78)
                if head_val > 0.48:
                    _splat_glow(buf, x1, y1, 0.34 * head_val, 1.55, power=2.2)

        grids.append(_quantize16(buf))

    return ("warp_hyperspace.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 3. Cyber City
# ---------------------------------------------------------------------------
def make_cyber_city() -> tuple[str, list[list[list[int]]], int]:
    """Scrolling cyberpunk skyline with atmospheric neon haze, parallax
    skyscrapers, glowing windows, and flying-car light trails."""
    rng = random.Random(403)
    n_frames = 128
    duration_ms = 22

    # Far skyline (world width = 44, scrolls 1x over loop)
    far_w = COLS
    far_heights = [0] * far_w
    far_beacons = []
    x = 0
    while x < far_w:
        bw = rng.randint(3, 6)
        bh = rng.randint(5, 8)
        for k in range(bw):
            far_heights[(x + k) % far_w] = bh
        if rng.random() < 0.7:
            far_beacons.append(((x + bw // 2) % far_w, ROWS - bh - 1, rng.uniform(0.0, math.tau)))
        x += bw

    # Mid skyline (world width = 44, scrolls 2x over loop)
    mid_w = COLS
    mid_buildings = []
    x = 0
    while x < mid_w:
        bw = min(rng.randint(3, 5), mid_w - x)
        if mid_w - (x + bw) <= 2:
            gap = mid_w - (x + bw)
        else:
            gap = rng.randint(1, 2)
        bh = rng.randint(3, 6)
        top_y = ROWS - bh
        neon_rim = rng.random() < 0.72
        windows = []
        for wy in range(top_y + 1, ROWS):
            for wx in range(x + 1, x + bw - 1):
                if rng.random() < 0.70:
                    windows.append((wx, wy, rng.uniform(0.0, math.tau), rng.random() < 0.35, rng.uniform(0.62, 1.0)))
        if bw >= 3:
            mid_buildings.append((x, bw, top_y, neon_rim, windows))
        x += bw + gap

    stars = [
        (rng.randint(0, COLS - 1), rng.uniform(0.0, 2.5), rng.uniform(0.0, math.tau), rng.uniform(0.18, 0.44))
        for _ in range(10)
    ]

    cars = [
        {"y": 1.6, "speed_wraps": 3, "dir": 1, "phase": 0.08, "len": 6.2, "lvl": 1.00},
        {"y": 2.9, "speed_wraps": 4, "dir": -1, "phase": 0.52, "len": 6.8, "lvl": 0.96},
        {"y": 4.3, "speed_wraps": 2, "dir": 1, "phase": 0.31, "len": 5.4, "lvl": 0.90},
        {"y": 5.7, "speed_wraps": 4, "dir": -1, "phase": 0.77, "len": 7.4, "lvl": 1.00},
        {"y": 7.5, "speed_wraps": 3, "dir": 1, "phase": 0.64, "len": 5.6, "lvl": 0.94},
    ]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames
        haze_pulse = 0.85 + 0.15 * math.sin(math.tau * u * 2.0)

        # Atmospheric neon city-glow sky gradient (row 0 dark -> lower sky misty)
        for row in range(ROWS):
            t_y = row / (ROWS - 1.0)
            sky = 0.14 * (t_y ** 2.1) * haze_pulse
            if sky > 0.01:
                for col in range(COLS):
                    wave = 0.82 + 0.18 * math.sin(col * 0.25 + u * math.tau * 1.0)
                    _fset_max(buf, col, row, sky * wave)

        # Twinkling stars drifting slowly
        for sx, sy, sp, sb in stars:
            px = (sx - u * 44.0) % COLS
            tw = 0.5 + 0.5 * math.sin(math.tau * u * 3.0 + sp)
            _splat_bilinear(buf, px, sy, sb * (0.25 + 0.75 * tw))

        # Far parallax skyline with vertical shading gradient
        far_off = u * far_w
        for col in range(COLS):
            src = (col + far_off) % far_w
            i0 = int(math.floor(src)) % far_w
            i1 = (i0 + 1) % far_w
            frac = src - math.floor(src)
            for row in range(ROWS):
                h0 = 1.0 if row >= ROWS - far_heights[i0] else 0.0
                h1 = 1.0 if row >= ROWS - far_heights[i1] else 0.0
                cov = h0 * (1.0 - frac) + h1 * frac
                if cov > 0.04:
                    bh_max = max(far_heights[i0], far_heights[i1], 1)
                    top = ROWS - bh_max
                    g = 1.0 - _clamp((row - top) / max(1.0, bh_max), 0.0, 1.0)
                    _fset_max(buf, col, row, (0.14 + 0.18 * g) * cov)

        # Far rooftop blinking beacons with soft glow halo
        for bx, by, bp in far_beacons:
            sx = (bx - far_off) % far_w
            pulse = 0.22 + 0.78 * (0.5 + 0.5 * math.sin(math.tau * u * 4.0 + bp))
            _splat_soft(buf, sx, by, 0.90 * pulse, 0.88)
            _splat_glow(buf, sx, by, 0.36 * pulse, 1.85, power=2.2)

        def draw_car(c: dict) -> None:
            span = COLS + c["len"] + 8.0
            if c["dir"] > 0:
                hx = ((c["phase"] + u * c["speed_wraps"]) % 1.0) * span - c["len"] - 4.0
                tx = hx - c["len"]
            else:
                hx = COLS + c["len"] + 4.0 - ((c["phase"] + u * c["speed_wraps"]) % 1.0) * span
                tx = hx + c["len"]
            _draw_line_f(buf, tx, c["y"], hx, c["y"], 0.04, c["lvl"], thickness=0.78)
            _splat_soft(buf, hx, c["y"], 1.0, 0.95)
            _splat_glow(buf, hx, c["y"], 0.42, 1.75, power=2.1)

        # Mid-layer flying cars behind/between towers
        for c in cars:
            if c["y"] < 5.0:
                draw_car(c)

        # Mid parallax skyline with shaded facades, neon rims & twinkling windows
        mid_off = u * mid_w * 2.0
        for bx, bw, top_y, neon_rim, windows in mid_buildings:
            sx0 = (bx - mid_off) % mid_w
            bh = max(1, ROWS - top_y)
            for lx in range(bw):
                px = (sx0 + lx) % COLS
                ix0 = int(math.floor(px))
                ix1 = (ix0 + 1) % COLS
                frac = px - math.floor(px)
                side_shade = 0.90 if lx == 0 or lx == bw - 1 else 1.0
                for row in range(top_y, ROWS):
                    rt = (row - top_y) / bh
                    base_val = (0.56 - 0.24 * rt) * side_shade
                    if row == top_y and neon_rim:
                        base_val = 0.78
                    if lx == 0:
                        _fset_max(buf, ix0, row, base_val * (1.0 - frac * 0.65))
                        _fset_max(buf, ix1, row, base_val * frac)
                    elif lx == bw - 1:
                        _fset_max(buf, ix0, row, base_val)
                        _fset_max(buf, ix1, row, base_val * frac)
                    else:
                        _fset_max(buf, ix0, row, base_val)
                        if frac > 0.2:
                            _fset_max(buf, ix1, row, base_val)

            # Twinkling neon windows with subtle glow bleed
            for wx, wy, wp, blink, wb in windows:
                wpx = (wx - mid_off) % COLS
                tw = 0.5 + 0.5 * math.sin(math.tau * u * (5.0 if blink else 2.0) + wp)
                ix = int(round(wpx)) % COLS
                if tw > 0.34:
                    wval = wb * (0.48 + 0.52 * tw)
                    buf[wy][ix] = max(buf[wy][ix], min(1.0, wval))
                    _splat_glow(buf, ix, wy, 0.14 * tw, 1.35, power=2.4)
                else:
                    buf[wy][ix] = min(buf[wy][ix], 0.16)

        # Low-altitude foreground flying cars
        for c in cars:
            if c["y"] >= 5.0:
                draw_car(c)

        grids.append(_quantize16(buf))

    return ("cyber_city.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 4. Pong Rally
# ---------------------------------------------------------------------------
def make_pong_rally() -> tuple[str, list[list[list[int]]], int]:
    """Fast, silky AI-vs-AI Pong rally with glowing shaded paddles, sub-pixel
    ball, tapered comet trail, and radial paddle impact ripples."""
    n_frames = 126
    duration_ms = 24

    y_min, y_max = 0.45, 9.55
    span = y_max - y_min

    def fold_y(y_raw: float) -> float:
        m = (y_raw - y_min) % (2.0 * span)
        return y_min + (m if m <= span else 2.0 * span - m)

    # 6 paddle hits forming an exact seamless closed rally
    hits = [
        (0, "L", 5.0),
        (21, "R", 2.1),
        (42, "L", 8.0),
        (63, "R", 6.6),
        (84, "L", 1.8),
        (105, "R", 7.6),
        (126, "L", 5.0),
    ]
    leg_dy = [14.2, -11.8, 16.8, -13.2, 14.6, -11.6]
    x_left, x_right = 2.2, COLS - 3.2

    exact_legs = []
    for i in range(len(hits) - 1):
        f0, s0, y0 = hits[i]
        f1, _s1, _ = hits[i + 1]
        y_target_folded = hits[i + 1][2]
        desired = y0 + leg_dy[i]
        best_y = desired
        best_err = 999.0
        for k in range(-3, 4):
            for sign in (1.0, -1.0):
                if sign > 0:
                    cand = y_min + (y_target_folded - y_min) + k * 2.0 * span
                else:
                    cand = y_min + (2.0 * span - (y_target_folded - y_min)) + k * 2.0 * span
                err = abs(cand - desired)
                if err < best_err:
                    best_err = err
                    best_y = cand
        exact_legs.append((f0, f1, s0, y0, best_y))

    def ball_pos_exact(ft: float) -> tuple[float, float]:
        ff = ft % n_frames
        for f0, f1, s0, y0, y1 in exact_legs:
            if f0 <= ff <= f1:
                t = (ff - f0) / (f1 - f0)
                bx = x_left + (x_right - x_left) * t if s0 == "L" else x_right - (x_right - x_left) * t
                by = fold_y(y0 + (y1 - y0) * t)
                return bx, by
        return x_left, hits[0][2]

    def paddle_y(f: int, side: str) -> float:
        pts = [(hf, hy) for hf, hs, hy in hits[:-1] if hs == side]
        ext = [(hf - n_frames, hy) for hf, hy in pts] + pts + [(hf + n_frames, hy) for hf, hy in pts]
        for i in range(len(ext) - 1):
            f0, y0 = ext[i]
            f1, y1 = ext[i + 1]
            if f0 <= f <= f1:
                t = (f - f0) / (f1 - f0)
                e = _ease_in_out(t)
                _, cur_by = ball_pos_exact(f)
                drift = 0.30 * (cur_by - (y0 + (y1 - y0) * e)) * math.sin(math.pi * t)
                return _clamp(y0 + (y1 - y0) * e + drift, 1.35, 8.65)
        return 5.0

    hit_events = [(hf, hs, hy) for hf, hs, hy in hits[:-1]]
    cx, cy = (COLS - 1) * 0.5, (ROWS - 1) * 0.5

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames
        bx, by = ball_pos_exact(f)

        # Subtle arena radial backlight following the ball softly
        _splat_glow(buf, bx, by, 0.14, 7.5, power=2.2)

        # Soft breathing dashed center net
        net_pulse = 0.14 + 0.08 * math.sin(math.tau * u * 3.0)
        for ny in range(0, ROWS):
            nv = net_pulse if ny % 2 == 0 else net_pulse * 0.28
            _fset_max(buf, 21, ny, nv)
            _fset_max(buf, 22, ny, nv * 0.72)

        # Subtle court top/bottom edge rail shimmer
        for ex in range(0, COLS, 2):
            d = abs(ex - cx) / 22.0
            rail = 0.07 + 0.07 * (1.0 - d)
            _fset_max(buf, ex, 0, rail)
            _fset_max(buf, ex, ROWS - 1, rail)

        # Left and right glowing beveled paddles with impact ripples
        ly = paddle_y(f, "L")
        ry = paddle_y(f, "R")
        for side, px, py in (("L", 1.0, ly), ("R", COLS - 2.0, ry)):
            glow = 0.0
            hit_dt = 99
            for hf, hs, _hy in hit_events:
                if hs == side:
                    dt = (f - hf) % n_frames
                    if dt <= 10:
                        g = 1.0 - dt / 10.0
                        if g > glow:
                            glow = g
                            hit_dt = dt

            _draw_line_f(buf, px, py - 1.35, px, py + 1.35, 0.38 + 0.32 * glow, 0.38 + 0.32 * glow, thickness=0.82)
            _draw_line_f(buf, px, py - 0.75, px, py + 0.75, 0.74 + 0.22 * glow, 0.74 + 0.22 * glow, thickness=0.85)
            _splat_soft(buf, px, py, 1.0, 0.98 + 0.32 * glow)
            _splat_glow(buf, px, py, 0.22 + 0.56 * glow, 2.2 + 2.2 * glow, power=2.0)

            if glow > 0.05:
                inward = 1.0 if side == "L" else -1.0
                spread = 0.9 + (hit_dt / 10.0) * 3.2
                for k in range(-3, 4):
                    ang = k * 0.32
                    rx = px + inward * math.cos(ang) * spread
                    ry_r = py + math.sin(ang) * spread * 0.85
                    _splat_soft(buf, rx, ry_r, 0.72 * (glow ** 1.1), 0.92)

        # Long silky tapered comet trail behind the ball
        trail_len = 16
        for k in range(trail_len, 0, -1):
            t = 1.0 - k / (trail_len + 1)
            tx, ty = ball_pos_exact(f - k * 0.42)
            _splat_soft(buf, tx, ty, 0.06 + 0.76 * (t ** 1.9), 0.65 + 0.32 * t)
            if t > 0.5:
                _splat_glow(buf, tx, ty, 0.16 * (t ** 2), 1.4, power=2.3)

        # White-hot ball core + soft bloom
        _splat_glow(buf, bx, by, 0.46, 2.1, power=2.0)
        _splat_soft(buf, bx, by, 1.0, 1.02)

        # Soft wall bounce shimmer
        if by < 1.15 or by > ROWS - 2.15:
            wy = 0.0 if by < 1.15 else ROWS - 1.0
            dist_w = by if by < 1.15 else (ROWS - 1.0 - by)
            wf = _clamp(1.0 - dist_w / 1.15, 0.0, 1.0)
            _splat_glow(buf, bx, wy, 0.56 * wf, 2.8, power=1.9)

        grids.append(_quantize16(buf))

    return ("pong_rally.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 5. Breakout
# ---------------------------------------------------------------------------
def make_breakout() -> tuple[str, list[list[list[int]]], int]:
    """Smooth Breakout arcade demo: glowing ball with tapered trail smashing
    bevel-shaded brick rows with sparks and a shimmering rebuild wave."""
    rng = random.Random(405)
    n_frames = 128
    duration_ms = 24

    brick_cols = 7
    brick_w = 5
    brick_gap = 1
    brick_x0 = 1
    row_lvls = [0.92, 0.60, 0.34]

    bricks = []
    for r in range(3):
        for c in range(brick_cols):
            bx = brick_x0 + c * (brick_w + brick_gap)
            bricks.append({
                "r": r,
                "c": c,
                "x": bx,
                "y": r,
                "lvl": row_lvls[r],
                "dead_at": None,
            })

    # Pre-simulate lively rally for frames 0..103 so plenty of bricks shatter
    sim_frames = 104
    bx, by = 22.0, 8.8
    vx, vy = 0.72, -0.56
    ball_trace: list[tuple[float, float]] = []
    paddle_trace: list[float] = []
    paddle_hits: list[int] = []
    spark_events: list[tuple[int, float, float, list[tuple[float, float, float]]]] = []

    px = bx
    paddle_y = 10.0

    for f in range(sim_frames):
        ball_trace.append((bx, by))
        px += (bx - px) * 0.30
        px = _clamp(px, 3.0, COLS - 4.0)
        paddle_trace.append(px)

        nx = bx + vx
        ny = by + vy

        if nx < 0.6:
            nx = 0.6 + (0.6 - nx)
            vx = abs(vx)
        elif nx > COLS - 1.6:
            nx = (COLS - 1.6) - (nx - (COLS - 1.6))
            vx = -abs(vx)

        if ny < 0.2:
            ny = 0.2 + (0.2 - ny)
            vy = abs(vy)

        hit_brick = None
        for b in bricks:
            if b["dead_at"] is not None:
                continue
            if (b["x"] - 0.55 <= nx <= b["x"] + brick_w - 0.45) and (b["y"] - 0.5 <= ny <= b["y"] + 0.6):
                hit_brick = b
                break

        if hit_brick is not None:
            hit_brick["dead_at"] = f
            if by > hit_brick["y"] + 0.55 or by < hit_brick["y"] - 0.45:
                vy = -vy
            else:
                vx = -vx
            sp = []
            for k in range(8):
                ang = k * (math.tau / 8.0) + rng.uniform(-0.22, 0.22)
                spd = rng.uniform(0.20, 0.48)
                sp.append((math.cos(ang) * spd, math.sin(ang) * spd * 0.72, rng.uniform(0.75, 1.0)))
            spark_events.append((f, hit_brick["x"] + 2.0, float(hit_brick["y"]), sp))

        if ny >= 9.2 and vy > 0:
            ny = 9.2
            vy = -abs(vy)
            offset = (nx - px) * 0.085
            vx = _clamp(vx + offset, -0.88, 0.88)
            if abs(vx) < 0.42:
                vx = 0.48 if vx >= 0 else -0.48
            vy = -_clamp(abs(vy) * 1.01, 0.46, 0.62)
            paddle_hits.append(f)
            spark_events.append((f, nx, 9.5, [(-0.28, -0.26, 0.9), (0.28, -0.26, 0.9), (0.0, -0.34, 1.0)]))

        bx, by = nx, ny

    # Smooth reset transition (frames 104..127)
    end_bx, end_by = ball_trace[-1]
    end_px = paddle_trace[-1]
    reset_len = n_frames - sim_frames
    for i in range(reset_len):
        t = (i + 1) / reset_len
        e = _ease_in_out(t)
        rx = end_bx + (22.0 - end_bx) * e
        ry = end_by + (8.8 - end_by) * e - math.sin(math.pi * t) * 2.2
        ry = _clamp(ry, 4.0, 9.1)
        ball_trace.append((rx, ry))
        paddle_trace.append(end_px + (22.0 - end_px) * e)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames

        # Bevel-shaded bricks with gentle ambient sheen wave
        for b in bricks:
            da = b["dead_at"]
            alive = True
            val = b["lvl"]
            mat_flash = 0.0
            if da is not None and f >= da:
                if f < sim_frames:
                    alive = False
                else:
                    wave_t = (f - sim_frames) / max(1, reset_len - 2)
                    thresh = (b["c"] + b["r"] * 0.42) / (brick_cols + 1.0)
                    if wave_t < thresh:
                        alive = False
                    elif wave_t < thresh + 0.22:
                        mat_flash = 1.0 - (wave_t - thresh) / 0.22
                        val = min(1.0, b["lvl"] + 0.65 * mat_flash)
            if alive:
                sheen = 0.08 * math.sin(math.tau * u * 2.0 - b["c"] * 0.55 - b["r"] * 0.4)
                for lx in range(brick_w):
                    edge = 0.78 if lx in (0, brick_w - 1) else (1.06 if lx == 2 else 0.94)
                    bv = _clamp(val * edge + sheen, 0.14, 1.0)
                    _fset_max(buf, b["x"] + lx, b["y"], bv)
                if mat_flash > 0.1:
                    _splat_glow(buf, b["x"] + 2.0, b["y"], 0.40 * mat_flash, 2.2, power=2.0)

        # Brick-break & paddle-bounce spark puffs + flash blooms
        for sf, sx, sy, sp in spark_events:
            dt = f - sf
            if 0 <= dt <= 10:
                et = dt / 10.0
                fade = (1.0 - et) ** 1.2
                if dt <= 3:
                    _splat_glow(buf, sx, sy, 0.62 * (1.0 - dt / 3.5), 2.4 + dt * 0.5, power=1.9)
                for svx, svy, sb in sp:
                    x_now = sx + svx * (dt + 0.7)
                    y_now = sy + svy * (dt + 0.7)
                    x_prev = sx + svx * max(0.0, dt - 0.8)
                    y_prev = sy + svy * max(0.0, dt - 0.8)
                    _draw_line_f(buf, x_prev, y_prev, x_now, y_now, 0.08 * fade * sb, fade * sb, thickness=0.72)

        # Tapered fading ball trail
        for k in range(12, 0, -1):
            t = 1.0 - k / 13.0
            tx, ty = ball_trace[(f - k) % n_frames]
            _splat_soft(buf, tx, ty, 0.06 + 0.68 * (t ** 1.8), 0.68 + 0.30 * t)
            if t > 0.55:
                _splat_glow(buf, tx, ty, 0.16 * (t * t), 1.4, power=2.2)

        # Glowing ball core + soft bloom
        cbx, cby = ball_trace[f]
        _splat_glow(buf, cbx, cby, 0.48, 2.2, power=2.0)
        _splat_soft(buf, cbx, cby, 1.0, 1.02)

        # Smooth beveled paddle with impact glow pulse
        cpx = paddle_trace[f]
        pglow = 0.0
        for hf in paddle_hits:
            dt = f - hf
            if 0 <= dt <= 8:
                pglow = max(pglow, 1.0 - dt / 8.0)
        _draw_line_f(buf, cpx - 2.9, paddle_y, cpx + 2.9, paddle_y, 0.36 + 0.25 * pglow, 0.36 + 0.25 * pglow, thickness=0.82)
        _draw_line_f(buf, cpx - 1.9, paddle_y, cpx + 1.9, paddle_y, 0.70 + 0.24 * pglow, 0.70 + 0.24 * pglow, thickness=0.84)
        _draw_line_f(buf, cpx - 0.9, paddle_y, cpx + 0.9, paddle_y, 0.98, 0.98, thickness=0.85)
        if pglow > 0.05:
            _splat_glow(buf, cpx, paddle_y - 0.3, 0.44 * pglow, 2.8, power=2.0)

        grids.append(_quantize16(buf))

    return ("breakout.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 6. Laser Grid (Outrun / Synthwave)
# ---------------------------------------------------------------------------
def make_laser_grid() -> tuple[str, list[list[list[int]]], int]:
    """Outrun/synthwave perspective floor grid rushing toward the viewer under
    a smoothly shaded pulsing retro horizon sun and atmospheric mist."""
    rng = random.Random(406)
    n_frames = 124
    duration_ms = TARGET_MS
    vx, vy = (COLS - 1) * 0.5, 4.0

    stars = []
    for _ in range(18):
        sx = rng.uniform(0.0, COLS - 1.0)
        sy = rng.uniform(0.0, 3.2)
        if abs(sx - vx) > 7.2:
            stars.append((sx, sy, rng.uniform(0.0, math.tau), rng.uniform(0.16, 0.46)))

    ray_x_bottoms = [-22.0 + i * 8.8 for i in range(11)]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames
        pulse = 0.5 + 0.5 * math.sin(math.tau * u * 2.0)

        # Twilight sky horizon mist gradient above horizon
        for y in range(0, 5):
            mist = 0.14 * ((y / 4.0) ** 1.8) * (0.85 + 0.15 * pulse)
            for x in range(COLS):
                dx = abs(x - vx) / (COLS * 0.5)
                _fset_max(buf, x, y, mist * (1.0 - 0.55 * dx))

        # Subtle perspective distance haze near horizon on floor
        for y in range(5, ROWS):
            hf = math.exp(-((y - 4.4) / 2.6) ** 2)
            for x in range(COLS):
                dx = abs(x - vx) / (COLS * 0.5)
                _fset_max(buf, x, y, 0.10 * hf * (1.0 - 0.5 * dx))

        # Twinkling stars flanking the sun
        for sx, sy, sp, sb in stars:
            tw = 0.5 + 0.5 * math.sin(math.tau * u * 3.0 + sp)
            _splat_bilinear(buf, sx, sy, sb * (0.28 + 0.72 * tw))

        # Smooth radially shaded synthwave sun with soft corona & cut-lines
        sun_rx = 7.4 + 0.50 * pulse
        sun_ry = 4.2 + 0.25 * pulse
        for y in range(0, 5):
            for x in range(COLS):
                dx = (x - vx) / sun_rx
                dy = (y - 4.0) / sun_ry
                d = math.hypot(dx, dy)
                if d < 1.55:
                    if d < 1.0:
                        # Bright hot top-center core fading smoothly toward lower rim
                        vert = 1.0 - 0.30 * (y / 4.0)
                        val = (1.0 - 0.34 * (d ** 1.5)) * vert
                        # Anti-aliased horizontal cut-lines on lower sun half
                        if y in (2, 3):
                            cut_y = (y * 1.45 + u * 2.0) % 1.0
                            band_w = 0.28 if y == 3 else 0.14
                            if cut_y < band_w:
                                edge = math.sin(math.pi * cut_y / band_w)
                                val *= (1.0 - 0.78 * edge)
                    else:
                        # Soft atmospheric corona glow
                        c = 1.0 - (d - 1.0) / 0.55
                        val = (0.34 + 0.12 * pulse) * (c * c)
                    _fset_max(buf, x, y, val)

        # Smooth glowing horizon line peaking directly beneath the sun
        for x in range(COLS):
            hdist = abs(x - vx) / (COLS * 0.5)
            hval = 0.24 + 0.76 * math.exp(-hdist * hdist * 4.2) * (0.86 + 0.14 * pulse)
            _fset_max(buf, x, 4, hval)

        # Perspective vertical rails fading smoothly with distance
        for bx in ray_x_bottoms:
            _draw_line_f(buf, vx, 4.4, bx, 10.6, 0.12, 0.58, thickness=0.72)

        # Accelerating horizontal perspective laser bars with intersection blooms
        n_bars = 4
        bar_phase = (u * 4.0) % 1.0
        for i in range(n_bars):
            z = (i + (1.0 - bar_phase)) / n_bars
            screen_y = 4.2 + 6.5 / (z * 3.2 + 0.92)
            if 4.4 <= screen_y <= 10.6:
                proximity = _clamp((screen_y - 4.4) / 5.8, 0.0, 1.0)
                val = 0.18 + 0.82 * (proximity ** 1.08)
                _draw_line_f(buf, 0.0, screen_y, COLS - 1.0, screen_y, val, val, thickness=0.75)
                if proximity > 0.18:
                    t_y = (screen_y - 4.4) / (10.6 - 4.4)
                    for bx in ray_x_bottoms:
                        ix = vx + (bx - vx) * t_y
                        if -0.5 <= ix <= COLS - 0.5:
                            _splat_glow(buf, ix, screen_y, 0.36 * proximity, 1.55, power=2.2)

        grids.append(_quantize16(buf))

    return ("laser_grid.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 7. Portal Jump
# ---------------------------------------------------------------------------
def make_portal_jump() -> tuple[str, list[list[list[int]]], int]:
    """Shimmering elliptical warp portal pulsing in the center as soft energy
    rings pull inward and a comet-tailed orb zips through twice per loop."""
    rng = random.Random(407)
    n_frames = 126
    duration_ms = 20
    cx, cy = (COLS - 1) * 0.5, (ROWS - 1) * 0.5

    motes = []
    for _ in range(22):
        side = -1.0 if rng.random() < 0.5 else 1.0
        motes.append((side, rng.uniform(0.0, 1.0), rng.uniform(-3.8, 3.8), rng.uniform(0.55, 1.0)))

    def orb_state(ft: float) -> tuple[float, float, float, bool]:
        u = (ft % n_frames) / n_frames
        if u < 0.5:
            p = u * 2.0
            if 0.46 < p < 0.54:
                return cx, cy, 1.0, False
            x = -3.0 + p * (COLS + 6.0)
            y = cy + math.sin(p * math.tau) * 2.2
            size = 1.08 - 0.34 * math.exp(-((p - 0.5) * 9.0) ** 2)
            return x, y, size, True
        p = (u - 0.5) * 2.0
        if 0.46 < p < 0.54:
            return cx, cy, 1.0, False
        x = (COLS + 3.0) - p * (COLS + 6.0)
        y = cy - math.sin(p * math.tau) * 2.3
        size = 1.08 - 0.34 * math.exp(-((p - 0.5) * 9.0) ** 2)
        return x, y, size, True

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames

        flash1 = math.exp(-(((u - 0.25) * 16.0) ** 2))
        flash2 = math.exp(-(((u - 0.75) * 16.0) ** 2))
        flash = max(flash1, flash2)
        pulse = 0.5 + 0.5 * math.sin(math.tau * u * 3.0)

        # Ambient vortex mist aura radiating softly from portal
        _splat_glow(buf, cx, cy, 0.24 + 0.16 * pulse + 0.42 * flash, 10.5 + 4.0 * flash, power=2.3)

        # Ambient stardust streaks sucked into portal
        for side, ph, y_off, br in motes:
            mt = (ph + u * 2.0) % 1.0
            mt_prev = max(0.0, mt - 0.06)
            mx = cx + side * (1.0 - mt) * 20.5
            my = cy + y_off * ((1.0 - mt) ** 1.8)
            mx0 = cx + side * (1.0 - mt_prev) * 20.5
            my0 = cy + y_off * ((1.0 - mt_prev) ** 1.8)
            val = (0.10 + 0.42 * math.sin(math.pi * mt)) * br
            _draw_line_f(buf, mx0, my0, mx, my, val * 0.25, val, thickness=0.72)

        # 4 concentric warped energy rings pulling inward with soft fade
        n_rings = 4
        for i in range(n_rings):
            rt = (i / n_rings + u * 2.0) % 1.0
            inv = 1.0 - rt
            rx = 1.1 + inv * 15.0
            ry = 0.65 + inv * 5.2
            ring_val = (0.08 + 0.56 * math.sin(math.pi * rt)) * (0.85 + 0.30 * flash)
            if ring_val > 0.05:
                steps = 44
                for k in range(steps):
                    a = math.tau * k / steps
                    wob = 0.32 * math.sin(a * 3.0 + u * math.tau * 2.0)
                    px = cx + (rx + wob) * math.cos(a)
                    py = cy + ry * math.sin(a)
                    _splat_soft(buf, px, py, ring_val, 0.80)

        # Shimmering elliptical portal rim + outer glow
        prx = 4.6 + 0.52 * pulse + 1.35 * flash
        pry = 4.1 + 0.28 * pulse + 0.50 * flash
        rim_steps = 52
        for k in range(rim_steps):
            a = math.tau * k / rim_steps
            shimmer = 0.5 + 0.5 * math.sin(a * 4.0 - u * math.tau * 6.0)
            px = cx + prx * math.cos(a)
            py = cy + pry * math.sin(a)
            rv = min(1.0, 0.38 + 0.46 * shimmer + 0.26 * flash)
            _splat_soft(buf, px, py, rv, 0.98)

        # 3 orbiting blazing plasma nodes with long tapered curved trails
        for node in range(3):
            na = u * math.tau * 3.0 + node * (math.tau / 3.0)
            for tail in range(9):
                ta = na - tail * 0.12
                tf = 1.0 - tail / 9.0
                _splat_soft(buf, cx + prx * math.cos(ta), cy + pry * math.sin(ta), tf ** 1.15, 0.98)
            _splat_glow(buf, cx + prx * math.cos(na), cy + pry * math.sin(na), 0.38, 1.8, power=2.1)

        # Swirling bright vortex core glow
        _splat_glow(buf, cx, cy, 0.38 + 0.22 * pulse + 0.56 * flash, 3.2 + 2.0 * flash, power=1.8)
        _splat_soft(buf, cx, cy, 0.45 + 0.20 * pulse + 0.40 * flash, 1.8 + 0.9 * flash)

        # Comet-tailed orb zipping through portal
        for k in range(16, 0, -1):
            tx, ty, ts, vis = orb_state(f - k * 0.48)
            if vis:
                t = 1.0 - k / 17.0
                _splat_soft(buf, tx, ty, 0.06 + 0.72 * (t ** 1.8), 0.68 + 0.36 * t * ts)
                if t > 0.55:
                    _splat_glow(buf, tx, ty, 0.18 * (t * t), 1.5, power=2.2)
        ox, oy, osz, ovis = orb_state(f)
        if ovis:
            _splat_glow(buf, ox, oy, 0.52, 2.3 * osz, power=2.0)
            _splat_soft(buf, ox, oy, 1.0, 1.18 * osz)

        grids.append(_quantize16(buf))

    return ("portal_jump.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 8. UFO Abduction
# ---------------------------------------------------------------------------
def make_ufo_abduction() -> tuple[str, list[list[list[int]]], int]:
    """Sleek saucer gliding across a starry sky, halting over rolling hills,
    casting a smooth volumetric tractor beam that levitates glowing orbs up."""
    rng = random.Random(408)
    n_frames = 128
    duration_ms = 24

    stars = [
        (rng.uniform(0.0, COLS - 1.0), rng.uniform(0.0, 7.6), rng.uniform(0.0, math.tau), rng.uniform(0.14, 0.44))
        for _ in range(18)
    ]

    # Rolling terrain height curve on bottom rows
    ground_y = [
        10.0 - (0.95 if 1 <= x <= 6 else 0.0) * math.sin(math.pi * (x - 1) / 5.0)
        - (0.85 if 36 <= x <= 41 else 0.0) * math.sin(math.pi * (x - 36) / 5.0)
        for x in range(COLS)
    ]

    orbs = [
        (38, 66, 0.0),
        (53, 81, 2.1),
        (68, 94, 4.2),
    ]

    def ufo_pose(f: int) -> tuple[float, float, float]:
        bob = 0.28 * math.sin(math.tau * f / n_frames * 4.0)
        if f < 26:
            t = _ease_in_out(f / 26.0)
            return -7.0 + (21.5 + 7.0) * t, 2.1 + bob, 0.0
        elif f < 34:
            t = (f - 26) / 8.0
            return 21.5, 2.0 + bob * 0.7, _ease_in_out(t)
        elif f < 96:
            return 21.5, 1.95 + bob * 0.65, 1.0
        elif f < 105:
            t = (f - 96) / 9.0
            return 21.5, 2.0 + bob * 0.7, 1.0 - _ease_in_out(t)
        else:
            t = (f - 105) / (n_frames - 105)
            e = t * t * (2.2 - 1.2 * t)
            return 21.5 + (51.0 - 21.5) * e, 2.0 - 0.45 * t + bob * 0.3, 0.0

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames

        # Soft night-sky horizon gradient
        for ry in range(ROWS):
            t_y = ry / (ROWS - 1.0)
            g = 0.09 * (t_y ** 2.3)
            if g > 0.01:
                for rx in range(COLS):
                    _fset_max(buf, rx, ry, g)

        # Twinkling stars
        for idx_s, (sx, sy, sp, sb) in enumerate(stars):
            harm = 3.0 + (idx_s % 5)
            tw = 0.5 + 0.5 * math.sin(math.tau * u * harm + sp)
            _splat_bilinear(buf, sx, sy, sb * (0.24 + 0.76 * tw))
            if tw > 0.72:
                _splat_glow(buf, sx, sy, 0.14 * (tw - 0.72) / 0.28, 1.4, power=2.4)

        ux, uy, beam = ufo_pose(f)

        # Rolling terrain silhouette
        for gx in range(COLS):
            gy = ground_y[gx]
            for ry in range(max(0, int(math.floor(gy))), ROWS):
                cov = _clamp(ry + 1.0 - gy, 0.0, 1.0)
                _fset_max(buf, gx, ry, 0.22 * cov)

        # Smooth volumetric tractor beam cone with soft Gaussian walls & rising waves
        if beam > 0.02:
            beam_len = 8.5 * beam
            y_start = uy + 0.9
            y_end = y_start + beam_len
            pulse_phase = u * math.tau * 8.0
            for ry in range(max(0, int(math.floor(y_start))), ROWS):
                if ry > y_end + 0.5:
                    break
                frac = _clamp((ry - y_start) / 7.8, 0.0, 1.0)
                half_w = 1.5 + frac * 7.2
                vert_fade = 1.0 - 0.34 * frac
                wave = 0.5 + 0.5 * math.sin(ry * 1.25 + pulse_phase)
                for rx in range(max(0, int(ux - half_w - 2)), min(COLS, int(ux + half_w + 3))):
                    edge = abs(rx - ux) / half_w
                    if edge < 1.22:
                        # Soft outer falloff + brighter cone edge walls + rising waves
                        outer = _clamp(1.0 - max(0.0, edge - 0.85) / 0.37, 0.0, 1.0)
                        rim = math.exp(-((edge - 0.82) / 0.16) ** 2) * 0.34
                        interior = (0.14 + 0.28 * wave) * (1.0 - 0.3 * edge * edge)
                        bval = beam * vert_fade * (interior + rim) * outer
                        _fadd(buf, rx, ry, bval)
            # Glowing ground hotspot directly under tractor beam
            if beam > 0.35:
                _splat_glow(buf, ux, 10.1, 0.58 * beam, 7.2, power=1.9)

        # Levitating glowing orbs rising up inside the beam
        capture_flash = 0.0
        for sf, ef, ph in orbs:
            if sf <= f <= ef:
                t = (f - sf) / (ef - sf)
                e = t * (0.42 + 0.58 * t)
                oy = 9.9 - e * 7.0
                sway = (1.0 - t * 0.65) * (1.8 * math.sin(t * math.tau * 1.8 + ph))
                ox = ux + sway
                for k in range(1, 6):
                    tf = 1.0 - k / 6.0
                    _splat_soft(buf, ox - math.cos(t * 9.0 + ph) * 0.30, oy + k * 0.55, 0.42 * (tf ** 1.4), 0.78)
                _splat_glow(buf, ox, oy, 0.48, 2.2, power=2.0)
                _splat_soft(buf, ox, oy, 1.0, 1.12)
            elif ef < f <= ef + 5:
                capture_flash = max(capture_flash, 1.0 - (f - ef) / 5.0)

        # Exhaust streak when zooming out at end of loop
        if f >= 105:
            t_out = (f - 105) / (n_frames - 105)
            trail_l = 4.5 + 11.5 * t_out
            _draw_line_f(buf, ux - trail_l, uy, ux - 3.4, uy, 0.06, 0.92, thickness=0.82)
            _splat_glow(buf, ux - 4.0, uy, 0.42, 2.4, power=2.0)

        # Sleek flying saucer
        # Glass dome with specular glint
        _draw_line_f(buf, ux - 1.8, uy - 0.85, ux + 1.8, uy - 0.85, 0.46, 0.46, thickness=0.85)
        _splat_soft(buf, ux, uy - 1.0, 0.96, 1.05)
        _splat_glow(buf, ux, uy - 1.0, 0.24, 1.8, power=2.2)

        # Curved metallic hull gradient + continuously cycling marquee lights
        hull_w = 4.3
        _draw_line_f(buf, ux - hull_w, uy, ux + hull_w, uy, 0.38, 0.38, thickness=0.82)
        _draw_line_f(buf, ux - 2.9, uy, ux + 2.9, uy, 0.64, 0.64, thickness=0.84)
        chase_pos = (u * 14.0) % 1.0
        for k in range(3):
            lx = ux - 3.4 + ((chase_pos + k / 3.0) % 1.0) * 6.8
            _splat_soft(buf, lx, uy, 1.0, 0.92)
            _splat_glow(buf, lx, uy, 0.28, 1.5, power=2.2)

        # Underside emitter glow + capture flash bloom
        em_val = 0.44 + 0.54 * max(beam, capture_flash)
        _draw_line_f(buf, ux - 1.6, uy + 0.88, ux + 1.6, uy + 0.88, em_val * 0.85, em_val * 0.85, thickness=0.85)
        if capture_flash > 0.05:
            _splat_glow(buf, ux, uy + 0.6, 0.86 * capture_flash, 3.0, power=1.8)

        grids.append(_quantize16(buf))

    return ("ufo_abduction.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 9. Missile Command
# ---------------------------------------------------------------------------
def make_missile_command() -> tuple[str, list[list[list[int]]], int]:
    """Incoming diagonal missile contrails intercepted by soaring defensive
    shots bursting into soft multi-layer expanding shockwave domes."""
    rng = random.Random(409)
    n_frames = 128
    duration_ms = 22

    stars = [
        (rng.uniform(0.0, COLS - 1.0), rng.uniform(0.0, 6.2), rng.uniform(0.0, math.tau), rng.uniform(0.14, 0.36))
        for _ in range(14)
    ]
    turrets = (9.0, 34.0)

    city_blocks = [
        (1, 3, 1),
        (5, 2, 1),
        (13, 4, 2),
        (18, 3, 1),
        (22, 4, 2),
        (27, 4, 1),
        (38, 4, 2),
    ]

    # 7 choreographed incoming threats distributed evenly around modulo loop
    threats = [
        (4, 4.0, 15.0, 4.3, 21),
        (22, 39.0, 29.0, 3.7, 20),
        (41, 20.0, 23.0, 5.1, 19),
        (59, 42.0, 31.5, 4.5, 22),
        (78, 1.5, 11.5, 3.4, 21),
        (96, 30.0, 22.0, 4.1, 20),
        (112, 13.0, 20.5, 3.6, 19),
    ]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames

        # Soft night-sky horizon mist
        for ry in range(ROWS):
            t_y = ry / (ROWS - 1.0)
            g = 0.08 * (t_y ** 2.4)
            if g > 0.01:
                for rx in range(COLS):
                    _fset_max(buf, rx, ry, g)

        # Twinkling stars
        for sx, sy, sp, sb in stars:
            tw = 0.5 + 0.5 * math.sin(math.tau * u * 4.0 + sp)
            _splat_bilinear(buf, sx, sy, sb * (0.25 + 0.75 * tw))

        # Silhouette city blocks with warm lit windows & missile battery turrets
        for idx_b, (bx, bw, bh) in enumerate(city_blocks):
            for lx in range(bw):
                for ry in range(ROWS - bh, ROWS):
                    shade = 0.22 if ry == ROWS - 1 else 0.30
                    _fset_max(buf, bx + lx, ry, shade)
            if bw >= 3:
                win_tw = 0.48 + 0.24 * math.sin(math.tau * u * 3.0 + idx_b * 1.3)
                _fset_max(buf, bx + 1, ROWS - bh, win_tw)

        for tx in turrets:
            _draw_line_f(buf, tx - 1.6, 10.0, tx + 1.6, 10.0, 0.50, 0.50, thickness=0.82)
            _splat_soft(buf, tx, 9.15, 0.72, 0.92)
            _splat_glow(buf, tx, 9.15, 0.16, 1.5, power=2.2)

        # Missiles, interceptors, and expanding shockwave domes (modulo loop)
        for sf, x0, ix, iy, dur in threats:
            dt = (f - sf) % n_frames
            hit_t = dur
            def_lead = 9
            exp_dur = 16

            # Incoming diagonal missile contrail + bright warhead
            if 0 <= dt < hit_t:
                t = dt / hit_t
                mx = x0 + (ix - x0) * t
                my = -0.4 + (iy + 0.4) * t
                tail_t = max(0.0, t - 0.62)
                tx0 = x0 + (ix - x0) * tail_t
                ty0 = -0.4 + (iy + 0.4) * tail_t
                _draw_line_f(buf, tx0, ty0, mx, my, 0.05, 0.64, thickness=0.72)
                _splat_glow(buf, mx, my, 0.36, 1.65, power=2.1)
                _splat_soft(buf, mx, my, 1.0, 0.95)

            # Defensive interceptor soaring from nearest turret
            if hit_t - def_lead <= dt < hit_t:
                lt = (dt - (hit_t - def_lead)) / def_lead
                tur_x = turrets[0] if abs(ix - turrets[0]) <= abs(ix - turrets[1]) else turrets[1]
                dx = tur_x + (ix - tur_x) * lt
                dy = 9.0 + (iy - 9.0) * lt
                _draw_line_f(buf, tur_x, 9.0, dx, dy, 0.10, 0.78, thickness=0.74)
                _splat_glow(buf, dx, dy, 0.42, 1.75, power=2.0)
                _splat_soft(buf, dx, dy, 1.0, 0.98)
                if lt < 0.32:
                    mf = 1.0 - lt / 0.32
                    _splat_glow(buf, tur_x, 8.9, 0.76 * mf, 2.5, power=1.9)

            # Multi-layer expanding shockwave dome burst
            if hit_t <= dt <= hit_t + exp_dur:
                et = (dt - hit_t) / exp_dur
                radius = 0.9 + et * 5.4
                if et < 0.25:
                    fl = 1.0 - et / 0.25
                    _splat_glow(buf, ix, iy, 0.88 * fl + 0.18, radius * 1.65, power=1.8)
                    _splat_soft(buf, ix, iy, 1.0, radius * 1.15)
                else:
                    fade = (1.0 - (et - 0.25) / 0.75) ** 1.12
                    _splat_glow(buf, ix, iy, 0.30 * fade, radius * 1.1, power=2.0)
                    steps = 40
                    for k in range(steps):
                        a = math.tau * k / steps
                        px = ix + radius * 1.20 * math.cos(a)
                        py = iy + radius * 0.76 * math.sin(a)
                        _splat_soft(buf, px, py, 0.94 * fade, 0.92)
                if et < 0.50:
                    f_tr = 1.0 - et / 0.50
                    _draw_line_f(buf, x0, -0.4, ix, iy, 0.0, 0.36 * f_tr, thickness=0.72)

        grids.append(_quantize16(buf))

    return ("missile_command.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 10. Glitch Signal
# ---------------------------------------------------------------------------
def make_glitch_signal() -> tuple[str, list[list[list[int]]], int]:
    """Cyberpunk CRT signal: glowing phosphor dual-harmonic wave & gradient
    telemetry bars struck by scanline tear glitches, ghosting, and snow."""
    rng = random.Random(410)
    n_frames = 124
    duration_ms = 20

    # Glitch bursts strictly inside loop so f=0 and f=n_frames-1 are clean
    bursts = [
        (22, 27, 35, 0.74),
        (62, 69, 80, 1.00),
        (100, 105, 113, 0.68),
    ]

    frame_shifts: list[list[int]] = []
    frame_snow: list[list[tuple[int, int, float]]] = []
    for f in range(n_frames):
        sev = 0.0
        for s0, pk, s1, amp in bursts:
            if s0 <= f <= s1:
                if f <= pk:
                    sev = amp * ((f - s0) / max(1, pk - s0))
                else:
                    sev = amp * (1.0 - (f - pk) / max(1, s1 - pk))
                break

        shifts = [0] * ROWS
        snow = []
        if sev > 0.06:
            y = 0
            while y < ROWS:
                band = rng.randint(1, 2)
                if rng.random() < 0.35 + 0.50 * sev:
                    mag = int(round(rng.uniform(2.0, 11.0) * sev))
                    sh = mag if rng.random() < 0.5 else -mag
                else:
                    sh = 0
                for k in range(band):
                    if y + k < ROWS:
                        shifts[y + k] = sh
                y += band

            n_snow = int(8 + 28 * sev)
            for _ in range(n_snow):
                sy = rng.randint(0, ROWS - 1)
                sx = rng.randint(0, COLS - 1)
                sv = rng.uniform(0.14, 1.0) * (0.58 + 0.42 * sev)
                snow.append((sx, sy, sv))
                if rng.random() < 0.38 * sev:
                    run = rng.randint(2, 4)
                    for ox in range(1, run):
                        snow.append(((sx + ox) % COLS, sy, sv * (1.0 - ox * 0.14)))
        frame_shifts.append(shifts)
        frame_snow.append(snow)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        clean = _blank_float()
        u = f / n_frames

        sev = 0.0
        v_roll = 0
        for s0, pk, s1, amp in bursts:
            if s0 <= f <= s1:
                if f <= pk:
                    sev = amp * ((f - s0) / max(1, pk - s0))
                else:
                    sev = amp * (1.0 - (f - pk) / max(1, s1 - pk))
                if amp >= 0.95 and abs(f - pk) <= 2:
                    v_roll = 1 if (f % 2 == 0) else -1
                break

        # Soft CRT corner brackets with gentle breathing pulse
        br_v = 0.24 + 0.18 * (0.5 + 0.5 * math.sin(math.tau * u * 3.0))
        for cx, cy in ((0, 0), (1, 0), (0, 1), (43, 0), (42, 0), (43, 1), (0, 10), (1, 10), (0, 9), (43, 10), (42, 10), (43, 9)):
            _fset_max(clean, cx, cy, br_v)

        # Flanking telemetry bars with continuous vertical gradient & glowing peak cap
        for idx, bx in enumerate((2, 4, 6, 37, 39, 41)):
            h = 1.8 + 6.4 * (0.5 + 0.5 * math.sin(math.tau * u * 3.0 + idx * 1.15))
            top = 9.0 - h
            for ry in range(1, 10):
                if ry >= top - 0.5:
                    cov = _clamp(ry + 0.5 - top, 0.0, 1.0)
                    grad = 1.0 - _clamp((ry - top) / max(1.0, h), 0.0, 1.0)
                    _fset_max(clean, bx, ry, (0.20 + 0.58 * grad) * cov)
            _splat_soft(clean, bx, max(1.0, top - 0.55), 0.98, 0.85)
            _splat_glow(clean, bx, max(1.0, top - 0.55), 0.22, 1.4, power=2.2)

        # Subtle center baseline dashes
        for x in range(10, 34, 3):
            _fset_max(clean, x, 5, 0.18)

        # Flowing central dual-harmonic phosphor signal wave (x=9..34)
        wy1_prev = None
        wy2_prev = None
        for x in range(9, 35):
            nx = (x - 9) / 25.0
            env = math.sin(math.pi * nx)
            wy1 = 5.0 + (3.8 * math.sin(nx * math.tau * 2.0 - u * math.tau * 4.0) + 0.9 * math.sin(nx * math.tau * 5.0 + u * math.tau * 6.0)) * (0.38 + 0.62 * env)
            wy2 = 5.0 + 2.7 * math.cos(nx * math.tau * 1.5 - u * math.tau * 3.0) * (0.4 + 0.6 * env)
            _splat_soft(clean, float(x), wy2, 0.52, 0.88)
            _splat_glow(clean, float(x), wy1, 0.18, 1.85, power=2.2)
            _splat_soft(clean, float(x), wy1, 1.0, 0.96)
            if wy1_prev is not None and wy2_prev is not None:
                _draw_line_f(clean, x - 1.0, wy2_prev, float(x), wy2, 0.46, 0.46, thickness=0.72)
                _draw_line_f(clean, x - 1.0, wy1_prev, float(x), wy1, 0.94, 0.94, thickness=0.76)
            wy1_prev = wy1
            wy2_prev = wy2

        # Apply subtle CRT scanline modulation, tear shifts, ghost echo & vertical roll
        out_buf = _blank_float()
        shifts = frame_shifts[f]
        for y in range(ROWS):
            src_y = (y + v_roll) % ROWS
            sh = shifts[y]
            scan_mod = 0.92 if (y % 2 == 1) else 1.0
            for x in range(COLS):
                sx = (x - sh) % COLS
                v = clean[src_y][sx]
                if v > 0.0:
                    _fset_max(out_buf, x, y, v * scan_mod)
                if sev > 0.12:
                    gx = (x - sh - 3) % COLS
                    gv = clean[src_y][gx]
                    if gv > 0.48:
                        _fset_max(out_buf, x, y, gv * 0.42 * sev)

        # Static snow overlay
        for sx, sy, sv in frame_snow[f]:
            _fset_max(out_buf, sx, sy, sv)

        # Smooth horizontal scan-lock recovery bar right after major burst
        if 80 <= f <= 89:
            lock_y = ((f - 80) / 9.0) * (ROWS - 1)
            _draw_line_f(out_buf, 0.0, lock_y, COLS - 1.0, lock_y, 0.88, 0.88, thickness=0.80)
            for bx in range(0, COLS, 2):
                _splat_glow(out_buf, bx, lock_y, 0.24, 1.8, power=2.1)

        grids.append(_quantize16(out_buf))

    return ("glitch_signal.gif", grids, duration_ms)


GENERATORS = (
    make_space_invaders,
    make_warp_hyperspace,
    make_cyber_city,
    make_pong_rally,
    make_breakout,
    make_laser_grid,
    make_portal_jump,
    make_ufo_abduction,
    make_missile_command,
    make_glitch_signal,
)
