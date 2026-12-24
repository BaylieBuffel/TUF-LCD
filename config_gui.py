#!/usr/bin/env python3
"""GUI configuration tool for tuf_lcd.py (ASUS TUF LC III 360 ARGB LCD).

Dark, data-driven desktop interface in the spirit of the IQON monitoring
UI: neon accents, layered cards, live telemetry chart and a real-time
preview of the customisable LCD dashboard. Edits a JSON config file,
then launches/stops tuf_lcd.py.

Usage:
    python3 config_gui.py [optional/path/to/config.json]
"""

import copy
import json
import os
import sys
import threading

from PySide6.QtCore import QPointF, QProcess, QRegularExpression, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRegularExpressionValidator,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import tuf_lcd
from layout_editor import LayoutEditor

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG_PATH = os.path.join(SCRIPT_DIR, "tuf_config.json")
TUF_LCD = os.path.join(SCRIPT_DIR, "tuf_lcd.py")

MODES = [
    ("Monitor dashboard", "monitor"),
    ("Static image", "image"),
    ("Animated GIF", "gif"),
    ("Video (ffmpeg)", "video"),
    ("Test pattern", "test"),
]

FILE_FILTERS = {
    "image": "Images (*.png *.jpg *.jpeg *.bmp *.webp);;All files (*)",
    "gif": "Animated GIFs (*.gif);;All files (*)",
    "video": "Videos (*.mp4 *.mkv *.webm *.avi *.mov);;All files (*)",
}

HEX_RE = QRegularExpression(r"0[xX][0-9a-fA-F]+|\d+")

# design palette order (config key -> human label)
DESIGN_ORDER = [
    ("Background", "bg"),
    ("Accent", "accent"),
    ("Clock", "clock_color"),
    ("Seconds", "seconds_color"),
    ("Date", "date_color"),
    ("Divider", "divider"),
    ("Card background", "card_bg"),
    ("Card label", "card_label"),
    ("Muted / offline", "muted"),
    ("Body text", "text"),
    ("RAM bar", "bar"),
    ("Bar track", "bar_track"),
    ("OK (green)", "green_color"),
    ("Warn (orange)", "orange_color"),
    ("Hot (red)", "red_color"),
]

DESIGN_PRESETS = {
    "Stock · TUF": {
        "bg": "#0d1016", "accent": "#ffaa00", "clock_color": "#f0f5fa",
        "seconds_color": "#3cb4ff", "date_color": "#8296aa",
        "divider": "#222936", "card_bg": "#161b24",
        "card_label": "#8296aa", "muted": "#5a6473", "text": "#c8d2dc",
        "bar": "#3cb4ff", "bar_track": "#1a1f29", "green_color": "#3cc88c",
        "orange_color": "#ffaa00", "red_color": "#ff5a5a",
    },
    "IQON · Neon": {
        "bg": "#0a0c12", "accent": "#a3e635", "clock_color": "#eef2f7",
        "seconds_color": "#22d3ee", "date_color": "#7b8494",
        "divider": "#1b2029", "card_bg": "#10141b",
        "card_label": "#7b8494", "muted": "#565e6c", "text": "#c6cdd8",
        "bar": "#a3e635", "bar_track": "#181d26", "green_color": "#baff6b",
        "orange_color": "#fbbf24", "red_color": "#f87171",
    },
    "Ember": {
        "bg": "#120d09", "accent": "#ff7847", "clock_color": "#fdf0e7",
        "seconds_color": "#ffb199", "date_color": "#9c8063",
        "divider": "#2e241b", "card_bg": "#1a1410",
        "card_label": "#9c8063", "muted": "#6e5a49", "text": "#efdfca",
        "bar": "#ff9e5e", "bar_track": "#241b13", "green_color": "#8cdb7f",
        "orange_color": "#ff7847", "red_color": "#ff5a5a",
    },
    "Arctic": {
        "bg": "#081018", "accent": "#57c7ff", "clock_color": "#eaf6ff",
        "seconds_color": "#7ce7ff", "date_color": "#6f8aa0",
        "divider": "#16242f", "card_bg": "#0d1821",
        "card_label": "#6f8aa0", "muted": "#4d6378", "text": "#cfdce8",
        "bar": "#57c7ff", "bar_track": "#16232e", "green_color": "#6fe3c0",
        "orange_color": "#fbbf24", "red_color": "#ff6b6b",
    },
    "Sunset": {
        "bg": "#14071a", "accent": "#ff5ec8", "clock_color": "#fff0fb",
        "seconds_color": "#b78cff", "date_color": "#a67fa8",
        "divider": "#2c1830", "card_bg": "#1c0f22",
        "card_label": "#a67fa8", "muted": "#7a5480", "text": "#f0dcEC",
        "bar": "#ff5ec8", "bar_track": "#291531", "green_color": "#8ce99a",
        "orange_color": "#ffc36b", "red_color": "#ff6b6b",
    },
}

# sample state, GPU temperature and VRAM for the previews
PREVIEW_READINGS = ({"cpu": 57.0, "load": 31.0, "ram": (9.4, 32.0, 0.29)}, 46.0, (6.2, 12.0))

STYLESHEET = r"""
* { font-family: "Inter", "Noto Sans", "Segoe UI", "DejaVu Sans", sans-serif; }
QMainWindow, QWidget#page { background: #0b0d11; }
QWidget#sidebar { background: #0e1014; border-right: 1px solid #1b2029; }
QLabel[rule="brand"] { color: #0b0d11; font-weight: 800; font-size: 13px;
                       background: #a3e635; padding: 4px 8px; border-radius: 6px; }
QLabel[rule="brandsub"] { color: #97a0b0; font-size: 10px; letter-spacing: 2px; }
QLabel[rule="pageTitle"] { color: #e8ecf2; font-size: 19px; font-weight: 700; }
QLabel[rule="pageSub"]   { color: #97a0b0; font-size: 12px; }
QLabel[rule="cardTitle"] { color: #e8ecf2; font-size: 13px; font-weight: 600; }
QLabel[rule="muted"]     { color: #7a8394; font-size: 11px; }
QLabel[rule="big"]       { color: #e8ecf2; font-size: 30px; font-weight: 700; }
QLabel[rule="unit"]      { color: #7a8394; font-size: 13px; font-weight: 600; }
QLabel[rule="datum"]     { color: #c6cdd8; font-size: 12px; }
QLabel[rule="hexval"]    { color: #7a8394; font-family: "Geist Mono", "JetBrains Mono",
                           "DejaVu Sans Mono", monospace; font-size: 11px; }
QFrame[rule="card"] { background: #12151b; border: 1px solid #1d222c;
                      border-radius: 14px; }
QFrame[rule="line"] { background: #1d222c; border: none; max-height: 1px; }
QFrame#console { background: #090b0f; border: 1px solid #1d222c;
                 border-radius: 10px; }
QPushButton { background: #171b23; color: #c6cdd8; border: 1px solid #232a38;
              border-radius: 9px; padding: 7px 14px; }
QPushButton:hover { background: #1d222c; border-color: #2f3a4d; }
QPushButton:pressed { background: #14171e; }
QPushButton:disabled { color: #565e6c; background: #14171e; border-color: #1b2029; }
QPushButton#accent { background: #a3e635; color: #0b0d11; font-weight: 700;
                     border: 1px solid #a3e635; padding: 8px 18px; }
QPushButton#accent:hover { background: #b4f44a; }
QPushButton#accent:disabled { background: #39411f; color: #6a7350; border-color: #39411f; }
QPushButton#danger { background: #1c1115; color: #ff6b6b; border: 1px solid #4a2730; }
QPushButton#danger:hover { background: #2a151b; }
QPushButton#ghost { background: transparent; color: #97a0b0; border: 1px solid #232a38; }
QPushButton#ghost:hover { color: #c6cdd8; border-color: #2f3a4d; background: #14171e; }
QPushButton#nav { background: transparent; color: #97a0b0; border: none;
                  border-left: 3px solid transparent; border-radius: 0;
                  text-align: left; padding: 9px 14px 9px 16px; font-size: 13px; }
QPushButton#nav:hover { color: #e8ecf2; background: #13161c; }
QPushButton#nav:checked { color: #a3e635; background: rgba(163, 230, 53, 0.08);
                          border-left: 3px solid #a3e635; font-weight: 600; }
QPushButton#swatch { border: 1px solid #2c3442; border-radius: 6px; }
QPushButton#chip { border: 1px solid #232a38; border-radius: 10px;
                   padding: 4px 12px; font-size: 11px; font-weight: 600;
                   letter-spacing: 1px; }
QPushButton#chip[state="idle"] { background: #171b23; color: #7a8394; border-color: #232a38; }
QPushButton#chip[state="online"] { background: rgba(163, 230, 53, 0.10); color: #a3e635;
                                   border-color: rgba(163, 230, 53, 0.35); }
QPushButton#chip[state="running"] { background: rgba(35, 190, 255, 0.10); color: #57c7ff;
                                    border-color: rgba(35, 190, 255, 0.35); }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { background: #0e1116; color: #e8ecf2;
    border: 1px solid #232a38; border-radius: 8px; padding: 6px 9px; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #a3e635; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: #12151b; color: #e8ecf2;
    border: 1px solid #232a38; selection-background-color: rgba(163,230,53,0.15);
    selection-color: #a3e635; }
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
    background: #171b23; border: none; width: 16px; border-radius: 4px; }
QCheckBox { color: #c6cdd8; spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #2c3442;
    border-radius: 5px; background: #0e1116; }
QCheckBox::indicator:hover { border-color: #a3e635; }
QCheckBox::indicator:checked { background: #a3e635; border-color: #a3e635; }
QCheckBox::indicator:checked:hover { background: #b4f44a; }
QPlainTextEdit#consoleEdit { background: #090b0f; color: #9fe35c; border: none;
    font-family: "Geist Mono", "JetBrains Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px; selection-background-color: rgba(163,230,53,0.2); }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QSplitter::handle { background: #1d222c; }
QToolTip { background: #12151b; color: #e8ecf2; border: 1px solid #232a38; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #262d3a; border-radius: 5px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #333c4d; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #262d3a; border-radius: 5px; min-width: 24px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
"""


def _rgb_hex(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


def default_config():
    return {
        "mode": "monitor",
        "file": "",
        "once": False,
        "daemon": False,
        "refresh": 1.0,
        "device": {
            "vid": tuf_lcd.VID, "pid": tuf_lcd.PID, "iface": tuf_lcd.IFACE,
            "ep_out": tuf_lcd.EP_OUT, "ep_in": tuf_lcd.EP_IN,
            "chunk": tuf_lcd.CHUNK, "width": tuf_lcd.SIZE[0],
            "height": tuf_lcd.SIZE[1],
        },
        "display": {
            "jpeg_quality": tuf_lcd.JPEG_QUALITY,
            "rotation": tuf_lcd.ROTATION,
        },
        "monitor": {
            "cpu_device": tuf_lcd.CPU_TEMP_DEVICE,
            "cpu_label": tuf_lcd.CPU_TEMP_LABEL,
            "gpu_device": tuf_lcd.GPU_TEMP_DEVICE,
            "gpu_label": tuf_lcd.GPU_TEMP_LABEL,
            "metric_interval": tuf_lcd.METRIC_INTERVAL,
            "temp_green": tuf_lcd.TEMP_GREEN,
            "temp_orange": tuf_lcd.TEMP_ORANGE,
            "font": tuf_lcd._FONT, "font_bold": tuf_lcd._FONT_BOLD,
        },
        "design": {
            "title": tuf_lcd.D_TITLE,
            "layout": tuf_lcd.D_LAYOUT,
            "now_playing": tuf_lcd.D_NOW_PLAYING,
            "clock_24h": tuf_lcd.D_CLOCK_24H,
            **{k: _rgb_hex(getattr(tuf_lcd, _DESIGN_GLOB[k]))
               for _, k in DESIGN_ORDER},
        },
    }


_DESIGN_GLOB = {  # design config key -> module global name
    "bg": "D_BG", "accent": "D_ACCENT", "clock_color": "D_CLOCK",
    "seconds_color": "D_SECONDS", "date_color": "D_DATE",
    "divider": "D_DIVIDER", "card_bg": "D_CARD_BG",
    "card_label": "D_CARD_LABEL", "muted": "D_MUTED", "text": "D_TEXT",
    "bar": "D_BAR", "bar_track": "D_BAR_TRACK", "green_color": "D_GREEN",
    "orange_color": "D_ORANGE", "red_color": "D_RED",
}

_BASE_DEFAULTS = default_config()


def default_config_copy():
    return copy.deepcopy(_BASE_DEFAULTS)


def merge_config(cfg):
    base = default_config_copy()
    for key, val in base.items():
        if isinstance(val, dict):
            cfg.setdefault(key, {})
            for k2, v2 in val.items():
                cfg[key].setdefault(k2, v2)
        else:
            cfg.setdefault(key, val)
    return cfg


def parse_int(text):
    return int(text, 0)


def hex_line_edit():
    le = QLineEdit()
    le.setValidator(QRegularExpressionValidator(HEX_RE, le))
    return le


def _qcolor(hexstr):
    return QColor(hexstr) if QColor(hexstr).isValid() else QColor("#12151b")


# ---------------------------------------------------------------------------
# Sparkline — live telemetry chart (IQON-style dynamic data viz)
# ---------------------------------------------------------------------------

class Sparkline(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._values = []
        self._min = 0.0
        self._max = 100.0
        self.setMinimumHeight(70)

    def set_data(self, values):
        self._values = list(values[-80:])
        if self._values:
            self._min = min(self._values)
            self._max = max(self._values)
            if self._max - self._min < 1.0:
                self._max = self._min + 1.0
        self.update()

    def paintEvent(self, _event):
        if not self._values:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        if w < 20 or h < 20:
            return

        pad = 4
        span = self._max - self._min
        pts = []
        n = len(self._values)
        for i, v in enumerate(self._values):
            x = pad + i * (w - 2 * pad) / max(1, n - 1)
            y = h - pad - (v - self._min) / span * (h - 2 * pad)
            pts.append((x, y))

        for gy in (0.25, 0.5, 0.75):
            p.setPen(QPen(QColor(255, 255, 255, 14), 1))
            p.drawLine(pad, h * gy, w - pad, h * gy)

        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, QColor(163, 230, 53, 70))
        grad.setColorAt(1.0, QColor(163, 230, 53, 0))
        p.setBrush(grad)
        p.setPen(Qt.NoPen)
        poly = [QPointF(pts[0][0], h - pad)] + [QPointF(x, y) for x, y in pts] \
            + [QPointF(pts[-1][0], h - pad)]
        p.drawPolygon(poly)

        line_pts = [QPointF(x, y) for x, y in pts]
        p.setPen(QPen(QColor(163, 230, 53, 60), 5, Qt.SolidLine,
                      Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(line_pts)
        p.setPen(QPen(QColor(163, 230, 53), 2, Qt.SolidLine,
                      Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(line_pts)

        last_x, last_y = pts[-1]
        p.setBrush(QColor(163, 230, 53))
        p.setPen(Qt.NoPen)
        p.drawEllipse((last_x - 3), (last_y - 3), 6, 6)
        p.end()


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, config_path=None):
        super().__init__()
        self.setWindowTitle("AIO Cooler Studio")
        self.resize(1080, 720)
        self.setMinimumSize(940, 620)
        self.config_path = config_path or DEFAULT_CONFIG_PATH
        self.proc = None
        self._running = False
        self._suppress = False
        self._gpu_temp = None
        self._gpu_thread = None
        self.active_layout = tuf_lcd.D_LAYOUT

        central = QWidget()
        central.setObjectName("page")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_sidebar())
        root.addWidget(self._build_content(), stretch=1)

        self._timers = [
            QTimer(self),   # telemetry
            QTimer(self),   # LCD preview
            QTimer(self),   # device probe / chip
        ]
        self._timers[0].setInterval(1000)
        self._timers[1].setInterval(1000)
        self._timers[2].setInterval(1500)
        for t in self._timers:
            t.timeout.connect(self._tick)
        self._timers[0].start()
        self._timers[1].start()
        self._timers[2].start()

        if os.path.isfile(self.config_path):
            self.load(self.config_path)
        else:
            self.apply_config(default_config_copy())

    # ------------------------------------------------------------- chrome

    def _build_sidebar(self):
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(196)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(16, 20, 12, 16)
        lay.setSpacing(4)

        brand = QLabel("AIO")
        brand.setProperty("rule", "brand")
        brand.setFixedWidth(48)
        brand.setAlignment(Qt.AlignCenter)
        sub = QLabel("COOLER STUDIO")
        sub.setProperty("rule", "brandsub")
        lay.addWidget(brand)
        lay.addSpacing(2)
        lay.addWidget(sub)
        lay.addSpacing(22)

        self.nav_buttons = []
        self.stack = QStackedWidget()
        self.pages = [
            ("Overview", "◎", self._overview_page()),
            ("Design", "❖", self._design_page()),
            ("Layouts", "▦", self._layouts_page()),
            ("Display", "◫", self._display_page()),
            ("Monitor", "⌁", self._monitor_page()),
            ("Device", "⊕", self._device_page()),
        ]
        first = True
        for i, (name, glyph, page) in enumerate(self.pages):
            b = QPushButton(f"  {glyph}  {name}")
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setChecked(first)
            first = False
            b.clicked.connect(lambda _=False, k=i: self._select_page(k))
            lay.addWidget(b)
            self.nav_buttons.append(b)
            self.stack.addWidget(page)

        lay.addStretch(1)
        info = QLabel("tuf_lcd.py · USB LCD\n320×320 · chunked JPEG")
        info.setProperty("rule", "muted")
        info.setWordWrap(True)
        lay.addWidget(info)
        return side

    def _build_content(self):
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(26, 22, 26, 18)
        lay.setSpacing(14)

        # header
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.page_title = QLabel("Overview")
        self.page_title.setProperty("rule", "pageTitle")
        self.page_sub = QLabel("Run profile & live telemetry of the cooler host")
        self.page_sub.setProperty("rule", "pageSub")
        titles.addWidget(self.page_title)
        titles.addWidget(self.page_sub)
        header.addLayout(titles)
        header.addStretch(1)

        self.btn_launch = QPushButton("⚡  LAUNCH")
        self.btn_launch.setObjectName("accent")
        self.btn_stop = QPushButton("■ STOP")
        self.btn_stop.setObjectName("danger")
        self.btn_stop.setEnabled(False)
        header.addWidget(self.btn_launch)
        header.addWidget(self.btn_stop)
        lay.addLayout(header)

        lay.addWidget(self.stack, stretch=1)

        line = QFrame()
        line.setProperty("rule", "line")
        line.setFixedHeight(1)
        lay.addWidget(line)

        self.console_frame = self._build_console()
        lay.addWidget(self.console_frame)

        foot = QHBoxLayout()
        self.chip = QPushButton("●  IDLE")
        self.chip.setObjectName("chip")
        self.chip.setProperty("state", "idle")
        self.chip.setCursor(Qt.ArrowCursor)
        self.chip.setFlat(True)
        foot.addWidget(self.chip)
        foot.addStretch(1)
        self.btn_load = QPushButton("Load…")
        self.btn_load.setObjectName("ghost")
        self.btn_save = QPushButton("Save")
        self.btn_save.setObjectName("ghost")
        self.btn_save_as = QPushButton("Save As…")
        self.btn_save_as.setObjectName("ghost")
        for b in (self.btn_load, self.btn_save, self.btn_save_as):
            foot.addWidget(b)
        lay.addLayout(foot)

        self.btn_launch.clicked.connect(self.launch)
        self.btn_stop.clicked.connect(self.stop)
        self.btn_load.clicked.connect(self.load_dialog)
        self.btn_save.clicked.connect(self.save)
        self.btn_save_as.clicked.connect(self.save_as)
        return content

    def _build_console(self):
        frame = QFrame()
        frame.setObjectName("console")
        v = QVBoxLayout(frame)
        v.setContentsMargins(10, 8, 10, 8)
        head = QHBoxLayout()
        tag = QLabel("● OUTPUT — tuf_lcd.py")
        tag.setProperty("rule", "muted")
        head.addWidget(tag)
        head.addStretch(1)
        self.console = QPlainTextEdit()
        self.console.setObjectName("consoleEdit")
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(2000)
        self.console.setPlaceholderText("Run output appears here…")
        self.console.setFixedHeight(120)
        v.addLayout(head)
        v.addWidget(self.console)
        return frame

    @staticmethod
    def _card(title=None, subtitle=None):
        frame = QFrame()
        frame.setProperty("rule", "card")
        v = QVBoxLayout(frame)
        v.setContentsMargins(16, 14, 16, 16)
        v.setSpacing(10)
        if title:
            t = QLabel(title)
            t.setProperty("rule", "cardTitle")
            v.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setProperty("rule", "muted")
            s.setWordWrap(True)
            v.addWidget(s)
        return frame, v

    def _scroll_page(self, widget, fill=True):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        if fill:
            scroll.setFrameShape(QFrame.NoFrame)
            widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        else:
            widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        scroll.setWidget(widget)
        return scroll

    # --------------------------------------------------------------- pages

    def _overview_page(self):
        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(16)

        # left: run profile
        card, v = self._card("Run profile", "What the LCD should show right now.")
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.mode = QComboBox()
        for label, key in MODES:
            self.mode.addItem(label, key)
        form.addRow("Mode", self.mode)

        file_row = QHBoxLayout()
        file_row.setSpacing(8)
        self.file = QLineEdit()
        self.file.setPlaceholderText("path to image / gif / video")
        self.btn_browse = QPushButton("…")
        self.btn_browse.setFixedWidth(38)
        file_row.addWidget(self.file, stretch=1)
        file_row.addWidget(self.btn_browse)
        form.addRow("Media file", file_row)

        self.once = QCheckBox("Send one frame, then exit")
        self.daemon = QCheckBox("Detach to background on launch")
        self.refresh = QDoubleSpinBox()
        self.refresh.setRange(0.05, 60.0)
        self.refresh.setSingleStep(0.1)
        self.refresh.setSuffix(" s")
        form.addRow("Monitor refresh", self.refresh)
        form.addRow("", self.once)
        form.addRow("", self.daemon)
        v.addLayout(form)
        v.addWidget(self._hint("Everything here is stored in a JSON config and\n"
                               "applied when you hit LAUNCH (or run tuf_lcd.py --config)."))
        h.addWidget(card, stretch=3)

        # right: telemetry
        tcard, tv = self._card("Live telemetry", "Sensors of this host, sampled every second.")
        tv.addStretch(0)
        self.temp_big = QLabel("—")
        self.temp_big.setProperty("rule", "big")
        self.temp_unit = QLabel("°C")
        self.temp_unit.setProperty("rule", "unit")
        big_row = QHBoxLayout()
        big_row.setSpacing(6)
        big_row.addWidget(self.temp_big)
        big_row.addWidget(self.temp_unit, alignment=Qt.AlignBottom)
        big_row.addStretch(1)
        tv.addLayout(big_row)

        self.spark = Sparkline()
        self.spark.setFixedHeight(84)
        tv.addWidget(self.spark)

        self.metric_grid = QGridLayout()
        self.metric_grid.setHorizontalSpacing(18)
        self.metric_grid.setVerticalSpacing(4)
        self.metric_labels = {}
        for i, (label, key) in enumerate((
                ("GPU", "gpu"), ("LOAD", "load"), ("RAM", "ram"))):
            top = QLabel(label)
            top.setProperty("rule", "muted")
            top.setAlignment(Qt.AlignRight)
            val = QLabel("—")
            val.setProperty("rule", "datum")
            val.setAlignment(Qt.AlignRight)
            self.metric_labels[key] = val
            self.metric_grid.addWidget(top, i, 0)
            self.metric_grid.addWidget(val, i, 1)
        tv.addLayout(self.metric_grid)

        dev_row = QHBoxLayout()
        dev_row.addWidget(QLabel("DEVICE"))
        dv = QLabel("—")
        dv.setProperty("rule", "datum")
        dv.setObjectName("deviceReadout")
        dev_row.addWidget(dv)
        dev_row.addStretch(1)
        tv.addLayout(dev_row)
        self.device_readout = dv

        h.addWidget(tcard, stretch=2)

        self.mode.currentIndexChanged.connect(self._changed)
        self.mode.currentIndexChanged.connect(lambda _=0: self._mode_changed())
        self.file.textChanged.connect(self._changed)
        self.once.toggled.connect(self._changed)
        self.daemon.toggled.connect(self._changed)
        self.refresh.valueChanged.connect(self._changed)
        self.btn_browse.clicked.connect(self._browse_file)
        self._mode_changed()
        return self._scroll_page(page)

    def _design_page(self):
        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(16)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(16)

        card, v = self._card("Dashboard look", "Title, clock style and every colour drawn on the LCD.")
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.title = QLineEdit()
        form.addRow("Header title", self.title)
        self.now_playing = QCheckBox("Show playing song in header")
        self.now_playing.setToolTip(
            "Artist and song from any MPRIS player (needs playerctl).\n"
            "Long names scroll; the title above shows when nothing plays.")
        form.addRow("", self.now_playing)
        self.clock_24h = QCheckBox("24-hour clock")
        form.addRow("", self.clock_24h)
        v.addLayout(form)
        v.addWidget(self._hint("The preview renders the exact monitor dashboard\nusing your settings — pick a palette below."))
        lv.addWidget(card)

        preset_card, pv = self._card("Palettes", "One-click design presets.")
        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        self.preset_btns = []
        for name in DESIGN_PRESETS:
            b = QPushButton(name)
            b.setObjectName("ghost")
            b.clicked.connect(lambda _=False, n=name: self._apply_preset(n))
            preset_row.addWidget(b)
            self.preset_btns.append(b)
        preset_row.addStretch(1)
        pv.addLayout(preset_row)
        lv.addWidget(preset_card)

        color_card, cv = self._card("Colours", "Click a swatch to change it.")
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(7)
        self.color_btns = {}
        self.color_labels = {}
        for i, (label, key) in enumerate(DESIGN_ORDER):
            lbl = QLabel(label)
            lbl.setProperty("rule", "muted")
            grid.addWidget(lbl, i, 0)
            btn = QPushButton()
            btn.setObjectName("swatch")
            btn.setFixedSize(46, 22)
            btn.clicked.connect(lambda _=False, k=key: self._pick_color(k))
            grid.addWidget(btn, i, 1)
            hexlbl = QLabel()
            hexlbl.setProperty("rule", "hexval")
            grid.addWidget(hexlbl, i, 2)
            self.color_btns[key] = btn
            self.color_labels[key] = hexlbl
        grid.setColumnStretch(3, 1)
        cv.addLayout(grid)
        lv.addWidget(color_card)

        cscroll = QScrollArea()
        cscroll.setWidgetResizable(True)
        cscroll.setFrameShape(QFrame.NoFrame)
        left.setMinimumWidth(420)
        cscroll.setWidget(left)
        h.addWidget(cscroll, stretch=1)

        # right: preview
        pcard, pv = self._card("Live preview", "Rendered with the current design.")
        self.preview = QLabel("rendering…")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedSize(324, 324)
        self.preview.setStyleSheet(
            "background:#050608; border:1px solid #1d222c; border-radius:10px;")
        pv.addStretch(1)
        pv.addWidget(self.preview, alignment=Qt.AlignCenter)
        pv.addStretch(1)
        h.addWidget(pcard, stretch=1)

        self.title.textChanged.connect(self._changed)
        self.now_playing.toggled.connect(self._changed)
        self.clock_24h.toggled.connect(self._changed)
        return self._scroll_page(page, fill=False)

    def _layouts_page(self):
        self.layouts = LayoutEditor(DESIGN_ORDER, self._render_layout, self._layout_color)
        self.layouts.use.connect(lambda name: self._set_layout(name, monitor=True))
        self.layouts.renamed.connect(
            lambda old, new: self.active_layout == old and self._set_layout(new))
        self.layouts.deleted.connect(
            lambda name: self.active_layout == name and self._set_layout("dashboard"))
        return self.layouts

    def _layout_color(self, key):
        if key in self.color_btns:
            return self._swatch(key)
        return self._swatch("green_color")      # by temperature

    def _render_layout(self, name, layout, playing):
        try:
            cfg = self.collect_config()
        except ValueError:
            return None
        if layout is None:
            cfg["design"]["layout"] = name
        tuf_lcd.apply_config(cfg)
        if layout is None and name != "music":
            return tuf_lcd.monitor_frame(*PREVIEW_READINGS)
        song = art = None
        if playing:
            tuf_lcd._now_playing.wanted = True
            song = tuf_lcd._now_playing.song()
            art = tuf_lcd._now_playing.art()
            song = song or ("Song title", "Artist", "")
        if layout is not None:
            return tuf_lcd.custom_frame(layout, *PREVIEW_READINGS, song, art)
        if song:
            return tuf_lcd.music_frame(song, art)
        return tuf_lcd.clock_frame(*PREVIEW_READINGS[:2])

    def _set_layout(self, name, monitor=False):
        """Switch the LCD to a layout, leaving other unsaved settings alone."""
        self.layouts.flush()
        previous, self.active_layout = self.active_layout, name
        if monitor:
            self.mode.setCurrentIndex(self.mode.findData("monitor"))
        if os.path.isfile(self.config_path):
            try:
                with open(self.config_path) as f:
                    cfg = json.load(f)
                cfg.setdefault("design", {})["layout"] = name
                if monitor:
                    cfg["mode"] = "monitor"
                self._write_config(self.config_path, cfg)
            except (OSError, ValueError, AttributeError, TypeError) as e:
                self.active_layout = previous
                QMessageBox.warning(self, "Couldn't switch layout", f"{self.config_path}\n{e}")
                return
        elif not self.save():
            self.active_layout = previous
            return
        self.layouts.set_active(name)
        self.append_log(f"layout: {name}")
        self._changed()

    @staticmethod
    def _write_config(path, cfg):
        with open(path, "w") as f:
            json.dump(cfg, f, indent=2)
            f.write("\n")

    def closeEvent(self, event):
        self.layouts.flush()
        super().closeEvent(event)

    def _display_page(self):
        page = QWidget()
        outer = QHBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        card, v = self._card("Encoding", "JPEG upload & orientation options.")
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.quality = QSpinBox()
        self.quality.setRange(1, 100)
        form.addRow("JPEG quality", self.quality)
        self.rotation = QComboBox()
        for deg in (0, 90, 180, 270):
            self.rotation.addItem(f"{deg}°", deg)
        form.addRow("Rotation", self.rotation)
        v.addLayout(form)
        v.addWidget(self._hint("Rotating 180° matches the stock driver orientation.\n"
                               "Lower quality = smaller USB transfers; 90 is a good balance."))
        card.setMaximumWidth(460)
        outer.addWidget(card)
        outer.addStretch(1)
        self._register_change([self.quality, self.rotation])
        return self._scroll_page(page)

    def _monitor_page(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(16)

        card1, v1 = self._card("Sensors (hwmon)", "Linux hwmon device + label per sensor.")
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.cpu_device = QLineEdit()
        self.cpu_label = QLineEdit()
        self.gpu_device = QLineEdit()
        self.gpu_label = QLineEdit()
        form.addRow("CPU device", self.cpu_device)
        form.addRow("CPU label", self.cpu_label)
        form.addRow("GPU device", self.gpu_device)
        form.addRow("GPU label", self.gpu_label)
        v1.addLayout(form)
        v1.addWidget(self._hint(
            "GPU device: auto, nvidia or amdgpu. The GPU label only matters for amdgpu."))
        outer.addWidget(card1)

        row = QHBoxLayout()
        row.setSpacing(16)
        card2, v2 = self._card("Thresholds", "Temperature colour steps (°C).")
        f2 = QFormLayout()
        f2.setSpacing(10)
        f2.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.temp_green = QDoubleSpinBox()
        self.temp_green.setRange(-50, 150)
        self.temp_orange = QDoubleSpinBox()
        self.temp_orange.setRange(-50, 150)
        f2.addRow("Green ≤", self.temp_green)
        f2.addRow("Orange ≤", self.temp_orange)
        v2.addLayout(f2)
        card2.setMaximumWidth(300)
        row.addWidget(card2)

        card3, v3 = self._card("Sampling & fonts", "")
        f3 = QFormLayout()
        f3.setSpacing(10)
        f3.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.metric_interval = QDoubleSpinBox()
        self.metric_interval.setRange(0.2, 60.0)
        self.metric_interval.setSingleStep(0.5)
        self.metric_interval.setSuffix(" s")
        f3.addRow("Interval", self.metric_interval)
        for attr in ("font", "font_bold"):
            row_w = QHBoxLayout()
            row_w.setSpacing(8)
            le = QLineEdit()
            b = QPushButton("…")
            b.setFixedWidth(38)
            b.clicked.connect(lambda _=False, a=attr: self._browse_font(a))
            row_w.addWidget(le, stretch=1)
            row_w.addWidget(b)
            setattr(self, attr, le)
            f3.addRow("Bold font" if attr == "font_bold" else "Regular font", row_w)
        v3.addLayout(f3)
        card3.setMaximumWidth(420)
        row.addWidget(card3)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)

        self._register_change([self.cpu_device, self.cpu_label, self.gpu_device,
                               self.gpu_label, self.temp_green, self.temp_orange,
                               self.metric_interval, self.font, self.font_bold])
        return self._scroll_page(page)

    def _device_page(self):
        page = QWidget()
        outer = QHBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        card, v = self._card("USB device", "Interface endpoints of the LCD over HID.")
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.vid = hex_line_edit()
        self.pid = hex_line_edit()
        self.ep_out = hex_line_edit()
        self.ep_in = hex_line_edit()
        self.iface = QSpinBox()
        self.iface.setRange(0, 32)
        self.chunk = QSpinBox()
        self.chunk.setRange(64, 65536)
        self.width = QSpinBox()
        self.width.setRange(16, 2048)
        self.height = QSpinBox()
        self.height.setRange(16, 2048)
        for label, w in (("Vendor ID", self.vid), ("Product ID", self.pid),
                         ("Interface", self.iface), ("OUT endpoint", self.ep_out),
                         ("IN endpoint", self.ep_in), ("Chunk size (B)", self.chunk)):
            form.addRow(label, w)
        size_row = QHBoxLayout()
        size_row.setSpacing(8)
        size_row.addWidget(self.width)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.height)
        size_row.addStretch(1)
        form.addRow("LCD size", size_row)
        v.addLayout(form)
        v.addWidget(self._hint("Defaults target the ASUS TUF GAMING LC III 360 ARGB\n"
                               "(0x0B05 / 0x1C7B). Only change these if you know the\n"
                               "device speaks the same chunked-JPEG protocol."))
        card.setMaximumWidth(460)
        outer.addWidget(card)
        outer.addStretch(1)
        self._register_change([self.vid, self.pid, self.ep_out, self.ep_in,
                               self.iface, self.chunk, self.width, self.height])
        return self._scroll_page(page)

    def _hint(self, text):
        lbl = QLabel(text)
        lbl.setProperty("rule", "muted")
        lbl.setWordWrap(True)
        return lbl

    def _register_change(self, widgets):
        for w in widgets:
            if isinstance(w, QLineEdit):
                w.textChanged.connect(self._changed)
            elif isinstance(w, (QComboBox,)):
                w.currentIndexChanged.connect(lambda _=0: self._changed())
            else:
                w.valueChanged.connect(lambda _=0: self._changed())

    # --------------------------------------------------------------- helpers

    def _select_page(self, index):
        for i, b in enumerate(self.nav_buttons):
            b.setChecked(i == index)
        self.stack.setCurrentIndex(index)
        titles = [("Overview", "Run profile & live telemetry of the cooler host"),
                  ("Design", "Dashboard look — colours, title, clock, live preview"),
                  ("Layouts", "Pick what the monitor screen shows, or build your own"),
                  ("Display", "JPEG encoding & orientation"),
                  ("Monitor", "Sensor sources, thresholds and fonts"),
                  ("Device", "USB interface & transfer parameters")]
        self.page_title.setText(titles[index][0])
        self.page_sub.setText(titles[index][1])
        editing = self.stack.currentWidget() is self.layouts
        self.console_frame.setVisible(not editing)      # the editor needs the room
        if editing:
            self.layouts.refresh()

    def _browse_file(self):
        mode = self.mode.currentData()
        start = self.file.text() or SCRIPT_DIR
        path, _ = QFileDialog.getOpenFileName(
            self, "Select media file", start,
            FILE_FILTERS.get(mode, "All files (*)"))
        if path:
            self.file.setText(path)

    def _browse_font(self, attr):
        le = getattr(self, attr)
        start = le.text() or "/usr/share/fonts"
        path, _ = QFileDialog.getOpenFileName(
            self, "Select font", start, "Fonts (*.ttf *.otf);;All files (*)")
        if path:
            le.setText(path)

    def _mode_changed(self):
        try:
            mode = self.mode.currentData()
        except AttributeError:
            return
        has_file = mode in ("image", "gif", "video")
        self.file.setEnabled(has_file)
        self.btn_browse.setEnabled(has_file)
        self.refresh.setEnabled(mode == "monitor")

    def _apply_preset(self, name):
        for key, hexstr in DESIGN_PRESETS[name].items():
            self._set_swatch(key, hexstr)
        self.append_log(f"palette applied: {name}")
        self._changed()

    def _pick_color(self, key):
        color = QColorDialog.getColor(_qcolor(self._swatch(key)), self,
                                      f"Choose {key}")
        if color.isValid():
            self._set_swatch(key, "#%02x%02x%02x" % (color.red(), color.green(),
                                                     color.blue()))

    def _swatch(self, key):
        return self.color_btns[key].property("hex") or "#12151b"

    def _set_swatch(self, key, hexstr):
        btn = self.color_btns[key]
        btn.setProperty("hex", hexstr)
        btn.setStyleSheet(
            f"QPushButton#swatch {{ background:{hexstr}; border:1px solid #2c3442; }}")
        self.color_labels[key].setText(hexstr)

    # ------------------------------------------------------------ config io

    def collect_config(self):
        try:
            vid = parse_int(self.vid.text())
            pid = parse_int(self.pid.text())
            ep_out = parse_int(self.ep_out.text())
            ep_in = parse_int(self.ep_in.text())
        except ValueError:
            raise ValueError("Device IDs / endpoints must be hex (0x…) or decimal")
        return {
            "mode": self.mode.currentData(),
            "file": self.file.text().strip(),
            "once": self.once.isChecked(),
            "daemon": self.daemon.isChecked(),
            "refresh": self.refresh.value(),
            "device": {
                "vid": vid, "pid": pid, "iface": self.iface.value(),
                "ep_out": ep_out, "ep_in": ep_in, "chunk": self.chunk.value(),
                "width": self.width.value(), "height": self.height.value(),
            },
            "display": {
                "jpeg_quality": self.quality.value(),
                "rotation": self.rotation.currentData(),
            },
            "monitor": {
                "cpu_device": self.cpu_device.text().strip(),
                "cpu_label": self.cpu_label.text().strip(),
                "gpu_device": self.gpu_device.text().strip(),
                "gpu_label": self.gpu_label.text().strip(),
                "metric_interval": self.metric_interval.value(),
                "temp_green": self.temp_green.value(),
                "temp_orange": self.temp_orange.value(),
                "font": self.font.text().strip(),
                "font_bold": self.font_bold.text().strip(),
            },
            "design": {
                "title": self.title.text().strip() or "TUF LC III 360",
                "layout": self.active_layout,
                "now_playing": self.now_playing.isChecked(),
                "clock_24h": self.clock_24h.isChecked(),
                **{key: self._swatch(key) for _, key in DESIGN_ORDER},
            },
        }

    def apply_config(self, cfg, notify=True):
        self._suppress = True
        try:
            cfg = merge_config(cfg)
            idx = self.mode.findData(cfg["mode"])
            self.mode.setCurrentIndex(idx if idx >= 0 else 0)
            self.file.setText(cfg["file"])
            self.once.setChecked(bool(cfg["once"]))
            self.daemon.setChecked(bool(cfg["daemon"]))
            self.refresh.setValue(float(cfg["refresh"]))

            dev = cfg["device"]
            self.vid.setText(hex(dev["vid"]))
            self.pid.setText(hex(dev["pid"]))
            self.iface.setValue(int(dev["iface"]))
            self.ep_out.setText(hex(dev["ep_out"]))
            self.ep_in.setText(hex(dev["ep_in"]))
            self.chunk.setValue(int(dev["chunk"]))
            self.width.setValue(int(dev["width"]))
            self.height.setValue(int(dev["height"]))

            disp = cfg["display"]
            self.quality.setValue(int(disp["jpeg_quality"]))
            rot_idx = self.rotation.findData(int(disp["rotation"]))
            self.rotation.setCurrentIndex(rot_idx if rot_idx >= 0 else 2)

            mon = cfg["monitor"]
            self.cpu_device.setText(mon["cpu_device"])
            self.cpu_label.setText(mon["cpu_label"])
            self.gpu_device.setText(mon["gpu_device"])
            self.gpu_label.setText(mon["gpu_label"])
            self.metric_interval.setValue(float(mon["metric_interval"]))
            self.temp_green.setValue(float(mon["temp_green"]))
            self.temp_orange.setValue(float(mon["temp_orange"]))
            self.font.setText(mon["font"])
            self.font_bold.setText(mon["font_bold"])

            des = cfg["design"]
            self.active_layout = str(des["layout"])
            self.title.setText(des["title"])
            self.now_playing.setChecked(bool(des["now_playing"]))
            self.clock_24h.setChecked(bool(des["clock_24h"]))
            for key, hexstr in des.items():
                if key in self.color_btns:
                    self._set_swatch(key, hexstr)
        finally:
            self._suppress = False
        self._mode_changed()
        self.layouts.set_active(self.active_layout)
        known = (*tuf_lcd.BUILTIN_LAYOUTS, *tuf_lcd.list_layouts())
        self.layouts.select(self.active_layout if self.active_layout in known else "dashboard")
        if notify:
            self._changed()

    def load(self, path):
        try:
            with open(path) as f:
                cfg = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            QMessageBox.critical(self, "Load failed", f"{path}\n{e}")
            return False
        self.config_path = path
        self.apply_config(cfg)
        self.append_log(f"loaded {path}")
        return True

    def load_dialog(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open config", os.path.dirname(self.config_path),
            "JSON (*.json);;All files (*)")
        if path:
            self.load(path)

    def save(self, path=None):
        path = path or self.config_path
        try:
            cfg = self.collect_config()
        except ValueError as e:
            QMessageBox.warning(self, "Invalid values", str(e))
            return False
        # keep settings this window doesn't show (brightness, fit), and the
        # layout, which "Use on LCD" or another program has already written
        try:
            with open(path) as f:
                old = json.load(f)
            for key, value in old.items():
                if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                    cfg[key] = {**value, **cfg[key]}
            cfg["design"]["layout"] = old["design"]["layout"]
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            pass
        try:
            self._write_config(path, cfg)
        except OSError as e:
            QMessageBox.critical(self, "Save failed", f"{path}\n{e}")
            return False
        self.config_path = path
        self.append_log(f"saved {path}")
        return True

    def save_as(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save config", self.config_path,
            "JSON (*.json);;All files (*)")
        if path:
            self.save(path)

    # ---------------------------------------------------------------- launch

    def launch(self):
        if self._running:
            QMessageBox.information(self, "Already running",
                                    "Stop the current process first.")
            return
        self.layouts.flush()
        if not self.save():
            return
        try:
            cfg = self.collect_config()
        except ValueError as e:
            QMessageBox.warning(self, "Invalid values", str(e))
            return
        mode = cfg["mode"]
        if mode in ("image", "gif", "video") and not cfg["file"]:
            QMessageBox.warning(self, "Missing file",
                                "Select a media file for this mode.")
            return
        if cfg["file"] and not os.path.isfile(cfg["file"]) and mode != "test":
            QMessageBox.warning(self, "File not found", cfg["file"])
            return

        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._on_output)
        self.proc.finished.connect(self._on_finished)
        self.proc.start(sys.executable, [TUF_LCD, "--config", self.config_path])

        if not self.proc.waitForStarted(3000):
            self.append_log(f"failed to start: {self.proc.errorString()}")
            self.proc = None
            return

        self._running = True
        self.btn_launch.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.chip.setText("●  RUNNING")
        self.chip.setProperty("state", "running")
        self.chip.style().unpolish(self.chip)
        self.chip.style().polish(self.chip)
        self.append_log(f"$ python3 tuf_lcd.py --config {self.config_path}")
        if cfg["daemon"]:
            self.append_log("note: --daemon detaches immediately; "
                            "use 'pkill -f tuf_lcd.py' to stop it later")

    def stop(self):
        if self._running and self.proc is not None:
            self.proc.terminate()
            if not self.proc.waitForFinished(2000):
                self.proc.kill()

    def _on_output(self):
        text = bytes(self.proc.readAllStandardOutput()).decode(errors="replace")
        self.append_log(text.rstrip("\n"))

    def _on_finished(self, code, _status):
        self._running = False
        self.btn_launch.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.chip.setText("●  IDLE")
        self.chip.setProperty("state", "idle")
        self.chip.style().unpolish(self.chip)
        self.chip.style().polish(self.chip)
        self.append_log(f" exited with code {code}")
        self.proc = None

    def append_log(self, text):
        self.console.appendPlainText(text)

    # --------------------------------------------------------------- timers

    def _changed(self, *_):
        if self._suppress:
            return
        self._refresh_preview()
        self._frame_stats()

    def _refresh_preview(self):
        try:
            cfg = self.collect_config()
        except ValueError:
            return
        tuf_lcd.apply_config(cfg)
        img = tuf_lcd.monitor_frame(*PREVIEW_READINGS)
        data = img.tobytes("raw", "RGB")
        qimg = QImage(data, img.width, img.height, 3 * img.width,
                      QImage.Format_RGB888).copy()
        px = QPixmap.fromImage(qimg).scaled(
            self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(px)
        self.preview.setFixedSize(self.preview.size())
        # keep the preview smooth while the header scrolls
        interval = int(tuf_lcd.SCROLL_FRAME * 1000) if tuf_lcd._header.scrolling else 1000
        if self._timers[1].interval() != interval:
            self._timers[1].setInterval(interval)

    def _frame_stats(self):
        if self._suppress:
            return
        try:
            vid = parse_int(self.vid.text())
            pid = parse_int(self.pid.text())
        except ValueError:
            self.device_readout.setText("invalid VID/PID")
            return
        self.device_readout.setText("0x%04x : 0x%04x" % (vid, pid))

    def _tick(self):
        sender = self.sender()
        if sender == self._timers[0]:
            self._sample_telemetry()
        elif sender == self._timers[1]:
            if self.stack.currentIndex() == 1:  # Design page visible
                self._refresh_preview()
            elif self.stack.currentWidget() is self.layouts:
                self.layouts.refresh()
        else:
            self._probe_device()

    def _sample_telemetry(self):
        try:
            import psutil
            ncores = psutil.cpu_count() or 1
            load = min(os.getloadavg()[0] / ncores * 100, 100.0)
            vm = psutil.virtual_memory()
            ram = (vm.used / 2**30, vm.total / 2**30, vm.percent / 100)
        except Exception:
            load, ram = None, None
        try:
            cpu = tuf_lcd._hwmon_input(self.cpu_device.text().strip() or
                                       tuf_lcd.CPU_TEMP_DEVICE,
                                       self.cpu_label.text().strip() or
                                       tuf_lcd.CPU_TEMP_LABEL)
        except Exception:
            cpu = None
        self._sample_gpu()
        gpu = self._gpu_temp

        self.temp_big.setText("—" if cpu is None else f"{cpu:.0f}")
        vals = self.spark._values
        if cpu is not None:
            vals.append(cpu)
        self.spark.set_data(vals[-80:])

        for key, val in (("gpu", gpu), ("load", load)):
            self.metric_labels[key].setText(
                "—" if val is None else f"{val:.0f}"
                + ("%" if key == "load" else "°C"))
        if ram:
            self.metric_labels["ram"].setText(f"{ram[2] * 100:.0f}%")

    def _sample_gpu(self):
        """Read the GPU in a thread: nvidia-smi can take long enough to stutter."""
        if self._gpu_thread is not None and self._gpu_thread.is_alive():
            return
        device, label = self.gpu_device.text().strip(), self.gpu_label.text().strip()

        def work():
            try:
                self._gpu_temp = tuf_lcd.gpu_stats(device, label)[0]
            except Exception:
                self._gpu_temp = None

        self._gpu_thread = threading.Thread(target=work, daemon=True)
        self._gpu_thread.start()

    def _probe_device(self):
        try:
            vid = int(self.vid.text(), 0)
            pid = int(self.pid.text(), 0)
        except ValueError:
            self._set_chip("idle", "●  IDLE — bad VID/PID")
            return
        found = False
        try:
            dev = tuf_lcd.usb.core.find(idVendor=vid, idProduct=pid)
            found = dev is not None
        except Exception:
            pass
        if self._running:
            self._set_chip("running", f"●  RUNNING — {'online' if found else 'gone?'}")
        elif found:
            self._set_chip("online", "●  ONLINE")
        else:
            self._set_chip("idle", "●  IDLE — no device")

    def _set_chip(self, state, text):
        if self.chip.property("state") == state and self.chip.text() == text:
            return
        self.chip.setText(text)
        self.chip.setProperty("state", state)
        self.chip.style().unpolish(self.chip)
        self.chip.style().polish(self.chip)


def apply_theme(app):
    app.setStyle("Fusion")
    font = QFont("Inter", 10)
    app.setFont(font)
    app.setStyleSheet(STYLESHEET)


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    path = sys.argv[1] if len(sys.argv) > 1 else None
    win = MainWindow(path)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()