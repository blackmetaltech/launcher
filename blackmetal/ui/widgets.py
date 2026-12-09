"""The buttons: real, focusable QPushButtons that paint themselves in the launcher's one style."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import QPushButton

from . import theme
from .theme import BONE, mix, rgba

KINDS = ("fill", "outline", "secondary", "text", "bone", "track")


class StageButton(QPushButton):
    """kind: `fill` (accent ink, black text; the primary), `outline` (accent 2 px, accent text),
    `secondary` (bone frame), `text` (bone text, underlined under the pointer and focus), `bone` (bone
    fill, black text: the empty library's one primary), `track` (a bar that fills while work goes on)."""

    def __init__(self, stage, text="", kind="secondary", role="button", parent=None):
        super().__init__(text, parent or stage)
        self.stage = stage
        self.kind = kind
        self.role = role
        self.alpha = 1.0  # the liner's fade
        self.hover = 0.0
        self.pressed_in = False
        self.fraction = None  # 0..1 for a track, None while the length is unknown
        self.phase = 0.0  # where the travelling segment of an unknown-length track is, 0..1
        self.shown = 0.0  # the bar as drawn: it follows `fraction`
        self.flash = 0.0
        self.old_text = ""
        self.mix = 1.0  # 1: only the current label; less: crossfading from `old_text`
        self.px = 16
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAutoDefault(False)

    # -- state ------------------------------------------------------------------------
    def set_look(self, kind, role, px, text):
        self.kind, self.role, self.px = kind, role, px
        self.setFont(theme.role_font(role, self.stage.m, px))
        if text != self.text():
            self.stage.label_change(self, text)

    def interactive(self):
        return self.isEnabled() and self.kind != "track"

    # -- input ------------------------------------------------------------------------
    def enterEvent(self, event):
        if self.isEnabled():
            self.stage.hover_button(self, 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.stage.hover_button(self, 0.0)
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        self.stage.pointer_moved()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        self.stage.pointer_moved()
        self.pressed_in = True
        self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self.pressed_in = False
        self.update()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.stage.nav(self, key)
        else:
            super().keyPressEvent(event)
            if not event.isAccepted():
                event.ignore()
            return
        event.accept()

    def focusInEvent(self, event):
        self.stage.focus_moved(self, event.reason())
        super().focusInEvent(event)

    # -- painting -----------------------------------------------------------------------
    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        ink = self.stage.ink
        r = QRectF(self.rect())
        on = self.isEnabled()
        p.setOpacity(self.alpha * (1.0 if on else 0.38))
        h = self.hover if on else 0.0
        down = 1 if self.pressed_in and on else 0
        black = QColor("#000000")
        text_colour, field = QColor(BONE), None
        k = self.kind
        if k in ("fill", "bone"):
            base = ink if k == "fill" else QColor(BONE)
            field = mix(base, QColor("#ffffff"), 0.08 * h)
            if down:
                field = mix(base, black, 0.10)
            if self.flash:
                field = mix(field, QColor(BONE), self.flash)
            p.fillRect(r, field)
            text_colour = black
        elif k == "outline":
            p.fillRect(r, rgba("#000000", 0.55))
            pen_c = mix(ink, QColor("#ffffff"), 0.08 * h)
            p.setPen(pen_c)
            p.drawRect(r.adjusted(1, 1, -1, -1))
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
            text_colour = pen_c
        elif k == "secondary":
            p.fillRect(r, rgba("#000000", 0.55))
            p.setPen(mix(rgba(BONE, 0.35), rgba(BONE, 1.0), h))
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        elif k == "track":
            p.fillRect(r, rgba(BONE, 0.12))
            bar = r.adjusted(0, r.height() - 4, 0, 0)
            if self.fraction is not None:
                p.fillRect(QRectF(bar.x(), bar.y(), bar.width() * self.shown, bar.height()), ink)
            else:
                seg = bar.width() * 0.25
                x = bar.x() + (bar.width() + seg) * self.phase - seg
                p.setClipRect(bar)
                p.fillRect(QRectF(x, bar.y(), seg, bar.height()), ink)
                p.setClipping(False)
            if self.flash:
                p.fillRect(r, rgba(BONE, 0.35 * self.flash))
        # the label (two while it crossfades)
        p.setFont(self.font())
        shift = 1 if down else 0
        box = r.adjusted(0, shift, 0, shift)
        flags = Qt.AlignmentFlag.AlignCenter
        if k == "text":  # left aligned, so a label that changes (Checking...) does not wobble
            flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            box = box.adjusted(10, 0, 0, 0)
        for text, a in ((self.old_text, 1 - self.mix), (self.text(), self.mix)):
            if text and a > 0.01:
                c = QColor(text_colour)
                c.setAlphaF(c.alphaF() * a)
                p.setPen(c)
                p.drawText(box, flags, text)
        if k == "text" and (h > 0 or (self.hasFocus() and self.stage.ring_visible)):
            fm = QFontMetricsF(self.font())
            w = fm.horizontalAdvance(self.text())
            y = r.center().y() + fm.height() / 2 - fm.descent() + 2
            p.setPen(QColor(BONE))
            p.drawLine(QPointF(10, y), QPointF(10 + w, y))
        p.end()
