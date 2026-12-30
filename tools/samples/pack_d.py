"""Pack D: Arcade, Sci-Fi & Cyberpunk — 10 silky-smooth 58 FPS (17 ms/frame)
looping 44x11 LED badge animations (pure Python stdlib only).

All generators return ``(filename, grids, 17)`` where:
  - ``filename`` is a ``.gif`` name
  - ``grids`` is a list of 120..240 frames, each an 11x44 list of lists of ints
    strictly in ``{0, 1, 2, 3}``
  - ``duration_ms`` is ``17`` (~58.8 FPS)
"""

from __future__ import annotations

import math
import random

COLS = 44
ROWS = 11
TARGET_MS = 17


def blank_grid() -> list[list[int]]:
    """Return an 11x44 grid filled with 0s (grid[y][x])."""
    return [[0] * COLS for _ in range(ROWS)]


def _blank_float() -> list[list[float]]:
    return [[0.0] * COLS for _ in range(ROWS)]


def _set_max(grid: list[list[int]], x: int, y: int, val: int) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > grid[y][x]:
        grid[y][x] = val


def _fset_max(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > buf[y][x]:
        buf[y][x] = val


def _fadd(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > 0.0:
        nv = buf[y][x] + val
        buf[y][x] = 1.0 if nv > 1.0 else nv


def _quantize(buf: list[list[float]], t1: float = 0.16, t2: float = 0.44, t3: float = 0.74) -> list[list[int]]:
    """Convert a float buffer [0..1] into a crisp 4-level {0,1,2,3} grid."""
    out = blank_grid()
    for y in range(ROWS):
        src = buf[y]
        dst = out[y]
        for x in range(COLS):
            v = src[x]
            if v >= t3:
                dst[x] = 3
            elif v >= t2:
                dst[x] = 2
            elif v >= t1:
                dst[x] = 1
    return out


def _splat_soft(buf: list[list[float]], x: float, y: float, val: float, radius: float = 1.15) -> None:
    """Sub-pixel smooth radial splat with a bright core so moving dots keep
    crisp level-3 highlights between integer pixel centers."""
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
                # Bright core shoulder keeps nearest pixel crisp at level 3
                w = (1.0 - d) * 1.48
                if w > 1.0:
                    w = 1.0
                _fset_max(buf, px, py, val * w)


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
    steps = max(1, int(math.ceil(dist * 2.5)))
    for i in range(steps + 1):
        t = i / steps
        px = x0 + (x1 - x0) * t
        py = y0 + (y1 - y0) * t
        val = v0 + (v1 - v0) * t
        if thickness <= 0.85:
            # Bilinear scatter for razor-sharp smooth lines
            fx = math.floor(px)
            fy = math.floor(py)
            tx = px - fx
            ty = py - fy
            _fset_max(buf, fx, fy, val * (1.0 - tx) * (1.0 - ty))
            _fset_max(buf, fx + 1, fy, val * tx * (1.0 - ty))
            _fset_max(buf, fx, fy + 1, val * (1.0 - tx) * ty)
            _fset_max(buf, fx + 1, fy + 1, val * tx * ty)
        else:
            _splat_soft(buf, px, py, val, thickness)


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _ease_in_out(t: float) -> float:
    t = _clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _wrap_diff(a: float, b: float, period: float) -> float:
    """Signed shortest distance from b to a modulo period."""
    d = (a - b) % period
    if d >= period * 0.5:
        d -= period
    return d


# ---------------------------------------------------------------------------
# 1. Space Invaders
# ---------------------------------------------------------------------------
def make_space_invaders() -> tuple[str, list[list[int]], int]:
    """Marching squad of classic mini aliens with glowing eyes while a defender
    glides below firing laser bolts and detonating shaded bursts."""
    rng = random.Random(401)
    n_frames = 220

    # Two classic mini-alien archetypes (5x3 and 5x2) with glowing eyes=3
    squid_a = (
        (0, 2, 0, 2, 0),
        (2, 3, 2, 3, 2),
        (0, 1, 0, 1, 0),
    )
    squid_b = (
        (0, 2, 0, 2, 0),
        (2, 3, 2, 3, 2),
        (1, 0, 1, 0, 1),
    )
    crab_a = (
        (2, 3, 2, 3, 2),
        (1, 0, 2, 0, 1),
    )
    crab_b = (
        (2, 3, 2, 3, 2),
        (0, 1, 0, 1, 0),
    )

    # Background stars
    stars = [(rng.randint(0, COLS - 1), rng.randint(0, 8), rng.uniform(0.0, math.tau)) for _ in range(9)]

    # Formation: 5 top squids + 4 staggered bottom crabs = 9 aliens
    aliens = []
    for i in range(5):
        aliens.append({"kind": "squid", "bx": i * 7, "by": 0, "id": i})
    for i in range(4):
        aliens.append({"kind": "crab", "bx": i * 7 + 3, "by": 4, "id": 5 + i})

    # Smooth horizontal march across 11 columns, completing 2 full sweeps per loop
    # Offset phase slightly so f=0 sits near a gentle turnaround (smooth wrap!)
    def march_x(f: int) -> float:
        phase = (f / n_frames) * 2.0 * math.tau + 0.08
        return 5.5 + 5.1 * math.cos(phase)

    def march_y(f: int) -> float:
        phase = (f / n_frames) * 2.0 * math.tau
        return 0.45 * (0.5 - 0.5 * math.cos(phase * 2.0))

    # Scheduled hits: (alien_id, hit_frame, respawn_start)
    # All destroyed aliens respawn smoothly before loop end so f=0 is intact.
    events = [
        (6, 26, 178),
        (1, 52, 184),
        (7, 80, 190),
        (3, 108, 196),
        (5, 134, 200),
        (2, 158, 204),
    ]
    fire_lead = 14

    def alien_center(a: dict, f: int) -> tuple[float, float]:
        mx = march_x(f)
        my = march_y(f)
        h = 3 if a["kind"] == "squid" else 2
        return mx + a["bx"] + 2.0, my + a["by"] + h * 0.5

    # Precompute firing table with exact target position at hit frame
    shots = []
    for aid, hf, rf in events:
        target = aliens[aid]
        tx, ty = alien_center(target, hf)
        sf = hf - fire_lead
        shots.append({
            "aid": aid,
            "sf": sf,
            "hf": hf,
            "rf": rf,
            "fx": tx,
            "ty": ty,
        })

    # Defender smoothly moves between shot x positions (periodic spline)
    def defender_x(f: int) -> float:
        # Waypoints: (frame, x)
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

    # Precompute spark directions per explosion for crisp deterministic bursts
    burst_sparks = []
    for _ in events:
        sp = []
        for k in range(10):
            ang = k * (math.tau / 10.0) + rng.uniform(-0.22, 0.22)
            spd = rng.uniform(0.16, 0.36)
            sp.append((math.cos(ang) * spd, math.sin(ang) * spd * 0.72))
        burst_sparks.append(sp)

    # Occasional tiny enemy drop bolt for arcade flavor
    enemy_drops = [
        (0, 62, 16),
        (4, 118, 16),
        (8, 168, 16),
    ]

    grids: list[list[int]] = []
    for f in range(n_frames):
        buf = _blank_float()
        mx = march_x(f)
        my = march_y(f)

        # Subtle background starfield (multi-harmonic twinkle keeps space alive every frame)
        for idx_s, (sx, sy, sp) in enumerate(stars):
            harm = 5.0 + (idx_s % 4) * 3.0
            tw = 0.5 + 0.5 * math.sin(math.tau * f / n_frames * harm + sp)
            if tw > 0.34:
                _fset_max(buf, sx, sy, 0.16 + 0.24 * tw)

        # Build alien status map
        status: dict[int, tuple[str, int]] = {}
        for aid, hf, rf in events:
            if hf <= f < rf:
                status[aid] = ("dead", f - hf)
            elif rf <= f < rf + 10:
                status[aid] = ("spawn", f - rf)

        leg_toggle = (f // 10) % 2 == 1
        for a in aliens:
            st, dt = status.get(a["id"], ("alive", 0))
            if st == "dead":
                continue

            if a["kind"] == "squid":
                sprite = squid_b if leg_toggle else squid_a
            else:
                sprite = crab_b if leg_toggle else crab_a

            # Subtle bob for alternate aliens for living arcade feel
            bob = 0.18 * math.sin(math.tau * f / n_frames * 4.0 + a["id"] * 0.9)
            ax = mx + a["bx"]
            ay = my + a["by"] + bob

            spawn_alpha = 1.0
            if st == "spawn":
                spawn_alpha = _clamp(dt / 9.0, 0.15, 1.0)
                # Beam-in shimmer bar
                scan_y = ay + (1.0 - spawn_alpha) * 2.0
                _draw_line_f(buf, ax, scan_y, ax + 4.0, scan_y, 0.95 * (1.0 - spawn_alpha * 0.4))

            for r_idx, row in enumerate(sprite):
                for c_idx, val in enumerate(row):
                    if val == 0:
                        continue
                    lv = {1: 0.32, 2: 0.60, 3: 1.0}[val] * spawn_alpha
                    if st == "spawn" and dt < 3:
                        lv = 0.98
                    px = ax + c_idx
                    py = ay + r_idx
                    iy = int(round(py))
                    if val == 3:
                        # Keep glowing alien eyes razor-bright level 3 while sweeping
                        _fset_max(buf, int(round(px)), iy, lv)
                    else:
                        fx = math.floor(px)
                        frac = px - fx
                        _fset_max(buf, fx, iy, lv * (1.0 - frac * 0.72))
                        _fset_max(buf, fx + 1, iy, lv * frac)

        # Enemy drop bolts
        for aid, df0, dur in enemy_drops:
            dt = f - df0
            if 0 <= dt < dur:
                ax, ay = alien_center(aliens[aid], df0)
                by = ay + 1.0 + (dt / dur) * 8.5
                _draw_line_f(buf, ax, by - 1.3, ax, by, 0.28, 0.82)

        # Player laser bolts
        for s in shots:
            if s["sf"] <= f < s["hf"]:
                t = (f - s["sf"]) / max(1, s["hf"] - s["sf"])
                ly = 8.4 + (s["ty"] - 8.4) * t
                lx = s["fx"]
                _draw_line_f(buf, lx, ly + 1.8, lx, ly, 0.22, 1.0, thickness=0.75)

        # Shaded alien detonation bursts
        for idx, s in enumerate(shots):
            dt = f - s["hf"]
            if 0 <= dt <= 16:
                cx, cy = s["fx"], s["ty"]
                if dt <= 2:
                    _splat_soft(buf, cx, cy, 1.0, 2.1 + dt * 0.4)
                elif dt <= 6:
                    _splat_soft(buf, cx, cy, 0.88 - dt * 0.08, 1.8)
                fade = max(0.0, 1.0 - dt / 16.0)
                for vx, vy in burst_sparks[idx]:
                    sx = cx + vx * (dt + 1.2)
                    sy = cy + vy * (dt + 1.2)
                    val = fade * (1.0 if dt < 5 else 0.72)
                    _splat_soft(buf, sx, sy, val, 0.95)

        # Defender ship gliding smoothly along bottom rows
        dx = defender_x(f) + 0.45 * math.sin(math.tau * f / n_frames * 8.0)
        # Engine exhaust shimmer (ensures crisp 58 FPS life even between shots)
        thr = 0.24 + 0.26 * (0.5 + 0.5 * math.sin(math.tau * f / n_frames * 28.0))
        _splat_soft(buf, dx, 10.55, thr, 0.9)
        # Ship nose cannon (3)
        _splat_soft(buf, dx, 8.95, 0.96, 0.82)
        # Hull wings (2) and pulsing outer wing-tip strobes (1 <-> 2)
        _draw_line_f(buf, dx - 1.8, 9.9, dx + 1.8, 9.9, 0.65, 0.65, thickness=0.8)
        _splat_soft(buf, dx, 9.85, 0.98, 0.95)
        # Classic pulsing outer wing-tip beacons (1 <-> 3 electric arcade strobe)
        wing_pulse = 0.16 + 0.84 * (0.5 + 0.5 * math.sin(math.tau * f / n_frames * 24.0 + 0.9))
        _splat_soft(buf, dx - 2.3, 10.0, wing_pulse, 0.85)
        _splat_soft(buf, dx + 2.3, 10.0, wing_pulse, 0.85)
        # Muzzle flash right on firing
        for s in shots:
            dt = f - s["sf"]
            if 0 <= dt <= 2:
                _splat_soft(buf, dx, 8.3, 1.0 - dt * 0.25, 1.35)

        grids.append(_quantize(buf))

    return ("space_invaders.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 2. Warp Hyperspace
# ---------------------------------------------------------------------------
def make_warp_hyperspace() -> tuple[str, list[list[int]], int]:
    """Full-throttle hyperspace jump with streaks accelerating radially outward
    from center and flashing into white-hot lines."""
    rng = random.Random(402)
    n_frames = 180
    cx, cy = (COLS - 1) * 0.5, (ROWS - 1) * 0.5

    # 54 deterministic warp rays biased slightly wider horizontally for 44x11
    stars = []
    n_stars = 54
    for i in range(n_stars):
        ang = (i * 2.399963229728653) + rng.uniform(-0.08, 0.08)  # golden angle
        phase = rng.random()
        speed_mult = 1 if i % 5 != 0 else 2  # integer cycles per loop => exact wrap!
        # Aspect ellipse stretches horizontal reach naturally across 44 cols
        dir_x = math.cos(ang) * 2.35
        dir_y = math.sin(ang) * 0.95
        bright = rng.uniform(0.84, 1.0)
        stars.append((dir_x, dir_y, phase, speed_mult, bright))

    grids: list[list[int]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames

        # Two rhythmic hyperspace surges per loop
        surge = 0.5 + 0.5 * math.sin(math.tau * u * 2.0)
        flash = math.pow(max(0.0, math.sin(math.tau * u * 2.0 - 0.5)), 8.0)

        # Glowing warp singularity core at center
        core_r = 1.6 + 0.7 * surge + 2.2 * flash
        core_val = 0.28 + 0.22 * surge + 0.42 * flash
        _splat_soft(buf, cx, cy, core_val, core_r)

        # Expanding subtle hyperspace shock ring twice per loop
        ring_p = (u * 2.0) % 1.0
        if ring_p < 0.72:
            rp = ring_p / 0.72
            rrx = 1.5 + rp * 23.0
            rry = 0.7 + rp * 6.5
            ring_val = (1.0 - rp) * 0.42 * (0.4 + 0.6 * flash)
            if ring_val > 0.14:
                for k in range(44):
                    a = math.tau * k / 44.0
                    _splat_soft(buf, cx + math.cos(a) * rrx, cy + math.sin(a) * rry, ring_val, 0.8)

        for dir_x, dir_y, phase, speed_mult, bright in stars:
            t = (phase + u * speed_mult) % 1.0
            # Exponential radial acceleration
            k = 3.9
            exp_norm = math.exp(k) - 1.0
            r_head = 0.75 + 12.8 * ((math.exp(k * t) - 1.0) / exp_norm)
            # Tail stretches dramatically as the star nears the outer edge
            streak = 0.25 + 6.2 * (t * t) * (0.85 + 0.45 * surge)
            r_tail = max(0.35, r_head - streak)

            x0 = cx + dir_x * r_tail
            y0 = cy + dir_y * r_tail
            x1 = cx + dir_x * r_head
            y1 = cy + dir_y * r_head

            # Smooth fade in from dim dot (1) -> bright (2) -> white-hot (3)
            head_val = min(1.0, (0.24 + 0.95 * math.pow(t, 0.58)) * bright + 0.24 * flash)
            tail_val = min(head_val, 0.16 + 0.38 * t)
            if t < 0.20:
                _splat_soft(buf, x1, y1, head_val, 0.85)
            else:
                _draw_line_f(buf, x0, y0, x1, y1, tail_val, head_val, thickness=0.80)
                if head_val > 0.62:
                    _splat_soft(buf, x1, y1, min(1.0, head_val + 0.14), 1.05)

        grids.append(_quantize(buf))

    return ("warp_hyperspace.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 3. Cyber City
# ---------------------------------------------------------------------------
def make_cyber_city() -> tuple[str, list[list[int]], int]:
    """Scrolling cyberpunk skyline with parallax skyscrapers, twinkling neon
    windows, and flying-car light trails zipping between towers."""
    rng = random.Random(403)
    n_frames = 220

    # Far skyline (world width = 44, scrolls 1x = 44 px over loop)
    far_w = COLS
    far_heights = [0] * far_w
    far_beacons = []
    x = 0
    while x < far_w:
        bw = rng.randint(3, 6)
        bh = rng.randint(5, 8)
        for k in range(bw):
            far_heights[(x + k) % far_w] = bh
        if rng.random() < 0.65:
            far_beacons.append(((x + bw // 2) % far_w, ROWS - bh - 1, rng.uniform(0.0, math.tau)))
        x += bw

    # Mid skyline (world width = 44, scrolls 2x = 88 px over loop)
    # Leave narrow glowing canyon gaps between towers so sky & cars breathe!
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
        neon_rim = rng.random() < 0.65
        windows = []
        for wy in range(top_y + 1, ROWS):
            for wx in range(x + 1, x + bw - 1):
                if rng.random() < 0.65:
                    windows.append((wx, wy, rng.uniform(0.0, math.tau), rng.random() < 0.3))
        if bw >= 3:
            mid_buildings.append((x, bw, top_y, neon_rim, windows))
        x += bw + gap

    # Sky stars drifting subtly (wrap 44 px)
    stars = [(rng.randint(0, COLS - 1), rng.randint(0, 2), rng.uniform(0.0, math.tau)) for _ in range(7)]

    # Flying cars zipping horizontally between buildings (exact integer wraps!)
    cars = [
        {"y": 1.6, "speed_wraps": 3, "dir": 1, "phase": 0.08, "len": 5.5, "lvl": 0.98},
        {"y": 2.8, "speed_wraps": 4, "dir": -1, "phase": 0.52, "len": 6.2, "lvl": 0.96},
        {"y": 4.2, "speed_wraps": 2, "dir": 1, "phase": 0.31, "len": 4.8, "lvl": 0.90},
        {"y": 5.6, "speed_wraps": 5, "dir": -1, "phase": 0.77, "len": 7.0, "lvl": 0.98},
        {"y": 7.4, "speed_wraps": 3, "dir": 1, "phase": 0.64, "len": 5.0, "lvl": 0.92},
    ]

    grids: list[list[int]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames

        # Keep sky clean dark so skyline silhouettes, neon windows, and cars pop!
        # Twinkling stars
        for sx, sy, sp in stars:
            px = (sx - u * 44.0) % COLS
            tw = 0.5 + 0.5 * math.sin(math.tau * u * 3.0 + sp)
            if tw > 0.3:
                _splat_soft(buf, px, sy, 0.18 + 0.16 * tw, 0.7)

        # Far parallax skyline (scrolls left 44 px over loop) — level 1 silhouette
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
                if cov > 0.1:
                    _fset_max(buf, col, row, 0.28 * cov)

        # Blinking rooftop beacons on far skyline
        for bx, by, bp in far_beacons:
            sx = (bx - far_off) % far_w
            pulse = 0.4 + 0.6 * (0.5 + 0.5 * math.sin(math.tau * u * 4.0 + bp))
            if pulse > 0.62:
                _splat_soft(buf, sx, by, 0.85 * pulse, 0.8)

        # Mid-layer flying cars behind/between towers
        for c in cars:
            if c["y"] < 5.0:
                span = COLS + c["len"] + 8.0
                if c["dir"] > 0:
                    hx = ((c["phase"] + u * c["speed_wraps"]) % 1.0) * span - c["len"] - 4.0
                    tx = hx - c["len"]
                else:
                    hx = COLS + c["len"] + 4.0 - ((c["phase"] + u * c["speed_wraps"]) % 1.0) * span
                    tx = hx + c["len"]
                _draw_line_f(buf, tx, c["y"], hx, c["y"], 0.18, c["lvl"], thickness=0.75)
                _splat_soft(buf, hx, c["y"], 1.0, 0.9)

        # Mid parallax skyline (scrolls left 88 px = 2 full wraps over loop)
        mid_off = u * mid_w * 2.0
        for bx, bw, top_y, neon_rim, windows in mid_buildings:
            sx0 = (bx - mid_off) % mid_w
            # Draw building body (level 2) wrapping seamlessly
            for lx in range(bw):
                px = (sx0 + lx) % COLS
                ix0 = int(math.floor(px))
                ix1 = (ix0 + 1) % COLS
                frac = px - math.floor(px)
                for row in range(top_y, ROWS):
                    base_val = 0.54
                    if row == top_y and neon_rim:
                        base_val = 0.68
                    if lx == 0:
                        _fset_max(buf, ix0, row, base_val * (1.0 - frac * 0.6))
                        _fset_max(buf, ix1, row, base_val * frac)
                    else:
                        _fset_max(buf, ix0, row, base_val)
                        if frac > 0.35:
                            _fset_max(buf, ix1, row, base_val)

            # Recessed dark neon window cutouts & twinkling bright windows (3)
            for wx, wy, wp, blink in windows:
                wpx = (wx - mid_off) % COLS
                tw = 0.5 + 0.5 * math.sin(math.tau * u * (5.0 if blink else 2.0) + wp)
                wval = 0.92 if tw > 0.42 else 0.0
                # Carve gently only when window center lands on pixel
                ix = int(round(wpx)) % COLS
                if wval > 0.5:
                    buf[wy][ix] = max(buf[wy][ix], 0.92 * (0.7 + 0.3 * tw))
                else:
                    buf[wy][ix] = min(buf[wy][ix], 0.24)

        # Low-altitude foreground flying cars zipping right in front of towers
        for c in cars:
            if c["y"] >= 5.0:
                span = COLS + c["len"] + 8.0
                if c["dir"] > 0:
                    hx = ((c["phase"] + u * c["speed_wraps"]) % 1.0) * span - c["len"] - 4.0
                    tx = hx - c["len"]
                else:
                    hx = COLS + c["len"] + 4.0 - ((c["phase"] + u * c["speed_wraps"]) % 1.0) * span
                    tx = hx + c["len"]
                _draw_line_f(buf, tx, c["y"], hx, c["y"], 0.20, c["lvl"], thickness=0.75)
                _splat_soft(buf, hx, c["y"], 1.0, 0.95)

        grids.append(_quantize(buf))

    return ("cyber_city.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 4. Pong Rally
# ---------------------------------------------------------------------------
def make_pong_rally() -> tuple[str, list[list[int]], int]:
    """Fast, silky AI-vs-AI Pong rally with glowing paddles, sub-pixel ball,
    fading comet trail, and paddle impact glow."""
    n_frames = 220

    # Closed rally of 6 paddle hits (exact loop back to start state!)
    # Each leg: (end_frame, start_y, end_y_unfolded)
    # Using triangle reflection in [y_min, y_max] gives silky natural wall bounces.
    y_min, y_max = 0.45, 9.55
    span = y_max - y_min

    def fold_y(y_raw: float) -> float:
        m = (y_raw - y_min) % (2.0 * span)
        return y_min + (m if m <= span else 2.0 * span - m)

    # Paddle hit keyframes: (frame, side 'L'|'R', y_hit)
    hits = [
        (0, "L", 5.0),
        (36, "R", 2.2),
        (72, "L", 8.0),
        (110, "R", 6.8),
        (146, "L", 1.8),
        (182, "R", 7.6),
        (220, "L", 5.0),
    ]
    # Unfolded delta y per leg chooses fun multi-bank shots!
    leg_dy = [
        14.2,   # L -> R (bounces off bottom & top!)
        -11.8,  # R -> L
        16.8,   # L -> R (fast double-bank!)
        -13.2,  # R -> L
        14.6,   # L -> R
        -11.6,  # R -> L (returns smoothly to y=5.0)
    ]

    x_left, x_right = 2.2, COLS - 3.2

    def ball_pos(f: int) -> tuple[float, float]:
        ff = f % n_frames
        for i in range(len(hits) - 1):
            f0, s0, y0 = hits[i]
            f1, s1, _ = hits[i + 1]
            if f0 <= ff <= f1:
                t = (ff - f0) / (f1 - f0)
                bx = x_left + (x_right - x_left) * t if s0 == "L" else x_right - (x_right - x_left) * t
                by = fold_y(y0 + leg_dy[i] * t)
                return bx, by
        return x_left, 5.0

    # Correct leg_dy so every leg ends at the exact next hit y (mod reflection)
    # Build exact smooth unfolded endpoints that fold to hits[i+1][2]:
    exact_legs = []
    for i in range(len(hits) - 1):
        f0, s0, y0 = hits[i]
        f1, s1, _ = hits[i + 1]
        y_target_folded = hits[i + 1][2]
        # Find nearest unfolded y matching target_folded to desired bank count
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

    # Smooth periodic AI paddle positions: track intercept with eased anticipation
    def paddle_y(f: int, side: str) -> float:
        # Collect hits for this side plus wrapped copies
        pts = [(hf, hy) for hf, hs, hy in hits[:-1] if hs == side]
        # Build periodic segments
        ext = [(hf - n_frames, hy) for hf, hy in pts] + pts + [(hf + n_frames, hy) for hf, hy in pts]
        for i in range(len(ext) - 1):
            f0, y0 = ext[i]
            f1, y1 = ext[i + 1]
            if f0 <= f <= f1:
                t = (f - f0) / (f1 - f0)
                # Slight idle drift then lock-in near arrival
                e = _ease_in_out(t)
                _, cur_by = ball_pos_exact(f)
                drift = 0.32 * (cur_by - (y0 + (y1 - y0) * e)) * math.sin(math.pi * t)
                return _clamp(y0 + (y1 - y0) * e + drift, 1.35, 8.65)
        return 5.0

    # Precompute hit glow frames
    hit_events = [(hf, hs, hy) for hf, hs, hy in hits[:-1]]

    grids: list[list[int]] = []
    for f in range(n_frames):
        buf = _blank_float()

        # Subtle dashed center net (level 1)
        for ny in range(0, ROWS, 2):
            _fset_max(buf, 21, ny, 0.22)
            _fset_max(buf, 22, ny, 0.16)

        # Left and right glowing paddles
        ly = paddle_y(f, "L")
        ry = paddle_y(f, "R")

        for side, px, py in (("L", 1.0, ly), ("R", COLS - 2.0, ry)):
            # Check impact glow
            glow = 0.0
            for hf, hs, hy in hit_events:
                if hs == side:
                    dt = (f - hf) % n_frames
                    if dt <= 10:
                        glow = max(glow, 1.0 - dt / 10.0)

            _draw_line_f(buf, px, py - 1.15, px, py + 1.15, 0.58 + 0.36 * glow, 0.58 + 0.36 * glow, thickness=0.85)
            _splat_soft(buf, px, py, 1.0, 0.92 + 0.4 * glow)

            if glow > 0.05:
                inward = 1.0 if side == "L" else -1.0
                for off_y in (-1.2, 0.0, 1.2):
                    _splat_soft(buf, px + inward * (1.2 + (1.0 - glow) * 1.4), py + off_y * (1.0 - glow * 0.3), 0.78 * glow, 0.95)

        # Fading comet trail behind the ball
        trail_len = 13
        for k in range(trail_len, 0, -1):
            t = 1.0 - k / (trail_len + 1)
            tx, ty = ball_pos_exact(f - k * 0.65)
            _splat_soft(buf, tx, ty, 0.16 + 0.58 * (t * t), 0.68 + 0.22 * t)

        # Bright white-hot ball core
        bx, by = ball_pos_exact(f)
        _splat_soft(buf, bx, by, 1.0, 0.96)

        # Subtle wall bounce shimmer when ball kisses top or bottom
        if by < 0.95 or by > ROWS - 1.95:
            wy = 0.0 if by < 0.95 else ROWS - 1.0
            _splat_soft(buf, bx, wy, 0.62, 1.8)

        grids.append(_quantize(buf))

    return ("pong_rally.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 5. Breakout
# ---------------------------------------------------------------------------
def make_breakout() -> tuple[str, list[list[int]], int]:
    """Smooth Breakout arcade demo: glowing ball with trail smashing shaded
    brick rows (3/2/1) with tiny spark puffs, resetting smoothly on loop."""
    rng = random.Random(405)
    n_frames = 240

    # 3 shaded rows of 7 bricks (width 5, gap 1 => x=1..41)
    brick_cols = 7
    brick_w = 5
    brick_gap = 1
    brick_x0 = 1
    row_lvls = [0.96, 0.62, 0.32]  # levels 3, 2, 1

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

    # Pre-simulate a smooth deterministic physics rally for frames 0..195
    # Guarantee plenty of brick hits and clean paddle returns!
    sim_frames = 198
    bx, by = 22.0, 8.8
    vx, vy = 0.44, -0.34
    ball_trace: list[tuple[float, float]] = []
    paddle_trace: list[float] = []
    spark_events: list[tuple[int, float, float, list[tuple[float, float]]]] = []

    px = bx
    paddle_y = 10.0

    for f in range(sim_frames):
        ball_trace.append((bx, by))
        # Smoothly glide paddle to intercept bx
        px += (bx - px) * 0.24
        px = _clamp(px, 3.0, COLS - 4.0)
        paddle_trace.append(px)

        nx = bx + vx
        ny = by + vy

        # Wall bounces
        if nx < 0.6:
            nx = 0.6 + (0.6 - nx)
            vx = abs(vx)
        elif nx > COLS - 1.6:
            nx = (COLS - 1.6) - (nx - (COLS - 1.6))
            vx = -abs(vx)

        if ny < 0.2:
            ny = 0.2 + (0.2 - ny)
            vy = abs(vy)

        # Brick collisions
        hit_brick = None
        for b in bricks:
            if b["dead_at"] is not None:
                continue
            if (b["x"] - 0.5 <= nx <= b["x"] + brick_w - 0.5) and (b["y"] - 0.45 <= ny <= b["y"] + 0.55):
                hit_brick = b
                break

        if hit_brick is not None:
            hit_brick["dead_at"] = f
            # Bounce direction based on entry
            if by > hit_brick["y"] + 0.55 or by < hit_brick["y"] - 0.45:
                vy = -vy
            else:
                vx = -vx
            # Tiny deterministic spark puff
            sp = []
            for k in range(6):
                ang = k * (math.tau / 6.0) + rng.uniform(-0.25, 0.25)
                spd = rng.uniform(0.14, 0.30)
                sp.append((math.cos(ang) * spd, math.sin(ang) * spd * 0.7))
            spark_events.append((f, hit_brick["x"] + 2.0, float(hit_brick["y"]), sp))

        # Paddle bounce
        if ny >= 9.25 and vy > 0:
            ny = 9.25
            vy = -abs(vy)
            # Nudge angle slightly off paddle offset so action varies richly
            offset = (nx - px) * 0.055
            vx = _clamp(vx + offset, -0.58, 0.58)
            if abs(vx) < 0.26:
                vx = 0.30 if vx >= 0 else -0.30
            # Keep vertical speed lively
            vy = -_clamp(abs(vy) * 1.01, 0.28, 0.38)
            # Tiny bounce glow spark
            spark_events.append((f, nx, 9.5, [(-0.2, -0.18), (0.2, -0.18), (0.0, -0.24)]))

        bx, by = nx, ny

    # Smooth reset transition (frames 198..239):
    # Ball arcs gracefully back to (22.0, 8.8), paddle glides to 22.0,
    # and destroyed bricks sweep back in with a shimmering wave!
    end_bx, end_by = ball_trace[-1]
    end_px = paddle_trace[-1]
    reset_len = n_frames - sim_frames
    for i in range(reset_len):
        t = (i + 1) / reset_len
        e = _ease_in_out(t)
        rx = end_bx + (22.0 - end_bx) * e
        # Gentle upward reset arc staying clear of top bricks
        ry = end_by + (8.8 - end_by) * e - math.sin(math.pi * t) * 2.4
        ry = _clamp(ry, 4.0, 9.1)
        ball_trace.append((rx, ry))
        paddle_trace.append(end_px + (22.0 - end_px) * e)

    grids: list[list[int]] = []
    for f in range(n_frames):
        buf = _blank_float()

        # Draw bricks
        for b in bricks:
            da = b["dead_at"]
            alive = True
            val = b["lvl"]
            if da is not None and f >= da:
                if f < sim_frames:
                    alive = False
                else:
                    # Shimmering left-to-right neon rebuild wave during reset!
                    wave_t = (f - sim_frames) / reset_len
                    thresh = (b["c"] + b["r"] * 0.45) / (brick_cols + 1.0)
                    if wave_t < thresh:
                        alive = False
                    elif wave_t < thresh + 0.16:
                        # Bright materialization glint
                        val = 0.98
            if alive:
                for lx in range(brick_w):
                    _fset_max(buf, b["x"] + lx, b["y"], val)
                    # Subtle bright center glint inside dim/mid bricks so {0,1,3} sparkles too
                    if b["r"] == 2 and lx == 2 and alive:
                        _fset_max(buf, b["x"] + lx, b["y"], max(val, 0.34))

        # Spark puffs from brick breaks and paddle bounces
        for sf, sx, sy, sp in spark_events:
            dt = f - sf
            if 0 <= dt <= 12:
                fade = 1.0 - dt / 12.0
                for svx, svy in sp:
                    _splat_soft(buf, sx + svx * (dt + 0.8), sy + svy * (dt + 0.8), fade * 0.92, 0.85)

        # Fading ball trail
        for k in range(10, 0, -1):
            t = 1.0 - k / 11.0
            tx, ty = ball_trace[(f - k) % n_frames]
            _splat_soft(buf, tx, ty, 0.14 + 0.54 * (t * t), 0.72 + 0.25 * t)

        # Glowing ball
        cbx, cby = ball_trace[f]
        _splat_soft(buf, cbx, cby, 1.0, 0.98)

        # Smooth glowing paddle at y=10
        cpx = paddle_trace[f]
        _draw_line_f(buf, cpx - 2.6, paddle_y, cpx + 2.6, paddle_y, 0.62, 0.62, thickness=0.8)
        _draw_line_f(buf, cpx - 1.2, paddle_y, cpx + 1.2, paddle_y, 0.96, 0.96, thickness=0.85)

        grids.append(_quantize(buf))

    return ("breakout.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 6. Laser Grid (Outrun / Synthwave)
# ---------------------------------------------------------------------------
def make_laser_grid() -> tuple[str, list[list[int]], int]:
    """Outrun/synthwave perspective floor grid rushing toward the viewer under
    a glowing pulsing retro horizon sun."""
    rng = random.Random(406)
    n_frames = 180
    vx, vy = (COLS - 1) * 0.5, 4.0

    stars = []
    for _ in range(14):
        sx = rng.randint(0, COLS - 1)
        sy = rng.randint(0, 3)
        if abs(sx - vx) > 7.5:
            stars.append((sx, sy, rng.uniform(0.0, math.tau)))

    # 11 perspective floor rays fanning from horizon vanishing point
    ray_x_bottoms = [-22.0 + i * 8.8 for i in range(11)]

    grids: list[list[int]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames
        pulse = 0.5 + 0.5 * math.sin(math.tau * u * 2.0)

        # Stars in dark upper sky flanking sun
        for sx, sy, sp in stars:
            tw = 0.5 + 0.5 * math.sin(math.tau * u * 3.0 + sp)
            _fset_max(buf, sx, sy, 0.14 + 0.22 * tw)

        # Glowing pulsing retro horizon sun with classic scan slices
        sun_rx = 7.4 + 0.45 * pulse
        sun_ry = 4.2 + 0.25 * pulse
        for y in range(0, 5):
            for x in range(COLS):
                dx = (x - vx) / sun_rx
                dy = (y - 4.0) / sun_ry
                d = math.hypot(dx, dy)
                if d < 1.35:
                    if d < 0.72:
                        val = 0.96 - 0.10 * d
                    elif d < 1.0:
                        val = 0.62 + 0.24 * (1.0 - (d - 0.72) / 0.28)
                    else:
                        # Atmospheric halo
                        val = (0.28 + 0.10 * pulse) * (1.0 - (d - 1.0) / 0.35)
                    # Classic synthwave horizontal cut-lines on lower sun half
                    if d < 1.0 and y in (2, 3):
                        gap_wave = math.sin((y + u * 2.0) * 6.0)
                        if y == 3 and abs(dx) < 0.95 and gap_wave > 0.15:
                            val *= 0.22
                        elif y == 2 and abs(dx) < 0.9 and gap_wave > 0.62:
                            val *= 0.35
                    _fset_max(buf, x, y, val)

        # Horizon line glowing brightest beneath sun
        for x in range(COLS):
            hdist = abs(x - vx) / (COLS * 0.5)
            hval = 0.36 + 0.62 * math.exp(-hdist * hdist * 4.5) * (0.85 + 0.15 * pulse)
            _fset_max(buf, x, 4, hval)

        # Perspective vertical rails radiating cleanly from horizon over dark floor
        for bx in ray_x_bottoms:
            _draw_line_f(buf, vx, 4.5, bx, 10.6, 0.19, 0.52, thickness=0.70)

        # Scrolling horizontal perspective bars (4 crisp fast cycles per loop => 0 dups!)
        n_bars = 4
        bar_phase = (u * 4.0) % 1.0
        for i in range(n_bars):
            z = (i + (1.0 - bar_phase)) / n_bars  # z in (0..1], shrinks toward viewer
            # Map depth z -> screen y in [4.5..10.5] with perspective acceleration
            screen_y = 4.2 + 6.5 / (z * 3.2 + 0.92)
            if 4.5 <= screen_y <= 10.6:
                proximity = _clamp((screen_y - 4.5) / 5.7, 0.0, 1.0)
                val = 0.24 + 0.76 * (proximity ** 1.05)
                _draw_line_f(buf, 0.0, screen_y, COLS - 1.0, screen_y, val, val, thickness=0.72)
                # Bright specular glints where bars cross vertical rays
                if proximity > 0.22:
                    t_y = (screen_y - 4.4) / (10.6 - 4.4)
                    for bx in ray_x_bottoms:
                        ix = vx + (bx - vx) * t_y
                        if -0.5 <= ix <= COLS - 0.5:
                            _splat_soft(buf, ix, screen_y, min(1.0, val + 0.32), 0.88)

        grids.append(_quantize(buf))

    return ("laser_grid.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 7. Portal Jump
# ---------------------------------------------------------------------------
def make_portal_jump() -> tuple[str, list[list[int]], int]:
    """Shimmering vertical elliptical warp portal pulsing in the center as
    energy rings pull inward and a comet-tailed orb zips through."""
    rng = random.Random(407)
    n_frames = 180
    cx, cy = (COLS - 1) * 0.5, (ROWS - 1) * 0.5

    # Ambient stardust pulled toward portal
    motes = []
    for _ in range(18):
        side = -1.0 if rng.random() < 0.5 else 1.0
        motes.append((side, rng.uniform(0.0, 1.0), rng.uniform(-3.6, 3.6), rng.uniform(0.6, 1.0)))

    # Orb passes through portal TWICE per loop (left->right then right->left)
    def orb_state(ft: float) -> tuple[float, float, float, bool]:
        u = (ft % n_frames) / n_frames
        if u < 0.5:
            p = u * 2.0  # 0..1 left -> right
            # Enter portal smoothly at p=0.47, re-emerge at p=0.53
            if 0.46 < p < 0.54:
                return cx, cy, 1.0, False
            x = -3.0 + p * (COLS + 6.0)
            y = cy + math.sin(p * math.tau * 1.0) * 2.2
            size = 1.05 - 0.35 * math.exp(-((p - 0.5) * 9.0) ** 2)
            return x, y, size, True
        else:
            p = (u - 0.5) * 2.0  # 0..1 right -> left
            if 0.46 < p < 0.54:
                return cx, cy, 1.0, False
            x = (COLS + 3.0) - p * (COLS + 6.0)
            y = cy - math.sin(p * math.tau * 1.0) * 2.4
            size = 1.05 - 0.35 * math.exp(-((p - 0.5) * 9.0) ** 2)
            return x, y, size, True

    grids: list[list[int]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames

        # Portal flash whenever orb passes through center (u ~ 0.25 and 0.75)
        flash1 = math.exp(-(((u - 0.25) * 18.0) ** 2))
        flash2 = math.exp(-(((u - 0.75) * 18.0) ** 2))
        flash = max(flash1, flash2)

        pulse = 0.5 + 0.5 * math.sin(math.tau * u * 3.0)

        # Ambient dust streaks sucked into portal
        for side, ph, y_off, br in motes:
            mt = (ph + u * 2.0) % 1.0
            dist = (1.0 - mt) * 19.5
            mx = cx + side * dist
            my = cy + y_off * (1.0 - mt) * (1.0 - mt)
            val = (0.16 + 0.28 * mt) * br
            _splat_soft(buf, mx, my, val, 0.75)

        # Concentric energy rings pulling inward (4 seamless rings)
        n_rings = 4
        for i in range(n_rings):
            rt = (i / n_rings + u * 2.0) % 1.0
            inv = 1.0 - rt
            rx = 1.2 + inv * 14.5
            ry = 0.7 + inv * 5.2
            ring_val = (0.18 + 0.58 * math.sin(math.pi * rt)) * (0.85 + 0.25 * flash)
            if ring_val > 0.14:
                steps = 40
                for k in range(steps):
                    a = math.tau * k / steps
                    # Subtle swirl wobble
                    wob = 0.3 * math.sin(a * 3.0 + u * math.tau * 2.0)
                    px = cx + (rx + wob) * math.cos(a)
                    py = cy + ry * math.sin(a)
                    _splat_soft(buf, px, py, ring_val, 0.72)

        # Shimmering central vertical elliptical portal rim
        prx = 4.6 + 0.55 * pulse + 1.4 * flash
        pry = 4.2 + 0.3 * pulse + 0.5 * flash
        rim_steps = 48
        for k in range(rim_steps):
            a = math.tau * k / rim_steps
            shimmer = 0.5 + 0.5 * math.sin(a * 4.0 - u * math.tau * 6.0)
            px = cx + prx * math.cos(a)
            py = cy + pry * math.sin(a)
            rv = 0.52 + 0.36 * shimmer + 0.28 * flash
            _splat_soft(buf, px, py, min(1.0, rv), 0.92)

        # Orbiting blazing plasma nodes on portal rim
        for node in range(3):
            na = u * math.tau * 3.0 + node * (math.tau / 3.0)
            for tail in range(6):
                ta = na - tail * 0.14
                _splat_soft(buf, cx + prx * math.cos(ta), cy + pry * math.sin(ta), 0.98 - tail * 0.13, 0.95)

        # Swirling bright vortex core glow
        _splat_soft(buf, cx, cy, 0.42 + 0.22 * pulse + 0.48 * flash, 2.5 + 1.2 * flash)

        # Comet-tailed orb zipping through the portal
        for k in range(14, 0, -1):
            tx, ty, ts, vis = orb_state(f - k * 0.7)
            if vis:
                t = 1.0 - k / 15.0
                _splat_soft(buf, tx, ty, 0.14 + 0.62 * (t * t), 0.68 + 0.38 * t * ts)
        ox, oy, osz, ovis = orb_state(f)
        if ovis:
            _splat_soft(buf, ox, oy, 1.0, 1.22 * osz)

        grids.append(_quantize(buf))

    return ("portal_jump.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 8. UFO Abduction
# ---------------------------------------------------------------------------
def make_ufo_abduction() -> tuple[str, list[list[int]], int]:
    """Sleek saucer gliding across a starry sky, halting over the ground,
    casting a pulsing volumetric tractor beam that levitates glowing orbs up."""
    rng = random.Random(408)
    n_frames = 220

    stars = [(rng.randint(0, COLS - 1), rng.randint(0, 7), rng.uniform(0.0, math.tau)) for _ in range(14)]

    # Gentle terrain profile on bottom row(s)
    ground_y = [10 if 11 <= x <= 32 else (9 if x in (3, 4, 5, 38, 39) else 10) for x in range(COLS)]

    # Levitating orbs inside beam (start_frame, end_frame, phase_sway)
    orbs = [
        (66, 114, 0.0),
        (92, 138, 2.1),
        (114, 156, 4.2),
    ]

    def ufo_pose(f: int) -> tuple[float, float, float]:
        """Return (x, y, beam_strength)."""
        bob = 0.28 * math.sin(math.tau * f / n_frames * 5.0)
        if f < 44:
            t = _ease_in_out(f / 44.0)
            return -7.0 + (21.5 + 7.0) * t, 2.1 + bob, 0.0
        elif f < 58:
            t = (f - 44) / 14.0
            return 21.5, 2.0 + bob * 0.7, _ease_in_out(t)
        elif f < 162:
            return 21.5, 1.95 + bob * 0.65, 1.0
        elif f < 178:
            t = (f - 162) / 16.0
            return 21.5, 2.0 + bob * 0.7, 1.0 - _ease_in_out(t)
        else:
            t = (f - 178) / (n_frames - 178)
            # Crisp accelerating warp-out to right edge
            e = t * t * (2.2 - 1.2 * t)
            return 21.5 + (51.0 - 21.5) * e, 2.0 - 0.5 * t + bob * 0.3, 0.0

    grids: list[list[int]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames

        # Twinkling stars (multi-harmonic shimmer keeps sky alive even off-screen)
        for idx_s, (sx, sy, sp) in enumerate(stars):
            harm = 7.0 + (idx_s % 5) * 3.0
            tw = 0.5 + 0.5 * math.sin(math.tau * u * harm + sp)
            _fset_max(buf, sx, sy, 0.11 + 0.28 * tw)

        ux, uy, beam = ufo_pose(f)

        # Ground silhouette
        for gx in range(COLS):
            gy = ground_y[gx]
            for ry in range(gy, ROWS):
                _fset_max(buf, gx, ry, 0.24)

        # Pulsing volumetric tractor beam cone
        if beam > 0.02:
            beam_len = 8.4 * beam
            y_start = uy + 1.0
            y_end = y_start + beam_len
            # Exact periodic upward wave phase (12 full cycles per loop => seamless & crisp!)
            pulse_phase = u * math.tau * 12.0
            for ry in range(int(math.floor(y_start)), ROWS):
                if ry > y_end:
                    break
                frac = _clamp((ry - y_start) / 7.8, 0.0, 1.0)
                half_w = 1.6 + frac * 6.8
                # Shimmering upward volumetric wave bands inside beam
                wave = 0.5 + 0.5 * math.sin(ry * 1.35 + pulse_phase)
                for rx in range(max(0, int(ux - half_w - 1)), min(COLS, int(ux + half_w + 2))):
                    dx = abs(rx - ux)
                    if dx <= half_w:
                        edge = dx / half_w
                        # Brighter glowing cone walls + pulsing interior waves
                        bval = beam * (0.18 + 0.34 * wave + (0.36 if edge > 0.72 else 0.0))
                        _fset_max(buf, rx, ry, bval)
            # Glowing ground hotspot directly under full beam
            if beam > 0.45:
                for rx in range(15, 29):
                    d = abs(rx - ux) / 7.0
                    if d <= 1.0:
                        _fset_max(buf, rx, 10, max(0.32, beam * (0.95 - 0.65 * d)))

        # Levitating glowing orbs rising up inside the beam
        capture_flash = 0.0
        for sf, ef, ph in orbs:
            if sf <= f <= ef:
                t = (f - sf) / (ef - sf)
                # Smooth accelerating lift toward saucer emitter
                e = t * (0.45 + 0.55 * t)
                oy = 9.8 - e * 6.9
                sway = (1.0 - t * 0.65) * (1.8 * math.sin(t * math.tau * 1.8 + ph))
                ox = ux + sway
                # Trailing tiny sparkles below orb
                for k in range(1, 5):
                    _splat_soft(buf, ox - math.cos(t * 9.0 + ph) * 0.35, oy + k * 0.6, 0.42 * (1.0 - k / 5.0), 0.72)
                _splat_soft(buf, ox, oy, 1.0, 1.12)
            elif ef < f <= ef + 6:
                capture_flash = max(capture_flash, 1.0 - (f - ef) / 6.0)

        # Sleek flying saucer
        # Exhaust streak when zooming out at end of loop
        if f >= 178:
            t_out = (f - 178) / (n_frames - 178)
            trail_l = 4.0 + 10.0 * t_out
            _draw_line_f(buf, ux - trail_l, uy, ux - 3.5, uy, 0.16, 0.88, thickness=0.8)

        # Saucer top glass dome
        _draw_line_f(buf, ux - 1.6, uy - 0.9, ux + 1.6, uy - 0.9, 0.58, 0.58, thickness=0.82)
        _splat_soft(buf, ux, uy - 1.0, 0.95, 0.95)

        # Main curved metallic hull with chase lights (level 3 cycling marquee!)
        hull_w = 4.2
        _draw_line_f(buf, ux - hull_w, uy, ux + hull_w, uy, 0.46, 0.46, thickness=0.82)
        _draw_line_f(buf, ux - 2.6, uy, ux + 2.6, uy, 0.66, 0.66, thickness=0.82)
        # Exact integer wraps over 220 frames (22 marquee passes => continuous 58 FPS sparkle!)
        chase_pos = (u * 22.0) % 1.0
        for k in range(3):
            lx = ux - 3.3 + ((chase_pos + k / 3.0) % 1.0) * 6.6
            _splat_soft(buf, lx, uy, 1.0, 0.85)

        # Underside emitter glow
        em_val = 0.50 + 0.48 * max(beam, capture_flash)
        _draw_line_f(buf, ux - 1.5, uy + 0.9, ux + 1.5, uy + 0.9, em_val * 0.85, em_val * 0.85, thickness=0.85)
        if capture_flash > 0.05:
            _splat_soft(buf, ux, uy + 0.6, 1.0, 2.0 * capture_flash)

        grids.append(_quantize(buf))

    return ("ufo_abduction.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 9. Missile Command
# ---------------------------------------------------------------------------
def make_missile_command() -> tuple[str, list[list[int]], int]:
    """Incoming diagonal missile trails intercepted by soaring defensive shots
    bursting into expanding glowing shockwave domes."""
    rng = random.Random(409)
    n_frames = 220

    stars = [(rng.randint(0, COLS - 1), rng.randint(0, 6), rng.uniform(0.0, math.tau)) for _ in range(10)]
    turrets = (9.0, 34.0)

    # Low city blocks on rows 9..10 protecting skyline
    city_blocks = [
        (1, 3, 1),
        (5, 2, 1),
        (13, 4, 2),
        (18, 3, 1),
        (22, 4, 2),
        (27, 4, 1),
        (38, 4, 2),
    ]

    # 7 choreographed incoming threats distributed seamlessly across the loop!
    # (start_frame, x_start, x_impact, y_impact, travel_frames)
    threats = [
        (6, 4.0, 15.0, 4.4, 34),
        (34, 39.0, 29.0, 3.8, 32),
        (68, 20.0, 23.0, 5.2, 30),
        (98, 42.0, 31.5, 4.6, 36),
        (130, 1.5, 11.5, 3.4, 34),
        (160, 30.0, 22.0, 4.2, 32),
        (190, 13.0, 20.5, 3.6, 30),
    ]

    grids: list[list[int]] = []
    for f in range(n_frames):
        buf = _blank_float()
        u = f / n_frames

        # Faint background stars (gentle harmonic twinkle keeps night sky alive every frame)
        for sx, sy, sp in stars:
            tw = 0.5 + 0.5 * math.sin(math.tau * u * 5.0 + sp)
            if tw > 0.28:
                _fset_max(buf, sx, sy, 0.14 + 0.18 * tw)

        # Low silhouette city & missile battery turrets
        for bx, bw, bh in city_blocks:
            for lx in range(bw):
                for ry in range(ROWS - bh, ROWS):
                    _fset_max(buf, bx + lx, ry, 0.28)
            if bw >= 3:
                _fset_max(buf, bx + 1, ROWS - bh, 0.55)

        for tx in turrets:
            _draw_line_f(buf, tx - 1.5, 10.0, tx + 1.5, 10.0, 0.56, 0.56, thickness=0.8)
            _splat_soft(buf, tx, 9.2, 0.65, 0.85)

        # Missiles, interceptors, and expanding shockwave domes (modulo loop!)
        for sf, x0, ix, iy, dur in threats:
            dt = (f - sf) % n_frames
            hit_t = dur
            def_lead = 14
            exp_dur = 22

            # Incoming diagonal missile trail
            if 0 <= dt < hit_t:
                t = dt / hit_t
                mx = x0 + (ix - x0) * t
                my = -0.4 + (iy + 0.4) * t
                # Long slender fading contrail (1 -> 2)
                tail_t = max(0.0, t - 0.55)
                tx0 = x0 + (ix - x0) * tail_t
                ty0 = -0.4 + (iy + 0.4) * tail_t
                _draw_line_f(buf, tx0, ty0, mx, my, 0.15, 0.58, thickness=0.7)
                _splat_soft(buf, mx, my, 0.98, 0.9)

            # Defensive interceptor soaring from nearest turret
            if hit_t - def_lead <= dt < hit_t:
                lt = (dt - (hit_t - def_lead)) / def_lead
                tur_x = turrets[0] if abs(ix - turrets[0]) <= abs(ix - turrets[1]) else turrets[1]
                dx = tur_x + (ix - tur_x) * lt
                dy = 9.0 + (iy - 9.0) * lt
                _draw_line_f(buf, tur_x, 9.0, dx, dy, 0.18, 0.72, thickness=0.72)
                _splat_soft(buf, dx, dy, 1.0, 0.92)
                # Muzzle flash on launch
                if lt < 0.25:
                    _splat_soft(buf, tur_x, 8.9, 1.0 - lt * 2.5, 1.35)

            # Expanding glowing shockwave dome burst
            if hit_t <= dt <= hit_t + exp_dur:
                et = (dt - hit_t) / exp_dur
                radius = 0.9 + et * 5.2
                # Bright solid core early, then expanding ring fading 3->2->1->0
                if et < 0.22:
                    _splat_soft(buf, ix, iy, 1.0, radius * 1.15)
                else:
                    ring_val = (1.0 - (et - 0.22) / 0.78) * 0.96
                    # Subtle fading smoke inside
                    _splat_soft(buf, ix, iy, ring_val * 0.32, radius * 0.75)
                    steps = 36
                    for k in range(steps):
                        a = math.tau * k / steps
                        px = ix + radius * 1.18 * math.cos(a)
                        py = iy + radius * 0.76 * math.sin(a)
                        _splat_soft(buf, px, py, ring_val, 0.85)
                # Keep lingering fade of intercepted trail during early flash
                if et < 0.45:
                    f_tr = 1.0 - et / 0.45
                    _draw_line_f(buf, x0, -0.4, ix, iy, 0.0, 0.34 * f_tr, thickness=0.7)

        grids.append(_quantize(buf))

    return ("missile_command.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 10. Glitch Signal
# ---------------------------------------------------------------------------
def make_glitch_signal() -> tuple[str, list[list[int]], int]:
    """Cyberpunk CRT signal: sleek geometric wave & bars struck periodically by
    horizontal scanline tear glitches, static snow bursts, and smooth recovery."""
    rng = random.Random(410)
    n_frames = 200

    # Pre-generate deterministic glitch bursts (start, peak, end, severity)
    bursts = [
        (36, 44, 56, 0.72),
        (102, 114, 130, 1.0),
        (164, 171, 182, 0.65),
    ]

    # Deterministic per-frame row shifts and snow specs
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
            # Horizontal scanline tear bands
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

            # Static snow speckles / short horizontal tear bars
            n_snow = int(6 + 26 * sev)
            for _ in range(n_snow):
                sy = rng.randint(0, ROWS - 1)
                sx = rng.randint(0, COLS - 1)
                sv = rng.choice((0.28, 0.58, 0.95)) * (0.65 + 0.35 * sev)
                snow.append((sx, sy, sv))
                if rng.random() < 0.35 * sev:
                    for ox in range(1, rng.randint(2, 4)):
                        snow.append(((sx + ox) % COLS, sy, sv * 0.85))
        frame_shifts.append(shifts)
        frame_snow.append(snow)

    grids: list[list[int]] = []
    for f in range(n_frames):
        clean = _blank_float()
        u = f / n_frames

        # Current glitch severity
        sev = 0.0
        v_roll = 0
        for s0, pk, s1, amp in bursts:
            if s0 <= f <= s1:
                if f <= pk:
                    sev = amp * ((f - s0) / max(1, pk - s0))
                else:
                    sev = amp * (1.0 - (f - pk) / max(1, s1 - pk))
                if amp >= 0.95 and abs(f - pk) <= 3:
                    v_roll = 1 if (f % 2 == 0) else -1
                break

        # Subtle CRT corner brackets
        for cx, cy in ((0, 0), (1, 0), (0, 1), (43, 0), (42, 0), (43, 1), (0, 10), (1, 10), (0, 9), (43, 10), (42, 10), (43, 9)):
            _fset_max(clean, cx, cy, 0.28 + 0.16 * math.sin(math.tau * u * 4.0))

        # Flanking geometric telemetry bars (left: x=2..6, right: x=37..41)
        for idx, bx in enumerate((2, 4, 6, 37, 39, 41)):
            h = 2.0 + 6.2 * (0.5 + 0.5 * math.sin(math.tau * u * 3.0 + idx * 1.15))
            top = 9.0 - h
            for ry in range(1, 10):
                if ry >= top:
                    val = 0.62 if (ry - top) < 2.2 else 0.30
                    _fset_max(clean, bx, ry, val)
            # Floating bright peak cap
            _splat_soft(clean, bx, max(1.0, top - 0.6), 0.96, 0.72)

        # Flowing central geometric dual-harmonic signal wave (x=9..34)
        for x in range(9, 35):
            nx = (x - 9) / 25.0
            env = math.sin(math.pi * nx)
            # Main carrier wave (bright 3)
            wy1 = 5.0 + (3.8 * math.sin(nx * math.tau * 2.0 - u * math.tau * 4.0) + 0.9 * math.sin(nx * math.tau * 5.0 + u * math.tau * 6.0)) * (0.38 + 0.62 * env)
            # Secondary harmonic wave (mid 2)
            wy2 = 5.0 + 2.7 * math.cos(nx * math.tau * 1.5 - u * math.tau * 3.0) * (0.4 + 0.6 * env)
            _splat_soft(clean, float(x), wy2, 0.56, 0.78)
            _splat_soft(clean, float(x), wy1, 0.98, 0.92)
            # Connect adjacent wave samples smoothly
            if x > 9:
                nx0 = (x - 10) / 25.0
                env0 = math.sin(math.pi * nx0)
                wy1p = 5.0 + (3.8 * math.sin(nx0 * math.tau * 2.0 - u * math.tau * 4.0) + 0.9 * math.sin(nx0 * math.tau * 5.0 + u * math.tau * 6.0)) * (0.38 + 0.62 * env0)
                _draw_line_f(clean, x - 1.0, wy1p, float(x), wy1, 0.92, 0.92, thickness=0.72)

        # Subtle center baseline dashes
        for x in range(10, 34, 3):
            _fset_max(clean, x, 5, 0.22)

        # Apply CRT scanline tear shifts, ghost echo, vertical roll, and static snow
        out_buf = _blank_float()
        shifts = frame_shifts[f]
        for y in range(ROWS):
            src_y = (y + v_roll) % ROWS
            sh = shifts[y]
            for x in range(COLS):
                sx = (x - sh) % COLS
                v = clean[src_y][sx]
                if v > 0.0:
                    _fset_max(out_buf, x, y, v)
                # Chromatic ghost echo offset during glitch
                if sev > 0.15:
                    gx = (x - sh - 3) % COLS
                    gv = clean[src_y][gx]
                    if gv > 0.65:
                        _fset_max(out_buf, x, y, 0.28 * sev)

        # Static snow overlay during glitch bursts
        for sx, sy, sv in frame_snow[f]:
            _fset_max(out_buf, sx, sy, sv)

        # Smooth horizontal scan-lock recovery bar right after major burst (130..142)
        if 130 <= f <= 142:
            lock_y = ((f - 130) / 12.0) * (ROWS - 1)
            _draw_line_f(out_buf, 0.0, lock_y, COLS - 1.0, lock_y, 0.78, 0.78, thickness=0.72)

        grids.append(_quantize(out_buf))

    return ("glitch_signal.gif", grids, TARGET_MS)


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
