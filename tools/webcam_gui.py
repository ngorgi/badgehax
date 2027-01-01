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
import wall_mapper  # noqa: E402

PHY_NAME_TO_ID = {"1M": 0, "2M": 1, "S8": 2, "S2": 3}
DEFAULT_MULTI_TX_CHANNELS = (23, 10, 25, 38)
WALL_TX_MODES = ("auto", "G64W", "G16W", "G04W", "GH4W", "G01W")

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
    if levels_mode == "2":
        palette = np.array([0.0, 1.0], dtype=np.float32)
        level_map = np.array([0, 63], dtype=np.uint8)
        spread = 0.55
    elif levels_mode == "3":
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
        self.frame_count = 0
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
            "-fflags",
            "nobuffer",
            "-flags",
            "low_delay",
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
                    self.frame_count += 1
                while not self._stop.is_set():
                    raw = self._read_exact(proc.stdout, frame_bytes)
                    if raw is None:
                        break
                    arr = np.frombuffer(raw, dtype=np.uint8).reshape((self.height, self.width, 3)).copy()
                    with self._lock:
                        self._frame = arr
                        self.frame_count += 1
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
        self.frame_count = 0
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


SHADER_MODES: list[tuple[str, str]] = [
    ("ripple+sweep", "Ripple + Sweep"),
    ("ripple", "Radial Ripple"),
    ("sweep", "Diagonal Sweep"),
    ("interference", "Dual Interference"),
    ("plasma", "Plasma Waves"),
    ("spiral", "Hypnotic Spiral"),
    ("radar", "Radar Sweep"),
]
SHADER_KEYS = tuple(k for k, _ in SHADER_MODES)
SHADER_LABELS = {k: lbl for k, lbl in SHADER_MODES}
SHADER_BY_LABEL = {lbl: k for k, lbl in SHADER_MODES}


class ShaderCapture:
    """Procedural 2D shader / test pattern source for mapped or stacked badge walls."""

    def __init__(self, mode: str = "ripple+sweep", width: int = CAM_W, height: int = CAM_H):
        self.width = int(width)
        self.height = int(height)
        self.mode = mode if mode in SHADER_KEYS else "ripple+sweep"
        self.speed = 1.0
        self.paused = False
        self.error: str | None = None
        self.frame_count = 0
        self._t = 0.0
        self._last_ts = time.monotonic()

        yy, xx = np.mgrid[0 : self.height, 0 : self.width].astype(np.float32)
        self._nx = xx / float(max(1, self.width))
        self._ny = yy / float(max(1, self.height))
        aspect = float(self.width) / float(max(1, self.height))
        self._dx = (self._nx - 0.5) * aspect
        self._dy = self._ny - 0.5
        self._r = np.hypot(self._dx, self._dy)
        self._ang = np.arctan2(self._dy, self._dx)

    def start(self) -> None:
        self._last_ts = time.monotonic()

    def stop(self) -> None:
        pass

    def toggle_paused(self) -> bool:
        self._last_ts = time.monotonic()
        self.paused = not self.paused
        return self.paused

    def get_frame(self) -> np.ndarray:
        now = time.monotonic()
        dt = max(0.0, min(0.25, now - self._last_ts))
        self._last_ts = now
        if not self.paused:
            self._t += dt * self.speed
        t = self._t

        mode = self.mode
        if mode == "ripple+sweep":
            mode = "sweep" if int(t // 4.0) % 2 == 0 else "ripple"

        if mode == "sweep":
            pos = (t * 0.45) % 1.0
            d = (self._nx * 0.75 + self._ny * 0.65) - (0.15 + pos * 1.10)
            img = np.exp(-(d * d) / (2.0 * 0.04 * 0.04))
        elif mode == "ripple":
            wave = 0.5 + 0.5 * np.sin(self._r * 26.0 - t * 8.0)
            img = wave * wave
        elif mode == "interference":
            c1x, c1y = 0.25 * np.cos(t * 0.9), 0.18 * np.sin(t * 1.1)
            c2x, c2y = -0.25 * np.cos(t * 0.7), -0.18 * np.sin(t * 1.3)
            r1 = np.hypot(self._dx - c1x, self._dy - c1y)
            r2 = np.hypot(self._dx - c2x, self._dy - c2y)
            w = 0.5 * (np.sin(r1 * 28.0 - t * 7.5) + np.sin(r2 * 28.0 - t * 7.5))
            img = np.clip(0.5 + 0.5 * w, 0.0, 1.0)
            img = img * img
        elif mode == "plasma":
            p = (
                np.sin(self._dx * 7.0 + t * 2.5)
                + np.sin(self._dy * 8.0 - t * 2.0)
                + np.sin((self._dx + self._dy) * 5.0 + t * 1.7)
                + np.sin(self._r * 10.0 - t * 3.2)
            )
            img = (p + 4.0) * 0.125
        elif mode == "spiral":
            w = 0.5 + 0.5 * np.sin(self._r * 22.0 - self._ang * 2.0 - t * 6.0)
            img = w * w
        elif mode == "radar":
            delta = (self._ang - t * 2.2) % (2.0 * np.pi)
            beam = np.exp(-delta * 1.8)
            rings = 0.28 * (0.5 + 0.5 * np.cos(self._r * 28.0)) ** 6
            img = np.clip(beam + rings, 0.0, 1.0)
        else:
            img = np.zeros_like(self._r)

        u8 = np.clip(np.round(img * 255.0), 0, 255).astype(np.uint8)
        self.frame_count += 1
        return np.repeat(u8[..., None], 3, axis=2)


def _fmt_time(seconds: float) -> str:
    sec = max(0, int(seconds))
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


class BadgeStreamer:
    """Background USB CDC sender supporting 1..N TX badges, Dedicated TX, and packed wall modes."""

    def __init__(
        self,
        port: str | None = None,
        ports: list[str] | None = None,
        tx_mode: str = "auto",
        dedicated_tx: bool = False,
        rf_phy: str = "S2",
        rf_channel: int = 23,
    ):
        self.requested_ports: list[str] = list(ports) if ports else ([port] if port else [])
        self.active_ports: list[str] = []
        self.active_port: str | None = None
        self.connected = False
        self.enabled = True
        self.target_fps = 30.0
        self.measured_fps = 0.0
        self.tx_mode = tx_mode if tx_mode in WALL_TX_MODES else "auto"
        self.dedicated_tx = bool(dedicated_tx)
        self.rf_phy = rf_phy if rf_phy in PHY_NAME_TO_ID else "S2"
        self.rf_channel = max(0, min(39, int(rf_channel)))
        self.status_text = "Connecting..."
        self._latest_slot_frames: dict[int, list[int]] | None = None
        self._latest_is64: bool = True
        self._latest_is_wall: bool = False
        self._wall_seq = 0
        self._cfg_dirty = True
        self._lock = threading.Lock()
        self._ser_lock = threading.Lock()
        self._stop = threading.Event()
        self._reconnect = threading.Event()
        self._snapshot_req: list[int] | None = None
        self._snapshot_result: str | None = None
        self._sers: list[Any] = []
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

    def configure_radio(
        self, tx_mode: str, dedicated_tx: bool, rf_phy: str, rf_channel: int
    ) -> None:
        changed = (
            bool(dedicated_tx) != self.dedicated_tx
            or rf_phy != self.rf_phy
            or int(rf_channel) != self.rf_channel
        )
        self.tx_mode = tx_mode if tx_mode in WALL_TX_MODES else "auto"
        self.dedicated_tx = bool(dedicated_tx)
        self.rf_phy = rf_phy if rf_phy in PHY_NAME_TO_ID else "S2"
        self.rf_channel = max(0, min(39, int(rf_channel)))
        if changed:
            self._cfg_dirty = True

    def submit_mapped_frames(
        self, slot_grids: dict[int, np.ndarray], is64: bool = True, force_wall: bool = True
    ) -> None:
        frames = {int(s): [int(v) for v in g.reshape(-1)] for s, g in slot_grids.items()}
        with self._lock:
            self._latest_slot_frames = frames
            self._latest_is64 = bool(is64)
            self._latest_is_wall = bool(force_wall or len(frames) > 1 or self.dedicated_tx)

    def submit_wall_frames(self, grids: list[np.ndarray], is64: bool = True) -> None:
        slot_map = {i: g for i, g in enumerate(grids)}
        self.submit_mapped_frames(slot_map, is64=is64, force_wall=(len(grids) > 1))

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
            for ser in self._sers:
                try:
                    ser.close()
                except Exception:
                    pass
            self._sers = []
            self.active_ports = []
            self.active_port = None
            self.connected = False

    def _open_serial(self) -> bool:
        import serial

        if self.requested_ports:
            ports = list(self.requested_ports)
        else:
            p = send_gif.find_serial_port()
            ports = [p] if p else []

        if not ports:
            self.active_port = None
            self.active_ports = []
            self.status_text = "No badge found (/dev/ttyACM*)"
            return False

        opened: list[Any] = []
        opened_names: list[str] = []
        try:
            for port in ports:
                ser = serial.Serial(
                    port=port,
                    baudrate=115200,
                    timeout=0.3,
                    write_timeout=1.0,
                    dsrdtr=False,
                    rtscts=False,
                )
                opened.append(ser)
                opened_names.append(port)
        except Exception as exc:
            for ser in opened:
                try:
                    ser.close()
                except Exception:
                    pass
            self.active_port = ports[0]
            self.status_text = f"Open failed: {exc}"
            return False

        with self._ser_lock:
            self._sers = opened
            self.active_ports = opened_names
            self.active_port = ",".join(opened_names)
            self.connected = True
            self._cfg_dirty = True
            self.status_text = f"Connected: {self.active_port}"
        return True

    def _wait_ack_locked(self, ser: Any, expect: bytes, timeout_s: float) -> bool:
        deadline = time.monotonic() + timeout_s
        buf = b""
        while time.monotonic() < deadline:
            chunk = ser.read(128)
            if chunk:
                buf += chunk
                if expect in buf:
                    return True
            else:
                time.sleep(0.005)
        return expect in buf

    def _apply_radio_cfg_locked(self) -> None:
        if not self._sers:
            return
        phy_id = PHY_NAME_TO_ID.get(self.rf_phy, 3)
        slot_cmd = 0xFD if self.dedicated_tx else 0xFE
        for idx, ser in enumerate(self._sers):
            ch = (
                self.rf_channel
                if len(self._sers) == 1
                else DEFAULT_MULTI_TX_CHANNELS[idx % len(DEFAULT_MULTI_TX_CHANNELS)]
            )
            pkt = send_gif.pack_wall_ctrl(slot_cmd, phy_id, ch, gap_ticks=2)
            ser.reset_input_buffer()
            ser.write(pkt)
            ser.flush()
            self._wait_ack_locked(ser, b"GWAL OK", 0.25)
        self._cfg_dirty = False

    def pause_and_wait(self) -> None:
        """Pause background streaming and wait for any in-flight USB frame to complete."""
        self.enabled = False
        with self._ser_lock:
            pass
        time.sleep(0.08)

    def send_wall_cmd_checked(
        self, seq: int, cmd: int, arg: int = 0, repeat: int = 5
    ) -> tuple[bool, str]:
        """Broadcast GWC! over all TX ports and wait for GWC OK acks."""
        if not self.connected and not self._open_serial():
            return (False, self.status_text)
        pkt = send_gif.pack_wall_cmd(seq, cmd, arg, repeat=repeat)
        try:
            with self._ser_lock:
                if self._cfg_dirty:
                    self._apply_radio_cfg_locked()
                acks: list[str] = []
                for ser in self._sers:
                    ser.reset_input_buffer()
                    ser.write(pkt)
                    ser.flush()
                    ok = self._wait_ack_locked(ser, b"GWC OK", 0.30)
                    if not ok:
                        return (False, f"No 'GWC OK' ack on {ser.port}")
                    acks.append(str(ser.port))
            return (True, f"GWC OK ({','.join(acks)})")
        except Exception as exc:
            self._close_serial()
            return (False, str(exc))

    def send_wall_cmd(self, seq: int, cmd: int, arg: int = 0, repeat: int = 5) -> bool:
        """Broadcast a GWC! fiducial/control command over all connected TX ports."""
        ok, _msg = self.send_wall_cmd_checked(seq, cmd, arg, repeat=repeat)
        return ok

    def run_aloha_auto_assign(
        self,
        target_rf_count: int = 0,
        timeout_s: float = 4.0,
        quiet_s: float = 1.4,
        progress_cb=None,
    ) -> dict[str, int]:
        """Run ALOHA slot auto-negotiation over connected TX serial port(s)."""
        self.pause_and_wait()
        if not self.connected and not self._open_serial():
            raise RuntimeError(self.status_text)
        start_slot = 0 if self.dedicated_tx else 1
        try:
            with self._ser_lock:
                if self._cfg_dirty:
                    self._apply_radio_cfg_locked()
                return wall_mapper.run_aloha_auto_assign_serial(
                    self._sers,
                    start_slot=start_slot,
                    target_rf_count=target_rf_count,
                    timeout_s=timeout_s,
                    quiet_s=quiet_s,
                    progress_cb=progress_cb,
                )
        except Exception:
            self._close_serial()
            raise

    def _send_snapshot(self, levels: list[int]) -> None:
        if not self.connected and not self._open_serial():
            with self._lock:
                self._snapshot_result = "Snapshot failed: badge not connected"
            return
        payload = send_gif.build_g64a([(levels, 100)], 100)
        try:
            with self._ser_lock:
                assert self._sers
                ser = self._sers[0]
                ser.reset_input_buffer()
                sent = 0
                while sent < len(payload):
                    ser.write(payload[sent : sent + 64])
                    ser.flush()
                    sent += 64
                deadline = time.monotonic() + 2.5
                ack = "sent"
                while time.monotonic() < deadline:
                    line = ser.readline()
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

    def _resolve_tx_mode(self, is64: bool) -> str:
        if self.tx_mode in ("G64W", "G16W", "G04W", "GH4W", "G01W"):
            return self.tx_mode
        return "G64W" if is64 else "G16W"

    def _pace_for(self, mode: str) -> float:
        base = {
            "G64W": 0.011,
            "G16W": 0.007,
            "G04W": 0.007,
            "GH4W": 0.007,
            "G01W": 0.007,
        }.get(mode, 0.008)
        scale = {"2M": 0.65, "1M": 0.85, "S2": 1.0, "S8": 2.2}.get(self.rf_phy, 1.0)
        return max(0.003, base * scale)

    def _write_usb_pkt(self, ser: Any, pkt: bytes) -> None:
        for off in range(0, len(pkt), 64):
            ser.write(pkt[off : off + 64])
        ser.flush()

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
                frames = self._latest_slot_frames
                is64 = self._latest_is64
                is_wall = self._latest_is_wall
            if not frames:
                time.sleep(0.02)
                continue

            try:
                with self._ser_lock:
                    assert self._sers
                    if not is_wall and len(frames) == 1 and 0 in frames and not self.dedicated_tx:
                        if is64:
                            pkt = send_gif.pack_live_frame_64(frames[0])
                        else:
                            lv16 = [(v * 15 + 31) // 63 for v in frames[0]]
                            pkt = send_gif.pack_live_frame(lv16)
                        self._write_usb_pkt(self._sers[0], pkt)
                        tag = "G64F" if is64 else "G16F"
                        self.status_text = f"Stream ({tag}): {self.active_port}"
                    else:
                        if self._cfg_dirty:
                            self._apply_radio_cfg_locked()
                        seq = self._wall_seq
                        self._wall_seq = (self._wall_seq + 1) & 0xFF
                        mode = self._resolve_tx_mode(is64)
                        pace_s = self._pace_for(mode)

                        ordered_slots = sorted(frames.keys(), reverse=True)
                        # Put slot 0 last in Hybrid TX so local LED update aligns with RF arrival
                        if not self.dedicated_tx and 0 in ordered_slots:
                            ordered_slots.remove(0)
                            ordered_slots.append(0)

                        n_tx = len(self._sers)
                        if mode in ("G04W", "GH4W"):
                            group_sz = 2
                        elif mode == "G01W":
                            group_sz = 4
                        else:
                            group_sz = 1

                        # Build packets once and round-robin across 1..N TX dongles
                        pkts: list[tuple[int, bytes]] = []
                        if group_sz == 1:
                            for idx_s, s in enumerate(ordered_slots):
                                if mode == "G64W":
                                    pkt = send_gif.pack_wall_frame_64(s, seq, frames[s], commit=(s == 0))
                                else:
                                    lv16 = [(v * 15 + 31) // 63 for v in frames[s]]
                                    pkt = send_gif.pack_wall_frame_16(s, seq, lv16, commit=(s == 0))
                                tx_idx = 0 if (not self.dedicated_tx and s == 0) else (idx_s % n_tx)
                                pkts.append((tx_idx, pkt))
                        else:
                            rf_only = [s for s in ordered_slots if self.dedicated_tx or s != 0]
                            for g_idx in range(0, len(rf_only), group_sz):
                                chunk = rf_only[g_idx : g_idx + group_sz]
                                tx_idx = (g_idx // group_sz) % n_tx
                                if mode == "G04W":
                                    s0 = chunk[0]
                                    s1 = chunk[1] if len(chunk) > 1 else 0xFF
                                    l0 = [(v * 3 + 31) // 63 for v in frames[s0]]
                                    l1 = [(v * 3 + 31) // 63 for v in frames[s1]] if s1 != 0xFF else [0] * (ROWS * COLS)
                                    pkts.append((tx_idx, send_gif.pack_wall_frame_4(seq, s0, l0, s1, l1)))
                                elif mode == "GH4W":
                                    s0 = chunk[0]
                                    s1 = chunk[1] if len(chunk) > 1 else 0xFF
                                    l0 = [(v * 15 + 31) // 63 for v in frames[s0]]
                                    l1 = [(v * 15 + 31) // 63 for v in frames[s1]] if s1 != 0xFF else [0] * (ROWS * COLS)
                                    pkts.append((tx_idx, send_gif.pack_wall_frame_h4(seq, s0, l0, s1, l1)))
                                else:
                                    group = [(s, [1 if v >= 32 else 0 for v in frames[s]]) for s in chunk]
                                    pkts.append((tx_idx, send_gif.pack_wall_frame_1(seq, group)))
                            if not self.dedicated_tx and 0 in frames:
                                lv16 = [(v * 15 + 31) // 63 for v in frames[0]]
                                pkts.append((0, send_gif.pack_wall_frame_16(0, seq, lv16, commit=True)))

                        # Interleave pacing per TX port
                        last_tx_t = [0.0] * n_tx
                        for tx_idx, pkt in pkts:
                            wait = (last_tx_t[tx_idx] + pace_s) - time.monotonic()
                            if wait > 0:
                                time.sleep(wait)
                            self._write_usb_pkt(self._sers[tx_idx], pkt)
                            last_tx_t[tx_idx] = time.monotonic()

                        dtag = "DTX" if self.dedicated_tx else "HTX"
                        self.status_text = (
                            f"Wall ×{len(frames)} {mode}/{self.rf_phy}/ch{self.rf_channel} {dtag} ({n_tx}TX)"
                        )
                sent_count += 1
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


class CalibrationDialog(tk.Toplevel):
    """Live-preview fiducial calibration window with camera picker, exposure control, and diagnostics."""

    def __init__(
        self,
        parent: "WebcamApp",
        on_apply: Any,
    ):
        super().__init__(parent.root)
        self.app = parent
        self.on_apply = on_apply
        self.title("RF Video Wall — Fiducial Calibration")
        self.configure(bg="#18181c")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._was_enabled = bool(self.app.streamer.enabled)
        self._closed = False
        self._running = False
        self._temp_cam: WebcamCapture | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._result_img: Image.Image | None = None
        self._last_report: wall_mapper.CalibrationReport | None = None
        self._assigned_slots: list[int] | None = None
        self._test_seq = 100
        self._active_dev = self.app.camera

        cams = wall_mapper.list_cameras()
        if not cams:
            cams = [(self._active_dev, self._active_dev)]
        self._cam_map = {lbl: dev for dev, lbl in cams}
        init_lbl = next((lbl for dev, lbl in cams if dev == self._active_dev), cams[0][1])
        self._active_dev = self._cam_map[init_lbl]

        self.var_cam = tk.StringVar(value=init_lbl)
        self.var_exp = tk.IntVar(value=50)
        self.var_lock_exp = tk.BooleanVar(value=True)
        self.var_dwell = tk.IntVar(value=1200)
        self.var_status = tk.StringVar(value="Aim camera at all badges, test All ON / TL Marker, then Run Calibration.")

        self._build_ui()
        self.app.streamer.pause_and_wait()
        self._start_cam(self._active_dev)
        self._log(f"Opened calibration dialog (camera: {self._active_dev})")
        self._tick()

    def _build_ui(self) -> None:
        bg = "#18181c"
        panel = "#222228"
        fg = "#e8e8ee"
        muted = "#9b9ba8"
        accent = "#ff4b3a"

        wrap = tk.Frame(self, bg=bg, padx=10, pady=10)
        wrap.pack(fill="both", expand=True)

        # Top camera & exposure bar
        top = tk.Frame(wrap, bg=panel, padx=8, pady=6)
        top.pack(fill="x", pady=(0, 6))
        tk.Label(top, text="Camera:", bg=panel, fg=fg, font=("sans-serif", 9)).pack(side="left")
        self._cam_menu = tk.OptionMenu(top, self.var_cam, *self._cam_map.keys(), command=self._on_cam_pick)
        self._cam_menu.config(bg="#32323b", fg=fg, highlightthickness=0, relief="flat", width=30)
        self._cam_menu.pack(side="left", padx=(4, 4))
        tk.Button(
            top, text="Refresh", command=self._on_refresh_cams,
            bg="#32323b", fg=fg, relief="flat", font=("sans-serif", 8), padx=6, pady=2,
        ).pack(side="left", padx=(0, 10))
        tk.Checkbutton(
            top, text="Lock Exp", variable=self.var_lock_exp, command=self._apply_exp,
            bg=panel, fg=fg, selectcolor="#18181c", activebackground=panel, highlightthickness=0,
        ).pack(side="left")
        tk.Scale(
            top, variable=self.var_exp, from_=5, to=300, resolution=1, orient="horizontal",
            command=lambda _v: self._apply_exp(), bg=panel, fg=fg, troughcolor="#121216",
            activebackground=accent, highlightthickness=0, bd=0, length=120, showvalue=True,
        ).pack(side="left", padx=(4, 0))
        tk.Label(top, text="Dwell(ms):", bg=panel, fg=fg, font=("sans-serif", 8)).pack(side="left", padx=(8, 2))
        tk.Spinbox(
            top, from_=200, to=3000, increment=50, width=5, textvariable=self.var_dwell,
            bg="#18181c", fg=fg, buttonbackground="#32323b", relief="flat",
        ).pack(side="left")

        # Live camera canvas
        self.canvas = tk.Canvas(
            wrap, width=CAM_W, height=CAM_H, bg="#0d0d10", highlightthickness=1, highlightbackground="#383842"
        )
        self.canvas.pack()

        # Status + action buttons
        tk.Label(wrap, textvariable=self.var_status, bg=bg, fg="#7ee787", font=("sans-serif", 9), anchor="w").pack(
            fill="x", pady=(6, 4)
        )
        btns = tk.Frame(wrap, bg=bg)
        btns.pack(fill="x", pady=(0, 6))
        for text, cmd in (
            ("All ON", lambda: self._send_test(1, 0, "All ON")),
            ("TL Marker", lambda: self._send_test(2, 0, "TL Marker")),
            ("Dark", lambda: self._send_test(3, 7, "Dark")),
            ("Live View", self._on_live_view),
        ):
            tk.Button(
                btns, text=text, command=cmd, bg="#32323b", fg=fg, relief="flat",
                font=("sans-serif", 9), padx=8, pady=4,
            ).pack(side="left", padx=(0, 4))
        self.btn_assign = tk.Button(
            btns, text="Auto-Assign", command=lambda: self._on_auto_assign(False), bg="#1f6feb", fg="#ffffff",
            relief="flat", font=("sans-serif", 9, "bold"), padx=10, pady=4,
        )
        self.btn_assign.pack(side="left", padx=(8, 4))
        self.btn_assign_cal = tk.Button(
            btns, text="Assign + Cal", command=lambda: self._on_auto_assign(True), bg="#8957e5", fg="#ffffff",
            relief="flat", font=("sans-serif", 9, "bold"), padx=10, pady=4,
        )
        self.btn_assign_cal.pack(side="left", padx=(0, 4))
        self.btn_run = tk.Button(
            btns, text="Run Calibration", command=self._on_run, bg=accent, fg="#ffffff",
            relief="flat", font=("sans-serif", 9, "bold"), padx=12, pady=4,
        )
        self.btn_run.pack(side="left", padx=(4, 4))
        self.btn_apply = tk.Button(
            btns, text="Apply Layout", command=self._on_apply, bg="#2ea043", fg="#ffffff",
            relief="flat", font=("sans-serif", 9, "bold"), padx=10, pady=4, state="disabled",
        )
        self.btn_apply.pack(side="left", padx=(0, 4))
        tk.Button(
            btns, text="Close", command=self._on_close, bg="#32323b", fg=fg,
            relief="flat", font=("sans-serif", 9), padx=10, pady=4,
        ).pack(side="right")

        # Diagnostic log box
        log_frame = tk.Frame(wrap, bg=panel, padx=4, pady=4)
        log_frame.pack(fill="both", expand=True)
        tk.Label(log_frame, text="Diagnostics", bg=panel, fg=muted, font=("sans-serif", 8), anchor="w").pack(fill="x")
        self.log_text = tk.Text(
            log_frame, height=9, bg="#101014", fg="#d8d8e4", font=("monospace", 8),
            relief="flat", wrap="word", state="disabled",
        )
        sb = tk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)

    def _log(self, msg: str) -> None:
        if self._closed:
            return
        ts = time.strftime("%H:%M:%S")
        self.log_text.config(state="normal")
        self.log_text.insert("end", f"[{ts}] {msg}\n")
        self.log_text.see("end")
        self.log_text.config(state="disabled")

    def _log_async(self, msg: str) -> None:
        if not self._closed:
            self.after(0, lambda m=msg: self._log(m))

    def _apply_exp(self) -> None:
        if self.var_lock_exp.get():
            wall_mapper.set_v4l2_exposure(self._active_dev, int(self.var_exp.get()))
        else:
            wall_mapper.restore_v4l2_auto_exposure(self._active_dev)

    def _get_active_capture(self) -> WebcamCapture | None:
        if self._temp_cam is not None:
            return self._temp_cam
        if isinstance(self.app.capture, WebcamCapture) and self.app.capture.device == self._active_dev:
            return self.app.capture
        return None

    def _stop_temp_cam(self) -> None:
        if self._temp_cam is not None:
            self._temp_cam.stop()
            self._temp_cam = None

    def _start_cam(self, dev: str) -> None:
        self._stop_temp_cam()
        self._active_dev = dev
        self.app.camera = dev
        if isinstance(self.app.capture, WebcamCapture) and self.app.capture.device == dev:
            self._apply_exp()
            return
        cam = WebcamCapture(device=dev)
        cam.start()
        self._temp_cam = cam
        self._apply_exp()

    def _on_cam_pick(self, label: str) -> None:
        dev = self._cam_map.get(label)
        if not dev:
            return
        self._result_img = None
        self._log(f"Switching camera to {label}")
        self._start_cam(dev)

    def _on_refresh_cams(self) -> None:
        cams = wall_mapper.list_cameras()
        if not cams:
            self._log("No V4L2 cameras found!")
            return
        self._cam_map = {lbl: dev for dev, lbl in cams}
        menu = self._cam_menu["menu"]
        menu.delete(0, "end")
        for lbl in self._cam_map:
            menu.add_command(label=lbl, command=lambda v=lbl: (self.var_cam.set(v), self._on_cam_pick(v)))
        self._log(f"Found {len(cams)} camera(s): " + ", ".join(dev for dev, _ in cams))

    def _on_live_view(self) -> None:
        self._result_img = None
        self.var_status.set("Live preview active.")

    def _send_test(self, cmd: int, arg: int, label: str) -> None:
        self._test_seq = (self._test_seq + 1) & 0xFF
        seq = self._test_seq

        def worker() -> None:
            ok, msg = self.app.streamer.send_wall_cmd_checked(seq, cmd, arg, repeat=5)
            self._log_async(f"Test {label}: {'OK' if ok else 'FAIL'} — {msg}")
            if not self._closed:
                self.after(0, lambda: self.var_status.set(f"{label}: {msg}"))

        threading.Thread(target=worker, daemon=True).start()

    def _on_auto_assign(self, chain_calibrate: bool = False) -> None:
        if self._running:
            return
        self._running = True
        self.btn_assign.config(state="disabled")
        self.btn_assign_cal.config(state="disabled")
        self.btn_run.config(state="disabled")
        self.btn_apply.config(state="disabled")
        total = int(self.app.var_badges.get())
        ded = bool(self.app.var_dedicated_tx.get())
        target = max(0, total - (0 if ded else 1))
        self.var_status.set(f"Auto-assigning RF slots (target={target or 'auto'})...")
        self._log(f"--- Starting ALOHA auto-assign (total={total}, dedicated_tx={ded}, target_rf={target}) ---")

        def worker() -> None:
            try:
                assigned = self.app.streamer.run_aloha_auto_assign(
                    target_rf_count=target,
                    progress_cb=self._log_async,
                )
                summary = ", ".join(
                    f"#{slot + 1}={mac[-4:]}" for mac, slot in sorted(assigned.items(), key=lambda kv: kv[1])
                )

                def finish() -> None:
                    self._running = False
                    self.btn_assign.config(state="normal")
                    self.btn_assign_cal.config(state="normal")
                    self.btn_run.config(state="normal")
                    if assigned:
                        self._assigned_slots = sorted(
                            set(([] if ded else [0]) + list(assigned.values()))
                        )
                        self.var_status.set(f"Assigned {len(assigned)} badge(s): {summary}")
                        if chain_calibrate:
                            self._on_run()
                    else:
                        self.var_status.set("Auto-assign found 0 RF badges.")

                if not self._closed:
                    self.after(0, finish)
            except Exception as exc:
                self._log_async(f"ERROR: {exc}")

                def fail(e: Exception = exc) -> None:
                    self._running = False
                    self.btn_assign.config(state="normal")
                    self.btn_assign_cal.config(state="normal")
                    self.btn_run.config(state="normal")
                    self.var_status.set(f"Auto-assign failed: {e}")

                if not self._closed:
                    self.after(0, fail)

        threading.Thread(target=worker, daemon=True).start()

    def _on_run(self) -> None:
        if self._running:
            return
        cap = self._get_active_capture()
        if cap is None:
            self._log("ERROR: No active camera capture.")
            return
        self._running = True
        self._result_img = None
        self.btn_assign.config(state="disabled")
        self.btn_assign_cal.config(state="disabled")
        self.btn_run.config(state="disabled")
        self.btn_apply.config(state="disabled")
        slots = (
            list(self._assigned_slots)
            if self._assigned_slots
            else list(range(max(1, int(self.app.var_badges.get()))))
        )
        self.var_status.set(f"Running sequential calibration for {len(slots)} badge(s)...")
        self._log(
            f"--- Starting sequential calibration for slots: {', '.join(f'#{s + 1}' for s in slots)} ---"
        )
        self._apply_exp()

        def worker() -> None:
            try:
                # Wait for genuinely fresh frames from camera before starting
                start_fc = cap.frame_count
                deadline = time.monotonic() + 2.5
                while cap.frame_count < start_fc + 2 and time.monotonic() < deadline and not self._closed:
                    time.sleep(0.03)
                if cap.frame_count == start_fc:
                    err = cap.error or f"No frames received from {self._active_dev}"
                    raise RuntimeError(f"Camera error: {err}")

                def on_step(step_name: str, frame: np.ndarray) -> None:
                    im = Image.fromarray(frame, mode="RGB")
                    draw = ImageDraw.Draw(im)
                    draw.rectangle([0, 0, 220, 20], fill="#18181c")
                    draw.text((6, 4), f"Captured: {step_name}", fill="#7ee787")
                    if not self._closed:
                        self.after(0, lambda image=im: self._show_image(image))

                report = wall_mapper.run_sequential_calibration(
                    get_frame_fn=cap.get_frame,
                    send_cmd_fn=lambda seq, cmd, arg: self.app.streamer.send_wall_cmd_checked(
                        seq, cmd, arg, repeat=5
                    ),
                    slots=slots,
                    settle_s=max(0.2, int(self.var_dwell.get()) / 1000.0),
                    progress_cb=self._log_async,
                    step_cb=on_step,
                    return_report=True,
                    get_frame_count_fn=lambda: cap.frame_count,
                )
                assert isinstance(report, wall_mapper.CalibrationReport)
                ann = (
                    wall_mapper.draw_calibration_result(report.preview_rgb, report)
                    if report.preview_rgb is not None
                    else None
                )

                def finish() -> None:
                    self._last_report = report
                    self._result_img = ann
                    if ann is not None:
                        self._show_image(ann)
                    n_ok = len(report.layout.badges)
                    n_rej = len(report.rejected)
                    if n_ok > 0:
                        self.btn_apply.config(state="normal")
                        self.var_status.set(
                            f"Detected {n_ok} badge(s) ({n_rej} rejected) — inspect overlay then click Apply Layout."
                        )
                    else:
                        self.var_status.set(
                            f"0 badges detected ({n_rej} rejected) — check Diagnostics log below!"
                        )
                    self._running = False
                    self.btn_assign.config(state="normal")
                    self.btn_assign_cal.config(state="normal")
                    self.btn_run.config(state="normal")

                if not self._closed:
                    self.after(0, finish)
            except Exception as exc:
                self._log_async(f"ERROR: {exc}")

                def fail(e: Exception = exc) -> None:
                    self.var_status.set(f"Calibration failed: {e}")
                    self._running = False
                    self.btn_assign.config(state="normal")
                    self.btn_assign_cal.config(state="normal")
                    self.btn_run.config(state="normal")

                if not self._closed:
                    self.after(0, fail)

        threading.Thread(target=worker, daemon=True).start()

    def _on_apply(self) -> None:
        if self._last_report is None or not self._last_report.layout.badges:
            return
        self.on_apply(self._last_report.layout)
        self._on_close()

    def _show_image(self, img: Image.Image) -> None:
        self._photo = ImageTk.PhotoImage(img)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self._photo)

    def _tick(self) -> None:
        if self._closed:
            return
        if not self._running and self._result_img is None:
            cap = self._get_active_capture()
            if cap is not None:
                frame = cap.get_frame()
                if frame is not None:
                    self._show_image(Image.fromarray(frame, mode="RGB"))
                elif cap.error:
                    self.canvas.delete("all")
                    self.canvas.create_text(
                        CAM_W // 2, CAM_H // 2, text=f"Camera error:\n{cap.error}",
                        fill="#ff6b6b", font=("sans-serif", 11), justify="center",
                    )
        self.after(66, self._tick)

    def _on_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stop_temp_cam()
        wall_mapper.restore_v4l2_auto_exposure(self._active_dev)
        try:
            self.app.streamer.send_wall_cmd(0, 0, 0, repeat=3)
        except Exception:
            pass
        self.app._calibrating = False
        self.app._calib_dlg = None
        self.app.streamer.enabled = self._was_enabled
        self.destroy()


class WebcamApp:
    """Dark-themed tkinter GUI for live webcam & video-to-badge streaming."""

    def __init__(
        self,
        root: tk.Tk,
        camera: str = "auto",
        video: str | Path | None = None,
        shader: str | None = None,
        port: str | None = None,
        ports: list[str] | None = None,
        tx_mode: str = "auto",
        dedicated_tx: bool = False,
        rf_phy: str = "S2",
        rf_channel: int = 23,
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

        self.camera = (
            wall_mapper.find_preferred_camera()
            if camera in ("", "auto", None)
            else str(camera)
        )
        self.video_path: Path | None = Path(video) if video is not None else None
        self.shader_mode: str | None = shader if shader in SHADER_KEYS else None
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
        self.var_tx_mode = tk.StringVar(value=tx_mode if tx_mode in WALL_TX_MODES else "auto")
        self.var_rf_phy = tk.StringVar(value=rf_phy if rf_phy in PHY_NAME_TO_ID else "S2")
        self.var_rf_ch = tk.IntVar(value=max(0, min(39, int(rf_channel))))
        self.var_dedicated_tx = tk.BooleanVar(value=bool(dedicated_tx))
        self.var_use_layout = tk.BooleanVar(value=False)
        self._layout: wall_mapper.WallLayout | None = None
        self._layout_lut: dict[int, tuple[np.ndarray, np.ndarray]] = {}
        self._layout_lut_key: Any = None
        self._calibrating = False
        self._calib_dlg: CalibrationDialog | None = None
        self._last_slot_ids: list[int] | None = None
        init_toast = ""
        layout_path = Path("wall_layout.json")
        if layout_path.is_file():
            try:
                loaded = wall_mapper.WallLayout.load(layout_path)
                if loaded.badges:
                    self._layout = loaded
                    init_toast = f"Loaded wall_layout.json ({len(loaded.badges)} badge(s))"
            except Exception:
                pass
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
        self.var_mirror = tk.BooleanVar(value=self.video_path is None and self.shader_mode is None)
        self.var_autolevel = tk.BooleanVar(value=False)
        self.var_invert = tk.BooleanVar(value=invert)
        self.var_status = tk.StringVar(value="Initializing...")
        self.var_fps_readout = tk.StringVar(value="0.0 FPS")
        self.var_toast = tk.StringVar(value=init_toast)
        self.var_source_label = tk.StringVar(value="")
        self.var_shader_sel = tk.StringVar(value=SHADER_LABELS[self.shader_mode or "ripple+sweep"])
        self.var_loop = tk.BooleanVar(value=True)
        self.var_speed = tk.DoubleVar(value=1.0)
        self.var_speed_label = tk.StringVar(value="1.00×")
        self.var_time = tk.StringVar(value="00:00 / 00:00")
        self.var_play_btn = tk.StringVar(value="Pause")

        self.capture: WebcamCapture | VideoFileCapture | ShaderCapture = self._make_capture(
            self.video_path, self.shader_mode
        )
        self.streamer = BadgeStreamer(
            port=port,
            ports=ports,
            tx_mode=self.var_tx_mode.get(),
            dedicated_tx=self.var_dedicated_tx.get(),
            rf_phy=self.var_rf_phy.get(),
            rf_channel=self.var_rf_ch.get(),
        )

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
        if self.var_use_layout.get() and self._layout is not None and self._layout.badges:
            all_pts = np.array([c for b in self._layout.badges for c in b.corners], dtype=np.float32)
            span_x = max(1.0, float(np.max(all_pts[:, 0]) - np.min(all_pts[:, 0])))
            span_y = max(1.0, float(np.max(all_pts[:, 1]) - np.min(all_pts[:, 1])))
            return span_x / span_y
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

    def _make_capture(
        self, video_path: Path | None, shader_mode: str | None = None
    ) -> WebcamCapture | VideoFileCapture | ShaderCapture:
        if shader_mode is not None:
            return ShaderCapture(shader_mode)
        if video_path is not None:
            return VideoFileCapture(video_path, loop=self.var_loop.get())
        return WebcamCapture(device=self.camera)

    def _is_video(self) -> bool:
        return isinstance(self.capture, VideoFileCapture)

    def _sync_source_ui(self) -> None:
        if isinstance(self.capture, ShaderCapture):
            lbl = SHADER_LABELS.get(self.capture.mode, self.capture.mode)
            self.root.title(f"Badge Magic — Shader Demo ({lbl})")
            self.var_source_label.set(
                f"Shader ({lbl}) — Space pauses; drag box to move, corners to resize, outside to redraw"
            )
            self.transport_frame.pack_forget()
        elif isinstance(self.capture, VideoFileCapture):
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

    def _switch_source(self, video_path: Path | None, shader_mode: str | None = None) -> None:
        old = self.capture
        old.stop()
        self.video_path = video_path
        self.shader_mode = shader_mode if shader_mode in SHADER_KEYS else None
        self.capture = self._make_capture(self.video_path, self.shader_mode)
        self.var_mirror.set(self.video_path is None and self.shader_mode is None)
        self._seeking = False
        self.var_play_btn.set("Pause")
        self._sync_source_ui()
        if self.start_hardware:
            self.capture.start()
        if self.shader_mode is not None:
            self.var_toast.set(f"Shader: {SHADER_LABELS[self.shader_mode]}")
        elif video_path is not None:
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
                ("Shaders", self._on_use_shader),
            ]
        )
        srow = tk.Frame(side, bg=panel)
        srow.pack(fill="x", pady=(2, 0))
        tk.Label(srow, text="Shader:", bg=panel, fg=fg, font=("sans-serif", 8)).pack(side="left")
        sh_menu = tk.OptionMenu(
            srow, self.var_shader_sel, *SHADER_BY_LABEL.keys(), command=self._on_shader_pick
        )
        sh_menu.config(bg="#32323b", fg=fg, highlightthickness=0, relief="flat", font=("sans-serif", 8), anchor="w")
        sh_menu.pack(side="left", fill="x", expand=True, padx=(4, 0))
        cams = wall_mapper.list_cameras()
        if not cams:
            cams = [(self.camera, self.camera)]
        self._main_cam_map = {lbl: dev for dev, lbl in cams}
        init_cam_lbl = next((lbl for dev, lbl in cams if dev == self.camera), cams[0][1])
        self.var_cam_sel = tk.StringVar(value=init_cam_lbl)
        cam_menu = tk.OptionMenu(side, self.var_cam_sel, *self._main_cam_map.keys(), command=self._on_main_cam_change)
        cam_menu.config(bg="#32323b", fg=fg, highlightthickness=0, relief="flat", font=("sans-serif", 8), anchor="w")
        cam_menu.pack(fill="x", pady=(2, 0))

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
        rfrow = tk.Frame(side, bg=panel)
        rfrow.pack(fill="x", pady=(2, 0))
        tk.OptionMenu(rfrow, self.var_tx_mode, *WALL_TX_MODES).pack(side="left", padx=(0, 3))
        tk.OptionMenu(rfrow, self.var_rf_phy, *PHY_NAME_TO_ID.keys()).pack(side="left", padx=(0, 3))
        tk.Spinbox(
            rfrow, from_=0, to=39, width=3, textvariable=self.var_rf_ch,
            bg="#18181c", fg=fg, buttonbackground="#32323b", relief="flat",
        ).pack(side="left", padx=(0, 3))
        check_row("Dedicated TX (no local LEDs)", self.var_dedicated_tx)
        btn_row(
            [
                ("Calibrate Wall…", self._on_calibrate_wall),
            ]
        )
        check_row("Use Mapped Layout", self.var_use_layout)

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
        for label, val in (("64-lvl", "64"), ("16-lvl", "16"), ("4-lvl", "4"), ("3-lvl", "3"), ("1-bit", "2")):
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
        if not isinstance(self.capture, WebcamCapture):
            self._switch_source(None)

    def _on_use_shader(self) -> None:
        key = SHADER_BY_LABEL.get(self.var_shader_sel.get(), "ripple+sweep")
        if not isinstance(self.capture, ShaderCapture):
            self._switch_source(None, shader_mode=key)
        else:
            self.capture.mode = key
            self._sync_source_ui()
            self.var_toast.set(f"Shader: {SHADER_LABELS[key]}")

    def _on_shader_pick(self, label: str) -> None:
        key = SHADER_BY_LABEL.get(label, "ripple+sweep")
        if isinstance(self.capture, ShaderCapture):
            self.capture.mode = key
            self.shader_mode = key
            self._sync_source_ui()
            self.var_toast.set(f"Shader: {SHADER_LABELS[key]}")
        else:
            self._switch_source(None, shader_mode=key)

    def _on_toggle_play(self) -> None:
        if isinstance(self.capture, (VideoFileCapture, ShaderCapture)):
            paused = self.capture.toggle_paused()
            self.var_play_btn.set("Play" if paused else "Pause")

    def _on_space(self, _event: tk.Event[Any]) -> None:
        if isinstance(self.capture, (VideoFileCapture, ShaderCapture)):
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

    def _on_main_cam_change(self, label: str) -> None:
        dev = self._main_cam_map.get(label)
        if not dev:
            return
        self.camera = dev
        if not self._is_video():
            self._switch_source(None)
        else:
            self.var_toast.set(f"Calibration camera: {dev}")

    def _on_calibrate_wall(self) -> None:
        if self._calib_dlg is not None and self._calib_dlg.winfo_exists():
            self._calib_dlg.lift()
            return

        def apply_layout(layout: wall_mapper.WallLayout) -> None:
            self._layout = layout
            self._layout_lut_key = None
            self.var_use_layout.set(True)
            layout.save("wall_layout.json")
            if self.var_lock_aspect.get():
                self.bbox = clamp_bbox(self.bbox, True, target_aspect=self._target_aspect())
            self.var_toast.set(f"Applied wall_layout.json ({len(layout.badges)} badge(s))")

        self._calibrating = True
        self._calib_dlg = CalibrationDialog(self, on_apply=apply_layout)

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
        if self.var_use_layout.get() and self._layout is not None and self._layout.badges:
            wall_mapper.draw_layout_overlay(img, self._layout, w, h, bbox=self.bbox)
        elif badges > 1:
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

    def _render_leds_image(
        self, grids: list[np.ndarray], bezel_gap: bool, slot_ids: list[int] | None = None
    ) -> Image.Image:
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
        if badges > 1 or slot_ids is not None:
            draw = ImageDraw.Draw(img)
            for i in range(badges):
                base_y = y_off + i * (ROWS + gap) * pitch
                sid = slot_ids[i] if (slot_ids is not None and i < len(slot_ids)) else i
                is_usb = sid == 0 and not self.var_dedicated_tx.get()
                tag = f"#{sid + 1} USB" if is_usb else f"#{sid + 1} RF"
                draw.text((6, base_y + max(0, (block_h - 10) // 2)), tag, fill="#ff8a65" if is_usb else "#9b9ba8")
        return img

    def _render_leds(
        self, grids: list[np.ndarray], bezel_gap: bool, slot_ids: list[int] | None = None
    ) -> None:
        img = self._render_leds_image(grids, bezel_gap, slot_ids=slot_ids)
        self.led_canvas.config(width=img.width, height=img.height)
        self._led_photo = ImageTk.PhotoImage(img)
        self.led_canvas.delete("all")
        self.led_canvas.create_image(0, 0, anchor="nw", image=self._led_photo)

    def _tick(self) -> None:
        calib_open = self._calibrating or (
            self._calib_dlg is not None and self._calib_dlg.winfo_exists()
        )
        self.streamer.enabled = self.var_stream.get() and not calib_open
        self.streamer.target_fps = float(self.var_fps.get())
        self.streamer.configure_radio(
            self.var_tx_mode.get(),
            self.var_dedicated_tx.get(),
            self.var_rf_phy.get(),
            int(self.var_rf_ch.get()),
        )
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
            if self.var_use_layout.get() and self._layout is not None and self._layout.badges:
                h_f, w_f = frame.shape[:2]
                key = (id(self._layout), w_f, h_f, self.bbox)
                if key != self._layout_lut_key:
                    self._layout_lut = wall_mapper.build_layout_lut(self._layout, w_f, h_f, self.bbox)
                    self._layout_lut_key = key
                slot_grids = wall_mapper.sample_mapped_frames(
                    frame,
                    self._layout_lut,
                    params,
                    lambda arr, lv, di: _quantize_dither(arr, di, lv),
                )
                slot_ids = sorted(slot_grids.keys())
                grids = [slot_grids[k] for k in slot_ids]
                self._last_grids = grids
                self._last_slot_ids = slot_ids
                if not calib_open:
                    self.streamer.submit_mapped_frames(
                        slot_grids, is64=(params["levels_mode"] == "64"), force_wall=True
                    )
            else:
                slot_ids = None
                grids = process_wall_frames(frame, params)
                self._last_grids = grids
                self._last_slot_ids = None
                if not calib_open:
                    self.streamer.submit_wall_frames(grids, is64=(params["levels_mode"] == "64"))
            self._render_cam(frame, params)
            self._render_leds(grids, params["bezel_gap"], slot_ids=slot_ids)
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
    camera: str = "auto",
    video: str | Path | None = None,
    shader: str | None = None,
    port: str | None = None,
    ports: list[str] | None = None,
    tx_mode: str = "auto",
    dedicated_tx: bool = False,
    rf_phy: str = "S2",
    rf_channel: int = 23,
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
        shader=shader,
        port=port,
        ports=ports,
        tx_mode=tx_mode,
        dedicated_tx=dedicated_tx,
        rf_phy=rf_phy,
        rf_channel=rf_channel,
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
        description="Interactive webcam or video file streamer GUI for Badge Magic."
    )
    p.add_argument("video_pos", nargs="?", type=Path, default=None, help="Optional video file path")
    p.add_argument("--video", type=Path, default=None, help="Arbitrary video file to play/stream")
    p.add_argument(
        "--shader",
        nargs="?",
        const="ripple+sweep",
        default=None,
        choices=SHADER_KEYS,
        help="Start in procedural shader demo mode (default: ripple+sweep)",
    )
    p.add_argument("--camera", default="auto", help="V4L2 webcam device path (default: auto, prefers external USB cam)")
    p.add_argument("--badges", type=int, default=1, help="Number of stacked badges for wall mode (1..8, default: 1)")
    p.add_argument("--port", default=None, help="Serial port (default: auto-detect 0416:5020)")
    p.add_argument("--ports", default=None, help="Comma-separated TX serial ports for Multi-TX")
    p.add_argument("--tx-mode", choices=WALL_TX_MODES, default="auto", help="RF wall packet format")
    p.add_argument("--phy", choices=tuple(PHY_NAME_TO_ID.keys()), default="S2", help="RF PHY (default: S2)")
    p.add_argument("--channel", type=int, default=23, help="RF channel 0..39 (default: 23)")
    p.add_argument("--dedicated-tx", action="store_true", help="Run TX dongle(s) without local LED display")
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
    ports = [x.strip() for x in args.ports.split(",") if x.strip()] if args.ports else None
    raise SystemExit(
        run_gui(
            camera=args.camera,
            video=video_path,
            shader=args.shader,
            port=args.port,
            ports=ports,
            tx_mode=args.tx_mode,
            dedicated_tx=args.dedicated_tx,
            rf_phy=args.phy,
            rf_channel=args.channel,
            dither=args.dither,
            gamma=args.gamma,
            invert=args.invert,
            fps=args.fps,
            badges=max(1, min(8, args.badges)),
        )
    )
