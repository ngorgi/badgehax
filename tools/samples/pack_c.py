"""Pack C: Nature & Physics — 10 silky-smooth 4-bit (16-level, 0..15) looping
44x11 LED badge animations (pure Python stdlib only).

Exports:
  - ``COLS = 44``, ``ROWS = 11``
  - ``blank_grid()``
  - ``GENERATORS`` (tuple of 10 no-arg functions)

Each generator returns ``(filename, grids, duration_ms)`` where:
  - ``filename`` is a ``.gif`` name
  - ``grids`` is a list of 90..130 frames (prefer 128 to fit G16A flash
    <= 31,744 B), each an 11x44 list of lists of ints strictly in ``0..15``,
    wrapping seamlessly from last frame to first
  - ``duration_ms`` is ``17`` (~58.8 FPS) or ``20..28`` for slower multi-beat
    loops

All animations render into continuous float buffers (0.0..15.0) using smooth
gradients, sub-pixel anti-aliasing, volumetric glows/halos, motion trails, and
exponential decay before rounding to 4-bit integers.
"""

from __future__ import annotations

import math
import random

COLS = 44
ROWS = 11
MAX_LEVEL = 15.0
DURATION_MS = 17
TAU = 2.0 * math.pi


def blank_grid() -> list[list[int]]:
    """Return an 11x44 grid filled with 0s (grid[y][x])."""
    return [[0] * COLS for _ in range(ROWS)]


def _blank_float() -> list[list[float]]:
    """Return an 11x44 float buffer filled with 0.0 (buf[y][x])."""
    return [[0.0] * COLS for _ in range(ROWS)]


def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)


def _clamp01(x: float) -> float:
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    if edge0 == edge1:
        return 0.0 if x < edge0 else 1.0
    u = _clamp01((x - edge0) / (edge1 - edge0))
    return u * u * (3.0 - 2.0 * u)


def _wrap_dx(dx: float) -> float:
    half = COLS * 0.5
    if dx > half:
        return dx - COLS
    if dx < -half:
        return dx + COLS
    return dx


def _circ_dist(a: float, b: float) -> float:
    """Shortest wrapped distance on [0, 1)."""
    d = abs(a - b) % 1.0
    return min(d, 1.0 - d)


def _set_max_f(
    buf: list[list[float]], x: int, y: int, val: float, wrap_x: bool = False
) -> None:
    if val <= 0.0 or not (0 <= y < ROWS):
        return
    if wrap_x:
        x %= COLS
    elif not (0 <= x < COLS):
        return
    v = MAX_LEVEL if val > MAX_LEVEL else val
    if v > buf[y][x]:
        buf[y][x] = v


def _add_f(
    buf: list[list[float]], x: int, y: int, val: float, wrap_x: bool = False
) -> None:
    if val <= 0.0 or not (0 <= y < ROWS):
        return
    if wrap_x:
        x %= COLS
    elif not (0 <= x < COLS):
        return
    nv = buf[y][x] + val
    buf[y][x] = MAX_LEVEL if nv > MAX_LEVEL else nv


def _set_raw_f(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS:
        buf[y][x] = _clamp(val, 0.0, MAX_LEVEL)


def _splat_bilinear(
    buf: list[list[float]],
    cx: float,
    cy: float,
    val: float,
    mode: str = "max",
    wrap_x: bool = False,
) -> None:
    """Sub-pixel bilinear stamp onto the float buffer."""
    if val <= 0.0:
        return
    x0 = math.floor(cx)
    y0 = math.floor(cy)
    fx = cx - x0
    fy = cy - y0
    for dy in (0, 1):
        wy = (1.0 - fy) if dy == 0 else fy
        if wy <= 0.0:
            continue
        py = y0 + dy
        if not (0 <= py < ROWS):
            continue
        for dx in (0, 1):
            wx = (1.0 - fx) if dx == 0 else fx
            if wx <= 0.0:
                continue
            px = x0 + dx
            w = val * wx * wy
            if mode == "add":
                _add_f(buf, px, py, w, wrap_x=wrap_x)
            else:
                _set_max_f(buf, px, py, w, wrap_x=wrap_x)


def _splat_gauss(
    buf: list[list[float]],
    cx: float,
    cy: float,
    peak: float,
    sigma: float,
    mode: str = "max",
    wrap_x: bool = False,
    cutoff_sigmas: float = 3.0,
) -> None:
    """Soft Gaussian glow/dot in float space."""
    if peak <= 0.0 or sigma <= 0.0:
        return
    rad = sigma * cutoff_sigmas
    inv_2s2 = 1.0 / (2.0 * sigma * sigma)
    y0 = max(0, int(math.floor(cy - rad)))
    y1 = min(ROWS - 1, int(math.ceil(cy + rad)))
    x0 = int(math.floor(cx - rad))
    x1 = int(math.ceil(cx + rad))
    if not wrap_x:
        x0 = max(0, x0)
        x1 = min(COLS - 1, x1)
    for y in range(y0, y1 + 1):
        dy = y - cy
        dy2 = dy * dy
        for x in range(x0, x1 + 1):
            dx = x - cx
            w = peak * math.exp(-(dx * dx + dy2) * inv_2s2)
            if w < 0.08:
                continue
            if mode == "add":
                _add_f(buf, x, y, w, wrap_x=wrap_x)
            else:
                _set_max_f(buf, x, y, w, wrap_x=wrap_x)


def _draw_aa_line(
    buf: list[list[float]],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    val: float,
    sigma: float = 0.48,
    mode: str = "max",
    wrap_x: bool = False,
) -> None:
    """Smooth anti-aliased line segment using perpendicular Gaussian falloff."""
    if val <= 0.0:
        return
    pad = sigma * 2.8
    min_y = max(0, int(math.floor(min(y0, y1) - pad)))
    max_y = min(ROWS - 1, int(math.ceil(max(y0, y1) + pad)))
    min_x = int(math.floor(min(x0, x1) - pad))
    max_x = int(math.ceil(max(x0, x1) + pad))
    if not wrap_x:
        min_x = max(0, min_x)
        max_x = min(COLS - 1, max_x)
    seg_x = x1 - x0
    seg_y = y1 - y0
    seg_len2 = seg_x * seg_x + seg_y * seg_y
    inv_2s2 = 1.0 / (2.0 * sigma * sigma)
    for y in range(min_y, max_y + 1):
        py = y - y0
        for x in range(min_x, max_x + 1):
            px = x - x0
            if seg_len2 > 1e-8:
                u = _clamp01((px * seg_x + py * seg_y) / seg_len2)
                cx = x0 + u * seg_x
                cy = y0 + u * seg_y
            else:
                cx, cy = x0, y0
            d2 = (x - cx) ** 2 + (y - cy) ** 2
            w = val * math.exp(-d2 * inv_2s2)
            if w < 0.08:
                continue
            if mode == "add":
                _add_f(buf, x, y, w, wrap_x=wrap_x)
            else:
                _set_max_f(buf, x, y, w, wrap_x=wrap_x)


def _quantize(buf: list[list[float]]) -> list[list[int]]:
    """Quantize float buffer (0..15) smoothly into native 64-level ints 0..63."""
    out: list[list[int]] = []
    for row in buf:
        out.append([int(round(_clamp(v, 0.0, MAX_LEVEL) * (63.0 / 15.0))) for v in row])
    return out


# ---------------------------------------------------------------------------
# 1. Waterfall
# ---------------------------------------------------------------------------
def make_waterfall() -> tuple[str, list[list[list[int]]], int]:
    """Silky twin-cascade waterfall with continuous flow, mist glow, and spray."""
    rng = random.Random(301)
    n_frames = 128

    # Per-column water sheet profile (cliff flanks frame twin cascades)
    col_profile: list[tuple[float, float, int, float]] = []
    for x in range(COLS):
        if x < 5 or x >= COLS - 5:
            col_profile.append((0.0, 0.0, 0, rng.uniform(0.0, TAU)))
        elif 16 <= x <= 17:
            # Dark mossy cleft dividing main sheet and side ribbon
            col_profile.append((0.24, rng.uniform(0.0, TAU), 3, rng.uniform(0.0, TAU)))
        else:
            if x < 16:
                center, half = 10.0, 6.2
            else:
                center, half = 28.0, 11.4
            norm = max(0.0, 1.0 - ((x - center) / half) ** 2)
            base_amp = 0.38 + 0.62 * (norm ** 0.75)
            speed_cycles = rng.choice((3, 4, 5))
            phase = rng.uniform(0.0, TAU)
            col_profile.append((base_amp, rng.uniform(0.0, TAU), speed_cycles, phase))

    # Crisp falling shimmer streaks with sub-pixel horizontal positions
    streaks = []
    for _ in range(38):
        x = rng.uniform(5.2, COLS - 6.2)
        if 15.6 <= x <= 18.4:
            x = rng.choice((13.8, 14.7, 18.9, 19.8))
        cycles = rng.choice((4, 5, 6))
        t0 = rng.uniform(0.0, 1.0)
        length = rng.uniform(1.8, 4.0)
        bright = rng.uniform(11.5, 15.0)
        streaks.append((x, cycles, t0, length, bright))

    # Parabolic spray droplets arcing up from plunge pool
    droplets = []
    for _ in range(32):
        x0 = rng.uniform(4.8, COLS - 5.8)
        vx = rng.uniform(-3.8, 3.8)
        peak_h = rng.uniform(1.0, 3.4)
        cycles = rng.choice((3, 4, 5))
        t0 = rng.uniform(0.0, 1.0)
        bright = rng.uniform(9.0, 15.0)
        droplets.append((x0, vx, peak_h, cycles, t0, bright))

    # Soft drifting mist puffs hovering over the basin
    mists = [
        (rng.uniform(4.0, COLS - 5.0), rng.uniform(7.1, 9.2), rng.uniform(1.4, 2.8),
         rng.uniform(0.0, TAU), rng.choice((1, 2, 3)))
        for _ in range(14)
    ]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_float()

        # Wet cliff flanks with damp gradient sheen & dripping specular edges
        for x in range(COLS):
            if x < 5 or x >= COLS - 5:
                dist_edge = (4 - x) if x < 5 else (x - (COLS - 5))
                for y in range(ROWS):
                    damp = math.exp(-dist_edge * 0.72)
                    shimmer = 0.5 + 0.5 * math.sin(TAU * (3.0 * t) - y * 0.75 + x * 1.1)
                    # Reflected glow from plunge pool rises up lower rock wall
                    pool_bounce = math.exp(-((ROWS - 1 - y) / 2.6) ** 2) * damp * 4.8
                    wall = damp * (1.2 + 2.6 * (shimmer ** 2.2)) + pool_bounce
                    if dist_edge >= 2 and y < 7:
                        wall *= 0.42
                    _set_max_f(buf, x, y, wall)

        # Falling water sheets with smooth gravity-accelerated ribbons
        for x in range(5, COLS - 5):
            amp, wave_ph, cycles, ph = col_profile[x]
            for y in range(10):
                # Accelerated vertical coordinate makes droplets stretch downward
                yn = (y / 9.0) ** 0.76
                s1 = 0.5 + 0.5 * math.sin(TAU * (cycles * t - yn * 1.65) + ph)
                s2 = 0.5 + 0.5 * math.sin(TAU * ((cycles - 1) * t - yn * 2.55) + wave_ph + x * 0.34)
                s3 = 0.5 + 0.5 * math.sin(TAU * ((cycles + 1) * t - yn * 3.10) - x * 0.62)
                flow = amp * (0.28 + 0.34 * s1 + 0.24 * s2 + 0.14 * s3)

                # Rolling aerated white-water crest lip at top
                if y <= 1:
                    crest_wave = 0.62 + 0.38 * math.sin(TAU * (3.0 * t) + x * 0.52)
                    lip_w = 1.0 if y == 0 else 0.52
                    flow = max(flow, amp * (0.58 + 0.48 * crest_wave) * (0.65 + 0.35 * lip_w))

                # Subtle depth darkening in lower drop before hitting mist
                depth_curve = 0.88 + 0.14 * math.sin(math.pi * yn)
                val = flow * depth_curve * 12.6

                # Smooth volumetric mist veil rising from plunge pool
                if y >= 6:
                    mist_lift = _smoothstep(5.5, 9.2, y) * (2.6 + 1.8 * math.sin(TAU * (3.0 * t) - x * 0.42))
                    val = max(val, val * 0.65 + mist_lift)

                _set_max_f(buf, x, y, val)

        # Accelerating sub-pixel shimmer streaks with smooth fading tails
        for x, cycles, t0, length, bright in streaks:
            u = (t * cycles + t0) % 1.0
            y_head = (u * u * 0.58 + u * 0.42) * 11.2 - 1.2
            samples = int(math.ceil(length * 3.0))
            for k in range(samples):
                frac = k / max(1, samples - 1)
                sy = y_head - frac * length
                if -0.5 <= sy <= 9.2:
                    fade = (1.0 - frac) ** 1.65
                    # Slight horizontal weave for organic turbulence
                    sx = x + 0.18 * math.sin(TAU * (2.0 * t) + sy * 0.7)
                    _splat_bilinear(buf, sx, sy, bright * fade, mode="max")

        # Soft drifting volumetric mist clouds above the splash pool
        for mx0, my0, rad, ph, cyc in mists:
            mx = mx0 + 1.8 * math.sin(TAU * (cyc * t) + ph)
            my = my0 + 0.45 * math.cos(TAU * (cyc * t) + ph * 1.3)
            pulse = 0.55 + 0.45 * math.sin(TAU * (2.0 * t) + ph)
            _splat_gauss(buf, mx, my, 3.8 * pulse, rad * 0.65, mode="add", cutoff_sigmas=2.2)

        # Foaming splash bank & radiating plunge-pool ripples (y = 8..10)
        for x in range(COLS):
            in_main = 4.0 <= x <= COLS - 5.0
            d_c1 = abs(x - 10.0)
            d_c2 = abs(x - 28.0)
            sheet_prox = max(math.exp(-((d_c1 / 6.2) ** 2)), math.exp(-((d_c2 / 10.8) ** 2)))
            ripple = 0.5 + 0.5 * (
                0.5 * math.sin(TAU * (4.0 * t) - d_c1 * 0.85)
                + 0.5 * math.sin(TAU * (4.0 * t) - d_c2 * 0.75)
            )
            foam_noise = 0.5 + 0.5 * math.sin(
                TAU * (5.0 * t) + x * 0.68 + 0.8 * math.sin(TAU * 2.0 * t + x * 0.25)
            )

            # Row 10: bright churning plunge pool
            pool_v = (3.5 + 7.8 * sheet_prox) * (0.62 + 0.38 * ripple) + (2.6 * foam_noise if in_main else 0.0)
            _set_max_f(buf, x, 10, pool_v)

            # Row 9: aerated white-water foam cushion
            foam_v = (1.6 + 8.6 * sheet_prox) * (0.58 + 0.42 * foam_noise)
            if in_main and x in (16, 17):
                foam_v *= 0.62
            _set_max_f(buf, x, 9, foam_v)

            # Row 8: soft spray edge
            if in_main:
                spray_v = sheet_prox * (3.2 + 3.4 * ripple)
                _set_max_f(buf, x, 8, spray_v)

        # Sub-pixel parabolic splashing droplets with soft glow
        for x0, vx, peak_h, cycles, t0, bright in droplets:
            u = (t * cycles + t0) % 1.0
            px = x0 + vx * (u - 0.15)
            py = 9.6 - 4.0 * peak_h * u * (1.0 - u)
            arc_glow = math.sin(math.pi * u) ** 0.55
            _splat_gauss(buf, px, py, bright * arc_glow, 0.55, mode="max", cutoff_sigmas=2.4)

        grids.append(_quantize(buf))

    return ("waterfall.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 2. Solar Eclipse
# ---------------------------------------------------------------------------
def make_solar_eclipse() -> tuple[str, list[list[list[int]]], int]:
    """Moon gliding across a limb-darkened sun to totality with diamond ring."""
    rng = random.Random(302)
    n_frames = 128
    duration_ms = 28  # 3.58 s majestic multi-beat eclipse cycle
    cx, cy = 21.5, 5.0
    r_sun = 3.65
    r_moon = 3.85

    # Sub-pixel background stars revealed as sky darkens into totality
    stars = []
    for _ in range(42):
        sx = rng.uniform(0.5, COLS - 1.5)
        sy = rng.uniform(0.4, ROWS - 1.4)
        if math.hypot(sx - cx, sy - cy) > 5.4:
            stars.append((sx, sy, rng.uniform(0.0, TAU), rng.choice((1, 2, 3)), rng.uniform(0.65, 1.0)))

    # Radial corona streamers stretching equatorially
    streamers = [
        (
            i * TAU / 14.0 + rng.uniform(-0.12, 0.12),
            rng.uniform(3.2, 8.2),
            rng.choice((1, 2)),
            rng.uniform(0.0, TAU),
            rng.uniform(0.24, 0.42),
        )
        for i in range(14)
    ]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_float()

        # Ease moon slowly through totality at t = 0.5, clearing sun cleanly at t=0,1
        eased = t - 0.115 * math.sin(TAU * t)
        moon_x = (cx - 12.6) + 25.2 * eased
        moon_y = cy + 0.14 * math.sin(TAU * t)

        sep = math.hypot(moon_x - cx, moon_y - cy)
        totality = _smoothstep(r_sun + r_moon * 0.72, 0.35, sep)
        contact_dist = abs(sep - 0.90)
        diamond = math.exp(-((contact_dist / 0.62) ** 2))
        corona_strength = _smoothstep(r_sun + r_moon * 1.18, 1.2, sep)
        base_solar_halo = 0.36 + 0.08 * math.sin(TAU * 2.0 * t)

        # Twinkling sub-pixel stars brightening smoothly during eclipse
        for sx, sy, ph, freq, amp in stars:
            tw = 0.45 + 0.55 * math.sin(TAU * (freq * t) + ph)
            sv = (1.6 + 6.8 * corona_strength) * tw * amp
            if sv > 0.6:
                _splat_bilinear(buf, sx, sy, sv, mode="max")

        if sep > 1e-4:
            dir_x = (cx - moon_x) / sep
            dir_y = (cy - moon_y) / sep
        else:
            dir_x, dir_y = 1.0, 0.0
        diamond_ang = math.atan2(dir_y, dir_x)
        fx = cx + r_sun * math.cos(diamond_ang)
        fy = cy + r_sun * math.sin(diamond_ang)

        for y in range(ROWS):
            dy = y - cy
            for x in range(COLS):
                dx = x - cx
                d_sun = math.hypot(dx, dy)
                d_moon = math.hypot(x - moon_x, y - moon_y)
                ang = math.atan2(dy, dx)

                # Continuous volumetric corona streamers & radial halo
                if d_sun >= r_sun - 0.4:
                    eq_bias = 1.0 + 1.55 * (math.cos(ang) ** 2)
                    swirl = ang - 0.12 * (d_sun - r_sun) + 0.18 * math.sin(TAU * 3.0 * t + d_sun * 0.42)
                    streamer_val = 0.0
                    for s_ang, s_len, s_spd, s_ph, s_wid in streamers:
                        da = math.atan2(math.sin(swirl - s_ang), math.cos(swirl - s_ang))
                        w = math.exp(-((da / s_wid) ** 2))
                        pulse = 0.68 + 0.32 * math.sin(TAU * (s_spd * t) + s_ph)
                        reach = r_sun + s_len * eq_bias * pulse
                        if d_sun < reach:
                            fall = (1.0 - max(0.0, d_sun - r_sun) / max(0.5, reach - r_sun)) ** 1.45
                            streamer_val = max(streamer_val, w * fall)

                    eff_corona = max(base_solar_halo, corona_strength)
                    base_halo = math.exp(-max(0.0, d_sun - r_sun) / ((1.75 + 1.55 * corona_strength) * eq_bias))
                    chromo = math.exp(-(((d_sun - (r_sun + 0.25)) / 0.68) ** 2))

                    c_val = eff_corona * (6.8 * base_halo + 8.6 * streamer_val) + corona_strength * 6.5 * chromo

                    # Diamond-ring flare bloom + smooth anisotropic diffraction spikes
                    if diamond > 0.01:
                        da_d = math.atan2(math.sin(ang - diamond_ang), math.cos(ang - diamond_ang))
                        df = math.hypot(x - fx, y - fy)
                        flare_core = math.exp(-((df / 1.9) ** 2))
                        spike_main = math.exp(-((da_d / 0.16) ** 2)) * math.exp(-df / 8.5)
                        da_ortho = abs(abs(da_d) - math.pi * 0.5)
                        spike_cross = math.exp(-((da_ortho / 0.12) ** 2)) * math.exp(-df / 4.2)
                        c_val += diamond * (14.5 * flare_core + 9.0 * spike_main + 4.5 * spike_cross)

                    _set_max_f(buf, x, y, c_val)

                # Anti-aliased solar photosphere disc with boiling convection cells
                sun_cov = _smoothstep(r_sun + 0.55, r_sun - 0.55, d_sun)
                if sun_cov > 0.0:
                    r_norm = min(1.0, d_sun / r_sun)
                    # Classic solar limb profile + subtle boiling granulation
                    gran = (
                        math.sin(dx * 1.65 + TAU * 2.0 * t) * math.cos(dy * 1.55 - TAU * 2.0 * t)
                        + 0.45 * math.sin((dx - dy) * 1.15 + TAU * 3.0 * t)
                    )
                    photo = 11.4 + 2.4 * (1.0 - r_norm ** 2) + 1.5 * gran
                    # Bright edge rim just before moon covers it
                    rim_bright = 2.0 * math.exp(-(((r_norm - 0.90) / 0.18) ** 2))
                    _set_max_f(buf, x, y, (photo + rim_bright) * sun_cov)

                # Crisp anti-aliased moon silhouette masking sun/corona to pitch black
                moon_occ = _smoothstep(r_moon + 0.42, r_moon - 0.35, d_moon)
                if moon_occ > 0.0:
                    # Keep deep shadow interior pure 0 with silky thin limb edge
                    buf[y][x] *= (1.0 - moon_occ)

        # Pinpoint blazing diamond glint on contact limb
        if diamond > 0.08:
            _splat_gauss(buf, fx, fy, 15.0 * diamond, 0.95, mode="max", cutoff_sigmas=3.2)

        # Sparkling Baily's beads & soft solar prominences along black limb in totality
        if totality > 0.45:
            for k in range(10):
                ba = k * TAU / 10.0 + TAU * t * 0.5
                bx = cx + (r_moon + 0.18) * math.cos(ba)
                by = cy + (r_moon + 0.18) * math.sin(ba)
                pulse = 0.5 + 0.5 * math.sin(TAU * 3.0 * t + k * 1.7)
                if pulse > 0.35:
                    _splat_gauss(
                        buf, bx, by, (10.0 + 5.0 * pulse) * totality, 0.52,
                        mode="max", cutoff_sigmas=2.4,
                    )

        grids.append(_quantize(buf))

    return ("solar_eclipse.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 3. Northern Wind
# ---------------------------------------------------------------------------
def make_northern_wind() -> tuple[str, list[list[list[int]]], int]:
    """Flowing sub-pixel wind ribbons, spiral vortex eddies, and trailing motes."""
    rng = random.Random(303)
    n_frames = 128

    eddies = [
        (0.0, 4.1, 2.5, 1.0, 1),
        (22.0, 6.7, 2.2, -1.0, 1),
    ]

    ribbons = [
        (1.5, 1.05, 2.0, 0.2, 2),
        (3.6, 1.30, 2.0, 1.4, 3),
        (5.5, 1.35, 3.0, 2.6, 2),
        (7.6, 1.15, 2.0, 3.8, 3),
        (9.3, 0.80, 2.0, 5.1, 2),
    ]

    motes = []
    for _ in range(16):
        y_base = rng.uniform(1.1, 9.6)
        x_phase = rng.uniform(0.0, COLS)
        cycles = rng.choice((1, 2))
        amp = rng.uniform(0.8, 1.8)
        ph = rng.uniform(0.0, TAU)
        bright = rng.uniform(11.0, 15.0)
        motes.append((y_base, x_phase, cycles, amp, ph, bright))

    def _mote_pos(
        mote: tuple[float, float, int, float, float, float], t: float
    ) -> tuple[float, float]:
        y_base, x_phase, cycles, amp, ph, _ = mote
        x = (x_phase + cycles * COLS * t) % COLS
        y = y_base + amp * math.sin(TAU * (x / COLS * 2.0 - t) + ph)
        for ex0, ey, rad, edir, e_cyc in eddies:
            ex = (ex0 + e_cyc * COLS * t) % COLS
            dx = _wrap_dx(x - ex)
            dy = y - ey
            d = math.hypot(dx, dy)
            if d < rad * 2.0:
                swirl = math.exp(-((d / rad) ** 2))
                ang = math.atan2(dy, dx) + edir * swirl * 1.48
                nd = d * (1.0 - 0.14 * swirl)
                x = (ex + nd * math.cos(ang)) % COLS
                y = ey + nd * math.sin(ang)
        return x, _clamp(y, 0.3, ROWS - 1.3)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_float()

        # Subtle background atmospheric breeze haze for silky depth
        for y in range(ROWS):
            yn = y / (ROWS - 1)
            for x in range(COLS):
                xn = x / COLS
                haze = (
                    0.5
                    + 0.5 * math.sin(TAU * (2.0 * xn - t) + yn * 2.4)
                ) * (
                    0.5
                    + 0.5 * math.sin(TAU * (xn - 2.0 * t) - yn * 1.6)
                )
                if haze > 0.36:
                    buf[y][x] = (haze - 0.36) * 3.4

        # Flowing anti-aliased streamline ribbons with smooth Gaussian gusts
        for y_base, amp, freq, ph, spd in ribbons:
            prev_x = None
            prev_y = None
            steps = COLS * 2
            for s in range(steps + 1):
                x = s * 0.5
                xn = x / COLS
                y = y_base + amp * math.sin(TAU * (freq * xn - t) + ph)
                y += 0.40 * math.sin(TAU * (freq * 2.0 * xn + t) + ph * 1.7)
                gust = 0.5 + 0.5 * math.sin(TAU * (spd * xn - spd * t) + ph)
                intensity = (gust ** 2.1) * 11.2
                if prev_x is not None and intensity > 0.35:
                    _draw_aa_line(
                        buf, prev_x, prev_y, x, y, intensity,
                        sigma=0.46, mode="max", wrap_x=True,
                    )
                prev_x, prev_y = x, y

        # Drifting logarithmic spiral vortex eddies with soft arms
        for ex0, ey, rad, edir, e_cyc in eddies:
            ex = (ex0 + e_cyc * COLS * t) % COLS
            for arm in range(2):
                base_ang = arm * math.pi + edir * TAU * 3.0 * t
                for k in range(28):
                    u = k / 27.0
                    r = 0.35 + u * (rad + 1.2)
                    ang = base_ang - edir * u * 3.3
                    px = ex + r * math.cos(ang)
                    py = ey + r * 0.85 * math.sin(ang)
                    arm_v = 10.5 * math.sin(math.pi * (0.12 + 0.88 * u)) * (1.0 - 0.58 * u)
                    _splat_bilinear(buf, px, py, arm_v, mode="max", wrap_x=True)

        # Glowing leaves / dust motes with silky exponential multi-sample trails
        for mote in motes:
            bright = mote[5]
            for trail in range(11, -1, -1):
                tt = (t - trail * 0.0068) % 1.0
                mx, my = _mote_pos(mote, tt)
                decay = math.exp(-trail * 0.28)
                val = bright * decay
                if trail == 0:
                    _splat_gauss(buf, mx, my, val, 0.58, mode="max", wrap_x=True, cutoff_sigmas=2.5)
                    # Subtle fluttering companion sparkle on brightest leaves
                    if bright > 13.5:
                        flut = 0.48 * math.sin(TAU * 4.0 * t + mote[4])
                        _splat_bilinear(buf, mx, my + flut, 6.2, mode="max", wrap_x=True)
                else:
                    _splat_bilinear(buf, mx, my, val, mode="max", wrap_x=True)

        grids.append(_quantize(buf))

    return ("northern_wind.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 4. Jellyfish
# ---------------------------------------------------------------------------
def make_jellyfish() -> tuple[str, list[list[list[int]]], int]:
    """Translucent bioluminescent jellyfish with volumetric dome and soft tentacles."""
    rng = random.Random(304)
    n_frames = 128
    duration_ms = 24  # 3.07 s graceful propulsion rhythm

    # Faint ambient deep-sea plankton specks drifting softly
    plankton = [
        (rng.uniform(0.0, COLS), rng.uniform(0.4, ROWS - 1.4), rng.uniform(0.0, TAU), rng.choice((1, 2)), rng.uniform(2.2, 5.2))
        for _ in range(22)
    ]

    def _draw_jelly(
        buf: list[list[float]],
        t: float,
        phase_off: float,
        y_center: float,
        scale: float,
        x_base: float,
        main: bool,
    ) -> None:
        # 3 graceful propulsion pulses per full loop
        pulse_phase = (3.0 * t + phase_off) % 1.0
        if pulse_phase < 0.30:
            contr = math.sin(pulse_phase / 0.30 * math.pi * 0.5)
        else:
            contr = math.cos((pulse_phase - 0.30) / 0.70 * math.pi * 0.5) ** 1.45

        surge = 0.85 * math.sin(TAU * (3.0 * t + phase_off) - 0.8)
        hx = (x_base + COLS * t + surge * scale) % COLS
        hy = y_center + (0.68 * scale) * math.sin(TAU * (t + phase_off))

        rx = (2.85 + 0.92 * contr) * scale
        ry = (3.45 - 1.08 * contr) * scale
        lum_scale = 1.0 if main else 0.48

        # Undulating trailing tentacles with traveling bioluminescent pulses
        n_tent = 5 if main else 3
        t_len = 14.2 * scale if main else 7.2 * scale
        for ti in range(n_tent):
            u_idx = (ti / max(1, n_tent - 1)) * 2.0 - 1.0
            anchor_y = hy + u_idx * (ry * 0.78)
            anchor_x = hx - rx * 0.35
            steps = int(t_len * 2.5)
            freq_mul = 1.0 + 0.11 * ti
            for s in range(steps + 1):
                u = s / steps
                wave = (
                    (0.55 + 1.38 * u)
                    * scale
                    * math.sin(TAU * (3.0 * t + phase_off - u * 1.25 * freq_mul) + ti * 0.75)
                )
                tx = anchor_x - u * t_len
                ty = anchor_y + wave * 0.78 + u_idx * u * 0.92 * scale
                base_v = (1.0 - 0.76 * (u ** 0.85)) * (9.2 if ti in (0, 2, 4) else 6.8)
                spark = 0.5 + 0.5 * math.sin(TAU * (3.0 * t - u * 2.0) + ti * 1.1)
                if main and u > 0.18:
                    base_v += (spark ** 4.0) * 8.5 * (1.0 - 0.45 * u)
                _splat_bilinear(buf, tx, ty, base_v * lum_scale, mode="max", wrap_x=True)

        # Soft bioluminescent outer halo + translucent Fresnel-shaded bell dome
        y0 = max(0, int(math.floor(hy - ry - 2.0)))
        y1 = min(ROWS - 1, int(math.ceil(hy + ry + 2.0)))
        x0 = int(math.floor(hx - rx * 0.65 - 1.8))
        x1 = int(math.ceil(hx + rx + 2.0))
        for iy in range(y0, y1 + 1):
            ny = (iy - hy) / max(0.5, ry)
            for ix in range(x0, x1 + 1):
                nx = (ix - hx) / max(0.5, rx)
                if nx < -0.58:
                    continue
                ell = (nx * nx) * (1.0 + 0.18 * (ny * ny)) + ny * ny
                d_ell = math.sqrt(max(0.0, ell))

                if d_ell <= 1.48 and nx >= -0.35:
                    # Ambient deep-sea bioluminescent glow halo around the dome
                    halo = 4.6 * math.exp(-((max(0.0, d_ell - 0.95) / 0.34) ** 2))
                    _set_max_f(buf, ix, iy, halo * lum_scale, wrap_x=True)

                if d_ell <= 1.08 and nx >= -0.40:
                    # Soft anti-aliased edge
                    edge_cov = _smoothstep(1.10, 0.86, d_ell) * _smoothstep(-0.42, -0.22, nx)
                    # Bright Fresnel rim + glowing trailing skirt edge
                    fresnel = math.exp(-(((d_ell - 0.84) / 0.22) ** 2))
                    skirt = math.exp(-(((nx + 0.28) / 0.18) ** 2))
                    # Translucent internal rib striations
                    rib = 0.5 + 0.5 * math.cos(ny * math.pi * 4.0)
                    body = 4.8 + 3.2 * rib + 2.8 * (1.0 - d_ell)
                    # Inner pulsing nucleus glow inside dome
                    core = 5.4 * math.exp(-(((nx - 0.18) / 0.42) ** 2 + (ny / 0.45) ** 2)) * (0.75 + 0.25 * contr)
                    val = max(body + core * 0.45, 13.8 * fresnel + 1.8 * contr, 12.6 * skirt)
                    _set_max_f(buf, ix, iy, val * edge_cov * lum_scale, wrap_x=True)

        # Expanding soft propulsion vortex ring left behind the bell skirt
        if main and pulse_phase > 0.14:
            ring_u = (pulse_phase - 0.14) / 0.86
            ring_x = hx - rx * 0.5 - ring_u * 4.8
            ring_ry = ry * (0.70 + ring_u * 0.56)
            ring_fade = math.sin(math.pi * ring_u) * (1.0 - ring_u * 0.55)
            for k in range(18):
                ang = -math.pi * 0.46 + (k / 17.0) * math.pi * 0.92
                px = ring_x - math.cos(ang) * 0.72
                py = hy + math.sin(ang) * ring_ry
                arch = math.cos(ang * 0.9)
                _splat_bilinear(buf, px, py, 6.2 * ring_fade * arch, mode="max", wrap_x=True)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_float()

        # Soft drifting deep-sea plankton
        for px0, py0, ph, freq, amp in plankton:
            px = px0 + 0.75 * math.sin(TAU * t + ph)
            py = py0 + 0.42 * math.cos(TAU * t + ph)
            tw = (0.5 + 0.5 * math.sin(TAU * (freq * t) + ph)) ** 1.6
            if tw > 0.15:
                _splat_bilinear(buf, px, py, amp * tw, mode="max", wrap_x=True)

        # Background companion jellyfish (depth-layered)
        _draw_jelly(buf, t, phase_off=0.5, y_center=3.0, scale=0.56, x_base=30.0, main=False)
        # Foreground hero bioluminescent jellyfish
        _draw_jelly(buf, t, phase_off=0.0, y_center=5.2, scale=1.0, x_base=11.0, main=True)

        grids.append(_quantize(buf))

    return ("jellyfish.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 5. Candle Flame
# ---------------------------------------------------------------------------
def make_candle_flame() -> tuple[str, list[list[list[int]]], int]:
    """Cozy flickering candle flame with volumetric warm halo, SDF core, and embers."""
    rng = random.Random(305)
    n_frames = 128
    cx = 21.5

    embers = [
        (rng.uniform(0.0, 1.0), rng.choice((2, 3)), rng.uniform(-6.0, 6.0), rng.uniform(0.0, TAU), rng.uniform(10.5, 15.0))
        for _ in range(12)
    ]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_float()

        breeze = (
            1.15 * math.sin(TAU * (2.0 * t))
            + 0.62 * math.sin(TAU * (5.0 * t) + 1.1)
            + 0.28 * math.sin(TAU * (9.0 * t) + 2.7)
        )
        height_pulse = 0.45 * math.sin(TAU * (3.0 * t) + 0.5) + 0.25 * math.sin(TAU * (7.0 * t) + 1.9)
        halo_pulse = 1.0 + 0.10 * math.sin(TAU * (3.0 * t) + 0.3) + 0.06 * math.sin(TAU * (8.0 * t) + 2.1)

        flame_cy = 5.0 - height_pulse * 0.25
        flame_cx = cx + breeze * 0.45

        # Wide smooth volumetric radial halo across the 44x11 matrix
        for y in range(ROWS):
            dy = (y - flame_cy) * 1.18
            for x in range(COLS):
                dx = (x - flame_cx) * 0.41
                d = math.hypot(dx, dy)
                flick = 0.35 * math.sin(TAU * (5.0 * t) + x * 0.38 + y * 0.55)
                # Keep far outer corners pure 0 for crisp dark vignette
                fall = math.exp(-((d / (3.85 * halo_pulse)) ** 1.75))
                if fall > 0.06:
                    glow = max(0.0, (fall * 8.4 - 0.35) + flick * fall)
                    _set_max_f(buf, x, y, glow)

        # Continuous SDF teardrop flame with incandescent inner core
        y_base = 8.15
        y_top = 1.05 - height_pulse * 0.62
        flame_h = y_base - y_top
        for y in range(0, 9):
            u = (y_base - y) / max(0.5, flame_h)
            if u < -0.08 or u > 1.08:
                continue
            uc = _clamp01(u)
            half_w = 2.72 * math.sin(math.pi * (uc ** 0.60)) * (1.0 - 0.26 * uc)
            center_x = cx + breeze * (uc ** 1.48) * 1.50
            x_min = max(0, int(math.floor(center_x - half_w - 2.2)))
            x_max = min(COLS - 1, int(math.ceil(center_x + half_w + 2.2)))
            for x in range(x_min, x_max + 1):
                dx = abs(x - center_x)
                norm_d = dx / max(0.28, half_w)
                # Soft fiery outer envelope
                outer = math.exp(-((norm_d / 1.02) ** 2.4))
                # Vertical tip fade so sharp apex tapers softly
                tip_env = _smoothstep(1.06, 0.72, u) * _smoothstep(-0.06, 0.14, u)
                # Blazing inner incandescent core slightly above wick
                core_u = (u - 0.36) / 0.40
                core = math.exp(-((norm_d / 0.56) ** 2.2) - core_u * core_u * 0.75)
                val = (10.6 * outer + 5.2 * core) * tip_env
                _set_max_f(buf, x, y, val)

        # Melted wax candle pool & subsurface scattering glow (y = 9..10)
        for x in range(11, 33):
            dist_c = abs(x - cx)
            if dist_c <= 10.2:
                scatter = math.exp(-((dist_c / 4.8) ** 1.65))
                _set_max_f(buf, x, 9, 1.4 + 11.2 * scatter)
                _set_max_f(buf, x, 10, 0.9 + 8.6 * scatter)

        # Moving liquid wax drip sheen on candle shoulders
        drip_l = 0.5 + 0.5 * math.sin(TAU * (2.0 * t))
        drip_r = 0.5 + 0.5 * math.sin(TAU * (2.0 * t) + math.pi)
        _set_max_f(buf, 15, 10, 2.2 + 5.2 * drip_l)
        _set_max_f(buf, 28, 10, 2.2 + 5.2 * drip_r)

        # Dark wick notch with tiny glowing orange ember tip
        _set_raw_f(buf, 21, 8, 2.2 if breeze >= 0 else 13.5)
        _set_raw_f(buf, 22, 8, 13.5 if breeze >= 0 else 2.2)

        # Rising drifting glowing embers with soft heat trails
        for t0, cycles, drift, wob_ph, bright in embers:
            u = (t * cycles + t0) % 1.0
            ey = 3.1 - u * 4.0
            ex = cx + breeze * 0.95 + drift * (u ** 1.1) + 0.85 * math.sin(TAU * (u * 2.0) + wob_ph)
            if -0.4 <= ey <= 8.2:
                fade = _smoothstep(0.0, 0.14, u) * ((1.0 - u) ** 1.25)
                _splat_gauss(buf, ex, ey, bright * fade, 0.52, mode="add", cutoff_sigmas=2.4)

        grids.append(_quantize(buf))

    return ("candle_flame.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 6. Sand Hourglass
# ---------------------------------------------------------------------------
def make_sand_hourglass() -> tuple[str, list[list[list[int]]], int]:
    """Tilted glass hourglass draining fine sand steadily, then flipping 180 deg."""
    rng = random.Random(306)
    n_frames = 128
    duration_ms = 28  # 3.58 s graceful drain + flip cycle
    cx, cy = 21.5, 5.0

    grains = [
        (rng.uniform(0.0, 1.0), rng.uniform(-0.34, 0.34), rng.choice((6, 7, 8, 9)), rng.uniform(11.0, 15.0))
        for _ in range(18)
    ]

    drain_end = 0.78
    tilt_rad = 0.14

    def _glass_half_width(lx: float) -> float:
        ax = abs(lx)
        if ax > 15.8:
            return 0.0
        neck = 0.95
        bulb = 3.75 * math.sin(min(1.0, ax / 14.5) * math.pi * 0.65)
        return neck + bulb * (1.0 - 0.14 * max(0.0, (ax - 12.0) / 3.8) ** 2)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_float()

        if t < drain_end:
            prog = t / drain_end
            rot_ang = tilt_rad
            x_scale, y_scale = 1.0, 1.0
            is_draining = True
        else:
            prog = 1.0
            flip_u = (t - drain_end) / (1.0 - drain_end)
            ease = 0.5 - 0.5 * math.cos(math.pi * flip_u)
            rot_ang = tilt_rad + math.pi * ease
            shrink = 0.44 + 0.56 * abs(math.cos(math.pi * ease))
            x_scale = shrink
            y_scale = 0.72 + 0.28 * abs(math.cos(math.pi * ease))
            is_draining = False

        ca = math.cos(rot_ang)
        sa = math.sin(rot_ang)

        def to_world(lx: float, ly: float) -> tuple[float, float]:
            sx = lx * x_scale
            sy = ly * y_scale
            return cx + sx * ca - sy * sa, cy + sx * sa + sy * ca

        left_fill = 1.0 - prog
        right_fill = prog

        # Left chamber sand (draining toward neck lx -> 0)
        if left_fill > 0.02:
            lx_start = -15.2
            lx_end = -15.2 + 13.8 * (left_fill ** 0.85)
            n_s = int((lx_end - lx_start) * 2.5) + 1
            for s in range(n_s):
                lx = lx_start + (s / max(1, n_s - 1)) * (lx_end - lx_start)
                hw = _glass_half_width(lx) - 0.45
                if hw <= 0.1:
                    continue
                for ly_i in range(-7, 8):
                    ly = (ly_i / 7.0) * hw
                    slope = (lx - lx_end) * 0.42
                    wx, wy = to_world(lx, ly)
                    if ly >= -hw * 0.88 + slope * 0.22:
                        dist_front = abs(lx - lx_end)
                        # Shaded sand strata + world-gravity shading + glowing crest
                        strata = 0.5 + 0.5 * math.sin((wx - cx) * 1.15 + (wy - cy) * 0.82)
                        depth_sh = 1.0 - 0.38 * _clamp01((wy - (cy - hw)) / max(0.5, 2.0 * hw))
                        crest = math.exp(-((dist_front / 1.15) ** 2))
                        val = (4.5 + 4.8 * strata) * depth_sh + 6.8 * crest
                        _splat_bilinear(buf, wx, wy, val, mode="max")

        # Right chamber sand (accumulating inward from far cap)
        if right_fill > 0.02:
            lx_end = 15.2
            lx_start = 15.2 - 13.8 * (right_fill ** 0.85)
            n_s = int((lx_end - lx_start) * 2.5) + 1
            for s in range(n_s):
                lx = lx_start + (s / max(1, n_s - 1)) * (lx_end - lx_start)
                hw = _glass_half_width(lx) - 0.45
                if hw <= 0.1:
                    continue
                for ly_i in range(-7, 8):
                    ly = (ly_i / 7.0) * hw
                    wx, wy = to_world(lx, ly)
                    dist_front = abs(lx - lx_start)
                    strata = 0.5 + 0.5 * math.sin((wx - cx) * 1.15 + (wy - cy) * 0.82)
                    depth_sh = 1.0 - 0.38 * _clamp01((wy - (cy - hw)) / max(0.5, 2.0 * hw))
                    shimmer = 0.5 + 0.5 * math.sin(TAU * (4.0 * t) + ly * 2.4 + lx * 0.65)
                    crest = math.exp(-((dist_front / 1.25) ** 2))
                    fresh_glint = math.exp(-((dist_front / 2.6) ** 2)) * (shimmer ** 2.2) * (1.0 - _smoothstep(drain_end, drain_end + 0.04, t))
                    val = (4.5 + 4.8 * strata) * depth_sh + 6.8 * crest + 3.8 * fresh_glint
                    _splat_bilinear(buf, wx, wy, val, mode="max")

        # Continuous sand filament + glowing falling grains across the neck
        if is_draining:
            stream_fade = _smoothstep(0.0, 0.03, t) * _smoothstep(drain_end, drain_end - 0.03, t)
            stream_start = -15.2 + 13.8 * (left_fill ** 0.85)
            stream_end = 15.2 - 13.8 * (right_fill ** 0.85)
            if stream_end > stream_start + 0.4 and stream_fade > 0.02:
                x0, y0 = to_world(stream_start, 0.0)
                x1, y1 = to_world(stream_end, 0.0)
                _draw_aa_line(buf, x0, y0, x1, y1, 6.2 * stream_fade, sigma=0.45, mode="max")
                for t0, ly_off, cycles, bright in grains:
                    u = (t * cycles + t0) % 1.0
                    lx = stream_start + (stream_end - stream_start) * u
                    ly = ly_off * (0.32 + 0.68 * abs(lx) / 14.0)
                    wx, wy = to_world(lx, ly)
                    _splat_bilinear(buf, wx, wy, bright * stream_fade, mode="max")
                # Subtle glowing splash puff right where grains hit receiving pile
                _splat_gauss(buf, x1, y1, 8.5 * stream_fade, 0.72, mode="max", cutoff_sigmas=2.4)

        # Frosted glass refraction shell & world-space specular rim highlight
        for s in range(-80, 81):
            lx = s * 0.2
            hw = _glass_half_width(lx)
            if hw <= 0.0:
                continue
            for sign in (-1.0, 1.0):
                wx, wy = to_world(lx, sign * hw)
                top_fac = _smoothstep(cy + 2.2, cy - 2.2, wy)
                spec = 0.5 + 0.5 * math.sin(TAU * t + (wx - cx) * 0.21)
                neck_glow = 2.2 * math.exp(-((lx / 1.8) ** 2))
                rim = 5.4 + 3.0 * top_fac + (3.2 + 1.6 * top_fac) * (spec ** 2.2) + neck_glow * top_fac
                _splat_bilinear(buf, wx, wy, rim, mode="max")
                # Soft frosted outer aura
                ax, ay = to_world(lx, sign * (hw + 0.92))
                _splat_bilinear(buf, ax, ay, 1.8 + 1.0 * top_fac, mode="max")

        # Cylindrical metallic end-caps
        for cap_lx in (-15.8, 15.8):
            hw = _glass_half_width(15.5) + 0.4
            for k in range(-14, 15):
                u = k / 14.0
                ly = u * hw
                wx, wy = to_world(cap_lx, ly)
                cyl = 6.2 + 8.6 * (math.cos(u * math.pi * 0.5) ** 1.4)
                _splat_bilinear(buf, wx, wy, cyl, mode="max")

        grids.append(_quantize(buf))

    return ("sand_hourglass.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 7. Bubble Stream
# ---------------------------------------------------------------------------
def make_bubble_stream() -> tuple[str, list[list[list[int]]], int]:
    """Translucent soap bubbles with thin-film SDF rims, glints, and soft wakes."""
    rng = random.Random(307)
    n_frames = 128

    base_xs = [4.0, 9.0, 14.5, 20.0, 25.5, 31.0, 36.5, 40.5, 11.8, 22.8, 33.8]
    bubbles = []
    for i, bx in enumerate(base_xs):
        t0 = (i / len(base_xs) + rng.uniform(-0.04, 0.04)) % 1.0
        cycles = rng.choice((1, 1, 2))
        wob_amp = rng.uniform(0.9, 2.0)
        wob_freq = rng.choice((2, 3))
        wob_ph = rng.uniform(0.0, TAU)
        r_min = rng.uniform(0.95, 1.25)
        r_max = rng.uniform(2.25, 3.15)
        bubbles.append((bx, t0, cycles, wob_amp, wob_freq, wob_ph, r_min, r_max))

    micro = [
        (rng.uniform(1.0, COLS - 2.0), rng.uniform(0.0, 1.0), rng.choice((2, 3)), rng.uniform(0.0, TAU), rng.uniform(5.0, 10.0))
        for _ in range(22)
    ]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_float()

        # Subtle rising underwater caustic shimmer + dark deep background
        for y in range(ROWS):
            yn = y / (ROWS - 1)
            for x in range(COLS):
                caustic = (
                    math.sin(TAU * (2.0 * t) + x * 0.28 + yn * 2.2)
                    * math.sin(TAU * t - x * 0.19 + yn * 1.6)
                )
                if caustic > 0.35:
                    buf[y][x] = (caustic - 0.35) * 2.1

        # Gently simmering foam bed along bottom rows
        for x in range(COLS):
            v = 0.5 + 0.5 * (
                0.65 * math.sin(TAU * (3.0 * t) + x * 0.65)
                + 0.35 * math.sin(TAU * (5.0 * t) - x * 1.1)
            )
            _set_max_f(buf, x, ROWS - 1, 1.5 + 6.8 * (v ** 1.3))
            _set_max_f(buf, x, ROWS - 2, 0.8 + 2.8 * (v ** 2.2))

        # Fast-rising sub-pixel micro-bubbles with faint upward trails
        for mx0, t0, cycles, ph, bright in micro:
            u = (t * cycles + t0) % 1.0
            my = (ROWS + 1.0) - u * (ROWS + 3.0)
            mx = mx0 + 0.65 * math.sin(TAU * (u * 2.0) + ph)
            fade = 0.6 + 0.4 * u
            _splat_bilinear(buf, mx, my, bright * fade, mode="max")
            _splat_bilinear(buf, mx, my + 0.9, bright * fade * 0.32, mode="max")

        # Hero translucent soap bubbles via continuous thin-film SDF
        for bx, t0, cycles, wob_amp, wob_freq, wob_ph, r_min, r_max in bubbles:
            u = (t * cycles + t0) % 1.0
            y_prog = 0.72 * u + 0.28 * (u ** 1.35)
            cy = (ROWS + 2.6) - y_prog * (ROWS + 6.2)
            cx = bx + wob_amp * math.sin(TAU * (wob_freq * u) + wob_ph)
            r = r_min + (r_max - r_min) * (u ** 0.75)
            sq = 1.0 + 0.12 * math.sin(TAU * (wob_freq * 2.0 * u) + wob_ph)
            rx = r * sq
            ry = r / sq

            # Soft wake bubble dimple trailing below
            _splat_gauss(buf, cx, cy + ry + 0.75, 2.4, 0.7, mode="max", cutoff_sigmas=2.0)

            y0 = max(0, int(math.floor(cy - ry - 1.5)))
            y1 = min(ROWS - 1, int(math.ceil(cy + ry + 1.5)))
            x0 = max(0, int(math.floor(cx - rx - 1.5)))
            x1 = min(COLS - 1, int(math.ceil(cx + rx + 1.5)))
            for y in range(y0, y1 + 1):
                ny = (y - cy) / max(0.4, ry)
                for x in range(x0, x1 + 1):
                    nx = (x - cx) / max(0.4, rx)
                    d = math.hypot(nx, ny)
                    if d > 1.48:
                        continue
                    ang = math.atan2(ny, nx)
                    # Thin-film Gaussian ring peaking right at d == 1.0
                    ring = math.exp(-(((d - 0.96) / 0.24) ** 2))
                    # Top-left specular highlight arc (-2.35 rad)
                    d_glint = math.atan2(math.sin(ang + 2.35), math.cos(ang + 2.35))
                    glint = math.exp(-((d_glint / 0.72) ** 2))
                    # Subtle bottom-right reflected caustic arc (+0.78 rad)
                    d_under = math.atan2(math.sin(ang - 0.78), math.cos(ang - 0.78))
                    under = math.exp(-((d_under / 0.95) ** 2))
                    # Delicate iridescent interior sheen
                    interior = (0.9 + 1.4 * (0.5 + 0.5 * math.sin(ang * 2.0 + TAU * t))) * _smoothstep(1.0, 0.35, d)
                    val = ring * (6.2 + 8.6 * glint + 2.4 * under) + interior * 0.85
                    _set_max_f(buf, x, y, val)

            # Inner glassy specular highlight bead on larger bubbles
            if r >= 1.85:
                gx = cx - rx * 0.42
                gy = cy - ry * 0.42
                _splat_gauss(buf, gx, gy, 15.0, 0.48, mode="max", cutoff_sigmas=2.5)

        grids.append(_quantize(buf))

    return ("bubble_stream.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 8. Newton's Cradle
# ---------------------------------------------------------------------------
def make_newton_cradle() -> tuple[str, list[list[list[int]]], int]:
    """Five ray-shaded chrome pendulums with elastic shockwaves and smooth motion trails."""
    n_frames = 128

    n_balls = 5
    spacing = 4.0
    pivot_y = 0.0
    length = 7.45
    r_ball = 1.68
    max_angle = 0.95

    pivots_x = [21.5 + (i - 2) * spacing for i in range(n_balls)]

    def _angles_at(tp: float) -> tuple[list[float], float, float]:
        angles = [0.0] * n_balls
        imp_l = 9.0
        imp_r = 9.0
        if tp < 0.25:
            angles[0] = -max_angle * math.cos(TAU * tp)
        elif tp < 0.75:
            angles[4] = max_angle * math.sin(TAU * (tp - 0.25))
            imp_l = tp - 0.25
        else:
            angles[0] = -max_angle * math.sin(TAU * (tp - 0.75))
            imp_r = tp - 0.75
        for impact_age, direction in ((imp_l, 1.0), (imp_r, -1.0)):
            if 0.0 <= impact_age < 0.08:
                u = impact_age / 0.08
                amp = 0.048 * (1.0 - u)
                for idx in (1, 2, 3):
                    phase = (idx - 1) if direction > 0 else (3 - idx)
                    angles[idx] += direction * amp * math.sin((u * 1.4 - phase * 0.2) * math.pi)
        return angles, imp_l, imp_r

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_float()

        angles, impact_age_l, impact_age_r = _angles_at(t)

        # Metallic overhead crossbar (y = 0) with gliding dual specular glints
        sheen_a = 10.0 + ((t * 4.0) % 1.0) * 23.0
        sheen_b = 33.0 - ((t * 3.0) % 1.0) * 23.0
        for x in range(10, 34):
            edge_fade = math.sin(math.pi * (x - 9.5) / 24.0)
            base = 2.8 + 5.6 * (edge_fade ** 0.65)
            glint = 7.8 * max(
                math.exp(-(((x - sheen_a) / 1.35) ** 2)),
                math.exp(-(((x - sheen_b) / 1.35) ** 2)),
            )
            _set_max_f(buf, x, 0, base + glint)
        for px in pivots_x:
            _splat_bilinear(buf, px, 0.0, 14.5, mode="max")

        # Expanding smooth Gaussian impact shockwave rings at collision contacts
        for impact_age, contact_x in ((impact_age_l, 15.5), (impact_age_r, 27.5)):
            if 0.0 <= impact_age < 0.16:
                u = impact_age / 0.16
                cy_hit = pivot_y + length
                ring_r = 0.6 + u * 6.8
                ring_amp = 13.5 * ((1.0 - u) ** 1.35)
                for y in range(ROWS):
                    for x in range(COLS):
                        d = math.hypot(x - contact_x, y - cy_hit)
                        wave = math.exp(-(((d - ring_r) / 0.85) ** 2))
                        if wave > 0.03:
                            _set_max_f(buf, x, y, ring_amp * wave)
                # Pinpoint contact flash right at moment of hit
                flash = math.exp(-((u / 0.24) ** 2))
                if flash > 0.02:
                    _splat_gauss(buf, contact_x, cy_hit, 15.0 * flash, 1.05, mode="max", cutoff_sigmas=2.8)

        # Anti-aliased taut metallic suspension strings
        bob_pos: list[tuple[float, float]] = []
        for i, px in enumerate(pivots_x):
            ang = angles[i]
            bx = px + length * math.sin(ang)
            by = pivot_y + length * math.cos(ang)
            bob_pos.append((bx, by))
            wire_v = 4.6 if abs(ang) > 0.06 else 3.2
            _draw_aa_line(buf, px, pivot_y + 0.3, bx, by, wire_v, sigma=0.38, mode="max")

        # Smooth motion-blur ghost arc behind active swinging outer bobs
        for i in (0, 4):
            if abs(angles[i]) > 0.06:
                for k in range(1, 7):
                    tp = (t - k * 0.0085) % 1.0
                    a_tr_list, _, _ = _angles_at(tp)
                    a_tr = a_tr_list[i]
                    if abs(a_tr) <= 0.03:
                        continue
                    tx = pivots_x[i] + length * math.sin(a_tr)
                    ty = pivot_y + length * math.cos(a_tr)
                    decay = math.exp(-k * 0.38)
                    _splat_gauss(buf, tx, ty, 8.2 * decay, 0.92, mode="max", cutoff_sigmas=2.2)

        # Ray-shaded 3D chrome spheres (Lambert + tight specular + Fresnel rim)
        for i, (bx, by) in enumerate(bob_pos):
            is_active = abs(angles[i]) > 0.06
            imp_boost = 0.0
            if 0.0 <= impact_age_l < 0.06:
                imp_boost = max(imp_boost, (1.0 - impact_age_l / 0.06) * 4.5)
            if 0.0 <= impact_age_r < 0.06:
                imp_boost = max(imp_boost, (1.0 - impact_age_r / 0.06) * 4.5)

            x0 = max(0, int(math.floor(bx - r_ball - 1.2)))
            x1 = min(COLS - 1, int(math.ceil(bx + r_ball + 1.2)))
            y0 = max(0, int(math.floor(by - r_ball - 1.2)))
            y1 = min(ROWS - 1, int(math.ceil(by + r_ball + 1.2)))
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    dx = x - bx
                    dy = y - by
                    d = math.hypot(dx, dy)
                    if d > r_ball + 0.85:
                        continue
                    # Soft anti-aliased sphere coverage
                    cov = _smoothstep(r_ball + 0.55, r_ball - 0.30, d)
                    nx = dx / max(0.01, r_ball)
                    ny = dy / max(0.01, r_ball)
                    nz = math.sqrt(max(0.0, 1.0 - min(1.0, nx * nx + ny * ny)))
                    # Upper-left key light direction
                    diff = max(0.0, -0.46 * nx - 0.52 * ny + 0.72 * nz)
                    spec = max(0.0, -0.48 * nx - 0.55 * ny + 0.68 * nz) ** 6.0
                    rim = (1.0 - nz) ** 2.6 * 0.45
                    val = (2.6 + (8.6 if is_active else 7.0) * diff + 7.2 * spec + 3.2 * rim + imp_boost * nz) * cov
                    # Faint metallic halo around swinging balls
                    if is_active and d > r_ball - 0.1:
                        val = max(val, 3.0 * math.exp(-(((d - r_ball) / 0.55) ** 2)))
                    _set_max_f(buf, x, y, val)

        grids.append(_quantize(buf))

    return ("newton_cradle.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 9. Ripple Interference
# ---------------------------------------------------------------------------
def make_ripple_interference() -> tuple[str, list[list[list[int]]], int]:
    """Two orbiting wave sources producing silky continuous Moire interference."""
    n_frames = 128
    cx, cy = (COLS - 1) * 0.5, (ROWS - 1) * 0.5
    k_wave = 1.48
    cycles = 6.0

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_float()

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

                # Continuous smooth mapping keeping deep destructive nodes pure 0
                norm = _clamp01((amp + 0.58) / 1.42)
                val = (norm ** 1.38) * 14.2
                buf[y][x] = val

        # Bright pulsing Gaussian emission cores at the two orbiting sources
        pulse = 0.85 + 0.15 * math.sin(TAU * 4.0 * t)
        for sx, sy in ((s1x, s1y), (s2x, s2y)):
            _splat_gauss(buf, sx, sy, 15.0 * pulse, 1.05, mode="max", cutoff_sigmas=2.8)

        grids.append(_quantize(buf))

    return ("ripple_interference.gif", grids, DURATION_MS)


# ---------------------------------------------------------------------------
# 10. Tornado
# ---------------------------------------------------------------------------
def make_tornado() -> tuple[str, list[list[list[int]]], int]:
    """Spinning 3D volumetric funnel vortex with storm clouds, lightning, and debris."""
    rng = random.Random(310)
    n_frames = 128
    duration_ms = 22  # 2.82 s weighted swaying vortex motion

    debris = [
        (rng.uniform(2.0, 9.6), rng.uniform(0.0, TAU), rng.choice((4, 5, 6)), rng.uniform(1.12, 1.88), rng.uniform(0.0, TAU))
        for _ in range(20)
    ]

    dust = [
        (rng.uniform(-1.0, 1.0), rng.uniform(0.0, 1.0), rng.choice((3, 4)), rng.uniform(0.8, 1.6))
        for _ in range(20)
    ]

    def _spine_x(y: float, t: float) -> float:
        base_sway = 21.5 + 8.8 * math.sin(TAU * t)
        yn = 1.0 - y / (ROWS - 1)
        lag_sway = 3.2 * math.sin(TAU * t - 0.9 * yn)
        wobble = 0.85 * math.sin(TAU * (3.0 * t) - yn * 4.2)
        return base_sway + (lag_sway - 3.2 * math.sin(TAU * t)) * yn + wobble

    def _funnel_r(y: float) -> float:
        yn = max(0.0, 1.0 - y / (ROWS - 1))
        return 1.35 + 7.2 * (yn ** 1.65)

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_float()

        top_cx = _spine_x(0.0, t)

        # Volumetric swirling storm cloud deck along top rows (y = 0..2.2)
        for y in range(3):
            for x in range(COLS):
                dx = abs(x - top_cx)
                width = 16.5 - y * 3.8
                if dx < width:
                    env = math.exp(-((dx / (width * 0.58)) ** 2))
                    churn = 0.5 + 0.5 * math.sin(TAU * (3.0 * t) + x * 0.42 + y * 1.45)
                    v_fade = 1.0 - y * 0.34
                    _set_max_f(buf, x, y, env * v_fade * (4.2 + 5.8 * churn))

        # Smooth sheet-lightning glow pulsing deep inside the storm deck
        for flash_t, off_x in ((0.28, 3.2), (0.74, -3.6)):
            dt = _circ_dist(t, flash_t)
            if dt < 0.055:
                flash = math.exp(-((dt / 0.020) ** 2))
                _splat_gauss(buf, top_cx + off_x, 0.5, 15.0 * flash, 2.3, mode="max", cutoff_sigmas=2.8)

        # Subtle background wind streaks in storm sky
        for y in range(3, ROWS):
            for x in range(COLS):
                streak = math.sin(TAU * (2.0 * t) - x * 0.32 + y * 1.7)
                if streak > 0.72:
                    _set_max_f(buf, x, y, (streak - 0.72) * 5.2)

        # Back-half orbiting debris (dimmer, depth-sorted behind funnel)
        for y_base, ang0, spin_cyc, rad_mult, bob_ph in debris:
            ang = ang0 + TAU * spin_cyc * t
            depth = math.sin(ang)
            if depth <= 0.0:
                yy = _clamp(y_base + 0.55 * math.sin(TAU * 2.0 * t + bob_ph), 1.0, ROWS - 1.0)
                rx = _funnel_r(yy) * rad_mult
                sx = _spine_x(yy, t)
                px = sx + rx * math.cos(ang)
                py = yy + 0.35 * depth
                _splat_bilinear(buf, px, py, 2.8 + 2.4 * (1.0 + depth), mode="max")

        # Back-half helical funnel bands (soft atmospheric depth)
        n_rings = 28
        for ri in range(n_rings):
            y = 1.0 + (ri / (n_rings - 1)) * 9.0
            r = _funnel_r(y)
            sx = _spine_x(y, t)
            twist = TAU * (4.0 * t) - (1.0 - y / 10.0) * 5.8
            steps = max(22, int(math.ceil(r * 6.0)))
            for s in range(steps):
                ang = TAU * s / steps
                depth = math.sin(ang)
                if depth <= 0.0:
                    band = 0.5 + 0.5 * math.sin(ang * 2.0 + twist)
                    px = sx + r * math.cos(ang)
                    py = y + 0.25 * depth
                    val = 1.6 + 4.4 * (band ** 1.4)
                    _splat_bilinear(buf, px, py, val, mode="max")

        # Front-half helical funnel bands with smooth cylindrical Phong shading
        for ri in range(n_rings):
            y = 1.0 + (ri / (n_rings - 1)) * 9.0
            r = _funnel_r(y)
            sx = _spine_x(y, t)
            twist = TAU * (4.0 * t) - (1.0 - y / 10.0) * 5.8
            steps = max(26, int(math.ceil(r * 7.0)))
            for s in range(steps):
                ang = TAU * s / steps
                depth = math.sin(ang)
                if depth > 0.0:
                    band = 0.5 + 0.5 * math.sin(ang * 2.0 + twist)
                    ca = math.cos(ang)
                    px = sx + r * ca
                    py = y + 0.25 * depth
                    # Rim highlight catches silhouette edges + bright helical ridges
                    rim = abs(ca) ** 2.6
                    ridge = band ** 1.65
                    val = 3.2 + 8.8 * ridge + 4.8 * rim * (0.45 + 0.55 * depth)
                    _splat_bilinear(buf, px, py, val, mode="max")

        # Volumetric ground dust plume flaring outward along rows 7.5..10
        base_x = _spine_x(10.0, t)
        for side, t0, cycles, rad in dust:
            u = (t * cycles + t0) % 1.0
            sign = 1.0 if side >= 0 else -1.0
            dx = sign * (0.9 + u * 9.0)
            dy = -u * (1.0 - u) * 3.6
            puff_v = 11.2 * ((1.0 - u) ** 1.15) * _smoothstep(0.0, 0.08, u)
            _splat_gauss(buf, base_x + dx, 9.9 + dy, puff_v, rad * (0.52 + 0.45 * u), mode="max", cutoff_sigmas=2.4)

        # Front-half orbiting debris with short curved sub-pixel motion trails
        for y_base, ang0, spin_cyc, rad_mult, bob_ph in debris:
            for trail in range(4, -1, -1):
                tt = (t - trail * 0.0065) % 1.0
                ang = ang0 + TAU * spin_cyc * tt
                depth = math.sin(ang)
                if depth > 0.0:
                    yy = _clamp(y_base + 0.55 * math.sin(TAU * 2.0 * tt + bob_ph), 1.0, ROWS - 1.0)
                    rx = _funnel_r(yy) * rad_mult
                    sx = _spine_x(yy, tt)
                    px = sx + rx * math.cos(ang)
                    py = yy + 0.35 * depth
                    decay = math.exp(-trail * 0.52)
                    val = (9.5 + 5.5 * depth) * decay
                    _splat_bilinear(buf, px, py, val, mode="max")

        grids.append(_quantize(buf))

    return ("tornado.gif", grids, duration_ms)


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
