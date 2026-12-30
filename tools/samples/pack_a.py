"""Pack A: 10 deterministic looping 44x11 LED badge animations (stdlib only).

All generators return ``(filename, grids, duration_ms)`` where:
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


def blank_grid() -> list[list[int]]:
    """Return an 11x44 grid filled with 0s (grid[y][x])."""
    return [[0] * COLS for _ in range(ROWS)]


def _set_max(grid: list[list[int]], x: int, y: int, val: int) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > grid[y][x]:
        grid[y][x] = val


# ---------------------------------------------------------------------------
# 1. Rain ripples
# ---------------------------------------------------------------------------
def make_rain_ripples() -> tuple[str, list[list[int]], int]:
    """Raindrops falling onto a pond with expanding elliptical ripples."""
    rng = random.Random(101)
    n_frames = 168
    duration_ms = 17
    orig_frames = 48.0

    # Curated well-spaced impact sites + deterministic jitter
    base_xs = [6, 16, 26, 36, 11, 22, 31, 40, 14, 29]
    drops = []
    for i, bx in enumerate(base_xs):
        t_hit = ((i * 5 + rng.randint(0, 1)) % 48) / orig_frames
        cx = max(4, min(COLS - 5, bx + rng.randint(-2, 2)))
        cy = rng.uniform(3.2, 8.6)
        drops.append((t_hit, cx, cy))

    grids: list[list[int]] = []
    life = 13.0
    fall_frames = 4.0

    def draw_ellipse(g: list[list[int]], cx: float, cy: float, rx: float, ry: float, lvl: int) -> None:
        steps = max(24, int(math.ceil(2.0 * math.pi * max(rx, ry) * 2.8)))
        for k in range(steps):
            ang = 2.0 * math.pi * k / steps
            px = int(round(cx + rx * math.cos(ang)))
            py = int(round(cy + ry * math.sin(ang)))
            _set_max(g, px, py, lvl)

    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()
        for t_hit, cx, cy in drops:
            # Falling drop before splash (continuous sub-pixel descent)
            age_before = ((t_hit - t) % 1.0) * orig_frames
            if 0.0 < age_before <= fall_frames:
                y_drop = cy - age_before * 1.4
                ix = int(round(cx))
                iy = int(round(y_drop))
                _set_max(g, ix, iy, 3 if age_before <= 2.2 else 2)
                _set_max(g, ix, int(round(y_drop - 1.0)), 1)

            # Splash and crisp expanding elliptical concentric ripples
            age = ((t - t_hit) % 1.0) * orig_frames
            if age < 1.0:
                ix, iy = int(round(cx)), int(round(cy))
                _set_max(g, ix, iy, 3)
                _set_max(g, ix - 1, iy, 3)
                _set_max(g, ix + 1, iy, 3)
                _set_max(g, ix - 1, iy - 1, 2)
                _set_max(g, ix + 1, iy - 1, 2)
                _set_max(g, ix, iy - 1, 2)
            elif age <= life:
                # Aspect-corrected ellipse for pond perspective
                rx1 = 1.0 + age * 0.56
                ry1 = 0.55 + age * 0.25
                rx2 = rx1 * 0.54
                ry2 = ry1 * 0.54

                if age <= 3.3:
                    lvl1 = 3
                    lvl2 = 2
                elif age <= 7.5:
                    lvl1 = 2
                    lvl2 = 1
                else:
                    lvl1 = 1
                    lvl2 = 1 if age <= 10.5 else 0

                if age <= 2.3:
                    _set_max(g, int(round(cx)), int(round(cy)), 3 if age <= 1.4 else 2)

                draw_ellipse(g, cx, cy, rx1, ry1, lvl1)
                if lvl2 > 0 and age >= 3.6:
                    draw_ellipse(g, cx, cy, rx2, ry2, lvl2)
        grids.append(g)

    return "rain_ripples.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 2. Starfield warp
# ---------------------------------------------------------------------------
def make_starfield() -> tuple[str, list[list[int]], int]:
    """3D warp-speed starfield flying outward from (21.5, 5.0) with streaks."""
    rng = random.Random(202)
    n_frames = 144
    duration_ms = 17
    cx, cy = 21.5, 5.0

    # 44 stars spread evenly around the viewing cone with staggered depths
    stars = []
    n_stars = 44
    for i in range(n_stars):
        angle = (2.0 * math.pi * i) / n_stars + rng.uniform(-0.14, 0.14)
        # Scale direction to fill both horizontal edges and top/bottom rows
        vx = math.cos(angle) * rng.uniform(0.90, 1.18)
        vy = math.sin(angle) * rng.uniform(0.90, 1.28)
        phase = rng.random()
        speed_mult = rng.choice((1, 1, 2))  # integer cycles for exact loop
        stars.append((vx, vy, phase, speed_mult))

    def project(vx: float, vy: float, t: float) -> tuple[float, float]:
        # Exponential radial acceleration simulating constant-velocity 3D warp
        k = 3.5
        r_norm = (math.exp(k * t) - 1.0) / (math.exp(k) - 1.0)
        return cx + vx * r_norm * 26.0, cy + vy * r_norm * 8.2

    grids: list[list[int]] = []
    for f in range(n_frames):
        g = blank_grid()
        for vx, vy, phase, mult in stars:
            t_now = (phase + (f * mult) / n_frames) % 1.0
            # Head brightness grows 1 -> 2 -> 3 as star approaches screen edge
            if t_now < 0.34:
                head_lvl = 1
            elif t_now < 0.62:
                head_lvl = 2
            else:
                head_lvl = 3

            hx, hy = project(vx, vy, t_now)
            # Short motion streak behind fast outer stars
            streak_len = 0.05 + 0.18 * (t_now ** 1.6)
            steps = 12
            for s in range(1, steps + 1):
                t_tail = t_now - streak_len * (s / steps)
                if t_tail < 0.0:
                    break
                tx, ty = project(vx, vy, t_tail)
                if s <= 2 and head_lvl >= 3:
                    tlvl = 2
                else:
                    tlvl = 1
                _set_max(g, int(round(tx)), int(round(ty)), tlvl)

            _set_max(g, int(round(hx)), int(round(hy)), head_lvl)

        grids.append(g)

    return "starfield.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 3. Audio equalizer (11 bands x 3px + 1px gap = 44 cols exact)
# ---------------------------------------------------------------------------
def make_equalizer() -> tuple[str, list[list[int]], int]:
    """11-band spectrum analyzer with bright peak-hold caps and glowing bars."""
    rng = random.Random(303)
    n_frames = 168
    duration_ms = 17
    n_bands = 11

    # Generate exact periodic continuous raw heights for each band
    raw_heights: list[list[float]] = []
    band_params = []
    for b in range(n_bands):
        # Bass (left) slightly punchier, treble (right) faster ripples
        f1 = 2 if b < 4 else (3 if b < 8 else 4)
        f2 = 3 if b < 5 else 5
        p1 = b * 0.65 + rng.uniform(-0.25, 0.25)
        p2 = b * 1.15 + rng.uniform(-0.35, 0.35)
        base = 3.2 - 0.12 * abs(b - 4.0)
        band_params.append((f1, f2, p1, p2, base))

    for f in range(n_frames):
        th = 2.0 * math.pi * f / n_frames
        # Subtle global beat pump (4 beats per loop)
        beat = 0.5 + 0.5 * math.sin(4.0 * th)
        beat_pulse = beat ** 2.4
        row_h = []
        for b in range(n_bands):
            f1, f2, p1, p2, base = band_params[b]
            w1 = 0.5 + 0.5 * math.sin(f1 * th + p1)
            w2 = 0.5 + 0.5 * math.sin(f2 * th + p2)
            beat_gain = 1.6 if b < 3 else (1.1 if b < 7 else 0.9)
            h = base + 3.2 * w1 + 2.1 * w2 + beat_gain * beat_pulse
            row_h.append(max(0.8, min(float(ROWS - 1), h)))
        raw_heights.append(row_h)

    # Scale peak-hold timing from original 48x60ms (~300ms hold, 9.17 rows/s decay)
    hold_duration = round(5 * 60 / duration_ms)
    fall_rate = 0.55 * (duration_ms / 60.0)

    # Compute seamless periodic peak-hold by running 3 full cycles and keeping cycle 3
    peaks = [0.0] * n_bands
    hold = [0] * n_bands
    peak_rows: list[list[int]] = [[0] * n_bands for _ in range(n_frames)]

    for step in range(3 * n_frames):
        f = step % n_frames
        for b in range(n_bands):
            h = raw_heights[f][b]
            if h >= peaks[b]:
                peaks[b] = h
                hold[b] = hold_duration
            elif hold[b] > 0:
                hold[b] -= 1
            else:
                peaks[b] = max(h, peaks[b] - fall_rate)
            if step >= 2 * n_frames:
                peak_rows[f][b] = min(ROWS - 1, int(round(peaks[b])))

    grids: list[list[int]] = []
    for f in range(n_frames):
        g = blank_grid()
        for b in range(n_bands):
            h = raw_heights[f][b]
            full_h = int(h)
            frac = h - full_h
            p = peak_rows[f][b]
            x0 = b * 4  # 3px wide + 1px gap
            for k in range(full_h):
                y = ROWS - 1 - k
                # Dim lower glow (1) transitioning to mid-lit body (2)
                lvl = 1 if k <= 1 else 2
                for dx in range(3):
                    g[y][x0 + dx] = lvl

            # Smooth sub-pixel bar top cap with continuous edge-to-center fill
            if full_h < ROWS - 1 and frac >= 0.20:
                y_tip = ROWS - 1 - full_h
                if full_h >= 2 and frac >= 0.78:
                    for dx in range(3):
                        g[y_tip][x0 + dx] = 2
                elif full_h >= 2 and frac >= 0.56:
                    g[y_tip][x0] = 1
                    g[y_tip][x0 + 1] = 2
                    g[y_tip][x0 + 2] = 1
                elif frac >= 0.36:
                    for dx in range(3):
                        g[y_tip][x0 + dx] = 1
                else:
                    g[y_tip][x0 + 1] = 1

            # Bright peak-hold cap (3)
            py = ROWS - 1 - p
            if 0 <= py < ROWS:
                for dx in range(3):
                    g[py][x0 + dx] = 3

        grids.append(g)

    return "equalizer.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 4. Radar sweep
# ---------------------------------------------------------------------------
def make_radar_sweep() -> tuple[str, list[list[int]], int]:
    """Elliptical rotating radar beam sweeping targets that flare and decay."""
    rng = random.Random(404)
    n_frames = 168
    duration_ms = 17
    cx, cy = 21.5, 5.0

    # Target blips spread across the 44x11 scope (avoiding exact center hub)
    target_coords = [
        (7, 2),
        (12, 8),
        (17, 1),
        (28, 2),
        (33, 8),
        (39, 3),
        (4, 6),
        (25, 9),
    ]
    targets = []
    for tx, ty in target_coords:
        dx_n = (tx - cx) / 21.5
        dy_n = (ty - cy) / 5.2
        ang = math.atan2(dy_n, dx_n) % (2.0 * math.pi)
        # Small jitter only in brightness persistence
        decay_span = rng.uniform(1.8, 2.5)
        targets.append((tx, ty, ang, decay_span))

    grids: list[list[int]] = []
    for f in range(n_frames):
        g = blank_grid()
        beam_ang = (2.0 * math.pi * f) / n_frames

        # Rotating sweep wedge across entire 44x11 scope
        for y in range(ROWS):
            dy_n = (y - cy) / 5.2
            for x in range(COLS):
                dx_n = (x - cx) / 21.5
                dist_n = math.sqrt(dx_n * dx_n + dy_n * dy_n)
                if dist_n > 1.09:
                    continue
                ang = math.atan2(dy_n, dx_n) % (2.0 * math.pi)
                delta = (beam_ang - ang) % (2.0 * math.pi)

                if delta < 0.22:
                    _set_max(g, x, y, 3)
                elif delta < 0.62:
                    _set_max(g, x, y, 2)
                elif delta < 1.38:
                    _set_max(g, x, y, 1)

        # Target blips flare 3 on beam contact and decay 2 -> 1 -> 0
        for tx, ty, tang, decay_span in targets:
            delta = (beam_ang - tang) % (2.0 * math.pi)
            if delta < 0.72:
                _set_max(g, tx, ty, 3)
                # Halo flare on fresh ping
                for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    _set_max(g, tx + ox, ty + oy, 3 if delta < 0.25 else 2)
            elif delta < 1.65:
                _set_max(g, tx, ty, 2)
            elif delta < decay_span + 0.3:
                _set_max(g, tx, ty, 1)

        # Center hub indicator
        _set_max(g, 21, 5, 3)
        _set_max(g, 22, 5, 3)
        grids.append(g)

    return "radar_sweep.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 5. Aurora borealis
# ---------------------------------------------------------------------------
def make_aurora() -> tuple[str, list[list[int]], int]:
    """Shimmering northern lights curtains with soft vertical luminance gradients."""
    n_frames = 210
    duration_ms = 17

    grids: list[list[int]] = []
    for f in range(n_frames):
        g = blank_grid()
        th = 2.0 * math.pi * f / n_frames

        for x in range(COLS):
            xn = 2.0 * math.pi * x / COLS

            # Two drifting curtain ribbons
            c1_base = 8.4 + 1.5 * math.sin(xn * 1.0 - th) + 0.7 * math.sin(xn * 2.0 + 2.0 * th)
            c1_h = 5.4 + 1.6 * math.sin(xn * 2.0 - th + 0.8) + 0.9 * math.sin(xn * 3.0 + 2.0 * th)

            c2_base = 7.0 + 1.4 * math.sin(xn * 1.0 + th + 2.1) + 0.6 * math.sin(xn * 3.0 - th)
            c2_h = 4.2 + 1.3 * math.sin(xn * 2.0 + 2.0 * th + 1.7)

            # Vertical ray shimmer modulating intensity per column
            ray1 = 0.72 + 0.28 * math.sin(xn * 7.0 - 3.0 * th + math.sin(xn * 2.0 + th))
            ray2 = 0.70 + 0.30 * math.sin(xn * 9.0 + 2.0 * th)

            for y in range(ROWS):
                val = 0.0
                # Ribbon 1: 1 base (bottom) -> 2 body -> 3 bright crest (upper-mid)
                u1 = (c1_base - y) / max(1.0, c1_h)
                if 0.0 <= u1 <= 1.0:
                    # Peak luminance near u1 = 0.68..0.84, tapering softly at top & base
                    if u1 < 0.76:
                        e1 = 0.35 + 0.65 * (u1 / 0.76)
                    else:
                        e1 = 1.0 - (u1 - 0.76) / 0.24
                    val = max(val, e1 * ray1)

                # Ribbon 2 (slightly dimmer parallax curtain)
                u2 = (c2_base - y) / max(1.0, c2_h)
                if 0.0 <= u2 <= 1.0:
                    if u2 < 0.74:
                        e2 = 0.28 + 0.60 * (u2 / 0.74)
                    else:
                        e2 = 0.88 * (1.0 - (u2 - 0.74) / 0.26)
                    val = max(val, e2 * ray2)

                if val >= 0.74:
                    g[y][x] = 3
                elif val >= 0.42:
                    g[y][x] = 2
                elif val >= 0.16:
                    g[y][x] = 1

        grids.append(g)

    return "aurora.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 6. Ocean waves
# ---------------------------------------------------------------------------
def make_ocean_waves() -> tuple[str, list[list[int]], int]:
    """Parallax layered ocean waves with foaming crests, mid-swell, deep shimmer."""
    n_frames = 168
    duration_ms = 17

    grids: list[list[int]] = []
    for f in range(n_frames):
        g = blank_grid()
        th = 2.0 * math.pi * f / n_frames

        for x in range(COLS):
            xn = 2.0 * math.pi * x / COLS

            # Back horizon swell (slow: 1 cycle/loop)
            y_back = 4.2 + 0.9 * math.sin(xn * 2.0 - th)
            # Mid rolling swell (medium: 2 cycles/loop)
            y_mid = 6.0 + 1.3 * math.sin(xn * 2.0 - 2.0 * th + 1.4) + 0.4 * math.cos(xn * 4.0 - 2.0 * th)
            # Front breaking wave (fast: 3 cycles/loop)
            y_front = 8.1 + 1.5 * math.sin(xn * 2.0 - 3.0 * th + 3.1) + 0.35 * math.sin(xn * 3.0 - 3.0 * th)

            # Determine local slope to place sea-foam right on steep leading crests
            front_slope = math.cos(xn * 2.0 - 3.0 * th + 3.1)

            for y in range(ROWS):
                if y >= y_front:
                    depth = y - y_front
                    if depth < 0.95:
                        # Bright foaming crest
                        g[y][x] = 3
                    elif depth < 2.2:
                        g[y][x] = 2
                    else:
                        shimmer = math.sin(xn * 5.0 + y * 1.9 + 2.0 * th)
                        g[y][x] = 2 if shimmer > 0.65 else 1
                elif y >= y_mid:
                    depth = y - y_mid
                    if depth < 0.85 and front_slope > 0.25:
                        g[y][x] = 3
                    elif depth < 1.5:
                        g[y][x] = 2
                    else:
                        g[y][x] = 1
                elif y >= y_back:
                    depth = y - y_back
                    if depth < 0.65:
                        g[y][x] = 2 if math.sin(xn * 3.0 - th) > 0.2 else 1
                    else:
                        g[y][x] = 1

            # Crisp flying spray pixels just above the highest breaking crests
            crest_y = int(math.floor(y_front))
            if y_front < 6.85 and 0 <= crest_y - 1 < ROWS:
                spray_val = math.sin(x * 1.4 - 6.0 * th) + 0.5 * math.sin(x * 2.1 - 5.0 * th + 1.3)
                if spray_val > 0.95:
                    _set_max(g, x, crest_y - 1, 3)
                elif spray_val > 0.35:
                    _set_max(g, x, crest_y - 1, 2)

        grids.append(g)

    return "ocean_waves.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 7. Lava lamp metaballs
# ---------------------------------------------------------------------------
def make_lava_lamp() -> tuple[str, list[list[int]], int]:
    """Smooth metaballs merging and splitting across the 44x11 tank."""
    n_frames = 240
    duration_ms = 17

    # (cx0, ax, fx, px, cy0, ay, fy, py, radius)
    # Integer frequencies ensure an exact seamless loop.
    blobs = [
        (10.0, 7.5, 1, 0.0, 5.2, 3.6, 1, 0.4, 2.55),
        (22.0, 10.5, 1, 1.9, 5.0, 3.8, 2, 1.1, 2.75),
        (33.5, 7.0, 1, 3.7, 5.3, 3.5, 1, 2.6, 2.50),
        (16.0, 9.0, 2, 0.8, 5.5, 3.3, 1, 4.2, 2.25),
        (28.5, 8.5, 2, 2.9, 4.7, 3.4, 1, 5.0, 2.20),
        (21.5, 14.0, 1, 4.8, 5.0, 2.4, 2, 0.2, 2.35),
    ]

    grids: list[list[int]] = []
    for f in range(n_frames):
        th = 2.0 * math.pi * f / n_frames
        positions = [
            (
                cx0 + ax * math.sin(fx * th + px),
                cy0 + ay * math.sin(fy * th + py),
                r,
            )
            for cx0, ax, fx, px, cy0, ay, fy, py, r in blobs
        ]

        g = blank_grid()
        for y in range(ROWS):
            for x in range(COLS):
                field = 0.0
                for bx, by, br in positions:
                    # Slight horizontal stretch fits the 44x11 wide tank nicely
                    dx = (x - bx) / 1.18
                    dy = y - by
                    field += (br * br) / (dx * dx + dy * dy + 0.65)

                if field >= 2.55:
                    g[y][x] = 3
                elif field >= 1.30:
                    g[y][x] = 2
                elif field >= 0.86:
                    g[y][x] = 1
        grids.append(g)

    return "lava_lamp.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 8. DNA double helix
# ---------------------------------------------------------------------------
def make_dna_helix() -> tuple[str, list[list[int]], int]:
    """Rotating 3D double helix spanning all 44 columns with depth shading."""
    n_frames = 168
    duration_ms = 17
    cy = 5.0
    amp = 4.35
    # Exact number of wavelengths across 44 columns for smooth spatial rhythm
    wavelength = 18.0

    grids: list[list[int]] = []
    for f in range(n_frames):
        g = blank_grid()
        spin = 2.0 * math.pi * f / n_frames

        # Pass 1: base-pair rungs (level 2)
        for x in range(COLS):
            if x % 4 != 1:
                continue
            phi = 2.0 * math.pi * x / wavelength - spin
            ya = cy + amp * math.sin(phi)
            yb = cy + amp * math.sin(phi + math.pi)
            y_lo = int(round(min(ya, yb)))
            y_hi = int(round(max(ya, yb)))
            for y in range(y_lo + 1, y_hi):
                _set_max(g, x, y, 2)

        # Pass 2: back strand (z < -0.15 -> level 1, strictly behind front strand)
        for x in range(COLS):
            phi = 2.0 * math.pi * x / wavelength - spin
            for p_off in (0.0, math.pi):
                z = math.cos(phi + p_off)
                if z < -0.15:
                    y = cy + amp * math.sin(phi + p_off)
                    iy = int(round(y))
                    _set_max(g, x, iy, 1)
                    # Sub-pixel vertical transition keeps rotation silky smooth
                    frac = y - iy
                    if abs(frac) > 0.32:
                        _set_max(g, x, iy + (1 if frac > 0 else -1), 1)

        # Pass 3: mid-depth strand (-0.15 <= z < 0.20 -> level 2 smooth transition)
        for x in range(COLS):
            phi = 2.0 * math.pi * x / wavelength - spin
            for p_off in (0.0, math.pi):
                z = math.cos(phi + p_off)
                if -0.15 <= z < 0.20:
                    y = cy + amp * math.sin(phi + p_off)
                    iy = int(round(y))
                    _set_max(g, x, iy, 2)
                    frac = y - iy
                    if abs(frac) > 0.36:
                        _set_max(g, x, iy + (1 if frac > 0 else -1), 1)

        # Pass 4: front strand (z >= 0.20 -> level 3, overriding rungs & back strand)
        for x in range(COLS):
            phi = 2.0 * math.pi * x / wavelength - spin
            for p_off in (0.0, math.pi):
                z = math.cos(phi + p_off)
                if z >= 0.20:
                    y = cy + amp * math.sin(phi + p_off)
                    iy = int(round(y))
                    if 0 <= iy < ROWS:
                        g[iy][x] = 3
                    # Slight vertical thickness near peak front for bold readability
                    if z > 0.65:
                        iy2 = int(round(y + (0.35 if math.sin(phi + p_off) < 0 else -0.35)))
                        if 0 <= iy2 < ROWS:
                            g[iy2][x] = 3
                    else:
                        frac = y - iy
                        if abs(frac) > 0.34:
                            _set_max(g, x, iy + (1 if frac > 0 else -1), 2)

        grids.append(g)

    return "dna_helix.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 9. Lightning storm
# ---------------------------------------------------------------------------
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


def make_lightning() -> tuple[str, list[list[int]], int]:
    """Drifting storm clouds punctuated by jagged forked lightning strikes."""
    rng = random.Random(909)
    n_frames = 168
    duration_ms = 17
    orig_frames = 48.0

    # Four dramatic strikes well spaced across the loop and 44-column sky
    strikes = [
        (3 / orig_frames, *_build_bolt_path(rng, 8, 2, 10)),
        (15 / orig_frames, *_build_bolt_path(rng, 29, 2, 10)),
        (27 / orig_frames, *_build_bolt_path(rng, 18, 2, 10)),
        (38 / orig_frames, *_build_bolt_path(rng, 37, 2, 10)),
    ]

    # Subtle sparse drifting rain streaks (level 1) so storm sky feels alive between strikes
    rain_rng = random.Random(910)
    raindrops = [
        (
            rain_rng.uniform(0.0, float(COLS)),
            rain_rng.random(),
            rain_rng.choice((2, 3)),  # integer wraps/loop for seamless loop
        )
        for _ in range(20)
    ]

    grids: list[list[int]] = []
    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()
        th = 2.0 * math.pi * t

        # Drifting storm cloud deck along top rows (y = 0..2)
        for x in range(COLS):
            xn = 2.0 * math.pi * x / COLS
            puff = 0.5 + 0.5 * math.sin(xn * 3.0 - th)
            puff2 = 0.5 + 0.5 * math.sin(xn * 5.0 + 2.0 * th + 1.2)
            cloud = 0.62 * puff + 0.38 * puff2
            g[0][x] = 2 if cloud > 0.55 else 1
            if cloud > 0.25:
                g[1][x] = 2 if cloud > 0.72 else 1
            if cloud > 0.62:
                g[2][x] = 1

        # Subtle diagonal drifting drizzle (strictly behind bolts)
        for x0, phase, wraps in raindrops:
            u = (phase + t * wraps) % 1.0
            ry = 2.0 + u * 9.5
            rx = (x0 - u * 5.0) % COLS
            _set_max(g, int(round(rx)), int(round(ry)), 1)

        # Lightning bolts + ionized afterglow (continuous timing scaled to 58 FPS)
        for t0, main_pts, fork1, fork2 in strikes:
            age = ((t - t0) % 1.0) * orig_frames
            if age > 9.0:
                continue
            forks = fork1 + fork2

            # Cloud sheet-lightning illumination directly above the strike
            sx = main_pts[0][0]
            if (1.0 <= age < 3.0) or (4.0 <= age < 5.0):
                for ox in range(-6, 7):
                    for oy in (0, 1, 2):
                        dist = abs(ox)
                        if dist <= 2:
                            _set_max(g, sx + ox, oy, 3)
                        elif dist <= 5:
                            _set_max(g, sx + ox, oy, 2)
            elif age < 7.0:
                for ox in range(-4, 5):
                    _set_max(g, sx + ox, 1, 2)

            if age < 1.0:
                # Smoothly extending initial downward leader
                reach = max(1, int(round(1 + age * (len(main_pts) - 1))))
                for bx, by in main_pts[:reach]:
                    _set_max(g, bx, by, 3 if by <= 4 else 2)
            elif (1.0 <= age < 3.0) or (4.0 <= age < 5.0):
                # Bright main strike / restrike
                for bx, by in main_pts:
                    _set_max(g, bx, by, 3)
                    _set_max(g, bx - 1, by, 2)
                    _set_max(g, bx + 1, by, 2)
                for fx, fy in forks:
                    _set_max(g, fx, fy, 3 if age < 2.0 else 2)
                    _set_max(g, fx - 1, fy, 1)
                    _set_max(g, fx + 1, fy, 1)
            elif 3.0 <= age < 4.0:
                # Brief dim flicker between flashes
                for bx, by in main_pts:
                    _set_max(g, bx, by, 2)
                    _set_max(g, bx - 1, by, 1)
                    _set_max(g, bx + 1, by, 1)
                for fx, fy in forks:
                    _set_max(g, fx, fy, 1)
            elif 5.0 <= age < 7.0:
                # Ionized afterglow (2)
                for bx, by in main_pts:
                    _set_max(g, bx, by, 2)
                    _set_max(g, bx - 1, by, 1)
                    _set_max(g, bx + 1, by, 1)
                for fx, fy in forks:
                    _set_max(g, fx, fy, 1)
            else:
                # Fading ionized trail (1)
                for bx, by in main_pts:
                    _set_max(g, bx, by, 1)

        grids.append(g)

    return "lightning.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 10. Bouncing balls with motion-blur arcs
# ---------------------------------------------------------------------------
def make_bouncing_balls() -> tuple[str, list[list[int]], int]:
    """Three physics balls bouncing under gravity with fading motion-blur arcs."""
    n_frames = 180
    duration_ms = 17
    floor_y = 9.6

    def tri_wave(t: float) -> float:
        """Smooth ping-pong wave in [0, 1] with exact period 1."""
        p = t % 1.0
        return 2.0 * p if p < 0.5 else 2.0 * (1.0 - p)

    def ball_pos(t_norm: float, x_min: float, x_max: float, x_cycles: int, x_phase: float, bounces: int, b_phase: float, apex_h: float) -> tuple[float, float, float]:
        x = x_min + (x_max - x_min) * tri_wave(t_norm * x_cycles + x_phase)
        u = (t_norm * bounces + b_phase) % 1.0
        # Exact constant-gravity parabola: hits floor at u=0,1 and peaks at u=0.5
        y = floor_y - apex_h * 4.0 * u * (1.0 - u)
        return x, y, u

    # Three distinct balls with varied heights, speeds, and phases
    balls = [
        (1.5, 42.5, 1, 0.05, 3, 0.00, 8.6),
        (2.5, 41.5, 1, 0.55, 4, 0.35, 7.6),
        (1.5, 42.5, 2, 0.25, 5, 0.70, 6.4),
    ]

    grids: list[list[int]] = []
    for f in range(n_frames):
        g = blank_grid()
        t_now = f / n_frames

        for params in balls:
            # Smooth continuous fading motion-blur arc trailing behind each ball
            for s in range(21, 0, -1):
                dt = s * 0.006
                tx, ty, _ = ball_pos((t_now - dt) % 1.0, *params)
                if s <= 6:
                    lvl = 2
                else:
                    lvl = 1
                _set_max(g, int(round(tx)), int(round(ty)), lvl)

            # Current glowing ball body (crisp rounded dot/diamond)
            bx, by, u = ball_pos(t_now, *params)
            cx0 = int(round(bx))
            cy0 = int(round(by))
            _set_max(g, cx0, cy0, 3)
            for oy, ox in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                px = cx0 + ox
                py = cy0 + oy
                dist = math.sqrt((px - bx) ** 2 + (py - by) ** 2)
                if dist < 0.72:
                    _set_max(g, px, py, 3)
                elif dist < 1.18:
                    _set_max(g, px, py, 2)

            # Subtle bright floor impact spark right at bounce contact
            if u < 0.055 or u > 0.945:
                _set_max(g, cx0, ROWS - 1, 3)
                _set_max(g, cx0 - 1, ROWS - 1, 2)
                _set_max(g, cx0 + 1, ROWS - 1, 2)

        grids.append(g)

    return "bouncing_balls.gif", grids, duration_ms


GENERATORS = (
    make_rain_ripples,
    make_starfield,
    make_equalizer,
    make_radar_sweep,
    make_aurora,
    make_ocean_waves,
    make_lava_lamp,
    make_dna_helix,
    make_lightning,
    make_bouncing_balls,
)
