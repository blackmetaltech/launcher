"""What the window says about a game, apart from how it is drawn: the state of a game as words,
a glyph, a primary action and the buttons beside it (DESIGN section 6); the order of the rail;
the split of `teaches` into a kicker and a line; how long text is cut."""
from dataclasses import dataclass
from pathlib import Path

from .. import platform as _platform
from ..library import status

DIM = 0.28  # how much black lies over a rail tile that is not selected
DIM_UNAVAILABLE = 0.45  # a game with no build for this machine sits further back
DIM_BRIGHT = 0.70  # a light picture (paper) in a tile that is not selected: the rail must not outshine the liner


def tile_dark(dim, light):
    """The black over an unselected tile: its own `dim`, or DIM_BRIGHT when the picture is light (mean luminance > 0.5)."""
    return DIM_BRIGHT if light > 0.5 else dim
SYSTEMS = {"linux": "Linux", "macos": "macOS", "windows": "Windows"}


def friendly_target(target):
    """`linux-arm64` as people say it: Linux ARM."""
    system, _, arch = (target or _platform.target()).partition("-")
    name = SYSTEMS.get(system, system.capitalize())
    return f"{name} ARM" if arch == "arm64" else name


def split_teaches(teaches):
    """`Power systems: AC circuits, load flow` as ('Power systems', 'AC circuits, load flow')."""
    kicker, colon, line = teaches.partition(": ")
    if not colon:
        return "", teaches[:1].upper() + teaches[1:]
    return kicker.strip(), line[:1].upper() + line[1:]


def plain_error(kind, error):
    """One plain sentence for a failure; the technical text goes to the log, never to the player."""
    from ..download import ChecksumError, DownloadError, UnsafeArchive
    if isinstance(error, ChecksumError):
        return "The download did not match its checksum. Nothing was installed."
    if isinstance(error, UnsafeArchive):
        return "The download was not safe to unpack. Nothing was installed."
    if kind == "start":
        return "The game could not be started. The log says why."
    if isinstance(error, DownloadError):
        return "The download did not finish. Nothing was installed."
    return "The download failed. Check the connection and try again."


# -- text that does not fit ------------------------------------------------------------
def wrap(text, metrics, width, max_lines):
    """`text` in at most `max_lines` lines of at most `width` pixels, broken at spaces. When text is
    left over, the last line ends in an ellipsis. `metrics` is a QFontMetricsF."""
    from PySide6.QtCore import Qt
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}" if line else word
        if line and metrics.horizontalAdvance(trial) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    lines.append(line)
    if len(lines) > max_lines:
        rest = " ".join(lines[max_lines - 1:])
        lines = lines[:max_lines - 1] + [metrics.elidedText(rest, Qt.TextElideMode.ElideRight, width)]
    return [metrics.elidedText(l, Qt.TextElideMode.ElideRight, width) for l in lines]


def elide_path(path, metrics, width):
    """A folder path cut between folders: the first one stays and so do as many of the last ones as fit,
    each whole ("/home/\u2026/games/circuits"); a path too short to cut that way is cut in the middle."""
    from PySide6.QtCore import Qt
    if metrics.horizontalAdvance(path) <= width:
        return path
    sep = "\\" if "\\" in path and "/" not in path else "/"
    parts = path.split(sep)
    head = 2 if parts[0] in ("", ) or parts[0].endswith(":") else 1
    for keep in range(len(parts) - head - 1, 0, -1):
        cut = sep.join(parts[:head] + ["\u2026"] + parts[-keep:])
        if metrics.horizontalAdvance(cut) <= width:
            return cut
    return metrics.elidedText(path, Qt.TextElideMode.ElideMiddle, width)


# -- the state of a game ---------------------------------------------------------------
@dataclass(frozen=True)
class View:
    state: str  # not_installed unavailable installing installed local update running missing error
    status: str  # the line above the buttons; a path in it is cut by the painter
    glyph: str  # ring pip pip_up pip_pulse triangle
    primary: str  # the label
    primary_kind: str  # fill outline track
    primary_enabled: bool
    action: str  # what the primary does: install play stop locate, or "" (nothing)
    buttons: tuple  # of update log folder, in this order
    more: tuple  # menu entries: (action, label); empty: no More button
    rail: str  # the glyph on the tile: "" down dash up triangle progress running
    dim: float  # how dark the unselected tile is
    fraction: object = None  # 0..1 while a download has a length, else None
    track_label: str = ""
    path: str = ""  # the folder, for a missing-folder line
    fault: str = ""  # the plain sentence when something failed


def view_for(item, target=None, running=False, busy=None, error=None, log_exists=False):
    """`busy` is the controller's [fraction, word] or None; `error` is (kind, sentence) or None."""
    build = item.game.build(target) if item.game else None
    version = build.version if build else ""
    installed = item.installed_version()
    where = status(item, target)
    logs = ("log",) if log_exists else ()
    here = item.dir() is not None and Path(item.dir()).is_dir()
    more = ()
    if item.record:
        more = (("uninstall", "Uninstall"),) if item.record.kind == "managed" else \
            (("forget", "Forget this game (files stay)"),)
    if busy:
        fraction, word = busy
        if word == "Downloading" and fraction >= 1.0:
            label, fraction = "Checking", None
        elif word == "Downloading":
            label = f"Downloading {int(fraction * 100)}%"
        else:
            label, fraction = "Unpacking", None
        # the button says the stage; a status line above it would say it twice, so there is none
        return View("installing", "", "", label, "track", False, "", (), (), "progress", DIM, fraction, label)
    if running:
        return View("running", "Running", "pip_pulse", "Stop", "outline", True, "stop", logs + ("folder",)
                    if here else logs, (), "running", DIM)
    if error:
        kind, sentence = error
        return View("error", sentence, "triangle", "Try again", "fill", True,
                    "install" if kind == "install" else "play", logs, more, "triangle", DIM, fault=sentence)
    if where == "install":
        text = f"Not installed · v{version}" if version else "Not installed"
        return View("not_installed", text, "ring", "Install", "fill", True, "install", (), more, "down", DIM)
    if where == "unavailable" and item.game and not item.game.builds:
        # nothing released yet: not an error, and nothing to press
        return View("unavailable", "Coming soon", "ring", "", "fill", False, "", (), (), "dash", DIM_UNAVAILABLE)
    if where == "unavailable":
        return View("unavailable", f"No build for {friendly_target(target)} yet", "ring", "Install", "fill",
                    False, "", (), (), "dash", DIM_UNAVAILABLE)
    if where == "missing":
        return View("missing", "Folder not found: ", "triangle", "Locate folder", "fill", True, "locate", (),
                    more, "triangle", DIM, path=item.dir() or "")
    buttons = (("update",) if where == "update" else ()) + logs + ("folder",)
    playable = item.playable()
    if where == "update":
        return View("update", f"Update to v{version} · v{installed} installed", "pip_up", "Play", "fill",
                    playable, "play", buttons, more, "up", DIM)
    if item.record and item.record.kind == "managed":
        text = f"Installed · v{installed}" if installed else "Installed"
        state = "installed"
    elif item.record:
        text, state = "Added by hand", "installed"
    else:
        text, state = f"Local folder · {Path(item.game.path).name}", "local"
    return View(state, text, "pip", "Play", "fill", playable, "play", buttons, more, "", DIM)


def rail_order(items, running, played):
    """Running games first, then the one played last, then the catalogue's own order. `running` is a
    set of slugs and `played` maps slug to a timestamp."""
    index = {item.slug: i for i, item in enumerate(items)}
    return sorted(items, key=lambda i: (i.slug not in running, -played.get(i.slug, 0), index[i.slug]))


def hero_mode(item, cover):
    """`bleed` (a hero picture fills the window), `print` (the cover shown whole on the plate) or
    `plate` (no picture at all)."""
    if item.hero():
        return "bleed"
    return "print" if cover else "plate"
