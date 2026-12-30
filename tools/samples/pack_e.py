"""Pack E: Math, Fractals & Demoscene — 10 silky-smooth 58 FPS (17 ms/frame)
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
TAU = 2.0 * math.pi


def blank_grid() -> list[list[int]]:
    """Return an 11x44 grid filled with 0s (grid[y][x])."""
    return [[0] * COLS for _ in range(ROWS)]


def _set_max(grid: list[list[int]], x: int, y: int, val: int) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > grid[y][x]:
        grid[y][x] = val


def _splat_soft(
    buf: list[list[float]],
    px: float,
    py: float,
    intensity: float,
    radius: float = 1.15,
) -> None:
    """Add a smooth radial glow splat into a float intensity buffer."""
    x0 = max(0, int(math.floor(px - radius)))
    x1 = min(COLS - 1, int(math.ceil(px + radius)))
    y0 = max(0, int(math.floor(py - radius)))
    y1 = min(ROWS - 1, int(math.ceil(py + radius)))
    inv_r2 = 1.0 / (radius * radius)
    for y in range(y0, y1 + 1):
        dy = y - py
        row = buf[y]
        for x in range(x0, x1 + 1):
            dx = x - px
            d2 = (dx * dx + dy * dy) * inv_r2
            if d2 < 1.0:
                w = (1.0 - d2)
                val = intensity * w * w
                if val > row[x]:
                    row[x] = val


def _draw_segment_soft(
    buf: list[list[float]],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    intensity: float,
    thickness: float = 0.85,
) -> None:
    """Draw a smooth anti-aliased line segment into a float buffer (max blend)."""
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
                val = intensity * (1.0 - d * inv_t)
                if val > row[x]:
                    row[x] = val


def _buf_to_grid(
    buf: list[list[float]],
    t1: float = 0.22,
    t2: float = 0.52,
    t3: float = 0.82,
) -> list[list[int]]:
    g = blank_grid()
    for y in range(ROWS):
        src = buf[y]
        dst = g[y]
        for x in range(COLS):
            v = src[x]
            if v >= t3:
                dst[x] = 3
            elif v >= t2:
                dst[x] = 2
            elif v >= t1:
                dst[x] = 1
    return g


def _clamp_level(v: int) -> int:
    if v <= 0:
        return 0
    if v >= 3:
        return 3
    return v


# ---------------------------------------------------------------------------
# 1. Mandelbrot / Julia morph zoom
# ---------------------------------------------------------------------------
def make_mandelbrot_zoom() -> tuple[str, list[list[list[int]]], int]:
    """Smoothly breathing/zooming Julia set morph (c = 0.7885 * exp(i*theta))
    with smooth escape-time contour shading and 2x2 supersampling."""
    n_frames = 200
    max_iter = 34
    bailout2 = 25.0
    log_bailout = math.log(5.0)
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5
    sub_offsets = ((-0.25, -0.25), (0.25, -0.25), (-0.25, 0.25), (0.25, 0.25))

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        theta = TAU * f / n_frames
        cr = 0.7885 * math.cos(theta)
        ci = 0.7885 * math.sin(theta)

        # Gentle breathing zoom and subtle orbital pan so filaments fill 44x11
        zoom = 1.05 + 0.36 * math.sin(theta)
        step = 0.140 / zoom
        pan_x = 0.18 * math.cos(theta)
        pan_y = 0.06 * math.sin(2.0 * theta)
        # Continuous traveling contour phase prevents static frames near theta=0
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
                    n = 0
                    while n < max_iter:
                        zr2 = zr * zr
                        zi2 = zi * zi
                        if zr2 + zi2 > bailout2:
                            break
                        zi = 2.0 * zr * zi + ci
                        zr = zr2 - zi2 + cr
                        n += 1
                    if n >= max_iter:
                        # Interior glowing core accent
                        r0 = math.hypot(zr0, zi0)
                        val = 0.92 if r0 < 0.28 else 0.0
                    else:
                        r = math.sqrt(zr * zr + zi * zi)
                        nu = n + 1.0 - math.log(max(1e-6, math.log(max(1.0001, r)) / log_bailout)) / math.log(2.0)
                        # Always produce rich escape-time contour bands, even in Cantor regimes near theta=0
                        nu_pos = max(0.0, nu)
                        wave = 0.5 + 0.5 * math.sin(nu_pos * 1.45 - phase_shift)
                        if nu_pos > 12.0:
                            val = 0.82 + 0.18 * wave
                        else:
                            # Radial envelope ensures frame 0 shows crisp concentric fractal ripples
                            rad_fade = max(0.0, 1.0 - math.hypot(dx_base, dy_base) * 0.36)
                            base = max(min(1.0, nu_pos / 6.0), 0.72 * rad_fade)
                            val = base * (0.24 + 0.76 * wave)
                    acc += val
                avg = acc * 0.25
                if avg >= 0.72:
                    row[x] = 3
                elif avg >= 0.45:
                    row[x] = 2
                elif avg >= 0.21:
                    row[x] = 1
        grids.append(g)

    return ("mandelbrot_zoom.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 2. Boids murmuration
# ---------------------------------------------------------------------------
def make_boids_flock() -> tuple[str, list[list[list[int]]], int]:
    """Periodic murmuration of 14 glowing boids with separation/alignment
    relaxation and smooth phosphor trails fading 3 -> 2 -> 1."""
    rng = random.Random(502)
    n_frames = 180
    n_boids = 14

    # Seed periodic individual parameters around two weaving flock leaders
    params = []
    for i in range(n_boids):
        params.append((
            i % 2,                              # sub-flock leader index
            rng.uniform(0.0, TAU),              # phase offset
            rng.uniform(-4.5, 4.5),             # x orbit radius
            rng.uniform(1.1, 2.8),              # y orbit radius
            rng.choice((1, 2)),                 # x harmonic
            rng.choice((1, 2, 3)),              # y harmonic
            rng.uniform(0.0, TAU),              # y phase
        ))

    # Build base periodic trajectories (n_frames x n_boids)
    pos_x = [[0.0] * n_boids for _ in range(n_frames)]
    pos_y = [[0.0] * n_boids for _ in range(n_frames)]
    for f in range(n_frames):
        t = TAU * f / n_frames
        # Two sweeping figure-8 leader paths across the full 44x11 canvas
        l0x = 21.5 + 16.5 * math.sin(t)
        l0y = 5.0 + 2.6 * math.sin(2.0 * t)
        l1x = 21.5 + 16.5 * math.sin(t + math.pi * 0.85)
        l1y = 5.0 + 2.6 * math.cos(2.0 * t + 0.4)
        for i, (flock, ph, rx, ry, hx, hy, py_ph) in enumerate(params):
            lx, ly = (l0x, l0y) if flock == 0 else (l1x, l1y)
            px = lx + rx * math.cos(hx * t + ph) + 1.8 * math.sin(t + i)
            py = ly + ry * math.sin(hy * t + py_ph)
            pos_x[f][i] = max(0.8, min(COLS - 1.8, px))
            pos_y[f][i] = max(0.5, min(ROWS - 1.5, py))

    # Circular boid-like separation + alignment + cohesion relaxation (keeps loop 100% seamless)
    min_sep = 2.6
    for _ in range(3):
        nx = [[0.0] * n_boids for _ in range(n_frames)]
        ny = [[0.0] * n_boids for _ in range(n_frames)]
        for f in range(n_frames):
            fm = (f - 1) % n_frames
            fp = (f + 1) % n_frames
            # Flock centroid
            cx_f = sum(pos_x[f]) / n_boids
            cy_f = sum(pos_y[f]) / n_boids
            for i in range(n_boids):
                xi = pos_x[f][i]
                yi = pos_y[f][i]
                # Temporal smoothing (alignment feel)
                sx = 0.25 * (pos_x[fm][i] + pos_x[fp][i]) + 0.5 * xi
                sy = 0.25 * (pos_y[fm][i] + pos_y[fp][i]) + 0.5 * yi
                # Separation push from close neighbors (aspect-weighted y slightly)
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
                # Gentle cohesion
                coh_x = (cx_f - xi) * 0.012
                coh_y = (cy_f - yi) * 0.012
                nx[f][i] = max(0.8, min(COLS - 1.8, sx + rep_x + coh_x))
                ny[f][i] = max(0.4, min(ROWS - 1.4, sy + rep_y + coh_y))
        pos_x, pos_y = nx, ny

    # Render boids with smooth fading phosphor trails
    trail_len = 13
    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        buf = [[0.0] * COLS for _ in range(ROWS)]
        for i in range(n_boids):
            for age in range(trail_len, -1, -1):
                ff = (f - age) % n_frames
                px = pos_x[ff][i]
                py = pos_y[ff][i]
                if age == 0:
                    _splat_soft(buf, px, py, 1.0, radius=1.05)
                else:
                    fade = (1.0 - age / (trail_len + 1.0)) ** 1.08
                    val = 0.86 * fade
                    rad = 1.02 if age <= 5 else 0.82
                    _splat_soft(buf, px, py, val, radius=rad)
            # Crisp guaranteed head pixel
            hx = int(round(pos_x[f][i]))
            hy = int(round(pos_y[f][i]))
            if 0 <= hx < COLS and 0 <= hy < ROWS:
                buf[hy][hx] = 1.0
        grids.append(_buf_to_grid(buf, t1=0.14, t2=0.38, t3=0.80))

    return ("boids_flock.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 3. Reaction-diffusion Turing bands
# ---------------------------------------------------------------------------
def make_reaction_diffusion() -> tuple[str, list[list[list[int]]], int]:
    """Organic pulsing Turing-like wave bands and morphing cellular contour
    field cycling seamlessly across all 4 brightness levels."""
    n_frames = 180
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5

    # Incommensurate spatial wavevectors with integer loop frequencies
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
                # Smooth periodic domain warp mimics fluid advection of Turing ridges
                wx = dx + 1.9 * math.sin(0.24 * dy + t) + 1.2 * math.cos(0.17 * dx - 2.0 * t)
                wy = dy + 1.7 * math.cos(0.21 * dx - t) + 1.0 * math.sin(0.29 * dy + 2.0 * t)

                field = 0.0
                for kx, ky, freq, ph in modes:
                    field += math.cos(kx * wx + ky * wy + freq * t + ph)
                field /= len(modes)

                # Sharpen into crisp organic reaction-diffusion labyrinth ridges
                ridge = 1.0 - abs(field)
                # Subtle breathing cellular spots modulation
                spot = 0.5 + 0.5 * math.sin(0.32 * wx + 0.38 * wy - t)
                v = 0.78 * (ridge * ridge) + 0.22 * spot * ridge

                # Thresholds give crisp bright crests (3), mid walls (2), substrate (1), troughs (0)
                if v >= 0.78:
                    row[x] = 3
                elif v >= 0.56:
                    row[x] = 2
                elif v >= 0.34:
                    row[x] = 1
        grids.append(g)

    return ("reaction_diffusion.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 4. Voronoi stained-glass cells
# ---------------------------------------------------------------------------
def make_voronoi_cells() -> tuple[str, list[list[list[int]]], int]:
    """Orbiting seed points forming shifting stained-glass Voronoi cells with
    crisp bright borders (3) and glowing centers fading smoothly across 2->1->0."""
    rng = random.Random(504)
    n_frames = 180
    n_seeds = 9

    seeds_spec = []
    # Spread anchors across the wide 44x11 display for balanced cells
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
            # Keep seeds softly inside canvas bounds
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
                if edge < 0.62:
                    # Crisp bright stained-glass cell border
                    row[x] = 3
                elif d1 < 0.82:
                    # Glowing seed nucleus
                    row[x] = 3 if best_pulse > 0.35 else 2
                else:
                    # Smooth interior falloff fading deeply across 2 -> 1 -> 0
                    norm = d1 / max(0.8, d2)
                    glow = (1.0 - norm) * (0.68 + 0.32 * best_pulse)
                    if glow > 0.44:
                        row[x] = 2
                    elif glow > 0.24:
                        row[x] = 1
        grids.append(g)

    return ("voronoi_cells.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 5. Fourier epicycles drawing a live scrolling harmonic wave
# ---------------------------------------------------------------------------
def make_fourier_epicycles() -> tuple[str, list[list[list[int]]], int]:
    """Spinning odd-harmonic Fourier epicycle stack on the left projecting a
    glowing continuous square-ish wave across the badge with phosphor decay."""
    n_frames = 240
    cx = 6.2
    cy = 5.0
    # Classic Fourier odd harmonics (k, amplitude) scaled to fit cleanly in 11 rows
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

    # Precompute full-cycle y trace (2 full waves per loop for crisp flowing motion)
    n_cycles = 2
    wave_y_vals = [eval_epicycles(TAU * n_cycles * f / n_frames)[2] for f in range(n_frames)]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        angle = TAU * n_cycles * f / n_frames
        joints, pen_x, pen_y = eval_epicycles(angle)
        buf = [[0.0] * COLS for _ in range(ROWS)]

        # 1. Faint rotating epicycle circle rings (level 1)
        for jx, jy, r in joints:
            steps = max(20, int(math.ceil(TAU * r * 2.5)))
            for s in range(steps):
                a = TAU * s / steps
                px = jx + r * math.cos(a)
                py = jy + r * math.sin(a)
                ix = int(round(px))
                iy = int(round(py))
                if 0 <= ix < wave_x0 and 0 <= iy < ROWS:
                    if buf[iy][ix] < 0.24:
                        buf[iy][ix] = 0.24

        # 2. Rotating vector arms connecting joints -> pen tip
        pts = [(jx, jy) for jx, jy, _ in joints] + [(pen_x, pen_y)]
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            arm_lvl = 0.68 if i == len(pts) - 2 else 0.48
            _draw_segment_soft(buf, x0, y0, x1, y1, arm_lvl, thickness=0.78)
            # Joint pivot accent
            ix, iy = int(round(x0)), int(round(y0))
            if 0 <= ix < COLS and 0 <= iy < ROWS and buf[iy][ix] < 0.66:
                buf[iy][ix] = 0.66

        # 3. Horizontal projection beam from pen tip to the wave writing head
        _draw_segment_soft(buf, pen_x, pen_y, float(wave_x0), pen_y, 0.36, thickness=0.62)
        px_start = max(int(math.ceil(pen_x)) + 1, 0)
        py_beam = int(round(pen_y))
        if 0 <= py_beam < ROWS:
            for bx in range(px_start, wave_x0):
                if (bx + f) % 2 == 0 and buf[py_beam][bx] < 0.32:
                    buf[py_beam][bx] = 0.32

        # 4. Continuous scrolling Fourier wave with smooth phosphor decay (3 -> 2 -> 1)
        prev_wx = float(wave_x0)
        prev_wy = pen_y
        for dx in range(1, wave_len):
            wx = float(wave_x0 + dx)
            # Sample past frames for ~2.5 crisp visible cycles across the badge
            src_idx = (f - int(round(dx * 5.2))) % n_frames
            wy = wave_y_vals[src_idx]
            age_frac = dx / float(wave_len - 1)
            fade = (1.0 - age_frac) ** 0.72
            intensity = 0.25 + 0.70 * fade
            _draw_segment_soft(buf, prev_wx, prev_wy, wx, wy, intensity, thickness=0.92)
            prev_wx = wx
            prev_wy = wy

        # 5. Blazing pen tip on the epicycle arm AND blazing write head at wave_x0
        _splat_soft(buf, pen_x, pen_y, 1.0, radius=1.15)
        _splat_soft(buf, float(wave_x0), pen_y, 1.0, radius=1.25)
        for hx, hy in ((int(round(pen_x)), int(round(pen_y))), (wave_x0, int(round(pen_y)))):
            if 0 <= hx < COLS and 0 <= hy < ROWS:
                buf[hy][hx] = 1.0

        grids.append(_buf_to_grid(buf, t1=0.17, t2=0.43, t3=0.78))

    return ("fourier_epicycles.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 6. True 3D perspective depth-cued rotating cube
# ---------------------------------------------------------------------------
def make_rotating_cube() -> tuple[str, list[list[list[int]]], int]:
    """True 3D perspective wireframe rotating cube spinning smoothly around two
    axes with depth-cued edges (front 3, mid 2, back 1) plus a pulsing core."""
    n_frames = 180
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5

    # Unit cube vertices and 12 edges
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

    # Small inner nested diamond/octahedron for extra 3D depth delight
    inner_verts = (
        (0.45, 0.0, 0.0),
        (-0.45, 0.0, 0.0),
        (0.0, 0.45, 0.0),
        (0.0, -0.45, 0.0),
        (0.0, 0.0, 0.45),
        (0.0, 0.0, -0.45),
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
        # Rotate Y
        x1 = x * cos_y + z * sin_y
        z1 = -x * sin_y + z * cos_y
        # Rotate X
        y2 = y * cos_x - z1 * sin_x
        z2 = y * sin_x + z1 * cos_x
        # Perspective projection
        cam_z = 3.5
        persp = 9.8 / (cam_z - z2)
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
        for y in range(min_y, max_y + 1):
            py = y - y0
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
                    # Map depth z in [-1.73, +1.73] to brightness cue
                    depth_norm = max(0.0, min(1.0, (z + 1.45) / 2.8))
                    # Subtle anti-aliasing feather keeps edges smooth across frames
                    aa = min(1.0, (thickness - d) * 2.1)
                    val = intensity_scale * (0.24 + 0.76 * depth_norm) * (0.55 + 0.45 * aa)
                    if val > i_buf[y][x] or (z > z_buf[y][x] and val > i_buf[y][x] * 0.85):
                        if val > i_buf[y][x]:
                            i_buf[y][x] = val
                        if z > z_buf[y][x]:
                            z_buf[y][x] = z

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = TAU * f / n_frames
        # Initial diagonal tilt guarantees unmistakable 3D perspective on every frame (incl. f=0)
        ax = 0.58 + t          # 1 full X tumble per loop
        ay = 0.46 + 2.0 * t    # 2 full Y spins per loop
        cos_x, sin_x = math.cos(ax), math.sin(ax)
        cos_y, sin_y = math.cos(ay), math.sin(ay)
        # Gentle horizontal float so the wide 44x11 display breathes gracefully
        ox = 5.5 * math.sin(t)

        z_buf = [[-99.0] * COLS for _ in range(ROWS)]
        i_buf = [[0.0] * COLS for _ in range(ROWS)]

        # Subtle glowing inner octahedron counter-rotating slowly
        icos_x, isin_x = math.cos(-ax), math.sin(-ax)
        icos_y, isin_y = math.cos(t), math.sin(t)
        ipts = [xform(v, icos_x, isin_x, icos_y, isin_y, ox) for v in inner_verts]
        for a, b in inner_edges:
            raster_edge_z(z_buf, i_buf, ipts[a], ipts[b], intensity_scale=0.52, thickness=0.68)

        # Outer hero cube
        pts = [xform(v, cos_x, sin_x, cos_y, sin_y, ox) for v in verts]
        # Draw back-to-front by average edge depth
        ordered = sorted(edges, key=lambda e: 0.5 * (pts[e[0]][2] + pts[e[1]][2]))
        for a, b in ordered:
            raster_edge_z(z_buf, i_buf, pts[a], pts[b], intensity_scale=1.08, thickness=0.82)

        # Emphasize cube vertices with crisp depth-cued dots
        for sx, sy, sz in pts:
            depth_norm = max(0.0, min(1.0, (sz + 1.45) / 2.8))
            v_lvl = 0.32 + 0.72 * depth_norm
            _splat_soft(i_buf, sx, sy, v_lvl, radius=0.92)

        # Faint distant reference frame corners (gives great sense of space)
        for px, py in ((1, 1), (COLS - 2, 1), (1, ROWS - 2), (COLS - 2, ROWS - 2)):
            if i_buf[py][px] < 0.22:
                i_buf[py][px] = 0.22

        grids.append(_buf_to_grid(i_buf, t1=0.18, t2=0.49, t3=0.78))

    return ("rotating_cube.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 7. Sweeping 3D-tilted barred spiral galaxy
# ---------------------------------------------------------------------------
def make_spiral_galaxy() -> tuple[str, list[list[list[int]]], int]:
    """3D-tilted barred spiral galaxy rotating gracefully with a blazing core (3),
    glowing logarithmic spiral arms (2), and twinkling outer dust stars (1)."""
    rng = random.Random(507)
    n_frames = 200
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5
    tilt = 0.265  # Vertical squash factor (~75 deg inclination fits 44x11 gorgeously)
    cos_inc = math.cos(0.10)
    sin_inc = math.sin(0.10)

    # Pre-generate deterministic star field inside the rotating galactic disk
    arm_stars = []
    for arm in range(2):
        arm_offset = arm * math.pi
        for _ in range(72):
            u = rng.uniform(0.08, 1.0)
            r = 2.2 + 17.5 * u
            # Logarithmic spiral winding
            phi = arm_offset + 2.85 * math.log(1.0 + u * 2.5) + rng.gauss(0.0, 0.26 + 0.14 * u)
            base_b = (1.0 - 0.65 * u) * rng.uniform(0.65, 1.08)
            tw_ph = rng.uniform(0.0, TAU)
            tw_fr = rng.choice((1, 2, 3))
            arm_stars.append((r, phi, base_b, tw_ph, tw_fr))

    dust_stars = []
    for _ in range(44):
        r = rng.uniform(6.0, 21.5)
        phi = rng.uniform(0.0, TAU)
        tw_ph = rng.uniform(0.0, TAU)
        tw_fr = rng.choice((1, 2, 3))
        dust_stars.append((r, phi, tw_ph, tw_fr))

    # Fixed distant background stars (subtle twinkle)
    bg_stars = [
        (rng.uniform(0.0, COLS - 1), rng.uniform(0.0, ROWS - 1), rng.uniform(0.0, TAU), rng.choice((1, 2)))
        for _ in range(16)
    ]

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = TAU * f / n_frames
        spin = t  # One full majestic rotation per seamless loop
        buf = [[0.0] * COLS for _ in range(ROWS)]

        # 1. Background faint twinkling stars
        for sx, sy, ph, fr in bg_stars:
            tw = 0.5 + 0.5 * math.sin(fr * t + ph)
            if tw > 0.35:
                ix, iy = int(round(sx)), int(round(sy))
                if 0 <= ix < COLS and 0 <= iy < ROWS and buf[iy][ix] < 0.25:
                    buf[iy][ix] = 0.25

        # 2. Continuous volumetric spiral arm field + barred core glow
        for y in range(ROWS):
            py = y - cy
            for x in range(COLS):
                px = x - cx
                # Slight diagonal galaxy position angle
                gx = px * cos_inc + py * sin_inc
                gy = (-px * sin_inc + py * cos_inc) / tilt
                r = math.hypot(gx, gy)
                if r > 21.5:
                    continue
                ang = math.atan2(gy, gx) - spin

                # Blazing elliptical barred core
                bar_x = gx * math.cos(-spin) - gy * math.sin(-spin)
                bar_y = gx * math.sin(-spin) + gy * math.cos(-spin)
                core = math.exp(-(r * r) / 14.5)
                bar = 0.78 * math.exp(-((bar_x / 5.4) ** 2 + (bar_y / 1.9) ** 2))

                # Two logarithmic spiral arms
                log_r = math.log(1.0 + max(0.0, r - 1.8) / 6.2)
                spiral_phase = 2.0 * (ang - 2.85 * log_r)
                arm_val = max(0.0, math.cos(spiral_phase)) ** 2.0
                arm_env = math.exp(-((r - 2.2) / 13.5) ** 2) * (1.0 - math.exp(-(r / 1.9) ** 2))
                # Soft outer glow
                glow = max(core, bar, arm_val * arm_env * 0.92)
                if glow > buf[y][x]:
                    buf[y][x] = glow

        # 3. Rotating spiral arm star knots
        for r, phi, base_b, tw_ph, tw_fr in arm_stars:
            a = phi + spin
            gx = r * math.cos(a)
            gy = r * math.sin(a) * tilt
            sx = cx + gx * cos_inc - gy * sin_inc
            sy = cy + gx * sin_inc + gy * cos_inc
            tw = 0.72 + 0.28 * math.sin(tw_fr * t + tw_ph)
            _splat_soft(buf, sx, sy, base_b * tw, radius=0.82)

        # 4. Outer dust stars twinkling softly
        for r, phi, tw_ph, tw_fr in dust_stars:
            a = phi + spin * 1.0  # rigid frame for seamless 1-loop wrap
            gx = r * math.cos(a)
            gy = r * math.sin(a) * tilt
            sx = cx + gx * cos_inc - gy * sin_inc
            sy = cy + gx * sin_inc + gy * cos_inc
            tw = 0.5 + 0.5 * math.sin(tw_fr * t + tw_ph)
            if tw > 0.28:
                ix, iy = int(round(sx)), int(round(sy))
                if 0 <= ix < COLS and 0 <= iy < ROWS:
                    val = 0.22 + 0.34 * tw
                    if val > buf[iy][ix]:
                        buf[iy][ix] = val

        # Ensure blazing white galactic nucleus center pixel
        buf[int(round(cy))][int(round(cx))] = 1.0
        grids.append(_buf_to_grid(buf, t1=0.16, t2=0.40, t3=0.68))

    return ("spiral_galaxy.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 8. Liquid metaball bridge
# ---------------------------------------------------------------------------
def make_metaball_bridge() -> tuple[str, list[list[list[int]]], int]:
    """Two large pulsing spheres slowly approaching, stretching a glowing liquid
    bridge, merging into one blazing orb, and separating seamlessly."""
    n_frames = 180
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = TAU * f / n_frames
        # Approach, hold merge briefly, then pull apart smoothly
        sep = 8.8 + 7.2 * math.cos(t)
        # Continuous lively breathing radius pulsation (avoids static frames at turning points)
        r1 = 3.75 + 0.58 * math.sin(2.0 * t + 0.3)
        r2 = 3.75 + 0.58 * math.sin(2.0 * t + math.pi + 0.3)
        # Subtle vertical undulation gives liquid buoyancy feel
        x1 = cx - sep * 0.5
        y1 = cy + 0.72 * math.sin(t + 0.4)
        x2 = cx + sep * 0.5
        y2 = cy - 0.72 * math.sin(t + 0.4)
        # Small glowing catalyst droplet orbiting through the liquid bridge
        r3 = 1.65 + 0.32 * math.sin(3.0 * t)
        x3 = cx + 6.4 * math.sin(2.0 * t)
        y3 = cy + 2.8 * math.cos(2.0 * t)

        r1_2 = r1 * r1
        r2_2 = r2 * r2
        r3_2 = r3 * r3

        g = blank_grid()
        for y in range(ROWS):
            dy1 = y - y1
            dy2 = y - y2
            dy3 = y - y3
            dy1_2 = dy1 * dy1
            dy2_2 = dy2 * dy2
            dy3_2 = dy3 * dy3
            row = g[y]
            for x in range(COLS):
                dx1 = x - x1
                dx2 = x - x2
                dx3 = x - x3
                field = (
                    r1_2 / (dx1 * dx1 + dy1_2 + 0.65)
                    + r2_2 / (dx2 * dx2 + dy2_2 + 0.65)
                    + r3_2 / (dx3 * dx3 + dy3_2 + 0.75)
                )
                if field >= 1.85:
                    row[x] = 3
                elif field >= 1.12:
                    row[x] = 2
                elif field >= 0.70:
                    row[x] = 1
        grids.append(g)

    return ("metaball_bridge.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 9. CRT oscilloscope Lissajous knot
# ---------------------------------------------------------------------------
def make_lissajous_scope() -> tuple[str, list[list[list[int]]], int]:
    """Classic CRT oscilloscope 3:2 Lissajous knot slowly morphing phase
    (delta sweeps 0..2pi) with a blazing beam head (3) and phosphor ribbon."""
    n_frames = 240
    cx = (COLS - 1) * 0.5
    cy = (ROWS - 1) * 0.5
    ax = 19.6
    ay = 4.45
    trail_samples = 140
    beam_loops = 4       # Beam sweeps 4 times per loop while phase rotates 1x
    trail_span = TAU * 1.18

    grids: list[list[list[int]]] = []
    for f in range(n_frames):
        t = f / n_frames
        delta = TAU * t
        u_head = TAU * beam_loops * t
        buf = [[0.0] * COLS for _ in range(ROWS)]

        # Trace decaying phosphor ribbon along the morphing knot
        prev_x = cx + ax * math.sin(3.0 * (u_head - trail_span) + delta)
        prev_y = cy + ay * math.sin(2.0 * (u_head - trail_span))
        for s in range(1, trail_samples + 1):
            frac = s / float(trail_samples)  # 0 (tail) -> 1 (head)
            u = u_head - trail_span * (1.0 - frac)
            px = cx + ax * math.sin(3.0 * u + delta)
            py = cy + ay * math.sin(2.0 * u)
            # Smooth phosphor exponential decay: fresh ribbon=2, tail=1, head tip=3
            intensity = 0.19 + 0.72 * (frac ** 1.45)
            thick = 0.78 if frac < 0.72 else 0.94
            _draw_segment_soft(buf, prev_x, prev_y, px, py, intensity, thickness=thick)
            prev_x = px
            prev_y = py

        # Blazing beam head bloom
        hx = cx + ax * math.sin(3.0 * u_head + delta)
        hy = cy + ay * math.sin(2.0 * u_head)
        _splat_soft(buf, hx, hy, 1.0, radius=1.35)
        ihx, ihy = int(round(hx)), int(round(hy))
        if 0 <= ihx < COLS and 0 <= ihy < ROWS:
            buf[ihy][ihx] = 1.0

        # Ensure a bright crisp leading segment right behind the beam head
        for k in range(1, 10):
            u = u_head - 0.05 * k
            px = cx + ax * math.sin(3.0 * u + delta)
            py = cy + ay * math.sin(2.0 * u)
            _splat_soft(buf, px, py, 0.96 - 0.025 * k, radius=0.95)

        grids.append(_buf_to_grid(buf, t1=0.17, t2=0.42, t3=0.76))

    return ("lissajous_scope.gif", grids, TARGET_MS)


# ---------------------------------------------------------------------------
# 10. 4-way mirrored demoscene kaleidoscope
# ---------------------------------------------------------------------------
def make_kaleidoscope() -> tuple[str, list[list[list[int]]], int]:
    """Crisp 4-way mirrored radial demoscene kaleidoscope with rotating layered
    diamond and lotus petal patterns shimmering seamlessly across 0..3."""
    n_frames = 180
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
                # Isotropic polar coordinates in the mirrored first quadrant
                r = math.hypot(adx, ady)
                theta = math.atan2(ady, adx)
                # Manhattan diamond metric adds crisp geometric demoscene facets
                diamond = adx * 0.72 + ady * 1.18

                # Layered petal + diamond chevron + radial ripple interference
                petals = math.cos(6.0 * theta + 2.0 * math.sin(t))
                chevrons = math.cos(diamond * 1.25 - 2.0 * t)
                rings = math.cos(r * 1.10 - 2.0 * t + 0.9 * petals)
                star = math.cos(4.0 * theta - r * 0.45 + t)

                val = 0.38 * rings + 0.30 * chevrons + 0.22 * petals + 0.16 * star
                # Normalize & add crisp shimmering highlight at core and diamond ribs
                if r < 2.2:
                    val += 0.25 * math.cos(r * 1.5 - t)

                if val >= 0.42:
                    row[x] = 3
                elif val >= 0.10:
                    row[x] = 2
                elif val >= -0.24:
                    row[x] = 1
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
