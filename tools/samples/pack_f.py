"""Pack F: Whimsical, Music & Atmospheric 58 FPS (17 ms/frame) 44x11 animations.

Pure Python stdlib only (no numpy, no Pillow).

Exports:
  - ``COLS = 44``
  - ``ROWS = 11``
  - ``blank_grid()``
  - ``GENERATORS`` (tuple of 10 no-arg functions)

Each generator returns ``(filename, grids, 17)`` where:
  - ``filename`` is a ``.gif`` name
  - ``grids`` has ``120 <= len(grids) <= 240`` frames of exact ``11x44`` grids
    containing ints strictly in ``{0, 1, 2, 3}``
  - ``duration_ms`` is ``17`` (~58.8 FPS)
  - All animations loop seamlessly and use all 4 levels ``{0, 1, 2, 3}``
    meaningfully (so ``{0, 1, 3}`` with ``2 -> 1`` remap also reads cleanly).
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


def _set_max(grid: list[list[int]], x: int, y: int, val: int) -> None:
    if 0 <= x < COLS and 0 <= y < ROWS and val > grid[y][x]:
        grid[y][x] = val


def _clamp01(v: float) -> float:
    if v <= 0.0:
        return 0.0
    if v >= 1.0:
        return 1.0
    return v


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    t = _clamp01((x - edge0) / (edge1 - edge0))
    return t * t * (3.0 - 2.0 * t)


def _quantize(buf: list[list[float]], t1: float = 0.22, t2: float = 0.50, t3: float = 0.80) -> list[list[int]]:
    g = blank_grid()
    for y in range(ROWS):
        row_f = buf[y]
        row_i = g[y]
        for x in range(COLS):
            v = row_f[x]
            if v >= t3:
                row_i[x] = 3
            elif v >= t2:
                row_i[x] = 2
            elif v >= t1:
                row_i[x] = 1
    return g


def _blank_buf() -> list[list[float]]:
    return [[0.0] * COLS for _ in range(ROWS)]


def _add_glow(buf: list[list[float]], cx: float, cy: float, amp: float, sigma: float) -> None:
    if amp <= 0.0 or sigma <= 0.0:
        return
    inv2s2 = 1.0 / (2.0 * sigma * sigma)
    r = int(math.ceil(sigma * 2.8))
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
    r = int(math.ceil(sigma * 2.8))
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
    width: float = 0.72,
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
                v = amp * (1.0 - (dist / width) ** 1.7)
                if v > row[x]:
                    row[x] = v


# ---------------------------------------------------------------------------
# 1. Train Tunnel
# ---------------------------------------------------------------------------
def make_train_tunnel() -> tuple[str, list[list[list[int]]], int]:
    """Glowing express train with lit windows, headlight cone, and steam puffs."""
    rng = random.Random(601)
    n_frames = 180

    # Background stars above the horizon / tunnels
    stars = [
        (rng.uniform(4.0, 39.5), rng.uniform(0.0, 2.2), rng.choice((1, 2)), rng.uniform(0.0, TAU))
        for _ in range(9)
    ]

    # Travel span: headlight starts emerging left, tail vanishes inside right tunnel.
    # Train occupies [head - 32, head], beam reaches [head, head + 13].
    head_start = -12.0
    head_end = 73.0
    span = head_end - head_start

    # Precompute deterministic steam puffs along the loop
    puffs = []
    n_puffs = 18
    for i in range(n_puffs):
        spawn_f = (i * n_frames) / n_puffs
        life = rng.uniform(34.0, 44.0)
        rise_v = rng.uniform(0.085, 0.125)
        drift_v = rng.uniform(0.05, 0.11)
        wobble_p = rng.uniform(0.0, TAU)
        puffs.append((spawn_f, life, rise_v, drift_v, wobble_p))

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        g = blank_grid()
        theta = TAU * f / n_frames
        head_x = head_start + span * (f / n_frames)

        # Twinkling distant stars in open sky
        for sx, sy, mult, phase in stars:
            tw = 0.5 + 0.5 * math.sin(theta * mult + phase)
            ix, iy = int(round(sx)), int(round(sy))
            if 3 <= ix <= 40 and 0 <= iy <= 3:
                if tw > 0.88:
                    _set_max(g, ix, iy, 3)
                elif tw > 0.45:
                    _set_max(g, ix, iy, 1)

        # Rail track and ties
        for x in range(COLS):
            _set_max(g, x, 9, 1)
            if x % 3 == 0:
                _set_max(g, x, 10, 1)

        # Headlight beam cone (soft volumetric cone projecting right from lamp at head_x, y=6)
        lamp_x = head_x + 0.5
        lamp_y = 6.2
        for y in range(3, 10):
            for x in range(max(2, int(lamp_x)), min(COLS - 2, int(lamp_x + 15))):
                dx = x - lamp_x
                if dx < 0.0 or dx > 14.0:
                    continue
                dy = abs(y - lamp_y)
                cone_half = 0.65 + 0.25 * dx
                if dy <= cone_half:
                    falloff = (1.0 - dx / 14.0) * (1.0 - 0.55 * (dy / max(0.5, cone_half)))
                    if dx < 2.2 and dy < 0.9:
                        _set_max(g, x, y, 3)
                    elif falloff > 0.40:
                        _set_max(g, x, y, 2)
                    elif falloff > 0.14:
                        _set_max(g, x, y, 1)

        # Brighten rail immediately under the headlight
        for x in range(max(2, int(lamp_x)), min(COLS - 2, int(lamp_x + 11))):
            dx = x - lamp_x
            if dx < 4.0:
                _set_max(g, x, 9, 3)
            elif dx < 8.5:
                _set_max(g, x, 9, 2)

        # Billowing steam puffs (spawned from chimney at head_x - 2.5, y=3.0)
        for spawn_f, life, rise_v, drift_v, wobble_p in puffs:
            age = (f - spawn_f) % n_frames
            if 0.0 <= age < life:
                spawn_head = head_start + span * (spawn_f / n_frames)
                chim_x = spawn_head - 2.5
                if 2.0 <= chim_x <= 41.5:
                    frac = age / life
                    px = chim_x - drift_v * age + 0.45 * math.sin(frac * TAU * 1.3 + wobble_p)
                    py = 2.8 - rise_v * age
                    rad = 0.55 + 1.25 * frac
                    lvl = 3 if frac < 0.20 else (2 if frac < 0.55 else 1)
                    x0 = max(2, int(math.floor(px - rad)))
                    x1 = min(41, int(math.ceil(px + rad)))
                    y0 = max(0, int(math.floor(py - rad)))
                    y1 = min(4, int(math.ceil(py + rad)))
                    for yy in range(y0, y1 + 1):
                        for xx in range(x0, x1 + 1):
                            if math.hypot(xx - px, yy - py) <= rad:
                                # Slight inner core shading
                                d = math.hypot(xx - px, yy - py)
                                if lvl == 2 and d < 0.45 and frac < 0.35:
                                    _set_max(g, xx, yy, 3)
                                else:
                                    _set_max(g, xx, yy, lvl)

        # Train helper clipped inside tunnel portals [2..41]
        def put_train(tx: float, ty: int, lvl: int) -> None:
            ix = int(round(tx))
            if 2 <= ix <= 41 and 0 <= ty < ROWS:
                _set_max(g, ix, ty, lvl)

        # Locomotive: spans [head_x - 10, head_x]
        # Chimney
        put_train(head_x - 2.5, 3, 2)
        put_train(head_x - 2.5, 4, 2)
        # Boiler top & body
        for ox in range(0, 6):
            put_train(head_x - ox, 5, 2)
            put_train(head_x - ox, 6, 1 if ox in (1, 2, 3) else 2)
            put_train(head_x - ox, 7, 2)
        # Bright headlight lamp
        put_train(head_x, 6, 3)
        # Cowcatcher
        put_train(head_x + 0.8, 8, 2)
        # Cab (ox = 6..10)
        for ox in range(6, 11):
            put_train(head_x - ox, 4, 2)
            put_train(head_x - ox, 5, 2)
            put_train(head_x - ox, 6, 2)
            put_train(head_x - ox, 7, 2)
        # Bright cab window
        put_train(head_x - 8, 5, 3)
        put_train(head_x - 7, 5, 3)
        # Wheels with subtle rotating glint
        wheel_phase = (f // 3) % 2
        for wx_off in (1, 4, 7, 9):
            lvl = 2 if (wx_off + wheel_phase) % 2 == 0 else 1
            put_train(head_x - wx_off, 8, lvl)
            # Subtle under-glow on track under loco
            put_train(head_x - wx_off, 9, 2)

        # Two glowing passenger carriages
        for car_start in (12, 23):
            # Coupler bar
            put_train(head_x - (car_start - 1), 7, 1)
            for ox in range(car_start, car_start + 10):
                # Car roof highlight
                put_train(head_x - ox, 4, 1)
                # Car body walls (1 so windows pop brightly even in {0,1,3}!)
                put_train(head_x - ox, 5, 1)
                put_train(head_x - ox, 6, 1)
                put_train(head_x - ox, 7, 2 if ox in (car_start, car_start + 9) else 1)
            # 3 crisp glowing passenger windows per carriage
            for win_off in (car_start + 1, car_start + 4, car_start + 7):
                put_train(head_x - win_off, 5, 3)
                put_train(head_x - (win_off + 1), 5, 3)
                put_train(head_x - win_off, 6, 3)
                put_train(head_x - (win_off + 1), 6, 3)
            # Wheels
            for wx_off in (car_start + 1, car_start + 2, car_start + 7, car_start + 8):
                lvl = 2 if (wx_off + wheel_phase) % 2 == 0 else 1
                put_train(head_x - wx_off, 8, lvl)

        # Tunnel portal arches framing left (0..2) and right (41..43)
        # Light reflection on inner right portal rim when headlight hits it!
        right_lit = _smoothstep(28.0, 40.0, head_x) * (1.0 - _smoothstep(44.0, 56.0, head_x))
        left_lit = _smoothstep(-14.0, -2.0, head_x) * (1.0 - _smoothstep(4.0, 14.0, head_x))
        for y in range(2, 10):
            # Left portal frame
            g[y][0] = 1
            g[y][1] = 2 if y in (2, 3) else 1
            if y == 2:
                g[y][2] = 2
            elif y == 3:
                g[y][2] = 1
            elif left_lit > 0.35 and 4 <= y <= 8:
                g[y][1] = 2
            # Right portal frame
            g[y][43] = 1
            g[y][42] = 2 if y in (2, 3) else 1
            if y == 2:
                g[y][41] = 2
            elif y == 3:
                g[y][41] = 1
            elif right_lit > 0.35 and 4 <= y <= 8:
                g[y][41] = 3 if right_lit > 0.72 and 5 <= y <= 7 else 2
                g[y][42] = 2
        # Dark tunnel arch top roof edge
        g[2][0] = 1
        g[2][43] = 1
        g[9][0] = 1
        g[9][43] = 1

        grids.append(g)

    return "train_tunnel.gif", grids, DURATION_MS


# ---------------------------------------------------------------------------
# 2. Piano Visualizer (Synthesia style)
# ---------------------------------------------------------------------------
def make_piano_visualizer() -> tuple[str, list[list[list[int]]], int]:
    """Horizontal piano keys with cascading Synthesia-style notes and key glow."""
    n_frames = 192  # 16 eighth-note slots * 12 frames = 192 frames exact
    n_keys = 14     # 2 full octaves (C..B x 2), each key 2 px wide, 1 px gap -> x=1..41
    fall_time = 40.0  # frames taken for note leading edge to drop y=0 -> y=8

    # Black key positions sitting visually between white keys (key indices with sharp on right)
    sharp_after = {0, 1, 3, 4, 5, 7, 8, 10, 11, 12}

    # Catchy 2-bar chord arpeggio melody: Cmaj7 -> Am7 -> Fmaj7 -> G7
    # Tuple: (key_idx 0..13, hit_frame, sustain_frames)
    events: list[tuple[int, float, float]] = [
        # Bar 1 beat 1: Cmaj7
        (0, 0, 18), (4, 12, 16), (7, 24, 14), (11, 36, 16),
        # Harmony bass pulse
        (2, 24, 12),
        # Bar 1 beat 2: Am7
        (5, 48, 18), (7, 60, 14), (9, 72, 16), (12, 84, 14),
        (0, 72, 14),
        # Bar 2 beat 1: Fmaj7
        (3, 96, 18), (5, 108, 16), (8, 120, 14), (10, 132, 18),
        (1, 120, 12),
        # Bar 2 beat 2: G7 -> turnaround
        (4, 144, 16), (6, 156, 14), (9, 168, 16), (13, 180, 14),
        (7, 168, 12),
    ]

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        buf = _blank_buf()

        # Subtle background lane guide lines every 3 px for musical feel
        for k in range(n_keys):
            kx = 1 + k * 3
            for y in range(0, 8):
                if (y + (k % 2)) % 4 == 0:
                    buf[y][kx] = max(buf[y][kx], 0.08)

        # Track press energy & lingering glow per key
        key_glow = [0.0] * n_keys
        key_press = [0.0] * n_keys

        for k_idx, hit_f, sustain in events:
            kx = 1 + k_idx * 3
            # Time until hit (for cascading falling note)
            dt_until = (hit_f - f) % n_frames
            # Time since hit (for pressed key & tail still crossing y=8)
            dt_since = (f - hit_f) % n_frames

            # Active note body: leading edge reaches y=8 at t=hit_f, trailing edge follows by sustain frames.
            # Distance above hit plane in frames: front_t = hit_f - f, back_t = hit_f + sustain - f.
            # Map t in [0, fall_time] -> y in [8.0, -0.5]
            speed = 8.5 / fall_time
            if dt_until <= fall_time + sustain:
                y_front = 8.0 - dt_until * speed
                y_back = y_front - sustain * speed
                # Also handle the sustain tail passing through y=8 while key is pressed
                if dt_since < sustain and dt_until > fall_time:
                    y_front = 8.0
                    y_back = 8.0 - (sustain - dt_since) * speed
            elif dt_since < sustain:
                y_front = 8.0
                y_back = 8.0 - (sustain - dt_since) * speed
            else:
                y_front = -99.0
                y_back = -99.0

            if y_front >= -0.4 and y_back <= 8.0:
                y0 = max(0, int(math.floor(y_back)))
                y1 = min(7, int(math.ceil(y_front)))
                note_len = max(1.0, y_front - y_back)
                for y in range(y0, y1 + 1):
                    # Distance behind leading edge
                    behind = y_front - y
                    if behind < -0.5 or behind > note_len + 0.5:
                        continue
                    frac_tail = _clamp01(behind / note_len)
                    # Bright leading head (3), mid body (2), soft fading tail (1)
                    if behind <= 1.05:
                        val = 1.0
                    else:
                        val = 0.72 - 0.40 * frac_tail
                    buf[y][kx] = max(buf[y][kx], val)
                    buf[y][kx + 1] = max(buf[y][kx + 1], val)

            # Pressed key illumination and lingering afterglow halo
            halo_life = sustain + 20.0
            if dt_since < halo_life:
                if dt_since < sustain:
                    active = 1.0 - 0.18 * (dt_since / sustain)
                    key_press[k_idx] = max(key_press[k_idx], active)
                    key_glow[k_idx] = max(key_glow[k_idx], active)
                    # Rising spark glow right above struck key
                    spark_amp = 0.90 * (1.0 - _clamp01(dt_since / 14.0))
                    if spark_amp > 0.1:
                        _add_glow(buf, kx + 0.5, 7.2 - dt_since * 0.08, spark_amp, 1.35)
                else:
                    fade = 1.0 - (dt_since - sustain) / 20.0
                    key_glow[k_idx] = max(key_glow[k_idx], 0.70 * fade * fade)

        # Render horizontal piano keyboard along y=8..10
        g = _quantize(buf, t1=0.22, t2=0.50, t3=0.80)

        for k in range(n_keys):
            kx = 1 + k * 3
            press = key_press[k]
            glow = key_glow[k]
            # Subtle neighbor spill glow when a key is struck
            if k > 0:
                glow = max(glow, key_glow[k - 1] * 0.45)
            if k + 1 < n_keys:
                glow = max(glow, key_glow[k + 1] * 0.45)

            if press >= 0.65:
                key_lvl = 3
                top_lvl = 3
            elif glow >= 0.42:
                key_lvl = 2
                top_lvl = 2
            else:
                key_lvl = 1
                top_lvl = 1

            # White key base rows y=9..10
            g[9][kx] = key_lvl
            g[9][kx + 1] = key_lvl
            g[10][kx] = key_lvl
            g[10][kx + 1] = key_lvl

            # Key lip row y=8
            if press >= 0.65:
                g[8][kx] = 3
                g[8][kx + 1] = 3
            elif glow >= 0.35:
                g[8][kx] = 2
                g[8][kx + 1] = 2
            else:
                g[8][kx] = 0
                g[8][kx + 1] = 0

            # Sharp/black-key accent divider between white keys on y=8
            if k in sharp_after and kx + 2 < COLS:
                if press >= 0.65 or (k + 1 < n_keys and key_press[k + 1] >= 0.65):
                    g[8][kx + 2] = 2
                else:
                    g[8][kx + 2] = 1

        # Subtle frame ends
        g[9][0] = 1
        g[10][0] = 1
        g[9][43] = 1
        g[10][43] = 1

        grids.append(g)

    return "piano_visualizer.gif", grids, DURATION_MS


# ---------------------------------------------------------------------------
# 3. Camp Fireflies
# ---------------------------------------------------------------------------
def make_camp_fireflies() -> tuple[str, list[list[list[int]]], int]:
    """Tranquil night meadow with swaying grass silhouettes and breathing fireflies."""
    rng = random.Random(603)
    n_frames = 200

    # Meadow grass heights across x=0..43
    grass_h = [1 + int(1.2 + 0.9 * math.sin(x * 0.42) + rng.uniform(0.0, 0.9)) for x in range(COLS)]
    # Gentle taller tufts at left/right sides for framing
    for x in (0, 1, 2, 41, 42, 43):
        grass_h[x] = min(4, grass_h[x] + 1)

    # 13 wandering fireflies with exact integer harmonics for seamless looping
    fireflies = []
    for i in range(13):
        cx = 4.0 + (i * 3.1 + rng.uniform(-1.5, 1.5)) % 36.0
        cy = rng.uniform(1.3, 6.8)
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

        # Soft wandering fireflies with breathing lanterns 0 -> 1 -> 2 -> 3 -> 2 -> 1 -> 0
        for cx, cy, ax, ay, hx, hy, px, py, bf, bp in fireflies:
            fx = cx + ax * math.sin(hx * theta + px)
            fy = cy + ay * math.cos(hy * theta + py)
            # Smooth lantern breathing envelope hitting full off and bright peak
            wave = 0.5 + 0.5 * math.sin(bf * theta + bp)
            # Slight flat-off trough so fireflies genuinely wink out and re-emerge
            breath = _smoothstep(0.18, 0.96, wave)
            if breath > 0.02:
                # Wide soft halo + tight delicate lantern core
                _add_glow_sum(buf, fx, fy, 0.46 * breath, 1.45)
                _add_glow_sum(buf, fx, fy, 0.72 * breath, 0.58)

        g = _quantize(buf, t1=0.20, t2=0.50, t3=0.84)

        # Dim swaying meadow grass silhouettes along the bottom
        for x in range(COLS):
            sway = math.sin(theta * 2.0 + x * 0.25)
            h = grass_h[x]
            top_y = ROWS - h
            for y in range(top_y, ROWS):
                gx = x
                if y == top_y and h >= 3:
                    gx = x + (1 if sway > 0.45 else (-1 if sway < -0.45 else 0))
                if 0 <= gx < COLS:
                    # Keep meadow dim (1) so firefly halos stand out clearly above it
                    if g[y][gx] == 0:
                        g[y][gx] = 1
        # Ensure continuous dark-meadow ground strip on row 10
        for x in range(COLS):
            if g[10][x] == 0:
                g[10][x] = 1

        grids.append(g)

    return "camp_fireflies.gif", grids, DURATION_MS


# ---------------------------------------------------------------------------
# 4. Cat Walk
# ---------------------------------------------------------------------------
def make_cat_walk() -> tuple[str, list[list[list[int]]], int]:
    """Little pixel cat strutting smoothly with bobbing body, tail, and bright eyes."""
    rng = random.Random(604)
    n_frames = 176  # 4 crisp stride cycles across 1 loop (44 frames/stride)
    n_strides = 4

    # Distant quiet night sky stars
    stars = [
        (rng.randint(2, 41), rng.randint(0, 2), rng.choice((1, 2)), rng.uniform(0.0, TAU))
        for _ in range(7)
    ]

    # Cat travels smoothly left -> right wrapping completely off-screen
    x_start = -8.5
    span = 60.0

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        theta = TAU * f / n_frames
        stride = TAU * n_strides * (f / n_frames)
        cx = x_start + span * (f / n_frames)  # center of torso
        bob = -0.35 * abs(math.sin(stride))   # gentle upward bounce twice per stride

        buf = _blank_buf()

        # Soft ground shadow / glow directly beneath cat paws
        for x in range(max(0, int(cx - 7)), min(COLS, int(cx + 8))):
            d = abs(x - cx)
            if d < 5.8:
                fall = 1.0 - d / 5.8
                buf[10][x] = max(buf[10][x], 0.30 + 0.32 * fall)

        # Articulated legs: (hip_x_offset, phase_offset, brightness)
        # Alternating diagonal quadruped gait
        legs = [
            (-3.2, 0.0, 0.56),            # far hind leg
            (2.8, math.pi, 0.56),         # far front leg
            (-2.3, math.pi, 0.78),        # near hind leg
            (3.6, 0.0, 0.78),             # near front leg
        ]
        for hip_ox, leg_phase, leg_amp in legs:
            swing = math.sin(stride + leg_phase)
            lift = max(0.0, math.cos(stride + leg_phase)) * 1.15
            hip_x = cx + hip_ox
            hip_y = 6.9 + bob
            paw_x = hip_x + swing * 1.55
            paw_y = 9.5 - lift
            _draw_segment(buf, hip_x, hip_y, paw_x, paw_y, leg_amp, width=0.82)

        # Swinging sinuous S-curve tail rising from rump
        rump_x = cx - 4.1
        rump_y = 5.6 + bob
        prev_x, prev_y = rump_x, rump_y
        for seg in range(1, 6):
            t_seg = seg / 5.0
            tx = rump_x - seg * 0.92 + 0.45 * math.sin(stride - seg * 0.7)
            ty = rump_y - seg * 0.78 + 0.65 * t_seg * math.cos(stride * 0.5 - seg * 0.6)
            lvl = 0.66 if seg < 4 else 0.78
            _draw_segment(buf, prev_x, prev_y, tx, ty, lvl, width=0.82)
            prev_x, prev_y = tx, ty

        # Sleek cat body (core bright 2, underside 1)
        _draw_segment(buf, cx - 3.6, 5.8 + bob, cx + 3.2, 5.5 + bob, 0.70, width=1.65)
        # Back highlight ridge (strictly below t3=0.88 so only eyes/bell hit 3)
        _draw_segment(buf, cx - 3.0, 5.0 + bob, cx + 2.6, 4.8 + bob, 0.78, width=0.95)

        # Neck & Head (facing right)
        hx = cx + 4.3
        hy = 3.7 + bob * 1.25
        _draw_segment(buf, cx + 2.7, 5.2 + bob, hx - 0.5, hy + 0.6, 0.72, width=1.25)
        _add_glow(buf, hx, hy, 0.80, 1.35)

        # Pointed ears (3/4 profile silhouette)
        _draw_segment(buf, hx - 1.1, hy - 0.8, hx - 1.3, hy - 2.3, 0.78, width=0.72)
        _draw_segment(buf, hx + 0.6, hy - 0.8, hx + 0.9, hy - 2.2, 0.78, width=0.72)

        # Quantize body first so crisp eyes & collar bell sit cleanly on top
        g = _quantize(buf, t1=0.20, t2=0.50, t3=0.88)

        # Distant twinkling stars (drawn behind cat)
        for sx, sy, mult, phase in stars:
            if g[sy][sx] == 0:
                tw = 0.5 + 0.5 * math.sin(theta * mult + phase)
                if tw > 0.86:
                    g[sy][sx] = 3
                elif tw > 0.42:
                    g[sy][sx] = 1

        # Crisp bright eyes (3) and subtle nose/bell sparkle
        ex1 = int(round(hx + 0.1))
        ex2 = int(round(hx + 1.2))
        ey = int(round(hy - 0.2))
        _set_max(g, ex1, ey, 3)
        _set_max(g, ex2, ey, 3)
        # Tiny bright ear-tip / nose glint for charm
        _set_max(g, int(round(hx + 0.7)), int(round(hy + 1.4)), 3)  # bright collar bell!

        # Subtle crisp ground line glow directly beneath the cat
        for x in range(max(0, int(round(cx - 2))), min(COLS, int(round(cx + 3)))):
            if g[10][x] >= 1:
                g[10][x] = 1
        _set_max(g, int(round(cx)), 10, 2)

        grids.append(g)

    return "cat_walk.gif", grids, DURATION_MS


# ---------------------------------------------------------------------------
# 5. Swimming Koi
# ---------------------------------------------------------------------------
def make_swimming_koi() -> tuple[str, list[list[list[int]]], int]:
    """Graceful undulating koi fish gliding along a figure-8 pond path."""
    n_frames = 200
    n_swim_cycles = 5  # exact integer body wiggles per loop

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
        swim_phase = TAU * n_swim_cycles * u_head
        buf = _blank_buf()

        # Expanding V-shaped water wake ripples trailing behind the koi
        for w_idx in range(1, 20):
            u_w = (u_head - w_idx * 0.0155) % 1.0
            wx, wy = path_pos(u_w)
            tx, ty = path_tangent(u_w)
            nx, ny = -ty, tx
            age = w_idx / 20.0
            spread = 1.1 + age * 3.8
            amp = (0.42 if w_idx < 5 else 0.34) * (1.0 - 0.72 * age)
            for side in (-1.0, 1.0):
                rx = wx + nx * side * spread
                ry = wy + ny * side * spread
                _add_glow(buf, rx, ry, amp, 0.92)

        # Sample koi spine points behind head with undulating lateral wave
        spine: list[tuple[float, float, float, float, float]] = []
        n_seg = 18
        for i in range(n_seg + 1):
            s = i / n_seg  # 0 at snout, 1 at tail tip
            u_s = (u_head - s * 0.145) % 1.0
            bx, by = path_pos(u_s)
            tx, ty = path_tangent(u_s)
            nx, ny = -ty, tx
            # Lateral swimming wave increases smoothly toward tail
            amp_lat = 0.08 + 1.25 * (s ** 1.65)
            wave = amp_lat * math.sin(swim_phase - s * 4.4)
            spine.append((bx + nx * wave, by + ny * wave, nx, ny, s))

        # Pectoral side fins near shoulders (s ~ 0.28)
        sx, sy, snx, sny, _ = spine[5]
        flap = 0.35 * math.sin(swim_phase - 1.1)
        for side in (-1.0, 1.0):
            fx_end = sx + snx * side * (2.35 + flap * side) - sny * side * 0.7
            fy_end = sy + sny * side * (2.35 + flap * side) + snx * side * 0.7
            _draw_segment(buf, sx, sy, fx_end, fy_end, 0.68, width=0.90)

        # Forked caudal tail fin at s = 1.0
        tx0, ty0, tnx, tny, _ = spine[-1]
        tx_prev, ty_prev, _, _, _ = spine[-2]
        tdx, tdy = tx0 - tx_prev, ty0 - ty_prev
        tlen = math.hypot(tdx, tdy)
        if tlen > 1e-6:
            tdx /= tlen
            tdy /= tlen
        for side in (-1.0, 1.0):
            tip_x = tx0 + tdx * 2.1 + tnx * side * 1.45
            tip_y = ty0 + tdy * 2.1 + tny * side * 1.45
            _draw_segment(buf, tx0, ty0, tip_x, tip_y, 0.72, width=0.88)

        # Main koi body: plump rounded head (3), tapering to tail (2)
        for i in range(n_seg):
            x0, y0, _, _, s0 = spine[i]
            x1, y1, _, _, s1 = spine[i + 1]
            s_mid = 0.5 * (s0 + s1)
            # Width profile
            if s_mid < 0.22:
                w = 1.15 + 3.4 * s_mid
            else:
                w = 1.90 * (1.0 - 0.72 * ((s_mid - 0.22) / 0.78))
            # Head & body bright 3, tail transitions smoothly to 2
            lvl = 1.05 if s_mid < 0.58 else (0.76 if s_mid < 0.84 else 0.62)
            _draw_segment(buf, x0, y0, x1, y1, lvl, width=max(0.75, w))

        # Subtle bow wake right ahead of snout
        hx, hy, hnx, hny, _ = spine[0]
        _add_glow(buf, hx + hnx * 1.6, hy + hny * 1.6, 0.34, 0.85)
        _add_glow(buf, hx - hnx * 1.6, hy - hny * 1.6, 0.34, 0.85)

        grids.append(_quantize(buf, t1=0.18, t2=0.52, t3=0.86))

    return "swimming_koi.gif", grids, DURATION_MS


# ---------------------------------------------------------------------------
# 6. Domino Wave
# ---------------------------------------------------------------------------
def make_domino_wave() -> tuple[str, list[list[list[int]]], int]:
    """Row of 22 tall upright bars rippling seamlessly in a Mexican/domino wave."""
    n_frames = 160
    n_bars = 22

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        theta = TAU * f / n_frames
        buf = _blank_buf()

        for i in range(n_bars):
            base_x = i * 2.0 + 0.3
            # Two crisp smooth cascade waves per loop traveling left -> right
            phase = (theta * 1.0 - (i / n_bars) * TAU) % TAU
            # Signed distance around wave crest at phase = 0
            u = phase
            if u > math.pi:
                u -= TAU

            # Crisp asymmetric wave envelope: fast rise -> bright peak -> tilted domino fall -> settle
            if -0.65 <= u <= 0.0:
                # Anticipation lift into peak
                r = _smoothstep(-0.65, 0.0, u)
                height = 7.0 + 3.4 * r
                tilt = -0.25 * r
                amp = 0.38 + 0.65 * r
            elif 0.0 < u <= 1.25:
                # Domino falling right into gap and rebounding
                p = u / 1.25
                height = 10.4 - 4.8 * math.sin(p * math.pi) + 0.4 * (1.0 - p)
                tilt = 1.05 * math.sin(p * math.pi)
                amp = 1.03 - 0.50 * p
            else:
                # Calm resting upright bar with tiny breathing pulse
                breath = 0.5 + 0.5 * math.cos(u)
                height = 6.7 + 0.4 * breath
                tilt = 0.0
                amp = 0.34 + 0.06 * breath

            y_bottom = 10.0
            y_top = max(0.0, y_bottom - height)
            x_top = base_x + tilt

            # Draw tilted domino bar into float buffer
            steps = 12
            for s in range(steps + 1):
                frac = s / steps
                px = base_x + (x_top - base_x) * frac
                py = y_bottom + (y_top - y_bottom) * frac
                # Slight bright cap highlight on top half
                seg_amp = amp + (0.14 * frac if amp > 0.5 else 0.0)
                ix = int(round(px))
                iy = int(round(py))
                if 0 <= ix < COLS and 0 <= iy < ROWS:
                    if seg_amp > buf[iy][ix]:
                        buf[iy][ix] = seg_amp
                # Soft subpixel bleed when tilted for silky motion at 58 FPS
                frac_x = px - math.floor(px)
                x_lo = int(math.floor(px))
                x_hi = x_lo + 1
                if 0 <= iy < ROWS:
                    if 0 <= x_lo < COLS:
                        v_lo = seg_amp * (1.0 - 0.45 * frac_x)
                        if v_lo > buf[iy][x_lo]:
                            buf[iy][x_lo] = v_lo
                    if 0 <= x_hi < COLS and frac_x > 0.12:
                        v_hi = seg_amp * frac_x * 0.92
                        if v_hi > buf[iy][x_hi]:
                            buf[iy][x_hi] = v_hi

        g = _quantize(buf, t1=0.22, t2=0.52, t3=0.82)
        grids.append(g)

    return "domino_wave.gif", grids, DURATION_MS


# ---------------------------------------------------------------------------
# 7. Loading Orbit (stadium pill race-track)
# ---------------------------------------------------------------------------
def make_loading_orbit() -> tuple[str, list[list[list[int]]], int]:
    """Minimal UI orbiter: glowing beads chasing around a wide pill loop with easing."""
    n_frames = 150

    cx, cy = 21.5, 5.0
    half_straight = 16.0  # straight spans x in [5.5, 37.5]
    radius = 4.15
    straight_len = 2.0 * half_straight
    arc_len = math.pi * radius
    perim = 2.0 * straight_len + 2.0 * arc_len

    def pill_point(u: float) -> tuple[float, float]:
        d = (u % 1.0) * perim
        if d < straight_len:
            # Top straight, left -> right
            return (cx - half_straight + d, cy - radius)
        d -= straight_len
        if d < arc_len:
            # Right semicircle, top -> bottom
            ang = -0.5 * math.pi + d / radius
            return (cx + half_straight + radius * math.cos(ang), cy + radius * math.sin(ang))
        d -= arc_len
        if d < straight_len:
            # Bottom straight, right -> left
            return (cx + half_straight - d, cy + radius)
        d -= straight_len
        # Left semicircle, bottom -> top
        ang = 0.5 * math.pi + d / radius
        return (cx - half_straight + radius * math.cos(ang), cy + radius * math.sin(ang))

    # Variable speed monotonic easing function
    def ease_u(t: float, phase: float) -> float:
        w = (t + phase) % 1.0
        # du/dw = 1 + 0.095*2*pi*cos(2*pi*w) in [0.40, 1.60] -> silky elastic chasing
        return (w + 0.095 * math.sin(TAU * w)) % 1.0

    # Precompute faint pill track pixels (sparse every ~3 px for sleek UI vibe)
    track_pts = set()
    for i in range(44):
        tx, ty = pill_point(i / 44.0)
        track_pts.add((int(round(tx)), int(round(ty))))

    # 3 beads chasing around the loop with slight phase offsets
    beads = [0.0, 0.075, 0.50]

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        t = f / n_frames
        buf = _blank_buf()

        # Draw each bead with smooth glowing trail
        for b_idx, phase in enumerate(beads):
            trail_len = 0.14 if b_idx == 0 else (0.11 if b_idx == 1 else 0.15)
            steps = 30
            for s in range(steps + 1):
                frac = s / steps  # 0 at head, 1 at tail end
                u_s = ease_u(t - frac * trail_len, phase)
                px, py = pill_point(u_s)
                if frac < 0.10:
                    amp = 1.15
                    sigma = 0.92
                else:
                    fade = 1.0 - (frac - 0.10) / 0.90
                    amp = 0.85 * (fade ** 1.35)
                    sigma = 0.72
                _add_glow(buf, px, py, amp, sigma)

        g = _quantize(buf, t1=0.22, t2=0.52, t3=0.80)

        # Overlay subtle sparse pill guide dots where empty
        for tx, ty in track_pts:
            if 0 <= tx < COLS and 0 <= ty < ROWS and g[ty][tx] == 0:
                g[ty][tx] = 1

        grids.append(g)

    return "loading_orbit.gif", grids, DURATION_MS


# ---------------------------------------------------------------------------
# 8. Lighthouse Beam
# ---------------------------------------------------------------------------
def make_lighthouse_beam() -> tuple[str, list[list[list[int]]], int]:
    """Coastal lighthouse casting a 3D sweeping light beam over shimmering ocean."""
    rng = random.Random(608)
    n_frames = 180

    tx_center = 21.5
    lantern_y = 2.0

    stars = [
        (rng.randint(0, 43), rng.randint(0, 5), rng.choice((1, 2, 3)), rng.uniform(0.0, TAU))
        for _ in range(14)
    ]
    # Keep stars clear of lighthouse tower column
    stars = [s for s in stars if abs(s[0] - tx_center) > 3.2]

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        theta = TAU * f / n_frames
        buf = _blank_buf()

        # 3D azimuth rotation: bx = horizontal sweep, bz = depth toward viewer
        bx = math.cos(theta)
        bz = math.sin(theta)
        abs_bx = abs(bx)

        # Volumetric rotating light beam projected onto 2D sky
        # Sweeps cleanly right -> front flare -> left -> behind tower
        front_blend = _smoothstep(-0.35, 0.35, bz)
        if abs_bx > 0.08:
            beam_dir = 1.0 if bx >= 0.0 else -1.0
            reach = 22.0 * abs_bx + 3.0
            front_boost = 0.62 + 0.48 * front_blend
            for y in range(0, 8):
                for x in range(COLS):
                    dx = (x - tx_center) * beam_dir
                    if dx < 0.5 or dx > reach:
                        continue
                    # Gentle upward/horizontal cone centered at lantern_y
                    dy = abs(y - lantern_y)
                    cone_half = 0.55 + 0.165 * dx * (0.75 + 0.35 * max(0.0, bz))
                    if dy <= cone_half:
                        dist_f = 1.0 - (dx / reach) ** 1.15
                        ang_f = 1.0 - 0.68 * (dy / max(0.5, cone_half))
                        val = dist_f * ang_f * front_boost * 1.18
                        if val > buf[y][x]:
                            buf[y][x] = val

        # Bright dazzling bloom when lantern rotates directly toward the viewer (bz near +1)
        _add_glow(buf, tx_center, lantern_y, 0.90 + 0.35 * max(0.0, bz), 0.95 + 1.25 * max(0.0, bz))

        # Quantize sky & beam
        g = _quantize(buf, t1=0.20, t2=0.46, t3=0.78)

        # Twinkling night stars in sky where beam isn't brighter
        for sx, sy, mult, phase in stars:
            tw = 0.5 + 0.5 * math.sin(theta * mult + phase)
            if tw > 0.90:
                _set_max(g, sx, sy, 3)
            elif tw > 0.45:
                _set_max(g, sx, sy, 1)

        # Shimmering dark ocean water rows y=8..10 with moving beam reflection!
        beam_ref_x = tx_center + bx * 14.0
        for y in range(8, ROWS):
            for x in range(COLS):
                ripple = math.sin(x * 0.65 - theta * (2.0 + (y - 8)) + y * 1.7)
                # Ambient ocean shimmer
                if y == 8:
                    lvl = 1 if ripple > 0.10 else 0
                elif y == 9:
                    lvl = 1 if ripple > -0.25 else 0
                else:
                    lvl = 1 if ripple > -0.55 else 0

                # Bright ocean reflection tracking sweeping beam smoothly across front
                ref_vis = _smoothstep(-0.25, 0.35, bz)
                if ref_vis > 0.02:
                    d_ref = abs(x - beam_ref_x)
                    ref_width = 5.5 + 3.0 * (y - 8)
                    if d_ref < ref_width and ripple > -0.35:
                        strength = (1.0 - d_ref / ref_width) * ref_vis
                        if strength > 0.66 and ripple > 0.25:
                            lvl = max(lvl, 3)
                        elif strength > 0.32:
                            lvl = max(lvl, 2)
                        elif strength > 0.12:
                            lvl = max(lvl, 1)
                g[y][x] = lvl

        # Rocky island cliff base beneath the lighthouse
        for x in range(17, 27):
            g[9][x] = 1
            g[10][x] = 1
        for x in range(18, 26):
            g[8][x] = 2 if (x in (19, 24) and bz > 0.1) else 1
        for x in range(19, 25):
            g[7][x] = 1

        # Lighthouse tower silhouette with alternating stripes (drawn over behind-beam)
        tower_rows = [
            (7, (19, 20, 21, 22, 23, 24), 1),
            (6, (20, 21, 22, 23), 2),
            (5, (20, 21, 22, 23), 1),
            (4, (20, 21, 22, 23), 2),
            (3, (20, 21, 22, 23), 1),  # gallery deck
        ]
        for y, xs, base_lvl in tower_rows:
            for x in xs:
                g[y][x] = base_lvl
        # Slight side rim highlight tracking beam side
        if abs_bx > 0.2:
            rim_x = 23 if bx > 0 else 20
            g[5][rim_x] = 2
            g[7][rim_x + (1 if bx > 0 else -1)] = 2

        # Lantern room dome & blazing beacon core (3)
        g[0][21] = 1
        g[0][22] = 1
        g[1][21] = 3
        g[1][22] = 3
        g[2][21] = 3
        g[2][22] = 3
        if bz > 0.45:
            _set_max(g, 20, 2, 2)
            _set_max(g, 23, 2, 2)
            _set_max(g, 20, 1, 2)
            _set_max(g, 23, 1, 2)

        grids.append(g)

    return "lighthouse_beam.gif", grids, DURATION_MS


# ---------------------------------------------------------------------------
# 9. Heartbeat Dual (Stereo ECG waveforms sweeping in opposite directions)
# ---------------------------------------------------------------------------
def make_heartbeat_dual() -> tuple[str, list[list[list[int]]], int]:
    """Two interleaved stereo ECG waveforms sweeping in opposite directions."""
    n_frames = 160
    sweeps = 2  # 2 clean sweeps across display per loop (80 frames per sweep)

    def ecg_offset(p: float) -> float:
        """Classic P-Q-R-S-T cardiac pulse shape in pixels (negative = upward spike)."""
        p = p % 1.0
        val = 0.0
        # P wave
        val -= 0.55 * math.exp(-((p - 0.18) / 0.045) ** 2)
        # Q dip
        val += 0.65 * math.exp(-((p - 0.31) / 0.018) ** 2)
        # Sharp tall R spike
        val -= 2.95 * math.exp(-((p - 0.36) / 0.021) ** 2)
        # S dip
        val += 1.05 * math.exp(-((p - 0.41) / 0.022) ** 2)
        # Soft T wave
        val -= 0.85 * math.exp(-((p - 0.62) / 0.068) ** 2)
        return val

    # Precompute 2 full heartbeat cycles across the 44 px width for each channel
    upper_y = [3.15 + ecg_offset((x / COLS) * 2.0 + 0.08) for x in range(COLS)]
    lower_y = [7.65 - ecg_offset((x / COLS) * 2.0 + 0.58) * 0.92 for x in range(COLS)]

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        # Upper sweeps left -> right; lower sweeps right -> left
        head_u = ((f * sweeps) / n_frames * COLS) % COLS
        head_l = ((1.0 - (f * sweeps) / n_frames) * COLS) % COLS

        buf = _blank_buf()

        def render_channel(ys: list[float], head: float, direction: float) -> None:
            for x in range(COLS):
                # Circular distance behind the moving sweep head
                if direction > 0:
                    age = (head - x) % COLS
                else:
                    age = (x - head) % COLS

                # Erase bar gap of 5 px immediately ahead of the sweep head
                if age > COLS - 5.0:
                    continue

                if age < 9.5:
                    amp = 1.05
                elif age < 23.0:
                    amp = 0.72 - 0.14 * ((age - 9.5) / 13.5)
                else:
                    amp = 0.44 - 0.18 * ((age - 23.0) / (COLS - 28.0))

                # Connect adjacent columns smoothly so steep QRS spikes stay unbroken
                if x + 1 < COLS:
                    age_next = (head - (x + 1)) % COLS if direction > 0 else ((x + 1) - head) % COLS
                    if age_next <= COLS - 5.0:
                        _draw_segment(buf, float(x), ys[x], float(x + 1), ys[x + 1], amp, width=0.82)
                else:
                    _add_glow(buf, float(x), ys[x], amp, 0.55)

            # Bright leading scan dot glow at head
            hi = int(head) % COLS
            hf = head - math.floor(head)
            hn = (hi + 1) % COLS
            hy = ys[hi] * (1.0 - hf) + ys[hn] * hf
            _add_glow(buf, head, hy, 1.30, 1.15)

        render_channel(upper_y, head_u, +1.0)
        render_channel(lower_y, head_l, -1.0)

        g = _quantize(buf, t1=0.20, t2=0.50, t3=0.80)

        # Ultra-subtle center monitor divider ticks on y=5 where empty
        for x in range(2, COLS, 6):
            if g[5][x] == 0:
                g[5][x] = 1

        grids.append(g)

    return "heartbeat_dual.gif", grids, DURATION_MS


# ---------------------------------------------------------------------------
# 10. Constellation (drifting star network with fading edges)
# ---------------------------------------------------------------------------
def make_constellation() -> tuple[str, list[list[list[int]]], int]:
    """Drifting network of glowing stars connected by smoothly fading constellation lines."""
    rng = random.Random(610)
    n_frames = 220
    threshold = 12.2

    # 11 main constellation nodes on smooth closed orbits across 44x11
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

    # 5 quiet background dust stars
    bg_stars = [
        (rng.randint(1, 42), rng.randint(0, 10), rng.uniform(0.0, TAU))
        for _ in range(5)
    ]

    grids: list[list[list[int]]] = []

    for f in range(n_frames):
        theta = TAU * f / n_frames
        buf = _blank_buf()

        # Compute drifting node positions
        pts = []
        for bx, by, ax, ay, hx, hy, px, py, tw_p in nodes:
            x = bx + ax * math.sin(hx * theta + px)
            y = by + ay * math.cos(hy * theta + py)
            x = max(1.0, min(COLS - 2.0, x))
            y = max(0.8, min(ROWS - 1.8, y))
            pts.append((x, y, tw_p))

        # Draw shaded constellation lines between pairs within threshold distance
        degree = [0] * len(pts)
        for i in range(len(pts)):
            x0, y0, _ = pts[i]
            for j in range(i + 1, len(pts)):
                x1, y1, _ = pts[j]
                dx = x1 - x0
                dy = (y1 - y0) * 1.15
                d = math.hypot(dx, dy)
                if d < threshold:
                    degree[i] += 1
                    degree[j] += 1
                    strength = _smoothstep(threshold, 3.2, d)
                    # Close connections glow 2, distant fade smoothly through 1 -> 0
                    line_amp = 0.24 + 0.44 * strength
                    _draw_segment(buf, x0, y0, x1, y1, line_amp, width=0.72)

        # Draw glowing star nodes with subtle twinkle halo
        for i, (x, y, tw_p) in enumerate(pts):
            tw = 0.5 + 0.5 * math.sin(theta * 2.0 + tw_p)
            halo_amp = 0.34 + (0.18 if degree[i] >= 2 else 0.0) + 0.14 * tw
            _add_glow(buf, x, y, halo_amp, 1.15)
            # Ensure crisp star core at level 3
            _add_glow(buf, x, y, 1.25, 0.50)

        g = _quantize(buf, t1=0.20, t2=0.50, t3=0.82)

        # Force exact node cores to 3 so drifting stars never drop below peak brightness
        for x, y, _ in pts:
            _set_max(g, int(round(x)), int(round(y)), 3)

        # Distant quiet twinkling background stars where empty
        for sx, sy, phase in bg_stars:
            if g[sy][sx] == 0 and math.sin(theta * 2.0 + phase) > 0.25:
                g[sy][sx] = 1

        grids.append(g)

    return "constellation.gif", grids, DURATION_MS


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
