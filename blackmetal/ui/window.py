"""The window: the wordmark, the shelves of tiles, a line for messages."""
import math
import shlex
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPalette
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMainWindow, QMessageBox, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from .. import NAME
from ..library import guess_command, describe
from .. import platform as _platform
from . import art
from .art import DIM
from .tile import Tile, elide

QSS = """
QWidget { color: #ece6da; }
QWidget#window { background-color: #000000; }
QPushButton#play { background-color: #ece6da; color: #000000; border: none; border-radius: 2px;
                   padding: 0 8px; }
QPushButton#play:hover { background-color: #ffffff; }
QPushButton#play:disabled { color: rgba(0, 0, 0, 0.35); }
QPushButton#small { background-color: rgba(0, 0, 0, 0.7); color: #ece6da; border: 1px solid #444444;
                    border-radius: 2px; padding: 0 6px; }
QPushButton#small:hover { border-color: #ece6da; }
QPushButton#small:disabled { color: #444444; border-color: #2a2a2a; }
QPushButton#ghost { background-color: transparent; color: #ece6da; border: 1px solid #444444;
                    border-radius: 2px; padding: 6px 14px; }
QPushButton#ghost:hover { border-color: #ece6da; }
QScrollArea { background-color: #000000; border: none; }
QScrollBar:vertical { background: #000000; width: 8px; margin: 0; }
QScrollBar::handle:vertical { background: #333333; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QToolTip { background-color: #111111; color: #ece6da; border: 1px solid #444444; padding: 4px; }
QMenu { background-color: #000000; color: #ece6da; border: 1px solid #333333; padding: 4px; }
QMenu::item { padding: 5px 24px 5px 12px; }
QMenu::item:selected { background-color: #222222; }
QLineEdit { background-color: #000000; color: #ece6da; border: 1px solid #444444; padding: 6px;
            selection-background-color: #444444; }
"""


class Grid(QWidget):
    """The shelf. Tiles keep their size; as many per row as fit, the rows centred."""

    def __init__(self):
        super().__init__()
        self.setObjectName("grid")
        self.tiles = []

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#000000"))
        p.end()

    def set_tiles(self, tiles):
        for old in self.tiles:
            old.hide()
            old.setParent(None)
            old.deleteLater()
        self.tiles = tiles
        for tile in tiles:
            tile.setParent(self)
            tile.show()
        self.relayout()

    def rows(self, width):
        n = art.columns(width)
        return n, math.ceil(len(self.tiles) / n)

    def heightForWidth(self, width):
        return self.rows(width)[1] * art.PITCH_Y

    def relayout(self):
        width = self.width()
        n, rows = self.rows(width)
        side = max(0, (width - n * art.PITCH_X) // 2)
        for i, tile in enumerate(self.tiles):
            tile.move(side + (i % n) * art.PITCH_X, (i // n) * art.PITCH_Y)
        if rows * art.PITCH_Y != self.height():  # the rows changed after the width did
            self.resize(width, rows * art.PITCH_Y)
        self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.relayout()

    def sizeHint(self):
        return QSize(art.PITCH_X, self.heightForWidth(max(self.width(), art.PITCH_X)))

    def minimumSizeHint(self):
        return QSize(0, 0)


class ShelfView(QScrollArea):
    """A scroll area that gives the shelf the viewport's whole width and just the height it needs,
    so the shelf lays its rows out itself and nothing in Qt's width-for-height sizing has a say
    about the tile size. No alignment is set: with one, the scroll area would resize the shelf
    itself, to avoid scroll bars."""

    def __init__(self, grid):
        super().__init__()
        self.setWidgetResizable(False)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(grid)

        # The viewport is a plain widget: it shows the palette's window colour, which the window
        # sets to night. (A stylesheet here would reach every tile below it and undo the buttons.)
        self.viewport().setAutoFillBackground(True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        grid = self.widget()
        width = self.viewport().width()
        grid.resize(width, grid.heightForWidth(width))


class Window(QMainWindow):
    def __init__(self, controller):
        super().__init__()
        self.controller = c = controller
        self.pixmaps = {}
        self.setWindowTitle(NAME)
        self.setWindowIcon(QIcon(str(art.LOGO)))
        self.resize(1240, 880)
        self.setMinimumWidth(2 * art.CARD_W + 2 * art.GRID_MARGIN)  # never narrower than two tiles
        central = QWidget()
        central.setObjectName("window")
        central.setAutoFillBackground(True)  # night whatever the desktop theme's window colour is
        palette = central.palette()
        for role in (QPalette.ColorRole.Window, QPalette.ColorRole.Base,
                     QPalette.ColorRole.AlternateBase, QPalette.ColorRole.Button):
            palette.setColor(role, QColor("#000000"))
        central.setPalette(palette)
        v = QVBoxLayout(central)
        v.setContentsMargins(art.GRID_MARGIN, 6, art.GRID_MARGIN, 4)
        v.setSpacing(6)
        v.addWidget(self.header())
        self.grid = Grid()
        self.view = ShelfView(self.grid)
        v.addWidget(self.view, 1)
        self.status = QLabel()
        art.set_font(self.status, art.BODY_FONT, 9)
        self.status.setStyleSheet(f"color: {DIM};")
        self.status.setFixedHeight(20)
        v.addWidget(self.status)
        self.setCentralWidget(central)
        c.changed.connect(self.rebuild)
        c.failed.connect(self.say)
        self.rebuild()

    def header(self):
        header = QWidget()
        h = QGridLayout(header)
        h.setContentsMargins(2, 4, 2, 4)
        h.setColumnStretch(0, 1)
        h.setColumnStretch(2, 1)  # equal room either side of the wordmark: it sits in the middle
        wordmark = QVBoxLayout()
        wordmark.setSpacing(2)
        logo = art.logo_pixmap()
        crest = QLabel(alignment=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        if logo:
            crest.setPixmap(logo)
        else:
            crest.setText(NAME)
            art.set_font(crest, art.BODY_FONT, 20, 700, 3)
        crest.setFixedWidth(220)
        wordmark.addWidget(crest)
        house = QLabel("ENGINEERING GAMES")
        art.set_font(house, art.BODY_FONT, 7.8, 700, 3)
        house.setStyleSheet(f"color: {DIM};")
        wordmark.addWidget(house)
        wordmark.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        h.addLayout(wordmark, 0, 1)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        h.addLayout(buttons, 0, 2)
        for text, tip, slot in (("ADD GAME", "A game you installed yourself: give its folder",
                                 self.add_game),
                                ("CHECK FOR UPDATES", "Read the published catalogue again",
                                 self.check_updates)):
            b = QPushButton(text, toolTip=tip)
            b.setObjectName("ghost")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            art.set_font(b, art.BODY_FONT, 8.5, 700, 2)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        buttons.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return header

    def check_updates(self):
        self.status.setText("Checking the catalogue\u2026")
        self.controller.refresh()

    # -- tiles ----------------------------------------------------------------------
    def rebuild(self):
        c = self.controller
        tiles = []
        for item in c.items():
            path = c.cover_file(item)
            tiles.append(Tile(item, c, self.pixmap(path) if path else None))
            if path is None:
                c.fetch_cover(item)
        for tile in tiles:
            tile.play.connect(c.start)
            tile.stop.connect(c.stop)
            tile.install.connect(c.install)
            tile.uninstall.connect(self.confirm_uninstall)
            tile.forget.connect(c.forget)
            tile.log.connect(self.open_log)
            tile.folder.connect(self.open_folder)
        self.grid.set_tiles(tiles)

    def pixmap(self, path):
        if path not in self.pixmaps:
            self.pixmaps[path] = art.cover_pixmap(path)
        return self.pixmaps[path]

    def tile(self, slug):
        return next((t for t in self.grid.tiles if t.slug == slug), None)

    # -- actions ------------------------------------------------------------------------
    def add_game(self):
        dialog = AddGameDialog(self)
        if dialog.exec():
            folder, title, command = dialog.values()
            record = self.controller.add_manual(folder, title, command)
            self.say(record.slug, f"Added. It is in the launcher and in the applications menu.")

    def confirm_uninstall(self, slug):
        item = self.controller.item(slug)
        if item and QMessageBox.question(
                self, "Uninstall", f"Remove {item.title()} and its files from this computer?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.controller.uninstall(slug)

    def open_log(self, slug):
        path = self.controller.log_of(slug)
        if path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            self.say("No log yet: the game has not been started.")

    def open_folder(self, slug):
        item = self.controller.item(slug)
        if item and item.dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(item.dir()).resolve())))

    def say(self, slug, text):
        item = self.controller.item(slug) if slug else None
        prefix = f"{item.title()}: " if item else ""
        self.status.setText(elide(self.status, f"{prefix}{text}"))


class AddGameDialog(QDialog):
    """A game the user installed themselves: its folder, a name, and what to start in it. The
    name and the command are filled in from the folder (its blackmetal.json, or an obvious
    script) and can be changed."""

    def __init__(self, parent=None, folder=""):
        super().__init__(parent)
        self.setWindowTitle("Add a game")
        self.setMinimumWidth(560)
        self.auto = {}
        form = QVBoxLayout(self)
        self.folder = self.line(form, "Folder", "Where the game is installed", browse=True)
        self.title = self.line(form, "Name", "As it shows on the tile")
        self.command = self.line(form, "Command to start it", "Relative to the folder, e.g. run.sh "
                              "or Grid.app/Contents/MacOS/Grid (on Windows: bin\\game.exe)")
        self.folder.editingFinished.connect(self.follow)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        for text, accept in (("CANCEL", False), ("ADD", True)):
            b = QPushButton(text)
            b.setObjectName("ghost" if not accept else "play")
            b.setFixedHeight(30)
            b.clicked.connect(lambda _=None, a=accept: self.accept() if a else self.reject())
            buttons.addWidget(b)
        form.addLayout(buttons)
        if folder:
            self.folder.setText(folder)
            self.follow()

    def line(self, form, label, tip, browse=False):
        caption = QLabel(label)
        art.set_font(caption, art.BODY_FONT, 9)
        caption.setStyleSheet(f"color: {DIM};")
        row = QHBoxLayout()
        edit = QLineEdit()
        edit.setPlaceholderText(tip)
        row.addWidget(edit, 1)
        if browse:
            b = QPushButton("BROWSE\u2026")
            b.setObjectName("ghost")
            b.clicked.connect(lambda: self.browse(edit))
            row.addWidget(b)
        form.addWidget(caption)
        form.addLayout(row)
        return edit

    def browse(self, edit):
        folder = QFileDialog.getExistingDirectory(self, "The game's folder", edit.text())
        if folder:
            edit.setText(folder)
            self.follow()

    def follow(self):
        folder = self.folder.text().strip()
        if not folder or not Path(folder).is_dir():
            return
        known = describe(folder)
        command = known.get("exec") or guess_command(folder)
        for edit, value in ((self.title, known.get("title") or Path(folder).stem),
                            (self.command, " ".join(command))):
            if edit.text().strip() in ("", self.auto.get(edit)):
                edit.setText(value)
            self.auto[edit] = value

    def values(self):
        folder = str(Path(self.folder.text().strip()).resolve())
        title = self.title.text().strip()
        text = self.command.text().strip()
        command = shlex.split(text, posix=not _platform.WINDOWS)
        return folder, title, [a.strip('"') for a in command]
