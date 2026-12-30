"""Pack E: Math, Fractals & Demoscene — 10 silky-smooth 4-bit (16-level, 0..15)
looping 44x11 LED badge animations (pure Python stdlib only).

All generators return ``(filename, grids, duration_ms)`` where:
  - ``filename`` is a ``.gif`` name
  - ``grids`` is a list of 120..128 frames, each an 11x44 list of lists of ints
    strictly in ``0..15`` (true continuous float shading, AA, halos & phosphor)
  - ``duration_ms`` is ``17`` (~58.8 FPS), or ``22..26`` for slower multi-beat loops
"""

from __future__ import annotations

import math
import random

COLS = 44
ROWS = 11
TARGET_MS = 17
MAX_LEVEL = 15
TAU = 2.0 * math.pi


def blank_grid() -> list[list[int]]:
    """Return an 11x44 grid filled with 0s (grid[y][x])."""
    return [[0] * COLS for _ in range(ROWS)]


def _blank_buf() -> list[list[float]]:
    """Return an 11x44 float luminance buffer filled with 0.0."""
    return [[0.0] * COLS for _ in range(ROWS)]


def _clamp01(v: float) -> float:
    if v <= 0.0:
        return 0.0
    if v >= 1.0:
        return 1.0
    return v


def _clamp_level(v: int) -> int:
    if v <= 0:
        return 0
    if v >= MAX_LEVEL:
        return MAX_LEVEL
    return v


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    if edge1 == edge0:
        return 0.0
    t = _clamp01((x - edge0) / (edge1 - edge0))
    return t * t * (3.0 - 2.0 * t)


def _quantize(v: float, gamma: float = 1.0) -> int:
    """Quantize a float intensity in [0, 1] to an int strictly in 0..15."""
    t = _clamp01(v)
    if gamma != 1.0 and t > 0.0:
        t = t ** gamma
    lvl = int(round(t * MAX_LEVEL))
    if lvl <= 0:
        return 0
    if lvl >= MAX_LEVEL:
        return MAX_LEVEL
    return lvl


def _buf_to_grid(
    buf: list[list[float]],
    lo: float = 0.0,
    hi: float = 1.0,
    gamma: float = 1.0,
    tonemap_k: float = 0.0,
) -> list[list[int]]:
    """Map a float buffer continuously to a 16-level (0..15) int grid."""
    g = blank_grid()
    inv_span = 1.0 / max(1e-9, hi - lo)
    norm_tm = 1.0 / (1.0 - math.exp(-tonemap_k)) if tonemap_k > 0.0 else 0.0
    for y in range(ROWS):
        src = buf[y]
        dst = g[y]
        for x in range(COLS):
            v = src[x]
            if tonemap_k > 0.0:
                if v <= 0.0:
                    continue
                v = (1.0 - math.exp(-tonemap_k * v)) * norm_tm
            t = (v - lo) * inv_span
            if t <= 0.0:
                continue
            if t >= 1.0:
                dst[x] = MAX_LEVEL
                continue
            if gamma != 1.0:
                t = t ** gamma
            lvl = int(round(t * MAX_LEVEL))
            if lvl > MAX_LEVEL:
                lvl = MAX_LEVEL
            dst[x] = lvl
    return g


def _splat_soft(
    buf: list[list[float]],
    px: float,
    py: float,
    intensity: float,
    radius: float = 1.35,
    falloff: float = 2.0,
) -> None:
    """Blend a smooth radial glow splat into a float buffer using max."""
    if intensity <= 0.0 or radius <= 0.0:
        return
    x0 = max(0, int(math.floor(px - radius)))
    x1 = min(COLS - 1, int(math.ceil(px + radius)))
    y0 = max(0, int(math.floor(py - radius)))
    y1 = min(ROWS - 1, int(math.ceil(py + radius)))
    inv_r2 = 1.0 / (radius * radius)
    for y in range(y0, y1 + 1):
        dy = y - py
        dy2 = dy * dy
        row = buf[y]
        for x in range(x0, x1 + 1):
            dx = x - px
            d2 = (dx * dx + dy2) * inv_r2
            if d2 < 1.0:
                w = 1.0 - d2
                if falloff != 1.0:
                    w = w ** falloff
                val = intensity * w
                if val > row[x]:
                    row[x] = val


def _splat_add(
    buf: list[list[float]],
    px: float,
    py: float,
    intensity: float,
    radius: float = 1.25,
    falloff: float = 2.1,
) -> None:
    """Additively blend a smooth radial glow splat into a float buffer."""
    if intensity <= 0.0 or radius <= 0.0:
        return
    x0 = max(0, int(math.floor(px - radius)))
    x1 = min(COLS - 1, int(math.ceil(px + radius)))
    y0 = max(0, int(math.floor(py - radius)))
    y1 = min(ROWS - 1, int(math.ceil(py + radius)))
    inv_r2 = 1.0 / (radius * radius)
    for y in range(y0, y1 + 1):
        dy = y - py
        dy2 = dy * dy
        row = buf[y]
        for x in range(x0, x1 + 1):
            dx = x - px
            d2 = (dx * dx + dy2) * inv_r2
            if d2 < 1.0:
                w = 1.0 - d2
                if falloff != 1.0:
                    w = w ** falloff
                row[x] += intensity * w


def _draw_segment_soft(
    buf: list[list[float]],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    intensity: float,
    thickness: float = 1.05,
    power: float = 1.25,
    additive: bool = False,
) -> None:
    """Draw a smooth anti-aliased line segment into a float buffer."""
    if intensity <= 0.0 or thickness <= 0.0:
        return
    min_x = max(0, int(math.floor(min(x0, x1) - thickness)))
    max_x = min(COLS - 1, int(math.ceil(max(x0, x1) + thickness)))
    min_y = max(0, int(math.floor(min(y0, y1) - thickness)))
    max_y = min(ROWS - 1, int(math.ceil(max(y0, y1) + thickness)))
    vx = x1 - x0
    vy = y1 - y0
    seg_len2 = vx * vx + vy * vy
    inv_t = 1.0 / thickness
    for y in range(min_y, max_y + 1):
        py = y - y0
        row = buf[y]
        for x in range(min_x, max_x + 1):
            px = x - x0
            if seg_len2 > 1e-9:
                u = (px * vx + py * vy) / seg_len2
                if u < 0.0:
                    u = 0.0
                elif u > 1.0:
                    u = 1.0
                dx = px - u * vx
                dy = py - u * vy
            else:
                dx = px
                dy = py
            d = math.hypot(dx, dy)
            if d < thickness:
                w = 1.0 - d * inv_t
                if power != 1.0:
                    w = w ** power
                val = intensity * w
                if additive:
                    row[x] += val
                elif val > row[x]:
                    row[x] = val


def _draw_circle_soft(
    buf: list[list[float]],
    cx: float,
    cy: float,
    radius: float,
    intensity: float,
    thickness: float = 0.90,
    x_limit: int = COLS,
) -> None:
    """Draw an SDF anti-aliased ring into a float buffer (max blend)."""
    if intensity <= 0.0 or radius <= 0.0:
        return
    outer = radius + thickness
    x0 = max(0, int(math.floor(cx - outer)))
    x1 = min(x_limit - 1, int(math.ceil(cx + outer)))
    y0 = max(0, int(math.floor(cy - outer)))
    y1 = min(ROWS - 1, int(math.ceil(cy + outer)))
    inv_t = 1.0 / thickness
    for y in range(y0, y1 + 1):
        dy = y - cy
        row = buf[y]
        for x in range(x0, x1 + 1):
            dx = x - cx
            ad = abs(math.hypot(dx, dy) - radius)
            if ad < thickness:
                w = 1.0 - ad * inv_t
                val = intensity * (w * w)
                if val > row[x]:
                    row[x] = val


# ---------------------------------------------------------------------------
# 1. Mandelbrot / Julia morph zoom
# ---------------------------------------------------------------------------
def make_mandelbrot_zoom() -> tuple[str, list[list[list[int]]], int]:
    """Smoothly breathing/zooming Julia set morph (c = 0.7885 * exp(i*theta))
    with continuous escape-time potential, interior orbit-trap glow, and
    2x2 supersampled 16-level shading."""
    n_frames = 124
    duration_ms = 24  # ~2.98 s contemplative morphing loop
    max_iter = 46
    bailout2 = 64.0
    inv_log_bailout = 1.0 / math.log(8.0)
    inv_log2 = 1.0 / math.log(2.0)
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5
    sub_offsets = ((-0.25, -0.25), (0.25, -0.25), (-0.25, 0.25), (0.25, 0.25))

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        theta = TAU * f / n_frames
        cr = 0.7885 * math.cos(theta)
        ci = 0.7885 * math.sin(theta)

        zoom = 1.06 + 0.36 * math.sin(theta)
        step = 0.140 / zoom
        pan_x = 0.18 * math.cos(theta)
        pan_y = 0.06 * math.sin(2.0 * theta)
        phase_shift = 2.0 * theta

        g = blank_grid()
        for y in range(ROWS):
            dy_base = (y - cy) * step * 0.85
            row = g[y]
            for x in range(COLS):
                dx_base = (x - cx) * step * 0.50
                acc = 0.0
                for ox, oy in sub_offsets:
                    zr0 = dx_base + ox * step * 0.50 + pan_x
                    zi0 = dy_base + oy * step * 0.85 + pan_y
                    zr = zr0
                    zi = zi0
                    min_r2 = zr * zr + zi * zi
                    n = 0
                    while n < max_iter:
                        zr2 = zr * zr
                        zi2 = zi * zi
                        r2 = zr2 + zi2
                        if r2 < min_r2:
                            min_r2 = r2
                        if r2 > bailout2:
                            break
                        zi = 2.0 * zr * zi + ci
                        zr = zr2 - zi2 + cr
                        n += 1
                    if n >= max_iter:
                        # Smooth glowing interior orbit-trap halo
                        trap = math.exp(-min_r2 * 6.5)
                        core = math.exp(-(zr0 * zr0 + zi0 * zi0) * 10.5)
                        val = 0.12 + 0.62 * trap + 0.34 * core
                    else:
                        r = math.sqrt(zr * zr + zi * zi)
                        smooth_l = math.log(max(1.00001, r)) * inv_log_bailout
                        nu = n + 1.0 - math.log(max(1e-7, smooth_l)) * inv_log2
                        nu_pos = max(0.0, nu)
                        # Traveling contour waves + deep smooth escape-time ramp
                        wave = 0.5 + 0.5 * math.sin(nu_pos * 1.38 - phase_shift)
                        fine = 0.5 + 0.5 * math.cos(nu_pos * 0.55 + theta)
                        rad = math.hypot(dx_base, dy_base)
                        rad_env = max(0.0, 1.0 - rad * 0.38)
                        escape_ramp = 1.0 - math.exp(-nu_pos * 0.16)
                        base = max(escape_ramp, 0.72 * rad_env)
                        val = base * (0.16 + 0.62 * wave + 0.24 * fine)
                        # Luminous filament crest boost near boundary
                        if nu_pos > 9.0:
                            val = min(1.05, val + 0.26 * _smoothstep(9.0, 18.0, nu_pos))
                    acc += val
                avg = acc * 0.25
                # Slight floor clip preserves crisp dark outer void (0) while keeping 1..15 silky
                t = (avg - 0.11) / 0.84
                row[x] = _quantize(t, gamma=1.08)
        grids.append(g)

    return ("mandelbrot_zoom.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 2. Boids murmuration
# ---------------------------------------------------------------------------
def make_boids_flock() -> tuple[str, list[list[list[int]]], int]:
    """Periodic murmuration of 14 glowing boids with separation/alignment
    relaxation, continuous anti-aliased motion streaks, and smooth 16-level
    phosphor persistence."""
    rng = random.Random(502)
    n_frames = 124
    duration_ms = 22  # ~2.73 s fluid murmuration loop
    n_boids = 14

    params = []
    for i in range(n_boids):
        params.append((
            i % 2,                              # sub-flock leader index
            rng.uniform(0.0, TAU),              # phase offset
            rng.uniform(-4.6, 4.6),             # x orbit radius
            rng.uniform(1.1, 2.8),              # y orbit radius
            rng.choice((1, 2)),                 # x harmonic
            rng.choice((1, 2, 3)),              # y harmonic
            rng.uniform(0.0, TAU),              # y phase
            rng.uniform(0.84, 1.0),             # individual brightness
        ))

    pos_x = [[0.0] * n_boids for _ in range(n_frames)]
    pos_y = [[0.0] * n_boids for _ in range(n_frames)]
    for f in range(n_frames):
        t = TAU * f / n_frames
        l0x = 21.5 + 16.5 * math.sin(t)
        l0y = 5.0 + 2.6 * math.sin(2.0 * t)
        l1x = 21.5 + 16.5 * math.sin(t + math.pi * 0.85)
        l1y = 5.0 + 2.6 * math.cos(2.0 * t + 0.4)
        for i, (flock, ph, rx, ry, hx, hy, py_ph, _) in enumerate(params):
            lx, ly = (l0x, l0y) if flock == 0 else (l1x, l1y)
            px = lx + rx * math.cos(hx * t + ph) + 1.8 * math.sin(t + i)
            py = ly + ry * math.sin(hy * t + py_ph)
            pos_x[f][i] = max(0.8, min(COLS - 1.8, px))
            pos_y[f][i] = max(0.5, min(ROWS - 1.5, py))

    # Circular boid-like separation + alignment + cohesion relaxation (seamless)
    min_sep = 2.6
    for _ in range(3):
        nx = [[0.0] * n_boids for _ in range(n_frames)]
        ny = [[0.0] * n_boids for _ in range(n_frames)]
        for f in range(n_frames):
            fm = (f - 1) % n_frames
            fp = (f + 1) % n_frames
            cx_f = sum(pos_x[f]) / n_boids
            cy_f = sum(pos_y[f]) / n_boids
            for i in range(n_boids):
                xi = pos_x[f][i]
                yi = pos_y[f][i]
                sx = 0.25 * (pos_x[fm][i] + pos_x[fp][i]) + 0.5 * xi
                sy = 0.25 * (pos_y[fm][i] + pos_y[fp][i]) + 0.5 * yi
                rep_x = 0.0
                rep_y = 0.0
                for j in range(n_boids):
                    if i == j:
                        continue
                    dx = xi - pos_x[f][j]
                    dy = (yi - pos_y[f][j]) * 1.35
                    d = math.hypot(dx, dy)
                    if 1e-4 < d < min_sep:
                        push = (min_sep - d) * 0.22 / d
                        rep_x += dx * push
                        rep_y += dy * push * 0.74
                coh_x = (cx_f - xi) * 0.012
                coh_y = (cy_f - yi) * 0.012
                nx[f][i] = max(0.8, min(COLS - 1.8, sx + rep_x + coh_x))
                ny[f][i] = max(0.4, min(ROWS - 1.4, sy + rep_y + coh_y))
        pos_x, pos_y = nx, ny

    # Render smooth anti-aliased phosphor ribbons with soft additive overlap glow
    trail_len = 16
    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = _blank_buf()
        for i in range(n_boids):
            bright = params[i][7]
            for age in range(trail_len, 0, -1):
                f_old = (f - age) % n_frames
                f_new = (f - age + 1) % n_frames
                fade = math.exp(-age / 5.8)
                val = 0.76 * bright * fade
                thick = 0.58 + 0.52 * fade
                _draw_segment_soft(
                    buf,
                    pos_x[f_old][i],
                    pos_y[f_old][i],
                    pos_x[f_new][i],
                    pos_y[f_new][i],
                    val,
                    thickness=thick,
                    power=1.65,
                    additive=False,
                )
            # Soft glowing halo + bright sub-pixel head core (additive bloom)
            hx = pos_x[f][i]
            hy = pos_y[f][i]
            _splat_add(buf, hx, hy, 0.34 * bright, radius=1.95, falloff=2.2)
            _splat_soft(buf, hx, hy, 1.15 * bright, radius=1.08, falloff=1.65)
        grids.append(_buf_to_grid(buf, lo=0.025, hi=0.98, gamma=0.95, tonemap_k=2.1))

    return ("boids_flock.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 3. Reaction-diffusion Turing bands
# ---------------------------------------------------------------------------
def make_reaction_diffusion() -> tuple[str, list[list[list[int]]], int]:
    """Organic pulsing Turing-like wave bands and morphing cellular contour
    field with smooth continuous 16-level rounded ridge shading."""
    n_frames = 124
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5

    modes = (
        (0.56, 0.34, 1, 0.0),
        (-0.48, 0.45, 2, 1.1),
        (0.18, -0.68, -1, 2.3),
        (0.69, -0.21, 1, 3.7),
        (-0.33, -0.59, -2, 0.6),
    )

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = TAU * f / n_frames
        g = blank_grid()
        for y in range(ROWS):
            dy = y - cy
            row = g[y]
            for x in range(COLS):
                dx = x - cx
                wx = dx + 1.9 * math.sin(0.24 * dy + t) + 1.2 * math.cos(0.17 * dx - 2.0 * t)
                wy = dy + 1.7 * math.cos(0.21 * dx - t) + 1.0 * math.sin(0.29 * dy + 2.0 * t)

                field = 0.0
                for kx, ky, freq, ph in modes:
                    field += math.cos(kx * wx + ky * wy + freq * t + ph)
                field /= len(modes)

                # Smooth rounded Turing ridge profile (no sharp discontinuous crease)
                ridge = 1.0 - math.sqrt(field * field + 0.012)
                ridge = _clamp01(ridge)
                spot = 0.5 + 0.5 * math.sin(0.32 * wx + 0.38 * wy - t)
                breathe = 0.5 + 0.5 * math.cos(0.21 * wx - 0.19 * wy + 2.0 * t)
                v = 0.72 * (ridge ** 1.75) + 0.20 * spot * ridge + 0.10 * breathe * (ridge * ridge)
                # Map smoothly with pure dark troughs (0) and luminous crests (15)
                row[x] = _quantize((v - 0.16) / 0.65, gamma=1.12)
        grids.append(g)

    return ("reaction_diffusion.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 4. Voronoi stained-glass cells
# ---------------------------------------------------------------------------
def make_voronoi_cells() -> tuple[str, list[list[list[int]]], int]:
    """Orbiting seed points forming stained-glass Voronoi cells with smooth
    anti-aliased glowing borders, soft pulsing nuclei, and continuous concave
    interior shading across 0..15."""
    rng = random.Random(504)
    n_frames = 124

    seeds_spec = []
    anchors_x = (4.5, 10.5, 15.5, 20.5, 25.5, 30.5, 35.5, 40.0, 22.0)
    for i, ax in enumerate(anchors_x):
        ay = 2.6 if (i % 2 == 0) else 7.6
        if i == 8:
            ay = 5.0
        seeds_spec.append((
            ax,
            ay,
            rng.uniform(2.8, 5.2),      # x orbit amp
            rng.uniform(1.8, 3.3),      # y orbit amp
            rng.choice((1, 2)),         # x freq
            rng.choice((1, 2)),         # y freq
            rng.uniform(0.0, TAU),      # x phase
            rng.uniform(0.0, TAU),      # y phase
            rng.uniform(0.0, TAU),      # brightness pulse phase
        ))

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = TAU * f / n_frames
        pts = []
        for ax, ay, rx, ry, fx, fy, px, py, pp in seeds_spec:
            sx = ax + rx * math.sin(fx * t + px)
            sy = ay + ry * math.cos(fy * t + py)
            sx = max(1.0, min(COLS - 2.0, sx))
            sy = max(0.6, min(ROWS - 1.6, sy))
            pulse = 0.5 + 0.5 * math.sin(t + pp)
            pts.append((sx, sy, pulse))

        g = blank_grid()
        for y in range(ROWS):
            row = g[y]
            for x in range(COLS):
                d1 = 1e9
                d2 = 1e9
                best_pulse = 0.0
                for sx, sy, pulse in pts:
                    dx = x - sx
                    dy = y - sy
                    d = math.sqrt(dx * dx + dy * dy)
                    if d < d1:
                        d2 = d1
                        d1 = d
                        best_pulse = pulse
                    elif d < d2:
                        d2 = d
                edge = d2 - d1
                # Smooth anti-aliased glowing stained-glass ridge along cell edge
                border = math.exp(-(edge * edge) / 0.42)
                # Soft glowing seed nucleus halo
                nucleus = math.exp(-(d1 * d1) / 1.55) * (0.48 + 0.52 * best_pulse)
                # Concave velvety stained-glass cell interior gradient
                norm = d1 / max(0.85, d2)
                interior = ((1.0 - norm) ** 1.35) * (0.36 + 0.42 * best_pulse)
                val = max(border * 1.00, nucleus * 0.98, interior * 0.70)
                row[x] = _quantize((val - 0.14) / 0.85, gamma=1.05)
        grids.append(g)

    return ("voronoi_cells.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 5. Fourier epicycles drawing a live scrolling harmonic wave
# ---------------------------------------------------------------------------
def make_fourier_epicycles() -> tuple[str, list[list[list[int]]], int]:
    """Spinning odd-harmonic Fourier epicycle stack on the left projecting a
    glowing continuous square-ish wave across the badge with 16-level SDF rings,
    anti-aliased arms, and smooth phosphor decay."""
    n_frames = 124
    duration_ms = 24  # ~2.98 s relaxed 2-cycle loop
    cx = 6.2
    cy = 5.0
    harmonics = (
        (1, 3.35),
        (3, 1.12),
        (5, 0.67),
        (7, 0.48),
    )
    wave_x0 = 13
    wave_len = COLS - wave_x0  # 31 columns

    def eval_epicycles(angle: float) -> tuple[list[tuple[float, float, float]], float, float]:
        joints: list[tuple[float, float, float]] = []
        x = cx
        y = cy
        for k, r in harmonics:
            joints.append((x, y, r))
            x += r * math.cos(k * angle)
            y += r * math.sin(k * angle)
        return joints, x, y

    n_cycles = 2
    wave_y_vals = [eval_epicycles(TAU * n_cycles * f / n_frames)[2] for f in range(n_frames)]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = TAU * f / n_frames
        angle = n_cycles * t
        joints, pen_x, pen_y = eval_epicycles(angle)
        buf = _blank_buf()

        # 1. Soft SDF anti-aliased rotating epicycle rings (dimmer for higher harmonics)
        for i, (jx, jy, r) in enumerate(joints):
            ring_lum = 0.30 - 0.045 * i
            _draw_circle_soft(buf, jx, jy, r, ring_lum, thickness=0.92, x_limit=wave_x0)

        # 2. Smooth anti-aliased vector arms + glowing pivot joints
        pts = [(jx, jy) for jx, jy, _ in joints] + [(pen_x, pen_y)]
        n_arms = len(pts) - 1
        for i in range(n_arms):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            arm_lvl = 0.42 + 0.32 * (i / max(1, n_arms - 1))
            _draw_segment_soft(buf, x0, y0, x1, y1, arm_lvl, thickness=0.95, power=1.35)
            _splat_soft(buf, x0, y0, 0.52 + 0.16 * i / max(1, n_arms - 1), radius=0.98, falloff=1.8)

        # 3. Horizontal projection beam with smooth traveling shimmer
        _draw_segment_soft(buf, pen_x, pen_y, float(wave_x0), pen_y, 0.34, thickness=0.82, power=1.5)
        x_start = max(0, pen_x)
        beam_span = max(1.0, float(wave_x0) - x_start)
        samples = max(4, int(math.ceil(beam_span * 1.5)))
        for s in range(samples + 1):
            u = s / samples
            bx = x_start + u * (wave_x0 - x_start)
            pulse = 0.5 + 0.5 * math.sin(bx * 1.25 - 8.0 * t)
            _splat_soft(buf, bx, pen_y, 0.18 + 0.24 * pulse, radius=0.72, falloff=2.0)

        # 4. Continuous scrolling Fourier wave with smooth phosphor halo + core
        prev_wx = float(wave_x0)
        prev_wy = pen_y
        for dx in range(1, wave_len):
            wx = float(wave_x0 + dx)
            # Sample past frames for ~2.5 crisp visible cycles across the badge
            src_idx = (f - int(round(dx * (n_frames / 46.0)))) % n_frames
            wy = wave_y_vals[src_idx]
            age_frac = dx / float(wave_len - 1)
            fade = (1.0 - age_frac) ** 1.12
            core_lvl = 0.16 + 0.80 * fade
            halo_lvl = 0.08 + 0.34 * fade
            # Wider dim phosphor halo + crisp bright core trace
            _draw_segment_soft(buf, prev_wx, prev_wy, wx, wy, halo_lvl, thickness=1.55, power=1.8)
            _draw_segment_soft(buf, prev_wx, prev_wy, wx, wy, core_lvl, thickness=0.92, power=1.18)
            prev_wx = wx
            prev_wy = wy

        # 5. Blazing pen tip & writing head with smooth 16-level bloom
        _splat_soft(buf, pen_x, pen_y, 0.55, radius=1.95, falloff=2.1)
        _splat_soft(buf, pen_x, pen_y, 1.05, radius=1.08, falloff=1.5)
        _splat_soft(buf, float(wave_x0), pen_y, 0.62, radius=2.10, falloff=2.1)
        _splat_soft(buf, float(wave_x0), pen_y, 1.08, radius=1.15, falloff=1.5)

        grids.append(_buf_to_grid(buf, lo=0.02, hi=0.88, gamma=0.90))

    return ("fourier_epicycles.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 6. True 3D perspective depth-cued rotating cube
# ---------------------------------------------------------------------------
def make_rotating_cube() -> tuple[str, list[list[list[int]]], int]:
    """True 3D perspective wireframe rotating cube spinning smoothly around two
    axes with continuous z-depth shading, anti-aliased glowing edges, vertex
    highlights, and a counter-rotating inner octahedron."""
    n_frames = 124
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5

    verts = (
        (-1.0, -1.0, -1.0),
        (1.0, -1.0, -1.0),
        (1.0, 1.0, -1.0),
        (-1.0, 1.0, -1.0),
        (-1.0, -1.0, 1.0),
        (1.0, -1.0, 1.0),
        (1.0, 1.0, 1.0),
        (-1.0, 1.0, 1.0),
    )
    edges = (
        (0, 1), (1, 2), (2, 3), (3, 0),
        (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7),
    )

    inner_verts = (
        (0.46, 0.0, 0.0),
        (-0.46, 0.0, 0.0),
        (0.0, 0.46, 0.0),
        (0.0, -0.46, 0.0),
        (0.0, 0.0, 0.46),
        (0.0, 0.0, -0.46),
    )
    inner_edges = (
        (0, 2), (0, 3), (0, 4), (0, 5),
        (1, 2), (1, 3), (1, 4), (1, 5),
        (2, 4), (4, 3), (3, 5), (5, 2),
    )

    def xform(
        v: tuple[float, float, float],
        cos_x: float,
        sin_x: float,
        cos_y: float,
        sin_y: float,
        ox: float,
    ) -> tuple[float, float, float]:
        x, y, z = v
        x1 = x * cos_y + z * sin_y
        z1 = -x * sin_y + z * cos_y
        y2 = y * cos_x - z1 * sin_x
        z2 = y * sin_x + z1 * cos_x
        cam_z = 3.55
        persp = 9.9 / (cam_z - z2)
        sx = cx + ox + x1 * persp
        sy = cy + y2 * persp
        return sx, sy, z2

    def raster_edge_z(
        z_buf: list[list[float]],
        i_buf: list[list[float]],
        p0: tuple[float, float, float],
        p1: tuple[float, float, float],
        intensity_scale: float,
        thickness: float,
    ) -> None:
        x0, y0, z0 = p0
        x1, y1, z1 = p1
        min_x = max(0, int(math.floor(min(x0, x1) - thickness)))
        max_x = min(COLS - 1, int(math.ceil(max(x0, x1) + thickness)))
        min_y = max(0, int(math.floor(min(y0, y1) - thickness)))
        max_y = min(ROWS - 1, int(math.ceil(max(y0, y1) + thickness)))
        vx = x1 - x0
        vy = y1 - y0
        len2 = vx * vx + vy * vy
        inv_t = 1.0 / thickness
        for y in range(min_y, max_y + 1):
            py = y - y0
            i_row = i_buf[y]
            z_row = z_buf[y]
            for x in range(min_x, max_x + 1):
                px = x - x0
                if len2 > 1e-9:
                    u = (px * vx + py * vy) / len2
                    if u < 0.0:
                        u = 0.0
                    elif u > 1.0:
                        u = 1.0
                    dx = px - u * vx
                    dy = py - u * vy
                else:
                    u = 0.0
                    dx = px
                    dy = py
                d = math.hypot(dx, dy)
                if d < thickness:
                    z = z0 + u * (z1 - z0)
                    # Continuous perspective depth cue from dim back to blazing front
                    depth_norm = _clamp01((z + 1.55) / 3.05)
                    aa = (1.0 - d * inv_t) ** 1.25
                    val = intensity_scale * (0.18 + 0.84 * depth_norm) * aa
                    if val > i_row[x]:
                        i_row[x] = val
                        z_row[x] = z
                    elif z > z_row[x] and val > i_row[x] * 0.90:
                        z_row[x] = z

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = TAU * f / n_frames
        ax = 0.58 + t
        ay = 0.46 + t
        cos_x, sin_x = math.cos(ax), math.sin(ax)
        cos_y, sin_y = math.cos(ay), math.sin(ay)
        ox = 5.4 * math.sin(t)

        z_buf = [[-99.0] * COLS for _ in range(ROWS)]
        i_buf = _blank_buf()

        # Soft ambient volumetric core glow inside the nested octahedron
        core_pulse = 0.24 + 0.10 * math.sin(2.0 * t)
        _splat_soft(i_buf, cx + ox, cy, core_pulse, radius=3.4, falloff=2.2)

        # Counter-rotating inner octahedron
        icos_x, isin_x = math.cos(-ax), math.sin(-ax)
        icos_y, isin_y = math.cos(-t), math.sin(-t)
        ipts = [xform(v, icos_x, isin_x, icos_y, isin_y, ox) for v in inner_verts]
        for a, b in inner_edges:
            raster_edge_z(z_buf, i_buf, ipts[a], ipts[b], intensity_scale=0.58, thickness=0.92)

        # Outer hero cube sorted back-to-front
        pts = [xform(v, cos_x, sin_x, cos_y, sin_y, ox) for v in verts]
        ordered = sorted(edges, key=lambda e: 0.5 * (pts[e[0]][2] + pts[e[1]][2]))
        for a, b in ordered:
            # Soft depth-scaled outer edge glow halo
            raster_edge_z(z_buf, i_buf, pts[a], pts[b], intensity_scale=0.40, thickness=1.55)
            raster_edge_z(z_buf, i_buf, pts[a], pts[b], intensity_scale=1.08, thickness=0.98)

        # Depth-cued glowing vertex spheres
        for sx, sy, sz in pts:
            depth_norm = _clamp01((sz + 1.55) / 3.05)
            v_lvl = 0.28 + 0.80 * depth_norm
            _splat_soft(i_buf, sx, sy, v_lvl * 0.55, radius=1.55, falloff=2.2)
            _splat_soft(i_buf, sx, sy, v_lvl, radius=1.02, falloff=1.5)

        # Subtle depth-faded chamber corner markers
        for px, py in ((1.0, 1.0), (COLS - 2.0, 1.0), (1.0, ROWS - 2.0), (COLS - 2.0, ROWS - 2.0)):
            _splat_soft(i_buf, px, py, 0.20, radius=1.15, falloff=2.2)

        grids.append(_buf_to_grid(i_buf, lo=0.02, hi=0.88, gamma=0.90))

    return ("rotating_cube.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 7. Sweeping 3D-tilted barred spiral galaxy
# ---------------------------------------------------------------------------
def make_spiral_galaxy() -> tuple[str, list[list[list[int]]], int]:
    """3D-tilted barred spiral galaxy rotating gracefully with a blazing core,
    continuous volumetric logarithmic spiral arms, dust haze, and twinkling
    star knots across all 16 brightness levels."""
    rng = random.Random(507)
    n_frames = 124
    duration_ms = 24  # ~2.98 s majestic single rotation
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5
    tilt = 0.265
    cos_inc = math.cos(0.10)
    sin_inc = math.sin(0.10)

    arm_stars = []
    for arm in range(2):
        arm_offset = arm * math.pi
        for _ in range(74):
            u = rng.uniform(0.06, 1.0)
            r = 2.0 + 18.0 * u
            phi = arm_offset + 2.85 * math.log(1.0 + u * 2.5) + rng.gauss(0.0, 0.25 + 0.14 * u)
            base_b = (0.95 - 0.58 * u) * rng.uniform(0.55, 1.05)
            tw_ph = rng.uniform(0.0, TAU)
            tw_fr = rng.choice((1, 2, 3))
            arm_stars.append((r, phi, base_b, tw_ph, tw_fr))

    dust_stars = []
    for _ in range(48):
        r = rng.uniform(5.8, 21.8)
        phi = rng.uniform(0.0, TAU)
        tw_ph = rng.uniform(0.0, TAU)
        tw_fr = rng.choice((1, 2, 3))
        dust_stars.append((r, phi, tw_ph, tw_fr))

    bg_stars = [
        (rng.uniform(0.0, COLS - 1), rng.uniform(0.0, ROWS - 1), rng.uniform(0.0, TAU), rng.choice((1, 2)))
        for _ in range(18)
    ]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = TAU * f / n_frames
        spin = t
        cos_ns = math.cos(-spin)
        sin_ns = math.sin(-spin)
        buf = _blank_buf()

        # 1. Faint twinkling distant background stars
        for sx, sy, ph, fr in bg_stars:
            tw = 0.5 + 0.5 * math.sin(fr * t + ph)
            _splat_soft(buf, sx, sy, 0.08 + 0.20 * tw, radius=0.88, falloff=2.2)

        # 2. Continuous volumetric disk haze, barred core, and logarithmic spiral arms
        for y in range(ROWS):
            py = y - cy
            row = buf[y]
            for x in range(COLS):
                px = x - cx
                gx = px * cos_inc + py * sin_inc
                gy = (-px * sin_inc + py * cos_inc) / tilt
                r = math.hypot(gx, gy)
                if r > 22.5:
                    continue
                ang = math.atan2(gy, gx) - spin

                bar_x = gx * cos_ns - gy * sin_ns
                bar_y = gx * sin_ns + gy * cos_ns
                core = 0.92 * math.exp(-(r * r) / 13.0)
                bar = 0.72 * math.exp(-((bar_x / 5.6) ** 2 + (bar_y / 2.0) ** 2))
                disk = 0.24 * math.exp(-(r / 11.5) ** 1.6)

                log_r = math.log(1.0 + max(0.0, r - 1.7) / 6.2)
                spiral_phase = 2.0 * (ang - 2.85 * log_r)
                # Asymmetric leading-edge spiral glow with subtle dust modulation
                ridge = 0.5 + 0.5 * math.cos(spiral_phase)
                arm_val = (ridge ** 2.4) * (0.78 + 0.22 * math.sin(spiral_phase + 0.8))
                arm_env = math.exp(-((r - 2.0) / 14.0) ** 2) * (1.0 - math.exp(-(r / 1.8) ** 2))
                glow = max(core, bar, arm_val * arm_env * 0.86 + disk * 0.45, disk)
                if glow > row[x]:
                    row[x] = glow

        # 3. Softly splatted rotating spiral arm star knots
        for r, phi, base_b, tw_ph, tw_fr in arm_stars:
            a = phi + spin
            gx = r * math.cos(a)
            gy = r * math.sin(a) * tilt
            sx = cx + gx * cos_inc - gy * sin_inc
            sy = cy + gx * sin_inc + gy * cos_inc
            tw = 0.65 + 0.35 * math.sin(tw_fr * t + tw_ph)
            _splat_add(buf, sx, sy, base_b * tw * 0.28, radius=1.02, falloff=2.1)

        # 4. Outer dust stars twinkling smoothly
        for r, phi, tw_ph, tw_fr in dust_stars:
            a = phi + spin
            gx = r * math.cos(a)
            gy = r * math.sin(a) * tilt
            sx = cx + gx * cos_inc - gy * sin_inc
            sy = cy + gx * sin_inc + gy * cos_inc
            tw = 0.5 + 0.5 * math.sin(tw_fr * t + tw_ph)
            _splat_soft(buf, sx, sy, 0.14 + 0.34 * tw, radius=0.90, falloff=2.0)

        # Blazing galactic nucleus halo
        _splat_add(buf, cx, cy, 0.55, radius=2.6, falloff=2.2)
        grids.append(_buf_to_grid(buf, lo=0.03, hi=1.0, gamma=0.98, tonemap_k=2.05))

    return ("spiral_galaxy.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 8. Liquid metaball bridge
# ---------------------------------------------------------------------------
def make_metaball_bridge() -> tuple[str, list[list[list[int]]], int]:
    """Two large pulsing spheres slowly approaching, stretching a glowing liquid
    bridge, merging into one blazing orb, and separating seamlessly with
    continuous 16-level field shading and directional specular sheen."""
    n_frames = 124
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5

    def eval_field(
        px: float,
        py: float,
        x1: float,
        y1: float,
        r1_2: float,
        x2: float,
        y2: float,
        r2_2: float,
        x3: float,
        y3: float,
        r3_2: float,
    ) -> float:
        dx1 = px - x1
        dy1 = py - y1
        dx2 = px - x2
        dy2 = py - y2
        dx3 = px - x3
        dy3 = py - y3
        return (
            r1_2 / (dx1 * dx1 + dy1 * dy1 + 0.72)
            + r2_2 / (dx2 * dx2 + dy2 * dy2 + 0.72)
            + r3_2 / (dx3 * dx3 + dy3 * dy3 + 0.80)
        )

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = TAU * f / n_frames
        sep = 8.8 + 7.2 * math.cos(t)
        r1 = 3.78 + 0.56 * math.sin(2.0 * t + 0.3)
        r2 = 3.78 + 0.56 * math.sin(2.0 * t + math.pi + 0.3)
        x1 = cx - sep * 0.5
        y1 = cy + 0.72 * math.sin(t + 0.4)
        x2 = cx + sep * 0.5
        y2 = cy - 0.72 * math.sin(t + 0.4)
        r3 = 1.68 + 0.32 * math.sin(3.0 * t)
        x3 = cx + 6.4 * math.sin(2.0 * t)
        y3 = cy + 2.8 * math.cos(2.0 * t)

        r1_2 = r1 * r1
        r2_2 = r2 * r2
        r3_2 = r3 * r3

        g = blank_grid()
        eps = 0.25
        for y in range(ROWS):
            row = g[y]
            for x in range(COLS):
                fld = eval_field(x, y, x1, y1, r1_2, x2, y2, r2_2, x3, y3, r3_2)
                if fld < 0.30:
                    continue
                # Smooth outer aura rising seamlessly into 3D domed liquid body
                body = _smoothstep(0.32, 3.15, fld)
                # Analytic-style finite-difference normal for top-left specular gleam
                fxp = eval_field(x + eps, y, x1, y1, r1_2, x2, y2, r2_2, x3, y3, r3_2)
                fyp = eval_field(x, y + eps, x1, y1, r1_2, x2, y2, r2_2, x3, y3, r3_2)
                nx = -(fxp - fld)
                ny = -(fyp - fld)
                nlen = math.hypot(nx, ny)
                if nlen > 1e-6:
                    # Virtual top-left light vector (-0.65, -0.76)
                    ndotl = max(0.0, (-0.65 * nx - 0.76 * ny) / nlen)
                    rim = _smoothstep(0.55, 1.35, fld) * (1.0 - _smoothstep(1.90, 2.95, fld))
                    spec = (ndotl ** 2.0) * rim * 0.36
                else:
                    spec = 0.0
                core_glow = _smoothstep(2.15, 4.30, fld) * 0.24
                val = 0.84 * body + spec + core_glow
                row[x] = _quantize(val, gamma=1.04)
        grids.append(g)

    return ("metaball_bridge.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 9. CRT oscilloscope Lissajous knot
# ---------------------------------------------------------------------------
def make_lissajous_scope() -> tuple[str, list[list[list[int]]], int]:
    """Classic CRT oscilloscope 3:2 Lissajous knot slowly morphing phase
    (delta sweeps 0..2pi) with additive phosphor persistence, soft bloom halo,
    and a blazing beam head across all 16 grayscale levels."""
    n_frames = 124
    duration_ms = 26  # ~3.22 s relaxed authentic scope sweep
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5
    ax = 19.6
    ay = 4.45
    trail_samples = 152
    beam_loops = 4
    trail_span = TAU * 1.20

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        delta = TAU * t
        u_head = TAU * beam_loops * t
        buf = _blank_buf()

        # Subtle CRT graticule dots along center axes
        for gx in range(2, COLS, 4):
            if buf[5][gx] < 0.065:
                buf[5][gx] = 0.065
        for gy in (1, 3, 7, 9):
            if buf[gy][21] < 0.065:
                buf[gy][21] = 0.065

        # Additive decaying phosphor ribbon (crossings flare naturally like a real CRT)
        prev_x = cx + ax * math.sin(3.0 * (u_head - trail_span) + delta)
        prev_y = cy + ay * math.sin(2.0 * (u_head - trail_span))
        for s in range(1, trail_samples + 1):
            frac = s / float(trail_samples)
            u = u_head - trail_span * (1.0 - frac)
            px = cx + ax * math.sin(3.0 * u + delta)
            py = cy + ay * math.sin(2.0 * u)
            decay = math.exp(-3.1 * (1.0 - frac))
            core_val = (0.10 + 0.72 * decay) * 0.58
            halo_val = (0.04 + 0.24 * decay) * 0.42
            thick = 0.78 + 0.34 * frac
            _draw_segment_soft(buf, prev_x, prev_y, px, py, halo_val, thickness=thick + 0.65, power=2.0, additive=True)
            _draw_segment_soft(buf, prev_x, prev_y, px, py, core_val, thickness=thick, power=1.35, additive=False)
            prev_x = px
            prev_y = py

        # Bright leading ribbon right behind the beam head
        for k in range(1, 10):
            u = u_head - 0.045 * k
            px = cx + ax * math.sin(3.0 * u + delta)
            py = cy + ay * math.sin(2.0 * u)
            _splat_soft(buf, px, py, 0.90 - 0.032 * k, radius=1.08, falloff=1.6)

        # Blazing CRT beam head bloom
        hx = cx + ax * math.sin(3.0 * u_head + delta)
        hy = cy + ay * math.sin(2.0 * u_head)
        _splat_add(buf, hx, hy, 0.72, radius=2.35, falloff=2.2)
        _splat_soft(buf, hx, hy, 1.25, radius=1.18, falloff=1.5)

        grids.append(_buf_to_grid(buf, lo=0.06, hi=0.88, gamma=0.92, tonemap_k=2.0))

    return ("lissajous_scope.gif", grids, duration_ms)


# ---------------------------------------------------------------------------
# 10. 4-way mirrored demoscene kaleidoscope
# ---------------------------------------------------------------------------
def make_kaleidoscope() -> tuple[str, list[list[list[int]]], int]:
    """Crisp 4-way mirrored radial demoscene kaleidoscope with rotating layered
    diamond and lotus petal patterns shimmering continuously across 0..15."""
    n_frames = 124
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = TAU * f / n_frames
        g = blank_grid()
        for y in range(ROWS):
            ady = abs(y - cy)
            row = g[y]
            for x in range(COLS):
                adx = abs(x - cx)
                r = math.hypot(adx, ady)
                theta = math.atan2(ady, adx)
                diamond = adx * 0.72 + ady * 1.18

                petals = math.cos(6.0 * theta + 2.0 * math.sin(t))
                chevrons = math.cos(diamond * 1.25 - 2.0 * t)
                rings = math.cos(r * 1.10 - 2.0 * t + 0.9 * petals)
                star = math.cos(4.0 * theta - r * 0.45 + t)

                raw = 0.36 * rings + 0.28 * chevrons + 0.22 * petals + 0.16 * star
                # Smooth continuous core radiance boost
                core = 0.30 * math.exp(-(r * r) / 7.5) * (0.65 + 0.35 * math.cos(r * 1.4 - t))
                # Normalize interference pattern cleanly into [0, 1] with S-curve brilliance
                lin = (raw + 0.78) / 1.56 + core
                val = _smoothstep(0.09, 1.00, lin)
                row[x] = _quantize(val, gamma=1.08)
        grids.append(g)

    return ("kaleidoscope.gif", grids, TARGET_MS)


GENERATORS = (
    make_mandelbrot_zoom,
    make_boids_flock,
    make_reaction_diffusion,
    make_voronoi_cells,
    make_fourier_epicycles,
    make_rotating_cube,
    make_spiral_galaxy,
    make_metaball_bridge,
    make_lissajous_scope,
    make_kaleidoscope,
)
