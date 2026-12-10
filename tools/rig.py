"""A launcher window on a throwaway library, with its seven games in whatever state a test or a
screenshot asks for. Used by tools/shot.py and by the tests; it needs a QApplication to exist."""
import json
from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import QApplication

from blackmetal import catalog, platform as _platform
from blackmetal.app import Controller
from blackmetal.library import Record
from blackmetal.ui.scene import Art
from blackmetal.ui.window import Window

TARGET = _platform.target()
OTHER = "macos-arm64" if TARGET != "macos-arm64" else "linux-x86_64"
LONG = "Chemical engineering: stoichiometry, equilibrium, kinetics, reactors, separation, heat integration and process control"
SENTENCE = "The download did not match its checksum. Nothing was installed."
STATES = ("not_installed", "unavailable", "coming_soon", "installing", "checking", "unpacking", "installed", "local", "update",
          "running", "error", "start_error", "missing")


class Running:
    """Stands in for a started game: it is running, and that is all the window asks."""
    def running(self):
        return True

    def stop(self):
        pass


def fixture(workdir, strip_art=(), teaches=None):
    """The shipped catalogue as released builds, one per game, in a throwaway folder."""
    games = json.loads((catalog.PACK / "games.json").read_text())["games"]
    out = []
    for g in games:
        entry = {k: g[k] for k in ("slug", "title", "accent", "teaches", "note")}
        base = catalog.PACK
        entry["cover"] = [str((base / c).resolve()) for c in g.get("cover", [])]
        if g.get("hero"):
            entry["hero"], entry["focus"] = str((base / g["hero"]).resolve()), g["focus"]
        if g.get("thumb") is not None:
            entry["thumb"] = g["thumb"]
        if g["slug"] in strip_art:  # a game with no picture at all
            entry["cover"] = []
            entry.pop("hero", None)
            entry.pop("focus", None)
            entry.pop("thumb", None)
        if teaches and g["slug"] in teaches:
            entry["teaches"] = teaches[g["slug"]]
        entry["builds"] = {TARGET: {"version": "1.19.0", "url": f"{g['slug']}-1.19.0.zip", "sha256": "0" * 64,
                                    "exec": [g["slug"]]}}
        out.append(entry)
    path = Path(workdir) / "fixture.json"
    path.write_text(json.dumps({"schema": 2, "games": out}))
    return path


def real_catalogue(workdir):
    """The shipped games.json copied beside nothing but its own pictures: what a packaged launcher sees."""
    pack = Path(workdir) / "pack"
    pack.mkdir(parents=True, exist_ok=True)
    (pack / "games.json").write_text((catalog.PACK / "games.json").read_text())
    if not (pack / "assets").exists():
        (pack / "assets").symlink_to(catalog.PACK / "assets")
    return pack / "games.json"


class Rig:
    """One controller, one window, a synchronous picture service: a state to put things in, a size, a shot."""

    def __init__(self, work, size=(1280, 800), motion="off", startup=False, real=False, **fx):
        """`real`: the shipped games.json as a packaged launcher reads it (no source checkouts beside it,
        each game with the builds it really has), not the fixture's seven released builds."""
        work = Path(work)
        work.mkdir(parents=True, exist_ok=True)
        self.work = work
        self.app = QApplication.instance()
        self.art = Art(sync=True)
        self.c = Controller(work / "home", str(real_catalogue(work) if real else fixture(work, **fx)))
        self.c.registry.apps = work / "apps"
        self.c.prepare()
        if not real:
            self.c.catalogue = [g for g in self.c.catalogue if g.builds]  # the fixture's seven, not source checkouts
        self.base = list(self.c.catalogue)
        self.w = Window(self.c, motion, self.art, False, startup)
        self.w.resize(*size)
        self.s = self.w.stage
        self.w.show()
        self.settle()

    def settle(self):
        self.c.changed.emit()
        self.app.processEvents()
        self.art.drain()
        self.app.processEvents()

    def install(self, slug, version="1.19.0"):
        game = next(g for g in self.c.catalogue if g.slug == slug)
        folder = self.work / "home" / "games" / slug
        folder.mkdir(parents=True, exist_ok=True)
        self.c.library.mark_installed(game, folder, version)

    def reset(self):
        c = self.c
        c.busy.clear()
        c.errors.clear()
        c.processes.clear()
        c.library.records.clear()
        c.catalogue = list(self.base)
        c.notice = None

    def put(self, slug, state):
        """Put one game in one of STATES (after `reset`)."""
        c = self.c
        if state == "coming_soon":
            c.catalogue = [replace(g, builds={}, path="", exec=()) if g.slug == slug else g for g in c.catalogue]
        elif state == "unavailable":
            c.catalogue = [replace(g, builds={OTHER: next(iter(g.builds.values()))}) if g.slug == slug else g
                           for g in c.catalogue]
        elif state in ("installing", "checking", "unpacking"):
            c.busy[slug] = {"installing": [0.42, "Downloading"], "checking": [1.0, "Downloading"],
                            "unpacking": [1.0, "Installing"]}[state]
        elif state == "installed":
            self.install(slug)
        elif state == "local":
            folder = self.work / "src" / slug
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "run.sh").write_text("#!/bin/sh\n")
            c.catalogue = [replace(g, builds={}, path=str(folder), exec=("run.sh",)) if g.slug == slug else g
                           for g in c.catalogue]
        elif state == "update":
            self.install(slug, "1.18.2")
        elif state == "running":
            self.install(slug)
            c.processes[slug] = Running()
        elif state == "error":
            c.errors[slug] = ("install", SENTENCE)
        elif state == "start_error":
            self.install(slug)
            c.errors[slug] = ("start", "The game could not be started. The log says why.")
        elif state == "missing":
            game = next(g for g in c.catalogue if g.slug == slug)
            c.library.records[slug] = Record("manual", slug, game.title, str(self.work / "gone" / slug), ("run.sh",))
        self.settle()

    def select(self, slug):
        self.s.select(slug)
        self.settle()

    def snap(self, path, settle=True):
        """Save what the stage paints now. `settle` first lets the controller announce itself, which lays the
        liner out again; a shot of the middle of an animation must not (settle=False)."""
        if settle:
            self.settle()
        img = self.s.grab().toImage()
        img.save(str(path))
        return img

    def close(self):
        self.w.close()
        self.w.deleteLater()
