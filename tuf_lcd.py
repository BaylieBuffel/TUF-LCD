#!/usr/bin/env python3
"""TUF GAMING LC III 360 ARGB LCD - image/video/monitoring upload from Linux.

Reverse-engineered from Windows-driver USB captures (interface 1, HID,
interrupt endpoints): ep3 OUT 1024 B / ep4 IN 16 B.

LCD frame burst (per image):
    pkt 0 : 08 <N> 00 80   N = total chunk count, 0x80 = first packet
    pkt i : 08 <i> 00 00   i = 1..N-1, 0x00 = continuation
    payload: 1020 bytes of JPEG per packet (320x320)

The ASUS driver streams frames continuously and keeps an IN4 16-byte
status poll pending the whole time; without that poll ep3 writes stop
being accepted after a couple of seconds and the LCD drops the image.

Sources:
    image                static image
    --gif FILE           animated GIF
    --video FILE         video streamed through ffmpeg
    --monitor            clock + system/monitoring dashboard

Usage:
    python3 tuf_lcd.py image.jpg
    python3 tuf_lcd.py anim.gif --gif
    python3 tuf_lcd.py clip.mp4 --video
    python3 tuf_lcd.py --monitor
    python3 tuf_lcd.py --monitor --now-playing
                                           header shows the current song
                                           (needs playerctl)
    python3 tuf_lcd.py --monitor --test
    python3 tuf_lcd.py --test --once
    python3 tuf_lcd.py --monitor -d        run in background (detached)
    python3 tuf_lcd.py --config conf.json  load settings from a JSON config
                                           (see config_gui.py to edit it);
                                           changes to the file apply live
"""

import argparse
import functools
import glob
import io
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

import usb.core
import usb.util
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

VID = 0x0B05
PID = 0x1C7B
IFACE = 1
EP_OUT = 0x03
EP_IN = 0x84
CHUNK = 1020
SIZE = (320, 320)

JPEG_QUALITY = 90
ROTATION = 180
BRIGHTNESS = 100            # %, dims the picture (the backlight itself is fixed)
FIT = "cover"               # media: cover (crop), contain (bars) or stretch

_FONT = "/usr/share/fonts/noto/NotoSans-Regular.ttf"
_FONT_BOLD = "/usr/share/fonts/noto/NotoSans-Bold.ttf"
# used for song titles containing CJK characters, which NotoSans lacks
_FONT_CJK = "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc"

CPU_TEMP_DEVICE = "k10temp"
CPU_TEMP_LABEL = "Tctl"
GPU_TEMP_DEVICE = "auto"    # auto, nvidia (nvidia-smi) or a hwmon name like amdgpu
GPU_TEMP_LABEL = "edge"     # hwmon label, unused for auto and nvidia
VRAM_TOTAL_PATH = "/sys/class/drm/card*/device/vram_total"
VRAM_USED_PATH = "/sys/class/drm/card*/device/vram_used"

# monitor defaults
METRIC_INTERVAL = 1.0       # seconds between metric updates
TEMP_GREEN = 65.0           # °C threshold for green text
TEMP_ORANGE = 80.0          # °C threshold for orange text

BUILTIN_LAYOUTS = ("dashboard", "gauges", "clock", "music")
# custom layouts: one <name>.json each, made with config_gui.py
LAYOUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "layouts")

# monitor dashboard design (colors as RGB tuples, hex in config files)
D_TITLE = "TUF LC III 360"
D_LAYOUT = "dashboard"      # a BUILTIN_LAYOUTS name, or a file in LAYOUT_DIR
D_NOW_PLAYING = True      # header shows "artist - song" while music plays
D_CLOCK_24H = False
D_BG = (13, 16, 22)
D_ACCENT = (255, 170, 0)
D_CLOCK = (240, 245, 250)
D_SECONDS = (60, 180, 255)
D_DATE = (130, 150, 170)
D_DIVIDER = (34, 41, 54)
D_CARD_BG = (22, 27, 36)
D_CARD_LABEL = (130, 150, 170)
D_MUTED = (90, 100, 115)
D_TEXT = (200, 210, 220)
D_BAR = (60, 180, 255)
D_BAR_TRACK = (26, 31, 41)
D_GREEN = (60, 200, 140)
D_ORANGE = (255, 170, 0)
D_RED = (255, 90, 90)

# now-playing header
NOW_PLAYING_INTERVAL = 1.0  # seconds between playerctl polls
SCROLL_SPEED = 40.0         # px/s
SCROLL_PAUSE = 2.0          # seconds the text rests at the start of each pass
SCROLL_GAP = 48             # px between the end of the text and its repeat
SCROLL_FRAME = 1 / 15       # seconds per frame while scrolling


def apply_config(cfg):
    """Apply device/display/monitor/design sections of a config dict.

    Missing keys keep their current values, so partial configs merge.
    Returns the same dict for convenience.
    """
    dev = cfg.get("device", {})
    globals()["VID"] = _as_int(dev.get("vid"), VID)
    globals()["PID"] = _as_int(dev.get("pid"), PID)
    globals()["IFACE"] = _as_int(dev.get("iface"), IFACE)
    globals()["EP_OUT"] = _as_int(dev.get("ep_out"), EP_OUT)
    globals()["EP_IN"] = _as_int(dev.get("ep_in"), EP_IN)
    globals()["CHUNK"] = _as_int(dev.get("chunk"), CHUNK)
    if "width" in dev or "height" in dev:
        globals()["SIZE"] = (int(dev.get("width", SIZE[0])),
                             int(dev.get("height", SIZE[1])))

    disp = cfg.get("display", {})
    globals()["JPEG_QUALITY"] = _as_int(disp.get("jpeg_quality"), JPEG_QUALITY)
    globals()["ROTATION"] = _as_int(disp.get("rotation"), ROTATION)

    globals()["BRIGHTNESS"] = max(0, min(100, _as_int(disp.get("brightness"), BRIGHTNESS)))
    globals()["FIT"] = disp.get("fit", FIT)

    mon = cfg.get("monitor", {})
    globals()["CPU_TEMP_DEVICE"] = mon.get("cpu_device", CPU_TEMP_DEVICE)
    globals()["CPU_TEMP_LABEL"] = mon.get("cpu_label", CPU_TEMP_LABEL)
    globals()["GPU_TEMP_DEVICE"] = mon.get("gpu_device", GPU_TEMP_DEVICE)
    globals()["GPU_TEMP_LABEL"] = mon.get("gpu_label", GPU_TEMP_LABEL)
    globals()["VRAM_TOTAL_PATH"] = mon.get("vram_total_path", VRAM_TOTAL_PATH)
    globals()["VRAM_USED_PATH"] = mon.get("vram_used_path", VRAM_USED_PATH)
    globals()["METRIC_INTERVAL"] = float(mon.get("metric_interval", METRIC_INTERVAL))
    globals()["TEMP_GREEN"] = float(mon.get("temp_green", TEMP_GREEN))
    globals()["TEMP_ORANGE"] = float(mon.get("temp_orange", TEMP_ORANGE))
    globals()["_FONT"] = mon.get("font", _FONT)
    globals()["_FONT_BOLD"] = mon.get("font_bold", _FONT_BOLD)

    des = cfg.get("design", {})
    globals()["D_TITLE"] = str(des.get("title", D_TITLE))
    globals()["D_LAYOUT"] = str(des.get("layout", D_LAYOUT))
    globals()["D_NOW_PLAYING"] = bool(des.get("now_playing", D_NOW_PLAYING))
    globals()["D_CLOCK_24H"] = bool(des.get("clock_24h", D_CLOCK_24H))
    for cfg_key, glob_name in _DESIGN_KEYS.items():
        if cfg_key in des:
            current = globals()[glob_name]
            val = des[cfg_key]
            globals()[glob_name] = val if glob_name == "D_TITLE" and isinstance(val, str) else (
                bool(val) if glob_name == "D_CLOCK_24H" else _hex_rgb(val, current))

    return cfg


_DESIGN_KEYS = {
    "bg": "D_BG",
    "accent": "D_ACCENT",
    "clock_color": "D_CLOCK",
    "seconds_color": "D_SECONDS",
    "date_color": "D_DATE",
    "divider": "D_DIVIDER",
    "card_bg": "D_CARD_BG",
    "card_label": "D_CARD_LABEL",
    "muted": "D_MUTED",
    "text": "D_TEXT",
    "bar": "D_BAR",
    "bar_track": "D_BAR_TRACK",
    "green_color": "D_GREEN",
    "orange_color": "D_ORANGE",
    "red_color": "D_RED",
}


def load_config(path):
    """Load a JSON config file and apply it.

    Returns the parsed dict so callers can read run-mode defaults
    (mode/file/once/daemon/refresh).
    """
    with open(path) as f:
        cfg = json.load(f)
    return apply_config(cfg)


def _as_int(v, default):
    if v is None:
        return default
    if isinstance(v, str):
        return int(v, 0)
    return int(v)


def _hex_rgb(v, default):
    """Parse '#rrggbb' (or 'rrggbb') into an RGB tuple; bad input -> default."""
    if isinstance(v, (tuple, list)) and len(v) == 3:
        return tuple(int(c) for c in v)
    s = str(v).strip().lstrip("#")
    if len(s) == 6:
        try:
            return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            pass
    return default


# --------------------------------------------------------------------------
# HID / USB transport (identical, verified protocol)
# --------------------------------------------------------------------------

def encode_jpeg(img, quality=None):
    if quality is None:
        quality = JPEG_QUALITY
    img = img.convert("RGB")
    if img.size != SIZE:
        img = img.resize(SIZE, Image.LANCZOS)
    if BRIGHTNESS < 100:
        img = ImageEnhance.Brightness(img).enhance(BRIGHTNESS / 100)
    img = img.rotate(ROTATION)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def chunk_jpeg(jpeg):
    n = (len(jpeg) + CHUNK - 1) // CHUNK
    packets = []
    for i in range(n):
        seg = jpeg[i * CHUNK:(i + 1) * CHUNK]
        seg = seg.ljust(CHUNK, b"\x00")
        header = bytes([0x08, n if i == 0 else i, 0x00, 0x80 if i == 0 else 0x00])
        packets.append(header + seg)
    return packets


class LcdRunner:
    def __init__(self, dev):
        self.dev = dev
        self._poll_thread = None
        self._stop = threading.Event()
        self.poll_count = 0
        self.poll_errors = 0

    def claim(self):
        try:
            if self.dev.is_kernel_driver_active(IFACE):
                self.dev.detach_kernel_driver(IFACE)
        except (usb.core.USBError, NotImplementedError):
            pass
        try:
            self.dev.set_configuration()
        except usb.core.USBError:
            pass
        usb.util.claim_interface(self.dev, IFACE)

    def start_poller(self):
        self._stop.clear()
        self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._poll_thread.start()

    def _poll_loop(self):
        while not self._stop.is_set():
            try:
                self.dev.read(EP_IN, 16, timeout=1000)
                self.poll_count += 1
            except usb.core.USBError as e:
                if e.errno not in (None, 110) and "Timeout" not in str(e):
                    self.poll_errors += 1

    def stop_poller(self):
        self._stop.set()
        if self._poll_thread:
            self._poll_thread.join(timeout=2)

    def upload_frame(self, jpeg):
        for pkt in chunk_jpeg(jpeg):
            self.dev.write(EP_OUT, pkt, timeout=2000)

    def close(self):
        self.stop_poller()
        try:
            usb.util.release_interface(self.dev, IFACE)
        except Exception:
            pass
        usb.util.dispose_resources(self.dev)


# --------------------------------------------------------------------------
# Frame sources
# --------------------------------------------------------------------------

def fit_media(img):
    """Scale a picture to the panel the way FIT says."""
    img = img.convert("RGB")
    if FIT == "stretch":
        return img.resize(SIZE, Image.LANCZOS)
    if FIT == "contain":
        return ImageOps.pad(img, SIZE, Image.LANCZOS, color=D_BG)
    return ImageOps.fit(img, SIZE, Image.LANCZOS)


def message_frame(text):
    img = Image.new("RGB", SIZE, D_BG)
    ImageDraw.Draw(img).text((SIZE[0] / 2, SIZE[1] / 2), text, font=_font(20, bold=True),
                             fill=D_DATE, anchor="mm")
    return img


def test_frame():
    img = Image.new("RGB", SIZE, (0, 10, 30))
    px = img.load()
    for y in range(SIZE[1]):
        for x in range(SIZE[0]):
            px[x, y] = (
                int(255 * min(1.0, (x + y) / (SIZE[0] + SIZE[1]) * 2)),
                int(255 * x / SIZE[0]),
                int(255 * y / SIZE[1]),
            )
    return img


def stream_static(img, once):
    jpeg = encode_jpeg(img)
    yield jpeg
    while not once:
        # Panel keeps the last frame; just idle instead of busy-looping.
        time.sleep(0.5)
        yield None


def stream_gif(path, once):
    gif = Image.open(path)
    frames = []
    durations = []
    try:
        while True:
            frames.append(encode_jpeg(fit_media(gif)))
            ms = gif.info.get("duration") or 0
            durations.append(max(ms / 1000.0, 0.02))
            gif.seek(gif.tell() + 1)
    except EOFError:
        pass
    print(f"gif: {len(frames)} frames, loop={gif.info.get('loop')}")
    i = 0
    while True:
        for j in range(len(frames)):
            yield frames[j]
            time.sleep(durations[j])
            if once:
                return


def video_filter():
    w, h = SIZE
    if FIT == "stretch":
        return f"scale={w}:{h}"
    if FIT == "contain":
        return (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:-1:-1:color=0x%02x%02x%02x" % D_BG)
    return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"


def stream_video(path, once):
    loop = [] if once else ["-stream_loop", "-1"]
    cmd = ["ffmpeg", "-v", "error", "-nostdin", *loop, "-re", "-i", path, "-an",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-vf", video_filter(), "-r", "30", "-"]
    frame_bytes = SIZE[0] * SIZE[1] * 3
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=frame_bytes)
    try:
        while True:
            data = proc.stdout.read(frame_bytes)
            if len(data) < frame_bytes:
                break
            yield encode_jpeg(Image.frombuffer("RGB", SIZE, data, "raw", "RGB", 0, 1))
            if once:
                return
    finally:
        proc.kill()
        proc.wait()
    if not once:
        raise RuntimeError(f"ffmpeg could not play {path}")


# --------------------------------------------------------------------------
# System monitoring
# --------------------------------------------------------------------------

def _hwmon_input(device, label):
    root = "/sys/class/hwmon"
    try:
        for d in os.listdir(root):
            path = os.path.join(root, d, "name")
            if not os.path.isfile(path):
                continue
            if open(path).read().strip() != device:
                continue
            base = os.path.join(root, d)
            for e in os.listdir(base):
                if e.startswith("temp") and e.endswith("_input"):
                    idx = e[len("temp"):-len("_input")]
                    lab = os.path.join(base, f"temp{idx}_label")
                    if os.path.isfile(lab) and open(lab).read().strip() == label:
                        val = int(open(os.path.join(base, e)).read().strip()) / 1000.0
                        return val
    except OSError:
        pass
    return None


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _hwmon_gpu(device, label, root="/sys/class/hwmon"):
    """(temperature °C, (used GiB, total GiB)) of a GPU with a hwmon driver.

    Either part is None when unavailable. With several matching cards, such
    as a Ryzen iGPU next to a graphics card, the one with most VRAM wins.
    """
    best, best_total = (None, None), -1
    for base in sorted(glob.glob(os.path.join(root, "hwmon*"))):
        if _read(os.path.join(base, "name")) != device:
            continue
        temp = None
        for lab in glob.glob(os.path.join(base, "temp*_label")):
            if _read(lab) == label:
                value = _read(lab[:-len("_label")] + "_input")
                temp = int(value) / 1000.0 if value else None
        # amdgpu reports VRAM in bytes on the card's PCI device
        total = int(_read(os.path.join(base, "device/mem_info_vram_total")) or 0)
        used = _read(os.path.join(base, "device/mem_info_vram_used"))
        vram = (int(used) / 2**30, total / 2**30) if used and total else None
        if (temp is not None or vram) and total > best_total:
            best, best_total = (temp, vram), total
    return best


def _nvidia_gpu():
    temp = _nvidia_gpu_temp()
    return temp, _nvidia_vram_usage() if temp is not None else None


def gpu_stats(device=None, label=None):
    """(temperature, (used GiB, total GiB)) of the configured GPU."""
    device = device or GPU_TEMP_DEVICE
    if device == "nvidia":
        return _nvidia_gpu()
    if device == "auto":
        stats = _nvidia_gpu()
        return stats if stats != (None, None) else _hwmon_gpu("amdgpu", "edge")
    stats = _hwmon_gpu(device, label or GPU_TEMP_LABEL)
    return stats if stats != (None, None) else _nvidia_gpu()


def _nvidia_gpu_temp():
    """Read GPU temperature from NVIDIA driver using nvidia-smi (°C).

    Uses plain CSV (noheader) output because some nvidia-smi builds reject
    --format=json with "Format modifier is not recognized."
    """
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            # older builds may not accept the noheader modifier
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv"],
                capture_output=True, text=True, timeout=5
            )
        if result.returncode != 0:
            return None
        for line in reversed(result.stdout.splitlines()):
            line = line.strip()
            if not line or "temperature" in line:
                continue
            m = re.search(r"-?\d+(?:\.\d+)?", line)
            if m:
                return float(m.group(0))
        return None
    except (subprocess.SubprocessError, OSError, TimeoutError):
        return None


def _nvidia_vram_usage():
    """Read VRAM usage from NVIDIA driver using nvidia-smi.

    Returns (used_gib, total_gib) or None, matching the GiB units used by
    the dashboard. Plain CSV output is used for the same reason as
    _nvidia_gpu_temp(): this nvidia-smi build has no JSON formatter.
    """
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total,memory.used",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.total,memory.used",
                 "--format=csv,noheader"],
                capture_output=True, text=True, timeout=5
            )
        if result.returncode != 0:
            return None
        for line in reversed(result.stdout.splitlines()):
            line = line.strip()
            if not line or "memory" in line.lower():
                continue
            nums = re.findall(r"\d+(?:\.\d+)?", line)
            if len(nums) >= 2:
                total_mib = float(nums[0])
                used_mib = float(nums[1])
                if total_mib > 0:
                    return (used_mib / 1024.0, total_mib / 1024.0)
        return None
    except (subprocess.SubprocessError, OSError, TimeoutError):
        return None


def _font(size, bold=False):
    try:
        path = _FONT_BOLD if bold else _FONT
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def _query_now_playing():
    """Return (title, artist, art url) of the playing MPRIS player, or None."""
    try:
        result = subprocess.run(
            ["playerctl", "--all-players", "metadata", "--format",
             "{{status}}\x1f{{title}}\x1f{{artist}}\x1f{{mpris:artUrl}}"],
            capture_output=True, text=True, errors="replace", timeout=2
        )
    except (subprocess.SubprocessError, OSError):
        return None
    for line in result.stdout.splitlines():
        parts = [p.strip() for p in line.split("\x1f")]
        if len(parts) == 4 and parts[0] == "Playing" and parts[1]:
            return tuple(parts[1:])
    return None


def _load_art(url):
    """Album cover from a file:// or http(s):// URL, or None."""
    try:
        if url.startswith("file://"):
            source = urllib.parse.unquote(urllib.parse.urlparse(url).path)
        elif url.startswith(("http://", "https://")):
            with urllib.request.urlopen(url, timeout=5) as r:
                source = io.BytesIO(r.read(10 * 2**20))
        else:
            return None
        return ImageOps.fit(Image.open(source).convert("RGB"), (320, 320), Image.LANCZOS)
    except (OSError, ValueError):
        return None


def _text_font(text, size, bold=True):
    """Font for song titles: CJK text needs its own."""
    if any(ord(c) >= 0x2E80 for c in text):
        try:
            return ImageFont.truetype(_FONT_CJK, size)
        except OSError:
            pass
    return _font(size, bold)


class NowPlaying:
    """Polls the media player in a thread so rendering never waits on it."""

    def __init__(self):
        self._song = None       # (title, artist, art url)
        self._art = (None, None)    # (url, image)
        self._thread = None
        self.wanted = False     # a custom layout shows the song

    def song(self):
        if self._thread is None:
            self._song = _query_now_playing()
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        return self._song

    def text(self):
        song = self.song()
        return " - ".join(p for p in song[:2] if p) if song else None

    def art(self):
        song, (url, image) = self.song(), self._art
        return image if song and song[2] == url else None

    def fetch_art(self):
        song = self.song()
        if song and song[2] != self._art[0]:
            self._art = (song[2], _load_art(song[2]))

    def _loop(self):
        while True:
            if D_LAYOUT == "music" or self.wanted:
                self.fetch_art()
            time.sleep(NOW_PLAYING_INTERVAL)
            if D_NOW_PLAYING or D_LAYOUT == "music" or self.wanted:
                self._song = _query_now_playing()


class Header:
    """Draws the header line, scrolling it when it is wider than the panel."""

    def __init__(self):
        self.scrolling = False
        self._text = None
        self._since = 0.0

    def draw(self, img, margin, y):
        text = (_now_playing.text() if D_NOW_PLAYING else None) or D_TITLE
        now = time.monotonic()
        if text != self._text:
            self._text = text
            self._since = now

        font = _text_font(text, 17)

        d = ImageDraw.Draw(img)
        avail = img.width - 2 * margin
        width = d.textlength(text, font=font)
        # a long static title keeps its old behaviour of running off the edge
        self.scrolling = D_NOW_PLAYING and width > avail
        if not self.scrolling:
            d.text((margin, y), text, font=font, fill=D_ACCENT)
            return

        period = int(width) + SCROLL_GAP
        t = (now - self._since) % (SCROLL_PAUSE + period / SCROLL_SPEED)
        offset = int(max(0.0, t - SCROLL_PAUSE) * SCROLL_SPEED)
        # draw on a strip so the text is clipped at both margins
        strip = Image.new("RGB", (avail, 30), D_BG)
        sd = ImageDraw.Draw(strip)
        for x in (-offset, period - offset):
            if x < avail:
                sd.text((x, 0), text, font=font, fill=D_ACCENT)
        img.paste(strip, (margin, y))


_now_playing = NowPlaying()
_header = Header()


def _temp_color(c):
    if c is None:
        return D_CARD_LABEL
    if c <= TEMP_GREEN:
        return D_GREEN
    if c <= TEMP_ORANGE:
        return D_ORANGE
    return D_RED


def _bar(d, x, y, w, h, frac, color):
    d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=D_BAR_TRACK)
    frac = min(max(frac, 0.0), 1.0)
    if frac > 0:
        d.rounded_rectangle(
            (x, y, x + w * frac, y + h), radius=h // 2, fill=color
        )


def _clock_text():
    t = time.localtime()
    return (time.strftime("%H:%M" if D_CLOCK_24H else "%I:%M", t), time.strftime("%S", t),
            time.strftime("%a %d %b %Y", t))


def _value(v, unit):
    return "—" if v is None else f"{v:.0f}{unit}"


def clock_frame(state, gpu_temp):
    """Big clock, with the temperatures along the bottom."""
    _header.scrolling = False
    img = Image.new("RGB", SIZE, D_BG)
    d = ImageDraw.Draw(img)
    W, H = SIZE
    hhmm, ss, date = _clock_text()
    d.text((W / 2, 100), hhmm, font=_font(98, bold=True), fill=D_CLOCK, anchor="mm")
    # seconds as a line that fills up over the minute
    d.rectangle((30, 168, W - 30, 171), fill=D_BAR_TRACK)
    d.rectangle((30, 168, 30 + (W - 60) * int(ss) / 59, 171), fill=D_SECONDS)
    d.text((W / 2, 200), date, font=_font(21), fill=D_DATE, anchor="mm")
    for x, label, v in ((W * 0.28, "CPU", state["cpu"]), (W * 0.72, "GPU", gpu_temp)):
        d.text((x, 246), label, font=_font(13), fill=D_CARD_LABEL, anchor="mm")
        d.text((x, 272), _value(v, "°"), font=_font(30, bold=True),
               fill=_temp_color(v) if v is not None else D_MUTED, anchor="mm")
    return img


def gauges_frame(state, gpu_temp):
    """Four rings: CPU and GPU temperature, load and memory."""
    _header.scrolling = False
    k = 3   # PIL doesn't antialias arcs: draw larger, then scale down
    rings = Image.new("RGB", (SIZE[0] * k, SIZE[1] * k), D_BG)
    rd = ImageDraw.Draw(rings)
    ram = state["ram"]
    cells = [("CPU", state["cpu"], "°", _temp_color(state["cpu"])),
             ("GPU", gpu_temp, "°", _temp_color(gpu_temp)),
             ("LOAD", state["load"], "%", D_ACCENT),
             ("RAM", ram[2] * 100 if ram else None, "%", D_BAR)]
    centers = [(SIZE[0] * x, SIZE[1] * y) for y in (0.26, 0.74) for x in (0.26, 0.74)]
    r = 68
    for (cx, cy), (_, v, _, color) in zip(centers, cells):
        box = [c * k for c in (cx - r, cy - r, cx + r, cy + r)]
        rd.arc(box, 135, 405, fill=D_BAR_TRACK, width=11 * k)
        if v:
            rd.arc(box, 135, 135 + 270 * min(max(v / 100, 0), 1), fill=color, width=11 * k)
    img = rings.resize(SIZE, Image.LANCZOS)
    d = ImageDraw.Draw(img)
    for (cx, cy), (label, v, unit, _) in zip(centers, cells):
        d.text((cx, cy - 2), _value(v, unit), font=_font(32, bold=True),
               fill=D_CLOCK if v is not None else D_MUTED, anchor="mm")
        d.text((cx, cy + 50), label, font=_font(14, bold=True), fill=D_CARD_LABEL, anchor="mm")
    return img


def _shorten(d, text, font, width):
    if d.textlength(text, font=font) <= width:
        return text
    while text and d.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _draw_notes(d, x, y, k=1.0):
    """A pair of beamed notes, drawn since NotoSans has no music symbols."""
    d.polygon([(x - 34 * k, y - 48 * k), (x + 44 * k, y - 62 * k),
               (x + 44 * k, y - 42 * k), (x - 34 * k, y - 28 * k)], fill=D_ACCENT)
    for nx, ny in ((x - 34 * k, y + 46 * k), (x + 36 * k, y + 32 * k)):
        d.rectangle((nx, y - 45 * k, nx + 8 * k, ny), fill=D_ACCENT)
        d.ellipse((nx - 28 * k, ny - 13 * k, nx + 8 * k, ny + 13 * k), fill=D_ACCENT)


def music_frame(song, art):
    """Album cover filling the panel, with the song on a strip below."""
    _header.scrolling = False
    W, H = SIZE
    img = art.resize(SIZE) if art else Image.new("RGB", SIZE, D_CARD_BG)
    d = ImageDraw.Draw(img)
    top = H - 82
    if not art:
        _draw_notes(d, W // 2, top // 2)
    d.rectangle((0, top, W, H), fill=D_BG)
    d.rectangle((0, top, W, top + 2), fill=D_ACCENT)
    title, artist = song[:2]
    f = _text_font(title, 23)
    d.text((14, top + 28), _shorten(d, title, f, W - 28), font=f, fill=D_CLOCK, anchor="lm")
    f = _text_font(artist, 17, bold=False)
    d.text((14, top + 58), _shorten(d, artist, f, W - 28), font=f, fill=D_DATE, anchor="lm")
    return img


# --------------------------------------------------------------------------
# Custom layouts
#
# A layout is {"background": color, "elements": [...]}, drawn in order on a
# 320x320 grid that is scaled to the panel. Colors are '#rrggbb', a design
# color name ("accent", "text", ...) so the layout follows the palette, or
# "cpu_temp" / "gpu_temp" for green/orange/red by temperature.
# --------------------------------------------------------------------------

GRID = 320
METRICS = ("cpu", "gpu", "load", "ram", "vram")
_COMMON = {"x": 100, "y": 100, "w": 120, "h": 40, "opacity": 100, "show": "always"}
ELEMENT_DEFAULTS = {
    "text": {**_COMMON, "text": "Text", "size": 24, "bold": False,
             "align": "center", "color": "text"},
    "bar": {**_COMMON, "h": 10, "metric": "cpu", "color": "bar", "track": "bar_track"},
    "ring": {**_COMMON, "h": 120, "metric": "cpu", "color": "accent",
             "track": "bar_track", "thickness": 11},
    "box": {**_COMMON, "h": 80, "color": "card_bg", "radius": 10},
    "image": {**_COMMON, "h": 120, "file": "", "fit": "cover"},
    "art": {**_COMMON, "h": 120},
}
ELEMENT_CHOICES = {
    "show": ("always", "playing", "idle"),      # idle: no music playing
    "align": ("left", "center", "right"),
    "metric": METRICS,
    "fit": ("cover", "contain", "stretch"),
}
_SONG_FIELDS = ("header", "song", "artist")


def clean_layout(data):
    """Copy of a layout with every field present and of the right type.

    Layout files get edited and shared by hand; what can't be used becomes
    the default, so drawing never has to check.
    """
    data = data if isinstance(data, dict) else {}
    elements = []
    raw = data.get("elements")
    for el in raw if isinstance(raw, list) else ():
        kind = el.get("type") if isinstance(el, dict) else None
        if not isinstance(kind, str) or kind not in ELEMENT_DEFAULTS:
            continue
        out = {"type": kind}
        for key, default in ELEMENT_DEFAULTS[kind].items():
            val = el.get(key, default)
            if isinstance(default, bool):
                val = bool(val)
            elif isinstance(default, int):
                low, high = {"x": (-2 * GRID, 2 * GRID), "y": (-2 * GRID, 2 * GRID),
                             "opacity": (0, 100), "radius": (0, GRID)}.get(key, (1, 2 * GRID))
                try:
                    val = max(low, min(high, int(val)))
                except (TypeError, ValueError, OverflowError):
                    val = default
            else:
                val = str(val)
                if key in ELEMENT_CHOICES and val not in ELEMENT_CHOICES[key]:
                    val = default
            out[key] = val
        elements.append(out)
    return {"background": str(data.get("background", "bg")), "elements": elements}


def layout_path(name):
    return os.path.join(LAYOUT_DIR, os.path.basename(name) + ".json")


def list_layouts():
    """Names of the custom layouts."""
    try:
        files = os.listdir(LAYOUT_DIR)
    except OSError:
        return []
    names = (f[:-len(".json")] for f in files if f.endswith(".json") and f[0] != ".")
    return sorted((n for n in names if n not in BUILTIN_LAYOUTS), key=str.lower)


def read_layout(name):
    with open(layout_path(name), encoding="utf-8") as f:
        return clean_layout(json.load(f))


def save_layout(name, layout):
    """Write via a temp file: a running LCD may read it at any moment."""
    os.makedirs(LAYOUT_DIR, exist_ok=True)
    path = layout_path(name)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(layout, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(path + ".tmp", path)


_layout_cache = (None, None, None)      # (name, mtime, layout)


def _active_layout():
    """The custom layout named by D_LAYOUT, re-read when its file changes."""
    global _layout_cache
    name, seen, layout = _layout_cache
    if name != D_LAYOUT:
        seen = layout = None
    mtime = _mtime(layout_path(D_LAYOUT))
    if name != D_LAYOUT or mtime != seen:
        try:
            layout = read_layout(D_LAYOUT)
        except (OSError, ValueError) as e:      # broken edit: keep the last good one
            print(f"layout {D_LAYOUT!r} not loaded: {e}")
        _layout_cache = (D_LAYOUT, mtime, layout)
    return layout


@functools.lru_cache(maxsize=16)
def _layout_image(path, _mtime_ns, size, fit):
    """Picture scaled to size as RGBA, or None."""
    try:
        with Image.open(path) as src:
            img = src.convert("RGBA")
        if fit == "stretch":
            return img.resize(size, Image.LANCZOS)
        if fit == "contain":
            return ImageOps.pad(img, size, Image.LANCZOS, color=(0, 0, 0, 0))
        return ImageOps.fit(img, size, Image.LANCZOS)
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _layout_text(text, fields):
    """Fill in {placeholders}; a missing reading shows as a dash, unit dropped."""
    def fill(m):
        if m[1] not in fields:
            return m[0]
        val = fields[m[1]]
        return "—" if val is None else f"{val}{m[2] or ''}"
    return re.sub(r"\{(\w+)\}(°C?|%)?", fill, text)


def _layout_fields(values, ram, vram, song):
    t = time.localtime()
    clock, seconds, date = _clock_text()
    fields = {k: None if v is None else f"{v:.0f}" for k, v in values.items()}
    for key, pair in (("ram", ram), ("vram", vram)):
        fields[key + "_used"] = f"{pair[0]:.1f}" if pair else None
        fields[key + "_total"] = f"{pair[1]:.1f}" if pair else None
    title, artist = song[:2] if song else ("", "")
    fields.update(time=clock, seconds=seconds, date=date,
                  ampm=time.strftime("%p", t), weekday=time.strftime("%A", t),
                  day=time.strftime("%d", t), month=time.strftime("%B", t),
                  year=time.strftime("%Y", t), song=title, artist=artist,
                  header=" - ".join(p for p in (title, artist) if p) or D_TITLE)
    return fields


def _draw_element(img, el, box, k, color, values, fields, art):
    d = ImageDraw.Draw(img)
    x, y, w, h = box
    kind = el["type"]
    if kind == "text":
        text = _layout_text(el["text"], fields)
        font = _text_font(text, max(1, round(el["size"] * k)), el["bold"])
        anchor, tx = {"left": ("lm", x), "center": ("mm", x + w / 2),
                      "right": ("rm", x + w)}[el["align"]]
        d.text((tx, y + h / 2), _shorten(d, text.replace("\n", " "), font, w), font=font,
               fill=color(el["color"]), anchor=anchor)
    elif kind == "bar":
        d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=color(el["track"]))
        frac = min(max((values[el["metric"]] or 0) / 100, 0.0), 1.0)
        if frac > 0:
            d.rounded_rectangle((x, y, x + w * frac, y + h), radius=h // 2,
                                fill=color(el["color"]))
    elif kind == "ring":
        aa = 3      # PIL doesn't antialias arcs: draw larger, then scale down
        side = min(w, h)
        frac = min(max((values[el["metric"]] or 0) / 100, 0.0), 1.0)
        width = max(1, min(round(el["thickness"] * k * aa), side * aa // 2))
        at = (x + (w - side) // 2, y + (h - side) // 2)
        for name, sweep in (("track", 1.0), ("color", frac)):
            if sweep > 0:
                mask = Image.new("L", (side * aa, side * aa), 0)
                ImageDraw.Draw(mask).arc((0, 0, side * aa - 1, side * aa - 1),
                                         135, 135 + 270 * sweep, fill=255, width=width)
                img.paste(color(el[name]), (*at, at[0] + side, at[1] + side),
                          mask.resize((side, side), Image.LANCZOS))
    elif kind == "box":
        d.rounded_rectangle((x, y, x + w - 1, y + h - 1),
                            radius=min(round(el["radius"] * k), w // 2, h // 2),
                            fill=color(el["color"]))
    elif kind == "image":
        # relative paths are looked up next to the layout, handy for sharing
        path = os.path.join(LAYOUT_DIR, os.path.expanduser(el["file"]))
        pic = _layout_image(path, _mtime(path), (w, h), el["fit"]) if el["file"] else None
        if pic:
            img.paste(pic, (x, y), pic)
    elif kind == "art":
        if art:
            img.paste(ImageOps.fit(art, (w, h), Image.LANCZOS), (x, y))
        else:
            d.rectangle((x, y, x + w - 1, y + h - 1), fill=D_CARD_BG)
            _draw_notes(d, x + w // 2, y + h // 2, min(w, h) / 238)


def layout_wants_song(layout):
    return any(el["type"] == "art" or el["show"] != "always" or
               any("{%s}" % f in el.get("text", "") for f in _SONG_FIELDS)
               for el in layout["elements"])


def custom_frame(layout, state, gpu_temp=None, vram=None, song=None, art=None):
    """Draw a cleaned layout (see clean_layout)."""
    _header.scrolling = False
    ram = state["ram"]
    values = {"cpu": state["cpu"], "gpu": gpu_temp, "load": state["load"],
              "ram": ram[2] * 100 if ram else None,
              "vram": vram[0] / vram[1] * 100 if vram and vram[1] > 0 else None}
    fields = _layout_fields(values, ram, vram, song)

    def color(name):
        if name in ("cpu_temp", "gpu_temp"):
            return _temp_color(values[name[:3]])
        if name in _DESIGN_KEYS:
            return globals()[_DESIGN_KEYS[name]]
        return _hex_rgb(name, D_TEXT)

    sx, sy = SIZE[0] / GRID, SIZE[1] / GRID
    img = Image.new("RGB", SIZE, color(layout["background"]))
    for el in layout["elements"]:
        if el["show"] != "always" and (el["show"] == "playing") != bool(song):
            continue
        box = (round(el["x"] * sx), round(el["y"] * sy),
               max(1, round(el["w"] * sx)), max(1, round(el["h"] * sy)))
        target = img if el["opacity"] >= 100 else img.copy()
        _draw_element(target, el, box, min(sx, sy), color, values, fields, art)
        if target is not img:
            img = Image.blend(img, target, el["opacity"] / 100)
    return img


def monitor_frame(state, gpu_temp=None, vram=None):
    custom = None if D_LAYOUT in BUILTIN_LAYOUTS else _active_layout()
    _now_playing.wanted = bool(custom) and layout_wants_song(custom)
    if custom:
        song = _now_playing.song() if _now_playing.wanted else None
        return custom_frame(custom, state, gpu_temp, vram, song, _now_playing.art() if song else None)
    if D_LAYOUT == "music":
        song = _now_playing.song()
        if song:
            return music_frame(song, _now_playing.art())
        return clock_frame(state, gpu_temp)     # nothing playing
    if D_LAYOUT == "clock":
        return clock_frame(state, gpu_temp)
    if D_LAYOUT == "gauges":
        return gauges_frame(state, gpu_temp)
    img = Image.new("RGB", SIZE, D_BG)
    d = ImageDraw.Draw(img)
    W = SIZE[0]
    margin = 14

    f_clock = _font(52, bold=True)
    f_sec = _font(30, bold=True)
    f_date = _font(17)
    f_cardlab = _font(13)
    f_cardval = _font(30, bold=True)
    f_bar = _font(15, bold=True)

    # header
    _header.draw(img, margin, 8)

    # clock
    t = time.localtime()
    hhmm = time.strftime("%H:%M" if D_CLOCK_24H else "%I:%M", t)
    ss = time.strftime("%S", t)
    w = d.textlength(hhmm, font=f_clock) + d.textlength(" ", font=f_clock) + d.textlength(ss, font=f_sec)
    x0 = (W - w) // 2
    d.text((x0, 40), hhmm, font=f_clock, fill=D_CLOCK)
    x1 = x0 + d.textlength(hhmm, font=f_clock) + d.textlength(" ", font=f_clock)
    d.text((x1, 58), ss, font=f_sec, fill=D_SECONDS)

    # date
    date_txt = time.strftime("%a %d %b %Y", t)
    wdate = d.textlength(date_txt, font=f_date)
    d.text(((W - wdate) // 2, 112), date_txt, font=f_date, fill=D_DATE)

    # divider
    d.line((margin, 142, W - margin, 142), fill=D_DIVIDER)

    # stat cards: CPU / LOAD / GPU temperature
    metrics = [
        ("CPU", state["cpu"] is not None, f'{state["cpu"]:.0f}' if state["cpu"] is not None else "—", "C", _temp_color(state["cpu"])),
        ("LOAD", state["load"] is not None, f'{state["load"]:.0f}' if state["load"] is not None else "—", "%", _temp_color(state["load"])),
        ("GPU", gpu_temp is not None, f'{gpu_temp:.0f}' if gpu_temp is not None else "—", "C", _temp_color(gpu_temp)),
    ]
    gap = 8
    cw = (W - 2 * margin - (len(metrics) - 1) * gap) // len(metrics)
    ch = 74
    cy = 152
    for i, (label, ok, value, unit, color) in enumerate(metrics):
        x = margin + i * (cw + gap)
        d.rounded_rectangle((x, cy, x + cw, cy + ch), radius=10, fill=D_CARD_BG)
        d.text((x + 9, cy + 5), label, font=f_cardlab, fill=D_CARD_LABEL)
        vtxt = f"{value}{unit}" if ok else "—"
        d.text((x + 9, cy + 24), vtxt, font=f_cardval, fill=color if ok else D_MUTED)

    # usage bars below the cards, one row each: label on the left, bar on the right
    bh = 10
    label_w = 138
    bar_x = margin + label_w
    bar_w = W - 2 * margin - label_w
    row_y = 240
    row_h = 28

    rows = []
    ram = state["ram"]
    if ram is not None:
        rows.append((f"RAM  {ram[0]:.1f}/{ram[1]:.1f} GB", ram[2], D_BAR))
    if vram is not None:
        v_used, v_total = vram
        frac = min(v_used / v_total, 1.0) if v_total > 0 else 0.0
        rows.append((f"VRAM {v_used:.1f}/{v_total:.1f} GB", frac, D_BAR))

    for i, (label, frac, color) in enumerate(rows):
        y = row_y + i * row_h
        d.text((margin, y), label, font=f_bar, fill=D_TEXT)
        _bar(d, bar_x, y + 4, bar_w, bh, frac, color)

    return img


def stream_monitor(once, refresh_interval):
    import psutil
    last = {"cpu": None, "load": 0.0, "ram": None}
    gpu_temp = None
    vram = None
    last_t = 0.0
    while True:
        now = time.monotonic()
        if now - last_t >= METRIC_INTERVAL:
            last_t = now
            last["cpu"] = _hwmon_input(CPU_TEMP_DEVICE, CPU_TEMP_LABEL)
            gpu_temp, vram = gpu_stats()
            try:
                ncores = psutil.cpu_count()
                last["load"] = min(os.getloadavg()[0] / ncores * 100, 100.0)
                vm = psutil.virtual_memory()
                last["ram"] = (vm.used / 2**30, vm.total / 2**30, vm.percent / 100)
            except (OSError, AttributeError):
                pass
        img = monitor_frame(last, gpu_temp, vram)
        yield encode_jpeg(img)
        if once:
            return
        if _header.scrolling:
            spent = time.monotonic() - now
            time.sleep(max(0.0, min(refresh_interval, SCROLL_FRAME) - spent))
        else:
            time.sleep(refresh_interval)


def daemonize():
    """Detach from the terminal via double-fork + setsid (classic daemon)."""
    if os.fork() > 0:
        os._exit(0)
    os.setsid()
    if os.fork() > 0:
        os._exit(0)
    sys.stdout.flush()
    sys.stderr.flush()
    devnull = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(devnull, fd)


def parse_args():
    """Command line on top of the config file (which this also applies)."""
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--config", help="JSON config file (see config_gui.py)")
    pre_args, _ = pre.parse_known_args()
    cfg = load_config(pre_args.config) if pre_args.config else {}
    mode = cfg.get("mode")

    ap = argparse.ArgumentParser()
    ap.add_argument("--config", help="JSON config file (see config_gui.py)")
    ap.add_argument("image", nargs="?",
                    default=cfg.get("file") or None)
    ap.add_argument("--gif", action="store_true", default=mode == "gif",
                    help="treat input as animated GIF")
    ap.add_argument("--video", action="store_true", default=mode == "video",
                    help="treat input as video clip (ffmpeg)")
    ap.add_argument("--monitor", action="store_true", default=mode == "monitor",
                    help="clock + system monitoring dashboard")
    ap.add_argument("--now-playing", action="store_true",
                    help="show the playing song in the monitor header "
                         "(needs playerctl)")
    ap.add_argument("--test", action="store_true", default=mode == "test",
                    help="generated test pattern")
    ap.add_argument("--once", action=argparse.BooleanOptionalAction,
                    default=bool(cfg.get("once")),
                    help="display a single frame")
    ap.add_argument("--refresh", type=float,
                    default=float(cfg.get("refresh", 1.0)),
                    help="monitor refresh (s)")
    ap.add_argument("-d", "--daemon", action=argparse.BooleanOptionalAction,
                    default=bool(cfg.get("daemon")),
                    help="run in the background, detached from the terminal")
    args = ap.parse_args()
    if args.now_playing:
        globals()["D_NOW_PLAYING"] = True
    args.needs_file = mode in ("image", "gif", "video")
    return args


def make_source(args):
    if args.monitor:
        return "monitor", stream_monitor(args.once, args.refresh)
    if args.test:
        return "static", stream_static(test_frame(), args.once)
    if args.image is None and not (args.needs_file or args.gif or args.video):
        return "static", stream_static(test_frame(), args.once)
    if not args.image or not os.path.isfile(args.image):
        print(f"no such file: {args.image}")
        return "static", stream_static(message_frame("No file chosen"), args.once)
    if args.gif:
        return "gif", stream_gif(args.image, args.once)
    if args.video:
        return "video", stream_video(args.image, args.once)
    return "static", stream_static(fit_media(Image.open(args.image)), args.once)


def _mtime(path):
    try:
        return os.stat(path).st_mtime_ns if path else None
    except OSError:
        return None


def live_frames(args):
    """Frames from the configured source, switching when the config file changes."""
    seen = _mtime(args.config)
    while True:
        kind, source = make_source(args)
        print(f"source={kind}")
        reload = False
        for jpeg in source:
            yield jpeg
            now = _mtime(args.config)
            if now is None or now == seen:
                continue
            seen = now
            try:
                args = parse_args()
            except (OSError, ValueError) as e:     # half-written or broken: keep going as we were
                print(f"config not reloaded: {e}")
                continue
            reload = True
            break
        source.close()
        if not reload:
            return


def main():
    args = parse_args()
    if args.daemon:
        daemonize()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))   # release the panel on the way out

    dev = usb.core.find(idVendor=VID, idProduct=PID)
    if dev is None:
        sys.exit("device not found - is it claimed by a VM or detached?")

    runner = LcdRunner(dev)
    runner.claim()
    print("press Ctrl-C to stop")

    try:
        runner.start_poller()
        n = 0
        for jpeg in live_frames(args):
            if jpeg is None:
                n += 1
                if args.once:
                    break
                continue
            runner.upload_frame(jpeg)
            n += 1
    except KeyboardInterrupt:
        print("interrupted")
    finally:
        runner.close()
    print(f"frames={n} polls={runner.poll_count} poll_errors={runner.poll_errors}")


if __name__ == "__main__":
    main()
