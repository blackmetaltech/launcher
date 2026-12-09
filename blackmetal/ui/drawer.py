"""The Add game drawer: a panel that slides in from the right (DESIGN 2.7). It asks the same three
things as before: the folder, a name and what to start."""
import shlex
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from .. import platform as _platform
from ..library import describe, guess_command
from . import theme
from .theme import ASH, BONE, RAISED, rgba
from .widgets import StageButton


class Drawer(QWidget):
    submitted = Signal()
    cancelled = Signal()

    def __init__(self, stage):
        super().__init__(stage)
        self.stage = stage
        self.auto = {}
        m = stage.m
        self.setAutoFillBackground(False)
        v = QVBoxLayout(self)
        v.setContentsMargins(m.px(32), m.px(40), m.px(32), m.px(32))
        v.setSpacing(0)
        self.heading = QLabel("Add a game")
        self.heading.setFont(theme.role_font("heading", m))
        # the application's style sheet gives every widget the body family, and a style sheet beats setFont:
        # the display face has to be asked for in a style sheet of the heading's own
        self.heading.setStyleSheet(f"color: {BONE}; font-family: '{theme.DISPLAY_FONT}'; font-weight: 500;"
                                   f" font-size: {m.tx(36)}px;")
        v.addWidget(self.heading)
        v.addSpacing(m.px(24))
        self.folder = self.line(v, "Folder", "Where the game is installed")
        browse = StageButton(stage, "Browse", "secondary", parent=self)
        browse.clicked.connect(self.browse)
        self.browse_button = browse
        self.title = self.line(v, "Name", "As it shows in the library")
        self.command = self.line(v, "Command to start it", "Relative to the folder, e.g. run.sh or bin\\game.exe")
        self.folder.editingFinished.connect(self.follow)
        for edit in (self.folder, self.title, self.command):
            edit.textChanged.connect(self.check)
        v.addStretch(1)
        row = QHBoxLayout()
        row.setSpacing(m.px(12))
        self.add = StageButton(stage, "Add", "fill", "primary", parent=self)
        self.cancel = StageButton(stage, "Cancel", "text", parent=self)
        self.add.clicked.connect(self.submitted)
        self.cancel.clicked.connect(self.cancelled)
        self.add.set_look("fill", "primary", m.tx(18), "Add")
        self.cancel.set_look("text", "button", m.tx(16), "Cancel")
        self.add.setFixedSize(*m.primary)
        self.cancel.setFixedSize(QFontMetricsF(self.cancel.font()).horizontalAdvance("Cancel") + 24, m.secondary_h)
        row.addWidget(self.add)
        row.addWidget(self.cancel)
        row.addStretch(1)
        v.addLayout(row)
        self.finish()
        self.restyle()
        self.check()

    def line(self, form, label, tip):
        m = self.stage.m
        caption = QLabel(label)
        caption.setFont(theme.role_font("button", m))
        caption.setStyleSheet(f"color: {ASH};")
        edit = QLineEdit()
        edit.setPlaceholderText(tip)
        edit.setFont(theme.role_font("button", m))
        edit.setFixedHeight(max(44, m.secondary_h))
        form.addWidget(caption)
        form.addSpacing(m.px(6))
        if label == "Folder":
            row = QHBoxLayout()
            row.setSpacing(m.px(8))
            row.addWidget(edit, 1)
            self._folder_row = row
            form.addLayout(row)
        else:
            form.addWidget(edit)
        form.addSpacing(m.px(18))
        return edit

    def finish(self):
        """Put the Browse button beside the folder field (it is made after the field)."""
        self._folder_row.addWidget(self.browse_button)
        m = self.stage.m
        self.browse_button.set_look("secondary", "button", m.tx(16), "Browse")
        self.browse_button.setFixedSize(round(QFontMetricsF(self.browse_button.font()).horizontalAdvance("Browse")) + 2 * m.px(22),
                                        max(44, m.secondary_h))

    def restyle(self):
        ink = self.stage.ink.name()
        self.setStyleSheet(
            f"QLineEdit {{ background-color: {RAISED}; color: {BONE}; border: 1px solid rgba(236,230,218,90);"
            f" padding: 0 12px; selection-background-color: {ink}; selection-color: #000000; }}"
            f"QLineEdit:focus {{ border: 2px solid {ink}; }}")

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#000000"))  # opaque: the print, the top bar and the rail must not show through
        p.fillRect(0, 0, 1, self.height(), rgba(BONE, 0.18))
        p.end()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            event.accept()
        else:
            super().keyPressEvent(event)

    # -- the fields -----------------------------------------------------------------------
    def check(self):
        ok = Path(self.folder.text().strip()).is_dir() and bool(self.title.text().strip())
        self.add.setEnabled(ok)

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, "The game's folder", self.folder.text())
        if folder:
            self.folder.setText(folder)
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
        command = shlex.split(self.command.text().strip(), posix=not _platform.WINDOWS)
        return folder, title, [a.strip('"') for a in command]

    def reset(self, folder=""):
        self.auto = {}
        for edit in (self.folder, self.title, self.command):
            edit.clear()
        if folder:
            self.folder.setText(folder)
            self.follow()
