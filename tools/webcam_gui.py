#!/usr/bin/env python3
"""Interactive webcam & video-to-Badge-Magic live streamer GUI.

Captures live video via ffmpeg (V4L2 webcam or arbitrary video files), lets you
draw/drag/resize a bounding box, tune brightness/contrast/gamma/edge-boost/
auto-level/dithering, preview the exact 44x11 red LED matrix output, and stream
RAM-only G16F frames over USB serial.

Can be launched directly or via:
    tools/send_gif.py --webcam
    tools/send_gif.py --video path/to/video.mp4
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageTk

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import send_gif  # noqa: E402

COLS = send_gif.COLS  # 44
ROWS = send_gif.ROWS  # 11
ASPECT = COLS / ROWS  # 4.0
BEZEL_GAP_PX = 3


def wall_total_rows(badges: int, bezel_gap: bool = True) -> int:
    n = max(1, min(8, int(badges)))
    gap = BEZEL_GAP_PX if bezel_gap else 0
    return n * ROWS + (n - 1) * gap

CAM_W = 640
CAM_H = 360

LED_PITCH = 14
LED_PAD = 12
LED_W = COLS * LED_PITCH + LED_PAD * 2  # 640
LED_H = ROWS * LED_PITCH + LED_PAD * 2  # 178

BAYER_4X4 = (
    np.array(
        [
            [0, 8, 2, 10],
            [12, 4, 14, 6],
            [3, 11, 1, 9],
            [15, 7, 13, 5],
        ],
        dtype=np.float32,
    )
    + 0.5
) / 16.0 - 0.5

BAYER_TILE = np.tile(BAYER_4X4, (3, 11))[:ROWS, :COLS]

try:
    RESAMPLE = Image.Resampling.LANCZOS
except AttributeError:
    RESAMPLE = Image.LANCZOS

# 64-level LED matrix color palette (0..63) matching red SMD badge LEDs
def _build_led_rgb_lut() -> np.ndarray:
    r0, g0, b0 = 0x1A, 0x08, 0x08
    r1, g1, b1 = 0xFF, 0x4B, 0x3A
    lut = np.zeros((64, 3), dtype=np.uint8)
    for i in range(64):
        t = i / 63.0
        lut[i, 0] = round(r0 + (r1 - r0) * t)
        lut[i, 1] = round(g0 + (g1 - g0) * t)
        lut[i, 2] = round(b0 + (b1 - b0) * t)
    return lut


LED_RGB_LUT = _build_led_rgb_lut()
LED_COLORS = {i: f"#{LED_RGB_LUT[i, 0]:02x}{LED_RGB_LUT[i, 1]:02x}{LED_RGB_LUT[i, 2]:02x}" for i in range(64)}

DEFAULT_BBOX = (0.05, 0.225, 0.95, 0.775)  # centered 4:1 box on 16:9 frame


def clamp_bbox(
    bbox: tuple[float, float, float, float],
    lock_aspect: bool,
    frame_aspect: float = CAM_W / CAM_H,
    target_aspect: float = ASPECT,
) -> tuple[float, float, float, float]:
    """Clamp normalized (x0, y0, x1, y1) inside [0, 1] and enforce min size."""
    x0, y0, x1, y1 = bbox
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0

    min_w = 0.08
    min_h = min_w * frame_aspect / target_aspect if lock_aspect else 0.08
    w = max(min_w, min(1.0, x1 - x0))
    h = max(min_h, min(1.0, y1 - y0))

    if lock_aspect:
        target_h = w * frame_aspect / target_aspect
        if target_h <= 1.0:
            h = target_h
        else:
            h = 1.0
            w = h * target_aspect / frame_aspect

    x0 = max(0.0, min(1.0 - w, x0))
    y0 = max(0.0, min(1.0 - h, y0))
    return (x0, y0, x0 + w, y0 + h)


def centered_bbox(
    target_aspect: float = ASPECT,
    frame_aspect: float = CAM_W / CAM_H,
) -> tuple[float, float, float, float]:
    w = 0.90
    h = w * frame_aspect / target_aspect
    if h > 0.90:
        h = 0.90
        w = h * target_aspect / frame_aspect
    return ((1.0 - w) / 2.0, (1.0 - h) / 2.0, (1.0 + w) / 2.0, (1.0 + h) / 2.0)


def centered_4_1_bbox(frame_aspect: float = CAM_W / CAM_H) -> tuple[float, float, float, float]:
    return centered_bbox(ASPECT, frame_aspect)


def _nearest_index(val: float, palette: np.ndarray) -> int:
    return int(np.argmin(np.abs(palette - val)))


def _quantize_dither(arr: np.ndarray, dither: str, levels_mode: str) -> np.ndarray:
    """Quantize float32 [0, 1] array (11x44) into uint8 6-bit levels in 0..63."""
    if levels_mode == "3":
        palette = np.array([0.0, 1.0 / 3.0, 1.0], dtype=np.float32)
        level_map = np.array([0, 21, 63], dtype=np.uint8)
        spread = 0.36
    elif levels_mode == "4":
        palette = np.array([0.0, 1.0 / 3.0, 2.0 / 3.0, 1.0], dtype=np.float32)
        level_map = np.array([0, 21, 42, 63], dtype=np.uint8)
        spread = 1.0 / 3.0
    elif levels_mode == "16":
        palette = np.linspace(0.0, 1.0, 16, dtype=np.float32)
        level_map = np.round(np.linspace(0, 63, 16)).astype(np.uint8)
        spread = 1.0 / 15.0
    else:
        palette = np.linspace(0.0, 1.0, 64, dtype=np.float32)
        level_map = np.arange(64, dtype=np.uint8)
        spread = 1.0 / 63.0

    if dither == "none":
        idx = np.argmin(np.abs(arr[:, :, None] - palette[None, None, :]), axis=2)
        return level_map[idx]

    if dither == "bayer":
        h_a, w_a = arr.shape
        tile = np.tile(BAYER_4X4, ((h_a + 3) // 4, (w_a + 3) // 4))[:h_a, :w_a]
        dithered = arr + tile * spread
        idx = np.argmin(np.abs(dithered[:, :, None] - palette[None, None, :]), axis=2)
        return level_map[idx]

    h_a, w_a = arr.shape
    buf = arr.astype(np.float32, copy=True)
    out = np.zeros((h_a, w_a), dtype=np.uint8)

    if dither == "floyd":
        for y in range(h_a):
            for x in range(w_a):
                old = float(buf[y, x])
                pi = _nearest_index(old, palette)
                new = float(palette[pi])
                out[y, x] = level_map[pi]
                err = old - new
                if x + 1 < w_a:
                    buf[y, x + 1] += err * (7.0 / 16.0)
                if y + 1 < h_a:
                    if x > 0:
                        buf[y + 1, x - 1] += err * (3.0 / 16.0)
                    buf[y + 1, x] += err * (5.0 / 16.0)
                    if x + 1 < w_a:
                        buf[y + 1, x + 1] += err * (1.0 / 16.0)
        return out

    # Atkinson dithering (6/8 error spread -> crisp, punchy contrast on tiny LED grids)
    for y in range(h_a):
        for x in range(w_a):
            old = float(buf[y, x])
            pi = _nearest_index(old, palette)
            new = float(palette[pi])
            out[y, x] = level_map[pi]
            err = (old - new) * 0.125
            if x + 1 < w_a:
                buf[y, x + 1] += err
            if x + 2 < w_a:
                buf[y, x + 2] += err
            if y + 1 < h_a:
                if x > 0:
                    buf[y + 1, x - 1] += err
                buf[y + 1, x] += err
                if x + 1 < w_a:
                    buf[y + 1, x + 1] += err
            if y + 2 < h_a:
                buf[y + 2, x] += err
    return out


def _unsharp_3x3(arr: np.ndarray, amount: float) -> np.ndarray:
    """Fast 3x3 unsharp mask on the 44x11 float32 frame."""
    if amount <= 0.0:
        return arr
    padded = np.pad(arr, 1, mode="edge")
    blur = (
        padded[:-2, :-2] + padded[:-2, 1:-1] + padded[:-2, 2:]
        + padded[1:-1, :-2] + padded[1:-1, 1:-1] + padded[1:-1, 2:]
        + padded[2:, :-2] + padded[2:, 1:-1] + padded[2:, 2:]
    ) / 9.0
    return np.clip(arr + amount * (arr - blur), 0.0, 1.0)


def process_wall_frames(rgb: np.ndarray, params: dict[str, Any]) -> list[np.ndarray]:
    """Process an HxWx3 uint8 RGB frame into N stacked 11x44 uint8 brightness grids."""
    if params.get("mirror", True):
        rgb = rgb[:, ::-1, :]

    badges = max(1, min(8, int(params.get("badges", 1))))
    bezel_gap = bool(params.get("bezel_gap", True))
    gap = BEZEL_GAP_PX if (badges > 1 and bezel_gap) else 0
    total_h = wall_total_rows(badges, bezel_gap)

    h, w = rgb.shape[:2]
    x0, y0, x1, y1 = params.get("bbox", DEFAULT_BBOX)
    px0 = max(0, min(w - 1, int(round(x0 * w))))
    py0 = max(0, min(h - 1, int(round(y0 * h))))
    px1 = max(px0 + 1, min(w, int(round(x1 * w))))
    py1 = max(py0 + 1, min(h, int(round(y1 * h))))
    crop = rgb[py0:py1, px0:px1, :]

    # BT.601 luminance -> resize to full virtual wall (44 x total_h) with Lanczos
    gray = (
        0.299 * crop[:, :, 0].astype(np.float32)
        + 0.587 * crop[:, :, 1].astype(np.float32)
        + 0.114 * crop[:, :, 2].astype(np.float32)
    )
    img_l = Image.fromarray(np.clip(gray, 0, 255).astype(np.uint8), mode="L")
    small = np.asarray(img_l.resize((COLS, total_h), RESAMPLE), dtype=np.float32) / 255.0

    if params.get("auto_level", False):
        lo, hi = np.percentile(small, [2.0, 98.0])
        if hi - lo > 0.02:
            small = np.clip((small - lo) / (hi - lo), 0.0, 1.0)

    edge_boost = float(params.get("edge_boost", 0.0))
    if edge_boost > 0.0:
        small = _unsharp_3x3(small, edge_boost)

    contrast = float(params.get("contrast", 1.0))
    brightness = float(params.get("brightness", 0.0))
    small = (small - 0.5) * contrast + 0.5 + brightness
    small = np.clip(small, 0.0, 1.0)

    gamma = float(params.get("gamma", 1.0))
    if gamma > 0.0 and abs(gamma - 1.0) > 1e-3:
        small = np.power(small, 1.0 / gamma)

    if params.get("invert", False):
        small = 1.0 - small

    dither = str(params.get("dither", "bayer"))
    levels_mode = str(params.get("levels_mode", "64"))
    full = _quantize_dither(small, dither, levels_mode)
    stride = ROWS + gap
    return [full[i * stride : i * stride + ROWS, :] for i in range(badges)]


def process_frame(rgb: np.ndarray, params: dict[str, Any]) -> np.ndarray:
    """Process an HxWx3 uint8 RGB frame into an 11x44 uint8 brightness grid."""
    return process_wall_frames(rgb, {**params, "badges": 1})[0]


class WebcamCapture:
    """Background ffmpeg V4L2 capture keeping only the latest RGB frame."""

    def __init__(self, device: str = "/dev/video0", width: int = CAM_W, height: int = CAM_H):
        self.device = device
        self.width = width
        self.height = height
        self._frame: np.ndarray | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._proc: subprocess.Popen[bytes] | None = None
        self._thread: threading.Thread | None = None
        self.error: str | None = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self._thread is not None:
            self._thread.join(timeout=1.5)

    def get_frame(self) -> np.ndarray | None:
        with self._lock:
            return self._frame

    def _spawn(self, input_format: str | None, w: int, h: int) -> subprocess.Popen[bytes]:
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "v4l2",
        ]
        if input_format:
            cmd += ["-input_format", input_format]
        cmd += [
            "-video_size",
            f"{w}x{h}",
            "-framerate",
            "30",
            "-i",
            self.device,
            "-vf",
            f"scale={self.width}:{self.height}",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ]
        return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)

    def _read_exact(self, pipe: Any, n: int) -> bytes | None:
        chunks = []
        got = 0
        while got < n and not self._stop.is_set():
            data = pipe.read(n - got)
            if not data:
                return None
            chunks.append(data)
            got += len(data)
        return b"".join(chunks) if got == n else None

    def _run(self) -> None:
        frame_bytes = self.width * self.height * 3
        attempts = (
            ("mjpeg", self.width, self.height),
            ("mjpeg", 640, 480),
            (None, 640, 480),
        )
        for fmt, w, h in attempts:
            if self._stop.is_set():
                return
            try:
                proc = self._spawn(fmt, w, h)
            except FileNotFoundError:
                self.error = "ffmpeg not found in PATH"
                return
            self._proc = proc
            first = self._read_exact(proc.stdout, frame_bytes)
            if first is not None:
                self.error = None
                with self._lock:
                    self._frame = np.frombuffer(first, dtype=np.uint8).reshape((self.height, self.width, 3)).copy()
                while not self._stop.is_set():
                    raw = self._read_exact(proc.stdout, frame_bytes)
                    if raw is None:
                        break
                    arr = np.frombuffer(raw, dtype=np.uint8).reshape((self.height, self.width, 3)).copy()
                    with self._lock:
                        self._frame = arr
                return
            stderr = (proc.stderr.read() or b"").decode("utf-8", errors="replace").strip()
            self.error = stderr or f"Could not open {self.device}"
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                pass


class VideoFileCapture:
    """Background ffmpeg video file decoder with real-time pacing, seeking, and looping."""

    def __init__(
        self,
        path: str | Path,
        width: int = CAM_W,
        height: int = CAM_H,
        loop: bool = True,
    ):
        self.path = Path(path)
        self.width = width
        self.height = height
        self.loop = loop
        self.speed = 1.0
        self.paused = False
        self.position_s = 0.0
        self.duration_s = 0.0
        self.source_fps = 30.0
        self.error: str | None = None

        self._frame: np.ndarray | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._seek_req: float | None = None
        self._at_eof = False
        self._proc: subprocess.Popen[bytes] | None = None
        self._thread: threading.Thread | None = None

        self._probe()

    def _probe(self) -> None:
        if not self.path.is_file():
            self.error = f"Video file not found: {self.path}"
            return
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,r_frame_rate,avg_frame_rate:format=duration",
            "-of",
            "json",
            str(self.path),
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5.0)
            if res.returncode != 0:
                return
            info = json.loads(res.stdout or "{}")
            fmt = info.get("format") or {}
            dur = fmt.get("duration")
            if dur is not None:
                try:
                    self.duration_s = max(0.0, float(dur))
                except (TypeError, ValueError):
                    pass
            streams = info.get("streams") or []
            if streams:
                st = streams[0]
                for key in ("avg_frame_rate", "r_frame_rate"):
                    rate = st.get(key)
                    if isinstance(rate, str) and "/" in rate:
                        num_s, den_s = rate.split("/", 1)
                        try:
                            num, den = float(num_s), float(den_s)
                            if den > 0 and num > 0:
                                fps = num / den
                                if 1.0 <= fps <= 120.0:
                                    self.source_fps = fps
                                    break
                        except ValueError:
                            pass
        except (FileNotFoundError, subprocess.TimeoutExpired, json.JSONDecodeError, OSError):
            pass

    def start(self) -> None:
        self._stop.clear()
        self._wake.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _terminate_proc(self) -> None:
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
        self._proc = None

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._terminate_proc()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def get_frame(self) -> np.ndarray | None:
        with self._lock:
            return self._frame

    def seek(self, seconds: float) -> None:
        if self.duration_s > 0.0:
            target = max(0.0, min(self.duration_s, float(seconds)))
        else:
            target = max(0.0, float(seconds))
        with self._lock:
            self._seek_req = target
            self.position_s = target
            self._at_eof = False
        self._wake.set()
        self._terminate_proc()

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self.paused = bool(paused)
            if not self.paused and self._at_eof:
                self._seek_req = 0.0
                self.position_s = 0.0
                self._at_eof = False
        self._wake.set()

    def toggle_paused(self) -> bool:
        with self._lock:
            new_state = not self.paused
            self.paused = new_state
            if not new_state and self._at_eof:
                self._seek_req = 0.0
                self.position_s = 0.0
                self._at_eof = False
        self._wake.set()
        return new_state

    def _spawn(self, start_s: float) -> subprocess.Popen[bytes]:
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
        ]
        if start_s > 0.0:
            cmd += ["-ss", f"{start_s:.3f}"]
        cmd += [
            "-i",
            str(self.path),
            "-vf",
            (
                f"scale={self.width}:{self.height}:force_original_aspect_ratio=decrease,"
                f"pad={self.width}:{self.height}:(ow-iw)/2:(oh-ih)/2:black"
            ),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ]
        return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)

    def _read_exact(self, pipe: Any, n: int) -> bytes | None:
        chunks = []
        got = 0
        while got < n and not self._stop.is_set():
            data = pipe.read(n - got)
            if not data:
                return None
            chunks.append(data)
            got += len(data)
        return b"".join(chunks) if got == n else None

    def _run(self) -> None:
        frame_bytes = self.width * self.height * 3
        start_s = 0.0
        while not self._stop.is_set():
            with self._lock:
                if self._seek_req is not None:
                    start_s = self._seek_req
                    self._seek_req = None
            self._wake.clear()

            try:
                proc = self._spawn(start_s)
            except FileNotFoundError:
                self.error = "ffmpeg not found in PATH"
                return
            self._proc = proc

            first = self._read_exact(proc.stdout, frame_bytes)
            if self._stop.is_set():
                self._terminate_proc()
                return
            with self._lock:
                has_seek = self._seek_req is not None
            if has_seek:
                self._terminate_proc()
                continue

            if first is None:
                stderr = (proc.stderr.read() or b"").decode("utf-8", errors="replace").strip()
                self._terminate_proc()
                # If we seeked past the last decodable frame, clamp back cleanly
                if start_s > 0.0 and not stderr:
                    self.error = None
                    with self._lock:
                        self._at_eof = True
                        if self.loop:
                            start_s = 0.0
                            continue
                        self.paused = True
                        if self.duration_s > 0.0:
                            self.position_s = self.duration_s
                    while not self._stop.is_set():
                        self._wake.wait(0.1)
                        with self._lock:
                            if self._seek_req is not None or not self.paused:
                                break
                    continue
                self.error = stderr or f"Could not decode video: {self.path}"
                return

            self.error = None
            with self._lock:
                self._frame = np.frombuffer(first, dtype=np.uint8).reshape((self.height, self.width, 3)).copy()
                self.position_s = start_s
                self._at_eof = False

            frame_idx = 0
            next_t = time.monotonic()
            restarted = False
            while not self._stop.is_set():
                with self._lock:
                    if self._seek_req is not None:
                        restarted = True
                        break
                    paused = self.paused
                    speed = max(0.25, min(2.0, float(self.speed)))

                if paused:
                    self._wake.wait(0.05)
                    self._wake.clear()
                    next_t = time.monotonic()
                    continue

                period = 1.0 / max(0.5, self.source_fps * speed)
                next_t += period
                sleep_s = next_t - time.monotonic()
                if sleep_s > 0:
                    if self._wake.wait(sleep_s):
                        self._wake.clear()
                        next_t = time.monotonic()
                        continue
                elif sleep_s < -0.25:
                    next_t = time.monotonic()

                raw = self._read_exact(proc.stdout, frame_bytes)
                if self._stop.is_set():
                    break
                with self._lock:
                    if self._seek_req is not None:
                        restarted = True
                        break
                if raw is None:
                    break

                frame_idx += 1
                arr = np.frombuffer(raw, dtype=np.uint8).reshape((self.height, self.width, 3)).copy()
                with self._lock:
                    self._frame = arr
                    self.position_s = start_s + frame_idx / self.source_fps
                    if self.duration_s > 0.0 and self.position_s > self.duration_s:
                        self.position_s = self.duration_s

            self._terminate_proc()
            if self._stop.is_set():
                return
            if restarted:
                continue

            # EOF reached naturally
            with self._lock:
                should_loop = self.loop
            if should_loop:
                start_s = 0.0
                continue

            with self._lock:
                self._at_eof = True
                self.paused = True
                if self.duration_s > 0.0:
                    self.position_s = self.duration_s
            while not self._stop.is_set():
                self._wake.wait(0.1)
                self._wake.clear()
                with self._lock:
                    if self._seek_req is not None:
                        break
                    if not self.paused:
                        break
            start_s = 0.0


def _fmt_time(seconds: float) -> str:
    sec = max(0, int(seconds))
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


class BadgeStreamer:
    """Background USB CDC sender streaming G64F/G16F (1 badge) or G64W/G16W (multi-badge wall)."""

    def __init__(self, port: str | None = None):
        self.requested_port = port
        self.active_port: str | None = None
        self.connected = False
        self.enabled = True
        self.target_fps = 30.0
        self.measured_fps = 0.0
        self.status_text = "Connecting..."
        self._latest_frames: list[list[int]] | None = None
        self._latest_is64: bool = True
        self._wall_seq = 0
        self._lock = threading.Lock()
        self._ser_lock = threading.Lock()
        self._stop = threading.Event()
        self._reconnect = threading.Event()
        self._snapshot_req: list[int] | None = None
        self._snapshot_result: str | None = None
        self._ser: Any = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
        self._close_serial()

    def request_reconnect(self) -> None:
        self._reconnect.set()

    def submit_wall_frames(self, grids: list[np.ndarray], is64: bool = True) -> None:
        frames = [[int(v) for v in g.reshape(-1)] for g in grids]
        with self._lock:
            self._latest_frames = frames
            self._latest_is64 = bool(is64)

    def submit_frame(self, grid: np.ndarray, is64: bool = True) -> None:
        self.submit_wall_frames([grid], is64=is64)

    def request_snapshot(self, grid: np.ndarray) -> None:
        flat = [int(v) for v in grid.reshape(-1)]
        with self._lock:
            self._snapshot_req = flat

    def pop_snapshot_result(self) -> str | None:
        with self._lock:
            res = self._snapshot_result
            self._snapshot_result = None
            return res

    def _close_serial(self) -> None:
        with self._ser_lock:
            if self._ser is not None:
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None
            self.connected = False

    def _open_serial(self) -> bool:
        import serial

        port = self.requested_port or send_gif.find_serial_port()
        if not port:
            self.active_port = None
            self.status_text = "No badge found (/dev/ttyACM*)"
            return False
        try:
            ser = serial.Serial(
                port=port,
                baudrate=115200,
                timeout=0.3,
                write_timeout=1.0,
                dsrdtr=False,
                rtscts=False,
            )
        except Exception as exc:
            self.active_port = port
            self.status_text = f"Open failed: {exc}"
            return False
        with self._ser_lock:
            self._ser = ser
            self.active_port = port
            self.connected = True
            self.status_text = f"Connected: {port}"
        return True

    def _send_snapshot(self, levels: list[int]) -> None:
        if not self.connected and not self._open_serial():
            with self._lock:
                self._snapshot_result = "Snapshot failed: badge not connected"
            return
        payload = send_gif.build_g64a([(levels, 100)], 100)
        try:
            with self._ser_lock:
                assert self._ser is not None
                self._ser.reset_input_buffer()
                sent = 0
                while sent < len(payload):
                    self._ser.write(payload[sent : sent + 64])
                    self._ser.flush()
                    sent += 64
                deadline = time.monotonic() + 2.5
                ack = "sent"
                while time.monotonic() < deadline:
                    line = self._ser.readline()
                    if not line:
                        continue
                    text = line.decode("utf-8", errors="replace").strip()
                    if "G16A OK" in text:
                        ack = "saved to flash (G16A OK)"
                        break
                    if "G16A ERR" in text:
                        ack = "badge error (G16A ERR)"
                        break
            with self._lock:
                self._snapshot_result = f"Snapshot {ack}"
        except Exception as exc:
            self._close_serial()
            with self._lock:
                self._snapshot_result = f"Snapshot failed: {exc}"

    def _run(self) -> None:
        sent_count = 0
        fps_t0 = time.monotonic()
        next_t = fps_t0

        while not self._stop.is_set():
            if self._reconnect.is_set():
                self._reconnect.clear()
                self._close_serial()
                self.measured_fps = 0.0

            with self._lock:
                snap = self._snapshot_req
                self._snapshot_req = None
            if snap is not None:
                self._send_snapshot(snap)
                next_t = time.monotonic()
                continue

            if not self.enabled:
                self.measured_fps = 0.0
                if self.connected:
                    self.status_text = f"Paused ({self.active_port})"
                time.sleep(0.05)
                next_t = time.monotonic()
                continue

            if not self.connected:
                if not self._open_serial():
                    time.sleep(1.0)
                    continue
                next_t = time.monotonic()

            with self._lock:
                frames = self._latest_frames
                is64 = self._latest_is64
            if not frames:
                time.sleep(0.02)
                continue

            try:
                with self._ser_lock:
                    assert self._ser is not None
                    if len(frames) == 1:
                        if is64:
                            pkt = send_gif.pack_live_frame_64(frames[0])
                        else:
                            lv16 = [(v * 15 + 31) // 63 for v in frames[0]]
                            pkt = send_gif.pack_live_frame(lv16)
                        for off in range(0, len(pkt), 64):
                            self._ser.write(pkt[off : off + 64])
                        self._ser.flush()
                    else:
                        seq = self._wall_seq
                        self._wall_seq = (self._wall_seq + 1) & 0xFF
                        pace_s = 0.011 if is64 else 0.007
                        # Send RF receivers (#N..#2) first, then USB badge (#1)
                        for slot in range(len(frames) - 1, 0, -1):
                            if is64:
                                pkt = send_gif.pack_wall_frame_64(slot, seq, frames[slot], commit=False)
                            else:
                                lv16 = [(v * 15 + 31) // 63 for v in frames[slot]]
                                pkt = send_gif.pack_wall_frame_16(slot, seq, lv16, commit=False)
                            for off in range(0, len(pkt), 64):
                                self._ser.write(pkt[off : off + 64])
                            self._ser.flush()
                            time.sleep(pace_s)
                        if is64:
                            pkt0 = send_gif.pack_wall_frame_64(0, seq, frames[0], commit=True)
                        else:
                            lv16 = [(v * 15 + 31) // 63 for v in frames[0]]
                            pkt0 = send_gif.pack_wall_frame_16(0, seq, lv16, commit=True)
                        for off in range(0, len(pkt0), 64):
                            self._ser.write(pkt0[off : off + 64])
                        self._ser.flush()
                sent_count += 1
                if len(frames) > 1:
                    tag = "64-lvl / 2-pkt" if is64 else "16-lvl / 1-pkt"
                    self.status_text = f"Wall ×{len(frames)} ({tag}): {self.active_port}"
                else:
                    self.status_text = f"Streaming: {self.active_port}"
            except Exception as exc:
                self._close_serial()
                self.measured_fps = 0.0
                self.status_text = f"Disconnected: {exc}"
                time.sleep(0.5)
                continue

            now = time.monotonic()
            if now - fps_t0 >= 0.5:
                self.measured_fps = sent_count / (now - fps_t0)
                sent_count = 0
                fps_t0 = now

            period = 1.0 / max(1.0, min(58.0, self.target_fps))
            next_t += period
            sleep_s = next_t - time.monotonic()
            if sleep_s > 0:
                time.sleep(sleep_s)
            elif sleep_s < -0.25:
                next_t = time.monotonic()


class WebcamApp:
    """Dark-themed tkinter GUI for live webcam & video-to-badge streaming."""

    def __init__(
        self,
        root: tk.Tk,
        camera: str = "/dev/video0",
        video: str | Path | None = None,
        port: str | None = None,
        dither: str = "bayer",
        gamma: float = 1.0,
        invert: bool = False,
        fps: float = 30.0,
        badges: int = 1,
        start_hardware: bool = True,
    ):
        self.root = root
        self.root.configure(bg="#18181c")
        self.root.resizable(False, False)

        self.camera = camera
        self.video_path: Path | None = Path(video) if video is not None else None
        self.start_hardware = start_hardware
        self.drag_mode: str | None = None
        self.drag_start: tuple[float, float] = (0.0, 0.0)
        self.drag_orig_bbox: tuple[float, float, float, float] = DEFAULT_BBOX
        self._cam_photo: ImageTk.PhotoImage | None = None
        self._led_photo: ImageTk.PhotoImage | None = None
        self._led_mask_cache: dict[int, np.ndarray] = {}
        init_badges = max(1, min(8, int(badges)))
        self._last_grids: list[np.ndarray] = [np.zeros((ROWS, COLS), dtype=np.uint8) for _ in range(init_badges)]
        self._seeking = False
        self._ignore_seek_cb = False

        # Tk variables
        self.var_stream = tk.BooleanVar(value=True)
        self.var_lock_aspect = tk.BooleanVar(value=True)
        self.var_badges = tk.IntVar(value=init_badges)
        self.var_bezel_gap = tk.BooleanVar(value=True)
        self.bbox = centered_bbox(self._target_aspect())
        self.var_lock_label = tk.StringVar(value="")
        self.var_led_label = tk.StringVar(value="")
        self._update_wall_labels()
        self.var_dither = tk.StringVar(value=dither if dither in ("none", "bayer", "floyd", "atkinson") else "bayer")
        self.var_levels = tk.StringVar(value="64")
        self.var_brightness = tk.DoubleVar(value=0.0)
        self.var_contrast = tk.DoubleVar(value=1.2)
        self.var_gamma = tk.DoubleVar(value=max(0.3, min(3.0, gamma)))
        self.var_edge = tk.DoubleVar(value=0.3)
        self.var_fps = tk.IntVar(value=max(5, min(58, int(round(fps)))))
        self.var_mirror = tk.BooleanVar(value=self.video_path is None)
        self.var_autolevel = tk.BooleanVar(value=False)
        self.var_invert = tk.BooleanVar(value=invert)
        self.var_status = tk.StringVar(value="Initializing...")
        self.var_fps_readout = tk.StringVar(value="0.0 FPS")
        self.var_toast = tk.StringVar(value="")
        self.var_source_label = tk.StringVar(value="")
        self.var_loop = tk.BooleanVar(value=True)
        self.var_speed = tk.DoubleVar(value=1.0)
        self.var_speed_label = tk.StringVar(value="1.00×")
        self.var_time = tk.StringVar(value="00:00 / 00:00")
        self.var_play_btn = tk.StringVar(value="Pause")

        self.capture: WebcamCapture | VideoFileCapture = self._make_capture(self.video_path)
        self.streamer = BadgeStreamer(port=port)

        self._build_ui()
        self._sync_source_ui()
        self.root.bind("<space>", self._on_space)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        if self.start_hardware:
            self.capture.start()
            self.streamer.target_fps = float(self.var_fps.get())
            self.streamer.start()

        self._tick()

    def _target_aspect(self) -> float:
        return COLS / wall_total_rows(self.var_badges.get(), self.var_bezel_gap.get())

    def _update_wall_labels(self) -> None:
        n = max(1, min(8, int(self.var_badges.get())))
        h = wall_total_rows(n, self.var_bezel_gap.get())
        self.var_lock_label.set(f"Lock Aspect ({COLS}×{h})")
        if n > 1:
            self.var_led_label.set(f"Live {COLS}×{h} Wall Preview (#1 USB, #2..#{n} RF)")
        else:
            self.var_led_label.set(f"Live {COLS}×{ROWS} LED Matrix Preview (exact levels sent to badge)")

    def _on_wall_change(self) -> None:
        self._update_wall_labels()
        if self.var_lock_aspect.get():
            self.bbox = clamp_bbox(self.bbox, True, target_aspect=self._target_aspect())

    def _make_capture(self, video_path: Path | None) -> WebcamCapture | VideoFileCapture:
        if video_path is not None:
            return VideoFileCapture(video_path, loop=self.var_loop.get())
        return WebcamCapture(device=self.camera)

    def _is_video(self) -> bool:
        return isinstance(self.capture, VideoFileCapture)

    def _sync_source_ui(self) -> None:
        if isinstance(self.capture, VideoFileCapture):
            name = self.capture.path.name
            self.root.title(f"Badge Magic — Video Streamer ({name})")
            self.var_source_label.set(
                f"Video ({name}) — drag box to move, corners to resize, outside to redraw"
            )
            dur = self.capture.duration_s
            self.seek_scale.config(to=max(0.1, dur))
            self.transport_frame.pack(fill="x", pady=(6, 4), after=self.cam_canvas)
        else:
            self.root.title("Badge Magic — Webcam Live Streamer")
            self.var_source_label.set(
                f"Webcam ({self.camera}) — drag box to move, corners to resize, outside to redraw"
            )
            self.transport_frame.pack_forget()

    def _switch_source(self, video_path: Path | None) -> None:
        old = self.capture
        old.stop()
        self.video_path = video_path
        self.capture = self._make_capture(video_path)
        self.var_mirror.set(video_path is None)
        self._seeking = False
        self.var_play_btn.set("Pause")
        self._sync_source_ui()
        if self.start_hardware:
            self.capture.start()
        if video_path is not None:
            self.var_toast.set(f"Loaded: {video_path.name}")
        else:
            self.var_toast.set(f"Switched to webcam ({self.camera})")

    def _build_ui(self) -> None:
        bg = "#18181c"
        panel = "#222228"
        fg = "#e8e8ee"
        muted = "#9b9ba8"
        accent = "#ff4b3a"

        main = tk.Frame(self.root, bg=bg, padx=12, pady=12)
        main.pack(fill="both", expand=True)

        left = tk.Frame(main, bg=bg)
        left.grid(row=0, column=0, sticky="n", padx=(0, 12))

        tk.Label(
            left,
            textvariable=self.var_source_label,
            bg=bg,
            fg=muted,
            font=("sans-serif", 9),
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

        self.cam_canvas = tk.Canvas(
            left, width=CAM_W, height=CAM_H, bg="#0d0d10", highlightthickness=1, highlightbackground="#383842"
        )
        self.cam_canvas.pack()
        self.cam_canvas.bind("<ButtonPress-1>", self._on_cam_down)
        self.cam_canvas.bind("<B1-Motion>", self._on_cam_drag)
        self.cam_canvas.bind("<ButtonRelease-1>", self._on_cam_up)

        # Video playback transport bar (packed when a video file is active)
        self.transport_frame = tk.Frame(left, bg=panel, padx=8, pady=6)
        tk.Button(
            self.transport_frame,
            textvariable=self.var_play_btn,
            command=self._on_toggle_play,
            width=6,
            bg="#32323b",
            fg=fg,
            activebackground="#444450",
            activeforeground=fg,
            relief="flat",
            font=("sans-serif", 9),
            padx=6,
            pady=2,
        ).pack(side="left", padx=(0, 8))

        self.seek_scale = tk.Scale(
            self.transport_frame,
            from_=0.0,
            to=1.0,
            resolution=0.05,
            orient="horizontal",
            showvalue=False,
            bg=panel,
            fg=fg,
            troughcolor="#121216",
            activebackground=accent,
            highlightthickness=0,
            bd=0,
            length=230,
        )
        self.seek_scale.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.seek_scale.bind("<ButtonPress-1>", self._on_seek_start)
        self.seek_scale.bind("<ButtonRelease-1>", self._on_seek_end)

        tk.Label(
            self.transport_frame,
            textvariable=self.var_time,
            bg=panel,
            fg=fg,
            font=("monospace", 8),
            width=13,
            anchor="e",
        ).pack(side="left", padx=(0, 8))

        tk.Checkbutton(
            self.transport_frame,
            text="Loop",
            variable=self.var_loop,
            bg=panel,
            fg=fg,
            activebackground=panel,
            activeforeground=fg,
            selectcolor="#18181c",
            highlightthickness=0,
            font=("sans-serif", 8),
        ).pack(side="left", padx=(0, 6))

        tk.Label(
            self.transport_frame,
            textvariable=self.var_speed_label,
            bg=panel,
            fg=muted,
            font=("monospace", 8),
            width=5,
            anchor="e",
        ).pack(side="left")

        tk.Scale(
            self.transport_frame,
            variable=self.var_speed,
            from_=0.25,
            to=2.0,
            resolution=0.25,
            orient="horizontal",
            showvalue=False,
            command=lambda v: self.var_speed_label.set(f"{float(v):.2f}×"),
            bg=panel,
            fg=fg,
            troughcolor="#121216",
            activebackground=accent,
            highlightthickness=0,
            bd=0,
            length=70,
        ).pack(side="left", padx=(4, 0))

        tk.Label(
            left,
            textvariable=self.var_led_label,
            bg=bg,
            fg=muted,
            font=("sans-serif", 9),
            anchor="w",
        ).pack(fill="x", pady=(10, 4))

        self.led_canvas = tk.Canvas(
            left, width=LED_W, height=LED_H, bg="#100606", highlightthickness=1, highlightbackground="#383842"
        )
        self.led_canvas.pack()

        # Right sidebar
        side = tk.Frame(main, bg=panel, padx=12, pady=10, width=280)
        side.grid(row=0, column=1, sticky="ns")
        side.grid_propagate(False)

        def section(title: str) -> None:
            tk.Label(
                side, text=title, bg=panel, fg=accent, font=("sans-serif", 9, "bold"), anchor="w"
            ).pack(fill="x", pady=(8, 2))

        def check_row(text: str, var: tk.BooleanVar, cmd: Any = None) -> tk.Checkbutton:
            cb = tk.Checkbutton(
                side,
                text=text,
                variable=var,
                command=cmd,
                bg=panel,
                fg=fg,
                activebackground=panel,
                activeforeground=fg,
                selectcolor="#18181c",
                highlightthickness=0,
                anchor="w",
            )
            cb.pack(fill="x")
            return cb

        def slider_row(
            label: str, var: tk.Variable, from_: float, to: float, res: float
        ) -> None:
            row = tk.Frame(side, bg=panel)
            row.pack(fill="x", pady=(2, 0))
            tk.Label(row, text=label, bg=panel, fg=fg, font=("sans-serif", 9), anchor="w").pack(
                side="left"
            )
            val_lbl = tk.Label(row, bg=panel, fg=muted, font=("monospace", 8))
            val_lbl.pack(side="right")

            def fmt(*_: Any) -> None:
                v = var.get()
                val_lbl.config(text=f"{v:.2f}" if isinstance(v, float) else f"{v}")

            var.trace_add("write", fmt)
            fmt()
            tk.Scale(
                side,
                variable=var,
                from_=from_,
                to=to,
                resolution=res,
                orient="horizontal",
                showvalue=False,
                bg=panel,
                fg=fg,
                troughcolor="#121216",
                activebackground=accent,
                highlightthickness=0,
                bd=0,
                length=245,
            ).pack(fill="x")

        def btn_row(buttons: list[tuple[str, Any]]) -> None:
            row = tk.Frame(side, bg=panel)
            row.pack(fill="x", pady=3)
            for idx, (text, cmd) in enumerate(buttons):
                tk.Button(
                    row,
                    text=text,
                    command=cmd,
                    bg="#32323b",
                    fg=fg,
                    activebackground="#444450",
                    activeforeground=fg,
                    relief="flat",
                    font=("sans-serif", 9),
                    padx=6,
                    pady=3,
                ).pack(side="left", expand=True, fill="x", padx=(0 if idx == 0 else 4, 0))

        # Status
        tk.Label(
            side, textvariable=self.var_status, bg=panel, fg=fg, font=("monospace", 8), anchor="w"
        ).pack(fill="x")
        tk.Label(
            side, textvariable=self.var_fps_readout, bg=panel, fg=muted, font=("monospace", 8), anchor="w"
        ).pack(fill="x")
        check_row("Stream to Badge", self.var_stream)
        btn_row(
            [
                ("Reconnect USB", self.streamer.request_reconnect),
                ("Snapshot → Flash", self._on_snapshot),
            ]
        )

        # Source selector
        section("SOURCE")
        btn_row(
            [
                ("Open Video…", self._on_open_video),
                ("Webcam", self._on_use_webcam),
            ]
        )

        # Multi-badge RF Wall
        section("MULTI-BADGE WALL")
        wrow = tk.Frame(side, bg=panel)
        wrow.pack(fill="x")
        for n in (1, 2, 3, 4, 6):
            tk.Radiobutton(
                wrow,
                text=f"{n}",
                variable=self.var_badges,
                value=n,
                command=self._on_wall_change,
                bg=panel,
                fg=fg,
                activebackground=panel,
                activeforeground=fg,
                selectcolor="#18181c",
                highlightthickness=0,
                font=("sans-serif", 9),
            ).pack(side="left", padx=(0, 6))
        check_row("Bezel Gap (3 px)", self.var_bezel_gap, self._on_wall_change)

        # Bounding box
        section("BOUNDING BOX")
        cb_lock = tk.Checkbutton(
            side,
            textvariable=self.var_lock_label,
            variable=self.var_lock_aspect,
            command=self._on_lock_toggle,
            bg=panel,
            fg=fg,
            activebackground=panel,
            activeforeground=fg,
            selectcolor="#18181c",
            highlightthickness=0,
            anchor="w",
        )
        cb_lock.pack(fill="x")
        btn_row(
            [
                ("Center Box", self._on_center_box),
                ("Full Frame", self._on_full_frame),
            ]
        )

        # Dithering
        section("DITHERING")
        dgrid = tk.Frame(side, bg=panel)
        dgrid.pack(fill="x")
        for i, (label, val) in enumerate(
            (("None", "none"), ("Bayer 4×4", "bayer"), ("Floyd-Steinberg", "floyd"), ("Atkinson", "atkinson"))
        ):
            tk.Radiobutton(
                dgrid,
                text=label,
                variable=self.var_dither,
                value=val,
                bg=panel,
                fg=fg,
                activebackground=panel,
                activeforeground=fg,
                selectcolor="#18181c",
                highlightthickness=0,
                font=("sans-serif", 9),
                anchor="w",
            ).grid(row=i // 2, column=i % 2, sticky="w", padx=(0, 8))

        # Brightness levels
        section("BRIGHTNESS LEVELS")
        lrow = tk.Frame(side, bg=panel)
        lrow.pack(fill="x")
        for label, val in (("64-lvl", "64"), ("16-lvl", "16"), ("4-lvl", "4"), ("3-lvl", "3")):
            tk.Radiobutton(
                lrow,
                text=label,
                variable=self.var_levels,
                value=val,
                bg=panel,
                fg=fg,
                activebackground=panel,
                activeforeground=fg,
                selectcolor="#18181c",
                highlightthickness=0,
                font=("sans-serif", 8),
            ).pack(side="left", padx=(0, 8))

        # Sliders
        section("IMAGE ADJUSTMENTS")
        slider_row("Brightness", self.var_brightness, -1.0, 1.0, 0.05)
        slider_row("Contrast", self.var_contrast, 0.2, 3.0, 0.05)
        slider_row("Gamma", self.var_gamma, 0.3, 3.0, 0.05)
        slider_row("Edge Boost", self.var_edge, 0.0, 2.0, 0.05)
        slider_row("Target FPS", self.var_fps, 5, 58, 1)

        # Toggles
        trow = tk.Frame(side, bg=panel)
        trow.pack(fill="x", pady=(4, 2))
        for text, var in (("Mirror", self.var_mirror), ("Auto-Level", self.var_autolevel), ("Invert", self.var_invert)):
            tk.Checkbutton(
                trow,
                text=text,
                variable=var,
                bg=panel,
                fg=fg,
                activebackground=panel,
                activeforeground=fg,
                selectcolor="#18181c",
                highlightthickness=0,
                font=("sans-serif", 9),
            ).pack(side="left", padx=(0, 4))

        btn_row([("Reset Controls", self._on_reset)])

        tk.Label(
            side, textvariable=self.var_toast, bg=panel, fg="#7ee787", font=("sans-serif", 8), anchor="w"
        ).pack(fill="x", pady=(4, 0))

    # --- Controls callbacks ---

    def _on_open_video(self) -> None:
        path = filedialog.askopenfilename(
            title="Select Video File",
            filetypes=[
                (
                    "Video files",
                    "*.mp4 *.mkv *.webm *.avi *.mov *.m4v *.gif *.mpeg *.mpg *.flv *.wmv",
                ),
                ("All files", "*.*"),
            ],
        )
        if path:
            self._switch_source(Path(path))

    def _on_use_webcam(self) -> None:
        if self._is_video():
            self._switch_source(None)

    def _on_toggle_play(self) -> None:
        if isinstance(self.capture, VideoFileCapture):
            paused = self.capture.toggle_paused()
            self.var_play_btn.set("Play" if paused else "Pause")

    def _on_space(self, _event: tk.Event[Any]) -> None:
        if isinstance(self.capture, VideoFileCapture):
            self._on_toggle_play()

    def _on_seek_start(self, _event: tk.Event[Any]) -> None:
        self._seeking = True

    def _on_seek_end(self, _event: tk.Event[Any]) -> None:
        if isinstance(self.capture, VideoFileCapture):
            self.capture.seek(float(self.seek_scale.get()))
        self._seeking = False

    def _on_lock_toggle(self) -> None:
        if self.var_lock_aspect.get():
            self.bbox = clamp_bbox(self.bbox, True, target_aspect=self._target_aspect())

    def _on_center_box(self) -> None:
        self.bbox = centered_bbox(self._target_aspect())

    def _on_full_frame(self) -> None:
        self.var_lock_aspect.set(False)
        self.bbox = (0.0, 0.0, 1.0, 1.0)

    def _on_snapshot(self) -> None:
        self.streamer.request_snapshot(self._last_grids[0])
        self.var_toast.set("Saving #1 snapshot to flash...")

    def _on_reset(self) -> None:
        self.var_brightness.set(0.0)
        self.var_contrast.set(1.2)
        self.var_gamma.set(1.0)
        self.var_edge.set(0.3)
        self.var_fps.set(30)
        self.var_dither.set("bayer")
        self.var_levels.set("64")
        self.var_mirror.set(not self._is_video())
        self.var_autolevel.set(False)
        self.var_invert.set(False)
        self.var_bezel_gap.set(True)
        self.var_lock_aspect.set(True)
        self._update_wall_labels()
        self.bbox = centered_bbox(self._target_aspect())
        self.var_toast.set("Controls reset")

    # --- Interactive bounding box mouse handlers ---

    def _canvas_to_norm(self, x: float, y: float) -> tuple[float, float]:
        return (max(0.0, min(1.0, x / CAM_W)), max(0.0, min(1.0, y / CAM_H)))

    def _on_cam_down(self, event: tk.Event[Any]) -> None:
        nx, ny = self._canvas_to_norm(event.x, event.y)
        x0, y0, x1, y1 = self.bbox
        tol_x = 12.0 / CAM_W
        tol_y = 12.0 / CAM_H

        corners = {
            "tl": (x0, y0),
            "tr": (x1, y0),
            "bl": (x0, y1),
            "br": (x1, y1),
        }
        for name, (cx, cy) in corners.items():
            if abs(nx - cx) <= tol_x and abs(ny - cy) <= tol_y:
                self.drag_mode = name
                self.drag_start = (nx, ny)
                self.drag_orig_bbox = self.bbox
                return

        if x0 <= nx <= x1 and y0 <= ny <= y1:
            self.drag_mode = "move"
        else:
            self.drag_mode = "draw"
        self.drag_start = (nx, ny)
        self.drag_orig_bbox = self.bbox

    def _on_cam_drag(self, event: tk.Event[Any]) -> None:
        if self.drag_mode is None:
            return
        nx, ny = self._canvas_to_norm(event.x, event.y)
        sx, sy = self.drag_start
        x0, y0, x1, y1 = self.drag_orig_bbox
        lock = self.var_lock_aspect.get()

        if self.drag_mode == "move":
            w, h = x1 - x0, y1 - y0
            nx0 = max(0.0, min(1.0 - w, x0 + (nx - sx)))
            ny0 = max(0.0, min(1.0 - h, y0 + (ny - sy)))
            self.bbox = (nx0, ny0, nx0 + w, ny0 + h)
            return

        if self.drag_mode == "draw":
            self.bbox = clamp_bbox((sx, sy, nx, ny), lock, target_aspect=self._target_aspect())
            return

        # Corner resize: keep opposite corner anchored
        ta = self._target_aspect()
        if self.drag_mode == "tl":
            self.bbox = clamp_bbox((nx, ny, x1, y1), lock, target_aspect=ta)
        elif self.drag_mode == "tr":
            self.bbox = clamp_bbox((x0, ny, nx, y1), lock, target_aspect=ta)
        elif self.drag_mode == "bl":
            self.bbox = clamp_bbox((nx, y0, x1, ny), lock, target_aspect=ta)
        elif self.drag_mode == "br":
            self.bbox = clamp_bbox((x0, y0, nx, ny), lock, target_aspect=ta)

    def _on_cam_up(self, _event: tk.Event[Any]) -> None:
        self.drag_mode = None

    # --- Render loop ---

    def _current_params(self) -> dict[str, Any]:
        return {
            "bbox": self.bbox,
            "mirror": self.var_mirror.get(),
            "auto_level": self.var_autolevel.get(),
            "edge_boost": self.var_edge.get(),
            "contrast": self.var_contrast.get(),
            "brightness": self.var_brightness.get(),
            "gamma": self.var_gamma.get(),
            "invert": self.var_invert.get(),
            "dither": self.var_dither.get(),
            "levels_mode": self.var_levels.get(),
            "badges": self.var_badges.get(),
            "bezel_gap": self.var_bezel_gap.get(),
        }

    def _render_cam(self, rgb: np.ndarray, params: dict[str, Any]) -> None:
        view = rgb[:, ::-1, :] if params["mirror"] else rgb
        h, w = view.shape[:2]
        x0, y0, x1, y1 = self.bbox
        px0, py0, px1, py1 = int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)

        # Dim outside crop region
        dimmed = (view.astype(np.uint16) * 90 // 255).astype(np.uint8)
        dimmed[py0:py1, px0:px1, :] = view[py0:py1, px0:px1, :]
        img = Image.fromarray(dimmed, mode="RGB")

        draw = ImageDraw.Draw(img)
        badges = max(1, min(8, int(params.get("badges", 1))))
        if badges > 1:
            bezel_gap = bool(params.get("bezel_gap", True))
            gap = BEZEL_GAP_PX if bezel_gap else 0
            total_r = wall_total_rows(badges, bezel_gap)
            bh = max(1, py1 - py0)
            for i in range(badges):
                ry0 = py0 + int(round((i * (ROWS + gap)) / total_r * bh))
                ry1 = py0 + int(round((i * (ROWS + gap) + ROWS) / total_r * bh))
                draw.rectangle([px0, ry0, max(px0 + 1, px1 - 1), max(ry0 + 1, ry1 - 1)], outline="#ff8a65", width=1)
                tag = f"#{i + 1} USB" if i == 0 else f"#{i + 1} RF"
                draw.text((px0 + 4, ry0 + 2), tag, fill="#ffffff")

        draw.rectangle([px0, py0, max(px0 + 1, px1 - 1), max(py0 + 1, py1 - 1)], outline="#ff4b3a", width=2)
        hr = 5
        for cx, cy in ((px0, py0), (px1, py0), (px0, py1), (px1, py1)):
            draw.rectangle([cx - hr, cy - hr, cx + hr, cy + hr], fill="#ff4b3a", outline="#ffffff")
        hud = f"{px1 - px0}x{py1 - py0}  ({self.var_dither.get()})"
        draw.rectangle([px0, max(0, py0 - 16), px0 + 140, max(16, py0)], fill="#18181c")
        draw.text((px0 + 4, max(2, py0 - 14)), hud, fill="#e8e8ee")

        self._cam_photo = ImageTk.PhotoImage(img)
        self.cam_canvas.delete("all")
        self.cam_canvas.create_image(0, 0, anchor="nw", image=self._cam_photo)

    def _get_led_dot_mask(self, pitch: int) -> np.ndarray:
        mask = self._led_mask_cache.get(pitch)
        if mask is None:
            rad = max(1, (pitch - 2) // 2)
            c = pitch // 2
            yy, xx = np.ogrid[:pitch, :pitch]
            mask = ((xx - c) ** 2 + (yy - c) ** 2) <= (rad * rad)
            self._led_mask_cache[pitch] = mask
        return mask

    def _render_leds_image(self, grids: list[np.ndarray], bezel_gap: bool) -> Image.Image:
        badges = len(grids)
        gap = BEZEL_GAP_PX if (badges > 1 and bezel_gap) else 0
        total_r = wall_total_rows(badges, bezel_gap)
        pitch = max(4, min(14, 300 // max(1, total_r)))
        label_w = 54 if badges > 1 else 0
        img_w = LED_W
        img_h = max(LED_H if badges == 1 else 0, total_r * pitch + LED_PAD * 2)
        x_off = LED_PAD + label_w + max(0, (LED_W - LED_PAD * 2 - label_w - COLS * pitch) // 2)
        y_off = max(LED_PAD, (img_h - total_r * pitch) // 2)

        canvas = np.empty((img_h, img_w, 3), dtype=np.uint8)
        canvas[:, :, 0] = 0x10
        canvas[:, :, 1] = 0x06
        canvas[:, :, 2] = 0x06

        mask = self._get_led_dot_mask(pitch)
        block_w = COLS * pitch
        block_h = ROWS * pitch
        tile_mask = np.tile(mask, (ROWS, COLS))

        for i, grid in enumerate(grids):
            base_y = y_off + i * (ROWS + gap) * pitch
            colors = LED_RGB_LUT[grid]  # (11, 44, 3)
            expanded = colors.repeat(pitch, axis=0).repeat(pitch, axis=1)  # (11*pitch, 44*pitch, 3)
            roi = canvas[base_y : base_y + block_h, x_off : x_off + block_w]
            np.copyto(roi, expanded, where=tile_mask[:, :, None])

        img = Image.fromarray(canvas, mode="RGB")
        if badges > 1:
            draw = ImageDraw.Draw(img)
            for i in range(badges):
                base_y = y_off + i * (ROWS + gap) * pitch
                tag = f"#{i + 1} USB" if i == 0 else f"#{i + 1} RF"
                draw.text((6, base_y + max(0, (block_h - 10) // 2)), tag, fill="#ff8a65" if i == 0 else "#9b9ba8")
        return img

    def _render_leds(self, grids: list[np.ndarray], bezel_gap: bool) -> None:
        img = self._render_leds_image(grids, bezel_gap)
        self.led_canvas.config(width=img.width, height=img.height)
        self._led_photo = ImageTk.PhotoImage(img)
        self.led_canvas.delete("all")
        self.led_canvas.create_image(0, 0, anchor="nw", image=self._led_photo)

    def _tick(self) -> None:
        self.streamer.enabled = self.var_stream.get()
        self.streamer.target_fps = float(self.var_fps.get())
        self.var_status.set(self.streamer.status_text)
        self.var_fps_readout.set(f"TX: {self.streamer.measured_fps:4.1f} FPS  |  Target: {self.var_fps.get():2d} FPS")

        snap_res = self.streamer.pop_snapshot_result()
        if snap_res is not None:
            self.var_toast.set(snap_res)

        if isinstance(self.capture, VideoFileCapture):
            self.capture.loop = self.var_loop.get()
            self.capture.speed = float(self.var_speed.get())
            self.var_play_btn.set("Play" if self.capture.paused else "Pause")
            dur = self.capture.duration_s
            pos = self.capture.position_s
            self.var_time.set(f"{_fmt_time(pos)} / {_fmt_time(dur)}")
            if not self._seeking:
                self.seek_scale.set(min(dur, pos) if dur > 0.0 else 0.0)

        frame = self.capture.get_frame()
        if frame is not None:
            params = self._current_params()
            grids = process_wall_frames(frame, params)
            self._last_grids = grids
            self.streamer.submit_wall_frames(grids, is64=(params["levels_mode"] == "64"))
            self._render_cam(frame, params)
            self._render_leds(grids, params["bezel_gap"])
        elif self.capture.error:
            self.cam_canvas.delete("all")
            self.cam_canvas.create_text(
                CAM_W // 2,
                CAM_H // 2,
                text=f"Source error:\n{self.capture.error}",
                fill="#ff6b6b",
                font=("sans-serif", 11),
                justify="center",
            )

        interval_ms = max(16, int(round(1000.0 / min(45, max(5, self.var_fps.get())))))
        self.root.after(interval_ms, self._tick)

    def _on_close(self) -> None:
        self.streamer.stop()
        self.capture.stop()
        self.root.destroy()


def run_gui(
    camera: str = "/dev/video0",
    video: str | Path | None = None,
    port: str | None = None,
    dither: str = "bayer",
    gamma: float = 1.0,
    invert: bool = False,
    fps: float = 30.0,
    badges: int = 1,
) -> int:
    root = tk.Tk()
    WebcamApp(
        root,
        camera=camera,
        video=video,
        port=port,
        dither=dither,
        gamma=gamma,
        invert=invert,
        fps=fps,
        badges=badges,
        start_hardware=True,
    )
    root.mainloop()
    return 0


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Interactive webcam or video file streamer GUI for Badge Magic (G64F / G64W)."
    )
    p.add_argument("video_pos", nargs="?", type=Path, default=None, help="Optional video file path")
    p.add_argument("--video", type=Path, default=None, help="Arbitrary video file to play/stream")
    p.add_argument("--camera", default="/dev/video0", help="V4L2 webcam device path (default: /dev/video0)")
    p.add_argument("--badges", type=int, default=1, help="Number of stacked badges for wall mode (1..8, default: 1)")
    p.add_argument("--port", default=None, help="Serial port (default: auto-detect 0416:5020)")
    p.add_argument(
        "--dither",
        choices=("none", "bayer", "floyd", "atkinson"),
        default="bayer",
        help="Quantization dithering (default: bayer)",
    )
    p.add_argument("--gamma", type=float, default=1.0, help="Gamma correction (default: 1.0)")
    p.add_argument("--invert", action="store_true", help="Invert brightness")
    p.add_argument("--fps", type=float, default=30.0, help="Target transmit FPS (5..58, default: 30)")
    return p.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    video_path = args.video if args.video is not None else args.video_pos
    if video_path is not None and not video_path.is_file():
        print(f"Error: video file not found: {video_path}", file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(
        run_gui(
            camera=args.camera,
            video=video_path,
            port=args.port,
            dither=args.dither,
            gamma=args.gamma,
            invert=args.invert,
            fps=args.fps,
            badges=max(1, min(8, args.badges)),
        )
    )
