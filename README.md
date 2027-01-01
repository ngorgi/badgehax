# badgemagic-firmware (64-Level Grayscale & USB Streaming Fork)

> [!CAUTION]
> **This repository is 100% vibe-coded.**
> Every single change in this fork — the 64-level (6-bit) grayscale firmware, the camera-calibrated progressive stacked PWM LED driver, the USB CDC-ACM fixes, the custom serial protocols (`G64A`, `G64F`, `G64W`, `G16A`, `G16F`, `G16W`, `GWAL`, `G16BOOT!`, `G16STAT?`, `G16D`), the Python uploader, the webcam/video GUI streamer, the hands-free flasher, the simulator tests, and all 66 sample animations — was generated entirely by AI. **I have not written any of the code myself.**
>
> Review before flashing, expect rough edges, and **use entirely at your own risk**.

> [!NOTE]
> This is a fork of [fabi160704/badgemagic-firmware](https://github.com/fabi160704/badgemagic-firmware) (branch `b1144c`, documented in [B1144C.md](B1144C.md)), which itself forks [fossasia/badgemagic-firmware](https://github.com/fossasia/badgemagic-firmware). See [CH582.md](CH582.md) and [BadgeBLE.md](BadgeBLE.md) for upstream hardware and BLE documentation.

---

## Features

- **[64-Level (6-Bit) Camera-Calibrated Grayscale Engine](#1-persistent-flash-animations-g64a--g16a):** progressive stacked PWM (`src/greycal.h`, **~78 Hz**, **5 mA** for `1–5` lit LEDs / **20 mA** for `6–22` lit LEDs with camera-measured `B1144C` droop compensation, tear-free vsync double-buffered `grey_fb[2][484]`), up to **86 frames / ~58 FPS** stored persistently in Data-Flash in native 6-bit `G64A` (plus backwards-compatible 4-bit `G16A` up to **130 frames**). 64-level brightness method adapted from [xecaz/badge.magic.xecaz](https://github.com/xecaz/badge.magic.xecaz) and [unk1nd/badgemagic](https://github.com/unk1nd/badgemagic), with camera droop measurements from [taxfromdk/badgefun](https://github.com/taxfromdk/badgefun).
- **[Live USB RAM Streaming (`G64F` / `G16F` / `G64W` / `G16W`) & Webcam / Video GUI](#2-live-usb-ram-streaming-g64f--g16f):** stream arbitrary GIFs, live V4L2 webcams (`--webcam`), or any video file (`--video`) at up to **~58 FPS** with zero flash wear, interrupt-safe main-loop unpacking, native **64-level (`G64F`)** streaming by default (plus `16-lvl` `G16F`, `4-lvl`, `3-lvl`), **multi-badge RF Video Wall (`G64W` / `G16W`, `--badges N`, 3 px bezel gap)**, interactive crop box, dithering (`Bayer`, `Floyd-Steinberg`, `Atkinson`), seek/speed controls, and one-click `Snapshot → Flash` (`G64A` / `G16A`) ([tools/webcam_gui.py](tools/webcam_gui.py)).
- **[66 Built-In 64-Level Sample Animations](#4-sample-animation-library-66-built-in-64-level-gifs):** seamless-looping `44×11`, `84`-frame native 64-level `G64A` GIFs ready to flash or stream in `tools/samples/`.
- **[Standalone Multi-Badge Wireless Modes (`GAMES` menu)](#5-multi-badge-wireless-modes-games--arc--koi-pond--optical--wall):** battery-powered badge-to-badge effects rendered natively in **64-level grayscale** with **3-pixel bezel gap compensation** (`1.5 px` per edge):
  - **`ARC`** *(2 Mbps `RF_PHY` on 2440 MHz)* — RSSI-driven plasma & lightning with calibrated, spike-resistant autoranging.
  - **`KOI POND`** *(BLE, up to 6–8 badges)* — vertically stacked pond with swimming koi, synced ripples, 3-second `#id/N` order overlay, and button-driven distributed slot reordering.
  - **`OPTICAL`** *(experimental, 2 Mbps `RF_PHY`)* — pure-optical reverse-bias bottom-edge scanner/display + USB `G16D` / [tools/decay_viz.py](tools/decay_viz.py) diagnostic *(rough proof-of-concept — isn't all that great; see caveats below)*.
  - **`WALL`** *(BLE Coded `S2` 500 kbps FEC `RF_PHY` on ch 23 / 2452 MHz)* — 1 USB bridge (`#1`) streaming 64-level (`G64W`, 2 packets) or 16-level (`G16W`, 1 packet) webcam/video frames over `RF_PHY` to `1..7` battery-powered RF receivers (`#2..#8`) with button- or USB-selectable positions (`GWAL`), 3-px bezel compensation, immediate commit, and ~98–99% frame delivery at 30 FPS across 40 cm.
- **[64-Level USB Charging Progress Screen](#6-usb-charging-progress-screen):** animated battery bar, shimmer wave, pulsing bolt, and live percentage readout — persists while connected and automatically exits back to normal playback when power is disconnected (~0.8 s debounce), or can be dismissed anytime with a button press / USB upload.
- **[Hands-Free USB Flashing (`G16BOOT!`) & USB CDC-ACM Fixes](#flashing):** automatic software bootloader entry via [tools/flash.py](tools/flash.py) (no holding buttons after initial flash), static USB descriptor buffer (no heap `realloc()` exhaustion), and a prebuilt binary included.
- **[`BT-PAIRING`-Only Bluetooth Security Lockdown](#7-bluetooth-security--legacy-modes-usb-menu--legacy-1-bit):** connectable BLE advertising and GATT writes (`wang` / `NG`) are disabled by default outside the `BT-PAIRING` menu entry.
- **[Upstream 1-Bit Compatibility & 46-Test PC Simulator](#running-the-simulator-tests):** preserves legacy 1-bit `wang` uploads (`CLOCK MODE` and classic games `SNAKE`, `FLAPPY`, `PONG` were stripped to free RAM and TMOS task headroom for double-buffered 64-level PWM), verified by badge-heap and guarded-heap simulator builds.

---

## Supported Hardware

> [!WARNING]
> **Flashing this firmware onto an unsupported badge can brick it permanently.**
> The OEM firmware is read-protected and cannot be dumped, so there is no recovery path once overwritten. See [fossasia/badgemagic-firmware#59](https://github.com/fossasia/badgemagic-firmware/issues/59) for a real example.

This fork targets the **`B1144C_260404`** LED badge variant (USB-C, 2 keys):

- **Chipset:** WCH **CH582M** (RISC-V)
- **Display:** **11×44** charlieplexed red LED matrix
- **Buttons:** 2 keys (`KEY_COUNT=2`)
- **OEM BLE name often:** `LSLED` (changes to `LED Badge Magic` after flashing)
- **USB IDs (running):** `0416:5020` (composite HID + CDC-ACM `/dev/ttyACM*`)
- **USB IDs (WCH ISP bootloader):** `4348:55e0` or `1a86:55e0`

### Am I using the right badge?

Many badges look identical outside and advertise `LSLED`, yet have different chips or LED counts (e.g. 11×55 instead of 11×44). Before flashing:

1. Open the badge and confirm the chip reads **CH582M**.
2. Count the LED columns — there must be **44** (not 48, 55, or anything else).
3. If you are unsure, **do not flash**.

See [CH582.md](CH582.md) and [B1144C.md](B1144C.md) for board photos and pinout details.

---

## Quick Start: Flash Prebuilt Binary (No Toolchain Needed)

If you have the supported `B1144C_260404` (`CH582M`, 11×44, 2-key USB-C) badge, you can flash the included prebuilt binary directly from a clone — **no compiler or SDK setup required**:

```bash
git clone https://github.com/ngorgi/badgehax.git
cd badgehax

# Install wchisp + Linux udev rule (one-time)
sudo cp tools/50-led-badge.rules /etc/udev/rules.d/ && sudo udevadm control --reload
# Install Python deps (add numpy, python3-tk, and ffmpeg if you want --webcam)
pip install pyserial Pillow

# Enter bootloader mode (first time only: hold KEY2 while plugging in USB,
# or hold KEY2 and briefly short C3), then flash:
tools/flash.py prebuilt/badgemagic-ch582.bin
```

[prebuilt/badgemagic-ch582.bin](prebuilt/badgemagic-ch582.bin) is built for `KEY_COUNT=2` (`B1144C_260404`). Once flashed, future updates with `tools/flash.py` (or `tools/flash.sh`) enter bootloader mode automatically via `G16BOOT!` — no buttons required.

### Branches & Tags

| Ref | Description |
|---|---|
| `4bit-grayscale` | Active branch: 64-level (6-bit) camera-calibrated progressive stacked PWM (`G64A`/`G64F`/`G64W` + backwards-compatible `G16A`/`G16F`/`G16W` + `GWAL` wall control), ~78 Hz droop-compensated scan, `G16BOOT!` flashing with `--all`/`--watch` batch modes, `--webcam`/`--video` GUI (64-level default, multi-badge wall mode), native 64-level `ARC` (2 Mbps `RF_PHY`) / `KOI POND` (BLE) / experimental `OPTICAL` (2 Mbps `RF_PHY`) / `WALL` (BLE Coded `S2` FEC `RF_PHY`, ch 23 / 2452 MHz) modes, `G16D` optical diagnostic, persistent 64-level charging screen, `BT-PAIRING`-only BLE lockdown, stripped clock & classic games, and 66 64-level sample GIFs. |
| `4bit-v1` (tag) | Working 4-bit checkpoint before the ~99 Hz split-MSB BCM and `G16BOOT!` changes. |
| `b1144c` | Working 2-bit (4-level) grayscale branch (`GM4A`/`GM4F`), based on upstream `fabi160704/badgemagic-firmware`. |

---

## Modes & Usage

All grayscale and streaming features run over the badge's USB CDC-ACM serial port (`/dev/ttyACM*`, auto-detected via VID:PID `0416:5020`).

### 1. Persistent Flash Animations (`G64A` / `G16A`)

Convert any GIF or image to **6-bit (`0..63`, `G64A`)** or backwards-compatible **4-bit (`0..15`, `G16A`)**, upload it to the badge's Data-Flash, and play it back automatically — **persists across power cycles**.

```bash
# Auto-detects 64-level mode from BADGEMAGIC_LEVELS=64 GIF comment
python3 tools/send_gif.py tools/samples/lightning.gif

# Force 64-level (G64A) conversion on any GIF or image
python3 tools/send_gif.py path/to/your.gif --64 --fit cover --dither bayer --gamma 1.1
```

- **Capacity:**
  - **6-bit `G64A` (64 levels, `0..63`):** up to **86 frames** (`365 B`/record, `31,744` bytes in `0x0000..0x7BFF`, strictly below `offlog`/`highscore`/`badge_cfg`).
  - **4-bit `G16A` (16 levels, `0..15`):** up to **130 frames** (`244 B`/record; values are mapped evenly onto the 64-level perceptual scale on the badge).
- **Auto-detection:** GIFs generated in this repo embed `BADGEMAGIC_DELAY_MS=<ms>` and `BADGEMAGIC_LEVELS=64` in the GIF comment so `send_gif.py` automatically selects exact timing and 6-bit `G64A`/`G64F` mode. Pass `--64` to force 64-level mode for any other input.
- **Frame rate:** up to **~58 FPS** (`17 ms/frame` minimum).
- **Commit safety:** flash header magic bytes at offset `0` are only written after the entire upload finishes, and the badge replies `G16A OK` or `G16A ERR` for both `G64A` and `G16A` uploads.

#### `tools/send_gif.py` CLI Options

| Flag | Default | Description |
|---|---|---|
| `gif` | — | Input GIF or image file. |
| `--webcam` | off | Launch the interactive GUI streamer for a live webcam (`G64F` default / `G16F`). |
| `--video PATH` | — | Launch the interactive GUI streamer for any video file (`G64F` default / `G16F`). |
| `--camera PATH` | `/dev/video0` | V4L2 camera device for `--webcam`. |
| `--badges N` | `1` | Number of stacked badges for `--webcam`/`--video` RF Video Wall mode (`1..8`, `G64W` for 64-lvl / `G16W` for 16/4/3-lvl). |
| `--port PORT` | auto (`0416:5020`) | Explicit CDC serial port (e.g. `/dev/ttyACM0`). |
| `--64` | auto from GIF comment | Force 6-bit (64-level) `G64A` / `G64F` mode instead of 4-bit `G16A` / `G16F`. |
| `--stream` | off | Stream frames live to RAM (`G64F` / `G16F`) instead of writing flash. |
| `--loops N` | `0` (infinite) | Number of loops in `--stream` mode (`0` = until `Ctrl+C`). |
| `--fit {contain,cover,stretch}` | `contain` | Resize strategy when input is not `44×11`. |
| `--gamma FLOAT` | `1.0` | Gamma adjustment applied before quantization. |
| `--dither {none,bayer,floyd,atkinson}` | `none` (`bayer` for GUI) | Quantization dithering algorithm. |
| `--invert` | off | Invert brightness levels. |
| `--fps FPS` / `--delay-ms MS` | from GIF | Override playback speed (min `17 ms` / max `~58 FPS`). |
| `--max-frames N` | `86` (`G64A`) / `130` (`G16A`) / unlimited (stream) | Cap number of converted frames. |
| `--preview` | off | Print shaded ASCII/terminal preview and exit without sending. |
| `--preview-frames N` | `6` | Number of frames shown with `--preview`. |
| `--save-bin FILE` | — | Save packed `G64A` / `G16A` binary to disk. |
| `--no-wait-ack` | off | Do not wait for `G16A OK` / `G16A ERR` after upload. |

---

### 2. Live USB RAM Streaming (`G64F` / `G16F`)

Stream animations straight to SRAM with **zero flash wear**, **no 86-/130-frame limit**, and tear-free vsync updates at up to **~58 FPS** using 6-bit `G64F` (`367 B`/packet, auto-selected for `BADGEMAGIC_LEVELS=64` GIFs or with `--64`) or 4-bit `G16F` (`246 B`/packet):

```bash
# Loop forever until Ctrl+C
python3 tools/send_gif.py tools/samples/spiral_galaxy.gif --stream

# Play exactly 3 loops (forced 64-level mode)
python3 tools/send_gif.py path/to/long_animation.gif --64 --stream --loops 3
```

Because frames are unpacked in the main loop and latched at vsync, live updates won't tear or flash dim columns. Stopping the stream simply freezes the last frame cleanly on the display.

---

### 3. Interactive Webcam & Video-to-Badge GUI (`--webcam` / `--video`)

Capture live V4L2 webcam video **or play any video file** (`.mp4`, `.mkv`, `.webm`, `.avi`, `.mov`, `.gif`, etc.) via `ffmpeg`, crop any region interactively, tune image processing in real time, preview the exact `44×11` red LED output (64-entry palette), and stream `G64F` (default) or `G16F` frames live to the badge:

```bash
# Live webcam
python3 tools/send_gif.py --webcam
python3 tools/send_gif.py --webcam --camera /dev/video2

# Arbitrary video file
python3 tools/send_gif.py --video path/to/video.mp4

# Multi-badge RF Video Wall (1 USB badge #1 + 2 RF receivers #2/#3)
python3 tools/send_gif.py --webcam --badges 3
python3 tools/send_gif.py --video path/to/video.mp4 --badges 3

# Or launch the GUI directly:
python3 tools/webcam_gui.py
python3 tools/webcam_gui.py path/to/video.mp4
python3 tools/webcam_gui.py --video path/to/video.mp4 --badges 3
```

#### GUI Controls

- **Source Switching:** `Open Video…` file picker and `Webcam` button to switch live between a video file and your camera.
- **Live Source Canvas:** drag inside the box to move, drag corners to resize, or drag outside to draw a new bounding box. Arbitrary video aspect ratios are letterboxed unstretched inside the `640×360` canvas.
- **Video Playback Bar** *(shown when a video is loaded)*: `Pause`/`Play` button (also bound to `Space`), interactive seek bar with `MM:SS / MM:SS` timecode, `Loop` toggle, and playback `Speed` slider (`0.25×..2.00×`).
- **Multi-Badge Wall:** select `1`, `2`, `3`, `4`, or `6` stacked badges (or pass `--badges N` for any `1..8`), toggle **`Bezel Gap (3 px)`** (on by default, accounting for `1.5 px` per badge edge), and watch crop slice guides and `#1 USB` / `#2 RF` / `#3 RF` labels appear live on both canvases (rendered with a vectorized NumPy LED dot-mask preview). Automatically selects **`G64W`** (64-level, `11 ms` pacing — fits 2 RF receivers / 3 badges @ 30 FPS) or **`G16W`** (16/4/3-level, `7 ms` pacing — fits up to 4 RF receivers / 5 badges @ 30 FPS), sending RF slots first and then USB slot `#1`.
- **Bounding Box:** `Lock Aspect (44×H)` (dynamically adjusted for badge count & bezel gap), `Center Box`, `Full Frame`.
- **Live LED Matrix / Wall Preview:** displays the exact quantized brightness levels (64-entry red LED palette) sent to the badge(s).
- **Streaming:** `Stream to Badge` toggle, live status/FPS readout, `Reconnect USB`, and **`Snapshot → Flash`** (uploads badge `#1`'s current frame persistently to flash as `G64A` or `G16A`).
- **Dithering:** `None`, `Bayer 4×4`, `Floyd-Steinberg`, `Atkinson`.
- **Brightness Levels:** `64-lvl` (default, native 6-bit `G64F` / `G64A`), `16-lvl` (4-bit `G16F` / `G16A`), `4-lvl`, `3-lvl`.
- **Image Adjustments:** `Brightness` (`-1.0..1.0`), `Contrast` (`0.2..3.0`), `Gamma` (`0.3..3.0`), `Edge Boost` (`0.0..2.0`), `Target FPS` (`5..58`).
- **Toggles & Utility:** `Mirror` (defaults off for video, on for webcam), `Auto-Level`, `Invert`, and `Reset Controls`.

---

### 4. Sample Animation Library (66 Built-in 64-Level GIFs)

`tools/samples/` contains **66** custom-generated, seamless-looping **64-level (`44×11`, `84` frames, `30,676 / 31,744 B` `G64A`, `BADGEMAGIC_LEVELS=64`)** animations — including a regenerated 64-level `brightness_test.gif` ramp and smoothness test — and every single one fits inside `G64A` flash:

- **Calibration & Classics:** `brightness_test.gif`, `matrix_rain.gif`, `fire.gif`, `plasma.gif`, `heartbeat.gif`, `comet.gif`
- **Weather & Nature:** `aurora.gif`, `lightning.gif`, `rain_ripples.gif`, `ocean_waves.gif`, `snowfall.gif`, `waterfall.gif`, `northern_wind.gif`, `candle_flame.gif`, `camp_fireflies.gif`, `jellyfish.gif`, `swimming_koi.gif`, `tornado.gif`
- **Space & Physics:** `starfield.gif`, `warp_hyperspace.gif`, `black_hole.gif`, `solar_eclipse.gif`, `spiral_galaxy.gif`, `bouncing_balls.gif`, `newton_cradle.gif`, `pendulum_wave.gif`, `sand_hourglass.gif`, `lava_lamp.gif`, `bubble_stream.gif`
- **Math & Shaders:** `mandelbrot_zoom.gif`, `reaction_diffusion.gif`, `voronoi_cells.gif`, `fourier_epicycles.gif`, `rotating_cube.gif`, `metaball_bridge.gif`, `lissajous_scope.gif`, `kaleidoscope.gif`, `ripple_interference.gif`, `sine_ribbons.gif`, `dna_helix.gif`, `tunnel.gif`
- **Retro Games & Sci-Fi:** `space_invaders.gif`, `pacman_chase.gif`, `pong_rally.gif`, `breakout.gif`, `missile_command.gif`, `ufo_abduction.gif`, `portal_jump.gif`, `cyber_city.gif`, `laser_grid.gif`, `knight_rider.gif`, `glitch_signal.gif`, `game_of_life.gif`
- **Scenes & UI:** `fireworks.gif`, `equalizer.gif`, `piano_visualizer.gif`, `radar_sweep.gif`, `train_tunnel.gif`, `cat_walk.gif`, `breathing_eyes.gif`, `domino_wave.gif`, `loading_orbit.gif`, `lighthouse_beam.gif`, `heartbeat_dual.gif`, `constellation.gif`, `boids_flock.gif`

To try any sample or preview it in the terminal:

```bash
python3 tools/send_gif.py tools/samples/fireworks.gif --preview --preview-frames 3
python3 tools/send_gif.py tools/samples/aurora.gif
python3 tools/send_gif.py tools/samples/matrix_rain.gif --stream
```

To regenerate all 66 GIFs from source (`generate_samples.py` and `pack_a.py`–`pack_f.py`):

```bash
PYTHONDONTWRITEBYTECODE=1 python3 tools/samples/generate_all.py
```

---

### 5. Multi-Badge Wireless Modes (`GAMES` → `ARC` / `KOI POND` / `OPTICAL` / `WALL`)

Badges run standalone on battery, locking animation clocks strictly to the lowest-MAC leader and compensating for a **3-pixel physical bezel gap** (`1.5 px` per badge edge) between adjacent badges.

- **`ARC` (side-by-side, RSSI-driven over 2 Mbps `RF_PHY`):** uses WCH's proprietary 2.4 GHz `RF_PHY` on a fixed **2440 MHz** channel (`~45–50 pkt/s`, ~1 dB RSSI stability — eliminating BLE 3-channel multipath bounce). Magnetic corona, tendrils, plasma pulses, and synchronized lightning bolts bridge across the horizontal bezel gap and intensify as badges approach. Automatic **RSSI min/max autoranging** starts at `-87..-71 dBm` (calibrated for far `-88..-85`, ~10 cm `-75`, edge-to-edge `-72..-71 dBm`), expands down immediately while slewing upward gently to ignore brief placement spikes, and relaxes inward (~0.95 dB/s) with a `12 dB` minimum span (`-73 dBm` max floor) and `1.5 dB` top headroom so touching edge-to-edge holds steady full thunder.
- **`KOI POND` (stacked vertically, auto-expands up to 8 badges over BLE — tested reliably up to ~6):** uses coexisting BLE Peripheral + Central advertising and passive scanning (`0xFFFF` `"BL"` manufacturer-data beacons). Articulated 64-level koi swim strictly inside the bounded multi-badge tank (`11` solo, `25` rows for 2 badges, `39` for 3, etc.) with tangent-following spines and vertical weaving across the 3-px bezel gap. Whenever a new device joins or positions change, every affected badge displays its numerical order (`#1/2`, `#2/2`, etc.) centered on screen for **3 seconds**. Pressing **KEY1** or **KEY2** reorders the badge up or down in the stack, advertising the claimed `slot_hint`, `slot_ver`, and direction flag so all badges negotiate a conflict-free permutation automatically. *(Tested up to 6 badges reliably; a 7th badge can cause instability.)*
- **`OPTICAL` (experimental 2-badge optical scanner/display over 2 Mbps `RF_PHY`):** uses the bottom-row `PB19` charlieplexed LEDs as reverse-biased photodiodes illuminated by their flanking `20 mA` neighbor LEDs (purely optical — no capacitive touch or internal pull-down). One badge acts as the **SCANNER** (blanking its display while sweeping 22 bottom-row zones) and streams packed 4-bit zone deltas plus a weighted centroid over 2 Mbps `RF_PHY` to the **DISPLAY** badge, which renders a smoothed 64-level wave and top-row pointer caret.
  > **Honest caveat — this isn't all that great:** sensing through the plastic case with ordinary red LEDs as photodiodes gives a **weak, noisy, slow (~2 Hz)** signal restricted to the **bottom edge only**, and it drifts whenever ambient lighting or badge positioning changes, requiring frequent recalibration. Treat it as a quirky hardware experiment rather than a reliable touch sensor. For raw tuning/visualization over USB, use `PYTHONDONTWRITEBYTECODE=1 python3 tools/decay_viz.py --delta`.
- **`WALL` (multi-badge RF Video Wall, 1 USB + `1..7` RF receivers over BLE Coded `S2` `RF_PHY`):** uses **BLE Coded `S2` (500 kbps FEC)** on fixed **Channel 23 (`2452 MHz`, between Wi-Fi ch 6 & 11; `accessAddress = 0x5246574C` / `"RFWL"`)**, isolated from `ARC`/`OPTICAL` on ch 17. Any badge connected to USB automatically becomes **Position `#1`** the moment `G64W`/`G16W` packets arrive (no need to enter a menu on `#1`), displaying slot `0` locally and rebroadcasting slots `1..N-1` as **2 packets (`187 B` + `186 B`, `6bpp` `G64W`)** with a 2-tick TMOS inter-packet gap or **1 single packet (`247 B`, `4bpp` `G16W`)**, committing immediately on arrival for tear-free **30 FPS** playback (~98–99% frame delivery across 40 cm, even at `-89 dBm`). Battery-powered receivers enter **`GAMES` → `WALL`** (or switch remotely via USB `GWAL`), default to **`#2`**, show a breathing `WALL #N` idle screen until frames arrive, and flash a ~2 s centered `#N` pill when switching positions with **KEY1** / **KEY2**. The GUI skips **3 rows (`1.5 px` per edge)** between adjacent badges by default (`44×39` virtual wall for 3 badges).

![Koi Pond demo across 3 badges](assets/koi-pond-demo.webp)

![RF Video Wall demo across 3 badges](assets/wall-demo.webp)

| Mode | KEY1 (tap) | KEY2 (tap) | KEY1 (hold) | KEY2 (hold) |
|---|---|---|---|---|
| `ARC` | Flip facing edge | Synced plasma surge | — | Back to menu |
| `KOI POND` | Move **UP** in stack | Move **DOWN** in stack | Drop synced water ripple | Back to menu |
| `OPTICAL` | Become **SCANNER** (demotes peer to **DISPLAY** via `role_ver`) / toggle back to **DISPLAY** | **Calibrate** baseline (600 ms pull-away grace on scanner; remote calibrate request when pressed on display) | — | Back to menu |
| `WALL` | Next position (`#2 → #3 → … → #8 → #1`) | Previous position | — | Back to menu |

*(Note: because the beacon payload is 15 bytes with `slot_ver`, flash all Koi badges with the same firmware build so they parse each other's beacons.)*

---

### 6. USB Charging Progress Screen

Automatically appears when USB is connected or `CHARGE_STT` goes active (driven from `common_tasks` with zero extra TMOS tasks). Displays a 64-level grayscale battery casing, 18-column sub-pixel progress bar with an animated charging shimmer wave (steady breathing glow when full), pulsing `3×6` lightning bolt while charging, and live percentage (`font3x5`).

- **Persists while connected:** automatically exits back to normal playback when power is disconnected (~0.8 s debounce), or short-press **KEY1** / **KEY2** to dismiss anytime; long-press **KEY2** to open the menu.
- Any incoming USB upload or live stream (`G64A`, `G64F`, `G64W`, `G16A`, `G16F`, `G16W`, `GWAL`, `wang`) dismisses the screen and takes over immediately.
- Unplugging resets the dismissed flag so plugging back in later brings the screen up again.

---

### 7. Bluetooth Security & Legacy Modes (USB, Menu & Legacy 1-Bit)

Everything needed for upstream compatibility remains available:

- **BLE & 1-bit USB uploads:** compatible with the [Badge Magic app](https://github.com/fossasia/badgemagic-app), [led-name-badge-ls32](https://github.com/fossasia/led-name-badge-ls32), `tools/badge.py`, and raw `wang` messages over USB HID or CDC (`/dev/ttyACM0`). Sending a legacy `wang` message cleanly switches the display back from 64-level grayscale to 1-bit mode.
  - **Bluetooth security lockdown:** connectable BLE advertising and all GATT writes (`wang` messages and `NG` commands) are **disabled by default** and accepted **only** while inside the on-badge `BT-PAIRING` menu entry. `BT-PAIRING` stays open until a transfer completes or you exit manually; exiting or finishing a transfer immediately disables advertising and drops any active connection (wired USB uploads remain available anytime).
- **On-badge menu:** hold **KEY2** (wait for menu; holding past ~2.2 s enters bootloader mode) to access `ANIMATION`, `BT-PAIRING`, `GAMES` (`ARC`, `KOI POND`, `OPTICAL`, `WALL`), `SECURITY` (BLE PIN), and `OFF`. *(Upstream `CLOCK MODE` and classic games `SNAKE`, `FLAPPY`, and `PONG` were removed to free SRAM and TMOS task slots for the double-buffered 64-level PWM engine.)*
- **Boot-time charging & version readout:** on boot with `ble_always_on = 0`, the badge shows the legacy battery indicator and abbreviated firmware version tag. Version is also exposed via BLE Device Information (`0x180A`/`0x2A26`) and the USB serial string descriptor.

---

## USB Serial Protocol Reference

All custom grayscale/control commands travel over the USB CDC-ACM bulk OUT endpoint (`0416:5020`).

| Command | Magic | Size | Behavior |
|---|---|---|---|
| Persistent 6-bit animation | `G64A` | `16 + N × 365` bytes (max `31,744 B`, `N <= 86`) | Streams to Data-Flash (`0x0000..0x7BFF`), atomically commits magic at offset `0`, replies `G16A OK\n` or `G16A ERR\n`. |
| Live 6-bit RAM frame | `G64F` | `4 + 363 = 367` bytes | Sent in ≤64 B chunks; queued out of `USB_IRQHandler`, unpacked in main loop, latched at vsync. No flash writes. |
| Multi-badge wall frame (6-bit) | `G64W` | `4 + 3 + 363 = 370` bytes (`"G64W"` + `u8 slot` + `u8 seq` + `u8 flags` + 6bpp frame) | `slot 0` displays locally on USB badge `#1`; `slot 1..7` transmits **2 packets (`187 B` + `186 B`)** over **BLE Coded `S2` `RF_PHY`** (`"RFWL"`, ch 23 / `2452 MHz`, 2-tick gap). Receivers commit immediately on the second packet. |
| Multi-badge wall frame (4-bit) | `G16W` | `4 + 3 + 242 = 249` bytes (`"G16W"` + `u8 slot` + `u8 seq` + `u8 flags` + 4bpp frame) | `slot 0` displays locally on USB badge `#1`; `slot 1..7` transmits **1 single `247 B` packet** over **BLE Coded `S2` `RF_PHY`** (`"RFWL"`, ch 23 / `2452 MHz`). Used automatically for `16/4/3-lvl` GUI modes; receivers commit immediately. |
| Wall mode & RF control | `GWAL` | `8` bytes (`"GWAL"` + `u8 slot` + `u8 phy` + `u8 ch` + `u8 flags`) | `slot 0..7` switches into `WALL` RX on that slot (`0xFE` reconfigures TX radio only, `0xFF` exits to menu). `phy`: `0=1M`, `1=2M`, `2=S8`, `3=S2`, `0xFF`=unchanged; `ch`: `0..39` or `0xFF`; `flags` bits `0..3` = gap ticks (`1..15`), bit `4` (`0x10`) = blank RX LEDs. Replies `GWAL OK\n`. |
| Persistent 4-bit animation | `G16A` | `16 + N × 244` bytes (max `31,744 B`, `N <= 130`) | Backwards-compatible 4bpp upload to Data-Flash (`0x0000..0x7BFF`), mapped onto the 64-level scale, replies `G16A OK\n` or `G16A ERR\n`. |
| Live 4-bit RAM frame | `G16F` | `4 + 242 = 246` bytes | Backwards-compatible 4bpp live frame queued out of `USB_IRQHandler`, mapped onto the 64-level scale, latched at vsync. No flash writes. |
| Bootloader jump | `G16BOOT!` | `8` bytes (exact packet, when no `G64A`/`G16A` upload is active) | Schedules `jump_to_bootloader()` in 30 ms, disconnects USB, erases Code-Flash block 0 from RAM, and resets into WCH USB ISP (`4348:55e0`). |
| Live diagnostics | `G16STAT?` | `8` bytes (exact packet, when no `G64A`/`G16A` upload is active) | Replies with BLE/RF link, power, mode, `ARC` autoranging, and `WALL` frame telemetry: `BL m=... n=... s=... rssi=... mac=... disc=... adv=... all=... bl=... chg=... usb=... bat=... mode=... cact=... rng=... p=... wf=...\n` (live `rssi=` and delivered frame counter `wf=` active in `WALL` mode). |
| Optical decay scan | `G16D` | `10` bytes (`G16D` + `u8 flags` + `u8 chg_us/10` + `u32 max_val`) | Experimental pure-optical reverse-bias sweep across all 22 bottom-row zones; replies `DEC4` + `u16 count(22)` + `u8 flags` + `u8 chg_us/10` + `22 × u32` readings. Visualized live with `PYTHONDONTWRITEBYTECODE=1 python3 tools/decay_viz.py --delta`. |

### `G64A` / `G16A` Binary Layout

- **Shared header (`16` bytes, packed little-endian):**
  - `magic[4]`: `"G64A"` (6-bit) or `"G16A"` (4-bit)
  - `version` (`u8`): `1`
  - `flags` (`u8`): `0`
  - `frame_count` (`u16`): `1..86` (`G64A`) or `1..130` (`G16A`)
  - `default_delay` (`u16`): fallback ms when a frame's delay is `0`
  - `reserved` (`u16`): `0`
  - `total_bytes` (`u32`): `16 + frame_count * record_size`
- **`G64A` frame record (`365` bytes):**
  - `delay_ms` (`u16` LE, clamped to `17..10000`)
  - `pixels[363]`: row-major `11×44` (`484` pixels), **6bpp LSB-first packed** (`4` pixels per `3` bytes, values `0..63`).
- **`G16A` frame record (`244` bytes):**
  - `delay_ms` (`u16` LE, clamped to `17..10000`)
  - `pixels[242]`: 11 rows × 22 bytes/row, **4bpp LSB-first nibble packing** (even `x` in low nibble `0x0F`, odd `x` in high nibble `0xF0`, values `0..15`, mapped onto `0..63`).

---

## Prerequisites, Building & Testing

### Tools & Dependencies

- **RISC-V Toolchain:** [MRS_Toolchain_Linux_x64_V1.92](https://github.com/ch32-riscv-ug/MounRiver_Studio_Community_miror/releases/download/1.92-toolchain/MRS_Toolchain_Linux_x64_V1.92.tar.xz)
- **Flasher:** [wchisp](https://github.com/ch32-rs/wchisp) (plus `sudo cp tools/50-led-badge.rules /etc/udev/rules.d/ && sudo udevadm control --reload` on Linux)
- **Host Python tools:** Python 3, `pyserial`, `Pillow`
- **Webcam GUI extras:** `numpy`, `tkinter`, and `ffmpeg` (V4L2 support)

### Building the Firmware

```bash
export PREFIX=/path/to/MRS_Toolchain_Linux_x64_V1.92/RISC-V_Embedded_GCC/bin/riscv-none-embed-
make clean && KEY_COUNT=2 make
```

Output binary: `build/badgemagic-ch582.bin`.

Other upstream build flags (always run `make clean` when switching flags):

- `KEY_COUNT=2` (for `B1144C_260404`) or `KEY_COUNT=4` (default)
- `HARDWARE_REV1=1` (Micro-USB revision) or `HARDWARE_REV3=1` (rev 3)
- `BUILD_DIR=custom-dir`

### Running the Simulator Tests

The repo includes a PC simulator (`simulator/`) with both a badge-heap build and a guarded-heap build (46 tests covering menus, power/off-log, button timing, `G64A`/`G64F` + `G16A`/`G16F` grayscale vsync/deferred-unpack, `G64W` / `G16W` / `GWAL` / `WALL` multi-badge RF bridge & slot filtering, `G16BOOT!`, multi-badge BLE link modes, experimental `OPTICAL` `RF_PHY` role handoff/calibration/localization, and the 64-level USB charging screen):

```bash
make -C simulator test
```

---

## Flashing

### First-Time Flash (or if running older firmware without `G16BOOT!`)

Enter WCH ISP bootloader mode manually by **either**:

1. Disconnecting the battery and holding **KEY2** while plugging in USB, **or**
2. Plugging in USB, holding **KEY2**, and briefly shorting capacitor **C3** (see [CH582.md](CH582.md)).

![Bootloader entry via C3](assets/burn-badge.svg)

A single pixel near the center lights up when in ISP mode. Then run:

```bash
# Using the prebuilt binary from this repo (no build needed):
tools/flash.py prebuilt/badgemagic-ch582.bin

# Or using a binary you built from source:
tools/flash.py build/badgemagic-ch582.bin
```

### Hands-Free Updating (with `G16BOOT!` firmware installed)

Once this firmware is on the badge, **no buttons are required** — [tools/flash.py](tools/flash.py) (and [tools/flash.sh](tools/flash.sh)) automatically sends `G16BOOT!` over `/dev/ttyACM*`, waits for WCH ISP (`4348:55e0`), verifies `CH582`, resets config, and flashes:

```bash
# Automatic bootloader entry + flash (prebuilt or self-built)
tools/flash.py prebuilt/badgemagic-ch582.bin
tools/flash.py build/badgemagic-ch582.bin

# Batch-flash all currently connected badges sequentially
tools/flash.py --all prebuilt/badgemagic-ch582.bin

# Watch mode: continuously flash newly plugged-in badges (Ctrl+C to stop)
tools/flash.py --watch prebuilt/badgemagic-ch582.bin

# Explicit serial port or skip G16BOOT!
tools/flash.py --port /dev/ttyACM0 prebuilt/badgemagic-ch582.bin
tools/flash.py --no-boot-cmd prebuilt/badgemagic-ch582.bin

# Read chip info only (never sends G16BOOT! / never erases flash)
tools/flash.py info
```

> [!NOTE]
> `G16BOOT!` works by erasing Code-Flash block 0 from RAM before resetting so the CH582 ROM bootloader stays in USB ISP mode. If flashing is interrupted, the badge simply remains in ISP mode until flashed successfully.

---

## License & Credits

- Licensed under the terms in [LICENSE.md](LICENSE.md).
- **64-level brightness method & progressive stacked PWM:** credit to [xecaz/badge.magic.xecaz](https://github.com/xecaz/badge.magic.xecaz) and [unk1nd/badgemagic](https://github.com/unk1nd/badgemagic) (`greycal.h`, Apache License 2.0), using camera-measured `B1144C` LED droop calibration from [taxfromdk/badgefun](https://github.com/taxfromdk/badgefun) (Apache License 2.0).
- Based on [fossasia/badgemagic-firmware](https://github.com/fossasia/badgemagic-firmware) and [fabi160704/badgemagic-firmware](https://github.com/fabi160704/badgemagic-firmware) (`B1144C.md`).
- Everything added in this fork was **100% vibe-coded with AI** — again, I did not write any of it myself.
