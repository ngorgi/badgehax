"""Pack F: Whimsical, Music & Atmospheric 4-bit (16-level, 0..15) 44x11 animations.

Pure Python stdlib only (no numpy, no Pillow).

Exports:
  - ``COLS = 44``
  - ``ROWS = 11``
  - ``blank_grid()``
  - ``GENERATORS`` (tuple of 10 no-arg functions)

Each generator returns ``(filename, grids, duration_ms)`` where:
  - ``filename`` is a ``.gif`` name
  - ``grids`` has ``90 <= len(grids) <= 130`` frames of exact ``11x44`` grids
    containing ints strictly in ``0..15`` (true continuous 4-bit shading)
  - ``duration_ms`` is in ``17..28`` ms (preferring ``17`` ms; slightly higher
    only where a multi-beat loop benefits from an unhurried tempo)
  - All animations loop seamlessly, include both ``0`` and ``15``, and use
    at least 12 distinct grayscale levels (typically 15-16/16).
"""

from __future__ import annotations

import math
import random

COLS = 44
ROWS = 11
TAU = 2.0 * math.pi
DURATION_MS = 17


def blank_grid() -> list[list[int]]:
    """Return an 11x44 grid filled with 0s (grid[y][x])."""
    return [[0] * COLS for _ in range(ROWS)]


def _blank_buf() -> list[list[float]]:
    return [[0.0] * COLS for _ in range(ROWS)]


def _clamp01(v: float) -> float:
    if v <= 0.0:
        return 0.0
    if v >= 1.0:
        return 1.0
    return v


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    t = _clamp01((x - edge0) / (edge1 - edge0))
    return t * t * (3.0 - 2.0 * t)


def _set_max_f(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > buf[y][x]:
        buf[y][x] = val


def _add_f(buf: list[list[float]], x: int, y: int, val: float) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > 0.0:
        buf[y][x] += val


def _quantize16(
    buf: list[list[float]],
    gamma: float = 1.0,
    gain: float = 1.0,
) -> list[list[int]]:
    """Quantize a continuous float buffer in [0, 1] into 16-level ints (0..15)."""
    g = blank_grid()
    for y in range(ROWS):
        row_f = buf[y]
        row_i = g[y]
        for x in range(COLS):
            v = row_f[x] * gain
            if v <= 0.0:
                continue
            if v >= 1.0:
                row_i[x] = 63
            else:
                if gamma != 1.0:
                    v = v ** gamma
                q = int(round(v * 63.0))
                if q > 63:
                    q = 63
                elif q < 0:
                    q = 0
                row_i[x] = q
    return g


def _add_glow(buf: list[list[float]], cx: float, cy: float, amp: float, sigma: float) -> None:
    if amp <= 0.0 or sigma <= 0.0:
        return
    inv2s2 = 1.0 / (2.0 * sigma * sigma)
    r = int(math.ceil(sigma * 3.2))
    x0 = max(0, int(math.floor(cx)) - r)
    x1 = min(COLS - 1, int(math.ceil(cx)) + r)
    y0 = max(0, int(math.floor(cy)) - r)
    y1 = min(ROWS - 1, int(math.ceil(cy)) + r)
    for y in range(y0, y1 + 1):
        dy = y - cy
        dy2 = dy * dy
        row = buf[y]
        for x in range(x0, x1 + 1):
            dx = x - cx
            val = amp * math.exp(-(dx * dx + dy2) * inv2s2)
            if val > row[x]:
                row[x] = val


def _add_glow_sum(buf: list[list[float]], cx: float, cy: float, amp: float, sigma: float) -> None:
    if amp <= 0.0 or sigma <= 0.0:
        return
    inv2s2 = 1.0 / (2.0 * sigma * sigma)
    r = int(math.ceil(sigma * 3.2))
    x0 = max(0, int(math.floor(cx)) - r)
    x1 = min(COLS - 1, int(math.ceil(cx)) + r)
    y0 = max(0, int(math.floor(cy)) - r)
    y1 = min(ROWS - 1, int(math.ceil(cy)) + r)
    for y in range(y0, y1 + 1):
        dy = y - cy
        dy2 = dy * dy
        row = buf[y]
        for x in range(x0, x1 + 1):
            dx = x - cx
            row[x] += amp * math.exp(-(dx * dx + dy2) * inv2s2)


def _draw_segment(
    buf: list[list[float]],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    amp: float,
    width: float = 0.78,
    falloff: float = 1.65,
) -> None:
    """Stamp a smooth anti-aliased line segment into a float buffer using max."""
    if amp <= 0.0:
        return
    dx = x1 - x0
    dy = y1 - y0
    seg_len2 = dx * dx + dy * dy
    pad = int(math.ceil(width + 1.0))
    min_x = max(0, int(math.floor(min(x0, x1))) - pad)
    max_x = min(COLS - 1, int(math.ceil(max(x0, x1))) + pad)
    min_y = max(0, int(math.floor(min(y0, y1))) - pad)
    max_y = min(ROWS - 1, int(math.ceil(max(y0, y1))) + pad)
    for y in range(min_y, max_y + 1):
        row = buf[y]
        for x in range(min_x, max_x + 1):
            if seg_len2 < 1e-9:
                dist = math.hypot(x - x0, y - y0)
            else:
                t = _clamp01(((x - x0) * dx + (y - y0) * dy) / seg_len2)
                px = x0 + t * dx
                py = y0 + t * dy
                dist = math.hypot(x - px, y - py)
            if dist < width:
                v = amp * (1.0 - (dist / width) ** falloff)
                if v > row[x]:
                    row[x] = v


def _draw_segment_blend(
    buf: list[list[float]],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    amp0: float,
    amp1: float,
    width: float = 0.78,
    falloff: float = 1.65,
) -> None:
    """Anti-aliased segment with linear brightness interpolation from amp0 to amp1."""
    if amp0 <= 0.0 and amp1 <= 0.0:
        return
    dx = x1 - x0
    dy = y1 - y0
    seg_len2 = dx * dx + dy * dy
    pad = int(math.ceil(width + 1.0))
    min_x = max(0, int(math.floor(min(x0, x1))) - pad)
    max_x = min(COLS - 1, int(math.ceil(max(x0, x1))) + pad)
    min_y = max(0, int(math.floor(min(y0, y1))) - pad)
    max_y = min(ROWS - 1, int(math.ceil(max(y0, y1))) + pad)
    for y in range(min_y, max_y + 1):
        row = buf[y]
        for x in range(min_x, max_x + 1):
            if seg_len2 < 1e-9:
                t = 0.0
                dist = math.hypot(x - x0, y - y0)
            else:
                t = _clamp01(((x - x0) * dx + (y - y0) * dy) / seg_len2)
                px = x0 + t * dx
                py = y0 + t * dy
                dist = math.hypot(x - px, y - py)
            if dist < width:
                a = amp0 + (amp1 - amp0) * t
                v = a * (1.0 - (dist / width) ** falloff)
                if v > row[x]:
                    row[x] = v


# ---------------------------------------------------------------------------
# 1. Train Tunnel
# ---------------------------------------------------------------------------
def make_train_tunnel() -> tuple[str, list[list[list[int]]], int]:
    """Glowing express train with lit windows, volumetric headlight cone, and soft steam."""
    rng = random.Random(601)
    n_frames = 128
    delay_ms = 24  # ~3.07 s seamless crossing

    stars = [
        (rng.uniform(4.0, 39.5), rng.uniform(0.0, 2.4), rng.choice((1, 2)), rng.uniform(0.0, TAU), rng.uniform(0.65, 1.0))
        for _ in range(11)
    ]

    head_start = -12.0
    head_end = 73.0
    span = head_end - head_start

    # Deterministic billowing steam puffs along the loop
    puffs = []
    n_puffs = 18
    for i in range(n_puffs):
        spawn_f = (i * n_frames) / n_puffs
        life = rng.uniform(26.0, 36.0)
        rise_v = rng.uniform(0.11, 0.16)
        drift_v = rng.uniform(0.07, 0.14)
        wobble_p = rng.uniform(0.0, TAU)
        puffs.append((spawn_f, life, rise_v, drift_v, wobble_p))

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        buf = _blank_buf()
        theta = TAU * f / n_frames
        head_x = head_start + span * (f / n_frames)

        # Twinkling distant stars in open sky (continuous smooth brightness)
        for sx, sy, mult, phase, peak in stars:
            tw = 0.5 + 0.5 * math.sin(theta * mult + phase)
            amp = peak * (0.06 + 0.92 * (tw ** 2.2))
            if 2.8 <= sx <= 40.5 and 0.0 <= sy <= 3.0:
                _add_glow(buf, sx, sy, amp, 0.52)

        # Rail track and ties with subtle metallic depth
        for x in range(COLS):
            _set_max_f(buf, x, 9, 0.22)
            tie = 0.16 if x % 3 == 0 else (0.07 if x % 3 == 1 else 0.0)
            if tie > 0.0:
                _set_max_f(buf, x, 10, tie)

        # Soft volumetric headlight cone projecting right from lamp at (head_x + 0.5, 6.2)
        lamp_x = head_x + 0.5
        lamp_y = 6.2
        cone_len = 15.5
        for y in range(2, 11):
            for x in range(max(2, int(math.floor(lamp_x - 0.5))), min(COLS - 2, int(math.ceil(lamp_x + cone_len)))):
                dx = x - lamp_x
                if dx < -0.2 or dx > cone_len:
                    continue
                dx_c = max(0.0, dx)
                dy = abs(y - lamp_y)
                cone_half = 0.72 + 0.27 * dx_c
                if dy <= cone_half + 0.8:
                    radial = _clamp01(1.0 - dy / (cone_half + 0.8)) ** 1.35
                    dist_f = _clamp01(1.0 - dx_c / cone_len) ** 1.25
                    val = 1.05 * dist_f * radial
                    if y == 9:
                        val = max(val, 0.22 + 0.78 * _clamp01(1.0 - dx_c / 12.0))
                    elif y == 10:
                        val *= 0.62
                    _set_max_f(buf, x, y, val)

        # Gentle warm glow around the lamp lens itself
        if 1.0 <= lamp_x <= 42.0:
            _add_glow(buf, lamp_x, lamp_y, 1.0, 1.15)

        # Billowing steam puffs with smooth expanding Gaussian falloff
        for spawn_f, life, rise_v, drift_v, wobble_p in puffs:
            age = (f - spawn_f) % n_frames
            if 0.0 <= age < life:
                spawn_head = head_start + span * (spawn_f / n_frames)
                chim_x = spawn_head - 2.5
                if 2.0 <= chim_x <= 41.5:
                    frac = age / life
                    px = chim_x - drift_v * age + 0.50 * math.sin(frac * TAU * 1.25 + wobble_p)
                    py = 2.9 - rise_v * age
                    sigma = 0.58 + 1.05 * frac
                    fade = (1.0 - frac) ** 1.28
                    amp = 0.88 * fade * _smoothstep(0.0, 0.08, frac + 0.05)
                    # Clip puff strictly inside open sky between tunnel arches
                    tmp_x0 = max(2, int(math.floor(px - sigma * 2.8)))
                    tmp_x1 = min(41, int(math.ceil(px + sigma * 2.8)))
                    tmp_y0 = max(0, int(math.floor(py - sigma * 2.8)))
                    tmp_y1 = min(4, int(math.ceil(py + sigma * 2.8)))
                    inv2s2 = 1.0 / (2.0 * sigma * sigma)
                    for yy in range(tmp_y0, tmp_y1 + 1):
                        dy = yy - py
                        dy2 = dy * dy
                        for xx in range(tmp_x0, tmp_x1 + 1):
                            dx = xx - px
                            v = amp * math.exp(-(dx * dx + dy2) * inv2s2)
                            _set_max_f(buf, xx, yy, v)

        # Sub-pixel anti-aliased train writer clipped cleanly inside tunnel portals [2..41]
        def put_train_aa(tx: float, ty: int, val: float) -> None:
            if not (0 <= ty < ROWS) or val <= 0.0:
                return
            x_lo = int(math.floor(tx))
            frac = tx - x_lo
            w_lo = 1.0 - frac
            w_hi = frac
            if 2 <= x_lo <= 41:
                _set_max_f(buf, x_lo, ty, val * (0.42 + 0.58 * w_lo) if w_lo > 0.0 else 0.0)
            if 2 <= x_lo + 1 <= 41 and w_hi > 0.01:
                _set_max_f(buf, x_lo + 1, ty, val * (0.42 + 0.58 * w_hi))

        def put_train_span(tx: float, ty: int, val: float, solid: bool = False) -> None:
            if not (0 <= ty < ROWS) or val <= 0.0:
                return
            x_lo = int(math.floor(tx))
            frac = tx - x_lo
            if solid:
                if 2 <= x_lo <= 41:
                    _set_max_f(buf, x_lo, ty, val)
                if 2 <= x_lo + 1 <= 41 and frac > 0.05:
                    _set_max_f(buf, x_lo + 1, ty, val)
            else:
                put_train_aa(tx, ty, val)

        # Slight train silhouette clear (dim carriage backing so sky stars don't shine through)
        def mask_train(x_from: float, x_to: float, y_from: int, y_to: int, base: float) -> None:
            ix0 = max(2, int(math.ceil(x_from - 0.3)))
            ix1 = min(41, int(math.floor(x_to + 0.3)))
            for yy in range(y_from, y_to + 1):
                for xx in range(ix0, ix1 + 1):
                    buf[yy][xx] = base

        # Locomotive body [head_x - 10.2, head_x]
        mask_train(head_x - 5.5, head_x, 5, 7, 0.34)
        mask_train(head_x - 10.4, head_x - 5.8, 4, 7, 0.36)

        # Chimney
        put_train_aa(head_x - 2.5, 3, 0.52)
        put_train_aa(head_x - 2.5, 4, 0.44)

        # Boiler top, curved body, and lower chassis highlight
        for ox in range(0, 6):
            shade = 0.46 if ox in (1, 2, 3) else 0.54
            put_train_span(head_x - ox, 5, 0.60, solid=True)
            put_train_span(head_x - ox, 6, shade * 0.72, solid=True)
            put_train_span(head_x - ox, 7, 0.52, solid=True)
        # Blazing locomotive headlight
        put_train_aa(head_x, 6, 1.0)
        # Cowcatcher
        put_train_aa(head_x + 0.75, 8, 0.56)

        # Cab roof & glowing warm cab windows
        for ox in range(6, 11):
            put_train_span(head_x - ox, 4, 0.56, solid=True)
            put_train_span(head_x - ox, 5, 0.40, solid=True)
            put_train_span(head_x - ox, 6, 0.46, solid=True)
            put_train_span(head_x - ox, 7, 0.42, solid=True)
        for wox in (7.0, 8.0):
            put_train_aa(head_x - wox, 5, 1.0)
            put_train_aa(head_x - wox, 6, 0.62)

        # Rotating loco wheels with smooth glint & warm rail under-glow
        wheel_phase = theta * 14.0
        for wx_off in (1.0, 4.0, 7.0, 9.2):
            glint = 0.32 + 0.38 * (0.5 + 0.5 * math.sin(wheel_phase + wx_off * 1.4))
            put_train_aa(head_x - wx_off, 8, glint)
            put_train_aa(head_x - wx_off, 9, 0.40 + 0.22 * glint)

        # Two glowing passenger carriages
        for car_start in (12.0, 23.0):
            # Coupler bar
            put_train_aa(head_x - (car_start - 1.0), 7, 0.28)
            mask_train(head_x - (car_start + 9.2), head_x - car_start, 4, 7, 0.20)
            for ox in range(int(car_start), int(car_start + 10)):
                put_train_span(head_x - ox, 4, 0.34, solid=True)  # sleek roof line
                put_train_span(head_x - ox, 5, 0.24, solid=True)
                put_train_span(head_x - ox, 6, 0.22, solid=True)
                end_trim = 0.46 if ox in (int(car_start), int(car_start + 9)) else 0.28
                put_train_span(head_x - ox, 7, end_trim, solid=True)

            # 3 bright glowing passenger windows with soft warm sill spill
            for win_off in (car_start + 1.0, car_start + 4.0, car_start + 7.0):
                for d_wx in (0.0, 1.0):
                    wx = head_x - (win_off + d_wx)
                    put_train_aa(wx, 5, 1.0)
                    put_train_aa(wx, 6, 0.96)
                    # Subtle warm interior spill onto rail & window frame
                    put_train_aa(wx, 7, 0.48)
                    put_train_aa(wx, 4, 0.42)

            # Carriage wheels & gentle rail reflection
            for wx_off in (car_start + 1.0, car_start + 2.2, car_start + 7.0, car_start + 8.2):
                glint = 0.26 + 0.36 * (0.5 + 0.5 * math.sin(wheel_phase + wx_off * 1.1))
                put_train_aa(head_x - wx_off, 8, glint)
                put_train_aa(head_x - wx_off, 9, 0.30 + 0.16 * glint)

        # Shaded stone tunnel portal arches framing left (0..2) and right (41..43)
        right_lit = _smoothstep(27.0, 39.5, head_x) * (1.0 - _smoothstep(43.5, 56.0, head_x))
        left_lit = _smoothstep(-13.5, -1.5, head_x) * (1.0 - _smoothstep(4.5, 14.5, head_x))
        for y in range(2, 10):
            # Vertical masonry shading
            arch_fade = _smoothstep(9.0, 2.0, float(y))
            base_outer = 0.16 + 0.14 * arch_fade
            base_inner = 0.24 + 0.26 * arch_fade
            # Left portal
            buf[y][0] = base_outer
            buf[y][1] = base_inner + 0.42 * left_lit * _smoothstep(8.5, 5.5, abs(y - 6.0))
            if y == 2:
                buf[y][2] = 0.52
            elif y == 3:
                buf[y][2] = 0.26
            elif left_lit > 0.05 and 4 <= y <= 8:
                buf[y][2] = max(buf[y][2], 0.58 * left_lit * (1.0 - abs(y - 6.0) / 3.5))
            # Right portal illuminated warmly by oncoming headlight
            rim_profile = _clamp01(1.0 - abs(y - 6.0) / 3.2) ** 1.3
            buf[y][43] = base_outer
            buf[y][42] = base_inner + 0.48 * right_lit * rim_profile
            if y == 2:
                buf[y][41] = 0.52
            elif y == 3:
                buf[y][41] = 0.26
            elif right_lit > 0.04 and 4 <= y <= 8:
                buf[y][41] = max(buf[y][41], 0.96 * right_lit * rim_profile)

        # Arch corner anchors
        buf[2][0] = 0.24
        buf[2][43] = 0.24
        buf[9][0] = 0.22
        buf[9][43] = 0.22

        grids.append(_quantize16(buf))

    return "train_tunnel.gif", grids, delay_ms


# ---------------------------------------------------------------------------
# 2. Piano Visualizer (Synthesia style)
# ---------------------------------------------------------------------------
def make_piano_visualizer() -> tuple[str, list[list[list[int]]], int]:
    """Horizontal piano keys with cascading Synthesia notes and soft 16-level key glow."""
    n_frames = 128  # 16 exact eighth-note slots * 8 frames/slot
    delay_ms = 25   # 3.20 s musical loop (150 BPM eighths)
    n_keys = 14     # 2 full octaves (C..B x 2), each key 2 px wide, 1 px gap -> x=1..41
    fall_time = 27.0

    sharp_after = {0, 1, 3, 4, 5, 7, 8, 10, 11, 12}

    # Catchy 2-bar chord arpeggio melody: Cmaj7 -> Am7 -> Fmaj7 -> G7
    # Tuple: (key_idx 0..13, hit_frame, sustain_frames)
    events: list[tuple[int, float, float]] = [
        # Bar 1 beat 1: Cmaj7
        (0, 0, 12), (4, 8, 11), (7, 16, 10), (11, 24, 11),
        (2, 16, 8),
        # Bar 1 beat 2: Am7
        (5, 32, 12), (7, 40, 10), (9, 48, 11), (12, 56, 10),
        (0, 48, 10),
        # Bar 2 beat 1: Fmaj7
        (3, 64, 12), (5, 72, 11), (8, 80, 10), (10, 88, 12),
        (1, 80, 8),
        # Bar 2 beat 2: G7 -> turnaround
        (4, 96, 11), (6, 104, 10), (9, 112, 11), (13, 120, 10),
        (7, 112, 8),
    ]

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        buf = _blank_buf()
        theta = TAU * f / n_frames

        # Delicate background lane guide lines with subtle vertical rhythm shimmer
        for k in range(n_keys):
            kx = 1 + k * 3
            for y in range(0, 8):
                shimmer = 0.05 + 0.045 * (0.5 + 0.5 * math.sin(theta * 2.0 + y * 0.6 + k * 0.5))
                if (y + (k % 2)) % 2 == 0:
                    _set_max_f(buf, kx, y, shimmer)
                    _set_max_f(buf, kx + 1, y, shimmer * 0.7)

        key_glow = [0.0] * n_keys
        key_press = [0.0] * n_keys

        for k_idx, hit_f, sustain in events:
            kx = 1 + k_idx * 3
            dt_until = (hit_f - f) % n_frames
            dt_since = (f - hit_f) % n_frames

            speed = 8.4 / fall_time
            if dt_until <= fall_time + sustain:
                y_front = 8.0 - dt_until * speed
                y_back = y_front - sustain * speed
                if dt_since < sustain and dt_until > fall_time:
                    y_front = 8.0
                    y_back = 8.0 - (sustain - dt_since) * speed
            elif dt_since < sustain:
                y_front = 8.0
                y_back = 8.0 - (sustain - dt_since) * speed
            else:
                y_front = -99.0
                y_back = -99.0

            if y_front >= -0.6 and y_back <= 8.2:
                y0 = max(0, int(math.floor(y_back - 0.5)))
                y1 = min(7, int(math.ceil(y_front + 0.5)))
                note_len = max(1.0, y_front - y_back)
                for y in range(y0, y1 + 1):
                    # Sub-pixel leading/trailing coverage
                    lead_cov = _clamp01((y_front - y) + 0.75)
                    tail_cov = _clamp01((y - y_back) + 0.65)
                    cov = min(lead_cov, tail_cov)
                    if cov <= 0.0:
                        continue
                    behind = max(0.0, y_front - y)
                    frac_tail = _clamp01(behind / note_len)
                    # Blazing leading tip tapering smoothly down the note body
                    if behind <= 0.9:
                        body = 1.0
                    else:
                        body = 0.80 * ((1.0 - frac_tail) ** 0.75) + 0.14
                    val = body * cov
                    _set_max_f(buf, kx, y, val)
                    _set_max_f(buf, kx + 1, y, val)
                    # Soft anti-aliased edge spill into adjacent gap pixels
                    if val > 0.35:
                        _set_max_f(buf, kx - 1, y, val * 0.18)
                        _set_max_f(buf, kx + 2, y, val * 0.18)

            # Pressed key illumination and lingering afterglow halo
            halo_life = sustain + 16.0
            if dt_since < halo_life:
                if dt_since < sustain:
                    active = 1.0 - 0.24 * (dt_since / sustain)
                    key_press[k_idx] = max(key_press[k_idx], active)
                    key_glow[k_idx] = max(key_glow[k_idx], active)
                    spark_amp = 0.82 * ((1.0 - _clamp01(dt_since / 11.0)) ** 1.3)
                    if spark_amp > 0.03:
                        _add_glow_sum(buf, kx + 0.5, 7.25 - dt_since * 0.11, spark_amp, 1.45)
                else:
                    fade = 1.0 - (dt_since - sustain) / 16.0
                    key_glow[k_idx] = max(key_glow[k_idx], 0.72 * (fade ** 1.8))

        # Render horizontal piano keyboard directly into float buffer (rows 8..10)
        for k in range(n_keys):
            kx = 1 + k * 3
            press = key_press[k]
            glow = key_glow[k]
            # Neighbor spill glow when an adjacent key is struck
            if k > 0:
                glow = max(glow, key_glow[k - 1] * 0.42)
            if k + 1 < n_keys:
                glow = max(glow, key_glow[k + 1] * 0.42)

            # Subtle resting key sheen + smooth full-scale pressed/afterglow brightness
            base_mid = 0.22 + 0.78 * max(press, glow * 0.86)
            base_bot = 0.18 + 0.74 * max(press, glow * 0.82)
            buf[9][kx] = base_mid
            buf[9][kx + 1] = base_mid
            buf[10][kx] = base_bot
            buf[10][kx + 1] = base_bot

            # Key lip row y=8: smoothly brightens from 0 -> 1 on strike
            lip = max(press, glow * 0.78)
            buf[8][kx] = lip
            buf[8][kx + 1] = lip

            # Sharp/black-key divider on y=8 with soft adjacent bounce light
            if k in sharp_after and kx + 2 < COLS:
                adj = max(press, key_press[k + 1] if k + 1 < n_keys else 0.0)
                buf[8][kx + 2] = 0.13 + 0.48 * adj
            elif kx + 2 < COLS:
                buf[8][kx + 2] = 0.0

        # Subtle wood frame end-caps
        buf[9][0] = 0.22
        buf[10][0] = 0.16
        buf[9][43] = 0.22
        buf[10][43] = 0.16

        grids.append(_quantize16(buf))

    return "piano_visualizer.gif", grids, delay_ms


# ---------------------------------------------------------------------------
# 3. Camp Fireflies
# ---------------------------------------------------------------------------
def make_camp_fireflies() -> tuple[str, list[list[list[int]]], int]:
    """Tranquil night meadow with swaying grass silhouettes and soft breathing fireflies."""
    rng = random.Random(603)
    n_frames = 128
    delay_ms = 26  # ~3.33 s serene meadow loop

    grass_h = [1.4 + 1.1 * math.sin(x * 0.42) + rng.uniform(0.0, 1.0) for x in range(COLS)]
    for x in (0, 1, 2, 41, 42, 43):
        grass_h[x] = min(4.2, grass_h[x] + 1.0)

    # Distant quiet night sky stars
    stars = [
        (rng.uniform(2.0, 41.5), rng.uniform(0.0, 2.2), rng.choice((1, 2)), rng.uniform(0.0, TAU))
        for _ in range(7)
    ]

    # 13 wandering fireflies with exact integer harmonics for seamless looping
    fireflies = []
    for i in range(13):
        cx = 4.0 + (i * 3.1 + rng.uniform(-1.5, 1.5)) % 36.0
        cy = rng.uniform(1.3, 6.9)
        ax = rng.uniform(2.2, 5.2)
        ay = rng.uniform(0.9, 2.2)
        hx = rng.choice((1, 1, 2))
        hy = rng.choice((1, 2, 3))
        px = rng.uniform(0.0, TAU)
        py = rng.uniform(0.0, TAU)
        blink_freq = rng.choice((1, 2, 2, 3))
        blink_phase = rng.uniform(0.0, TAU)
        fireflies.append((cx, cy, ax, ay, hx, hy, px, py, blink_freq, blink_phase))

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        theta = TAU * f / n_frames
        buf = _blank_buf()

        # Soft distant sky stars
        for sx, sy, mult, phase in stars:
            tw = 0.5 + 0.5 * math.sin(theta * mult + phase)
            _add_glow(buf, sx, sy, 0.08 + 0.28 * (tw ** 2.0), 0.55)

        # Wandering fireflies with wide warm atmospheric halos + bright crisp cores
        ff_pos = []
        for cx, cy, ax, ay, hx, hy, px, py, bf, bp in fireflies:
            fx = cx + ax * math.sin(hx * theta + px)
            fy = cy + ay * math.cos(hy * theta + py)
            wave = 0.5 + 0.5 * math.sin(bf * theta + bp)
            breath = _smoothstep(0.14, 0.96, wave)
            if breath > 0.01:
                _add_glow_sum(buf, fx, fy, 0.34 * breath, 1.75)
                _add_glow_sum(buf, fx, fy, 0.36 * breath, 0.95)
                _add_glow_sum(buf, fx, fy, 0.78 * breath, 0.48)
                ff_pos.append((fx, fy, breath))

        # Swaying meadow grass silhouettes with subtle firefly rim-light bounce
        for x in range(COLS):
            h = grass_h[x]
            sway = math.sin(theta * 2.0 + x * 0.27) * 0.85
            top_y = ROWS - 0.6 - h
            # Ground base depth
            _set_max_f(buf, x, 10, 0.14)
            # Softly curved grass blade
            tip_x = x + sway * (0.45 if h > 2.4 else 0.15)
            # Slight illumination if a bright firefly hovers nearby
            lit = 0.0
            for fx, fy, br in ff_pos:
                d = math.hypot(fx - x, fy - top_y)
                if d < 5.5:
                    lit = max(lit, br * ((1.0 - d / 5.5) ** 1.6))
            _draw_segment_blend(
                buf,
                float(x),
                10.0,
                tip_x,
                top_y,
                0.15 + 0.16 * lit,
                0.24 + 0.30 * lit,
                width=0.72,
                falloff=1.5,
            )

        grids.append(_quantize16(buf))

    return "camp_fireflies.gif", grids, delay_ms


# ---------------------------------------------------------------------------
# 4. Cat Walk
# ---------------------------------------------------------------------------
def make_cat_walk() -> tuple[str, list[list[list[int]]], int]:
    """Little sleek cat strutting smoothly with soft volumetric shading and bright eyes."""
    rng = random.Random(604)
    n_frames = 128  # 4 exact stride cycles (32 frames/stride)
    delay_ms = 23   # ~2.94 s graceful strut
    n_strides = 4

    stars = [
        (rng.uniform(2.0, 41.5), rng.uniform(0.0, 2.3), rng.choice((1, 2)), rng.uniform(0.0, TAU), rng.uniform(0.55, 0.95))
        for _ in range(9)
    ]

    x_start = -8.5
    span = 60.0

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        theta = TAU * f / n_frames
        stride = TAU * n_strides * (f / n_frames)
        cx = x_start + span * (f / n_frames)
        bob = -0.35 * abs(math.sin(stride))

        buf = _blank_buf()

        # Quiet twinkling sky stars drawn behind cat
        for sx, sy, mult, phase, peak in stars:
            tw = 0.5 + 0.5 * math.sin(theta * mult + phase)
            _add_glow(buf, sx, sy, peak * (0.06 + 0.78 * (tw ** 2.3)), 0.50)

        # Soft moonlight ground sheen directly beneath cat paws
        for x in range(max(0, int(cx - 8)), min(COLS, int(cx + 9))):
            d = abs(x - cx)
            if d < 7.2:
                fall = (1.0 - d / 7.2) ** 1.45
                _set_max_f(buf, x, 10, 0.08 + 0.40 * fall)

        # Articulated quadruped legs with front/back depth shading
        legs = [
            (-3.2, 0.0, 0.44),       # far hind leg
            (2.8, math.pi, 0.44),    # far front leg
            (-2.3, math.pi, 0.72),   # near hind leg
            (3.6, 0.0, 0.72),        # near front leg
        ]
        for hip_ox, leg_phase, leg_amp in legs:
            swing = math.sin(stride + leg_phase)
            lift = max(0.0, math.cos(stride + leg_phase)) * 1.15
            hip_x = cx + hip_ox
            hip_y = 6.9 + bob
            paw_x = hip_x + swing * 1.55
            paw_y = 9.5 - lift
            _draw_segment_blend(buf, hip_x, hip_y, paw_x, paw_y, leg_amp * 0.90, leg_amp, width=0.84, falloff=1.7)

        # Sinuous S-curve tail rising from rump with smooth tip brightness
        rump_x = cx - 4.1
        rump_y = 5.6 + bob
        prev_x, prev_y = rump_x, rump_y
        for seg in range(1, 6):
            t_seg = seg / 5.0
            tx = rump_x - seg * 0.92 + 0.46 * math.sin(stride - seg * 0.7)
            ty = rump_y - seg * 0.78 + 0.65 * t_seg * math.cos(stride * 0.5 - seg * 0.6)
            amp0 = 0.54 + 0.18 * ((seg - 1) / 5.0)
            amp1 = 0.54 + 0.22 * t_seg
            _draw_segment_blend(buf, prev_x, prev_y, tx, ty, amp0, amp1, width=0.84, falloff=1.6)
            prev_x, prev_y = tx, ty

        # Sleek volumetric torso (dim underside -> rich mid -> moonlit back ridge)
        _draw_segment(buf, cx - 3.6, 5.9 + bob, cx + 3.2, 5.6 + bob, 0.64, width=1.75, falloff=1.55)
        _draw_segment(buf, cx - 3.0, 5.0 + bob, cx + 2.6, 4.8 + bob, 0.80, width=1.02, falloff=1.65)

        # Neck & softly shaded head (facing right)
        hx = cx + 4.3
        hy = 3.7 + bob * 1.25
        _draw_segment(buf, cx + 2.7, 5.2 + bob, hx - 0.5, hy + 0.6, 0.68, width=1.30, falloff=1.6)
        _add_glow(buf, hx, hy, 0.78, 1.42)

        # Pointed ears (3/4 profile)
        _draw_segment_blend(buf, hx - 1.1, hy - 0.8, hx - 1.35, hy - 2.35, 0.62, 0.78, width=0.74, falloff=1.6)
        _draw_segment_blend(buf, hx + 0.6, hy - 0.8, hx + 0.90, hy - 2.25, 0.62, 0.78, width=0.74, falloff=1.6)

        # Crisp luminous eyes (15) & sparkling collar bell (15)
        _add_glow(buf, hx + 0.1, hy - 0.2, 1.05, 0.48)
        _add_glow(buf, hx + 1.2, hy - 0.2, 1.05, 0.48)
        _add_glow(buf, hx + 0.7, hy + 1.4, 1.05, 0.52)

        grids.append(_quantize16(buf))

    return "cat_walk.gif", grids, delay_ms


# ---------------------------------------------------------------------------
# 5. Swimming Koi
# ---------------------------------------------------------------------------
def make_swimming_koi() -> tuple[str, list[list[list[int]]], int]:
    """Graceful undulating koi fish gliding through softly rippling pond water."""
    n_frames = 125  # exact 25 frames/swim-cycle * 5 cycles
    delay_ms = 26   # ~3.25 s tranquil pond glide
    n_swim_cycles = 5

    def path_pos(u: float) -> tuple[float, float]:
        ang = TAU * u
        px = 21.5 + 15.8 * math.sin(ang)
        py = 5.0 + 3.35 * math.sin(2.0 * ang)
        return px, py

    def path_tangent(u: float) -> tuple[float, float]:
        eps = 1e-4
        x0, y0 = path_pos(u - eps)
        x1, y1 = path_pos(u + eps)
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy)
        return (dx / ln, dy / ln) if ln > 1e-9 else (1.0, 0.0)

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        u_head = f / n_frames
        theta = TAU * u_head
        swim_phase = TAU * n_swim_cycles * u_head
        buf = _blank_buf()

        # Subtle ambient pond surface shimmer for watery depth
        for y in range(ROWS):
            for x in range(COLS):
                caustic = math.sin(x * 0.45 + theta * 2.0 + y * 0.8) * math.cos(y * 0.9 - theta * 1.0 - x * 0.2)
                if caustic > 0.35:
                    buf[y][x] = 0.06 + 0.08 * (caustic - 0.35) / 0.65

        # Smooth expanding V-shaped water wake ripples trailing behind koi
        for w_idx in range(1, 24):
            u_w = (u_head - w_idx * 0.0135) % 1.0
            wx, wy = path_pos(u_w)
            tx, ty = path_tangent(u_w)
            nx, ny = -ty, tx
            age = w_idx / 24.0
            spread = 1.05 + age * 4.1
            amp = 0.48 * ((1.0 - age) ** 1.25)
            sigma = 0.85 + 0.45 * age
            for side in (-1.0, 1.0):
                rx = wx + nx * side * spread
                ry = wy + ny * side * spread
                _add_glow(buf, rx, ry, amp, sigma)

        # Undulating spine points behind head
        spine: list[tuple[float, float, float, float, float]] = []
        n_seg = 18
        for i in range(n_seg + 1):
            s = i / n_seg
            u_s = (u_head - s * 0.145) % 1.0
            bx, by = path_pos(u_s)
            tx, ty = path_tangent(u_s)
            nx, ny = -ty, tx
            amp_lat = 0.08 + 1.25 * (s ** 1.65)
            wave = amp_lat * math.sin(swim_phase - s * 4.4)
            spine.append((bx + nx * wave, by + ny * wave, nx, ny, s))

        # Translucent pectoral side fins near shoulders
        sx, sy, snx, sny, _ = spine[5]
        flap = 0.35 * math.sin(swim_phase - 1.1)
        for side in (-1.0, 1.0):
            fx_end = sx + snx * side * (2.45 + flap * side) - sny * side * 0.72
            fy_end = sy + sny * side * (2.45 + flap * side) + snx * side * 0.72
            _draw_segment_blend(buf, sx, sy, fx_end, fy_end, 0.72, 0.26, width=0.95, falloff=1.5)

        # Graceful forked caudal tail fin tapering to translucent tips
        tx0, ty0, tnx, tny, _ = spine[-1]
        tx_prev, ty_prev, _, _, _ = spine[-2]
        tdx, tdy = tx0 - tx_prev, ty0 - ty_prev
        tlen = math.hypot(tdx, tdy)
        if tlen > 1e-6:
            tdx /= tlen
            tdy /= tlen
        for side in (-1.0, 1.0):
            tip_x = tx0 + tdx * 2.25 + tnx * side * 1.50
            tip_y = ty0 + tdy * 2.25 + tny * side * 1.50
            _draw_segment_blend(buf, tx0, ty0, tip_x, tip_y, 0.68, 0.28, width=0.92, falloff=1.5)

        # Main koi body with smooth dorsal shading & organic koi spot modulation
        for i in range(n_seg):
            x0, y0, _, _, s0 = spine[i]
            x1, y1, _, _, s1 = spine[i + 1]
            s_mid = 0.5 * (s0 + s1)
            if s_mid < 0.22:
                w = 1.18 + 3.4 * s_mid
            else:
                w = 1.92 * (1.0 - 0.72 * ((s_mid - 0.22) / 0.78))
            # Calico dorsal shimmer (peak white head & saddle spot, smooth softer patches)
            spot = 0.88 + 0.14 * math.sin(s_mid * 13.0)
            if s_mid < 0.26:
                lvl = 1.02
            elif s_mid < 0.62:
                lvl = (0.94 - 0.18 * (s_mid - 0.26)) * spot
            else:
                lvl = 0.78 - 0.30 * ((s_mid - 0.62) / 0.38)
            _draw_segment(buf, x0, y0, x1, y1, lvl, width=max(0.78, w), falloff=1.55)

        # Luminous bow wave right ahead of snout
        hx, hy, hnx, hny, _ = spine[0]
        _add_glow(buf, hx, hy, 1.05, 0.65)
        _add_glow(buf, hx + hnx * 1.55, hy + hny * 1.55, 0.38, 0.90)
        _add_glow(buf, hx - hnx * 1.55, hy - hny * 1.55, 0.38, 0.90)

        grids.append(_quantize16(buf))

    return "swimming_koi.gif", grids, delay_ms


# ---------------------------------------------------------------------------
# 6. Domino Wave
# ---------------------------------------------------------------------------
def make_domino_wave() -> tuple[str, list[list[list[int]]], int]:
    """Row of 22 tall upright bars rippling seamlessly in a silky 16-level domino wave."""
    n_frames = 128
    delay_ms = 17  # crisp 2.18 s stadium cascade
    n_bars = 22

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        theta = TAU * f / n_frames
        buf = _blank_buf()

        for i in range(n_bars):
            base_x = i * 2.0 + 0.3
            phase = (theta - (i / n_bars) * TAU) % TAU
            u = phase - TAU if phase > math.pi else phase

            if -0.68 <= u <= 0.0:
                r = _smoothstep(-0.68, 0.0, u)
                height = 6.9 + 3.5 * r
                tilt = -0.28 * r
                amp_top = 0.42 + 0.62 * r
                amp_bot = 0.20 + 0.36 * r
                crest_glow = 0.40 * (r ** 1.8)
            elif 0.0 < u <= 1.30:
                p = u / 1.30
                height = 10.4 - 4.8 * math.sin(p * math.pi) + 0.4 * (1.0 - p)
                tilt = 1.08 * math.sin(p * math.pi)
                amp_top = 1.04 - 0.56 * p
                amp_bot = 0.56 - 0.34 * p
                crest_glow = 0.38 * ((1.0 - p) ** 2.0)
            else:
                breath = 0.5 + 0.5 * math.cos(u)
                height = 6.6 + 0.5 * breath
                tilt = 0.0
                amp_top = 0.34 + 0.12 * breath
                amp_bot = 0.15 + 0.06 * breath
                crest_glow = 0.0

            y_bottom = 10.0
            y_top = max(0.0, y_bottom - height)
            x_top = base_x + tilt

            # Anti-aliased sub-pixel domino bar with smooth floor-to-cap luminance gradient
            _draw_segment_blend(
                buf,
                base_x,
                y_bottom,
                x_top,
                y_top,
                amp_bot,
                amp_top,
                width=0.76,
                falloff=1.55,
            )

            # Soft glowing cap halo right on wave crest
            if crest_glow > 0.02:
                _add_glow(buf, x_top, y_top, 0.45 + 0.60 * crest_glow, 1.35)
                _add_glow(buf, x_top, y_top, 1.02 * _clamp01(crest_glow * 3.0), 0.55)

            # Soft subtle floor bounce under active falling bars
            if amp_bot > 0.25:
                _add_glow(buf, base_x, 10.0, amp_bot * 0.68, 0.95)

        grids.append(_quantize16(buf))

    return "domino_wave.gif", grids, delay_ms


# ---------------------------------------------------------------------------
# 7. Loading Orbit (stadium pill race-track)
# ---------------------------------------------------------------------------
def make_loading_orbit() -> tuple[str, list[list[list[int]]], int]:
    """Minimal UI orbiter: glowing beads with silky 16-level comet trails around a pill track."""
    n_frames = 128
    delay_ms = 17  # sleek 2.18 s loader

    cx, cy = 21.5, 5.0
    half_straight = 16.0
    radius = 4.15
    straight_len = 2.0 * half_straight
    arc_len = math.pi * radius
    perim = 2.0 * straight_len + 2.0 * arc_len

    def pill_point(u: float) -> tuple[float, float]:
        d = (u % 1.0) * perim
        if d < straight_len:
            return (cx - half_straight + d, cy - radius)
        d -= straight_len
        if d < arc_len:
            ang = -0.5 * math.pi + d / radius
            return (cx + half_straight + radius * math.cos(ang), cy + radius * math.sin(ang))
        d -= arc_len
        if d < straight_len:
            return (cx + half_straight - d, cy + radius)
        d -= straight_len
        ang = 0.5 * math.pi + d / radius
        return (cx - half_straight + radius * math.cos(ang), cy + radius * math.sin(ang))

    def ease_u(t: float, phase: float) -> float:
        w = (t + phase) % 1.0
        return (w + 0.095 * math.sin(TAU * w)) % 1.0

    # Precompute delicate continuous anti-aliased pill guide rail
    track_buf = _blank_buf()
    track_steps = 120
    prev_tx, prev_ty = pill_point(0.0)
    for i in range(1, track_steps + 1):
        tx, ty = pill_point(i / track_steps)
        _draw_segment(track_buf, prev_tx, prev_ty, tx, ty, 0.14, width=0.68, falloff=1.5)
        prev_tx, prev_ty = tx, ty

    beads = (
        (0.0, 0.15, 1.05),
        (0.075, 0.12, 0.90),
        (0.50, 0.16, 1.05),
    )

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        t = f / n_frames
        # Start from subtle pill track baseline
        buf = [row[:] for row in track_buf]

        # Draw each bead with smooth multi-level glowing comet tail
        for phase, trail_len, head_amp in beads:
            steps = 38
            for s in range(steps + 1):
                frac = s / steps
                u_s = ease_u(t - frac * trail_len, phase)
                px, py = pill_point(u_s)
                if frac < 0.06:
                    _add_glow(buf, px, py, head_amp, 1.05)
                    _add_glow(buf, px, py, 1.15 * head_amp, 0.52)
                else:
                    fade = 1.0 - (frac - 0.06) / 0.94
                    amp = 0.92 * head_amp * (fade ** 1.45)
                    sigma = 0.62 + 0.30 * fade
                    _add_glow(buf, px, py, amp, sigma)

        grids.append(_quantize16(buf))

    return "loading_orbit.gif", grids, delay_ms


# ---------------------------------------------------------------------------
# 8. Lighthouse Beam
# ---------------------------------------------------------------------------
def make_lighthouse_beam() -> tuple[str, list[list[list[int]]], int]:
    """Coastal lighthouse casting a smooth 3D volumetric beam over shimmering ocean."""
    rng = random.Random(608)
    n_frames = 128
    delay_ms = 22  # ~2.82 s majestic coastal sweep

    tx_center = 21.5
    lantern_y = 2.0

    stars = [
        (rng.uniform(0.0, 43.0), rng.uniform(0.0, 5.2), rng.choice((1, 2, 3)), rng.uniform(0.0, TAU), rng.uniform(0.55, 0.96))
        for _ in range(15)
    ]
    stars = [s for s in stars if abs(s[0] - tx_center) > 3.2]

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        theta = TAU * f / n_frames
        buf = _blank_buf()

        # Twinkling distant stars in night sky (behind beam)
        for sx, sy, mult, phase, peak in stars:
            tw = 0.5 + 0.5 * math.sin(theta * mult + phase)
            _add_glow(buf, sx, sy, peak * (0.06 + 0.90 * (tw ** 2.3)), 0.48)

        # 3D azimuth rotation
        bx = math.cos(theta)
        bz = math.sin(theta)
        abs_bx = abs(bx)
        front_blend = _smoothstep(-0.35, 0.35, bz)

        # Volumetric sweeping light beam projected onto 2D sky
        if abs_bx > 0.05:
            beam_dir = 1.0 if bx >= 0.0 else -1.0
            reach = 22.5 * abs_bx + 3.0
            front_boost = 0.58 + 0.48 * front_blend
            for y in range(0, 8):
                for x in range(COLS):
                    dx = (x - tx_center) * beam_dir
                    if dx < 0.3 or dx > reach:
                        continue
                    dy = abs(y - lantern_y)
                    cone_half = 0.62 + 0.175 * dx * (0.76 + 0.34 * max(0.0, bz))
                    if dy <= cone_half + 0.7:
                        dist_f = _clamp01(1.0 - dx / reach) ** 1.20
                        ang_f = _clamp01(1.0 - dy / (cone_half + 0.7)) ** 1.35
                        val = dist_f * ang_f * front_boost * 1.12
                        _set_max_f(buf, x, y, val)

        # Subtle softer back-scatter counter-lobe opposite main beam
        if abs_bx > 0.18:
            back_dir = -1.0 if bx >= 0.0 else 1.0
            b_reach = 8.0 * abs_bx
            for y in range(0, 6):
                for x in range(COLS):
                    dx = (x - tx_center) * back_dir
                    if 0.4 < dx <= b_reach:
                        dy = abs(y - lantern_y)
                        cone_half = 0.55 + 0.15 * dx
                        if dy <= cone_half:
                            v = 0.24 * (1.0 - dx / b_reach) * (1.0 - dy / cone_half)
                            _set_max_f(buf, x, y, v)

        # Dazzling lantern bloom when beacon points directly toward viewer (bz -> +1)
        _add_glow(buf, tx_center, lantern_y, 0.88 + 0.30 * max(0.0, bz), 0.95 + 1.45 * max(0.0, bz))

        # Shimmering ocean water rows y=8..10 with continuous moving beam reflection
        beam_ref_x = tx_center + bx * 14.5
        ref_vis = _smoothstep(-0.30, 0.35, bz)
        for y in range(8, ROWS):
            depth = (y - 8) / 2.0  # 0 at horizon -> 1 at foreground
            for x in range(COLS):
                ripple = 0.5 + 0.5 * math.sin(x * 0.65 - theta * (2.0 + (y - 8)) + y * 1.7)
                ripple2 = 0.5 + 0.5 * math.cos(x * 0.38 + theta * 1.0 - y * 1.1)
                ambient = (0.04 + 0.16 * ripple) * (0.72 + 0.45 * depth)
                val = ambient
                if ref_vis > 0.01:
                    d_ref = abs(x - beam_ref_x)
                    ref_width = 5.5 + 3.8 * (y - 8)
                    if d_ref < ref_width:
                        horiz = (1.0 - d_ref / ref_width) ** 1.35
                        glint = 0.42 + 0.58 * (ripple * 0.65 + ripple2 * 0.35)
                        val = max(val, horiz * ref_vis * glint * 0.98)
                buf[y][x] = val

        # Rocky island cliff base beneath the lighthouse
        for x in range(17, 27):
            edge_fade = 1.0 - abs(x - 21.5) / 5.5
            buf[9][x] = 0.14 + 0.10 * edge_fade + 0.14 * max(0.0, bz) * edge_fade
            buf[10][x] = 0.12 + 0.08 * edge_fade
        for x in range(18, 26):
            side_match = 1.0 if (x - 21.5) * bx > 0 else 0.35
            buf[8][x] = 0.18 + 0.24 * max(0.0, bz) * side_match
        for x in range(19, 25):
            buf[7][x] = 0.20

        # Lighthouse tower silhouette with alternating shaded stripes
        tower_rows = [
            (7, (19, 20, 21, 22, 23, 24), 0.22),
            (6, (20, 21, 22, 23), 0.56),
            (5, (20, 21, 22, 23), 0.24),
            (4, (20, 21, 22, 23), 0.58),
            (3, (20, 21, 22, 23), 0.28),
        ]
        for y, xs, base_lvl in tower_rows:
            for x in xs:
                # Subtle cylindrical + beam-side shading across tower width
                side_dir = (x - 21.5) / 2.0
                dir_lit = max(0.0, side_dir * bx) * 0.30
                front_lit = max(0.0, bz) * 0.12
                buf[y][x] = _clamp01(base_lvl + dir_lit + front_lit)

        # Lantern room dome & blazing beacon core (15)
        buf[0][21] = 0.26
        buf[0][22] = 0.26
        buf[1][21] = 1.0
        buf[1][22] = 1.0
        buf[2][21] = 1.0
        buf[2][22] = 1.0
        flare = max(0.0, bz)
        if flare > 0.15:
            _set_max_f(buf, 20, 1, 0.28 + 0.52 * flare)
            _set_max_f(buf, 23, 1, 0.28 + 0.52 * flare)
            _set_max_f(buf, 20, 2, 0.32 + 0.56 * flare)
            _set_max_f(buf, 23, 2, 0.32 + 0.56 * flare)

        grids.append(_quantize16(buf))

    return "lighthouse_beam.gif", grids, delay_ms


# ---------------------------------------------------------------------------
# 9. Heartbeat Dual (Stereo ECG waveforms sweeping in opposite directions)
# ---------------------------------------------------------------------------
def make_heartbeat_dual() -> tuple[str, list[list[list[int]]], int]:
    """Two interleaved stereo ECG waveforms with silky phosphor decay trails."""
    n_frames = 128
    delay_ms = 17  # punchy 2.18 s loop (2 clean sweeps)
    sweeps = 2

    def ecg_offset(p: float) -> float:
        p = p % 1.0
        val = 0.0
        val -= 0.55 * math.exp(-((p - 0.18) / 0.045) ** 2)
        val += 0.65 * math.exp(-((p - 0.31) / 0.018) ** 2)
        val -= 2.95 * math.exp(-((p - 0.36) / 0.021) ** 2)
        val += 1.05 * math.exp(-((p - 0.41) / 0.022) ** 2)
        val -= 0.85 * math.exp(-((p - 0.62) / 0.068) ** 2)
        return val

    upper_y = [3.15 + ecg_offset((x / COLS) * 2.0 + 0.08) for x in range(COLS)]
    lower_y = [7.65 - ecg_offset((x / COLS) * 2.0 + 0.58) * 0.92 for x in range(COLS)]

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        head_u = ((f * sweeps) / n_frames * COLS) % COLS
        head_l = ((1.0 - (f * sweeps) / n_frames) * COLS) % COLS
        buf = _blank_buf()

        # Subtle center monitor divider ticks glowing softly near scan heads
        for x in range(2, COLS, 6):
            du = min(abs(x - head_u), COLS - abs(x - head_u))
            dl = min(abs(x - head_l), COLS - abs(x - head_l))
            prox = max(math.exp(-(du / 5.5) ** 2), math.exp(-(dl / 5.5) ** 2))
            _set_max_f(buf, x, 5, 0.11 + 0.18 * prox)

        def render_channel(ys: list[float], head: float, direction: float) -> None:
            span_alive = COLS - 5.0
            for x in range(COLS):
                age = (head - x) % COLS if direction > 0 else (x - head) % COLS
                if age > span_alive:
                    continue

                # Smooth continuous phosphor persistence decay from 1.0 -> 0.14
                frac = age / span_alive
                amp = 0.14 + 0.86 * ((1.0 - frac) ** 1.65)

                if x + 1 < COLS:
                    age_next = (head - (x + 1)) % COLS if direction > 0 else ((x + 1) - head) % COLS
                    if age_next <= span_alive:
                        frac_n = age_next / span_alive
                        amp_n = 0.14 + 0.86 * ((1.0 - frac_n) ** 1.65)
                        # Soft phosphor glow + crisp anti-aliased core line
                        _draw_segment_blend(
                            buf, float(x), ys[x], float(x + 1), ys[x + 1],
                            amp * 0.34, amp_n * 0.34, width=1.45, falloff=1.45,
                        )
                        _draw_segment_blend(
                            buf, float(x), ys[x], float(x + 1), ys[x + 1],
                            amp, amp_n, width=0.76, falloff=1.65,
                        )
                else:
                    _add_glow(buf, float(x), ys[x], amp * 0.34, 1.05)
                    _add_glow(buf, float(x), ys[x], amp, 0.56)

            # Blazing phosphor leading scan dot with soft bloom
            hi = int(head) % COLS
            hf = head - math.floor(head)
            hn = (hi + 1) % COLS
            hy = ys[hi] * (1.0 - hf) + ys[hn] * hf
            _add_glow(buf, head, hy, 0.62, 1.55)
            _add_glow(buf, head, hy, 1.18, 0.58)

        render_channel(upper_y, head_u, +1.0)
        render_channel(lower_y, head_l, -1.0)

        grids.append(_quantize16(buf))

    return "heartbeat_dual.gif", grids, delay_ms


# ---------------------------------------------------------------------------
# 10. Constellation (drifting star network with fading edges)
# ---------------------------------------------------------------------------
def make_constellation() -> tuple[str, list[list[list[int]]], int]:
    """Drifting network of glowing stars connected by smoothly fading constellation lines."""
    rng = random.Random(610)
    n_frames = 128
    delay_ms = 26  # ~3.33 s serene drifting sky
    threshold = 12.6

    nodes = []
    for i in range(11):
        base_x = 3.5 + (i / 10.0) * 37.0 + rng.uniform(-1.5, 1.5)
        base_y = rng.uniform(2.0, 8.6)
        ax = rng.uniform(2.8, 5.8)
        ay = rng.uniform(1.4, 2.7)
        hx = rng.choice((1, 1, 2))
        hy = rng.choice((1, 2))
        px = rng.uniform(0.0, TAU)
        py = rng.uniform(0.0, TAU)
        tw_p = rng.uniform(0.0, TAU)
        nodes.append((base_x, base_y, ax, ay, hx, hy, px, py, tw_p))

    bg_stars = [
        (rng.uniform(1.0, 42.0), rng.uniform(0.0, 10.0), rng.uniform(0.0, TAU), rng.choice((1, 2)))
        for _ in range(8)
    ]

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        theta = TAU * f / n_frames
        buf = _blank_buf()

        # Quiet twinkling background dust stars
        for sx, sy, phase, mult in bg_stars:
            tw = 0.5 + 0.5 * math.sin(theta * mult + phase)
            _add_glow(buf, sx, sy, 0.05 + 0.36 * (tw ** 2.2), 0.52)

        pts = []
        twinkles = []
        for bx, by, ax, ay, hx, hy, px, py, tw_p in nodes:
            x = max(1.0, min(COLS - 2.0, bx + ax * math.sin(hx * theta + px)))
            y = max(0.8, min(ROWS - 1.8, by + ay * math.cos(hy * theta + py)))
            tw = 0.5 + 0.5 * math.sin(theta * 2.0 + tw_p)
            pts.append((x, y))
            twinkles.append(tw)

        # Smoothly fading constellation lines between pairs within threshold distance
        degree = [0] * len(pts)
        for i in range(len(pts)):
            x0, y0 = pts[i]
            for j in range(i + 1, len(pts)):
                x1, y1 = pts[j]
                d = math.hypot(x1 - x0, (y1 - y0) * 1.15)
                if d < threshold:
                    degree[i] += 1
                    degree[j] += 1
                    strength = _smoothstep(threshold, 2.8, d)
                    tw_avg = 0.5 * (twinkles[i] + twinkles[j])
                    line_amp = (0.14 + 0.50 * strength) * (0.82 + 0.18 * tw_avg)
                    _draw_segment(buf, x0, y0, x1, y1, line_amp * 0.30, width=1.35, falloff=1.45)
                    _draw_segment(buf, x0, y0, x1, y1, line_amp, width=0.75, falloff=1.65)

        # Triple-layered glowing star nodes (wide halo + crisp halo + blazing pinpoint core)
        for i, (x, y) in enumerate(pts):
            tw = twinkles[i]
            deg_boost = min(0.22, degree[i] * 0.06)
            _add_glow(buf, x, y, 0.24 + deg_boost + 0.14 * tw, 1.55)
            _add_glow(buf, x, y, 0.62 + 0.22 * tw, 0.78)
            _add_glow(buf, x, y, 1.25, 0.42)

        grids.append(_quantize16(buf))

    return "constellation.gif", grids, delay_ms


GENERATORS = (
    make_train_tunnel,
    make_piano_visualizer,
    make_camp_fireflies,
    make_cat_walk,
    make_swimming_koi,
    make_domino_wave,
    make_loading_orbit,
    make_lighthouse_beam,
    make_heartbeat_dual,
    make_constellation,
)
