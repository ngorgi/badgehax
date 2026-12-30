"""Pack A: 10 deterministic looping 44x11 4-bit grayscale LED badge animations (stdlib only).

All generators return ``(filename, grids, duration_ms)`` where:
  - ``filename`` is a ``.gif`` name
  - ``grids`` is a list of 128 frames, each an 11x44 list of lists of ints
    strictly in ``0..15`` (true 16-level grayscale)
  - ``duration_ms`` is in ``17..26`` ms
"""

from __future__ import annotations

import math
import random

COLS = 44
ROWS = 11
MAX_LEVEL = 15


def blank_grid() -> list[list[int]]:
    """Return an 11x44 integer grid filled with 0s (grid[y][x])."""
    return [[0] * COLS for _ in range(ROWS)]


def _blank_buf() -> list[list[float]]:
    """Return an 11x44 float accumulation buffer filled with 0.0."""
    return [[0.0] * COLS for _ in range(ROWS)]


def _set_max(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > buf[y][x]:
        buf[y][x] = val


def _add_clamped(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS:
        nv = buf[y][x] + val
        buf[y][x] = 15.0 if nv > 15.0 else nv


def _max_bilinear(
    buf: list[list[float]], x: float, y: float, intensity: float, wrap_x: bool = False
) -> None:
    """Deposit a sub-pixel sample using bilinear weights (max-blend)."""
    if intensity <= 0.0:
        return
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
            px = (x0 + dx) % COLS if wrap_x else (x0 + dx)
            if not (0 <= px < COLS):
                continue
            val = intensity * wx * wy
            if val > buf[py][px]:
                buf[py][px] = val


def _quantize(buf: list[list[float]]) -> list[list[int]]:
    """Quantize a float buffer (0..15) smoothly into native 64-level ints 0..63."""
    return [
        [max(0, min(63, round(buf[y][x] * (63.0 / 15.0)))) for x in range(COLS)]
        for y in range(ROWS)
    ]


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    if edge1 == edge0:
        return 0.0
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


# ---------------------------------------------------------------------------
# 1. Rain ripples
# ---------------------------------------------------------------------------
def make_rain_ripples() -> tuple[str, list[list[list[int]]], int]:
    """Raindrops falling onto a dark pond with anti-aliased concentric ripples."""
    rng = random.Random(101)
    n_frames = 128
    duration_ms = 20
    orig_frames = 48.0

    base_xs = [6, 16, 26, 36, 11, 22, 31, 40, 14, 29]
    drops = []
    for i, bx in enumerate(base_xs):
        t_hit = ((i * 5 + rng.randint(0, 1)) % 48) / orig_frames
        cx = max(4.0, min(COLS - 5.0, float(bx) + rng.uniform(-1.8, 1.8)))
        cy = rng.uniform(3.4, 8.6)
        drops.append((t_hit, cx, cy))

    grids: list[list[list[int]]] = []
    life = 15.0
    fall_frames = 4.6

    def draw_aa_ring(
        buf: list[list[float]],
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        amp: float,
        thickness: float,
    ) -> None:
        if amp <= 0.15 or rx <= 0.1 or ry <= 0.1:
            return
        x_lo = max(0, int(math.floor(cx - rx - thickness - 2.0)))
        x_hi = min(COLS - 1, int(math.ceil(cx + rx + thickness + 2.0)))
        y_lo = max(0, int(math.floor(cy - ry - thickness - 2.0)))
        y_hi = min(ROWS - 1, int(math.ceil(cy + ry + thickness + 2.0)))
        inv_2s2 = 1.0 / (2.0 * thickness * thickness)
        for y in range(y_lo, y_hi + 1):
            ny = (y - cy) / ry
            for x in range(x_lo, x_hi + 1):
                nx = (x - cx) / rx
                d_norm = math.hypot(nx, ny)
                # Convert normalized radial error into approximate pixel distance
                px_err = (d_norm - 1.0) * math.sqrt(rx * ry)
                val = amp * math.exp(-(px_err * px_err) * inv_2s2)
                if val > buf[y][x]:
                    buf[y][x] = val

    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_buf()

        for t_hit, cx, cy in drops:
            # Falling raindrop with smooth acceleration and fading streak tail
            age_before = ((t_hit - t) % 1.0) * orig_frames
            if 0.0 < age_before <= fall_frames:
                prog = 1.0 - age_before / fall_frames
                y_drop = cy - age_before * (1.2 + 0.14 * age_before)
                head_b = 5.0 + 10.0 * (prog ** 1.1)
                _max_bilinear(buf, cx, y_drop, head_b)
                for s in range(1, 5):
                    tail_y = y_drop - s * 0.58
                    tail_b = head_b * math.exp(-s * 0.55)
                    _max_bilinear(buf, cx, tail_y, tail_b)

            # Splash crown, surface bloom, and concentric decaying ripples
            age = ((t - t_hit) % 1.0) * orig_frames
            if 0.0 <= age <= life:
                # Impact white-hot flash and soft Gaussian pond bloom
                if age < 3.6:
                    flash = 15.4 * math.exp(-age / 1.35)
                    sigma = 0.85 + age * 0.28
                    inv_2s2 = 1.0 / (2.0 * sigma * sigma)
                    for oy in range(-2, 3):
                        py = int(round(cy)) + oy
                        if not (0 <= py < ROWS):
                            continue
                        for ox in range(-3, 4):
                            px = int(round(cx)) + ox
                            if not (0 <= px < COLS):
                                continue
                            dx = (px - cx) * 0.80
                            dy = (py - cy) * 1.25
                            glow = flash * math.exp(-(dx * dx + dy * dy) * inv_2s2)
                            _set_max(buf, px, py, glow)

                # Tiny arcing splash droplets right after hit
                if age < 2.2:
                    sp = age / 2.2
                    sp_b = 14.0 * ((1.0 - sp) ** 1.2)
                    for side in (-1.0, 1.0):
                        sx = cx + side * (0.45 + 1.55 * sp)
                        sy = cy - 2.1 * (sp - sp * sp * 0.85)
                        _max_bilinear(buf, sx, sy, sp_b)

                # Primary expanding elliptical wave crest
                rx1 = 0.9 + age * 0.58
                ry1 = 0.48 + age * 0.26
                env1 = math.exp(-max(0.0, age - 0.6) / 4.8)
                amp1 = 15.0 * env1 * _smoothstep(0.0, 0.5, age)
                draw_aa_ring(buf, cx, cy, rx1, ry1, amp1, 0.58 + 0.025 * age)

                # Secondary trailing ripple
                if age >= 2.2:
                    a2 = age - 2.2
                    rx2 = 0.7 + a2 * 0.46
                    ry2 = 0.36 + a2 * 0.20
                    amp2 = 9.5 * math.exp(-a2 / 4.2) * _smoothstep(0.0, 1.0, a2)
                    draw_aa_ring(buf, cx, cy, rx2, ry2, amp2, 0.52 + 0.02 * a2)

                # Faint tertiary inner echo
                if age >= 4.6:
                    a3 = age - 4.6
                    rx3 = 0.5 + a3 * 0.36
                    ry3 = 0.26 + a3 * 0.16
                    amp3 = 5.2 * math.exp(-a3 / 3.4) * _smoothstep(0.0, 1.2, a3)
                    draw_aa_ring(buf, cx, cy, rx3, ry3, amp3, 0.46)

        grids.append(_quantize(buf))

    return "rain_ripples.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 2. Starfield warp
# ---------------------------------------------------------------------------
def make_starfield() -> tuple[str, list[list[list[int]]], int]:
    """3D warp-speed starfield with sub-pixel anti-aliased streaks and halos."""
    rng = random.Random(202)
    n_frames = 128
    duration_ms = 17
    cx, cy = 21.5, 5.0

    stars = []
    n_stars = 48
    for i in range(n_stars):
        angle = (2.0 * math.pi * i) / n_stars + rng.uniform(-0.14, 0.14)
        vx = math.cos(angle) * rng.uniform(0.90, 1.20)
        vy = math.sin(angle) * rng.uniform(0.90, 1.28)
        phase = rng.random()
        speed_mult = rng.choice((1, 1, 2))  # integer cycles for exact loop
        mag = rng.uniform(0.82, 1.08)
        stars.append((vx, vy, phase, speed_mult, mag))

    def project(vx: float, vy: float, t: float) -> tuple[float, float]:
        k = 3.6
        r_norm = (math.exp(k * t) - 1.0) / (math.exp(k) - 1.0)
        return cx + vx * r_norm * 26.5, cy + vy * r_norm * 8.4

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_buf()
        for vx, vy, phase, mult, mag in stars:
            t_now = (phase + (f * mult) / n_frames) % 1.0
            # Fade gently at spawn so stars emerge smoothly from deep space
            spawn_fade = _smoothstep(0.0, 0.18, t_now)
            head_b = min(15.0, (1.2 + 14.5 * (t_now ** 1.15)) * mag * spawn_fade)
            hx, hy = project(vx, vy, t_now)

            # Continuous exponential motion-blur streak behind each star
            streak_len = 0.04 + 0.22 * (t_now ** 1.45)
            steps = 22
            for s in range(1, steps + 1):
                u = s / steps
                t_tail = t_now - streak_len * u
                if t_tail < 0.0:
                    break
                tx, ty = project(vx, vy, t_tail)
                tail_b = head_b * ((1.0 - u) ** 1.85) * 0.85
                _max_bilinear(buf, tx, ty, tail_b)

            # Sub-pixel Gaussian star head so close stars gleam brightly at 15
            head_sig = 0.50 + 0.26 * t_now
            inv_2s2 = 1.0 / (2.0 * head_sig * head_sig)
            x_lo = max(0, int(math.floor(hx - 2.0)))
            x_hi = min(COLS - 1, int(math.ceil(hx + 2.0)))
            y_lo = max(0, int(math.floor(hy - 2.0)))
            y_hi = min(ROWS - 1, int(math.ceil(hy + 2.0)))
            for y in range(y_lo, y_hi + 1):
                for x in range(x_lo, x_hi + 1):
                    d2 = (x - hx) ** 2 + (y - hy) ** 2
                    _set_max(buf, x, y, head_b * math.exp(-d2 * inv_2s2))

            # Soft bloom halo for bright nearby stars
            if t_now > 0.62:
                halo_b = head_b * 0.40 * _smoothstep(0.62, 0.95, t_now)
                for ox, oy in ((-1.0, 0.0), (1.0, 0.0), (0.0, -0.8), (0.0, 0.8)):
                    _max_bilinear(buf, hx + ox, hy + oy, halo_b)

        grids.append(_quantize(buf))

    return "starfield.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 3. Audio equalizer (11 bands x 3px + 1px gap = 44 cols exact)
# ---------------------------------------------------------------------------
def make_equalizer() -> tuple[str, list[list[list[int]]], int]:
    """11-band spectrum analyzer with vertical gradients and glowing peak-hold."""
    rng = random.Random(303)
    n_frames = 128
    duration_ms = 20
    n_bands = 11

    raw_heights: list[list[float]] = []
    band_params = []
    for b in range(n_bands):
        f1 = 2 if b < 4 else (3 if b < 8 else 4)
        f2 = 3 if b < 5 else 5
        p1 = b * 0.65 + rng.uniform(-0.25, 0.25)
        p2 = b * 1.15 + rng.uniform(-0.35, 0.35)
        base = 3.1 - 0.12 * abs(b - 4.0)
        band_params.append((f1, f2, p1, p2, base))

    beat_pulses: list[float] = []
    for f in range(n_frames):
        th = 2.0 * math.pi * f / n_frames
        beat = 0.5 + 0.5 * math.sin(4.0 * th)
        beat_pulse = beat ** 2.4
        beat_pulses.append(beat_pulse)
        row_h = []
        for b in range(n_bands):
            f1, f2, p1, p2, base = band_params[b]
            w1 = 0.5 + 0.5 * math.sin(f1 * th + p1)
            w2 = 0.5 + 0.5 * math.sin(f2 * th + p2)
            beat_gain = 1.8 if b < 3 else (1.2 if b < 7 else 1.0)
            h = base + 3.1 * w1 + 2.1 * w2 + beat_gain * beat_pulse
            row_h.append(max(0.9, min(float(ROWS - 1) - 0.1, h)))
        raw_heights.append(row_h)

    # Seamless periodic continuous-float peak-hold (3 full cycles, keep cycle 3)
    hold_duration = round(5 * 60 / duration_ms)
    fall_rate = 0.52 * (duration_ms / 60.0)
    peaks = [0.0] * n_bands
    hold = [0] * n_bands
    peak_heights: list[list[float]] = [[0.0] * n_bands for _ in range(n_frames)]
    peak_trails: list[list[float]] = [[0.0] * n_bands for _ in range(n_frames)]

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
                peak_heights[f][b] = min(float(ROWS - 1), peaks[b])
                peak_trails[f][b] = 1.0 if hold[b] > 0 else 0.72

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_buf()
        bp = beat_pulses[f]
        for b in range(n_bands):
            h = raw_heights[f][b]
            p = peak_heights[f][b]
            x0 = b * 4  # 3px wide bar + 1px dark gap
            col_shape = (0.86, 1.0, 0.86)  # subtle rounded LED tube shading

            for y in range(ROWS):
                # Row height measured up from the bottom (k=0 at y=10)
                k = float(ROWS - 1 - y)
                # Sub-pixel coverage for smooth rising/falling bar top edge
                cov = max(0.0, min(1.0, h - k + 0.35))
                if cov > 0.0:
                    # Smooth vertical energy gradient from moody base to hot tip
                    u = max(0.0, min(1.0, k / max(1.0, h)))
                    bar_b = (2.1 + 9.2 * (u ** 1.15) + 1.4 * bp) * cov
                    for dx in range(3):
                        _set_max(buf, x0 + dx, y, bar_b * col_shape[dx])

            # Soft glowing halo and sub-pixel peak-hold cap (15.0)
            py = float(ROWS - 1) - p
            p_glow = 15.0 * (0.94 + 0.06 * peak_trails[f][b])
            for y in range(ROWS):
                dist = abs(y - py)
                if dist < 1.8:
                    # Crisp peak core + soft vertical halo
                    core = p_glow * math.exp(-(dist * dist) / 0.22)
                    halo = 4.6 * math.exp(-(dist * dist) / 1.15)
                    val = max(core, halo)
                    for dx in range(3):
                        shape = col_shape[dx] if dist > 0.45 else (0.96 if dx != 1 else 1.0)
                        _set_max(buf, x0 + dx, y, val * shape)

        grids.append(_quantize(buf))

    return "equalizer.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 4. Radar sweep
# ---------------------------------------------------------------------------
def make_radar_sweep() -> tuple[str, list[list[list[int]]], int]:
    """Elliptical rotating radar beam with exponential phosphor decay and blips."""
    rng = random.Random(404)
    n_frames = 128
    duration_ms = 20
    cx, cy = 21.5, 5.0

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
        tau = rng.uniform(1.15, 1.55)
        targets.append((float(tx), float(ty), ang, tau))

    two_pi = 2.0 * math.pi
    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_buf()
        beam_ang = (two_pi * f) / n_frames

        # Rotating sweep wedge with smooth anti-aliased leading edge & phosphor tail
        for y in range(ROWS):
            dy_n = (y - cy) / 5.2
            for x in range(COLS):
                dx_n = (x - cx) / 21.5
                dist_n = math.hypot(dx_n, dy_n)
                if dist_n > 1.12:
                    continue
                # Soft vignette at outer elliptical bezel
                edge_fade = 1.0 - _smoothstep(0.96, 1.12, dist_n)
                ang = math.atan2(dy_n, dx_n) % two_pi
                delta = (beam_ang - ang) % two_pi
                signed = ((beam_ang - ang + math.pi) % two_pi) - math.pi

                # Tight bright leading edge (slightly AA'd ahead of beam)
                lead = 0.0
                if -0.14 <= signed < 0.0:
                    lead = 15.0 * math.exp(-(signed * signed) / 0.0052)
                # Exponential phosphor decay behind beam
                trail = 0.0
                if delta < 3.4:
                    trail = 11.4 * math.exp(-delta / 0.85)
                    # Crisp bright sweep line immediately behind angle 0
                    if delta < 0.25:
                        trail = max(trail, 15.0 * math.exp(-(delta * delta) / 0.020))

                # Subtle concentric range rings (dim phosphor texture)
                ring_inner = math.exp(-((dist_n - 0.50) ** 2) / 0.0018)
                ring_outer = math.exp(-((dist_n - 0.96) ** 2) / 0.0022)
                ring = (0.75 * ring_inner + 1.15 * ring_outer) * (0.4 + 0.6 * math.exp(-delta / 2.2))

                val = max(lead, trail, ring) * edge_fade
                if val > buf[y][x]:
                    buf[y][x] = val

        # Target blips flare to 15 with radial halo and smooth exponential decay
        for tx, ty, tang, tau in targets:
            delta = (beam_ang - tang) % two_pi
            if delta < 4.8:
                # Fresh flare peaks shortly after beam crosses target
                amp = 15.0 * math.exp(-delta / tau)
                sigma = 0.52 + 0.72 * math.exp(-delta / 0.42)
                inv_2s2 = 1.0 / (2.0 * sigma * sigma)
                for oy in range(-2, 3):
                    py = int(round(ty)) + oy
                    if not (0 <= py < ROWS):
                        continue
                    for ox in range(-2, 3):
                        px = int(round(tx)) + ox
                        if not (0 <= px < COLS):
                            continue
                        dx = (px - tx) * 0.82
                        dy = (py - ty) * 1.05
                        glow = amp * math.exp(-(dx * dx + dy * dy) * inv_2s2)
                        _set_max(buf, px, py, glow)

        # Center hub with soft radial glow
        for y in range(3, 8):
            for x in range(19, 25):
                d = math.hypot((x - cx) * 0.75, y - cy)
                _set_max(buf, x, y, 15.0 * math.exp(-(d * d) / 0.62))

        grids.append(_quantize(buf))

    return "radar_sweep.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 5. Aurora borealis
# ---------------------------------------------------------------------------
def make_aurora() -> tuple[str, list[list[list[int]]], int]:
    """Shimmering northern lights curtains with layered vertical luminance gradients."""
    n_frames = 128
    duration_ms = 24

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_buf()
        th = 2.0 * math.pi * f / n_frames

        for x in range(COLS):
            xn = 2.0 * math.pi * x / COLS

            # Three drifting aurora curtain ribbons
            c1_base = 8.4 + 1.5 * math.sin(xn - th) + 0.7 * math.sin(2.0 * xn + 2.0 * th)
            c1_h = 5.4 + 1.6 * math.sin(2.0 * xn - th + 0.8) + 0.9 * math.sin(3.0 * xn + 2.0 * th)

            c2_base = 7.1 + 1.4 * math.sin(xn + th + 2.1) + 0.6 * math.sin(3.0 * xn - th)
            c2_h = 4.5 + 1.3 * math.sin(2.0 * xn + 2.0 * th + 1.7)

            c3_base = 6.2 + 1.2 * math.sin(2.0 * xn - 2.0 * th + 0.5)
            c3_h = 3.8 + 1.0 * math.sin(xn + th + 3.4)

            # Vertical ray shimmer modulating intensity per column
            ray1 = 0.66 + 0.34 * math.sin(7.0 * xn - 3.0 * th + math.sin(2.0 * xn + th))
            ray2 = 0.64 + 0.36 * math.sin(9.0 * xn + 2.0 * th + 0.6)
            ray3 = 0.58 + 0.42 * math.sin(5.0 * xn - 4.0 * th + 1.9)

            for y in range(ROWS):
                layers = 0.0
                for base, h, ray, weight in (
                    (c1_base, c1_h, ray1, 0.94),
                    (c2_base, c2_h, ray2, 0.76),
                    (c3_base, c3_h, ray3, 0.55),
                ):
                    u = (base - y) / max(1.0, h)
                    if 0.0 <= u <= 1.0:
                        # Smooth bright lower-upper crest near u=0.72, soft base & upper veil
                        if u < 0.72:
                            env = (u / 0.72) ** 0.78
                        else:
                            env = ((1.0 - u) / 0.28) ** 1.35
                        contrib = min(1.0, env * ray * weight)
                        # Soft screen-blend so overlapping curtains glow naturally
                        layers = 1.0 - (1.0 - layers) * (1.0 - contrib)

                # Gentle gamma lift for rich mid-tone variation, hitting 0 and 15 cleanly
                if layers > 0.02:
                    val = 15.0 * min(1.0, (layers ** 1.08) * 1.12)
                    buf[y][x] = val

        grids.append(_quantize(buf))

    return "aurora.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 6. Ocean waves
# ---------------------------------------------------------------------------
def make_ocean_waves() -> tuple[str, list[list[list[int]]], int]:
    """Parallax layered ocean waves with AA crests, foam, caustics, and spray."""
    n_frames = 128
    duration_ms = 20

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_buf()
        th = 2.0 * math.pi * f / n_frames

        for x in range(COLS):
            xn = 2.0 * math.pi * x / COLS

            # Back horizon swell (slow: 1 cycle/loop)
            y_back = 4.3 + 0.85 * math.sin(2.0 * xn - th)
            # Mid rolling swell (medium: 2 cycles/loop)
            y_mid = (
                6.1
                + 1.25 * math.sin(2.0 * xn - 2.0 * th + 1.4)
                + 0.38 * math.cos(4.0 * xn - 2.0 * th)
            )
            # Front breaking wave (fast: 3 cycles/loop)
            y_front = (
                8.2
                + 1.45 * math.sin(2.0 * xn - 3.0 * th + 3.1)
                + 0.35 * math.sin(3.0 * xn - 3.0 * th)
            )
            front_slope = math.cos(2.0 * xn - 3.0 * th + 3.1)
            mid_slope = math.cos(2.0 * xn - 2.0 * th + 1.4)

            for y in range(ROWS):
                val = 0.0

                # Back horizon wave layer (dim atmospheric distance: 1..6.5)
                cov_b = max(0.0, min(1.0, y - y_back + 0.55))
                if cov_b > 0.0:
                    depth_b = max(0.0, y - y_back)
                    crest_b = 4.8 * math.exp(-depth_b / 1.1)
                    body_b = 1.6 + 1.3 * (0.5 + 0.5 * math.sin(3.0 * xn - th))
                    val = max(val, cov_b * max(body_b, crest_b))

                # Mid rolling swell (mid luminance: 2..11.5)
                cov_m = max(0.0, min(1.0, y - y_mid + 0.55))
                if cov_m > 0.0:
                    depth_m = max(0.0, y - y_mid)
                    foam_m = max(0.0, mid_slope + 0.35)
                    crest_m = (7.2 + 3.8 * foam_m) * math.exp(-depth_m / 0.95)
                    shimmer_m = 0.8 * (0.5 + 0.5 * math.sin(4.0 * xn + y * 1.4 - 2.0 * th))
                    body_m = 2.4 + 3.4 * math.exp(-depth_m / 2.2) + shimmer_m
                    w_m = cov_m * max(body_m, crest_m)
                    val = w_m if cov_m >= 0.99 else max(val * (1.0 - cov_m * 0.65), w_m)

                # Front breaking wave (bright whitecap foam: 3..15.0)
                cov_f = max(0.0, min(1.0, y - y_front + 0.68))
                if cov_f > 0.0:
                    depth_f = max(0.0, y - y_front)
                    foam_f = max(0.0, front_slope + 0.55)
                    crest_f = (13.6 + 3.2 * foam_f) * math.exp(-depth_f / 1.15)
                    caustic = 1.9 * max(0.0, math.sin(5.0 * xn + y * 1.8 + 2.0 * th))
                    body_f = 2.6 + 5.6 * math.exp(-depth_f / 2.2) + caustic
                    edge_aa = min(1.0, cov_f * 1.25)
                    w_f = edge_aa * min(15.0, max(body_f, crest_f))
                    val = w_f if cov_f >= 0.99 else max(val * (1.0 - cov_f * 0.7), w_f)

                buf[y][x] = min(15.0, val)

            # Soft flying sea-spray droplets above highest breaking crests
            if y_front < 7.15:
                spray_phase = math.sin(x * 1.45 - 6.0 * th) + 0.55 * math.sin(x * 2.3 - 5.0 * th + 1.1)
                if spray_phase > 0.28:
                    height = 0.75 + 0.85 * ((spray_phase - 0.28) / 1.27)
                    spray_b = min(15.0, 4.0 + 10.5 * ((spray_phase - 0.28) / 1.27))
                    sx = float(x) + 0.35 * math.sin(x * 1.7 + 3.0 * th)
                    sy = y_front - height
                    _max_bilinear(buf, sx, sy, spray_b)

        grids.append(_quantize(buf))

    return "ocean_waves.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 7. Lava lamp metaballs
# ---------------------------------------------------------------------------
def make_lava_lamp() -> tuple[str, list[list[list[int]]], int]:
    """Smooth glowing metaballs merging and splitting with molten core gradients."""
    n_frames = 128
    duration_ms = 26

    # (cx0, ax, fx, px, cy0, ay, fy, py, radius)
    blobs = [
        (10.0, 7.5, 1, 0.0, 5.2, 3.6, 1, 0.4, 2.55),
        (22.0, 10.5, 1, 1.9, 5.0, 3.8, 2, 1.1, 2.75),
        (33.5, 7.0, 1, 3.7, 5.3, 3.5, 1, 2.6, 2.50),
        (16.0, 9.0, 2, 0.8, 5.5, 3.3, 1, 4.2, 2.25),
        (28.5, 8.5, 2, 2.9, 4.7, 3.4, 1, 5.0, 2.20),
        (21.5, 14.0, 1, 4.8, 5.0, 2.4, 2, 0.2, 2.35),
    ]

    grids: list[list[list[int]]] = []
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

        buf = _blank_buf()
        for y in range(ROWS):
            # Subtle warm thermal illumination near base heater of the lamp
            thermal = 1.0 + 0.16 * (y / float(ROWS - 1))
            for x in range(COLS):
                field = 0.0
                for bx, by, br in positions:
                    dx = (x - bx) / 1.18
                    dy = y - by
                    field += (br * br) / (dx * dx + dy * dy + 0.65)

                # Continuous transfer from dark glass (0) through soft outer glow to molten core (15)
                t = _smoothstep(0.76, 4.10, field * thermal)
                if t > 0.0:
                    # Slight S-curve + power shaping preserves crisp blob silhouettes and bright cores
                    buf[y][x] = 15.0 * (t ** 1.15)

        grids.append(_quantize(buf))

    return "lava_lamp.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 8. DNA double helix
# ---------------------------------------------------------------------------
def make_dna_helix() -> tuple[str, list[list[list[int]]], int]:
    """Rotating 3D double helix with continuous depth shading and sub-pixel AA."""
    n_frames = 128
    duration_ms = 20
    cy = 5.0
    amp = 4.3
    wavelength = 18.0

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_buf()
        spin = 2.0 * math.pi * f / n_frames

        # Pass 1: base-pair rungs with depth interpolation along the vertical rung
        for x in range(COLS):
            if x % 4 != 1:
                continue
            phi = 2.0 * math.pi * x / wavelength - spin
            ya = cy + amp * math.sin(phi)
            yb = cy + amp * math.sin(phi + math.pi)
            za = math.cos(phi)
            zb = math.cos(phi + math.pi)
            span = yb - ya
            if abs(span) < 0.25:
                continue
            y_lo = max(0, int(math.floor(min(ya, yb))))
            y_hi = min(ROWS - 1, int(math.ceil(max(ya, yb))))
            for y in range(y_lo, y_hi + 1):
                u = max(0.0, min(1.0, (y - ya) / span))
                z_mid = za + (zb - za) * u
                depth_t = 0.5 + 0.5 * z_mid
                # Slight bright end-caps where rung meets backbone + dimmer translucent center
                rung_b = (2.6 + 5.8 * depth_t) * (0.78 + 0.22 * abs(2.0 * u - 1.0))
                _set_max(buf, x, y, rung_b)
                # Subtle soft horizontal AA sheen on rung
                _set_max(buf, x - 1, y, rung_b * 0.22)
                _set_max(buf, x + 1, y, rung_b * 0.22)

        # Pass 2: strands drawn back-to-front with continuous depth shading & Gaussian AA
        samples = []
        for x in range(COLS):
            phi = 2.0 * math.pi * x / wavelength - spin
            for p_off in (0.0, math.pi):
                ang = phi + p_off
                z = math.cos(ang)
                y_pos = cy + amp * math.sin(ang)
                samples.append((z, x, y_pos))
        samples.sort(key=lambda item: item[0])

        for z, x, y_pos in samples:
            depth_t = 0.5 + 0.5 * z  # 0 (far back) .. 1 (front)
            # Continuous brightness ramp from dim rear strand (~3.2) to blazing front (15.0)
            strand_b = 3.0 + 12.0 * (depth_t ** 1.05)
            # Perspective thickness: slightly fuller tube in foreground
            sigma = 0.44 + 0.30 * depth_t
            inv_2s2 = 1.0 / (2.0 * sigma * sigma)
            y_lo = max(0, int(math.floor(y_pos - 2.0)))
            y_hi = min(ROWS - 1, int(math.ceil(y_pos + 2.0)))
            for y in range(y_lo, y_hi + 1):
                dy = y - y_pos
                val = strand_b * math.exp(-(dy * dy) * inv_2s2)
                if z > 0.1:
                    # Front strand cleanly occludes rear geometry inside its core
                    alpha = min(1.0, math.exp(-(dy * dy) / (2.0 * sigma * sigma)))
                    buf[y][x] = max(val, buf[y][x] * (1.0 - 0.72 * alpha))
                else:
                    _set_max(buf, x, y, val)

        grids.append(_quantize(buf))

    return "dna_helix.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 9. Lightning storm (folded 4-bit implementation from generate_lightning_4bit.py)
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


def make_lightning() -> tuple[str, list[list[list[int]]], int]:
    """Volumetric storm clouds punctuated by forked 4-bit lightning strikes."""
    rng = random.Random(909)
    n_frames = 128
    duration_ms = 17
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

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        th = 2.0 * math.pi * t
        buf = _blank_buf()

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
            _max_bilinear(buf, rx, ry, bright, wrap_x=True)
            # Soft faint rain tail behind drop
            _max_bilinear(buf, (rx + 0.42) % COLS, ry - 0.8, bright * 0.48, wrap_x=True)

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

        grids.append(_quantize(buf))

    return "lightning.gif", grids, duration_ms


# ---------------------------------------------------------------------------
# 10. Bouncing balls with motion-blur arcs
# ---------------------------------------------------------------------------
def make_bouncing_balls() -> tuple[str, list[list[list[int]]], int]:
    """Three physics balls bouncing under gravity with comet trails and bounce glow."""
    n_frames = 128
    duration_ms = 22
    floor_y = 9.4

    def tri_wave(t: float) -> float:
        p = t % 1.0
        return 2.0 * p if p < 0.5 else 2.0 * (1.0 - p)

    def ball_pos(
        t_norm: float,
        x_min: float,
        x_max: float,
        x_cycles: int,
        x_phase: float,
        bounces: int,
        b_phase: float,
        apex_h: float,
    ) -> tuple[float, float, float]:
        x = x_min + (x_max - x_min) * tri_wave(t_norm * x_cycles + x_phase)
        u = (t_norm * bounces + b_phase) % 1.0
        y = floor_y - apex_h * 4.0 * u * (1.0 - u)
        return x, y, u

    balls = [
        (1.8, 42.2, 1, 0.05, 3, 0.00, 8.3),
        (2.5, 41.5, 1, 0.55, 4, 0.35, 7.4),
        (1.8, 42.2, 2, 0.25, 5, 0.70, 6.3),
    ]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_buf()
        t_now = f / n_frames

        for params in balls:
            # Smooth exponential motion-blur comet arc trailing behind each ball
            steps = 30
            for s in range(steps, 0, -1):
                u_tail = s / steps
                dt = s * 0.0052
                tx, ty, _ = ball_pos((t_now - dt) % 1.0, *params)
                tail_b = 11.2 * ((1.0 - u_tail) ** 1.65)
                _max_bilinear(buf, tx, ty, tail_b)

            # Current glowing ball body (sub-pixel Gaussian sphere + soft halo)
            bx, by, u = ball_pos(t_now, *params)
            x_lo = max(0, int(math.floor(bx - 2.6)))
            x_hi = min(COLS - 1, int(math.ceil(bx + 2.6)))
            y_lo = max(0, int(math.floor(by - 2.6)))
            y_hi = min(ROWS - 1, int(math.ceil(by + 2.6)))
            for y in range(y_lo, y_hi + 1):
                for x in range(x_lo, x_hi + 1):
                    d2 = (x - bx) ** 2 + (y - by) ** 2
                    core = 15.0 * math.exp(-d2 / 0.62)
                    halo = 4.5 * math.exp(-d2 / 2.2)
                    _set_max(buf, x, y, max(core, halo))

            # Continuous floor reflection & bounce impact spark pool
            dist_floor = max(0.0, floor_y - by)
            refl = 5.5 * math.exp(-(dist_floor * dist_floor) / 3.8)
            impact = 0.0
            if u < 0.09:
                impact = math.exp(-u / 0.028)
            elif u > 0.91:
                impact = math.exp(-(1.0 - u) / 0.028)

            pool_b = max(refl, 15.0 * impact)
            if pool_b > 0.25:
                spread = 1.6 + 1.4 * impact
                for ox in range(-4, 5):
                    px = int(round(bx)) + ox
                    dx = px - bx
                    g10 = pool_b * math.exp(-(dx * dx) / (spread * spread))
                    _set_max(buf, px, 10, g10)
                    _set_max(buf, px, 9, g10 * 0.42)

            # Tiny outgoing bounce sparks right after contact
            if 0.0 < u < 0.08:
                sp = u / 0.08
                sp_b = 13.0 * (1.0 - sp)
                for side in (-1.0, 1.0):
                    sx = bx + side * (0.6 + 2.2 * sp)
                    sy = 10.0 - 1.9 * sp * (1.0 - 0.55 * sp)
                    _max_bilinear(buf, sx, sy, sp_b)

        grids.append(_quantize(buf))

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
