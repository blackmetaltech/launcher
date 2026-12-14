"""Two plain windows beside the painted one: a game's launch options, and the AI assistant."""
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout)

from .. import assistant as ai
from . import theme

STYLE = """
QDialog, QWidget {{ background: {night}; color: {bone}; font-size: 15px; }}
QLineEdit, QPlainTextEdit, QComboBox, QListWidget {{ background: {raised}; border: 1px solid {ash}; padding: 6px; color: {bone}; }}
QPushButton {{ background: {raised}; border: 1px solid {ash}; padding: 8px 16px; color: {bone}; }}
QPushButton:hover, QPushButton:focus {{ border-color: {bone}; }}
QPushButton:disabled {{ color: {ash}; }}
QLabel[quiet="true"] {{ color: {ash}; }}
"""


def style():
    return STYLE.format(night=theme.NIGHT, bone=theme.BONE, ash=theme.ASH, raised=theme.RAISED)


RESOLUTIONS = ("1280x720", "1600x900", "1920x1080", "2560x1440", "3840x2160")


class LaunchDialog(QDialog):
    """GPU, resolution, window mode, quality and vsync for one game. 'Auto' follows the machine."""

    def __init__(self, controller, slug, parent=None):
        super().__init__(parent)
        self.c, self.slug = controller, slug
        item = controller.item(slug)
        self.setWindowTitle(f"{item.title() if item else slug}: launch options")
        self.setStyleSheet(style())
        self.setMinimumWidth(460)
        machine = controller.machine()
        choice = controller.launch_choice(slug)
        from .. import launchopts
        best = launchopts.resolve(machine, {})

        form = QFormLayout()
        self.gpu = QComboBox()
        self.gpu.addItem(f"Auto ({best['gpu_name'] or 'whatever the system picks'})", "auto")
        for g in machine.gpus:
            self.gpu.addItem(f"{g.name}" + (f" ({g.vram_mb // 1024} GB)" if g.vram_mb >= 1024 else ""), str(g.index))
        self.resolution = QComboBox()
        self.resolution.addItem(f"Auto ({best['resolution'][0]}x{best['resolution'][1]})", "auto")
        native = f"{best['resolution'][0]}x{best['resolution'][1]}"
        for r in RESOLUTIONS:
            self.resolution.addItem(r, r)
        self.mode = QComboBox()
        for label, value in (("Auto (fullscreen)", "auto"), ("Fullscreen", True), ("Windowed", False)):
            self.mode.addItem(label, value)
        self.quality = QComboBox()
        self.quality.addItem(f"Auto ({best['quality']})", "auto")
        for q in ("low", "medium", "high", "ultra"):
            self.quality.addItem(q.capitalize(), q)
        self.vsync = QComboBox()
        for label, value in (("Auto (on)", "auto"), ("On", True), ("Off", False)):
            self.vsync.addItem(label, value)
        for label, box, key in (("Graphics card", self.gpu, "gpu"), ("Resolution", self.resolution, "resolution"),
                                ("Window", self.mode, "fullscreen"), ("Quality", self.quality, "quality"),
                                ("Vertical sync", self.vsync, "vsync")):
            form.addRow(label, box)
            wanted = choice.get(key, "auto")
            at = box.findData(wanted)
            box.setCurrentIndex(at if at >= 0 else 0)
        note = QLabel("Auto picks what suits this computer. The game is told when it starts; "
                      "a game may still let you change these inside.")
        note.setWordWrap(True)
        note.setProperty("quiet", True)
        save, cancel = QPushButton("Save"), QPushButton("Cancel")
        save.clicked.connect(self.save)
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(save)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addLayout(row)

    def save(self):
        self.c.set_launch_choice(self.slug, gpu=self.gpu.currentData(), resolution=self.resolution.currentData(),
                                 fullscreen=self.mode.currentData(), quality=self.quality.currentData(),
                                 vsync=self.vsync.currentData())
        self.accept()


class _Bridge(QObject):
    event = Signal(str, str)
    done = Signal(str)


class AssistantDialog(QDialog):
    """Ask in words. The assistant looks things up and proposes; every proposal waits here for a yes."""

    def __init__(self, controller, parent=None, ask=None):
        super().__init__(parent)
        self.c = controller
        self.secrets = ai.Secrets(controller.home)
        self.ask = ask  # a replacement for the model (tests)
        self.assistant = None
        self.bridge = _Bridge()
        self.bridge.event.connect(self.on_event)
        self.bridge.done.connect(self.on_done)
        self.setWindowTitle("Assistant")
        self.setStyleSheet(style())
        self.resize(760, 720)
        cfg = self.secrets.config()

        self.provider = QComboBox()
        for p in ai.PROVIDERS:
            self.provider.addItem(p, p)
        self.provider.setCurrentIndex(self.provider.findData(cfg["provider"]))
        self.model = QLineEdit(cfg["model"])
        self.key = QLineEdit(cfg["key"] if self.secrets.load().get("key") else "")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("API key (kept on this computer only)" if not cfg["key"] else "")
        self.url = QLineEdit(cfg["url"] if cfg["provider"] == "custom" else "")
        self.url.setPlaceholderText("custom only: the chat completions address")
        form = QFormLayout()
        form.addRow("Provider", self.provider)
        form.addRow("Model", self.model)
        form.addRow("Key", self.key)
        form.addRow("Address", self.url)
        self.provider.currentIndexChanged.connect(self.provider_changed)
        save_key = QPushButton("Save model settings")
        save_key.clicked.connect(self.save_settings)

        self.log = QPlainTextEdit(readOnly=True)
        self.log.setPlaceholderText("Try: “add SuperTux from its GitHub releases”, “make the launcher dark blue”, "
                                    "“what games could I add that run on Linux?”")
        self.request = QLineEdit()
        self.request.setPlaceholderText("What should the launcher do?")
        self.request.returnPressed.connect(self.send)
        self.send_button = QPushButton("Ask")
        self.send_button.clicked.connect(self.send)
        ask_row = QHBoxLayout()
        ask_row.addWidget(self.request, 1)
        ask_row.addWidget(self.send_button)

        self.list = QListWidget()
        self.list.currentRowChanged.connect(self.show_proposal)
        self.detail = QPlainTextEdit(readOnly=True)
        self.approve = QPushButton("Approve this change")
        self.reject = QPushButton("Reject")
        self.approve.clicked.connect(self.approve_current)
        self.reject.clicked.connect(self.reject_current)
        self.approve.setEnabled(False)
        self.reject.setEnabled(False)
        decide = QHBoxLayout()
        decide.addWidget(self.approve)
        decide.addWidget(self.reject)
        undo, safe = QPushButton("Undo the last change"), QPushButton("Remove all changes")
        undo.clicked.connect(self.undo)
        safe.clicked.connect(self.reset)
        undo_row = QHBoxLayout()
        undo_row.addWidget(undo)
        undo_row.addWidget(safe)
        undo_row.addStretch(1)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(save_key, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.log, 3)
        layout.addLayout(ask_row)
        layout.addWidget(QLabel("Proposed changes (nothing happens until you approve it)"))
        layout.addWidget(self.list, 1)
        layout.addWidget(self.detail, 2)
        layout.addLayout(decide)
        layout.addLayout(undo_row)

    # -- model settings ---------------------------------------------------------------
    def provider_changed(self):
        base = ai.PROVIDERS[self.provider.currentData()]
        self.model.setText(base["model"])
        self.url.setText(base["url"] if self.provider.currentData() == "custom" else "")

    def save_settings(self):
        self.secrets.save(self.provider.currentData(), self.model.text().strip(), self.key.text().strip(), self.url.text().strip())
        self.say("Saved.")

    def say(self, text):
        self.log.appendPlainText(text)

    # -- asking -----------------------------------------------------------------------
    def send(self):
        text = self.request.text().strip()
        if not text or not self.send_button.isEnabled():
            return
        self.request.clear()
        self.save_settings() if self.key.text().strip() or self.provider.currentData() == "custom" else None
        config = self.secrets.config()
        if self.assistant is None:
            ask = self.ask or (lambda system, messages: ai.chat(config, system, messages))
            self.assistant = ai.Assistant(ask, self.c.mods, ai.context_for(self.c))
        self.say(f"> {text}")
        self.send_button.setEnabled(False)
        before = len(self.assistant.proposals)

        def work():
            try:
                final = self.assistant.run(text, lambda k, t: self.bridge.event.emit(k, t))
            except ai.AssistantError as e:
                final = str(e)
            except Exception as e:  # never a dead window
                final = f"Something went wrong: {e}"
            self.bridge.done.emit(final)
        self._before = before
        threading.Thread(target=work, daemon=True).start()

    def on_event(self, kind, text):
        self.say({"tool": "  looking: ", "proposal": "  proposal: ", "note": "  ", "final": ""}.get(kind, "") + text)

    def on_done(self, final):
        self.send_button.setEnabled(True)
        if final and not final == getattr(self, "_last_final", None):
            self.say(final)
        self.refresh_proposals()

    # -- deciding ---------------------------------------------------------------------
    def refresh_proposals(self):
        self.list.clear()
        for p in (self.assistant.proposals if self.assistant else []):
            title, _, _ = self.c.mods.describe(p["change"])
            self.list.addItem(title)
        if self.list.count():
            self.list.setCurrentRow(0)
        self.approve.setEnabled(self.list.count() > 0)
        self.reject.setEnabled(self.list.count() > 0)

    def show_proposal(self, row):
        if not self.assistant or row < 0 or row >= len(self.assistant.proposals):
            self.detail.clear()
            return
        p = self.assistant.proposals[row]
        title, lines, risky = self.c.mods.describe(p["change"])
        self.detail.setPlainText(f"{title}\n\nWhy: {p['why']}\n\n" + "\n".join(lines))

    def approve_current(self):
        row = self.list.currentRow()
        if row < 0:
            return
        p = self.assistant.proposals[row]
        title, _, risky = self.c.mods.describe(p["change"])
        if risky and QMessageBox.question(self, "Approve", f"{title}.\n\nYou have read what it does and want it?",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            self.apply(p["change"])
        except Exception as e:
            self.say(f"Not applied: {e}")
            return
        del self.assistant.proposals[row]
        self.refresh_proposals()

    def apply(self, change):
        self.c.mods.apply(change)
        if change["kind"] == "game":
            self.c.reload_games()
            self.say(f"Added {change['entry'].get('title')}: it is in the list, ready to install.")
        elif change["kind"] == "theme":
            self.say("Colours saved: restart the launcher to see them.")
        else:
            self.say("Plugin saved: restart the launcher to run it.")

    def reject_current(self):
        row = self.list.currentRow()
        if row >= 0:
            del self.assistant.proposals[row]
            self.refresh_proposals()

    def undo(self):
        self.say("Undone." if self.c.mods.rollback() else "Nothing to undo.")
        self.c.reload_games()

    def reset(self):
        if QMessageBox.question(self, "Remove all changes", "Remove every colour, game and plugin the assistant added?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.c.mods.reset()
            self.c.reload_games()
            self.say("All changes removed. Restart to see the original colours.")
