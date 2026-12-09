"""One game's tile: a fixed frame with its name, its art whole, the facts and the buttons."""
import math
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen, QTextDocument
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QVBoxLayout, QWidget

from ..library import state_line, status
from . import art
from .art import BONE, DIM, NIGHT, RULE, TILE_H, TILE_W

MONO = "monospace"


def elide(label, text, lines=1):
    """`text` cut with an ellipsis where it does not fit `label` in `lines` lines."""
    doc = QTextDocument()
    doc.setDefaultFont(label.font())
    doc.setTextWidth(art.TEXT_W)
    doc.setPlainText(text)
    block = doc.firstBlock()
    if block.layout().lineCount() <= lines:
        return text
    last = block.layout().lineAt(lines - 1)
    cut = text[:last.textStart() + last.textLength()].rstrip()
    if lines > 1:  # end on a word, so the ellipsis never sits alone on the third line
        cut = cut[:cut.rfind(" ") + 1] if " " in cut else cut
    return QFontMetrics(label.font()).elidedText(cut.rstrip(), Qt.TextElideMode.ElideRight, art.TEXT_W)


class Frame(QWidget):
    """The tile's black with its hairline border: bone under the pointer, the game's accent colour
    while it runs, and a bar along the bottom while something is downloaded or installed."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.border = QColor(RULE)
        self.fraction = None  # 0..1 while something is in progress, else None

    def paintEvent(self, _event):
        p = QPainter(self)
        wd, ht = self.width(), self.height()
        p.fillRect(0, 0, wd, ht, QColor(NIGHT))
        p.setPen(QPen(self.border))
        p.drawRect(0.5, 0.5, wd - 1, ht - 1)
        if self.fraction is not None:
            p.setPen(Qt.PenStyle.NoPen)
            p.fillRect(0, ht - 3, int(wd * self.fraction), 3, QColor(BONE))
        p.end()


class Tile(QWidget):
    """A fixed-size card: the frame inside a margin of PAD, which is where the glow goes while
    the game runs. The frame itself is `self.frame`."""

    STEPS = 6  # rings of the glow, each fainter
    play = Signal(str)
    stop = Signal(str)
    install = Signal(str)
    uninstall = Signal(str)
    forget = Signal(str)
    log = Signal(str)
    folder = Signal(str)

    def __init__(self, item, controller, pixmap=None):
        super().__init__()
        self.slug, self.controller = item.slug, controller
        self.accent = item.accent()
        self.hover = False
        self.setFixedSize(art.CARD_W, art.CARD_H)
        self.frame = Frame(self)
        self.frame.setGeometry(art.PAD, art.PAD, TILE_W, TILE_H)
        self.frame.installEventFilter(self)
        self.pulse = QTimer(self, interval=40, timeout=self.update)
        self.build(item, pixmap)
        self.refresh()

    def build(self, item, pixmap):
        root = QVBoxLayout(self.frame)
        root.setContentsMargins(0, 0, 0, 14)
        root.setSpacing(0)

        # As on the site: the name in the display serif, then the picture whole, then the facts.
        head = QWidget()
        margins = QVBoxLayout(head)
        margins.setContentsMargins(14, 12, 14, 10)
        self.title = QLabel(item.title(), wordWrap=True,
                            alignment=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        art.set_font(self.title, art.DISPLAY_FONT, 16.5, 600, 2)
        self.title.setFixedHeight(2 * QFontMetrics(self.title.font()).lineSpacing() + 2)
        margins.addWidget(self.title)
        self.cover = art.Cover(pixmap)

        body = QWidget()
        facts = QVBoxLayout(body)
        facts.setContentsMargins(14, 8, 14, 0)
        facts.setSpacing(6)
        self.state = QLabel()
        self.state.setFixedWidth(art.TEXT_W)
        art.set_font(self.state, MONO, 8.8)
        self.state.setFixedHeight(QFontMetrics(self.state.font()).lineSpacing() + 2)
        self.note = QLabel(wordWrap=True, alignment=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.note.setFixedWidth(art.TEXT_W)
        art.set_font(self.note, art.BODY_FONT, 9)
        self.note.setFixedHeight(2 * QFontMetrics(self.note.font()).lineSpacing() + 2)
        self.note.setStyleSheet(f"color: {DIM};")
        self.note.setText(elide(self.note, item.note(), 2))
        self.row = QHBoxLayout()
        self.row.setSpacing(5)
        facts.addWidget(self.state)
        facts.addWidget(self.note)
        facts.addStretch(1)
        facts.addLayout(self.row)

        for widget, stretch in ((head, 0), (self.cover, 0), (body, 1)):
            root.addWidget(widget, stretch)

    # -- controls -----------------------------------------------------------------
    @staticmethod
    def _button(text, kind, tooltip, spacing):
        b = QPushButton(text, toolTip=tooltip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setObjectName(kind)
        b.setFixedHeight(30)
        art.set_font(b, art.BODY_FONT, 10 if kind == "play" else 8.2, 700, spacing)
        return b

    def _small(self, text, tooltip, slot, enabled=True):
        b = self._button(text, "small", tooltip, 1)
        b.clicked.connect(lambda: slot.emit(self.slug))
        b.setEnabled(enabled)
        self.row.addWidget(b)
        return b

    def refresh(self):
        """The controls and the one line of fact, for the state the game is in now."""
        c, slug = self.controller, self.slug
        item = c.item(slug)
        if item is None:
            return
        while self.row.count():
            self.row.takeAt(0).widget().deleteLater()
        running, busy = c.running(slug), c.busy.get(slug)
        where = status(item, c.target)
        here = item.dir() is not None and Path(item.dir()).is_dir()

        if where == "install":
            b = self._button("INSTALL", "play", "Download and install the game", 2)
            b.clicked.connect(lambda: self.install.emit(slug))
            b.setEnabled(not busy)
            self.row.addWidget(b, 1)
        elif where == "unavailable":
            b = self._button("NOT RELEASED FOR THIS SYSTEM", "play", "", 1)
            b.setEnabled(False)
            self.row.addWidget(b, 1)
        else:
            b = self._button("PLAY", "play", "Start the game", 2)
            b.clicked.connect(lambda: self.play.emit(slug))
            b.setEnabled(item.playable() and not running and not busy)
            self.row.addWidget(b, 1)
            self._small("STOP", "End the game", self.stop, running)
            self._small("LOG", "Output of the last start", self.log, here)
            self._small("OPEN", "Open the game's folder", self.folder, here)
            if where == "update":
                self._small("UPDATE", "Download the newer release and put it in place", self.install, not busy)
            if item.record:
                b = self._small("\u22ef", "More", self.forget, not busy and not running)
                b.setFixedWidth(30)
                b.clicked.disconnect()
                b.clicked.connect(lambda: self._menu(b, item))

        text, strong = state_line(item, c.target, running, f"{busy[1]} {int(busy[0] * 100)}%" if busy else "")
        self.state.setText(elide(self.state, text))
        self.state.setStyleSheet("color: %s; %s" % (self.accent if strong else DIM,
                                                    "font-weight: 600;" if strong else ""))
        self.frame.fraction = busy[0] if busy else None
        self.frame.border = QColor(self.accent if running else BONE if self.hover else RULE)
        if running and not self.pulse.isActive():
            self.pulse.start()
        elif not running and self.pulse.isActive():
            self.pulse.stop()
        self.frame.update()
        self.update()

    def _menu(self, button, item):
        menu = QMenu(self)
        if item.record.kind == "managed":
            menu.addAction("Uninstall", lambda: self.uninstall.emit(item.slug))
        else:
            menu.addAction("Forget this game (its files stay)", lambda: self.forget.emit(item.slug))
        menu.exec(button.mapToGlobal(QPoint(0, button.height())))

    # -- pointer and glow ------------------------------------------------------------
    def eventFilter(self, watched, event):
        if watched is self.frame and event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            self.hover = event.type() == QEvent.Type.Enter
            self.refresh()
        return False

    def paintEvent(self, _event):
        """The accent colour glowing around the tile while the game runs, breathing. A tile that
        is not running paints nothing: black, a hairline rule, and the picture, as on the site."""
        if not self.controller.running(self.slug):
            return
        wd, ht = self.width(), self.height()
        strength = 0.75 + 0.25 * (0.5 + 0.5 * math.sin(time.monotonic() * 3.5))
        r, g, b = (int(self.accent[i:i + 2], 16) for i in (1, 3, 5))
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(self.STEPS, 0, -1):  # outermost ring first
            spread = art.PAD * i / self.STEPS
            path = QPainterPath()
            path.addRect(QRectF(art.PAD - spread, art.PAD - spread,
                                wd - 2 * (art.PAD - spread), ht - 2 * (art.PAD - spread)))
            p.fillPath(path, QColor(r, g, b, round(255 * strength * 0.11)))
        p.end()
