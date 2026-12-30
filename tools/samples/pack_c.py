"""Pack C: Nature & Physics — 10 silky-smooth 58 FPS (17 ms/frame) looping
44x11 LED badge animations (pure Python stdlib only).

Exports:
  - ``COLS = 44``, ``ROWS = 11``
  - ``blank_grid()``
  - ``GENERATORS`` (tuple of 10 no-arg functions)

Each generator returns ``(filename, grids, 17)`` where:
  - ``filename`` is a ``.gif`` name
  - ``grids`` is a list of 120..240 frames, each an 11x44 list of lists of ints
    strictly in ``{0, 1, 2, 3}``, wrapping seamlessly from last frame to first
  - ``duration_ms`` is ``17`` (~58.8 FPS)

All animations use deterministic ``random.Random(...)`` seeds and meaningful
brightness hierarchy (``3`` crisp focal highlights/edges, ``2`` secondary body
tone, ``1`` ambient glow/depth/trails, ``0`` dark background) so the 3-level
``{0, 1, 3}`` remap (``2 -> 1``) also reads clearly.
"""

from __future__ import annotations

import math
import random

COLS = 44
ROWS = 11
DURATION_MS = 17
TAU = 2.0 * math.pi


def blank_grid() -> list[list[int]]:
    """Return an 11x44 grid filled with 0s (grid[y][x])."""
    return [[0] * COLS for _ in range(ROWS)]


def _set_max(grid: list[list[int]], x: int, y: int, val: int) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > grid[y][x]:
        grid[y][x] = val


def _set_raw(grid: list[list[int]], x: int, y: int, val: int) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS:
        grid[y][x] = val


def _splat_soft(
    grid: list[list[int]], cx: float, cy: float, level: int, radius: float = 0.85
) -> None:
    """Stamp a tiny anti-aliased dot using max compositing."""
    x0 = max(0, int(math.floor(cx - radius)))
    x1 = min(COLS - 1, int(math.ceil(cx + radius)))
    y0 = max(0, int(math.floor(cy - radius)))
    y1 = min(ROWS - 1, int(math.ceil(cy + radius)))
    for y in range(y0, y1 + 1):
        dy = y - cy
        for x in range(x0, x1 + 1):
            dx = x - cx
            d = math.hypot(dx, dy)
            if d <= radius:
                if d <= radius * 0.55:
                    v = level
                else:
                    v = max(1, level - 1)
                if v > grid[y][x]:
                    grid[y][x] = v


def _draw_line_max(
    grid: list[list[int]],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    val: int,
) -> None:
    dist = math.hypot(x1 - x0, y1 - y0)
    steps = max(1, int(math.ceil(dist * 2.0)))
    for i in range(steps + 1):
        u = i / steps
        px = int(round(x0 + (x1 - x0) * u))
        py = int(round(y0 + (y1 - y0) * u))
        _set_max(grid, px, py, val)


def _clamp01(x: float) -> float:
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    u = _clamp01((x - edge0) / (edge1 - edge0))
    return u * u * (3.0 - 2.0 * u)


# ---------------------------------------------------------------------------
# 1. Waterfall
# ---------------------------------------------------------------------------
def make_waterfall() -> tuple[str, list[list[int]], int]:
    """Cascading shimmering waterfall sheets with foaming mist and pooling."""
    rng = random.Random(301)
    n_frames = 160

    # Per-column water sheet properties (cliff flanks frame main + side falls)
    col_profile: list[tuple[float, float, int, float]] = []
    for x in range(COLS):
        # Rock flanks and a thin dark fissure splitting a twin cascade
        if x < 5 or x >= COLS - 5:
            col_profile.append((0.0, 0.0, 0, rng.uniform(0.0, TAU)))
        elif 16 <= x <= 17:
            # Subtle dark moss cleft splitting main sheet & side ribbon
            col_profile.append((0.28, 0.0, 4, rng.uniform(0.0, TAU)))
        else:
            # Stronger density near core of each sheet
            if x < 16:
                center = 10.0
                half = 6.0
            else:
                center = 28.0
                half = 11.0
            norm = max(0.0, 1.0 - ((x - center) / half) ** 2)
            base_amp = 0.42 + 0.58 * norm
            # Integer vertical cycles per loop for exact seamless wrap
            speed_cycles = rng.choice((4, 5, 6))
            phase = rng.uniform(0.0, TAU)
            col_profile.append((base_amp, rng.uniform(0.0, TAU), speed_cycles, phase))

    # Individual bright falling shimmer streaks
    streaks = []
    for _ in range(36):
        x = rng.randint(5, COLS - 6)
        if x in (16, 17):
            x = rng.choice((14, 15, 18, 19))
        cycles = rng.choice((5, 6, 7))
        t0 = rng.uniform(0.0, 1.0)
        length = rng.uniform(1.8, 3.6)
        bright = 3 if rng.random() < 0.65 else 2
        streaks.append((x, cycles, t0, length, bright))

    # Splashing foam droplets arcing upward from bottom basin
    droplets = []
    for _ in range(28):
        x0 = rng.uniform(4.5, COLS - 5.5)
        vx = rng.uniform(-3.6, 3.6)
        peak_h = rng.uniform(1.1, 3.3)
        cycles = rng.choice((3, 4, 5))
        t0 = rng.uniform(0.0, 1.0)
        droplets.append((x0, vx, peak_h, cycles, t0))

    grids: list[list[int]] = []
    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()

        # Subtle wet rock ledges on far flanks
        for x in range(COLS):
            if x < 5 or x >= COLS - 5:
                ledge_h = 2 if (x in (4, COLS - 5)) else 1
                for y in range(ROWS):
                    dist_edge = (4 - x) if x < 5 else (x - (COLS - 5))
                    shimmer = math.sin(TAU * (3.0 * t) + y * 0.9 + x * 1.3)
                    if y >= 9:
                        _set_max(g, x, y, 1)
                    elif dist_edge == 0 and (y % 3 == 0 or shimmer > 0.65):
                        _set_max(g, x, y, 2 if shimmer > 0.72 else 1)
                    elif dist_edge <= ledge_h and shimmer > 0.55 and (x + y) % 2 == 0:
                        _set_max(g, x, y, 1)

        # Falling water sheets with slight gravity acceleration curve
        for x in range(5, COLS - 5):
            amp, wave_ph, cycles, ph = col_profile[x]
            for y in range(9):
                # Non-linear vertical coord so water accelerates as it drops
                yn = (y / 8.5) ** 0.78
                s1 = math.sin(TAU * (cycles * t - yn * 1.55) + ph)
                s2 = math.sin(TAU * ((cycles - 1) * t - yn * 2.40) + wave_ph + x * 0.35)
                val = amp * (0.58 + 0.30 * s1 + 0.22 * s2)

                # Rolling aerated lip at the top crest
                if y == 0:
                    crest = 0.75 + 0.28 * math.sin(TAU * (4.0 * t) + x * 0.55)
                    val = max(val, crest * amp * 1.25)
                elif y == 1:
                    val *= 1.12

                # Soft mist diffusion above the splash pool
                if y == 8:
                    val += 0.22

                if val >= 0.94:
                    lvl = 3
                elif val >= 0.58:
                    lvl = 2
                elif val >= 0.28:
                    lvl = 1
                else:
                    lvl = 0
                _set_max(g, x, y, lvl)

        # Crisp vertical streak highlights accelerating downward
        for x, cycles, t0, length, bright in streaks:
            u = (t * cycles + t0) % 1.0
            # Accelerate from top to bottom
            y_head = (u * u * 0.55 + u * 0.45) * 10.6 - 0.8
            for k in range(int(math.ceil(length * 2))):
                yy = int(round(y_head - k * 0.5))
                if 0 <= yy <= 8:
                    if k == 0:
                        _set_max(g, x, yy, bright)
                    elif k <= 2:
                        _set_max(g, x, yy, max(2, bright - 1))
                    else:
                        _set_max(g, x, yy, 1)

        # Foaming splash bank & mist at y = 8..10
        for x in range(COLS):
            in_main = 4 <= x <= COLS - 5
            base = 0.95 if in_main else max(0.15, 0.75 - abs(x - (COLS - 1) / 2.0) * 0.04)
            # Outward traveling ripples across the plunge pool
            dist_c1 = abs(x - 10.0)
            dist_c2 = abs(x - 28.0)
            ripple = (
                math.sin(TAU * (5.0 * t) - dist_c1 * 0.9)
                + math.sin(TAU * (5.0 * t) - dist_c2 * 0.78)
            ) * 0.5

            # Row 10: churning plunge pool
            pool_v = base * 0.75 + 0.35 * ripple
            if in_main and x not in (16, 17):
                pool_v += 0.25
            if pool_v >= 0.95:
                _set_max(g, x, 10, 3)
            elif pool_v >= 0.52:
                _set_max(g, x, 10, 2)
            elif pool_v >= 0.16:
                _set_max(g, x, 10, 1)

            # Row 9: bright white-water foam cushion
            foam_v = (base * 0.82 if in_main else base * 0.35) + 0.38 * math.sin(
                TAU * (6.0 * t) + x * 0.72 + math.sin(TAU * 2.0 * t + x * 0.3)
            )
            if foam_v >= 0.96:
                _set_max(g, x, 9, 3)
            elif foam_v >= 0.54:
                _set_max(g, x, 9, 2)
            elif foam_v >= 0.22:
                _set_max(g, x, 9, 1)

            # Row 8: drifting mist wisps along pool surface
            if in_main:
                mist = 0.32 + 0.28 * math.sin(TAU * (4.0 * t) - x * 0.48)
                if mist > 0.52:
                    _set_max(g, x, 8, 2)
                elif mist > 0.30:
                    _set_max(g, x, 8, 1)

        # Bouncing foaming spray droplets
        for x0, vx, peak_h, cycles, t0 in droplets:
            u = (t * cycles + t0) % 1.0
            px = x0 + vx * (u - 0.15)
            py = 9.4 - 4.0 * peak_h * u * (1.0 - u)
            lvl = 3 if (0.12 <= u <= 0.68) else 2
            _set_max(g, int(round(px)), int(round(py)), lvl)

        grids.append(g)

    return ("waterfall.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 2. Solar Eclipse
# ---------------------------------------------------------------------------
def make_solar_eclipse() -> tuple[str, list[list[int]], int]:
    """Moon gliding across the sun to totality with swirling diamond-ring corona."""
    rng = random.Random(302)
    n_frames = 220
    cx, cy = 21.5, 5.0
    r_sun = 3.65
    r_moon = 3.85

    # Faint background stars visible as sky darkens near totality
    stars = []
    for _ in range(36):
        sx = rng.randint(0, COLS - 1)
        sy = rng.randint(0, ROWS - 1)
        if math.hypot(sx - cx, sy - cy) > 5.8:
            stars.append((sx, sy, rng.uniform(0.0, TAU), rng.choice((2, 3, 4))))

    # Corona streamer angles and slow drift phases
    streamers = [
        (i * TAU / 14.0 + rng.uniform(-0.12, 0.12), rng.uniform(2.6, 7.2), rng.choice((1, 2)), rng.uniform(0.0, TAU))
        for i in range(14)
    ]

    grids: list[list[int]] = []
    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()

        # Ease moon slowly through totality at t = 0.5 while clearing sun cleanly at t=0,1
        eased = t - 0.105 * math.sin(TAU * t)
        moon_x = (cx - 12.2) + 24.4 * eased
        moon_y = cy + 0.14 * math.sin(TAU * t)

        sep = math.hypot(moon_x - cx, moon_y - cy)
        # Totality factor: 1 when moon completely covers sun, 0 when well apart
        totality = _smoothstep(r_sun + r_moon * 0.72, 0.40, sep)
        # Diamond ring peaks right near second & third contacts
        contact_dist = abs(sep - 0.92)
        diamond = math.exp(-((contact_dist / 0.58) ** 2))
        # Subtle secondary chromosphere glow builds smoothly around eclipse
        corona_strength = _smoothstep(r_sun + r_moon * 1.15, 1.4, sep)
        # Always-alive ambient solar halo so full-sun phase breathes every frame
        base_solar_halo = 0.34 + 0.10 * math.sin(TAU * 3.0 * t)

        # Twinkling stars shimmer softly; brighter during eclipse totality
        for sx, sy, ph, freq in stars:
            tw = 0.5 + 0.5 * math.sin(TAU * (freq * t) + ph)
            sv = (0.35 + 0.65 * corona_strength) * tw
            if corona_strength > 0.25 and sv > 0.52:
                _set_max(g, sx, sy, 2 if sv > 0.84 else 1)
            elif sv > 0.78:
                _set_max(g, sx, sy, 1)

        # Direction pointing from moon center to sun center (where crescent/diamond peeks out)
        if sep > 1e-4:
            dir_x = (cx - moon_x) / sep
            dir_y = (cy - moon_y) / sep
        else:
            dir_x, dir_y = 1.0, 0.0
        diamond_ang = math.atan2(dir_y, dir_x)

        for y in range(ROWS):
            dy = y - cy
            for x in range(COLS):
                dx = x - cx
                d_sun = math.hypot(dx, dy)
                d_moon = math.hypot(x - moon_x, y - moon_y)
                ang = math.atan2(dy, dx)

                # Swirling radial corona streamers around the sun / eclipsed moon
                if d_sun >= r_sun - 0.25:
                    # Wide equatorial stretch fills the 44x11 display dramatically
                    eq_bias = 1.0 + 1.45 * (math.cos(ang) ** 2)
                    swirl = ang - 0.14 * (d_sun - r_sun) + 0.22 * math.sin(TAU * 5.0 * t + d_sun * 0.45)
                    streamer_val = 0.0
                    for s_ang, s_len, s_spd, s_ph in streamers:
                        da = math.atan2(math.sin(swirl - s_ang), math.cos(swirl - s_ang))
                        w = math.exp(-((da / 0.28) ** 2))
                        pulse = 0.70 + 0.30 * math.sin(TAU * ((s_spd + 1) * t) + s_ph)
                        reach = r_sun + s_len * eq_bias * pulse
                        if d_sun < reach:
                            fall = (1.0 - (d_sun - r_sun) / max(0.5, reach - r_sun)) ** 1.25
                            streamer_val = max(streamer_val, w * fall)

                    # Radial base halo decaying smoothly away from limb
                    eff_corona = max(base_solar_halo, corona_strength)
                    base_halo = math.exp(-max(0.0, d_sun - r_sun) / ((1.65 + 1.2 * corona_strength) * eq_bias))
                    chromo = math.exp(-(((d_sun - (r_sun + 0.38)) / 0.65) ** 2))

                    c_val = eff_corona * (0.58 * base_halo + 0.75 * streamer_val) + corona_strength * 0.85 * chromo

                    # Diamond-ring flare burst + diffraction spikes at contact angle
                    if diamond > 0.02:
                        da_d = math.atan2(math.sin(ang - diamond_ang), math.cos(ang - diamond_ang))
                        fx = cx + r_sun * math.cos(diamond_ang)
                        fy = cy + r_sun * math.sin(diamond_ang)
                        df = math.hypot(x - fx, y - fy)
                        flare_core = math.exp(-((df / 1.55) ** 2))
                        spike = math.exp(-((da_d / 0.14) ** 2)) * math.exp(-df / 7.5)
                        c_val += diamond * (1.95 * flare_core + 1.05 * spike)

                    if c_val >= 0.86:
                        _set_max(g, x, y, 3)
                    elif c_val >= 0.42:
                        _set_max(g, x, y, 2)
                    elif c_val >= 0.16:
                        _set_max(g, x, y, 1)

                # Sun photosphere disc (when unoccluded by moon)
                if d_sun <= r_sun + 0.35:
                    if d_moon >= r_moon:
                        if d_sun <= r_sun - 0.35:
                            # Boiling solar convection cells moving every frame
                            gran = (
                                math.sin(dx * 1.65 + TAU * 3.0 * t) * math.cos(dy * 1.55 - TAU * 2.0 * t)
                                + 0.45 * math.sin((dx - dy) * 1.1 + TAU * 4.0 * t)
                            )
                            lvl = 3 if (d_sun > r_sun * 0.55 or gran > -0.15) else 2
                        elif d_sun <= r_sun:
                            lvl = 3
                        else:
                            lvl = 2 if corona_strength > 0.2 else 1
                        _set_max(g, x, y, lvl)
                    else:
                        g[y][x] = 0

                # Ensure moon interior always stays pitch black (0)
                if d_moon < r_moon - 0.12:
                    g[y][x] = 0

        # Baily's beads & pinpoint diamond glint right on the limb edge
        if diamond > 0.12:
            fx = cx + r_sun * math.cos(diamond_ang)
            fy = cy + r_sun * math.sin(diamond_ang)
            _set_max(g, int(round(fx)), int(round(fy)), 3)
            for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                px, py = int(round(fx + ox)), int(round(fy + oy))
                _set_max(g, px, py, 3 if diamond > 0.55 else 2)
            for ox, oy in ((2, 0), (-2, 0), (3, 0), (-3, 0)):
                if diamond > 0.45:
                    _set_max(g, int(round(fx + ox)), int(round(fy + oy)), 2 if abs(ox) == 2 else 1)

        # Tiny bright corona beads sparkling right along the black limb during full totality
        if totality > 0.72:
            for k in range(8):
                ba = k * TAU / 8.0 + TAU * t * 0.5
                bx = int(round(cx + (r_moon + 0.25) * math.cos(ba)))
                by = int(round(cy + (r_moon + 0.25) * math.sin(ba)))
                pulse = math.sin(TAU * 3.0 * t + k * 1.9)
                if pulse > 0.25:
                    _set_max(g, bx, by, 3)

        grids.append(g)

    return ("solar_eclipse.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 3. Northern Wind
# ---------------------------------------------------------------------------
def make_northern_wind() -> tuple[str, list[list[int]], int]:
    """Flowing streamlines and swirling vortex curls carrying glowing motes."""
    rng = random.Random(303)
    n_frames = 180

    # Two drifting swirling vortex eddies (x wraps smoothly across COLS)
    eddies = [
        (0.0, 4.2, 2.3, 1.0, 1),   # x_offset, y_center, radius, direction, cycles
        (22.0, 6.6, 2.1, -1.0, 1),
    ]

    # Flowing wind streamline definitions: (y_base, amp, freq, phase, speed_cycles)
    ribbons = [
        (1.6, 1.0, 2.0, 0.2, 2),
        (3.8, 1.3, 2.0, 1.4, 3),
        (5.6, 1.4, 3.0, 2.6, 2),
        (7.7, 1.2, 2.0, 3.8, 3),
        (9.3, 0.8, 2.0, 5.1, 2),
    ]

    # Glowing leaves / dust motes riding the wind
    motes = []
    for _ in range(15):
        y_base = rng.uniform(1.2, 9.5)
        x_phase = rng.uniform(0.0, COLS)
        cycles = rng.choice((1, 2))
        amp = rng.uniform(0.8, 1.8)
        ph = rng.uniform(0.0, TAU)
        size = 3 if rng.random() < 0.72 else 2
        motes.append((y_base, x_phase, cycles, amp, ph, size))

    def _mote_pos(mote: tuple[float, float, int, float, float, int], t: float) -> tuple[float, float]:
        y_base, x_phase, cycles, amp, ph, _ = mote
        x = (x_phase + cycles * COLS * t) % COLS
        y = y_base + amp * math.sin(TAU * (x / COLS * 2.0 - t) + ph)
        # Apply gentle curl deflection when near either swirling eddy
        for ex0, ey, rad, edir, e_cyc in eddies:
            ex = (ex0 + e_cyc * COLS * t) % COLS
            dx = x - ex
            if dx > COLS * 0.5:
                dx -= COLS
            elif dx < -COLS * 0.5:
                dx += COLS
            dy = y - ey
            d = math.hypot(dx, dy)
            if d < rad * 1.9:
                swirl = math.exp(-((d / rad) ** 2))
                ang = math.atan2(dy, dx) + edir * swirl * 1.45
                nd = d * (1.0 - 0.12 * swirl)
                x = (ex + nd * math.cos(ang)) % COLS
                y = ey + nd * math.sin(ang)
        return x, max(0.3, min(ROWS - 1.3, y))

    grids: list[list[int]] = []
    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()

        # Flowing streamline ribbons with traveling bright gust pulses
        for y_base, amp, freq, ph, spd in ribbons:
            for s in range(COLS * 2):
                x = s * 0.5
                xn = x / COLS
                y = y_base + amp * math.sin(TAU * (freq * xn - t) + ph)
                y += 0.42 * math.sin(TAU * (freq * 2.0 * xn + t) + ph * 1.7)
                # Traveling gust envelope along the ribbon
                gust = math.sin(TAU * (spd * xn - spd * t) + ph)
                if gust > 0.84:
                    lvl = 3
                elif gust > 0.56:
                    lvl = 2
                elif gust > -0.14:
                    lvl = 1
                else:
                    continue
                _set_max(g, int(round(x)) % COLS, int(round(y)), lvl)

        # Swirling spiral vortex curls drifting smoothly across the display
        for ex0, ey, rad, edir, e_cyc in eddies:
            ex = (ex0 + e_cyc * COLS * t) % COLS
            for arm in range(2):
                base_ang = arm * math.pi + edir * TAU * 3.0 * t
                for k in range(20):
                    u = k / 19.0
                    r = 0.4 + u * (rad + 1.0)
                    ang = base_ang - edir * u * 3.2
                    px = int(round(ex + r * math.cos(ang))) % COLS
                    py = int(round(ey + r * 0.85 * math.sin(ang)))
                    if 0 <= py < ROWS:
                        if u < 0.25:
                            lvl = 2
                        elif u < 0.65:
                            lvl = 2 if (k % 3 == 0) else 1
                        else:
                            lvl = 1
                        _set_max(g, px, py, lvl)

        # Glowing leaves / dust motes with smooth fading wind trails
        for mote in motes:
            bright = mote[5]
            for trail in range(6, -1, -1):
                tt = (t - trail * 0.0085) % 1.0
                mx, my = _mote_pos(mote, tt)
                if trail == 0:
                    _set_max(g, int(round(mx)) % COLS, int(round(my)), bright)
                    # Delicate glowing flutter pixel on hero leaves
                    if bright == 3:
                        _set_max(g, int(round(mx)) % COLS, int(round(my)) + (1 if math.sin(TAU * 4.0 * t + mote[4]) > 0 else -1), 1)
                elif trail <= 2:
                    _set_max(g, int(round(mx)) % COLS, int(round(my)), 2 if bright == 3 else 1)
                else:
                    _set_max(g, int(round(mx)) % COLS, int(round(my)), 1)

        grids.append(g)

    return ("northern_wind.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 4. Jellyfish
# ---------------------------------------------------------------------------
def make_jellyfish() -> tuple[str, list[list[int]], int]:
    """Translucent jellyfish pulsing and drifting sideways with trailing tentacles."""
    rng = random.Random(304)
    n_frames = 200

    # Faint ambient deep-sea plankton specks drifting softly
    plankton = [
        (rng.uniform(0.0, COLS), rng.uniform(0.4, ROWS - 1.4), rng.uniform(0.0, TAU), rng.choice((1, 2)))
        for _ in range(18)
    ]

    def _draw_jelly(
        g: list[list[int]],
        t: float,
        phase_off: float,
        y_center: float,
        scale: float,
        x_base: float,
        main: bool,
    ) -> None:
        # 4 graceful propulsion pulses per full loop
        pulse_phase = (4.0 * t + phase_off) % 1.0
        # Fast contraction, slow graceful relaxation
        if pulse_phase < 0.30:
            contr = math.sin(pulse_phase / 0.30 * math.pi * 0.5)
        else:
            contr = math.cos((pulse_phase - 0.30) / 0.70 * math.pi * 0.5) ** 1.4

        # Horizontal drift wraps cleanly around the 44-col frame with surge on each pulse
        surge = 0.75 * math.sin(TAU * (4.0 * t + phase_off) - 0.8)
        hx = (x_base + COLS * t + surge * scale) % COLS
        hy = y_center + (0.65 * scale) * math.sin(TAU * (t + phase_off))

        # Bell geometry tilted rightward (swimming to the right!)
        rx = (2.8 + 0.9 * contr) * scale          # dome depth along swim axis
        ry = (3.4 - 1.1 * contr) * scale          # bell opening half-height

        # Helper to plot wrapped horizontally
        def put(px: float, py: float, lvl: int) -> None:
            ix = int(round(px)) % COLS
            iy = int(round(py))
            if 0 <= iy < ROWS and lvl > g[iy][ix]:
                g[iy][ix] = lvl

        # Trailing undulating tentacles sweeping smoothly behind the open bell
        n_tent = 5 if main else 3
        t_len = 13.5 * scale if main else 6.5 * scale
        for ti in range(n_tent):
            u_idx = (ti / max(1, n_tent - 1)) * 2.0 - 1.0  # -1..1
            anchor_y = hy + u_idx * (ry * 0.80)
            anchor_x = hx - rx * 0.35
            steps = int(t_len * 1.8)
            freq_mul = 1.0 + 0.12 * ti
            for s in range(steps + 1):
                u = s / steps
                # Traveling wave running backward from bell toward tentacle tip
                wave = (
                    (0.55 + 1.35 * u)
                    * scale
                    * math.sin(TAU * (4.0 * t + phase_off - u * 1.25 * freq_mul) + ti * 0.75)
                )
                tx = anchor_x - u * t_len
                ty = anchor_y + wave * 0.78 + u_idx * u * 0.9 * scale
                if main:
                    if u < 0.16:
                        lvl = 2
                    elif u < 0.82:
                        lvl = 1 if (ti % 2 == 0 or (s % 2 == 0)) else 2
                        if u < 0.35 and ti == 2:
                            lvl = 2
                    else:
                        lvl = 1
                    # Subtle bioluminescent pulse traveling down outer tentacles
                    spark = math.sin(TAU * (4.0 * t - u * 2.0) + ti * 1.1)
                    if spark > 0.90 and u > 0.3 and ti in (0, 2, 4):
                        lvl = 3
                else:
                    lvl = 1
                put(tx, ty, lvl)

        # Bell interior (translucent level 2 body on hero, level 1 on background companion)
        for iy in range(max(0, int(hy - ry - 1)), min(ROWS, int(hy + ry + 2))):
            ny = (iy - hy) / max(0.5, ry)
            if abs(ny) > 1.04:
                continue
            for ox in range(-int(rx + 2), int(rx + 3)):
                # Leading dome lives on ox >= -0.35*rx
                nx = ox / max(0.5, rx)
                if nx < -0.35:
                    continue
                # Slightly pointed graceful bell profile
                ell = (nx ** 2) * (1.0 + 0.18 * (ny ** 2)) + ny ** 2
                if ell <= 1.06:
                    if main:
                        # Crisp bright rim along leading dome & flaring bell skirt
                        if ell >= 0.62 or abs(nx + 0.35) < 0.24:
                            put(hx + ox, hy + (iy - hy), 3)
                        elif ell >= 0.20:
                            # Subtle translucent rib lines inside dome
                            rib = abs(math.sin(ny * math.pi * 2.0))
                            put(hx + ox, hy + (iy - hy), 2 if rib > 0.35 else 1)
                        else:
                            put(hx + ox, hy + (iy - hy), 2)
                    else:
                        put(hx + ox, hy + (iy - hy), 2 if ell >= 0.66 else 1)

        # Subtle pulsing propulsion ring left behind bell skirt
        if main and pulse_phase > 0.18:
            ring_u = (pulse_phase - 0.18) / 0.82
            ring_x = hx - rx * 0.5 - ring_u * 4.2
            ring_ry = ry * (0.72 + ring_u * 0.48)
            for k in range(10):
                ang = -math.pi * 0.45 + (k / 9.0) * math.pi * 0.9
                px = ring_x - math.cos(ang) * 0.7
                py = hy + math.sin(ang) * ring_ry
                if ring_u < 0.55:
                    put(px, py, 1)

    grids: list[list[int]] = []
    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()

        # Ambient plankton drifting softly left-to-right/bobbing
        for px0, py0, ph, freq in plankton:
            px = int(round(px0 + 0.6 * math.sin(TAU * t + ph))) % COLS
            py = int(round(py0 + 0.4 * math.cos(TAU * t + ph)))
            if 0 <= py < ROWS:
                tw = math.sin(TAU * (freq * t) + ph)
                if tw > 0.25:
                    _set_max(g, px, py, 1)

        # Smaller background companion jellyfish on opposite horizontal side
        _draw_jelly(g, t, phase_off=0.5, y_center=3.1, scale=0.55, x_base=30.0, main=False)
        # Hero foreground jellyfish pulsing gracefully across the display
        _draw_jelly(g, t, phase_off=0.0, y_center=5.2, scale=1.0, x_base=11.0, main=True)

        grids.append(g)

    return ("jellyfish.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 5. Candle Flame
# ---------------------------------------------------------------------------
def make_candle_flame() -> tuple[str, list[list[int]], int]:
    """Cozy flickering candle flame swaying in a breeze with warm halo and embers."""
    rng = random.Random(305)
    n_frames = 180
    cx = 21.5

    # Rising glowing embers curling gently upward above the flame
    embers = []
    for _ in range(10):
        t0 = rng.uniform(0.0, 1.0)
        cycles = rng.choice((2, 3))
        drift = rng.uniform(-5.5, 5.5)
        wob_ph = rng.uniform(0.0, TAU)
        embers.append((t0, cycles, drift, wob_ph))

    grids: list[list[int]] = []
    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()

        # Gentle organic multi-harmonic breeze sway
        breeze = (
            1.15 * math.sin(TAU * (2.0 * t))
            + 0.65 * math.sin(TAU * (5.0 * t) + 1.1)
            + 0.30 * math.sin(TAU * (9.0 * t) + 2.7)
        )
        height_pulse = 0.45 * math.sin(TAU * (4.0 * t) + 0.5) + 0.25 * math.sin(TAU * (7.0 * t) + 1.9)
        halo_pulse = 1.0 + 0.10 * math.sin(TAU * (4.0 * t) + 0.3) + 0.06 * math.sin(TAU * (9.0 * t) + 2.1)

        flame_cy = 5.0 - height_pulse * 0.25
        flame_cx = cx + breeze * 0.45

        # Wide warm radial halo across the 44x11 display
        for y in range(ROWS):
            dy = (y - flame_cy) * 1.18
            for x in range(COLS):
                # Stretch halo gently horizontally for cozy wide-matrix glow
                dx = (x - flame_cx) * 0.42
                d = math.hypot(dx, dy)
                flick = 0.05 * math.sin(TAU * (6.0 * t) + x * 0.45 + y * 0.6)
                glow = (1.0 - d / (7.6 * halo_pulse)) + flick
                if glow >= 0.48:
                    _set_max(g, x, y, 2)
                elif glow >= 0.08:
                    _set_max(g, x, y, 1)

        # Teardrop swaying candle flame (base pinned near wick at y=8.0, tip near y=1.0)
        y_base = 8.1
        y_top = 1.1 - height_pulse * 0.65
        flame_h = y_base - y_top
        for y in range(0, 9):
            if y < y_top - 0.6 or y > y_base + 0.3:
                continue
            u = _clamp01((y_base - y) / max(0.5, flame_h))  # 0 at base, 1 at tip
            # Teardrop half-width profile (full belly low, sharp tapering tip high)
            half_w = 2.65 * math.sin(math.pi * (u ** 0.62)) * (1.0 - 0.25 * u)
            # Sway bends progressively stronger toward the flame tip
            center_x = cx + breeze * (u ** 1.45) * 1.45
            for x in range(int(math.floor(center_x - half_w - 1.5)), int(math.ceil(center_x + half_w + 1.5)) + 1):
                dx = abs(x - center_x)
                if dx <= half_w * 0.65 and 0.12 <= u <= 0.89:
                    _set_max(g, x, y, 3)
                elif dx <= half_w + 0.15:
                    _set_max(g, x, y, 2)

        # Glowing candle stub / melted wax pool along bottom rows (y = 9..10)
        for x in range(13, 31):
            dist_c = abs(x - cx)
            if dist_c <= 8.2:
                if dist_c <= 2.2:
                    _set_max(g, x, 9, 3)
                    _set_max(g, x, 10, 2)
                elif dist_c <= 5.5:
                    _set_max(g, x, 9, 2)
                    _set_max(g, x, 10, 2 if dist_c <= 3.8 else 1)
                else:
                    _set_max(g, x, 9, 1)
                    _set_max(g, x, 10, 1)

        # Subtle dripping wax sheen along the left/right edges of the candle rim
        drip_wave = math.sin(TAU * (2.0 * t))
        _set_max(g, 15, 10, 2 if drip_wave > 0.2 else 1)
        _set_max(g, 28, 10, 2 if drip_wave < -0.2 else 1)

        # Short dark wick notch directly below core with glowing orange tip
        _set_raw(g, 21, 8, 2)
        _set_raw(g, 22, 8, 3 if breeze >= 0 else 2)
        _set_raw(g, 21, 8, 3 if breeze < 0 else 2)

        # Rising drifting glowing embers
        for t0, cycles, drift, wob_ph in embers:
            u = (t * cycles + t0) % 1.0
            ey = 3.2 - u * 4.2
            ex = cx + breeze * 0.9 + drift * (u ** 1.1) + 0.85 * math.sin(TAU * (u * 2.0) + wob_ph)
            if 0.0 <= ey <= 8.0:
                if u < 0.35:
                    lvl = 3
                elif u < 0.70:
                    lvl = 2
                else:
                    lvl = 1
                _set_max(g, int(round(ex)), int(round(ey)), lvl)

        grids.append(g)

    return ("candle_flame.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 6. Sand Hourglass
# ---------------------------------------------------------------------------
def make_sand_hourglass() -> tuple[str, list[list[int]], int]:
    """Tilted glowing hourglass draining sand steadily, then smoothly flipping."""
    rng = random.Random(306)
    n_frames = 220
    cx, cy = 21.5, 5.0

    # Individual falling sand grains streaming across the neck
    grains = [
        (rng.uniform(0.0, 1.0), rng.uniform(-0.32, 0.32), rng.choice((7, 8, 9)))
        for _ in range(14)
    ]

    drain_end = 0.78  # 78% draining smoothly, 22% flipping smoothly
    tilt_rad = 0.14   # gentle natural tilt so gravity pulls sand left -> right

    def _glass_half_width(lx: float) -> float:
        """Half-height profile of hourglass in local coords lx in [-16, 16]."""
        ax = abs(lx)
        if ax > 15.8:
            return 0.0
        # Narrow glowing neck at lx=0, rounded bulbous chambers centered near +-9
        neck = 0.95
        bulb = 3.75 * math.sin(min(1.0, ax / 14.5) * math.pi * 0.65)
        return neck + bulb * (1.0 - 0.14 * max(0.0, (ax - 12.0) / 3.8) ** 2)

    grids: list[list[int]] = []
    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()

        if t < drain_end:
            prog = t / drain_end
            flip_u = 0.0
            rot_ang = tilt_rad
            # Subtle 3D foreshortening stays full during drain
            x_scale = 1.0
            y_scale = 1.0
            is_draining = True
        else:
            prog = 1.0
            flip_u = (t - drain_end) / (1.0 - drain_end)
            # Smooth ease-in-out 180-degree flip!
            ease = 0.5 - 0.5 * math.cos(math.pi * flip_u)
            rot_ang = tilt_rad + math.pi * ease
            # Gentle perspective scaling mid-flip so the whole glass stays visible on 44x11
            shrink = 0.44 + 0.56 * abs(math.cos(math.pi * ease))
            x_scale = shrink
            y_scale = 0.72 + 0.28 * abs(math.cos(math.pi * ease))
            is_draining = False

        ca = math.cos(rot_ang)
        sa = math.sin(rot_ang)

        def to_world(lx: float, ly: float) -> tuple[float, float]:
            sx = lx * x_scale
            sy = ly * y_scale
            wx = cx + sx * ca - sy * sa
            wy = cy + sx * sa + sy * ca
            return wx, wy

        # Draw sand piles inside local left (lx < 0) and right (lx > 0) chambers
        # Left shrinks from full (prog=0) to empty (prog=1); right grows symmetrically
        left_fill = 1.0 - prog
        right_fill = prog

        # Left bulb sand (draining toward the neck lx -> 0)
        if left_fill > 0.02:
            # Front edge moves from lx=-1.0 outward as it empties
            lx_start = -15.2
            lx_end = -15.2 + 13.8 * (left_fill ** 0.85)
            for s in range(int((lx_end - lx_start) * 2) + 1):
                lx = lx_start + s * 0.5
                hw = _glass_half_width(lx) - 0.55
                if hw <= 0.1:
                    continue
                for ly_i in range(-5, 6):
                    ly = ly_i * 0.55
                    if abs(ly) <= hw:
                        # Subtle sloping sand surface facing neck
                        slope = (lx - lx_end) * 0.42
                        if ly >= -hw * 0.78 + slope * 0.3:
                            wx, wy = to_world(lx, ly)
                            dist_front = abs(lx - lx_end)
                            strata = math.sin(lx * 1.15 + ly * 0.8)
                            if dist_front < 0.85:
                                lvl = 3
                            elif ly > hw * 0.42 or strata < -0.25:
                                lvl = 1
                            else:
                                lvl = 2
                            _set_max(g, int(round(wx)), int(round(wy)), lvl)

        # Right bulb sand (growing from the far cap lx=+15.2 inward toward neck)
        if right_fill > 0.02:
            lx_end = 15.2
            lx_start = 15.2 - 13.8 * (right_fill ** 0.85)
            for s in range(int((lx_end - lx_start) * 2) + 1):
                lx = lx_start + s * 0.5
                hw = _glass_half_width(lx) - 0.55
                if hw <= 0.1:
                    continue
                for ly_i in range(-5, 6):
                    ly = ly_i * 0.55
                    if abs(ly) <= hw:
                        wx, wy = to_world(lx, ly)
                        dist_front = abs(lx - lx_start)
                        # Shimmering freshly landed sand crest!
                        shimmer = math.sin(TAU * (4.0 * t) + ly * 2.5 + lx * 0.7)
                        strata = math.sin(lx * 1.15 - ly * 0.8)
                        if dist_front < 0.95 or (dist_front < 2.2 and shimmer > 0.58):
                            lvl = 3
                        elif ly > hw * 0.42 or strata < -0.25:
                            lvl = 1
                        else:
                            lvl = 2
                        _set_max(g, int(round(wx)), int(round(wy)), lvl)

        # Individual glowing sand grains streaming through the narrow neck
        if is_draining:
            stream_start = -15.2 + 13.8 * (left_fill ** 0.85)
            stream_end = 15.2 - 13.8 * (right_fill ** 0.85)
            if stream_end > stream_start + 0.5:
                for t0, ly_off, cycles in grains:
                    u = (t * cycles + t0) % 1.0
                    lx = stream_start + (stream_end - stream_start) * u
                    ly = ly_off * (0.4 + 0.6 * abs(lx) / 14.0)
                    wx, wy = to_world(lx, ly)
                    _set_max(g, int(round(wx)), int(round(wy)), 3)
                # Faint continuous core sand thread inside the neck
                for k in range(-3, 4):
                    wx, wy = to_world(k * 0.65, 0.0)
                    _set_max(g, int(round(wx)), int(round(wy)), 2 if abs(k) <= 1 else 1)

        # Hourglass glass shell outline and soft frosted aura
        for s in range(-64, 65):
            lx = s * 0.25
            hw = _glass_half_width(lx)
            if hw <= 0.0:
                continue
            for sign in (-1.0, 1.0):
                wx, wy = to_world(lx, sign * hw)
                # Top-facing rim catches specular highlights
                spec = math.sin(TAU * t + lx * 0.22)
                if sign < 0 and (abs(lx) < 1.2 or spec > 0.62):
                    lvl = 3
                else:
                    lvl = 2
                _set_max(g, int(round(wx)), int(round(wy)), lvl)
                # Subtle frosted outer glass halo (level 1)
                ax, ay = to_world(lx, sign * (hw + 0.95))
                _set_max(g, int(round(ax)), int(round(ay)), 1)

        # Glowing end-caps framing left and right ends
        for cap_lx in (-15.8, 15.8):
            hw = _glass_half_width(15.5) + 0.4
            for k in range(-12, 13):
                ly = (k / 12.0) * hw
                wx, wy = to_world(cap_lx, ly)
                _set_max(g, int(round(wx)), int(round(wy)), 3 if abs(ly) < 1.5 else 2)

        grids.append(g)

    return ("sand_hourglass.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 7. Bubble Stream
# ---------------------------------------------------------------------------
def make_bubble_stream() -> tuple[str, list[list[int]], int]:
    """Buoyant translucent soap bubbles rising, wobbling, and growing upward."""
    rng = random.Random(307)
    n_frames = 180

    # Curated well-spaced rising soap bubbles
    base_xs = [4.0, 9.0, 14.5, 20.0, 25.5, 31.0, 36.5, 40.5, 11.8, 22.8, 33.8]
    bubbles = []
    for i, bx in enumerate(base_xs):
        t0 = (i / len(base_xs) + rng.uniform(-0.04, 0.04)) % 1.0
        cycles = rng.choice((1, 1, 2))
        wob_amp = rng.uniform(0.9, 2.0)
        wob_freq = rng.choice((2, 3))
        wob_ph = rng.uniform(0.0, TAU)
        r_min = rng.uniform(0.9, 1.2)
        r_max = rng.uniform(2.2, 3.1)
        bubbles.append((bx, t0, cycles, wob_amp, wob_freq, wob_ph, r_min, r_max))

    # Tiny secondary micro-bubbles rising faster between the hero bubbles
    micro = [
        (rng.uniform(1.0, COLS - 2.0), rng.uniform(0.0, 1.0), rng.choice((2, 3)), rng.uniform(0.0, TAU))
        for _ in range(18)
    ]

    grids: list[list[int]] = []
    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()

        # Gently simmering bubble bed along the very bottom row
        for x in range(COLS):
            v = math.sin(TAU * (3.0 * t) + x * 0.65) + 0.5 * math.sin(TAU * (5.0 * t) - x * 1.1)
            if v > 1.05:
                _set_max(g, x, ROWS - 1, 2)
            elif v > 0.35:
                _set_max(g, x, ROWS - 1, 1)

        # Fast-rising micro-bubbles
        for mx0, t0, cycles, ph in micro:
            u = (t * cycles + t0) % 1.0
            my = (ROWS + 1.0) - u * (ROWS + 3.0)
            mx = mx0 + 0.65 * math.sin(TAU * (u * 2.0) + ph)
            _set_max(g, int(round(mx)), int(round(my)), 2 if u > 0.6 else 1)

        # Hero buoyant translucent soap bubbles expanding as they rise
        for bx, t0, cycles, wob_amp, wob_freq, wob_ph, r_min, r_max in bubbles:
            u = (t * cycles + t0) % 1.0
            # Slight buoyancy acceleration toward the surface
            y_prog = 0.72 * u + 0.28 * (u ** 1.35)
            cy = (ROWS + 2.6) - y_prog * (ROWS + 6.2)
            cx = bx + wob_amp * math.sin(TAU * (wob_freq * u) + wob_ph)
            # Grow smoothly as water pressure decreases
            r = r_min + (r_max - r_min) * (u ** 0.75)

            # Slight organic horizontal/vertical squish wobble as it rises
            sq = 1.0 + 0.12 * math.sin(TAU * (wob_freq * 2.0 * u) + wob_ph)
            rx = r * sq
            ry = r / sq

            steps = max(20, int(math.ceil(TAU * max(rx, ry) * 3.0)))
            for k in range(steps):
                ang = TAU * k / steps
                px = int(round(cx + rx * math.cos(ang)))
                py = int(round(cy + ry * math.sin(ang)))
                # Top-left specular glint (ang around -2.35 rad)
                d_glint = abs(math.atan2(math.sin(ang + 2.35), math.cos(ang + 2.35)))
                # Bottom-right faint underside shadow arc (ang around +0.78 rad)
                d_under = abs(math.atan2(math.sin(ang - 0.78), math.cos(ang - 0.78)))
                if d_glint < 0.68:
                    lvl = 3
                elif d_under < 0.95:
                    lvl = 1
                else:
                    lvl = 2
                _set_max(g, px, py, lvl)

            # Subtle inner specular bead on larger bubbles for extra glassiness
            if r >= 2.0:
                gx = int(round(cx - rx * 0.42))
                gy = int(round(cy - ry * 0.42))
                _set_max(g, gx, gy, 3)

        grids.append(g)

    return ("bubble_stream.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 8. Newton's Cradle
# ---------------------------------------------------------------------------
def make_newton_cradle() -> tuple[str, list[list[int]], int]:
    """Five glowing pendulums with true elastic momentum transfer and impact halos."""
    n_frames = 140

    n_balls = 5
    spacing = 4.0
    pivot_y = 0.0
    length = 7.45
    r_ball = 1.65
    max_angle = 0.94  # ~54 degrees for dramatic swinging arcs across 44 cols

    pivots_x = [21.5 + (i - 2) * spacing for i in range(n_balls)]

    grids: list[list[int]] = []
    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()

        # Angles of all 5 pendulums (exact C1 harmonic elastic momentum transfer)
        angles = [0.0] * n_balls
        impact_age_l = 9.0
        impact_age_r = 9.0

        if t < 0.25:
            # Left ball falling from left apex to impact at t = 0.25
            angles[0] = -max_angle * math.cos(TAU * t)
        elif t < 0.75:
            # Right ball swings out to right apex (t = 0.50) and returns at t = 0.75
            angles[4] = max_angle * math.sin(TAU * (t - 0.25))
            impact_age_l = t - 0.25
        else:
            # Left ball rebounds out to left apex at t = 1.0 (= 0.0)
            angles[0] = -max_angle * math.sin(TAU * (t - 0.75))
            impact_age_r = t - 0.75

        # Subtle crisp elastic shockwave recoil through middle balls right after impact
        for impact_age, direction in ((impact_age_l, 1.0), (impact_age_r, -1.0)):
            if 0.0 <= impact_age < 0.08:
                u = impact_age / 0.08
                amp = 0.045 * (1.0 - u)
                for idx in (1, 2, 3):
                    phase = (idx - 1) if direction > 0 else (3 - idx)
                    angles[idx] += direction * amp * math.sin((u * 1.4 - phase * 0.2) * math.pi)

        # Sleek overhead support crossbar (y = 0) with dual smooth specular glints
        # Keeps gentle continuous motion right through pendulum apex turnarounds
        sheen_a = 10.0 + ((t * 6.0) % 1.0) * 23.0
        sheen_b = 33.0 - ((t * 5.0) % 1.0) * 23.0
        for x in range(10, 34):
            base = 1 if (x < 12 or x > 31) else 2
            if abs(x - sheen_a) < 0.75 or abs(x - sheen_b) < 0.75:
                base = 3
            _set_max(g, x, 0, base)
        for px in pivots_x:
            _set_max(g, int(round(px)), 0, 3)

        # Expanding radial impact flash halos right at the collision contact zones
        for impact_age, contact_x in ((impact_age_l, 15.5), (impact_age_r, 27.5)):
            if 0.0 <= impact_age < 0.14:
                u = impact_age / 0.14
                cy_hit = pivot_y + length
                ring_r = 0.8 + u * 6.0
                for y in range(ROWS):
                    for x in range(COLS):
                        d = math.hypot(x - contact_x, y - cy_hit)
                        if abs(d - ring_r) < 0.9:
                            lvl = 3 if u < 0.28 else (2 if u < 0.62 else 1)
                            _set_max(g, x, y, lvl)

        # Draw taut faint strings first so spheres cleanly sit on top
        bob_pos: list[tuple[float, float]] = []
        for i, px in enumerate(pivots_x):
            ang = angles[i]
            bx = px + length * math.sin(ang)
            by = pivot_y + length * math.cos(ang)
            bob_pos.append((bx, by))
            _draw_line_max(g, px, pivot_y + 0.5, bx, by, 1)

        # Draw glowing pendulum spheres with specular core highlight
        for i, (bx, by) in enumerate(bob_pos):
            is_active = abs(angles[i]) > 0.06
            # Subtle motion glow trail behind moving outer balls
            if is_active:
                dt_dir = -1.0 if (i == 0 and t < 0.25) or (i == 4 and 0.50 <= t < 0.75) else 1.0
                for k in (1, 2):
                    tp = (t - k * 0.012) % 1.0
                    if i == 0:
                        a_tr = -max_angle * math.cos(TAU * tp) if tp < 0.25 else (
                            -max_angle * math.sin(TAU * (tp - 0.75)) if tp >= 0.75 else 0.0
                        )
                    else:
                        a_tr = max_angle * math.sin(TAU * (tp - 0.25)) if 0.25 <= tp < 0.75 else 0.0
                    tx = pivots_x[i] + length * math.sin(a_tr)
                    ty = pivot_y + length * math.cos(a_tr)
                    _splat_soft(g, tx, ty, 1 if k == 2 else 2, radius=1.0)
                _ = dt_dir

            x0 = max(0, int(math.floor(bx - r_ball - 0.6)))
            x1 = min(COLS - 1, int(math.ceil(bx + r_ball + 0.6)))
            y0 = max(0, int(math.floor(by - r_ball - 0.6)))
            y1 = min(ROWS - 1, int(math.ceil(by + r_ball + 0.6)))
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    d = math.hypot(x - bx, y - by)
                    # Offset specular light slightly toward upper-left
                    d_spec = math.hypot(x - (bx - 0.45), y - (by - 0.45))
                    if d <= r_ball + 0.05:
                        if d_spec <= 0.85 or (is_active and d <= 0.95):
                            lvl = 3
                        elif d <= r_ball - 0.28:
                            lvl = 2
                        else:
                            lvl = 2 if is_active else 1
                        _set_max(g, x, y, lvl)

            # Guarantee crisp collision flash across stationary center balls at impact
            if (0.0 <= impact_age_l < 0.045) or (0.0 <= impact_age_r < 0.045):
                _set_max(g, int(round(bx)), int(round(by)), 3)

        grids.append(g)

    return ("newton_cradle.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 9. Ripple Interference
# ---------------------------------------------------------------------------
def make_ripple_interference() -> tuple[str, list[list[int]], int]:
    """Two orbiting wave sources producing crisp shifting Moire interference fringes."""
    n_frames = 180
    cx, cy = (COLS - 1) * 0.5, (ROWS - 1) * 0.5
    k_wave = 1.48         # spatial wavenumber tuned for crisp fringes on 44x11
    cycles = 7.0          # integer temporal cycles for seamless loop

    grids: list[list[int]] = []
    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()

        # Two wave sources orbiting smoothly in wide Lissajous / elliptical paths
        s1x = cx + 11.8 * math.cos(TAU * t)
        s1y = cy + 2.8 * math.sin(TAU * t)
        s2x = cx - 11.8 * math.cos(TAU * t)
        s2y = cy + 2.8 * math.sin(TAU * (2.0 * t))

        phase_t = TAU * cycles * t
        for y in range(ROWS):
            for x in range(COLS):
                d1 = math.hypot(x - s1x, (y - s1y) * 1.05)
                d2 = math.hypot(x - s2x, (y - s2y) * 1.05)
                w1 = math.sin(k_wave * d1 - phase_t) / (1.0 + 0.032 * d1)
                w2 = math.sin(k_wave * d2 - phase_t + 0.35 * math.sin(TAU * t)) / (1.0 + 0.032 * d2)
                amp = (w1 + w2) * 0.5

                # Crisp constructive crests (3), mid-slopes (2), dim fringes (1), dark nodes (0)
                if amp >= 0.50:
                    lvl = 3
                elif amp >= 0.14:
                    lvl = 2
                elif amp >= -0.22:
                    lvl = 1
                else:
                    lvl = 0
                g[y][x] = lvl

        # Bright pulsing pinpoint cores marking the orbiting sources
        for sx, sy in ((s1x, s1y), (s2x, s2y)):
            _splat_soft(g, sx, sy, 3, radius=0.95)

        grids.append(g)

    return ("ripple_interference.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 10. Tornado
# ---------------------------------------------------------------------------
def make_tornado() -> tuple[str, list[list[int]], int]:
    """Spinning 3D perspective funnel vortex swaying gently with orbiting debris."""
    rng = random.Random(310)
    n_frames = 200

    # 3D debris particles orbiting around the funnel wall (front = 3, back = 1)
    debris = []
    for _ in range(18):
        y_base = rng.uniform(2.2, 9.6)
        ang0 = rng.uniform(0.0, TAU)
        spin_cycles = rng.choice((4, 5, 6, 7))
        rad_mult = rng.uniform(1.12, 1.85)
        bob_ph = rng.uniform(0.0, TAU)
        debris.append((y_base, ang0, spin_cycles, rad_mult, bob_ph))

    # Kicked-up ground dust wisps
    dust = [
        (rng.uniform(-1.0, 1.0), rng.uniform(0.0, 1.0), rng.choice((3, 4)))
        for _ in range(16)
    ]

    def _spine_x(y: float, t: float) -> float:
        """Curved S-bend funnel spine swaying smoothly back and forth."""
        base_sway = 21.5 + 8.8 * math.sin(TAU * t)
        # Upper cloud lags behind base sway slightly for whip-like realism
        yn = 1.0 - y / (ROWS - 1)  # 0 at ground, 1 at top cloud
        lag_sway = 3.2 * math.sin(TAU * t - 0.9 * yn)
        wobble = 0.85 * math.sin(TAU * (3.0 * t) - yn * 4.2)
        return base_sway + (lag_sway - 3.2 * math.sin(TAU * t)) * yn + wobble

    def _funnel_r(y: float) -> float:
        """Tight base flaring smoothly into a broad funnel cloud overhead."""
        yn = 1.0 - y / (ROWS - 1)
        return 1.35 + 7.2 * (yn ** 1.65)

    grids: list[list[int]] = []
    for f in range(n_frames):
        t = f / n_frames
        g = blank_grid()

        # Swirling storm cloud deck along top rows (y = 0..1)
        top_cx = _spine_x(0.0, t)
        for y in (0, 1):
            for x in range(COLS):
                dx = abs(x - top_cx)
                if dx < 14.5 - y * 2.5:
                    churn = math.sin(TAU * (4.0 * t) + x * 0.45 + y * 1.4)
                    if y == 0:
                        lvl = 2 if (dx < 8.5 and churn > -0.1) else 1
                    else:
                        lvl = 2 if (dx < 6.0 and churn > 0.25) else (1 if dx < 10.5 else 0)
                    _set_max(g, x, y, lvl)

        # Brief deep-cloud lightning glint inside storm top
        for flash_t in (0.28, 0.74):
            if abs(t - flash_t) < 0.015:
                fx = int(round(top_cx + (3.0 if flash_t < 0.5 else -3.5)))
                _set_max(g, fx, 0, 3)
                _set_max(g, fx + 1, 1, 3)

        # Back-half of orbiting debris (depth-sorted BEHIND funnel -> level 1)
        for y_base, ang0, spin_cyc, rad_mult, bob_ph in debris:
            ang = ang0 + TAU * spin_cyc * t
            if math.sin(ang) <= 0.0:
                dy = 0.55 * math.sin(TAU * 2.0 * t + bob_ph)
                yy = max(1.0, min(ROWS - 1.0, y_base + dy))
                rx = _funnel_r(yy) * rad_mult
                sx = _spine_x(yy, t)
                px = int(round(sx + rx * math.cos(ang)))
                py = int(round(yy + 0.35 * math.sin(ang)))
                _set_max(g, px, py, 1)

        # Back-half of spinning helical funnel bands (dimmer level 1)
        n_rings = 22
        for ri in range(n_rings):
            y = 1.0 + (ri / (n_rings - 1)) * 9.0
            r = _funnel_r(y)
            sx = _spine_x(y, t)
            twist = TAU * (5.0 * t) - (1.0 - y / 10.0) * 5.6
            steps = max(18, int(math.ceil(r * 5.0)))
            for s in range(steps):
                ang = TAU * s / steps
                depth = math.sin(ang)
                if depth <= 0.0:
                    band = math.sin(ang * 2.0 + twist)
                    if band > -0.15:
                        px = int(round(sx + r * math.cos(ang)))
                        py = int(round(y + 0.25 * depth))
                        _set_max(g, px, py, 1)

        # Front-half of spinning helical funnel bands (crisp 3 edges & 2 core)
        for ri in range(n_rings):
            y = 1.0 + (ri / (n_rings - 1)) * 9.0
            r = _funnel_r(y)
            sx = _spine_x(y, t)
            twist = TAU * (5.0 * t) - (1.0 - y / 10.0) * 5.6
            steps = max(20, int(math.ceil(r * 6.0)))
            for s in range(steps):
                ang = TAU * s / steps
                depth = math.sin(ang)
                if depth > 0.0:
                    band = math.sin(ang * 2.0 + twist)
                    px = int(round(sx + r * math.cos(ang)))
                    py = int(round(y + 0.25 * depth))
                    # Sharp edge highlight catches light at outer silhouettes and bright spiral ridge
                    if abs(math.cos(ang)) > 0.80 or band > 0.65:
                        lvl = 3
                    elif band > -0.25:
                        lvl = 2
                    else:
                        lvl = 1
                    _set_max(g, px, py, lvl)

        # Swirling kicked-up ground dust plume flaring left/right along row 9..10
        base_x = _spine_x(10.0, t)
        for side, t0, cycles in dust:
            u = (t * cycles + t0) % 1.0
            sign = 1.0 if side >= 0 else -1.0
            dx = sign * (1.2 + u * 8.2)
            dy = -u * (1.0 - u) * 3.4
            px = int(round(base_x + dx))
            py = int(round(10.0 + dy))
            lvl = 3 if u < 0.22 else (2 if u < 0.58 else 1)
            _set_max(g, px, py, lvl)

        # Front-half of orbiting debris (depth-sorted IN FRONT -> bright level 3!)
        for y_base, ang0, spin_cyc, rad_mult, bob_ph in debris:
            ang = ang0 + TAU * spin_cyc * t
            if math.sin(ang) > 0.0:
                dy = 0.55 * math.sin(TAU * 2.0 * t + bob_ph)
                yy = max(1.0, min(ROWS - 1.0, y_base + dy))
                rx = _funnel_r(yy) * rad_mult
                sx = _spine_x(yy, t)
                px = int(round(sx + rx * math.cos(ang)))
                py = int(round(yy + 0.35 * math.sin(ang)))
                _set_max(g, px, py, 3 if math.sin(ang) > 0.32 else 2)

        grids.append(g)

    return ("tornado.gif", grids, DURATION_MS)


GENERATORS = (
    make_waterfall,
    make_solar_eclipse,
    make_northern_wind,
    make_jellyfish,
    make_candle_flame,
    make_sand_hourglass,
    make_bubble_stream,
    make_newton_cradle,
    make_ripple_interference,
    make_tornado,
)
