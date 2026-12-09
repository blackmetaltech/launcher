"""The look of blackmetal.tech (blackmetaltech/site/style.css): night, bone, dim, a hairline
rule, a serif for display and a sans for everything else, with the fonts shipped beside."""
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QImage, QLinearGradient, QPixmap, QPainter,
                           QPainterPath)
from PySide6.QtWidgets import QWidget

from ..catalog import PACK

FONTS = PACK / "fonts"
LOGO = PACK / "assets" / "logo.png"
NIGHT, BONE, DIM, RULE = "#000000", "#ece6da", "#8d8d8d", "#222222"
DISPLAY_FONT, BODY_FONT = "Cormorant Garamond", "Alegreya Sans"
# Tiles keep this size at every window size; the grid changes its number of columns instead.
TILE_W, TILE_H = 384, 420
COVER_W, COVER_H = TILE_W, 216
TEXT_W = TILE_W - 28
PAD = 9  # room around each tile for its glow; it is also the gap between tiles
GRID_MARGIN = 12
CARD_W, CARD_H = TILE_W + 2 * PAD, TILE_H + 2 * PAD
PITCH_X, PITCH_Y = CARD_W, CARD_H + 8


def columns(width):
    """Tiles per row that fit in a usable `width` (the room the tiles themselves get)."""
    return max(1, width // PITCH_X)


_FONTS = {}


def load_fonts():
    """Show the launcher's own copies of the site's two typefaces to this process: {family: file}.
    Once per process: loading the same files again can crash Qt."""
    found = _FONTS
    if not found and FONTS.is_dir():
        for path in sorted(FONTS.iterdir()):
            if path.suffix.lower() in (".ttf", ".otf"):
                for family in QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(path))):
                    found[family] = path
    return found


def family(preferred):
    """The family to ask Qt for: the one named, or the default (empty) when it is not loaded."""
    return preferred if preferred in QFontDatabase.families() else ""


def set_font(widget, preferred, point_size, weight=QFont.Normal, spacing=0):
    font = QFont(family(preferred))
    font.setPointSizeF(point_size)
    font.setWeight(QFont.Weight(weight))
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    widget.setFont(font)
    return font


def image(path):
    """Any picture format Qt knows, or None."""
    if not path or not Path(path).is_file():
        return None
    img = QImage(str(path))
    return img if not img.isNull() else None


def cover_pixmap(path, width=COVER_W, height=COVER_H):
    """The picture filling the cover: scaled until it covers it, the overflow cut off evenly."""
    img = image(path)
    if img is None:
        return None
    scaled = img.scaled(width, height, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x, y = (scaled.width() - width) // 2, (scaled.height() - height) // 2
    return QPixmap.fromImage(scaled.copy(x, y, width, height))


def icon_png(item, controller, size=256):
    """The game's cover as a square PNG in the launcher's folder, for the OS's menu; None without art."""
    path = controller.cover_file(item)
    if not path:
        return None
    img = image(path)
    if img is None:
        return None
    side = min(img.width(), img.height())
    square = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side)
    square = square.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    out = controller.home / "icons" / f"{item.slug}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    square.save(str(out), "PNG")
    return out


class Cover(QWidget):
    """The tile's picture: the game's own art, or a quiet grey fading into the night."""

    def __init__(self, pixmap=None, parent=None):
        super().__init__(parent)
        self.setFixedSize(COVER_W, COVER_H)
        self.pixmap = pixmap

    def paintEvent(self, _event):
        p = QPainter(self)
        wd, ht = self.width(), self.height()
        if self.pixmap:
            p.drawPixmap(0, 0, self.pixmap)
            p.end()
            return
        grad = QLinearGradient(QPointF(0, 0), QPointF(wd, ht))
        grad.setColorAt(0, QColor(26, 26, 26))
        grad.setColorAt(1, QColor(NIGHT))
        p.fillRect(0, 0, wd, ht, grad)
        p.setPen(QColor(255, 255, 255, 26))
        path = QPainterPath()
        for i in range(1, 7):
            path.addEllipse(QPointF(wd * 0.8, ht * 0.2), i * 26, i * 26)
        p.drawPath(path)
        p.end()


def logo_pixmap(width=220, height=81):
    img = image(LOGO)
    if img is None:
        return None
    return QPixmap.fromImage(img.scaled(width, height, Qt.KeepAspectRatio, Qt.SmoothTransformation))
