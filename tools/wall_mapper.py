#!/usr/bin/env python3
"""Webcam fiducial auto-mapper for randomly placed Badge Magic RF Video Walls.

Pure NumPy + Pillow + scipy.ndimage implementation (no OpenCV required).
Uses a 2-step spatial + temporal fiducial sequence broadcast via GWC!:
  1. Dark reference frame (cmd=3, arg=7)
  2. Solid all-ON frame (cmd=1) -> detect badge blobs, PCA axes & 4 corners
  3. Top-left quadrant frame (cmd=2) -> disambiguate 0/180 deg orientation
  4. 5-bit binary ID frames (cmd=3, arg=0..4) -> decode slot = id - 1
  5. Resume normal display (cmd=0)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parent))
import send_gif

ROWS = send_gif.ROWS  # 11
COLS = send_gif.COLS  # 44


@dataclass
class BadgePose:
    slot: int
    corners: list[tuple[float, float]]  # [TL, TR, BR, BL] in source image pixels
    center: tuple[float, float]
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot": int(self.slot),
            "corners": [[float(x), float(y)] for x, y in self.corners],
            "center": [float(self.center[0]), float(self.center[1])],
            "confidence": float(self.confidence),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "BadgePose":
        corners = [(float(x), float(y)) for x, y in d["corners"]]
        center = (float(d["center"][0]), float(d["center"][1]))
        return cls(
            slot=int(d["slot"]),
            corners=corners,
            center=center,
            confidence=float(d.get("confidence", 1.0)),
        )


@dataclass
class WallLayout:
    src_w: int
    src_h: int
    badges: list[BadgePose] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)

    def save(self, path: str | Path) -> None:
        p = Path(path)
        payload = {
            "src_w": int(self.src_w),
            "src_h": int(self.src_h),
            "created_at": float(self.created_at),
            "badges": [b.to_dict() for b in sorted(self.badges, key=lambda b: b.slot)],
        }
        p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "WallLayout":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            src_w=int(data["src_w"]),
            src_h=int(data["src_h"]),
            created_at=float(data.get("created_at", 0.0)),
            badges=[BadgePose.from_dict(b) for b in data.get("badges", [])],
        )


def _luma(rgb: np.ndarray) -> np.ndarray:
    """Max-channel luminance so red, yellow, and blown-out white LEDs score equally."""
    return np.max(rgb, axis=2).astype(np.float32)


def _pca_corners(ys: np.ndarray, xs: np.ndarray) -> tuple[list[tuple[float, float]], np.ndarray, np.ndarray, np.ndarray]:
    """Return [c0, c1, c2, c3] rectangle corners, center, major axis u, minor axis v."""
    pts = np.column_stack((xs.astype(np.float32), ys.astype(np.float32)))
    center = np.mean(pts, axis=0)
    centered = pts - center
    cov = np.cov(centered, rowvar=False)
    eigvals, eigvecs = np.linalg.eigh(cov)
    # Largest eigenvalue = major axis (badge width = 44 LEDs)
    u = eigvecs[:, 1].astype(np.float32)
    v = eigvecs[:, 0].astype(np.float32)
    # Ensure right-handed frame (u x v > 0 in image coords where y points down)
    if u[0] * v[1] - u[1] * v[0] < 0.0:
        v = -v

    pu = centered @ u
    pv = centered @ v
    # 1st/99th percentiles reject sparse bloom outliers cleanly
    u0, u1 = np.percentile(pu, [1.0, 99.0])
    v0, v1 = np.percentile(pv, [1.0, 99.0])
    # Slightly widen to cover outer LED centers nicely
    du = max(1.0, float(u1 - u0)) * 0.02
    dv = max(1.0, float(v1 - v0)) * 0.04
    u0 -= du
    u1 += du
    v0 -= dv
    v1 += dv

    # Order: [TL, TR, BR, BL]
    corners = [
        tuple((center + u0 * u + v0 * v).tolist()),
        tuple((center + u1 * u + v0 * v).tolist()),
        tuple((center + u1 * u + v1 * v).tolist()),
        tuple((center + u0 * u + v1 * v).tolist()),
    ]
    return corners, center, u, v


def _sample_quad_means(luma_img: np.ndarray, corners: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    """Compute mean luminance in the 4 quadrants [TL, TR, BR, BL] of a detected quad."""
    h, w = luma_img.shape
    tl, tr, br, bl = [np.array(c, dtype=np.float32) for c in corners]

    def _mean_in(u_lo: float, u_hi: float, v_lo: float, v_hi: float) -> float:
        us = np.linspace(u_lo, u_hi, 10, dtype=np.float32)
        vs = np.linspace(v_lo, v_hi, 6, dtype=np.float32)
        uu, vv = np.meshgrid(us, vs)
        top = tl[None, None, :] * (1.0 - uu[:, :, None]) + tr[None, None, :] * uu[:, :, None]
        bot = bl[None, None, :] * (1.0 - uu[:, :, None]) + br[None, None, :] * uu[:, :, None]
        pts = top * (1.0 - vv[:, :, None]) + bot * vv[:, :, None]
        ix = np.clip(np.round(pts[:, :, 0]).astype(np.int32), 0, w - 1)
        iy = np.clip(np.round(pts[:, :, 1]).astype(np.int32), 0, h - 1)
        return float(np.mean(luma_img[iy, ix]))

    q_tl = _mean_in(0.08, 0.34, 0.10, 0.42)
    q_tr = _mean_in(0.66, 0.92, 0.10, 0.42)
    q_br = _mean_in(0.66, 0.92, 0.58, 0.90)
    q_bl = _mean_in(0.08, 0.34, 0.58, 0.90)
    return (q_tl, q_tr, q_br, q_bl)


@dataclass
class CalibrationReport:
    layout: WallLayout
    peak_diff: float = 0.0
    threshold: float = 0.0
    accepted: list[str] = field(default_factory=list)
    rejected: list[tuple[list[tuple[float, float]], str]] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    preview_rgb: np.ndarray | None = None


def analyze_calibration_frames(
    bg_rgb: np.ndarray,
    all_rgb: np.ndarray,
    tl_rgb: np.ndarray,
    bit_rgbs: list[np.ndarray],
    min_area: int = 120,
    debug_dir: str | Path | None = None,
) -> CalibrationReport:
    """Detect badges and return a CalibrationReport with accepted/rejected diagnostics."""
    h, w = all_rgb.shape[:2]
    bg_l = _luma(bg_rgb)
    all_diff = np.clip(_luma(all_rgb) - bg_l, 0.0, 255.0)
    tl_diff = np.clip(_luma(tl_rgb) - bg_l, 0.0, 255.0)
    bit_diffs = [np.clip(_luma(im) - bg_l, 0.0, 255.0) for im in bit_rgbs]

    peak = float(np.percentile(all_diff, 99.5))
    logs: list[str] = []
    accepted: list[str] = []
    rejected: list[tuple[list[tuple[float, float]], str]] = []

    if peak < 25.0:
        logs.append(
            f"No bright badges seen (peak={peak:.1f} < 25) — check camera selection, aim, exposure, or USB TX."
        )
        return CalibrationReport(
            layout=WallLayout(src_w=w, src_h=h, badges=[]),
            peak_diff=peak,
            threshold=0.0,
            accepted=accepted,
            rejected=rejected,
            logs=logs,
            preview_rgb=all_rgb.copy(),
        )

    # Balance mixed-brightness badges while preventing bloom from merging close neighbors
    thr = max(25.0, min(85.0, peak * 0.35))
    logs.append(f"Frame stats: {w}x{h}, peak_diff={peak:.1f}, threshold={thr:.1f}")
    mask = all_diff >= thr

    # Bridge gaps between individual charlieplexed LED dots without merging adjacent badges
    struct = np.ones((3, 3), dtype=bool)
    mask = ndimage.binary_closing(mask, structure=struct, iterations=1)
    mask = ndimage.binary_fill_holes(mask)

    labeled, num = ndimage.label(mask)
    if num == 0:
        logs.append("Threshold produced 0 candidate regions.")
        return CalibrationReport(
            layout=WallLayout(src_w=w, src_h=h, badges=[]),
            peak_diff=peak,
            threshold=thr,
            accepted=accepted,
            rejected=rejected,
            logs=logs,
            preview_rgb=all_rgb.copy(),
        )

    slices = ndimage.find_objects(labeled)
    used_slots: dict[int, tuple[BadgePose, str]] = {}

    for label_id in range(1, num + 1):
        sl = slices[label_id - 1]
        if sl is None:
            continue
        sub = labeled[sl] == label_id
        area = int(np.count_nonzero(sub))
        if area < 40:
            continue
        ys_local, xs_local = np.where(sub)
        ys = ys_local + sl[0].start
        xs = xs_local + sl[1].start

        # Per-component adaptive refinement so bloom around a bright white badge doesn't bloat its box
        comp_vals = all_diff[ys, xs]
        comp_p95 = float(np.percentile(comp_vals, 95))
        if comp_p95 < 20.0:
            continue
        comp_thr = max(20.0, 0.35 * comp_p95)
        keep = comp_vals >= comp_thr
        if int(np.count_nonzero(keep)) >= max(40, min_area // 3):
            ys_fit = ys[keep]
            xs_fit = xs[keep]
        else:
            ys_fit = ys
            xs_fit = xs

        corners, center, _u, _v = _pca_corners(ys_fit, xs_fit)
        cx, cy = float(center[0]), float(center[1])
        if area < min_area:
            reason = f"too small (area={area} < {min_area})"
            rejected.append((corners, "small"))
            logs.append(f"  REJECT blob @({cx:.0f},{cy:.0f}): {reason}")
            continue

        # Aspect check: 44x11 badges are ~4:1 (accept 1.8..7.2 for perspective/tilt)
        w_len = float(np.hypot(corners[1][0] - corners[0][0], corners[1][1] - corners[0][1]))
        h_len = float(np.hypot(corners[3][0] - corners[0][0], corners[3][1] - corners[0][1]))
        if h_len < 4.0 or w_len < 12.0:
            rejected.append((corners, "tiny"))
            logs.append(f"  REJECT blob @({cx:.0f},{cy:.0f}): degenerate size {w_len:.1f}x{h_len:.1f}")
            continue
        aspect = w_len / h_len
        if aspect < 1.8 or aspect > 7.2:
            reason = f"aspect={aspect:.2f} (expected 1.8..7.2 — badges may be merged or tilted; lower exposure or add spacing)"
            rejected.append((corners, f"asp {aspect:.1f}"))
            logs.append(f"  REJECT blob @({cx:.0f},{cy:.0f}): {reason}")
            continue

        # Orientation disambiguation using top-left quadrant pattern (cmd=2)
        q_tl, q_tr, q_br, q_bl = _sample_quad_means(tl_diff, corners)
        score_0 = q_tl - max(q_tr, q_br, q_bl)
        score_180 = q_br - max(q_tl, q_tr, q_bl)
        if score_180 > score_0:
            corners = [corners[2], corners[3], corners[0], corners[1]]
        orient_margin = abs(score_0 - score_180)

        # Reject static clutter/reflections that don't actually turn off during the TL quadrant frame
        on_ref = float(np.mean(all_diff[ys_fit, xs_fit]))
        if on_ref < 45.0:
            reason = f"too dim (diff={on_ref:.1f} < 45 — raise exposure)"
            rejected.append((corners, f"dim {on_ref:.0f}"))
            logs.append(f"  REJECT blob @({cx:.0f},{cy:.0f}): {reason}")
            continue
        tl_mean = float(np.mean(tl_diff[ys_fit, xs_fit]))
        if (on_ref - tl_mean) < on_ref * 0.20:
            reason = f"static object (didn't dim during TL orientation marker; on={on_ref:.1f}, tl={tl_mean:.1f})"
            rejected.append((corners, "static"))
            logs.append(f"  REJECT blob @({cx:.0f},{cy:.0f}): {reason}")
            continue

        bit_thr = on_ref * 0.45
        badge_id = 0
        min_margin = 1.0
        bv: list[float] = []
        for b_idx, b_diff in enumerate(bit_diffs[:5]):
            val = float(np.mean(b_diff[ys_fit, xs_fit]))
            norm_val = val / max(1.0, on_ref)
            bv.append(round(norm_val, 2))
            min_margin = min(min_margin, abs(norm_val - 0.45))
            if val >= bit_thr:
                badge_id |= 1 << b_idx

        if badge_id <= 0 or badge_id > 32:
            reason = f"decoded ID={badge_id} (bits={bv} — badge may have missed GWC!)"
            rejected.append((corners, f"id={badge_id}"))
            logs.append(f"  REJECT blob @({cx:.0f},{cy:.0f}): {reason}")
            continue
        if min_margin < 0.15:
            reason = f"ambiguous ID bits {bv} (margin={min_margin:.2f} < 0.15 — flicker/exposure shift or merged badges)"
            rejected.append((corners, "ambig"))
            logs.append(f"  REJECT blob @({cx:.0f},{cy:.0f}): {reason}")
            continue

        slot = badge_id - 1
        conf = max(0.0, min(1.0, 0.5 * (orient_margin / max(1.0, on_ref)) + 0.5 * (min_margin / 0.45)))
        ang = float(np.degrees(np.arctan2(corners[1][1] - corners[0][1], corners[1][0] - corners[0][0])))
        desc = f"#{slot + 1} (slot {slot}): center=({cx:.1f},{cy:.1f}) angle={ang:+.1f}° on={on_ref:.0f} bits={bv} conf={conf:.2f}"
        pose = BadgePose(
            slot=slot,
            corners=corners,
            center=(cx, cy),
            confidence=conf,
        )
        prev = used_slots.get(slot)
        if prev is None or pose.confidence > prev[0].confidence:
            if prev is not None:
                rejected.append((prev[0].corners, f"dup #{slot + 1}"))
                logs.append(f"  REJECT duplicate #{slot + 1} (lower conf {prev[0].confidence:.2f} < {conf:.2f})")
            used_slots[slot] = (pose, desc)
        else:
            rejected.append((corners, f"dup #{slot + 1}"))
            logs.append(f"  REJECT duplicate #{slot + 1} @({cx:.0f},{cy:.0f}) (lower conf {conf:.2f} < {prev[0].confidence:.2f})")

    ordered = sorted(used_slots.values(), key=lambda pair: pair[0].slot)
    poses = [pair[0] for pair in ordered]
    for _pose, desc in ordered:
        accepted.append(desc)
        logs.append(f"  ACCEPT {desc}")

    report = CalibrationReport(
        layout=WallLayout(src_w=w, src_h=h, badges=poses),
        peak_diff=peak,
        threshold=thr,
        accepted=accepted,
        rejected=rejected,
        logs=logs,
        preview_rgb=all_rgb.copy(),
    )

    if debug_dir is not None:
        dd = Path(debug_dir)
        dd.mkdir(parents=True, exist_ok=True)
        Image.fromarray(bg_rgb, mode="RGB").save(dd / "bg.png")
        Image.fromarray(all_rgb, mode="RGB").save(dd / "all.png")
        Image.fromarray(tl_rgb, mode="RGB").save(dd / "tl.png")
        for b_idx, b_im in enumerate(bit_rgbs[:5]):
            Image.fromarray(b_im, mode="RGB").save(dd / f"bit{b_idx}.png")
        ov = draw_calibration_result(all_rgb, report)
        ov.save(dd / "overlay.png")

    return report


def detect_badges_from_frames(
    bg_rgb: np.ndarray,
    all_rgb: np.ndarray,
    tl_rgb: np.ndarray,
    bit_rgbs: list[np.ndarray],
    min_area: int = 120,
    debug_dir: str | Path | None = None,
) -> list[BadgePose]:
    """Detect randomly placed badges, orientations, and 5-bit binary IDs from fiducial frames."""
    return analyze_calibration_frames(
        bg_rgb, all_rgb, tl_rgb, bit_rgbs, min_area=min_area, debug_dir=debug_dir
    ).layout.badges


def build_layout_lut(
    layout: WallLayout | list[BadgePose],
    src_w: int,
    src_h: int,
    bbox: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """Precompute per-slot (iy, ix) sampling coordinate arrays for shape (11, 44)."""
    badges = layout.badges if isinstance(layout, WallLayout) else layout
    if not badges:
        return {}

    bx0, by0, bx1, by1 = bbox
    lx0 = bx0 * src_w
    ly0 = by0 * src_h
    lw = max(1.0, (bx1 - bx0) * src_w)
    lh = max(1.0, (by1 - by0) * src_h)

    all_pts = np.array([c for b in badges for c in b.corners], dtype=np.float32)
    min_x, min_y = np.min(all_pts, axis=0)
    max_x, max_y = np.max(all_pts, axis=0)
    span_x = max(1.0, float(max_x - min_x))
    span_y = max(1.0, float(max_y - min_y))

    us = (np.arange(COLS, dtype=np.float32) + 0.5) / float(COLS)
    vs = (np.arange(ROWS, dtype=np.float32) + 0.5) / float(ROWS)
    uu, vv = np.meshgrid(us, vs)

    lut: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    for b in badges:
        tl, tr, br, bl = [np.array(c, dtype=np.float32) for c in b.corners]
        top = tl[None, None, :] * (1.0 - uu[:, :, None]) + tr[None, None, :] * uu[:, :, None]
        bot = bl[None, None, :] * (1.0 - uu[:, :, None]) + br[None, None, :] * uu[:, :, None]
        pts = top * (1.0 - vv[:, :, None]) + bot * vv[:, :, None]

        # Map badge scene coordinates onto user's bbox in source frame
        nx = (pts[:, :, 0] - min_x) / span_x
        ny = (pts[:, :, 1] - min_y) / span_y
        ix = np.clip(np.round(lx0 + nx * (lw - 1.0)).astype(np.int32), 0, src_w - 1)
        iy = np.clip(np.round(ly0 + ny * (lh - 1.0)).astype(np.int32), 0, src_h - 1)
        lut[b.slot] = (iy, ix)
    return lut


def sample_mapped_frames(
    rgb: np.ndarray,
    lut: dict[int, tuple[np.ndarray, np.ndarray]],
    params: dict[str, Any],
    quantize_fn: Callable[[np.ndarray, str, str], np.ndarray],
) -> dict[int, np.ndarray]:
    """Sample RGB frame through precomputed LUT and return per-slot 0..63 level arrays."""
    view = rgb[:, ::-1, :] if params.get("mirror", False) else rgb
    gray = (
        0.299 * view[:, :, 0].astype(np.float32)
        + 0.587 * view[:, :, 1].astype(np.float32)
        + 0.114 * view[:, :, 2].astype(np.float32)
    ) / 255.0

    # Global image controls on mapped scene pixels
    brightness = float(params.get("brightness", 0.0))
    contrast = float(params.get("contrast", 1.0))
    gamma = max(0.1, float(params.get("gamma", 1.0)))
    invert = bool(params.get("invert", False))
    auto_level = bool(params.get("auto_level", False))
    dither = str(params.get("dither", "bayer"))
    levels_mode = str(params.get("levels_mode", "64"))

    out: dict[int, np.ndarray] = {}
    if not lut:
        return out

    slots = sorted(lut.keys())
    sampled = np.stack([gray[lut[s][0], lut[s][1]] for s in slots], axis=0)  # (N, 11, 44)
    if auto_level:
        lo, hi = np.percentile(sampled, [2.0, 98.0])
        if hi - lo > 0.05:
            sampled = (sampled - lo) / (hi - lo)
    sampled = (sampled - 0.5) * contrast + 0.5 + brightness
    sampled = np.clip(sampled, 0.0, 1.0)
    if abs(gamma - 1.0) > 1e-3:
        sampled = np.power(sampled, gamma)
    if invert:
        sampled = 1.0 - sampled

    for idx, slot in enumerate(slots):
        out[slot] = quantize_fn(sampled[idx], levels_mode, dither)
    return out


def list_cameras() -> list[tuple[str, str]]:
    """Return available V4L2 capture devices as (dev_path, label), external USB cams first."""
    v4l_dir = Path("/sys/class/video4linux")
    if not v4l_dir.is_dir():
        return []
    external: list[tuple[str, str]] = []
    internal: list[tuple[str, str]] = []
    for entry in sorted(v4l_dir.glob("video*")):
        suffix = entry.name.removeprefix("video")
        if not suffix.isdigit():
            continue
        idx = int(suffix)
        if idx % 2 != 0:
            continue
        dev = f"/dev/{entry.name}"
        if not Path(dev).exists():
            continue
        try:
            name = (entry / "name").read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            name = entry.name
        label = f"{dev} — {name}"
        low = name.lower()
        if "integrated" in low or "built-in" in low:
            internal.append((dev, label))
        else:
            external.append((dev, label))
    return external + internal


def find_preferred_camera(default: str = "/dev/video0") -> str:
    """Return first external USB V4L2 capture node (e.g. C920), else default."""
    cams = list_cameras()
    return cams[0][0] if cams else default


def set_v4l2_exposure(camera: str, exposure: int = 50) -> None:
    """Lock V4L2 manual exposure for clean mixed-brightness fiducial capture."""
    import subprocess

    try:
        subprocess.run(
            [
                "v4l2-ctl",
                "-d",
                camera,
                "-c",
                f"auto_exposure=1,exposure_dynamic_framerate=0,gain=0,exposure_time_absolute={int(exposure)}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3.0,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass


def restore_v4l2_auto_exposure(camera: str) -> None:
    """Restore V4L2 automatic exposure after fiducial calibration."""
    import subprocess

    try:
        subprocess.run(
            [
                "v4l2-ctl",
                "-d",
                camera,
                "-c",
                "auto_exposure=3,exposure_dynamic_framerate=1",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3.0,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass


def draw_layout_overlay(
    img: Image.Image,
    layout: WallLayout,
    src_w: int,
    src_h: int,
    bbox: tuple[float, float, float, float] | None = None,
) -> Image.Image:
    """Draw detected rotated badge quads & slot labels on a preview PIL image.

    When bbox is provided, badge corners are normalized to the layout's own
    bounding box and mapped into the user's crop box (matching build_layout_lut).
    """
    draw = ImageDraw.Draw(img)
    if bbox is not None and layout.badges:
        all_pts = np.array([c for b in layout.badges for c in b.corners], dtype=np.float32)
        min_x, min_y = np.min(all_pts, axis=0)
        max_x, max_y = np.max(all_pts, axis=0)
        span_x = max(1.0, float(max_x - min_x))
        span_y = max(1.0, float(max_y - min_y))
        bx0, by0, bx1, by1 = bbox
        ox = bx0 * img.width
        oy = by0 * img.height
        ow = max(1.0, (bx1 - bx0) * img.width)
        oh = max(1.0, (by1 - by0) * img.height)

        def map_pt(pt: tuple[float, float]) -> tuple[float, float]:
            nx = (pt[0] - float(min_x)) / span_x
            ny = (pt[1] - float(min_y)) / span_y
            return (ox + nx * ow, oy + ny * oh)
    else:
        sx = img.width / max(1, layout.src_w or src_w)
        sy = img.height / max(1, layout.src_h or src_h)

        def map_pt(pt: tuple[float, float]) -> tuple[float, float]:
            return (pt[0] * sx, pt[1] * sy)

    for b in layout.badges:
        pts = [map_pt(c) for c in b.corners]
        draw.polygon(pts, outline="#38ef7d")
        # Highlight TL edge slightly brighter so orientation is obvious
        draw.line([pts[0], pts[1]], fill="#ffffff", width=2)
        cx, cy = map_pt(b.center)
        draw.text((cx - 8, cy - 6), f"#{b.slot + 1}", fill="#ffffff")
    return img


def draw_calibration_result(all_rgb: np.ndarray, report: CalibrationReport) -> Image.Image:
    """Draw green accepted badges (white top edge) and red rejected blobs with short tags."""
    img = Image.fromarray(all_rgb, mode="RGB").copy()
    draw = ImageDraw.Draw(img)
    for corners, tag in report.rejected:
        draw.polygon(corners, outline="#ff4b4b")
        cx = sum(c[0] for c in corners) / 4.0
        cy = sum(c[1] for c in corners) / 4.0
        draw.text((cx - 12, cy - 6), tag, fill="#ff6b6b")
    h, w = all_rgb.shape[:2]
    draw_layout_overlay(img, report.layout, w, h, bbox=None)
    return img


def _send_cmd_to_ports(send_cmd_fn: Callable[[int, int, int], Any], seq: int, cmd: int, arg: int) -> None:
    res = send_cmd_fn(seq, cmd, arg)
    if res is False:
        raise RuntimeError(f"TX badge did not acknowledge GWC! (seq={seq}, cmd={cmd}, arg={arg})")
    if isinstance(res, tuple) and len(res) >= 2 and not res[0]:
        raise RuntimeError(f"TX command failed (cmd={cmd}, arg={arg}): {res[1]}")


def _signal_diff(img_rgb: np.ndarray, bg_rgb: np.ndarray) -> np.ndarray:
    """Max-channel positive RGB difference so red, blue, green, yellow, and white LEDs all read full signal."""
    diff = img_rgb.astype(np.float32) - bg_rgb.astype(np.float32)
    return np.max(np.clip(diff, 0.0, 255.0), axis=2)


def analyze_single_badge_pair(
    slot: int,
    bg_rgb: np.ndarray,
    on_rgb: np.ndarray,
    tl_rgb: np.ndarray,
    min_area: int = 120,
) -> tuple[BadgePose | None, str, list[tuple[list[tuple[float, float]], str]]]:
    """Detect a single badge slot from its isolated ON and TL-marker frames."""
    on_diff = _signal_diff(on_rgb, bg_rgb)
    tl_diff = _signal_diff(tl_rgb, bg_rgb)
    peak = float(np.percentile(on_diff, 99.8))
    if peak < 22.0:
        return (None, f"#{slot + 1}: too dim / not visible (peak={peak:.1f})", [])

    thr = max(18.0, peak * 0.35)
    mask = on_diff >= thr
    struct = np.ones((3, 3), dtype=bool)
    mask = ndimage.binary_closing(mask, structure=struct, iterations=1)
    mask = ndimage.binary_fill_holes(mask)

    labeled, num = ndimage.label(mask)
    if num == 0:
        return (None, f"#{slot + 1}: threshold {thr:.1f} produced 0 regions (peak={peak:.1f})", [])

    slices = ndimage.find_objects(labeled)
    candidates: list[tuple[float, int, tuple[slice, slice], np.ndarray]] = []
    for label_id in range(1, num + 1):
        sl = slices[label_id - 1]
        if sl is None:
            continue
        sub = labeled[sl] == label_id
        area = int(np.count_nonzero(sub))
        if area < 40:
            continue
        energy = float(np.sum(on_diff[sl][sub]))
        candidates.append((energy, area, sl, sub))
    candidates.sort(key=lambda item: item[0], reverse=True)

    rejected: list[tuple[list[tuple[float, float]], str]] = []
    rej_reasons: list[str] = []
    for _energy, area, sl, sub in candidates:
        ys_local, xs_local = np.where(sub)
        ys = ys_local + sl[0].start
        xs = xs_local + sl[1].start

        comp_vals = on_diff[ys, xs]
        comp_p95 = float(np.percentile(comp_vals, 95))
        if comp_p95 < 18.0:
            continue
        keep = comp_vals >= max(18.0, 0.35 * comp_p95)
        if int(np.count_nonzero(keep)) >= max(40, min_area // 3):
            ys_fit = ys[keep]
            xs_fit = xs[keep]
        else:
            ys_fit = ys
            xs_fit = xs

        corners, center, _u, _v = _pca_corners(ys_fit, xs_fit)
        cx, cy = float(center[0]), float(center[1])
        if area < min_area:
            rejected.append((corners, f"#{slot + 1} small"))
            rej_reasons.append(f"small(area={area})")
            continue

        w_len = float(np.hypot(corners[1][0] - corners[0][0], corners[1][1] - corners[0][1]))
        h_len = float(np.hypot(corners[3][0] - corners[0][0], corners[3][1] - corners[0][1]))
        if h_len < 4.0 or w_len < 12.0:
            rejected.append((corners, f"#{slot + 1} tiny"))
            rej_reasons.append(f"tiny({w_len:.0f}x{h_len:.0f})")
            continue
        aspect = w_len / h_len
        if aspect < 1.8 or aspect > 7.2:
            rejected.append((corners, f"#{slot + 1} asp {aspect:.1f}"))
            rej_reasons.append(f"aspect={aspect:.2f}")
            continue

        on_ref = float(np.mean(on_diff[ys_fit, xs_fit]))
        if on_ref < 22.0:
            rejected.append((corners, f"#{slot + 1} dim {on_ref:.0f}"))
            rej_reasons.append(f"dim({on_ref:.1f})")
            continue

        tl_mean = float(np.mean(tl_diff[ys_fit, xs_fit]))
        if (on_ref - tl_mean) < on_ref * 0.18:
            rejected.append((corners, f"#{slot + 1} static"))
            rej_reasons.append(f"static(on={on_ref:.1f},tl={tl_mean:.1f})")
            continue

        q_tl, q_tr, q_br, q_bl = _sample_quad_means(tl_diff, corners)
        score_0 = q_tl - max(q_tr, q_br, q_bl)
        score_180 = q_br - max(q_tl, q_tr, q_bl)
        if score_180 > score_0:
            corners = [corners[2], corners[3], corners[0], corners[1]]
        orient_margin = abs(score_0 - score_180)
        conf = max(0.0, min(1.0, orient_margin / max(1.0, on_ref * 0.6)))
        if conf < 0.25:
            rejected.append((corners, f"#{slot + 1} no TL"))
            rej_reasons.append(f"low-conf({conf:.2f})")
            continue
        ang = float(np.degrees(np.arctan2(corners[1][1] - corners[0][1], corners[1][0] - corners[0][0])))
        desc = f"#{slot + 1} (slot {slot}): center=({cx:.1f},{cy:.1f}) angle={ang:+.1f}° peak={peak:.0f} on={on_ref:.0f} conf={conf:.2f}"
        pose = BadgePose(slot=slot, corners=corners, center=(cx, cy), confidence=conf)
        return (pose, desc, rejected)

    detail = ", ".join(rej_reasons) if rej_reasons else "no valid blobs"
    return (None, f"#{slot + 1}: not accepted ({detail}, peak={peak:.1f})", rejected)


def _capture_burst(
    get_frame_fn: Callable[[], np.ndarray | None],
    settle_s: float,
    n_frames: int,
    combine: str,
    get_frame_count_fn: Callable[[], int] | None,
    step_name: str,
    step_cb: Callable[[str, np.ndarray], None] | None,
    retransmit_fn: Callable[[], None] | None = None,
) -> np.ndarray:
    """Dwell (with optional mid-dwell RF retransmit), collect distinct fresh frames, and combine.

    - ``combine="median"``: temporal median for dark reference frames.
    - ``combine="peak"``: 2nd-highest pixel value across >=4 frames (else max) to defeat
      ~78 Hz charlieplex rolling-shutter misses while rejecting single-frame glitches.
    """
    if retransmit_fn is not None and settle_s >= 0.35:
        first_sleep = min(0.35, settle_s * 0.40)
        time.sleep(first_sleep)
        retransmit_fn()
        time.sleep(max(0.0, settle_s - first_sleep))
    elif settle_s > 0.0:
        time.sleep(settle_s)

    n_want = max(1, int(n_frames))
    samples: list[np.ndarray] = []
    last_fc = get_frame_count_fn() if get_frame_count_fn is not None else -1
    deadline = time.monotonic() + 3.0
    while len(samples) < n_want and time.monotonic() < deadline:
        if get_frame_count_fn is not None:
            fc = get_frame_count_fn()
            if fc <= last_fc:
                time.sleep(0.008)
                continue
            f = get_frame_fn()
            if f is None:
                time.sleep(0.008)
                continue
            last_fc = fc
            samples.append(f.astype(np.uint8, copy=True))
        else:
            f = get_frame_fn()
            if f is not None:
                samples.append(f.astype(np.uint8, copy=True))
                if len(samples) < n_want:
                    time.sleep(0.04)
            else:
                time.sleep(0.02)

    if not samples:
        raise RuntimeError(f"Timed out waiting for camera frame during {step_name}")

    stack = np.stack(samples, axis=0)
    if combine == "median":
        out = np.median(stack, axis=0).astype(np.uint8)
    elif combine == "peak":
        if len(samples) >= 4:
            # 2nd-highest value defeats 78 Hz rolling-shutter dark bands and single-frame glitches
            out = np.partition(stack, -2, axis=0)[-2].astype(np.uint8)
        else:
            out = np.max(stack, axis=0).astype(np.uint8)
    else:
        out = np.clip(np.mean(stack.astype(np.float32), axis=0), 0.0, 255.0).astype(np.uint8)

    if step_cb is not None:
        step_cb(step_name, out)
    return out


def run_sequential_calibration(
    get_frame_fn: Callable[[], np.ndarray | None],
    send_cmd_fn: Callable[[int, int, int], Any],
    slots: list[int],
    settle_s: float = 1.20,
    progress_cb: Callable[[str], None] | None = None,
    step_cb: Callable[[str, np.ndarray], None] | None = None,
    debug_dir: str | Path | None = None,
    avg_frames: int = 8,
    return_report: bool = False,
    get_frame_count_fn: Callable[[], int] | None = None,
) -> WallLayout | CalibrationReport:
    """Orchestrate one-at-a-time per-slot GWC! cmd=4 calibration with rolling-shutter peak burst."""

    def log(msg: str) -> None:
        if progress_cb:
            progress_cb(msg)

    seq_box = [1]

    def send_next(cmd: int, arg: int) -> None:
        seq_box[0] = (seq_box[0] + 1) & 0xFF
        _send_cmd_to_ports(send_cmd_fn, seq_box[0], cmd, arg)

    uniq_slots = sorted({int(s) for s in slots if 0 <= int(s) < 32})
    if not uniq_slots:
        raise ValueError("No valid slots (0..31) provided for sequential calibration")

    dd: Path | None = None
    if debug_dir is not None:
        dd = Path(debug_dir)
        dd.mkdir(parents=True, exist_ok=True)

    log("Step 0: dark reference (GWC! cmd=3 arg=7)...")
    send_next(3, 7)
    bg = _capture_burst(
        get_frame_fn,
        settle_s,
        avg_frames,
        "median",
        get_frame_count_fn,
        "dark reference",
        step_cb,
        retransmit_fn=lambda: send_next(3, 7),
    )
    h, w = bg.shape[:2]
    composite = bg.copy()
    if dd is not None:
        Image.fromarray(bg, mode="RGB").save(dd / "bg.png")

    poses: list[BadgePose] = []
    accepted: list[str] = []
    rejected: list[tuple[list[tuple[float, float]], str]] = []
    logs: list[str] = [f"Sequential calibration: {len(uniq_slots)} slot(s) ({w}x{h})"]
    max_peak = 0.0

    for idx, slot in enumerate(uniq_slots):
        s_arg = slot & 0x7F
        log(f"Slot #{slot + 1} ON ({idx + 1}/{len(uniq_slots)}) [GWC! cmd=4 arg={s_arg}]...")
        send_next(4, s_arg)
        on_rgb = _capture_burst(
            get_frame_fn,
            settle_s,
            avg_frames,
            "peak",
            get_frame_count_fn,
            f"#{slot + 1} ON ({idx + 1}/{len(uniq_slots)})",
            step_cb,
            retransmit_fn=lambda a=s_arg: send_next(4, a),
        )
        peak = float(np.percentile(_signal_diff(on_rgb, bg), 99.8))
        if peak < 22.0:
            log(f"  Slot #{slot + 1} dim (peak={peak:.1f}) — retrying once...")
            send_next(4, s_arg)
            on_rgb = _capture_burst(
                get_frame_fn,
                min(0.5, settle_s),
                avg_frames,
                "peak",
                get_frame_count_fn,
                f"#{slot + 1} ON retry",
                step_cb,
            )
            peak = float(np.percentile(_signal_diff(on_rgb, bg), 99.8))
        if dd is not None:
            Image.fromarray(on_rgb, mode="RGB").save(dd / f"slot{slot}_on.png")

        max_peak = max(max_peak, peak)
        if peak < 22.0:
            msg = f"  SKIP #{slot + 1}: too dim / not visible (peak={peak:.1f} < 22)"
            logs.append(msg)
            log(msg)
            continue

        tl_arg = s_arg | 0x80
        log(f"Slot #{slot + 1} TL ({idx + 1}/{len(uniq_slots)}) [GWC! cmd=4 arg={tl_arg}]...")
        send_next(4, tl_arg)
        tl_rgb = _capture_burst(
            get_frame_fn,
            settle_s,
            avg_frames,
            "peak",
            get_frame_count_fn,
            f"#{slot + 1} TL ({idx + 1}/{len(uniq_slots)})",
            step_cb,
            retransmit_fn=lambda a=tl_arg: send_next(4, a),
        )
        if dd is not None:
            Image.fromarray(tl_rgb, mode="RGB").save(dd / f"slot{slot}_tl.png")

        pose, desc, rej = analyze_single_badge_pair(slot, bg, on_rgb, tl_rgb)
        rejected.extend(rej)
        if pose is not None:
            poses.append(pose)
            composite = np.maximum(composite, on_rgb)
            accepted.append(desc)
            msg = f"  ACCEPT {desc}"
        else:
            msg = f"  REJECT {desc}"
        logs.append(msg)
        log(msg)

    send_next(0, 0)  # resume normal wall display

    report = CalibrationReport(
        layout=WallLayout(src_w=w, src_h=h, badges=poses),
        peak_diff=max_peak,
        threshold=0.0,
        accepted=accepted,
        rejected=rejected,
        logs=logs,
        preview_rgb=composite,
    )
    if dd is not None:
        Image.fromarray(composite, mode="RGB").save(dd / "composite.png")
        draw_calibration_result(composite, report).save(dd / "overlay.png")

    log(
        f"Done: {len(poses)}/{len(uniq_slots)} accepted, {len(rejected)} rejected"
        + (": " + ", ".join(f"#{b.slot + 1}" for b in poses) if poses else "")
    )
    if return_report:
        return report
    return report.layout


def run_fiducial_calibration(
    get_frame_fn: Callable[[], np.ndarray | None],
    send_cmd_fn: Callable[[int, int, int], Any],
    settle_s: float = 1.20,
    progress_cb: Callable[[str], None] | None = None,
    step_cb: Callable[[str, np.ndarray], None] | None = None,
    debug_dir: str | Path | None = None,
    avg_frames: int = 8,
    return_report: bool = False,
    get_frame_count_fn: Callable[[], int] | None = None,
) -> WallLayout | CalibrationReport:
    """Orchestrate the 8-step GWC! fiducial capture sequence with rolling-shutter peak burst."""

    def log(msg: str) -> None:
        if progress_cb:
            progress_cb(msg)

    seq_box = [1]

    def send_next(cmd: int, arg: int) -> None:
        seq_box[0] = (seq_box[0] + 1) & 0xFF
        _send_cmd_to_ports(send_cmd_fn, seq_box[0], cmd, arg)

    log("Step 1/8: dark reference (GWC! cmd=3 arg=7)...")
    send_next(3, 7)  # all dark
    bg = _capture_burst(
        get_frame_fn,
        settle_s,
        avg_frames,
        "median",
        get_frame_count_fn,
        "dark reference",
        step_cb,
        retransmit_fn=lambda: send_next(3, 7),
    )

    log("Step 2/8: all badges ON (GWC! cmd=1)...")
    send_next(1, 0)
    all_on = _capture_burst(
        get_frame_fn,
        settle_s,
        avg_frames,
        "peak",
        get_frame_count_fn,
        "all ON",
        step_cb,
        retransmit_fn=lambda: send_next(1, 0),
    )

    log("Step 3/8: orientation marker (GWC! cmd=2)...")
    send_next(2, 0)
    tl_on = _capture_burst(
        get_frame_fn,
        settle_s,
        avg_frames,
        "peak",
        get_frame_count_fn,
        "orientation marker",
        step_cb,
        retransmit_fn=lambda: send_next(2, 0),
    )

    bit_frames: list[np.ndarray] = []
    for bit in range(5):
        log(f"Step {4 + bit}/8: ID bit {bit + 1}/5 (GWC! cmd=3 arg={bit})...")
        send_next(3, bit)
        bit_frames.append(
            _capture_burst(
                get_frame_fn,
                settle_s,
                avg_frames,
                "peak",
                get_frame_count_fn,
                f"bit {bit}",
                step_cb,
                retransmit_fn=lambda b=bit: send_next(3, b),
            )
        )

    send_next(0, 0)  # resume normal wall display

    log("Analyzing badge positions & IDs...")
    report = analyze_calibration_frames(bg, all_on, tl_on, bit_frames, debug_dir=debug_dir)
    for line in report.logs:
        log(line)
    log(
        f"Done: {len(report.layout.badges)} accepted, {len(report.rejected)} rejected"
        + (": " + ", ".join(f"#{b.slot + 1}" for b in report.layout.badges) if report.layout.badges else "")
    )
    if return_report:
        return report
    return report.layout


def _render_synth_badge(
    canvas: np.ndarray,
    cx: float,
    cy: float,
    angle_deg: float,
    bw: float,
    bh: float,
    mode: str,
    slot: int,
    bit: int = 0,
) -> None:
    """Render a synthetic glowing LED badge with slight rotation and Gaussian bloom."""
    h, w = canvas.shape[:2]
    rad = np.deg2rad(angle_deg)
    ca, sa = float(np.cos(rad)), float(np.sin(rad))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = xx - cx
    dy = yy - cy
    u = dx * ca + dy * sa
    v = -dx * sa + dy * ca
    inside = (np.abs(u) <= bw * 0.5) & (np.abs(v) <= bh * 0.5)

    lit = np.zeros((h, w), dtype=bool)
    if mode == "all":
        lit = inside
    elif mode == "tl":
        lit = inside & (u < (-bw * 0.5 + bw * (16.0 / 44.0))) & (v < (-bh * 0.5 + bh * (5.0 / 11.0)))
    elif mode == "bit":
        if ((slot + 1) >> bit) & 1:
            lit = inside

    if np.any(lit):
        # Simulate red LED dots + gentle bloom
        canvas[lit, 0] = np.maximum(canvas[lit, 0], 245)
        canvas[lit, 1] = np.maximum(canvas[lit, 1], 75)
        canvas[lit, 2] = np.maximum(canvas[lit, 2], 30)


def _run_self_test() -> int:
    rng = np.random.default_rng(42)
    h, w = 360, 640

    for label, spec in [
        (
            "3 rotated badges",
            [
                (0, 180, 120, 12, 130, 32),
                (1, 370, 175, -18, 130, 32),
                (2, 260, 265, 175, 130, 32),
            ],
        ),
        (
            "15 scattered badges (incl. upside-down)",
            [
                (s, 95 + (s % 5) * 112, 72 + (s // 5) * 100, float((s * 37) % 360), 86, 22)
                for s in range(15)
            ],
        ),
    ]:
        bg = rng.integers(15, 32, size=(h, w, 3), dtype=np.uint8)
        # Add static desk clutter patch
        bg[10:45, 580:630, :] = 190

        def make_frame(mode: str, bit: int = 0) -> np.ndarray:
            im = bg.copy()
            for slot, cx, cy, ang, bw, bh in spec:
                _render_synth_badge(im, cx, cy, ang, bw, bh, mode, slot, bit)
            # Soft bloom
            if mode != "bg":
                im = ndimage.gaussian_filter(im.astype(np.float32), sigma=(0.8, 0.8, 0.0)).clip(0, 255).astype(np.uint8)
            return im

        all_on = make_frame("all")
        tl_on = make_frame("tl")
        bits = [make_frame("bit", b) for b in range(5)]

        poses = detect_badges_from_frames(bg, all_on, tl_on, bits, min_area=80)
        got_slots = [p.slot for p in poses]
        exp_slots = [s[0] for s in spec]
        assert got_slots == exp_slots, f"{label}: expected slots {exp_slots}, got {got_slots}"

        for p, (slot, cx, cy, ang, _bw, _bh) in zip(poses, spec):
            dist = float(np.hypot(p.center[0] - cx, p.center[1] - cy))
            assert dist < 3.0, f"{label} slot {slot}: center error {dist:.2f}px"
            # Check orientation vector matches expected rotation (cos/sin)
            vx = p.corners[1][0] - p.corners[0][0]
            vy = p.corners[1][1] - p.corners[0][1]
            vlen = max(1e-6, float(np.hypot(vx, vy)))
            rad = np.deg2rad(ang)
            dot = (vx / vlen) * float(np.cos(rad)) + (vy / vlen) * float(np.sin(rad))
            assert dot > 0.94, f"{label} slot {slot}: orientation dot={dot:.3f} (expected ~1.0)"

        # Also verify LUT build + sampling speed
        layout = WallLayout(src_w=w, src_h=h, badges=poses)
        lut = build_layout_lut(layout, w, h)
        assert len(lut) == len(spec)
        t0 = time.monotonic()
        for _ in range(10):
            sample_mapped_frames(
                all_on,
                lut,
                {"levels_mode": "16", "dither": "none"},
                lambda g, _l, _d: (g * 63).astype(np.uint8),
            )
        ms = (time.monotonic() - t0) * 100.0
        print(f"OK   {label}: detected {len(poses)}/{len(spec)} slots, orientation dot>0.94, sample={ms:.2f}ms/frame")

    # Sequential per-slot test with wildly mixed colors & brightnesses placed close together
    w, h = 640, 360
    bg_s = np.full((h, w, 3), 12, dtype=np.uint8)
    seq_spec = [
        (0, 220, 140, 8.0, 120, 32, (255, 255, 255)),   # bright white
        (1, 225, 195, -14.0, 120, 32, (0, 0, 120)),     # medium blue
        (2, 380, 170, 170.0, 120, 32, (55, 0, 0)),      # dim red, upside-down
    ]

    def make_single(target_slot: int, mode: str, rgb_val: tuple[int, int, int]) -> np.ndarray:
        canvas = np.zeros((h, w, 3), dtype=np.uint8)
        for s, cx, cy, ang, bw, bh, _c in seq_spec:
            if s == target_slot:
                _render_synth_badge(canvas, cx, cy, ang, bw, bh, mode, s)
        mask = (canvas[:, :, 0].astype(np.float32) > 0.0).astype(np.float32)
        out = bg_s.astype(np.float32)
        for ch_i, val in enumerate(rgb_val):
            out[:, :, ch_i] += mask * float(val)
        out = ndimage.gaussian_filter(out, sigma=(0.8, 0.8, 0.0))
        return np.clip(out, 0, 255).astype(np.uint8)

    seq_poses: list[BadgePose] = []
    for s, cx, cy, ang, _bw, _bh, rgb_val in seq_spec:
        on_im = make_single(s, "all", rgb_val)
        tl_im = make_single(s, "tl", rgb_val)
        pose, desc, _rej = analyze_single_badge_pair(s, bg_s, on_im, tl_im, min_area=80)
        assert pose is not None, f"Sequential mixed-color failed for slot {s}: {desc}"
        dist = float(np.hypot(pose.center[0] - cx, pose.center[1] - cy))
        assert dist < 3.0, f"Sequential slot {s}: center error {dist:.2f}px"
        vx = pose.corners[1][0] - pose.corners[0][0]
        vy = pose.corners[1][1] - pose.corners[0][1]
        vlen = max(1e-6, float(np.hypot(vx, vy)))
        rad = np.deg2rad(ang)
        dot = (vx / vlen) * float(np.cos(rad)) + (vy / vlen) * float(np.sin(rad))
        assert dot > 0.94, f"Sequential slot {s}: orientation dot={dot:.3f}"
        seq_poses.append(pose)
    print(f"OK   sequential mixed-color (white/blue/dim-red): detected {len(seq_poses)}/3 slots, orientation dot>0.94")

    # Reject uniform bright glare with no quadrant TL contrast on an unassigned slot
    glare_on = make_single(0, "all", (180, 180, 180))
    glare_tl = (bg_s.astype(np.float32) + (glare_on.astype(np.float32) - bg_s.astype(np.float32)) * 0.5).clip(0, 255).astype(np.uint8)
    g_pose, g_desc, _g_rej = analyze_single_badge_pair(9, bg_s, glare_on, glare_tl, min_area=80)
    assert g_pose is None, f"Expected uniform glare to be rejected, got {g_desc}"
    print(f"OK   sequential empty-slot glare rejected: {g_desc}")

    # Rolling-shutter burst recovery test: 5/8 frames dark, 2/8 bright TL, 1/8 has a white glitch pixel
    dark_f = np.full((60, 80, 3), 10, dtype=np.uint8)
    tl_f = dark_f.copy()
    tl_f[10:25, 10:35, :] = 200
    glitch_f = dark_f.copy()
    glitch_f[50, 70, :] = 255
    burst_seq = [dark_f, dark_f, tl_f, dark_f, glitch_f, dark_f, tl_f, dark_f]
    fc_state = {"n": 0}

    def burst_get_fc() -> int:
        fc_state["n"] += 1
        return fc_state["n"]

    def burst_get_fr() -> np.ndarray:
        idx = min(len(burst_seq) - 1, max(0, fc_state["n"] - 1))
        return burst_seq[idx]

    recovered = _capture_burst(
        burst_get_fr, 0.0, 8, "peak", burst_get_fc, "rolling-shutter-test", None
    )
    assert int(recovered[15, 20, 0]) == 200, f"Expected TL recovered to 200, got {recovered[15, 20, 0]}"
    assert int(recovered[50, 70, 0]) == 10, f"Expected single-frame glitch rejected (10), got {recovered[50, 70, 0]}"
    print("OK   rolling-shutter burst recovery: TL=200 recovered, single-frame glitch rejected (10)")
    return 0


def run_aloha_auto_assign_serial(
    sers: list[Any],
    start_slot: int = 1,
    target_rf_count: int = 0,
    timeout_s: float = 4.0,
    quiet_s: float = 1.4,
    epoch: int | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Run ALOHA slot auto-negotiation across one or more open TX serial ports.

    Broadcasts GWC! cmd=6 (JOIN_OPEN), listens for ``WJ <epoch> <mac12hex> <rssi>``
    lines, and replies with GWA! assigning unique slots starting at ``start_slot``.
    Returns ``{mac12hex_lower: slot_zero_based}``.
    """
    log = progress_cb or (lambda _m: None)
    if not sers:
        return {}
    if epoch is None:
        epoch = (int(time.monotonic() * 10) & 0xFE) + 1
    epoch = int(epoch) & 0xFF
    if epoch == 0:
        epoch = 1

    seq = 0
    assigned: dict[str, int] = {}
    next_slot = max(0, min(31, int(start_slot)))
    saved_timeouts = [s.timeout for s in sers]
    try:
        for s in sers:
            s.timeout = 0.03
            s.reset_input_buffer()

        def broadcast_open() -> None:
            nonlocal seq
            seq = (seq + 1) & 0xFF
            pkt = send_gif.pack_wall_cmd(seq, 6, epoch, repeat=3)
            for s in sers:
                s.write(pkt)
                s.flush()
                # Wait briefly for GWC OK while preserving any WJ lines arriving right after.
                ack_end = time.monotonic() + 0.15
                while time.monotonic() < ack_end:
                    raw = s.readline()
                    if not raw:
                        continue
                    txt = raw.decode("ascii", errors="ignore").strip()
                    if txt == "GWC OK":
                        break
                    if txt.startswith("WJ "):
                        handle_wj(s, txt)

        def send_assign(ser: Any, mac_hex: str, slot: int) -> None:
            nonlocal seq
            seq = (seq + 1) & 0xFF
            mac_le = bytes.fromhex(mac_hex)[::-1]
            pkt = send_gif.pack_wall_assign(seq, epoch, slot, mac_le)
            ser.write(pkt)
            ser.flush()
            ack_end = time.monotonic() + 0.25
            while time.monotonic() < ack_end:
                raw = ser.readline()
                if not raw:
                    continue
                txt = raw.decode("ascii", errors="ignore").strip()
                if txt == "GWA OK":
                    return
                if txt.startswith("WJ "):
                    # Defer nested join line? Ignore to avoid recursion; badge will retry if unassigned.
                    pass

        def handle_wj(ser: Any, line: str) -> None:
            nonlocal next_slot
            parts = line.split()
            if len(parts) < 4:
                return
            try:
                ev_ep = int(parts[1])
                mac_hex = parts[2].lower()
                rssi = int(parts[3])
            except ValueError:
                return
            if ev_ep != epoch or len(mac_hex) != 12:
                return
            if mac_hex in assigned:
                slot = assigned[mac_hex]
                log(f"Re-sending slot #{slot + 1} (s={slot}) to {mac_hex} (rssi={rssi} dBm)")
            else:
                if next_slot > 31:
                    log(f"No free slots left for {mac_hex} (max 32)")
                    return
                slot = next_slot
                next_slot += 1
                assigned[mac_hex] = slot
                nonlocal last_new_t
                last_new_t = time.monotonic()
                log(f"Discovered {mac_hex} (rssi={rssi} dBm) -> slot #{slot + 1} (s={slot})")
            send_assign(ser, mac_hex, slot)

        log(f"ALOHA auto-assign started (epoch={epoch}, start_slot=#{start_slot + 1}, target={target_rf_count or 'auto'})...")
        t_start = time.monotonic()
        last_new_t = t_start
        last_open_t = 0.0
        target_reached_t: float | None = None

        while True:
            now = time.monotonic()
            if now - t_start >= timeout_s:
                break
            if target_reached_t is not None and now - target_reached_t >= 0.25:
                break
            if target_rf_count <= 0 and assigned and (now - last_new_t >= quiet_s):
                break
            if now - last_open_t >= 0.35:
                broadcast_open()
                last_open_t = time.monotonic()
            for s in sers:
                while True:
                    raw = s.readline()
                    if not raw:
                        break
                    txt = raw.decode("ascii", errors="ignore").strip()
                    if txt.startswith("WJ "):
                        handle_wj(s, txt)
            if target_rf_count > 0 and len(assigned) >= target_rf_count and target_reached_t is None:
                target_reached_t = time.monotonic()

        # Exit join mode cleanly with GWC! cmd=0
        seq = (seq + 1) & 0xFF
        close_pkt = send_gif.pack_wall_cmd(seq, 0, 0, repeat=3)
        for s in sers:
            s.write(close_pkt)
            s.flush()
            ack_end = time.monotonic() + 0.15
            while time.monotonic() < ack_end:
                raw = s.readline()
                if not raw:
                    continue
                if raw.decode("ascii", errors="ignore").strip() == "GWC OK":
                    break
        elapsed = time.monotonic() - t_start
        log(f"ALOHA auto-assign finished in {elapsed:.2f}s: {len(assigned)} badge(s) assigned.")
        return assigned
    finally:
        for s, to in zip(sers, saved_timeouts):
            s.timeout = to


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Webcam fiducial auto-mapper for Badge Magic RF Video Wall.")
    p.add_argument("--self-test", action="store_true", help="Run synthetic 3- and 15-badge verification tests")
    p.add_argument("--calibrate", action="store_true", help="Run live webcam fiducial calibration")
    p.add_argument("--parallel", action="store_true", help="Use simultaneous 8-step fiducial mode instead of sequential per-slot")
    p.add_argument("--auto-assign", action="store_true", help="Run ALOHA slot auto-negotiation before calibration")
    p.add_argument("--badges", type=int, default=0, help="Total badge count for --auto-assign (0 = auto quiet timeout)")
    p.add_argument("--dedicated-tx", action="store_true", help="TX badge does not display a slot (start auto-assign at #1)")
    p.add_argument("--camera", default="/dev/video0", help="V4L2 camera device (default: /dev/video0)")
    p.add_argument("--ports", default="", help="Comma-separated TX serial ports (default: auto-detect)")
    p.add_argument("--exposure", type=int, default=50, help="Manual V4L2 exposure (<=0 keeps auto, default: 50)")
    p.add_argument("--settle", type=float, default=1.20, help="Settle time per fiducial step in seconds")
    p.add_argument("--debug-dir", default=None, help="Save captured fiducial PNGs and overlay.png")
    p.add_argument("--out", default="wall_layout.json", help="Output JSON layout path")
    return p.parse_args()


def _init_tx_ports(sers: list[Any], dedicated_tx: bool) -> None:
    """Configure TX serial port(s) into WALL TX mode (Coded S2 ch 23) and wait for GWAL OK."""
    slot_cmd = 0xFD if dedicated_tx else 0xFE
    pkt = send_gif.pack_wall_ctrl(slot_cmd, 3, 23, gap_ticks=2)
    for s in sers:
        saved_to = s.timeout
        try:
            s.timeout = 0.05
            s.reset_input_buffer()
            s.write(pkt)
            s.flush()
            deadline = time.monotonic() + 0.25
            while time.monotonic() < deadline:
                raw = s.readline()
                if raw and raw.decode("ascii", errors="ignore").strip() == "GWAL OK":
                    break
        finally:
            s.timeout = saved_to


def main() -> int:
    args = _parse_args()
    if args.self_test:
        return _run_self_test()
    if args.auto_assign and not args.calibrate:
        import serial

        ports = [p.strip() for p in args.ports.split(",") if p.strip()]
        if not ports:
            auto = send_gif.find_serial_port()
            if not auto:
                print("No TX badge found (/dev/ttyACM*). Connect a badge or pass --ports.")
                return 1
            ports = [auto]
        sers = [serial.Serial(p, 115200, timeout=0.3) for p in ports]
        try:
            _init_tx_ports(sers, args.dedicated_tx)
            start_slot = 0 if args.dedicated_tx else 1
            target = max(0, args.badges - (0 if args.dedicated_tx else 1)) if args.badges > 0 else 0
            assigned = run_aloha_auto_assign_serial(
                sers, start_slot=start_slot, target_rf_count=target, progress_cb=print
            )
            for mac_hex, slot in sorted(assigned.items(), key=lambda kv: kv[1]):
                print(f"  #{slot + 1} (s={slot}): {mac_hex}")
            return 0 if assigned else 1
        finally:
            for s in sers:
                s.close()

    if args.calibrate:
        import serial
        import subprocess
        import threading

        ports = [p.strip() for p in args.ports.split(",") if p.strip()]
        if not ports:
            auto = send_gif.find_serial_port()
            if not auto:
                print("No TX badge found (/dev/ttyACM*). Connect a badge or pass --ports.")
                return 1
            ports = [auto]

        if args.exposure > 0:
            set_v4l2_exposure(args.camera, int(args.exposure))

        sers = [serial.Serial(p, 115200, timeout=0.3) for p in ports]
        try:
            _init_tx_ports(sers, args.dedicated_tx)
            assigned: dict[str, int] = {}
            if args.auto_assign:
                start_slot = 0 if args.dedicated_tx else 1
                target = max(0, args.badges - (0 if args.dedicated_tx else 1)) if args.badges > 0 else 0
                assigned = run_aloha_auto_assign_serial(
                    sers, start_slot=start_slot, target_rf_count=target, progress_cb=print
                )
            seq_slots: list[int] | None = None
            if not args.parallel:
                if args.auto_assign and assigned:
                    seq_slots = sorted(set(([] if args.dedicated_tx else [0]) + list(assigned.values())))
                elif args.badges > 0:
                    seq_slots = list(range(int(args.badges)))
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-fflags", "nobuffer", "-flags", "low_delay",
                "-f", "v4l2", "-input_format", "mjpeg", "-video_size", "640x360", "-i", args.camera,
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ]
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
            frame_sz = 640 * 360 * 3
            latest_lock = threading.Lock()
            latest_frame: dict[str, Any] = {"img": None, "fc": 0}
            stop_ev = threading.Event()

            def reader() -> None:
                assert proc.stdout is not None
                while not stop_ev.is_set():
                    buf = bytearray()
                    while len(buf) < frame_sz and not stop_ev.is_set():
                        ch = proc.stdout.read(frame_sz - len(buf))
                        if not ch:
                            return
                        buf.extend(ch)
                    if len(buf) == frame_sz:
                        arr = np.frombuffer(bytes(buf), dtype=np.uint8).reshape((360, 640, 3))
                        with latest_lock:
                            latest_frame["img"] = arr
                            latest_frame["fc"] = int(latest_frame["fc"]) + 1

            rt = threading.Thread(target=reader, daemon=True)
            rt.start()

            # Let C920 settle exposure & flush initial corrupted MJPEG frame(s)
            time.sleep(0.8)

            def grab() -> np.ndarray | None:
                with latest_lock:
                    return latest_frame["img"]

            def grab_fc() -> int:
                with latest_lock:
                    return int(latest_frame["fc"])

            def send_cmd(seq: int, c: int, a: int) -> None:
                pkt = send_gif.pack_wall_cmd(seq, c, a, repeat=5)
                for s in sers:
                    s.write(pkt)
                    s.flush()

            try:
                if seq_slots is not None:
                    layout = run_sequential_calibration(
                        grab,
                        send_cmd,
                        slots=seq_slots,
                        settle_s=args.settle,
                        progress_cb=print,
                        debug_dir=args.debug_dir,
                        get_frame_count_fn=grab_fc,
                    )
                else:
                    layout = run_fiducial_calibration(
                        grab,
                        send_cmd,
                        settle_s=args.settle,
                        progress_cb=print,
                        debug_dir=args.debug_dir,
                        get_frame_count_fn=grab_fc,
                    )
            finally:
                stop_ev.set()
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.5)
                rt.join(timeout=1.0)

            layout.save(args.out)
            print(f"Saved layout to {args.out}")
            return 0
        finally:
            for s in sers:
                s.close()

    print("Use --self-test or --calibrate.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
