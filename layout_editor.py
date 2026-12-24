"""Drag-and-drop editor for custom LCD layouts (the Layouts page of config_gui.py).

Layouts are JSON files in tuf_lcd.LAYOUT_DIR; the format is described above
clean_layout() in tuf_lcd.py. Edits are saved as they are made, so an LCD
showing the layout follows along.
"""

import copy
import os
import time

from PySide6.QtCore import QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QIcon,
    QImage,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import tuf_lcd

GRID = tuf_lcd.GRID


def _el(kind, x, y, w, h, **props):
    return {"type": kind, "x": x, "y": y, "w": w, "h": h, **props}


def _card(x, label, text, color):
    return [_el("box", x, 152, 92, 74),
            _el("text", x + 9, 155, 74, 20, text=label, size=13, align="left", color="card_label"),
            _el("text", x + 9, 176, 80, 42, text=text, size=30, bold=True, align="left", color=color)]


def _clock(**show):
    out = [_el("text", 0, 45, 320, 110, text="{time}", size=98, bold=True, color="clock_color"),
           _el("text", 20, 184, 280, 32, text="{date}", size=21, color="date_color")]
    for x, label, key in ((30, "CPU", "cpu"), (170, "GPU", "gpu")):
        out += [_el("text", x, 236, 120, 20, text=label, size=13, color="card_label"),
                _el("text", x, 252, 120, 40, text="{%s}°" % key, size=30, bold=True,
                    color=key + "_temp")]
    return [{**el, **show} for el in out]


def _gauge(x, y, label, key, unit, color):
    return [_el("ring", x, y, 136, 136, metric=key, color=color),
            _el("text", x + 20, y + 44, 96, 44, text="{%s}%s" % (key, unit), size=32,
                bold=True, color="clock_color"),
            _el("text", x + 30, y + 108, 76, 20, text=label, size=14, bold=True, color="card_label")]


# starting points: the built-in layouts rebuilt from editable elements
TEMPLATES = {
    "dashboard": [
        _el("text", 14, 6, 292, 28, text="{header}", size=17, bold=True, align="left", color="accent"),
        _el("text", 30, 42, 180, 66, text="{time}", size=52, bold=True, align="right", color="clock_color"),
        _el("text", 220, 56, 60, 44, text="{seconds}", size=30, bold=True, align="left", color="seconds_color"),
        _el("text", 14, 112, 292, 24, text="{date}", size=17, color="date_color"),
        _el("box", 14, 142, 292, 1, color="divider", radius=0),
        *_card(14, "CPU", "{cpu}C", "cpu_temp"),
        *_card(114, "LOAD", "{load}%", "accent"),
        *_card(214, "GPU", "{gpu}C", "gpu_temp"),
        _el("text", 14, 240, 134, 22, text="RAM  {ram_used}/{ram_total} GB", size=15, bold=True, align="left"),
        _el("bar", 152, 246, 154, 10, metric="ram"),
        _el("text", 14, 268, 134, 22, text="VRAM {vram_used}/{vram_total} GB", size=15, bold=True, align="left"),
        _el("bar", 152, 274, 154, 10, metric="vram"),
    ],
    "gauges": [
        *_gauge(15, 15, "CPU", "cpu", "°", "cpu_temp"),
        *_gauge(169, 15, "GPU", "gpu", "°", "gpu_temp"),
        *_gauge(15, 169, "LOAD", "load", "%", "accent"),
        *_gauge(169, 169, "RAM", "ram", "%", "bar"),
    ],
    "clock": _clock(),
    "music": [
        _el("art", 0, 0, 320, 240, show="playing"),
        _el("box", 0, 238, 320, 82, color="bg", radius=0, show="playing"),
        _el("box", 0, 238, 320, 3, color="accent", radius=0, show="playing"),
        _el("text", 14, 250, 292, 32, text="{song}", size=23, bold=True, align="left",
            color="clock_color", show="playing"),
        _el("text", 14, 283, 292, 26, text="{artist}", size=17, align="left",
            color="date_color", show="playing"),
        *_clock(show="idle"),
    ],
}

# "Add" buttons: label -> element
ADD = [
    ("Text", _el("text", 90, 140, 140, 40, text="Text", size=24)),
    ("Clock", _el("text", 60, 120, 200, 80, text="{time}", size=64, bold=True, color="clock_color")),
    ("Date", _el("text", 40, 145, 240, 30, text="{date}", size=20, color="date_color")),
    ("Reading", _el("text", 110, 135, 100, 50, text="{cpu}°", size=36, bold=True, color="cpu_temp")),
    ("Ring", _el("ring", 100, 100, 120, 120)),
    ("Bar", _el("bar", 80, 155, 160, 10)),
    ("Box", _el("box", 100, 120, 120, 80)),
    ("Picture", _el("image", 100, 100, 120, 120)),
    ("Song", _el("text", 20, 140, 280, 36, text="{header}", size=22, bold=True, color="accent")),
    ("Album art", _el("art", 100, 100, 120, 120)),
]

PLACEHOLDERS = [
    ("Time", "{time}"), ("Seconds", "{seconds}"), ("AM / PM", "{ampm}"),
    ("Full date", "{date}"), ("Weekday", "{weekday}"), ("Day", "{day}"),
    ("Month", "{month}"), ("Year", "{year}"), None,
    ("CPU temperature", "{cpu}°"), ("GPU temperature", "{gpu}°"), ("CPU load", "{load}%"), None,
    ("RAM used %", "{ram}%"), ("RAM used GB", "{ram_used}"), ("RAM total GB", "{ram_total}"),
    ("VRAM used %", "{vram}%"), ("VRAM used GB", "{vram_used}"), ("VRAM total GB", "{vram_total}"), None,
    ("Song", "{song}"), ("Artist", "{artist}"), ("Playing song, or header title", "{header}"),
]

KIND_LABELS = {"text": "Text", "bar": "Bar", "ring": "Ring", "box": "Box",
               "image": "Picture", "art": "Album art"}
METRIC_LABELS = {"cpu": "CPU temperature", "gpu": "GPU temperature", "load": "CPU load",
                 "ram": "RAM", "vram": "VRAM"}
SHOW_LABELS = {"always": "Always", "playing": "While music plays", "idle": "When no music plays"}
FIT_LABELS = {"cover": "Fill (crop)", "contain": "Fit inside", "stretch": "Stretch"}
ALIGN_LABELS = {"left": "Left", "center": "Centre", "right": "Right"}

SNAP = 4
HANDLE = 7


def _muted(text):
    lbl = QLabel(text)
    lbl.setProperty("rule", "muted")
    lbl.setWordWrap(True)
    return lbl


class Canvas(QWidget):
    """The rendered panel with the selected element's outline on top."""

    picked = Signal(int)
    gesture = Signal()              # a drag is about to change the element
    dragged = Signal(dict)          # changed geometry
    key = Signal(int, int, bool)    # dx, dy, resize

    def __init__(self):
        super().__init__()
        self.setMinimumSize(GRID, GRID)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.pixmap = QPixmap()
        self.elements = []
        self.visible = set()
        self.current = -1
        self._drag = None           # (resize, press point, original element)
        self._moved = False
        self._guides = []

    def _view(self):
        side = min(self.width(), self.height())
        return QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)

    def _rect(self, el):
        v = self._view()
        k = v.width() / GRID
        return QRectF(v.x() + el["x"] * k, v.y() + el["y"] * k, el["w"] * k, el["h"] * k)

    def _on_handle(self, pos):
        if not 0 <= self.current < len(self.elements):
            return False
        corner = self._rect(self.elements[self.current]).bottomRight() - pos
        return abs(corner.x()) <= HANDLE and abs(corner.y()) <= HANDLE

    def _hit(self, pos):
        for i in range(len(self.elements) - 1, -1, -1):
            # thin bars and dividers still need something to grab
            if i in self.visible and self._rect(self.elements[i]).adjusted(-2, -2, 2, 2).contains(pos):
                return i
        return -1

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        v = self._view()
        p.fillRect(v, QColor("#050608"))
        p.drawPixmap(v, self.pixmap, QRectF(self.pixmap.rect()))
        p.setPen(QPen(QColor("#1d222c"), 1))
        p.drawRect(v.adjusted(0, 0, -1, -1))
        k = v.width() / GRID
        p.setPen(QPen(QColor("#ff5ec8"), 1))
        for axis, at in self._guides:
            if axis == "x":
                p.drawLine(int(v.x() + at * k), int(v.top()), int(v.x() + at * k), int(v.bottom()))
            else:
                p.drawLine(int(v.left()), int(v.y() + at * k), int(v.right()), int(v.y() + at * k))
        if 0 <= self.current < len(self.elements):
            r = self._rect(self.elements[self.current])
            p.setPen(QPen(QColor("#0b0d11"), 3))
            p.drawRect(r)
            p.setPen(QPen(QColor("#a3e635"), 1, Qt.DashLine))
            p.drawRect(r)
            p.fillRect(QRectF(r.right() - 4, r.bottom() - 4, 8, 8), QColor("#a3e635"))
        p.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or not self.elements:
            return
        pos = event.position()
        resize = self._on_handle(pos)
        if not resize:
            self.picked.emit(self._hit(pos))
        if 0 <= self.current < len(self.elements):
            self._drag = (resize, pos, dict(self.elements[self.current]))
            self._moved = False

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._drag is None:
            self.setCursor(Qt.SizeFDiagCursor if self._on_handle(pos) else
                           Qt.SizeAllCursor if self._hit(pos) >= 0 else Qt.ArrowCursor)
            return
        resize, start, el = self._drag
        k = GRID / self._view().width()
        dx, dy = round((pos.x() - start.x()) * k), round((pos.y() - start.y()) * k)
        if not self._moved:
            if not dx and not dy:
                return
            self._moved = True
            self.gesture.emit()
        snap = not event.modifiers() & Qt.AltModifier
        self._guides = []
        if resize:
            w, h = max(1, el["w"] + dx), max(1, el["h"] + dy)
            if el["type"] == "ring" or event.modifiers() & Qt.ShiftModifier:
                f = max(w / el["w"], h / el["h"])
                w, h = max(1, round(el["w"] * f)), max(1, round(el["h"] * f))
            elif snap:
                w = max(1, w + self._snap("x", (el["x"] + w,)))
                h = max(1, h + self._snap("y", (el["y"] + h,)))
            change = {"w": min(w, 2 * GRID), "h": min(h, 2 * GRID)}
            if el["type"] == "text":        # the text grows with its box
                change["size"] = max(6, round(el["size"] * change["h"] / el["h"]))
        else:
            # keep a corner on the panel so it can be grabbed again
            x = max(8 - el["w"], min(GRID - 8, el["x"] + dx))
            y = max(8 - el["h"], min(GRID - 8, el["y"] + dy))
            if snap:
                x += self._snap("x", (x, x + el["w"] / 2, x + el["w"]))
                y += self._snap("y", (y, y + el["h"] / 2, y + el["h"]))
            change = {"x": int(x), "y": int(y)}
        self.dragged.emit(change)

    def _snap(self, axis, points):
        """Offset that lines one of points up with the panel or another element."""
        size = "w" if axis == "x" else "h"
        lines = [0, GRID / 2, GRID]
        for i in self.visible - {self.current}:
            el = self.elements[i]
            lines += [el[axis], el[axis] + el[size] / 2, el[axis] + el[size]]
        gap, line = min(((ln - pt, ln) for ln in lines for pt in points), key=lambda c: abs(c[0]))
        if abs(gap) > SNAP:
            return 0
        self._guides.append((axis, line))
        return int(gap)

    def mouseReleaseEvent(self, _event):
        self._drag = None
        self._guides = []
        self.update()

    def keyPressEvent(self, event):
        step = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0),
                Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(event.key())
        if step is None or self.current < 0:
            return super().keyPressEvent(event)
        big = 10 if event.modifiers() & Qt.ControlModifier else 1
        self.key.emit(step[0] * big, step[1] * big, bool(event.modifiers() & Qt.ShiftModifier))


class ColorPicker(QComboBox):
    """Palette colors, which follow the Design page, plus any fixed color."""

    chosen = Signal(str)

    def __init__(self, names, resolve, value):
        super().__init__()
        self._value = value
        for label, key in names:
            self.addItem(self._icon(resolve(key)), label, key)
        self.addItem("Custom colour…", None)
        self._show()
        self.activated.connect(self._activated)

    @staticmethod
    def _icon(color):
        px = QPixmap(14, 14)
        px.fill(QColor(color))
        return QIcon(px)

    def _show(self):
        idx = self.findData(self._value)
        if idx < 0:
            idx = self.count() - 1
            self.setItemIcon(idx, self._icon(self._value))
            self.setItemText(idx, f"Custom {self._value}…")
        self.setCurrentIndex(idx)

    def _activated(self, idx):
        value = self.itemData(idx)
        if value is None:
            color = QColorDialog.getColor(QColor(self._value), self, "Choose colour")
            if not color.isValid():
                return self._show()
            value = color.name()
        self._value = value
        self._show()
        self.chosen.emit(value)


class LayoutEditor(QWidget):
    """Pick, create and edit layouts.

    render(name, layout, playing) returns the PIL frame to preview (layout is
    None for built-in ones); resolve(color name) gives its '#rrggbb'.
    """

    use = Signal(str)               # show this layout on the LCD
    renamed = Signal(str, str)
    deleted = Signal(str)

    def __init__(self, colors, render, resolve):
        super().__init__()
        self._colors = [*colors, ("CPU temperature", "cpu_temp"), ("GPU temperature", "gpu_temp")]
        self._render = render
        self._resolve = resolve
        self._name = "dashboard"
        self._layout = None         # None while a built-in is selected
        self._active = None
        self._dirty = False
        self._undo = []
        self._undo_key = (None, 0.0)
        self._geo = {}
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self.flush)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(8)
        self.canvas = Canvas()
        left.addWidget(self.canvas, stretch=1)
        self.playing = QCheckBox("Preview with music playing")
        self.playing.setChecked(True)
        self.playing.toggled.connect(self.refresh)
        left.addWidget(self.playing)
        outer.addLayout(left, stretch=1)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 6, 0)
        rv.setSpacing(10)

        row = QHBoxLayout()
        self.picker = QComboBox()
        self.picker.activated.connect(lambda _: self.select(self.picker.currentData()))
        row.addWidget(self.picker, stretch=1)
        self.btn_use = self._button("Use on LCD", lambda: self.use.emit(self._name))
        row.addWidget(self.btn_use)
        rv.addLayout(row)

        row = QHBoxLayout()
        self.btn_new = self._button("New…", self.new)
        self.btn_copy = self._button("Duplicate…", self.duplicate)
        self.btn_rename = self._button("Rename…", self.rename)
        self.btn_delete = self._button("Delete", self.delete)
        for b in (self.btn_new, self.btn_copy, self.btn_rename, self.btn_delete,
                  self._button("Folder", self.open_folder)):
            row.addWidget(b)
        rv.addLayout(row)

        self.builtin_box = QFrame()
        bv = QVBoxLayout(self.builtin_box)
        bv.setContentsMargins(0, 10, 0, 0)
        bv.addWidget(_muted("This is a built-in layout. Make a copy to move things around, "
                            "or press New to start from an empty screen."))
        customise = self._button("Customise a copy…", self.duplicate)
        customise.setObjectName("accent")
        bv.addWidget(customise, alignment=Qt.AlignLeft)
        rv.addWidget(self.builtin_box)

        self.edit_box = QWidget()
        ev = QVBoxLayout(self.edit_box)
        ev.setContentsMargins(0, 0, 0, 0)
        ev.setSpacing(8)
        ev.addWidget(self._title("Add"))
        grid = QGridLayout()
        grid.setSpacing(6)
        for i, (label, el) in enumerate(ADD):
            grid.addWidget(self._button(label, lambda e=el: self.add(e)), i // 5, i % 5)
        ev.addLayout(grid)

        ev.addWidget(self._title("Elements"))
        self.list = QListWidget()
        self.list.setFixedHeight(120)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setStyleSheet(
            "QListWidget { background:#0e1116; color:#c6cdd8; border:1px solid #232a38;"
            " border-radius:8px; } QListWidget::item:selected { color:#a3e635;"
            " background:rgba(163,230,53,0.12); }")
        self.list.currentRowChanged.connect(self._row_changed)
        ev.addWidget(self.list)
        row = QHBoxLayout()
        self.element_btns = [
            self._button("To front", lambda: self.reorder(1)),
            self._button("To back", lambda: self.reorder(-1)),
            self._button("Copy", self.copy_element),
            self._button("Remove", self.remove)]
        for b, tip in zip(self.element_btns, ("One step forward", "One step backward",
                                             "Ctrl+D", "Delete")):
            b.setToolTip(tip)
            row.addWidget(b)
        self.btn_undo = self._button("Undo", self.undo)
        self.btn_undo.setToolTip("Ctrl+Z")
        row.addWidget(self.btn_undo)
        ev.addLayout(row)

        self.props = QWidget()
        self.props_lay = QVBoxLayout(self.props)
        self.props_lay.setContentsMargins(0, 0, 0, 0)
        ev.addWidget(self.props)
        ev.addWidget(_muted("Drag to move, drag the corner to resize. Arrow keys nudge "
                            "(Ctrl: 10 px, Shift: resize). Hold Alt to stop snapping. "
                            "Changes are saved automatically."))
        rv.addWidget(self.edit_box)
        rv.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(right)
        scroll.setFixedWidth(440)
        outer.addWidget(scroll)

        self.canvas.picked.connect(self._select_element)
        self.canvas.gesture.connect(lambda: self._remember(None))
        self.canvas.dragged.connect(self._geometry)
        self.canvas.key.connect(self._nudge)
        # Delete only on the canvas and list: elsewhere it edits text
        for keys, func, parent in (("Ctrl+Z", self.undo, self), ("Ctrl+D", self.copy_element, self),
                                   ("Del", self.remove, self.canvas), ("Del", self.remove, self.list)):
            shortcut = QShortcut(QKeySequence(keys), parent)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(func)

    @staticmethod
    def _button(text, func):
        b = QPushButton(text)
        b.setObjectName("ghost")
        b.setStyleSheet("padding: 5px 7px; font-size: 12px;")
        b.clicked.connect(lambda _=False: func())
        return b

    @staticmethod
    def _title(text):
        lbl = QLabel(text)
        lbl.setProperty("rule", "cardTitle")
        return lbl

    # ------------------------------------------------------------- layouts

    def set_active(self, name):
        self._active = name
        self._fill_picker()

    def _fill_picker(self):
        self.picker.clear()
        for name in (*tuf_lcd.BUILTIN_LAYOUTS, *tuf_lcd.list_layouts()):
            label = f"{name.capitalize()} (built-in)" if name in tuf_lcd.BUILTIN_LAYOUTS else name
            self.picker.addItem(label + ("  · on LCD" if name == self._active else ""), name)
        self.picker.setCurrentIndex(self.picker.findData(self._name))
        self.btn_use.setEnabled(self._name != self._active)
        self.btn_use.setText("On LCD" if self._name == self._active else "Use on LCD")

    def select(self, name):
        self.flush()
        layout = None
        if name not in tuf_lcd.BUILTIN_LAYOUTS:
            try:
                layout = tuf_lcd.read_layout(name)
            except (OSError, ValueError) as e:
                QMessageBox.warning(self, "Can't open layout", f"{tuf_lcd.layout_path(name)}\n{e}")
                self._fill_picker()
                return
        self._name = name
        self._layout = layout
        self._undo = []
        self._undo_key = (None, 0.0)
        custom = layout is not None
        self.builtin_box.setVisible(not custom)
        self.edit_box.setVisible(custom)
        self.btn_rename.setEnabled(custom)
        self.btn_delete.setEnabled(custom)
        self._fill_picker()
        self._fill_list(-1)

    def _ask_name(self, title, suggestion):
        """A new, usable layout name, or None."""
        while True:
            name, ok = QInputDialog.getText(self, title, "Name", text=suggestion)
            name = name.strip()
            if not ok or not name:
                return None
            taken = {n.lower() for n in (*tuf_lcd.BUILTIN_LAYOUTS, *tuf_lcd.list_layouts())}
            if name.lower() in taken:
                problem = "There already is a layout with that name."
            elif "/" in name or "\0" in name or name.startswith(".") or len(name.encode()) > 200:
                problem = "Names can't contain '/', start with a dot or be very long."
            else:
                return name
            QMessageBox.warning(self, title, problem)
            suggestion = name

    def _create(self, name, layout):
        if self._write(name, layout):
            self.select(name)

    def new(self):
        name = self._ask_name("New layout", "My layout")
        if name:
            self._create(name, tuf_lcd.clean_layout({}))

    def duplicate(self):
        name = self._ask_name("Copy layout", f"My {self._name}")
        if name:
            self._create(name, self._layout or
                         tuf_lcd.clean_layout({"elements": TEMPLATES[self._name]}))

    def rename(self):
        old = self._name
        new = self._ask_name("Rename layout", old)
        if not new:
            return
        self.flush()
        try:
            os.rename(tuf_lcd.layout_path(old), tuf_lcd.layout_path(new))
        except OSError as e:
            QMessageBox.warning(self, "Rename failed", str(e))
            return
        self.select(new)
        self.renamed.emit(old, new)

    def delete(self):
        name = self._name
        if QMessageBox.question(self, "Delete layout",
                                f"Delete “{name}”? This can't be undone.") != QMessageBox.Yes:
            return
        self._dirty = False     # nothing may write the file back
        self._save_timer.stop()
        try:
            os.remove(tuf_lcd.layout_path(name))
        except OSError as e:
            QMessageBox.warning(self, "Delete failed", str(e))
            return
        self.select("dashboard")
        self.deleted.emit(name)

    def open_folder(self):
        os.makedirs(tuf_lcd.LAYOUT_DIR, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(tuf_lcd.LAYOUT_DIR))

    def _write(self, name, layout):
        try:
            tuf_lcd.save_layout(name, layout)
            return True
        except OSError as e:
            QMessageBox.warning(self, "Couldn't save layout", str(e))
            return False

    def flush(self):
        """Write pending edits now."""
        self._save_timer.stop()
        if self._dirty and self._layout is not None:
            self._write(self._name, self._layout)
        self._dirty = False

    # ------------------------------------------------------------ elements

    def _elements(self):
        return self._layout["elements"] if self._layout else []

    def _current(self):
        row = self.canvas.current
        return self._elements()[row] if 0 <= row < len(self._elements()) else None

    def _remember(self, key):
        """Undo point; a run of changes to the same thing shares one."""
        now = time.monotonic()
        if key is None or key != self._undo_key[0] or now - self._undo_key[1] > 1.5:
            self._undo = [*self._undo[-99:], (copy.deepcopy(self._layout), self.canvas.current)]
        self._undo_key = (key, now)

    def _touched(self):
        self._dirty = True
        self._save_timer.start()
        self.refresh()

    def undo(self):
        if self._undo:
            self._layout, row = self._undo.pop()
            self._undo_key = (None, 0.0)
            self._fill_list(row)
            self._touched()

    def _describe(self, el):
        detail = {"text": el.get("text"), "image": os.path.basename(el.get("file", "")),
                  "bar": METRIC_LABELS.get(el.get("metric")),
                  "ring": METRIC_LABELS.get(el.get("metric"))}.get(el["type"])
        return KIND_LABELS[el["type"]] + (f" — {detail}" if detail else "")

    def _fill_list(self, row):
        self.list.blockSignals(True)
        self.list.clear()
        # front-most first, like the layers of an image editor
        self.list.addItems([self._describe(el) for el in reversed(self._elements())])
        self.list.blockSignals(False)
        self._select_element(row)

    def _row_changed(self, row):
        self._select_element(len(self._elements()) - 1 - row if row >= 0 else -1)

    def _select_element(self, row):
        self.canvas.current = row
        self.list.blockSignals(True)
        self.list.setCurrentRow(len(self._elements()) - 1 - row if row >= 0 else -1)
        self.list.blockSignals(False)
        for b in self.element_btns:
            b.setEnabled(row >= 0)
        self._fill_props()
        self.refresh()

    def add(self, el):
        if el["type"] == "image":
            path = self._pick_picture("")
            if not path:
                return
            el = {**el, "file": path}
        self._insert(tuf_lcd.clean_layout({"elements": [el]})["elements"][0])

    def _insert(self, el):
        self._remember(None)
        self._elements().append(el)
        self._fill_list(len(self._elements()) - 1)
        self._touched()

    def copy_element(self):
        el = self._current()
        if el:
            self._insert({**el, "x": min(el["x"] + 10, GRID - 8), "y": min(el["y"] + 10, GRID - 8)})

    def remove(self):
        if self._current():
            self._remember(None)
            del self._elements()[self.canvas.current]
            self._fill_list(-1)
            self._touched()

    def reorder(self, step):
        row, els = self.canvas.current, self._elements()
        if self._current() and 0 <= row + step < len(els):
            self._remember("order")
            els[row], els[row + step] = els[row + step], els[row]
            self._fill_list(row + step)
            self._touched()

    def _geometry(self, change):
        el = self._current()
        if not el:
            return
        el.update(change)
        for key, spin in self._geo.items():
            spin.blockSignals(True)
            spin.setValue(el[key])
            spin.blockSignals(False)
        self._touched()

    def _nudge(self, dx, dy, resize):
        el = self._current()
        if not el:
            return
        self._remember("nudge")
        if resize:
            self._geometry({"w": max(1, min(2 * GRID, el["w"] + dx)),
                            "h": max(1, min(2 * GRID, el["h"] + dy))})
        else:
            self._geometry({"x": max(8 - el["w"], min(GRID - 8, el["x"] + dx)),
                            "y": max(8 - el["h"], min(GRID - 8, el["y"] + dy))})

    # ---------------------------------------------------------- properties

    def _set(self, key, value):
        el = self._current()
        if el is None or el[key] == value:
            return
        self._remember((self.canvas.current, key))
        el[key] = value
        item = self.list.currentItem()
        if item:
            item.setText(self._describe(el))
        self._touched()

    def _set_background(self, value):
        self._remember("background")
        self._layout["background"] = value
        self._touched()

    def _spin(self, el, key, low, high, suffix=""):
        s = QSpinBox()
        s.setRange(low, high)
        s.setSuffix(suffix)
        s.setValue(el[key])
        s.valueChanged.connect(lambda v: self._set(key, v))
        return s

    def _combo(self, el, key, labels):
        c = QComboBox()
        for value, label in labels.items():
            c.addItem(label, value)
        c.setCurrentIndex(c.findData(el[key]))
        c.currentIndexChanged.connect(lambda _: self._set(key, c.currentData()))
        return c

    def _color(self, value, func):
        c = ColorPicker(self._colors, self._resolve, value)
        c.chosen.connect(func)
        return c

    def _pick_picture(self, current):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose picture", os.path.dirname(current) or os.path.expanduser("~"),
            "Images (*.png *.jpg *.jpeg *.bmp *.webp *.gif);;All files (*)")
        return path

    def _fill_props(self):
        old = self.props_lay.takeAt(0)
        if old:
            old.widget().hide()
            old.widget().deleteLater()
        self._geo = {}
        if self._layout is None:
            return
        body = QWidget()
        form = QFormLayout(body)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        el = self._current()
        if el is None:
            form.addRow(self._title("Screen"))
            form.addRow("Background", self._color(self._layout["background"], self._set_background))
            self.props_lay.addWidget(body)
            return

        kind = el["type"]
        form.addRow(self._title(KIND_LABELS[kind]))
        if kind == "text":
            edit = QLineEdit(el["text"])
            edit.textChanged.connect(lambda t: self._set("text", t))
            insert = QPushButton("Insert…")
            insert.setObjectName("ghost")
            menu = QMenu(insert)
            for entry in PLACEHOLDERS:
                if entry is None:
                    menu.addSeparator()
                else:
                    menu.addAction(entry[0], lambda t=entry[1]: (edit.insert(t), edit.setFocus()))
            insert.setMenu(menu)
            row = QHBoxLayout()
            row.addWidget(edit, stretch=1)
            row.addWidget(insert)
            form.addRow("Text", row)
            self._geo["size"] = self._spin(el, "size", 1, 2 * GRID, " px")
            bold = QCheckBox("Bold")
            bold.setChecked(el["bold"])
            bold.toggled.connect(lambda v: self._set("bold", v))
            row = QHBoxLayout()
            row.addWidget(self._geo["size"])
            row.addWidget(self._combo(el, "align", ALIGN_LABELS))
            row.addWidget(bold)
            form.addRow("Size", row)
        if "metric" in el:
            form.addRow("Shows", self._combo(el, "metric", METRIC_LABELS))
        if "file" in el:
            btn = QPushButton(os.path.basename(el["file"]) or "Choose…")

            def pick():
                path = self._pick_picture(el["file"])
                if path:
                    self._set("file", path)
                    btn.setText(os.path.basename(path))
            btn.clicked.connect(lambda _=False: pick())
            form.addRow("Picture", btn)
            form.addRow("Scaling", self._combo(el, "fit", FIT_LABELS))
        if "color" in el:
            form.addRow("Colour", self._color(el["color"], lambda v: self._set("color", v)))
        if "track" in el:
            form.addRow("Track", self._color(el["track"], lambda v: self._set("track", v)))
        if "thickness" in el:
            form.addRow("Thickness", self._spin(el, "thickness", 1, GRID // 2, " px"))
        if "radius" in el:
            form.addRow("Corner radius", self._spin(el, "radius", 0, GRID // 2, " px"))
        for label, keys in (("Position", "xy"), ("Width × height", "wh")):
            row = QHBoxLayout()
            for key in keys:
                self._geo[key] = self._spin(el, key, -2 * GRID if key in "xy" else 1, 2 * GRID)
                row.addWidget(self._geo[key])
            form.addRow(label, row)
        form.addRow("Opacity", self._spin(el, "opacity", 0, 100, " %"))
        form.addRow("Visible", self._combo(el, "show", SHOW_LABELS))
        # a wheel scroll over the panel shouldn't change values on the way
        for w in body.findChildren(QWidget):
            if isinstance(w, (QSpinBox, QComboBox)):
                w.setFocusPolicy(Qt.StrongFocus)
                w.wheelEvent = lambda e: e.ignore()
        self.props_lay.addWidget(body)

    # ------------------------------------------------------------- preview

    def showEvent(self, event):
        self._fill_props()      # the palette may have changed on the Design page
        super().showEvent(event)

    def refresh(self, *_):
        playing = self.playing.isChecked()
        img = self._render(self._name, self._layout, playing)
        if img is not None:
            data = img.tobytes("raw", "RGB")
            self.canvas.pixmap = QPixmap.fromImage(QImage(
                data, img.width, img.height, 3 * img.width, QImage.Format_RGB888))
        els = self._elements()
        self.canvas.elements = els
        self.canvas.visible = {i for i, el in enumerate(els)
                               if el["show"] == "always" or (el["show"] == "playing") == playing}
        self.btn_undo.setEnabled(bool(self._undo))
        self.canvas.update()
