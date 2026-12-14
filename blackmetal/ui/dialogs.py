"""Two plain windows beside the painted one: a game's launch options, and the AI assistant.

They are Qt's own widgets, dressed to sit beside the stage: black, bone type, hairline rules, the
display face for the heading, 44 px controls, a 2 px bone ring on whatever has the keyboard."""
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from .. import assistant as ai
from . import art, theme

HAIR = "rgba(236, 230, 218, 0.28)"  # the stage's hairline: bone, thin
EDGE = "rgba(236, 230, 218, 0.45)"  # the edge of a control at rest
LIFT = "#2b2823"                    # a selected row (the menu's selected item)

STYLE = """
QDialog {{ background: {night}; }}
QWidget {{ color: {bone}; font-family: "{body}"; font-size: 16px; }}
QLabel {{ background: transparent; }}
QLabel#heading {{ font-family: "{display}"; font-size: 36px; font-weight: 500; }}
QLabel#kicker {{ color: {accent}; font-size: 15px; font-weight: 700; }}
QLabel#section {{ font-size: 17px; font-weight: 700; }}
QLabel[quiet="true"] {{ color: {ash}; font-size: 15px; }}
QFrame#rule {{ background: {hair}; border: none; max-height: 1px; min-height: 1px; }}

QLineEdit, QComboBox {{ background: {raised}; border: 1px solid {edge}; padding: 0 13px; min-height: 42px;
    color: {bone}; selection-background-color: {bone}; selection-color: {night}; }}
QLineEdit:focus, QComboBox:focus {{ border: 2px solid {bone}; padding: 0 12px; min-height: 40px; }}
QComboBox::drop-down {{ border: none; width: 36px; }}
QComboBox::down-arrow {{ image: url("{chevron}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {raised}; border: 1px solid {edge}; outline: 0; padding: 4px;
    selection-background-color: {lift}; selection-color: {bone}; }}
QComboBox QAbstractItemView::item {{ min-height: 36px; padding: 0 12px; }}

QPlainTextEdit, QListWidget {{ background: {raised}; border: 1px solid {hair}; padding: 8px; color: {bone};
    selection-background-color: {bone}; selection-color: {night}; outline: 0; }}
QPlainTextEdit:focus, QListWidget:focus {{ border: 2px solid {bone}; padding: 7px; }}
QListWidget::item {{ padding: 7px 10px; border-left: 3px solid transparent; }}
QListWidget::item:selected {{ background: {lift}; color: {bone}; border-left: 3px solid {bone}; }}

QPushButton {{ background: {night}; border: 1px solid {edge}; padding: 0 19px; min-height: 42px; color: {bone};
    font-weight: 500; }}
QPushButton:hover {{ background: {raised}; border-color: {bone}; }}
QPushButton:pressed {{ background: {lift}; }}
QPushButton:focus {{ border: 2px solid {bone}; padding: 0 18px; min-height: 40px; }}
QPushButton:disabled {{ color: {ash}; border: 1px dashed {hair}; background: {night}; }}
QPushButton[primary="true"] {{ background: {accent}; color: {night}; border: 4px solid {night}; padding: 0 20px;
    background-clip: padding; min-height: 44px; font-size: 17px; font-weight: 700; }}
QPushButton[primary="true"]:hover {{ background: {bone}; }}
QPushButton[primary="true"]:pressed {{ background: {ash}; }}
QPushButton[primary="true"]:focus {{ border: 4px double {bone}; padding: 0 20px; min-height: 44px; }}
QPushButton[primary="true"]:disabled {{ background: {night}; color: {ash}; border: 1px dashed {hair}; padding: 0 23px;
    min-height: 50px; }}
QPushButton[link="true"] {{ border: 1px solid transparent; background: transparent; padding: 0 10px; color: {bone}; }}
QPushButton[link="true"]:hover {{ border-color: {edge}; }}
QPushButton[link="true"]:focus {{ border: 2px solid {bone}; padding: 0 9px; }}
QPushButton[link="true"]:checked {{ border-color: {edge}; background: {raised}; }}

QFrame#risk {{ border: 2px solid {fault}; background: {raised}; }}
QFrame#risk QLabel#risk_title {{ color: {fault}; font-size: 17px; font-weight: 700; }}
QFrame#safe {{ border: 1px solid {hair}; background: {night}; }}
QCheckBox {{ spacing: 12px; min-height: 32px; background: transparent; font-weight: 500; }}
QCheckBox::indicator {{ width: 20px; height: 20px; border: 2px solid {bone}; background: {night}; }}
QCheckBox::indicator:checked {{ background: {bone}; image: url("{tick}"); }}
QCheckBox:focus {{ border-bottom: 2px solid {bone}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {edge}; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {bone}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {edge}; min-width: 28px; }}
"""


def style(accent=None):
    """The sheet for a dialog. `accent` is the game's colour (already lifted to carry text) for the kicker and
    the one filled button; bone where there is no game."""
    return STYLE.format(night=theme.NIGHT, bone=theme.BONE, ash=theme.ASH, raised=theme.RAISED, fault=theme.FAULT,
                        hair=HAIR, edge=EDGE, lift=LIFT, accent=accent or theme.BONE,
                        body=theme.BODY_FONT, display=theme.DISPLAY_FONT,
                        tick=(art.PACK / "assets" / "tick.svg").as_posix(),
                        chevron=(art.PACK / "assets" / "chevron.svg").as_posix())


def dress(dialog, accent=None):
    """The launcher's faces and colours on a dialog, however it was opened (the tests open one with no window)."""
    art.load_fonts()
    dialog.setStyleSheet(style(accent))
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.PlaceholderText, theme.rgba(theme.ASH))
    palette.setColor(QPalette.ColorRole.Window, theme.rgba(theme.NIGHT))
    dialog.setPalette(palette)


def heading(text, kicker=None):
    """The dialog's name in the display face, with the stage's small tracked line above it."""
    box = QVBoxLayout()
    box.setSpacing(2)
    if kicker:
        k = QLabel(kicker.upper())
        k.setObjectName("kicker")
        f = k.font()
        f.setLetterSpacing(f.SpacingType.AbsoluteSpacing, 15 * 0.12)
        k.setFont(f)
        box.addWidget(k)
    h = QLabel(text)
    h.setObjectName("heading")
    box.addWidget(h)
    return box


def rule():
    line = QFrame()
    line.setObjectName("rule")
    line.setFixedHeight(1)
    return line


def quiet(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setProperty("quiet", True)
    return label


def button(text, primary=False, link=False):
    b = QPushButton(text)
    if primary:
        b.setProperty("primary", True)
    if link:
        b.setProperty("link", True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def field_label(text):
    """A form's label, as tall as its 44 px field so the two share a centre line."""
    label = QLabel(text)
    label.setFixedHeight(44)
    return label


def form_layout():
    form = QFormLayout()
    form.setHorizontalSpacing(20)
    form.setVerticalSpacing(12)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return form


RESOLUTIONS = ("1280x720", "1600x900", "1920x1080", "2560x1440", "3840x2160")
PROVIDER_NAMES = {"anthropic": "Anthropic", "openai": "OpenAI", "custom": "Custom (any OpenAI-compatible server)"}
# What a risky change does, in the words the player must read before the tick.
RISKS = {"game": ("This adds a program from the internet",
                  "The launcher will download it from the address shown above and run it on this computer. "
                  "Approve it only if you know and trust where it comes from."),
         "plugin": ("This adds code that runs inside the launcher",
                    "A plugin can do anything the launcher can do: read and write your files, use the network. "
                    "Read the source above before you approve it.")}


def times(resolution):
    return resolution.replace("x", " × ")


class LaunchDialog(QDialog):
    """GPU, resolution, window mode, quality and vsync for one game. 'Auto' follows the machine."""

    def __init__(self, controller, slug, parent=None):
        super().__init__(parent)
        self.c, self.slug = controller, slug
        item = controller.item(slug)
        name = item.title() if item else slug
        self.setWindowTitle(f"{name}: launch options")
        dress(self, theme.accent_ink(item.accent()).name() if item else None)
        self.setMinimumWidth(520)
        machine = controller.machine()
        choice = controller.launch_choice(slug)
        from .. import launchopts
        best = launchopts.resolve(machine, {})

        form = form_layout()
        self.gpu = QComboBox()
        self.gpu.addItem(f"Auto ({best['gpu_name'] or 'whatever the system picks'})", "auto")
        for g in machine.gpus:
            self.gpu.addItem(f"{g.name}" + (f" ({g.vram_mb // 1024} GB)" if g.vram_mb >= 1024 else ""), str(g.index))
        self.resolution = QComboBox()
        self.resolution.addItem(f"Auto ({best['resolution'][0]} × {best['resolution'][1]})", "auto")
        for r in RESOLUTIONS:
            self.resolution.addItem(times(r), r)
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
            form.addRow(field_label(label), box)
            wanted = choice.get(key, "auto")
            at = box.findData(wanted)
            box.setCurrentIndex(at if at >= 0 else 0)
        note = quiet("Auto picks what suits this computer. The game is told when it starts; "
                     "a game may still let you change these inside.")
        save, cancel = button("Save", primary=True), button("Cancel")
        save.setDefault(True)
        save.clicked.connect(self.save)
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(save)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(0)
        layout.addLayout(heading(name, "Launch options"))
        layout.addSpacing(16)
        layout.addWidget(rule())
        layout.addSpacing(24)
        layout.addLayout(form)
        layout.addSpacing(20)
        layout.addWidget(note)
        layout.addSpacing(28)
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
        dress(self)
        cfg = self.secrets.config()
        ready = bool(cfg["key"]) or cfg["provider"] == "custom" or ask is not None

        # -- model settings: open until there is a key, then folded away behind one quiet button
        self.provider = QComboBox()
        for p in ai.PROVIDERS:
            self.provider.addItem(PROVIDER_NAMES.get(p, p), p)
        self.provider.setCurrentIndex(self.provider.findData(cfg["provider"]))
        self.model = QLineEdit(cfg["model"])
        self.key = QLineEdit(cfg["key"] if self.secrets.load().get("key") else "")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Paste an API key: it is kept on this computer only" if not cfg["key"] else
                                    "Taken from this computer's environment")
        self.url = QLineEdit(cfg["url"] if cfg["provider"] == "custom" else "")
        self.url.setPlaceholderText("The server's chat completions address")
        self.url_label = field_label("Address")
        form = form_layout()
        form.addRow(field_label("Provider"), self.provider)
        form.addRow(field_label("Model"), self.model)
        form.addRow(field_label("Key"), self.key)
        form.addRow(self.url_label, self.url)
        self.provider.currentIndexChanged.connect(self.provider_changed)
        save_key = button("Save model settings")
        save_key.clicked.connect(lambda: self.save_settings())
        self.settings = QWidget()
        box = QVBoxLayout(self.settings)
        box.setContentsMargins(0, 0, 0, 8)
        box.setSpacing(12)
        if not ready:
            box.addWidget(quiet("The assistant thinks with a model you choose. Give it a key once to begin."))
        box.addLayout(form)
        box.addWidget(save_key, 0, Qt.AlignmentFlag.AlignRight)
        box.addWidget(rule())
        self.settings_button = button("Model settings", link=True)
        self.settings_button.setCheckable(True)
        self.settings_button.setChecked(not ready)
        self.settings_button.toggled.connect(self.settings.setVisible)
        self.settings.setVisible(not ready)
        self._address_shown()

        # -- the conversation
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setPlaceholderText("Ask in plain words. For example:\n\n"
                                    "    add SuperTux from its GitHub releases\n"
                                    "    make the launcher dark blue\n"
                                    "    what games could I add that run on Linux?\n\n"
                                    "The assistant looks things up and proposes changes. It never makes one itself.")
        self.log.setMinimumHeight(96)
        self.request = QLineEdit()
        self.request.setPlaceholderText("What should the launcher do?")
        self.request.returnPressed.connect(self.send)
        self.send_button = button("Ask", primary=True)
        self.send_button.clicked.connect(self.send)
        ask_row = QHBoxLayout()
        ask_row.setSpacing(12)
        ask_row.addWidget(self.request, 1)
        ask_row.addWidget(self.send_button)

        # -- the proposals: a list, what the chosen one does, and the yes
        self.section = QLabel("Proposed changes")
        self.section.setObjectName("section")
        undo, safe = button("Undo the last change", link=True), button("Remove all changes", link=True)
        undo.clicked.connect(self.undo)
        safe.clicked.connect(self.reset)
        section_row = QHBoxLayout()
        section_row.setSpacing(4)
        section_row.addWidget(self.section)
        section_row.addStretch(1)
        section_row.addWidget(undo)
        section_row.addWidget(safe)
        self.empty = quiet("Nothing is waiting. When the assistant proposes a change it is listed here, "
                           "and nothing happens until you approve it.")
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self.show_proposal)
        self.detail = QPlainTextEdit(readOnly=True)
        self.detail.setMinimumHeight(96)
        self.risk = QFrame()
        self.risk.setObjectName("risk")
        self.risk_title = QLabel()
        self.risk_title.setObjectName("risk_title")
        self.risk_title.setWordWrap(True)
        self.risk_text = QLabel()
        self.risk_text.setWordWrap(True)
        self.read_it = QCheckBox("I have read what it does, and I want it")
        self.read_it.toggled.connect(self._gate)
        risk_box = QVBoxLayout(self.risk)
        risk_box.setContentsMargins(16, 12, 16, 12)
        risk_box.setSpacing(6)
        risk_box.addWidget(self.risk_title)
        risk_box.addWidget(self.risk_text)
        risk_box.addWidget(self.read_it)
        self.approve = button("Approve this change", primary=True)
        self.reject = button("Reject")
        self.approve.clicked.connect(self.approve_current)
        self.reject.clicked.connect(self.reject_current)
        self.hint = quiet("")
        self.hint.setWordWrap(False)
        decide = QHBoxLayout()
        decide.setSpacing(12)
        decide.addWidget(self.hint, 1)
        decide.addWidget(self.reject)
        decide.addWidget(self.approve)
        self.proposal = QWidget()
        pbox = QVBoxLayout(self.proposal)
        pbox.setContentsMargins(0, 0, 0, 0)
        pbox.setSpacing(12)
        pbox.addWidget(self.list)
        pbox.addWidget(self.detail, 1)
        pbox.addWidget(self.risk)
        pbox.addLayout(decide)

        top = QHBoxLayout()
        top.addLayout(heading("Assistant"))
        top.addStretch(1)
        top.addWidget(self.settings_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 24, 32, 28)
        layout.setSpacing(12)
        layout.addLayout(top)
        layout.addWidget(self.settings)
        layout.addWidget(self.log, 2)
        layout.addLayout(ask_row)
        layout.addSpacing(8)
        layout.addWidget(rule())
        layout.addLayout(section_row)
        layout.addWidget(self.empty)
        layout.addWidget(self.proposal, 3)
        self.refresh_proposals()
        self.resize(800, 800 if ready else 720)
        (self.request if ready else self.key).setFocus()

    # -- model settings ---------------------------------------------------------------
    def provider_changed(self):
        base = ai.PROVIDERS[self.provider.currentData()]
        self.model.setText(base["model"])
        self.url.setText(base["url"] if self.provider.currentData() == "custom" else "")
        self._address_shown()

    def _address_shown(self):
        """The address belongs to a custom server only: the other providers have their own."""
        custom = self.provider.currentData() == "custom"
        self.url.setVisible(custom)
        self.url_label.setVisible(custom)

    def save_settings(self, quietly=False):
        self.secrets.save(self.provider.currentData(), self.model.text().strip(), self.key.text().strip(), self.url.text().strip())
        if not quietly:
            self.say("Model settings saved.")
            self.settings_button.setChecked(False)

    def say(self, text):
        self.log.appendPlainText(text)

    # -- asking -----------------------------------------------------------------------
    def send(self):
        text = self.request.text().strip()
        if not text or not self.send_button.isEnabled():
            return
        self.request.clear()
        if self.key.text().strip() or self.provider.currentData() == "custom":
            self.save_settings(quietly=True)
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
        if kind == "final":
            self._last_final = text  # on_done is handed the same words: say them once
        self.say({"tool": "  looking: ", "proposal": "  proposal: ", "note": "  ", "final": ""}.get(kind, "") + text)

    def on_done(self, final):
        self.send_button.setEnabled(True)
        if final and not final == getattr(self, "_last_final", None):
            self.say(final)
        self.refresh_proposals()

    # -- deciding ---------------------------------------------------------------------
    def refresh_proposals(self):
        self.list.clear()
        proposals = self.assistant.proposals if self.assistant else []
        for p in proposals:
            title, _, risky = self.c.mods.describe(p["change"])
            self.list.addItem(title + ("   ·   read before approving" if risky else ""))
        some = bool(proposals)
        self.section.setText(f"Proposed changes · {len(proposals)} waiting" if some else "Proposed changes")
        self.empty.setVisible(not some)
        self.proposal.setVisible(some)
        if some:
            rows = min(len(proposals), 3)
            self.list.setFixedHeight(rows * self.list.sizeHintForRow(0) + 18)
            self.list.setCurrentRow(0)
        self.show_proposal(self.list.currentRow())

    def show_proposal(self, row):
        """What the chosen proposal does. A risky one (a program, code) shows its warning and an unticked box:
        every time, for every proposal, the tick comes before the yes."""
        self.read_it.setChecked(False)
        if not self.assistant or row < 0 or row >= len(self.assistant.proposals):
            self.detail.clear()
            self.risk.setVisible(False)
            self._gate()
            return
        p = self.assistant.proposals[row]
        title, lines, risky = self.c.mods.describe(p["change"])
        self.detail.setPlainText(f"{title}\n\nWhy: {p['why']}\n\n" + "\n".join(lines))
        self.risk.setVisible(risky)
        if risky:
            head, text = RISKS.get(p["change"]["kind"], RISKS["plugin"])
            self.risk_title.setText(head)
            self.risk_text.setText(text)
            self._fit_warning()
        self._gate()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_warning()

    def _fit_warning(self):
        """A wrapped label reports the height of its widest self: give the warning the height its words need
        at this width, so a narrow window never cuts a line of it."""
        for label in (self.risk_title, self.risk_text):
            width = max(120, self.risk.width() - 36)
            label.setMinimumHeight(max(0, label.heightForWidth(width)))

    def _risky(self, row):
        if not self.assistant or row < 0 or row >= len(self.assistant.proposals):
            return False
        return self.c.mods.describe(self.assistant.proposals[row]["change"])[2]

    def _gate(self, *_):
        """Approve is live only for a proposal that is safe, or one whose warning has been ticked."""
        row = self.list.currentRow()
        some = bool(self.assistant) and 0 <= row < len(self.assistant.proposals)
        risky = self._risky(row)
        self.reject.setEnabled(some)
        self.approve.setEnabled(some and (not risky or self.read_it.isChecked()))
        self.hint.setText("Tick the box above to approve." if risky and not self.read_it.isChecked() else
                          "It can be undone afterwards." if some else "")

    def approve_current(self):
        row = self.list.currentRow()
        if row < 0:
            return
        p = self.assistant.proposals[row]
        if self._risky(row) and not self.read_it.isChecked():
            self.say("Not approved: tick the box under the warning first.")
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
