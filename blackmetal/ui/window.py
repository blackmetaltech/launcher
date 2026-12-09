"""The window: one Stage, and the style sheet for what Qt draws itself (menus, tooltips, the
uninstall question)."""
import os

from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QMainWindow

from .. import NAME
from . import art, theme
from .stage import Stage
from .theme import MIN_WINDOW

QSS = """
QWidget { color: #ece6da; font-family: "Alegreya Sans"; }
QToolTip { background-color: #14120f; color: #ece6da; border: 1px solid rgba(236, 230, 218, 46);
           padding: 6px; font-size: 15px; font-weight: 500; }
QMenu { background-color: #14120f; color: #ece6da; border: 1px solid rgba(236, 230, 218, 46); padding: 4px;
        font-size: 16px; font-weight: 500; }
QMenu::item { padding: 12px 28px 12px 16px; min-height: 20px; }
QMenu::item:selected { background-color: #2b2823; color: #ece6da; }
QMessageBox, QDialog { background-color: #14120f; }
QMessageBox QLabel { color: #ece6da; font-size: 16px; }
QMessageBox QPushButton, QFileDialog QPushButton { background-color: #14120f; color: #ece6da;
        border: 1px solid rgba(236, 230, 218, 90); padding: 0 18px; min-height: 44px; min-width: 88px;
        font-size: 16px; font-weight: 500; }
QMessageBox QPushButton:focus { border: 2px solid #ece6da; }
"""


class Window(QMainWindow):
    def __init__(self, controller, motion=None, art_service=None, source_checkout=None, startup=True):
        super().__init__()
        self.controller = controller
        self.setWindowTitle(f"{NAME} · Engineering games")
        self.setWindowIcon(QIcon(str(art.LOGO)))
        self.setMinimumSize(*MIN_WINDOW)
        self.resize(1280, 800)
        palette = self.palette()
        for role in (QPalette.ColorRole.Window, QPalette.ColorRole.Base, QPalette.ColorRole.Button):
            palette.setColor(role, QColor("#000000"))
        self.setPalette(palette)
        motion = motion or theme.resolve_motion(setting=controller.settings.get("motion"))
        self.stage = Stage(controller, art_service, motion, source_checkout, startup)
        self.setCentralWidget(self.stage)
        self.stage.refresh()
