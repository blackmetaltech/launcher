"""Changes the player (or the AI assistant on the player's behalf) has made to the launcher.

Nothing here edits the launcher's own files. A change is one of three kinds, kept in the
launcher's folder under `mods/`, each one reversible:

- `theme`: colours (`mods/theme.json`), applied at the next start.
- `game`: a catalogue entry for a game the launcher did not know (`mods/games.json`), live at once.
  Its downloads may be unpinned (no SHA-256): the player is told so when they approve it.
- `plugin`: a Python file (`mods/plugins/<name>.py`) with `register(controller)`, run at start-up.
  A plugin has the full power of the launcher, so it is only ever written after the player has
  read its source and approved it.

Every apply and remove first copies what was there to `mods/history/`, so `rollback()` can undo
the last change. A start that did not finish (a crash in a plugin or a bad theme) leaves
`mods/.loading` behind; the next start then runs with mods off ("safe mode") and says so.
`--safe-mode` does the same on request.
"""
import ast
import json
import os
import re
import shutil
import time
from pathlib import Path

from . import catalog

THEME_KEYS = {"night": "NIGHT", "bone": "BONE", "ash": "ASH", "raised": "RAISED", "fault": "FAULT"}
COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_PLUGIN_BYTES = 200_000


class ModError(ValueError):
    """A change that was refused; the message says why, in a sentence the player can read."""


class Mods:
    def __init__(self, home):
        self.dir = Path(home) / "mods"
        self.theme_file = self.dir / "theme.json"
        self.games_file = self.dir / "games.json"
        self.plugins = self.dir / "plugins"
        self.history = self.dir / "history"
        self.marker = self.dir / ".loading"
        self.safe = False
        self.notice = ""

    # -- validation: each returns the cleaned change or raises ModError ----------------------
    def check(self, change):
        kind = change.get("kind")
        if kind == "theme":
            colours = change.get("colours")
            if not isinstance(colours, dict) or not colours:
                raise ModError("A theme change needs colours.")
            clean = {}
            for key, value in colours.items():
                if key not in THEME_KEYS:
                    raise ModError(f"'{key}' is not a colour of the launcher ({', '.join(THEME_KEYS)}).")
                if not isinstance(value, str) or not COLOUR.match(value):
                    raise ModError(f"{key}: '{value}' is not a colour like #1a2b3c.")
                clean[key] = value.lower()
            if "night" in clean and "bone" in clean and _contrast(clean["night"], clean["bone"]) < 4.5:
                raise ModError("The text colour would be hard to read on that background.")
            return {"kind": "theme", "colours": clean}
        if kind == "game":
            entry = change.get("entry")
            if not isinstance(entry, dict):
                raise ModError("A game change needs an entry.")
            entry = dict(entry)
            entry.setdefault("accent", "#c9c2b4")
            entry.setdefault("engine", "")
            for build in (entry.get("builds") or {}).values():
                if isinstance(build, dict):
                    url = str(build.get("url", ""))
                    if not url.startswith("https://"):
                        raise ModError("A download must be an https address.")
                    build.setdefault("sha256", "")
            try:
                game = catalog.parse_game(_pinned(entry), "")
            except catalog.ManifestError as e:
                raise ModError(str(e)) from None
            if game.path:
                raise ModError("A game added this way has to be downloaded: give it builds, not a path.")
            return {"kind": "game", "entry": entry}
        if kind == "plugin":
            name, source = change.get("name", ""), change.get("source", "")
            if not NAME.match(str(name)):
                raise ModError("A plugin's name is lower-case letters, digits and underscores.")
            if not isinstance(source, str) or not source.strip() or len(source.encode()) > MAX_PLUGIN_BYTES:
                raise ModError("A plugin needs source of a reasonable size.")
            try:
                tree = ast.parse(source)
            except SyntaxError as e:
                raise ModError(f"The plugin is not valid Python: {e.msg} (line {e.lineno}).") from None
            if not any(isinstance(n, ast.FunctionDef) and n.name == "register" for n in tree.body):
                raise ModError("A plugin defines register(controller).")
            return {"kind": "plugin", "name": name, "source": source}
        raise ModError("A change is a theme, a game or a plugin.")

    def describe(self, change):
        """What to show the player before they approve: (title, lines, risky)."""
        kind = change["kind"]
        if kind == "theme":
            return ("Change the launcher's colours",
                    [f"{k}: {v}" for k, v in change["colours"].items()] + ["Takes effect when the launcher is restarted."], False)
        if kind == "game":
            entry = change["entry"]
            lines = [f"Name: {entry.get('title', entry.get('slug'))}"]
            for target, build in sorted((entry.get("builds") or {}).items()):
                lines.append(f"{target}: {build['url']}")
                if not build.get("sha256"):
                    lines.append("   (no checksum is published: the download cannot be verified)")
            return (f"Add the game {entry.get('title', entry.get('slug'))}", lines, True)
        return (f"Add the plugin '{change['name']}'",
                ["It can do anything the launcher can do. Read it first:", "", change["source"]], True)

    # -- apply, remove, roll back -------------------------------------------------------------
    def apply(self, change):
        change = self.check(change)
        kind = change["kind"]
        self._snapshot(f"{kind}-apply")
        if kind == "theme":
            old = self.theme()
            _write_json(self.theme_file, {**old, **change["colours"]})
        elif kind == "game":
            games = self._games_json()
            games = [g for g in games if g.get("slug") != change["entry"].get("slug")] + [change["entry"]]
            _write_json(self.games_file, {"schema": catalog.SCHEMA, "games": games})
        else:
            self.plugins.mkdir(parents=True, exist_ok=True)
            _write_text(self.plugins / f"{change['name']}.py", change["source"])
        return change

    def remove(self, kind, name):
        self._snapshot(f"{kind}-remove")
        if kind == "theme":
            self.theme_file.unlink(missing_ok=True)
        elif kind == "game":
            games = [g for g in self._games_json() if g.get("slug") != name]
            _write_json(self.games_file, {"schema": catalog.SCHEMA, "games": games})
        elif kind == "plugin" and NAME.match(name):
            (self.plugins / f"{name}.py").unlink(missing_ok=True)

    def rollback(self):
        """Undo the last change: put back what `mods/` held before it. False when there is none."""
        if not self.history.is_dir():
            return False
        steps = sorted(p for p in self.history.iterdir() if p.is_dir())
        if not steps:
            return False
        last = steps[-1]
        for name in ("theme.json", "games.json"):
            target = self.dir / name
            target.unlink(missing_ok=True)
            if (last / name).is_file():
                shutil.copy2(last / name, target)
        shutil.rmtree(self.plugins, ignore_errors=True)
        if (last / "plugins").is_dir():
            shutil.copytree(last / "plugins", self.plugins)
        shutil.rmtree(last, ignore_errors=True)
        return True

    def reset(self):
        """Everything off and gone: the launcher as it was shipped."""
        shutil.rmtree(self.dir, ignore_errors=True)

    def _snapshot(self, why):
        self.dir.mkdir(parents=True, exist_ok=True)
        step = self.history / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9:09d}-{why}"
        step.mkdir(parents=True, exist_ok=True)
        for name in ("theme.json", "games.json"):
            if (self.dir / name).is_file():
                shutil.copy2(self.dir / name, step / name)
        if self.plugins.is_dir():
            shutil.copytree(self.plugins, step / "plugins")
        steps = sorted(p for p in self.history.iterdir() if p.is_dir())
        for old in steps[:-30]:  # a month of changes is plenty
            shutil.rmtree(old, ignore_errors=True)

    # -- reading -------------------------------------------------------------------------------
    def theme(self):
        data = _read_json(self.theme_file)
        return {k: v for k, v in data.items() if k in THEME_KEYS and isinstance(v, str) and COLOUR.match(v)}

    def _games_json(self):
        games = _read_json(self.games_file).get("games", [])
        return [g for g in games if isinstance(g, dict)]

    def games(self):
        """The games the player added, as catalogue Games. A broken entry is skipped, not fatal."""
        out = []
        for entry in self._games_json():
            try:
                out.append(catalog.parse_game(_pinned(entry), ""))
            except catalog.ManifestError:
                continue
        return out

    def listing(self):
        """What is installed, for the assistant and the settings window."""
        names = sorted(p.stem for p in self.plugins.glob("*.py")) if self.plugins.is_dir() else []
        return {"theme": self.theme(), "games": [g["slug"] for g in self._games_json() if "slug" in g], "plugins": names}

    def source(self, name):
        path = self.plugins / f"{name}.py"
        return path.read_text() if NAME.match(name) and path.is_file() else ""

    # -- start-up --------------------------------------------------------------------------------
    def begin(self, safe=False):
        """Called before anything from `mods/` is used. Returns True when mods may run."""
        self.safe, self.notice = bool(safe), ""
        if self.marker.exists():
            self.safe = True
            self.notice = "The last start did not finish, so changes from the assistant are switched off for now."
            self.marker.unlink(missing_ok=True)
        elif not safe and self.dir.is_dir():
            try:
                self.marker.write_text(str(time.time()))
            except OSError:
                pass
        return not self.safe

    def finished(self):
        """The window is up: this start was good."""
        self.marker.unlink(missing_ok=True)

    def apply_theme(self, theme_module):
        if self.safe:
            return
        for key, value in self.theme().items():
            setattr(theme_module, THEME_KEYS[key], value)

    def run_plugins(self, controller, log=lambda text: None):
        """Run each plugin's register(controller); one that fails is logged and left out."""
        if self.safe or not self.plugins.is_dir():
            return []
        ran = []
        for path in sorted(self.plugins.glob("*.py")):
            try:
                scope = {"__name__": f"blackmetal_mod_{path.stem}", "__file__": str(path)}
                exec(compile(path.read_text(), str(path), "exec"), scope)
                scope["register"](controller)
                ran.append(path.stem)
            except Exception as e:
                log(f"plugin {path.stem} failed: {type(e).__name__}: {e}")
        return ran


def _pinned(entry):
    """The entry as the catalogue parser wants it: an unpinned download gets a placeholder digest,
    which the launcher knows means 'nothing to check against'."""
    entry = json.loads(json.dumps(entry))
    for build in (entry.get("builds") or {}).values():
        if isinstance(build, dict) and not build.get("sha256"):
            build["sha256"] = "0" * 64
    return entry


def unpinned(build):
    return build.sha256 == "0" * 64


def _contrast(a, b):
    def lum(h):
        out = []
        for i in (1, 3, 5):
            v = int(h[i:i + 2], 16) / 255
            out.append(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
        return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def _write_json(path, data):
    _write_text(path, json.dumps(data, indent=2))
