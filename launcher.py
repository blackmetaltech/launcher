#!/usr/bin/env python3
"""BLACKMETAL launcher: lists the games in this folder and starts them with `make run`.

For this machine only. It runs whatever is checked out in each game folder and
never touches a game repo; its only output is launcher/logs/<slug>.log.
"""
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONFIG = HERE / "games.json"
FONTS = HERE / "fonts"
LOGO = HERE / "assets" / "logo.png"
LOGS = HERE / "logs"
NAME = "BLACKMETAL"  # the window, the menu entry and the docs all carry this name
STOP_GRACE_S = 5
# The look of blackmetal.tech (blackmetaltech/site/style.css): night, bone, dim, a hairline rule,
# a serif for display and a sans for everything else.
NIGHT, BONE, DIM, RULE = "#000000", "#ece6da", "#8d8d8d", "#222222"
DISPLAY_FONT, BODY_FONT = "Cormorant Garamond", "Alegreya Sans"
# Tiles keep this size at every window size; the grid changes its number of columns instead.
TILE_W, TILE_H = 384, 420
COVER_W, COVER_H = TILE_W, 216
TEXT_W = TILE_W - 28  # text width inside the tile's padding
PAD = 9  # room around each tile for its glow; it is also the gap between tiles
TILE_GAP, GRID_MARGIN = 0, 12
CARD_RADIUS = 0
TILE_BG = (0, 0, 0)

def columns(width):
    """Tiles per row that fit in a usable `width` (the room the tiles themselves get)."""
    return max(1, (width + TILE_GAP) // (TILE_W + 2 * PAD + TILE_GAP))


def register_fonts():
    """Show the launcher's own copies of the site's two typefaces to this process.

    Neither is installed on the machine and both are loaded from Google Fonts on the site; they
    ship in launcher/fonts (SIL Open Font License). fontconfig, which GTK already uses, takes a
    private folder for the running process. Returns {family: file} as resolved from that folder,
    or None for a family that could not be loaded (the stylesheet then falls back to a serif)."""
    found = {DISPLAY_FONT: None, BODY_FONT: None}
    if not FONTS.is_dir():
        return found
    try:
        import ctypes
        fc = ctypes.CDLL("libfontconfig.so.1")
    except OSError:
        return found
    c = ctypes
    fc.FcConfigGetCurrent.restype = c.c_void_p
    fc.FcConfigAppFontAddDir.argtypes = [c.c_void_p, c.c_char_p]
    fc.FcConfigAppFontAddDir.restype = c.c_int
    fc.FcConfigSetCurrent.argtypes = [c.c_void_p]
    fc.FcNameParse.argtypes = [c.c_char_p]
    fc.FcNameParse.restype = c.c_void_p
    fc.FcFontMatch.argtypes = [c.c_void_p, c.c_void_p, c.POINTER(c.c_int)]
    fc.FcFontMatch.restype = c.c_void_p
    fc.FcPatternGetString.argtypes = [c.c_void_p, c.c_char_p, c.c_int, c.POINTER(c.c_char_p)]
    fc.FcPatternGetString.restype = c.c_int
    config = fc.FcConfigGetCurrent()
    if not fc.FcConfigAppFontAddDir(config, os.fsencode(FONTS)):
        return found
    fc.FcConfigSetCurrent(config)  # the match cache only sees the new folder after this
    for family in found:
        pattern = fc.FcNameParse(f"{family}:weight=regular".encode())
        file_ = c.c_char_p()
        match = fc.FcFontMatch(config, pattern, c.byref(c.c_int()))  # fontconfig insists on a result slot
        found_it = match and fc.FcPatternGetString(match, b"file", 0, c.byref(file_)) == 0  # 0: a match
        path = os.fsdecode(file_.value) if found_it and file_.value else ""
        if os.path.realpath(path).startswith(os.path.realpath(FONTS)):
            found[family] = path
    return found


def accent_rgb(accent):
    """'#rrggbb' as 0..1 floats."""
    return tuple(int(accent[i:i + 2], 16) / 255 for i in (1, 3, 5))


BASE_CSS = """
window { background-color: %s; }
.titlebar { background-color: %s; border-color: %s; }
.titlebar .title { color: %s; }
.house { color: %s; font-family: "%s"; font-size: 78%%; font-weight: 700; letter-spacing: 3px; }
.section { color: %s; font-family: "%s"; font-size: 88%%; font-weight: 700; letter-spacing: 3px;
           border-bottom: 1px solid %s; padding-bottom: 8px; }
.tile { background-color: %s; border: 1px solid %s; }
.title { color: %s; font-family: "%s"; font-size: 165%%; font-weight: 600; letter-spacing: 2px; }
.variant .title { font-size: 130%%; }
.dim { color: %s; font-family: "%s"; font-size: 90%%; }
.state { color: %s; font-family: monospace; font-size: 88%%; }
.switchrow { color: %s; font-family: "%s"; font-size: 95%%; }
switch { background-color: #2a2a2a; border-color: #444444; }
switch:checked { background-color: %s; }
button.play { padding: 8px 16px; min-width: 64px; font-size: 100%%; font-weight: 700;
              letter-spacing: 2px; border-radius: 2px; border: none;
              box-shadow: none; background-color: %s; color: %s; font-family: "%s"; }
button.play:hover { background-color: #ffffff; }
button.play label { color: %s; font-weight: 700; letter-spacing: 2px; }
button.play:disabled { opacity: 0.35; }
button.icon { padding: 5px 8px; min-width: 34px; border-radius: 2px; border: 1px solid #444444;
              background-color: rgba(0, 0, 0, 0.7); color: %s; box-shadow: none; }
button.icon:hover { border-color: %s; }
button.icon:disabled { opacity: 0.35; }
""" % (
    NIGHT, NIGHT, RULE, BONE,
    DIM, BODY_FONT,
    DIM, BODY_FONT, RULE,
    NIGHT, RULE,
    BONE, DISPLAY_FONT,
    DIM, BODY_FONT,
    DIM,
    BONE, BODY_FONT,
    BONE,
    BONE, NIGHT, BODY_FONT,
    NIGHT,
    BONE,
    BONE,
)


def game_css(game):
    """What is specific to one game's tile: bone border under the pointer, and while the game
    runs its accent colour on the border and the state line. Everything else on a tile is the
    site's black and bone."""
    slug, accent = game.slug, game.accent
    return (
        f"#card-{slug}.hover {{ border-color: {BONE}; }}\n"
        f"#card-{slug}.running {{ border-color: {accent}; }}\n"
        f"#state-{slug}.running {{ color: {accent}; font-weight: 700; }}\n")


@dataclass(frozen=True)
class Game:
    slug: str
    kind: str
    repo: str
    title: str
    teaches: str
    accent: str
    note: str
    run: list = None
    fresh: list = None
    cover: list = None

    @property
    def path(self):
        return ROOT / self.repo


def run(cmd, cwd=None, timeout=10):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)


def load_config(path=CONFIG):
    data = json.loads(Path(path).read_text())
    games = []
    for entry in data["games"]:
        games.append(Game(**{**entry, "run": entry.get("run", ["make", "run"])}))
    return games


def cover_path(game):
    """The first cover image of the game's candidates that exists, or None."""
    for rel in game.cover or []:
        path = Path(rel) if Path(rel).is_absolute() else game.path / rel
        if path.is_file():
            return path
    return None


def repo_exists(repo, cmd=("make", "run")):
    """True when the start command has something to run: a Makefile for make, else the script itself."""
    if cmd[0] == "make":
        return (Path(repo) / "Makefile").is_file()
    return (Path(repo) / cmd[-1]).is_file()


def gitify(repo, branch=None):
    """Make an empty git repo at `repo` (test helper; `git init` has no -C option)."""
    run(["git", "init", "-q"] + (["-b", branch] if branch else []), cwd=repo)


def git_info(repo):
    """Return (branch, has uncommitted changes). ("", False) when not a git repo."""
    repo = Path(repo)
    head = run(["git", "-C", str(repo), "symbolic-ref", "--short", "-q", "HEAD"])
    if not head.returncode:
        branch = head.stdout.strip()
    else:
        commit = run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"])
        if commit.returncode:  # not a git repo
            return "", False
        branch = f"detached at {commit.stdout.strip()}"
    status = run(["git", "-C", str(repo), "status", "--porcelain"]).stdout
    return branch, bool(status.strip())


def launch(repo, log_path, cmd):
    LOGS.mkdir(exist_ok=True)
    log = open(log_path, "w")
    try:
        # Own session, so stopping ends make and everything under it.
        return subprocess.Popen(cmd, cwd=str(repo), stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True)
    finally:
        log.close()  # the child keeps its own copy of the descriptor


def sidecar_pids(repo):
    """Processes running a script from this game's godot/sidecar folder (Godot launches the Node bridge itself).

    The match is anchored to an interpreter command so an editor or `tail` that merely names a file
    in that folder is never taken for a sidecar."""
    marker = str(Path(repo).resolve() / "godot" / "sidecar") + "/"
    pattern = rf"^(\S*/)?(node|python[0-9.]*) {re.escape(marker)}"
    out = run(["pgrep", "-f", pattern]).stdout
    protect = {os.getpid(), os.getppid()}  # never signal ourselves or the terminal that started us
    return [int(p) for p in out.split() if int(p) not in protect]


def wait_for_pids(repo, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if sidecar_pids(repo):
            return True
        time.sleep(0.05)
    return False


def _end(pids, sig):
    for pid in pids:
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass


def _parent(pid):
    out = run(["ps", "-o", "ppid=", "-p", str(pid)]).stdout.strip()
    return int(out) if out else -1


def owned_sidecars(proc, repo):
    """Sidecars of this game that Godot started, identified before the group is ended.

    Only processes whose parent is in our own process group count, so a sidecar that
    another session started for the same game is never touched."""
    if not repo:
        return []
    members = {int(p) for p in run(["pgrep", "-g", str(proc.pid)]).stdout.split()} | {proc.pid}
    return [p for p in sidecar_pids(repo) if _parent(p) in members]


def stop(proc, repo=None):
    """End the game: its process group first, then any sidecar that outlived it."""
    orphans = owned_sidecars(proc, repo)
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        else:
            try:
                proc.wait(timeout=STOP_GRACE_S)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
    if orphans:
        time.sleep(0.5)  # give the ones that die with Godot time to die
        _end([p for p in orphans if Path(f"/proc/{p}").exists()], signal.SIGTERM)
        time.sleep(1)
        _end(orphans, signal.SIGKILL)


def wait_for_log(log_path, text, timeout=5):
    """Block until `text` shows up in the log (empty text: until make has started)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            content = Path(log_path).read_text()
        except OSError:
            content = ""
        if text in content:
            return True
        time.sleep(0.05)
    return False


def rounded_top_path(cr, wd, ht):
    cr.rectangle(0, 0, wd, ht)


class Cover(Gtk.DrawingArea):
    """The tile's picture: the game's own art, centre-cropped to the cover, square like the site."""

    def __init__(self, game):
        super().__init__()
        self.set_size_request(COVER_W, COVER_H)
        self.pixbuf = None
        path = cover_path(game)
        if path:
            try:
                self.pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(path))
            except GLib.Error:
                self.pixbuf = None
        self.connect("draw", lambda _w, cr: self.on_draw(cr))

    def on_draw(self, cr):
        wd, ht = self.get_allocated_width(), self.get_allocated_height()
        rounded_top_path(cr, wd, ht)
        cr.clip()
        if self.pixbuf:
            pw, ph = self.pixbuf.get_width(), self.pixbuf.get_height()
            scale = max(wd / pw, ht / ph)
            cr.save()  # the cr still carries GTK's offset to this widget: only save/restore, never reset it
            cr.translate((wd - pw * scale) / 2, (ht - ph * scale) / 2)
            cr.scale(scale, scale)
            Gdk.cairo_set_source_pixbuf(cr, self.pixbuf, 0, 0)
            cr.paint()
            cr.restore()
        else:  # no art yet: a quiet grey fading into the night
            grad = cairo.LinearGradient(0, 0, wd, ht)
            grad.add_color_stop_rgb(0, 0.10, 0.10, 0.10)
            grad.add_color_stop_rgb(1, *TILE_BG)
            cr.set_source(grad)
            cr.paint()
            cr.set_source_rgba(1, 1, 1, 0.10)
            for i in range(1, 7):
                cr.arc(wd * 0.8, ht * 0.2, i * 26, 0, 6.28319)
                cr.stroke()
        return False


def button(label, icon, tooltip, css="", flat=True):
    b = Gtk.Button(label=label, always_show_image=True, image_position=Gtk.PositionType.LEFT,
                   relief=Gtk.ReliefStyle.NONE if flat else Gtk.ReliefStyle.NORMAL,
                   tooltip_text=tooltip)
    b.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
    if css:
        b.get_style_context().add_class(css)
    return b


def section_label(text):
    """A shelf heading as on the site: small, wide-spaced capitals in dim grey over a hairline rule."""
    label = Gtk.Label(label=text.upper(), halign=Gtk.Align.FILL, xalign=0, margin_top=14)
    label.get_style_context().add_class("section")
    return label


def crest_widget():
    """The header's title: the site's wordmark over its house line, or just the name if the
    picture is missing."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    if LOGO.is_file():
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(str(LOGO), 220, 81)
            crest = Gtk.Image.new_from_pixbuf(pixbuf)
        except GLib.Error:
            crest = None
    else:
        crest = None
    if crest is None:
        crest = Gtk.Label(label=NAME)
    box.pack_start(crest, False, False, 0)
    house = Gtk.Label(label="ENGINEERING GAMES \u00b7 THIS MACHINE")
    house.get_style_context().add_class("house")
    box.pack_start(house, False, False, 0)
    box.crest, box.crest_path = crest, str(LOGO) if LOGO.is_file() else None
    return box


def rounded_path(cr, x, y, wd, ht, r):
    r = min(r, wd / 2, ht / 2)
    cr.move_to(x + r, y)
    cr.arc(x + wd - r, y + r, r, 4.71239, 6.28319)
    cr.arc(x + wd - r, y + ht - r, r, 0, 1.5708)
    cr.arc(x + r, y + ht - r, r, 1.5708, 3.14159)
    cr.arc(x + r, y + r, r, 3.14159, 4.71239)
    cr.close_path()


class Card(Gtk.Box):
    """One game: a fixed-size tile (name, cover, live branch and state, the buttons). While the
    game runs its accent colour glows around the tile; that glow is what the card paints.
    The tile itself is `self.tile`."""

    STEPS = 6  # rings of the glow, each fainter

    def __init__(self, game, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.game = game
        self.app = app
        self.proc = None
        self.watch = None
        self.base = ""
        self.ticking = False
        self.tick_id = 0
        self.set_size_request(TILE_W + 2 * PAD, TILE_H + 2 * PAD)
        self.set_halign(Gtk.Align.FILL)
        self.connect("draw", self.on_draw)

        tile = Gtk.EventBox(name=f"card-{game.slug}")
        self.tile = tile
        style = tile.get_style_context()
        style.add_class("tile")
        if game.kind == "variant":
            style.add_class("variant")
        self.add_provider(tile, app.css)
        tile.set_size_request(TILE_W, TILE_H)
        for side in (tile.set_margin_start, tile.set_margin_end, tile.set_margin_bottom):
            side(PAD)
        tile.set_margin_top(0)
        tile.set_halign(Gtk.Align.CENTER)
        tile.set_valign(Gtk.Align.CENTER)  # the tile is never stretched: it is its own minimum size
        tile.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        tile.connect("enter-notify-event", lambda *_: self._hover(True))
        tile.connect("leave-notify-event", lambda *_: self._hover(False))

        # As on the site: the name in the display serif, then the picture whole, then the facts.
        self.title = Gtk.Label(label=game.title, halign=Gtk.Align.START, xalign=0, wrap=True,
                               max_width_chars=40, margin_start=14, margin_end=14, margin_top=12,
                               margin_bottom=10)
        self.title.get_style_context().add_class("title")
        cover = Cover(game)

        self.state = Gtk.Label(halign=Gtk.Align.START, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.state.set_size_request(TEXT_W, -1)  # a long branch line is cut, never the tile widened
        self.state.set_name(f"state-{game.slug}")
        self.state.get_style_context().add_class("state")
        self.note = Gtk.Label(label=game.note, halign=Gtk.Align.START, xalign=0, wrap=True,
                               max_width_chars=52, ellipsize=Pango.EllipsizeMode.END, lines=2)
        self.note.set_size_request(TEXT_W, -1)
        self.note.get_style_context().add_class("dim")

        self.play = button("PLAY", "media-playback-start", "Start the game", css="play")  # capitals: GTK 3 has no text-transform
        self.play.set_hexpand(True)
        self.play.connect("clicked", lambda _b: app.start(game))
        self.stop_btn = button("", "media-playback-stop", "Stop the game", css="icon")
        self.stop_btn.set_sensitive(False)
        self.stop_btn.connect("clicked", lambda _b: app.stop(game))
        log = button("", "view-app-grid-symbolic", "Output of the last start", css="icon")
        log.connect("clicked", lambda _b: app.open(LOGS / f"{game.slug}.log", game))
        folder = button("", "folder-open", "Open the game's folder", css="icon")
        folder.connect("clicked", lambda _b: app.open(game.path, game))

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        controls.set_hexpand(True)  # so Play fills the row up to the round buttons
        controls.pack_start(self.play, True, True, 8)
        for b in (self.stop_btn, log, folder):
            controls.pack_start(b, False, False, 0)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, border_width=14)
        body.pack_start(self.state, False, False, 0)
        body.pack_start(self.note, False, False, 0)
        body.pack_end(controls, False, False, 0)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        inner.pack_start(self.title, False, False, 0)
        inner.pack_start(cover, False, False, 0)
        inner.pack_start(body, True, True, 0)
        # A frame of exactly the tile size. It never asks for more than that, whatever the content
        # wants: the content is laid out at 384 x 420 and anything beyond is clipped.
        frame = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                   vscrollbar_policy=Gtk.PolicyType.NEVER, shadow_type=Gtk.ShadowType.NONE)
        frame.set_overlay_scrolling(False)
        frame.set_size_request(TILE_W, TILE_H)
        inner.set_size_request(TILE_W, TILE_H)
        frame.add(inner)
        tile.add(frame)
        self.inner, self.controls = inner, controls
        self.pack_start(tile, True, True, 0)

    @staticmethod
    def add_provider(widget, css):
        widget.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    # -- glow ------------------------------------------------------------------
    def _hover(self, on):
        ctx = self.tile.get_style_context()
        ctx.add_class("hover") if on else ctx.remove_class("hover")
        self.queue_draw()

    def on_draw(self, _widget, cr):
        """The accent colour glowing around the tile while the game runs, breathing. A tile that
        is not running paints nothing: black, a hairline rule, and the picture, as on the site."""
        wd, ht = self.get_allocated_width(), self.get_allocated_height()
        if self.proc is None or wd <= 2 * PAD or ht <= 2 * PAD:
            return False
        strength = 0.75 + 0.25 * (0.5 + 0.5 * math.sin(GLib.get_monotonic_time() / 1e6 * 3.5))
        r, g, b = accent_rgb(self.game.accent)
        for i in range(self.STEPS, 0, -1):  # outermost ring first
            spread = PAD * i / self.STEPS
            rounded_path(cr, PAD - spread, PAD - spread, wd - 2 * (PAD - spread),
                         ht - 2 * (PAD - spread), 2 + spread)
            cr.set_source_rgba(r, g, b, strength * 0.11)
            cr.fill()
        return False  # the tile paints over the middle

    def _tick(self, *_):
        self.queue_draw()
        return True

    def set_ticking(self, on):
        """Run the pulse callback while the game runs, and only then."""
        if on and not self.ticking:
            self.tick_id = self.add_tick_callback(self._tick)
        elif not on and self.ticking:
            self.remove_tick_callback(self.tick_id)
        self.ticking = on

    # -- state -----------------------------------------------------------------
    def _show_state(self, word):
        mark = "\u25cf " if word == "Running" else ""
        self.state.set_text(f"{mark}{word} \u00b7 {self.base}")

    def set_running(self, running):
        self._show_state("Running" if running else "Not running")
        self.play.set_sensitive(not running and repo_exists(self.game.path, self.game.run))
        self.stop_btn.set_sensitive(running)
        ctx = self.tile.get_style_context()
        ctx.add_class("running") if running else ctx.remove_class("running")
        self.set_ticking(running)
        self.queue_draw()

    def set_repo_info(self, branch, dirty):
        if not repo_exists(self.game.path, self.game.run):
            self.base = "folder missing, or nothing to start"
        elif branch:
            self.base = branch + (" \u2022 uncommitted changes" if dirty else "")
        else:
            self.base = "not a git repo"
        self.set_running(False)

    def on_exited(self):
        self.watch = None
        self.proc = None
        self.set_running(False)
        self._show_state("Stopped")


class Launcher(Gtk.Application):
    def __init__(self, application_id=None):
        # The launcher is single-instance per id. Tests and `make shot` pass their own id so they
        # get their own window and never open one in a launcher that is already running.
        super().__init__(application_id=application_id or os.environ.get(
            "BLACKMETAL_APP_ID", "in.ixaxaar.blackmetal.launcher"))
        self.cards = {}

    def do_activate(self):
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
        register_fonts()  # before anything is measured: the typefaces decide the sizes
        games = load_config()
        self.css = Gtk.CssProvider()
        per_game = "".join(game_css(g) for g in games)
        self.css.load_from_data((BASE_CSS + per_game).encode())
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css,
                                                    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.win = win = Gtk.ApplicationWindow(application=self, title=NAME, default_width=1240,
                                                default_height=880)
        # Never narrower than two tiles side by side; tiles keep their size, so this is a hard floor.
        self.min_width = 2 * TILE_W + 4 * PAD + 2 * GRID_MARGIN

        # The title is for the window manager and the tabs; the header itself shows the wordmark.
        header = Gtk.HeaderBar(title=NAME, show_close_button=True,
                               decoration_layout=":minimize,maximize,close")
        header_title = crest_widget()
        self.crest, self.crest_path = header_title.crest, header_title.crest_path
        header.set_custom_title(header_title)
        header.get_style_context().add_provider(self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.variants = Gtk.Switch(active=True, valign=Gtk.Align.CENTER, tooltip_text=(
            "Show the extra worktree folders (other branches of a game)"))
        self.variants.connect("state-set", lambda *_: self.show_variants(self.variants.get_active()))
        switch_label = Gtk.Label(label="Worktree variants", margin_end=8)
        switch_label.get_style_context().add_class("switchrow")
        header.pack_end(self.variants)
        header.pack_end(switch_label)
        win.set_titlebar(header)

        # Two shelves: the games, and below them the extra worktree folders of some of them.
        self.sections = {kind: self.make_shelf() for kind in ("game", "variant")}
        self.variants_block = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.variants_block.pack_start(section_label("Worktree variants"), False, False, 0)
        self.variants_block.pack_start(self.sections["variant"], False, False, 0)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=GRID_MARGIN)
        content.pack_start(section_label("Games"), False, False, 0)
        content.pack_start(self.sections["game"], False, False, 0)
        content.pack_start(self.variants_block, False, False, 12)

        for g in games:
            card = Card(g, self)
            self.cards[g.slug] = card
            self.add_to_shelf(self.sections["game" if g.kind == "game" else "variant"], card)

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                    vscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
        scroll.add(content)
        # Never narrower than two tiles, asked of the window manager for the scroll area (the
        # window's content); hold_the_floor makes sure of it.
        self.content = scroll
        floor = Gdk.Geometry()
        floor.min_width, floor.min_height = self.min_width, 480
        win.set_geometry_hints(scroll, floor, Gdk.WindowHints.MIN_SIZE)
        self.reflow_pending = False
        self.width_now = 0
        self.widening = False
        scroll.connect("size-allocate", self.width_changed)
        win.add(scroll)
        win.show_all()
        self.show_variants(True)

        threading.Thread(target=self._load_repo_info, daemon=True).start()

    # -- layout ----------------------------------------------------------------
    def make_shelf(self):
        """A shelf of tiles. A GtkLayout on which reflow places each tile at exact coordinates:
        its minimum is one tile wide, so the window can always shrink, and nothing in GTK's
        width-for-height sizing gets a say about the tile size."""
        shelf = Gtk.Layout()
        shelf.set_hexpand(True)
        shelf.set_valign(Gtk.Align.START)
        shelf.cards = []
        shelf.places = []  # (card, column, row) of the current layout
        shelf.columns_now = (0, 0)
        return shelf

    @staticmethod
    def add_to_shelf(shelf, card):
        shelf.cards.append(card)
        shelf.put(card, 0, 0)

    def reflow(self, width):
        """Lay the tiles out: as many per row as go in `width`, the rows centred. Deferred to
        idle: moving tiles while GTK is still allocating them upsets the layout."""
        if self.reflow_pending:
            return
        self.reflow_pending = True

        def apply():
            self.reflow_pending = False
            pitch_x, pitch_y = TILE_W + 2 * PAD + TILE_GAP, TILE_H + 2 * PAD + 8
            # From the scroll area's width, not each shelf's allocation: an idle callback can run
            # before GTK has given the shelf its new width.
            width = self.width_now - 2 * GRID_MARGIN
            for shelf in self.sections.values():
                if not shelf.get_mapped() or width < TILE_W + 2 * PAD:  # hidden: keep its layout
                    continue
                n = columns(width)
                side = max(0, (width - n * pitch_x) // 2)
                if (n, side) == shelf.columns_now:
                    continue  # nothing moved: resizing the shelf again would never let the layout settle
                shelf.places = []
                for i, card in enumerate(shelf.cards):
                    col, row = i % n, i // n
                    shelf.move(card, side + col * pitch_x, row * pitch_y)
                    shelf.places.append((card, col, row))
                height = ((len(shelf.cards) + n - 1) // n) * pitch_y
                shelf.set_size(TILE_W + 2 * PAD, height)
                shelf.set_size_request(TILE_W + 2 * PAD, height)  # what GTK asks for: one tile wide
                shelf.columns_now = (n, side)
            self.win.queue_draw()
            return False

        GLib.idle_add(apply)

    def width_changed(self, _scroll, allocation):
        changed = allocation.width != self.width_now
        self.width_now = allocation.width
        if changed:  # a height change alone never moves a tile
            self.reflow(allocation.width)
            self.hold_the_floor(allocation)

    def hold_the_floor(self, event):
        """Widen the window back when its content has shrunk below two tiles. The window manager
        is asked for that floor through the size hints, but it counts the decorations' shadow, so
        this makes sure. Called with the content's real width, after GTK has measured it."""
        self.last_configure = (event.width, event.height)
        missing = self.min_width - event.width
        if event.width > 1 and self.win.get_mapped() and missing > 1 and not self.widening:
            self.widening = True

            def widen():
                self.widening = False
                self.win.resize(self.win.get_size()[0] + missing, self.win.get_size()[1])

            GLib.idle_add(widen)

    def show_variants(self, on):
        self.variants_block.set_visible(on)
        if on:
            self.reflow(self.width_now)  # a shelf that was hidden has no layout yet

    def _load_repo_info(self):
        for card in list(self.cards.values()):
            branch, dirty = git_info(card.game.path)
            GLib.idle_add(card.set_repo_info, branch, dirty)

    # -- actions ---------------------------------------------------------------
    def start(self, game):
        card = self.cards[game.slug]
        if card.proc is not None:
            return
        log = LOGS / f"{game.slug}.log"
        cmd = game.run
        try:
            card.proc = launch(game.path, log, cmd)
        except OSError as e:
            card.base = f"could not start: {e}"
            card._show_state("Not running")
            return
        card.set_running(True)
        card.watch = GLib.child_watch_add(card.proc.pid, lambda *_: card.on_exited())

    def stop(self, game):
        card = self.cards[game.slug]
        if card.proc is None:
            return
        if card.watch is not None:
            GLib.source_remove(card.watch)
        proc, card.proc = card.proc, None
        threading.Thread(target=stop, args=(proc, game.path), daemon=True).start()
        card.on_exited()

    def open(self, path, game):
        if not Path(path).exists():
            self.cards[game.slug].note.set_text("No log yet: the game has not been started.")
            return
        Gtk.show_uri_on_window(None, Path(path).resolve().as_uri(), Gdk.CURRENT_TIME)


if __name__ == "__main__":
    sys.exit(Launcher().run(sys.argv))
