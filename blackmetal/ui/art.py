"""Fonts, the wordmark and the OS menu icon: what the launcher takes from its own folder.

The look itself is in theme.py (rules), layout.py (where things go), scene.py (pictures) and
stage.py (painting)."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QImage

from ..catalog import PACK

FONTS = PACK / "fonts"
LOGO = PACK / "assets" / "logo.png"
LOGO_SVG = PACK / "assets" / "logo.svg"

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


def image(path):
    """Any picture format Qt knows, or None."""
    if not path or not Path(path).is_file():
        return None
    img = QImage(str(path))
    return img if not img.isNull() else None


def icon_png(item, controller, size=256):
    """The game's picture as a square PNG in the launcher's folder, for the OS's menu; None without art."""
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
