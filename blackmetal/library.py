"""The library: what is installed on this machine, and how each game is started.

One file, `library.json` in the launcher's folder, holds a record per game. A record is
`managed` when the launcher downloaded the game, and `manual` when the user pointed the launcher
at a folder they installed themselves.
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path

from . import platform as _platform
from .catalog import DEFAULT_FOCUS

KINDS = ("manual", "managed")
DEFAULT_ACCENT = "#8d8d8d"
# A game folder may describe itself with a `blackmetal.json`: title, accent, note, cover, exec.
DESCRIPTOR = "blackmetal.json"
# Pictures tried when neither a catalogue nor a descriptor names a cover.
COVER_NAMES = ("cover.png", "cover.jpg", "cover.jpeg", "cover.webp", "icon.png", "icon.jpg",
               "screenshot.png", "title.png")


@dataclass
class Record:
    kind: str
    slug: str
    title: str
    dir: str
    exec: tuple = ()
    version: str = ""

    @classmethod
    def from_dict(cls, data):
        return cls(data["kind"], data["slug"], data["title"], data["dir"], tuple(data.get("exec") or ()),
                   data.get("version", ""))

    def to_dict(self):
        return {"kind": self.kind, "slug": self.slug, "title": self.title, "dir": self.dir,
                "exec": list(self.exec), "version": self.version}


@dataclass(frozen=True)
class Item:
    """One tile: a game from the catalogue, a record of what is installed, or both."""
    game: object = None  # catalog.Game
    record: object = None  # Record

    @property
    def slug(self):
        return (self.record or self.game).slug

    def title(self):
        return self.descriptor().get("title") or (self.record or self.game).title

    def accent(self):
        return self.descriptor().get("accent") or (self.game.accent if self.game else DEFAULT_ACCENT)

    def note(self):
        return self.descriptor().get("note") or (self.game.note if self.game else "Added by hand.")

    def descriptor(self):
        """The folder's own blackmetal.json, as a dict (empty when there is none or it is unreadable)."""
        path = Path(self.dir()) / DESCRIPTOR if self.dir() else None
        if not path or not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def dir(self):
        """Where the game is on this machine, or None when it is not installed."""
        return self.record.dir if self.record else (self.game.path if self.game and self.game.path else None)

    def command(self, target=None):
        """How to start the installed game: a list, relative to its folder. Empty when it cannot."""
        build = self.game.build(target) if self.game else None
        for command in (self.record.exec if self.record else (), self.descriptor().get("exec") or (),
                        build.exec if build else (), self.game.exec if self.game and not self.record else ()):
            if command:
                return list(command)
        return []

    def covers(self):
        """Picture files and URLs to try for the tile, nearest first."""
        here = self.dir()
        return ([str(Path(here) / c) for c in self.descriptor().get("cover") or ()] +
                [str(Path(here) / name) for name in COVER_NAMES] if here else []) + \
            list(self.game.cover if self.game else ())

    def hero(self):
        """The picture that fills the window for this game, or None: a catalogue `hero` that is a
        file on this machine."""
        hero = self.game.hero if self.game else ""
        return hero if hero and not hero.startswith(("http://", "https://")) and Path(hero).is_file() else None

    def focus(self):
        return self.game.focus if self.game else DEFAULT_FOCUS

    def installed_version(self):
        return self.record.version if self.record else ""

    def needs_update(self, target=None):
        """True for a downloaded game whose catalogue has a newer build for this machine."""
        build = self.game.build(target) if self.game else None
        return bool(build and self.record and self.record.kind == "managed"
                    and build.version != self.record.version)

    def installable(self, target=None):
        """True for a released game that is not installed and has a build for this machine."""
        return bool(self.game and not self.record and self.game.build(target))

    def playable(self):
        """True when there is a folder with something to start in it."""
        here = self.dir()
        return bool(here and Path(here).is_dir() and self.command())


def slugify(title):
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug or "game"


def status(item, target=None):
    """What a tile is, in one word:

    install       not installed and released for this machine (or its download has gone missing)
    unavailable   released, but not for this machine
    missing       a folder the user gave is gone
    update        installed, and a newer release is out
    ready         installed, and current"""
    here = item.dir()
    gone = bool(item.record and item.record.kind == "managed" and not _isdir(here))
    if item.installable(target) or gone:
        return "install"
    if not here:
        return "unavailable"
    if not _isdir(here):
        return "missing"
    return "update" if item.needs_update(target) else "ready"


def state_line(item, target=None, running=False, busy=""):
    """The tile's one line of fact: (text, emphasised). `busy` is what is being done to it."""
    build = item.game.build(target) if item.game else None
    installed = item.installed_version()
    where = status(item, target)
    if busy:
        return busy, True
    detail = ""
    if where == "update":
        detail = f"v{build.version} (v{installed} installed)"
    elif installed:
        detail = f"v{installed}"
    elif build:
        detail = f"v{build.version}"
    elif item.game and item.game.path and not item.record:
        detail = Path(item.game.path).name
    if running:
        word = "\u25cf Running"
    elif where == "install":
        word = "Folder missing" if item.record else "Not installed"
    elif where == "unavailable":
        word = f"Not released for {target or _platform.target()}"
        detail = ""
    elif where == "missing":
        word = "Folder missing"
        detail = item.dir()
    elif where == "update":
        word = "Update available"
    elif item.record and item.record.kind == "manual":
        word = "Added by hand"
    else:
        word = "Installed" if item.record else "In its own folder"
    return (f"{word} \u00b7 {detail}" if detail else word), running


def _isdir(path):
    return bool(path) and Path(path).is_dir()


class Library:
    def __init__(self, home):
        self.home = Path(home)
        self.path = self.home / "library.json"
        self.records = {}
        if self.path.is_file():
            for data in json.loads(self.path.read_text())["games"]:
                record = Record.from_dict(data)
                self.records[record.slug] = record

    def get(self, slug):
        return self.records.get(slug)

    def unique_slug(self, title):
        slug, n = slugify(title), 2
        while slug in self.records:
            slug, n = f"{slugify(title)}-{n}", n + 1
        return slug

    def add_manual(self, title, folder, command=()):
        slug = self.unique_slug(title)
        record = Record("manual", slug, title, str(Path(folder).resolve()), tuple(command))
        self.records[slug] = record
        self.save()
        return record

    def mark_installed(self, game, folder, version):
        record = Record("managed", game.slug, game.title, str(folder), (), version)
        self.records[game.slug] = record
        self.save()
        return record

    def relocate(self, slug, folder):
        """Point a game whose folder moved at its new one."""
        record = self.records.get(slug)
        if record:
            record.dir = str(Path(folder).resolve())
            self.save()
        return record

    def remove(self, slug):
        self.records.pop(slug, None)
        self.save()

    def save(self):
        self.home.mkdir(parents=True, exist_ok=True)
        data = {"games": [r.to_dict() for r in self.records.values()]}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(self.path)


def guess_command(folder):
    """A start command for a folder the user added, when one is obvious; else empty.

    A macOS bundle starts its own executable; otherwise a script or program with a usual name,
    or named after the folder, is taken."""
    folder = Path(folder)
    if folder.suffix == ".app":
        import plistlib
        try:
            with open(folder / "Contents" / "Info.plist", "rb") as f:
                return [f"Contents/MacOS/{plistlib.load(f)['CFBundleExecutable']}"]
        except (OSError, KeyError, ValueError, plistlib.InvalidFileException):
            return []
    names = ["run", "start", "play", "launch", folder.name.lower().replace(" ", "-")]
    suffixes = ([".exe", ".bat", ".cmd", ""] if _platform.WINDOWS else
                [".sh", ".command", ".app", ""] if _platform.MACOS else [".sh", ""])
    for suffix in suffixes:
        for name in names:
            if (folder / (name + suffix)).is_file():
                return [name + suffix]
    return []


def describe(folder):
    """What a folder says about itself in blackmetal.json."""
    path = Path(folder) / DESCRIPTOR
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
