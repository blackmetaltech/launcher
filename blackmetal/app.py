"""What the launcher does, apart from how it looks. The window calls these and listens to the
signals; nothing here knows about widgets beyond Qt's signals and a timer."""
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from PySide6.QtCore import QObject, QTimer, Signal

from . import hardware, launchopts, mods as _mods
from . import CATALOGUE_LIVE, MANIFEST_URL, MANIFEST_URLS, NAME, VERSION
from . import catalog, platform as _platform, process
from .catalog import PACK, listed, merge
from .download import install as put_in_place
from .download import fetch
from .library import Item, Library, guess_command
from .registry import AppEntry, Registry, LAUNCHER
from .settings import Settings


def reason(error, url=""):
    """The technical reason a catalogue could not be read, for a tooltip and the log: never for the
    line the player reads."""
    from urllib.error import HTTPError, URLError
    if isinstance(error, HTTPError):
        return f"HTTP {error.code}, {url}"
    if isinstance(error, URLError):
        return f"{error.reason}, {url}"
    return f"{type(error).__name__}: {error}, {url}"


def launcher_argv():
    """The command that starts this launcher, for the OS's own menu entries. A packaged launcher
    is its own executable; from source it is this interpreter running launcher.py."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    python = sys.executable
    if _platform.WINDOWS:
        pythonw = Path(python).with_name("pythonw.exe")
        if pythonw.is_file():
            python = str(pythonw)
    return [python, str(PACK / "launcher.py")]


class Controller(QObject):
    changed = Signal()  # the tiles, or one tile's state, are other than they were
    progress = Signal(str, float, str)  # slug, 0..1, what is happening
    failed = Signal(str, str)  # slug, why something did not work: the technical text, for the log and the command line
    checked = Signal(bool, str)  # the catalogue was read (True), or not (False, why)

    def __init__(self, home=None, manifest_url=None, target=None):
        super().__init__()
        self.home = Path(home or _platform.home())
        self.manifest_url = manifest_url or os.environ.get("BLACKMETAL_MANIFEST") or MANIFEST_URL
        self.auto_check = bool(manifest_url or os.environ.get("BLACKMETAL_MANIFEST")) or CATALOGUE_LIVE
        self.target = target or _platform.target()
        self.library = Library(self.home)
        self.registry = Registry(self.home)
        self.games_dir = self.home / "games"
        self.downloads = self.home / "downloads"
        self.covers = self.home / "covers"
        self.logs = self.home / "logs"
        self.bundled = []
        self.catalogue = []
        self.processes = {}  # slug -> GameProcess
        self.busy = {}  # slug -> [progress 0..1, what is being done]
        self.tried_covers = set()
        self.errors = {}  # slug -> (kind, plain sentence), until the player acts on that game again
        self.notice = None  # why the published catalogue was not reached, or None
        self.checking = False
        self.settings = Settings(self.home)
        self.mods = _mods.Mods(self.home)
        self._base = []
        self.timer = QTimer(self, interval=250, timeout=self._poll)  # runs only while a game does
        self.progress.connect(self.set_progress)
        self.checked.connect(self._checked)

    @property
    def manifest_urls(self):
        """A catalogue named by hand is the only one asked; otherwise every published address in turn."""
        return tuple(MANIFEST_URLS) if self.manifest_url in MANIFEST_URLS else (self.manifest_url,)

    # -- what is listed --------------------------------------------------------
    def load(self):
        """The games shipped with the launcher, at once; the published catalogue after, in the
        background (when its address is live). A catalogue that cannot be read leaves the shipped
        one in place."""
        try:
            self.bundled = catalog.load_manifest()
        except (OSError, catalog.ManifestError) as e:
            self.log(f"The shipped catalogue could not be read: {e}")
            self.failed.emit("", f"The shipped catalogue could not be read: {e}")
        games = self.bundled
        try:  # what the last start read online: a start with no network still knows the newer versions
            kept = self.home / "catalogue.json"
            if kept.is_file():
                games = merge(games, catalog.load_manifest(kept))
        except (OSError, catalog.ManifestError) as e:
            self.log(f"The kept catalogue could not be read: {e}")
        self.catalogue = listed(self.with_mods(games))
        self.changed.emit()
        if not os.environ.get("BLACKMETAL_NO_DETECT"):  # ask the OS about the hardware now, not at Play
            screens = self.screens()  # Qt is asked here, on the window's own thread
            threading.Thread(target=lambda: self.machine(screens=screens), daemon=True).start()
        if self.auto_check:
            self.refresh()
        self.sync_registry()

    def with_mods(self, games):
        """The games the player added (through the assistant) on top of the catalogue, unless mods are off."""
        self._base = games
        if self.mods.safe:
            return games
        self._base = games
        return merge(games, self.mods.games())

    def reload_games(self):
        """After a game was added or removed by a mod: the list is redrawn at once."""
        self.catalogue = listed(self.with_mods(self._base))
        self.sync_registry()
        self.changed.emit()

    def refresh(self):
        """Fetch the published catalogue. A game listed there replaces the shipped listing."""
        if self.checking:
            return
        self.checking = True
        self.changed.emit()

        def work():
            errors = []
            for url in self.manifest_urls:
                try:
                    if urlparse(url).scheme in ("http", "https"):
                        published = catalog.fetch_manifest(url)
                    else:
                        published = catalog.load_manifest(url)
                except Exception as e:  # any network or format problem: try the next address
                    errors.append(reason(e, url))
                    continue
                self.catalogue = listed(self.with_mods(merge(self.bundled, published)))
                self.save_catalogue(published)
                self.checked.emit(True, "")
                return
            self.checked.emit(False, errors[0] if errors else "no catalogue address")
        threading.Thread(target=work, daemon=True).start()

    def _checked(self, ok, why):
        self.checking = False
        self.notice = None if ok else why
        if not ok:
            self.log(f"Catalogue not reached: {why}")
            self.failed.emit("", f"Could not read the catalogue: {why}")
        self.changed.emit()

    def log(self, text):
        """A line in the launcher's own log, with the time: where the technical reasons go."""
        try:
            self.logs.mkdir(parents=True, exist_ok=True)
            with open(self.logs / "launcher.log", "a") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
        except OSError:
            pass

    def fail(self, slug, kind, error):
        """A game's action did not work: a plain sentence for the player (kept until they act on
        that game again), the technical text for the log and the command line."""
        from .ui.model import plain_error
        self.errors[slug] = (kind, plain_error(kind, error))
        self.log(f"{slug}: {kind} failed: {type(error).__name__}: {error}")
        self.failed.emit(slug, str(error))

    def played(self):
        return self.settings.get("played", {})

    def relocate(self, slug, folder):
        self.errors.pop(slug, None)
        self.library.relocate(slug, folder)
        self.sync_registry()
        self.changed.emit()

    def items(self):
        """Every tile: the catalogue, each with what is installed of it, then the games added by hand."""
        items = [Item(game, self.library.get(game.slug)) for game in self.catalogue]
        known = {game.slug for game in self.catalogue}
        items += [Item(None, r) for r in self.library.records.values() if r.slug not in known]
        return items

    def item(self, slug):
        return next((i for i in self.items() if i.slug == slug), None)

    def running(self, slug):
        proc = self.processes.get(slug)
        return bool(proc and proc.running())

    def log_of(self, slug):
        return self.logs / f"{slug}.log"

    def cover_file(self, item):
        """A picture on this machine for the tile, or None: an http cover is not downloaded by this."""
        for candidate in item.covers():
            if not candidate.startswith(("http://", "https://")) and Path(candidate).is_file():
                return candidate
        return None

    def cover_url(self, item):
        """The web address of a picture for the tile that is not on this machine yet."""
        return next((c for c in item.covers() if c.startswith(("http://", "https://"))
                     and not self._cover_cache(item, c).is_file() and c not in self.tried_covers), None)

    def _cover_cache(self, item, url):
        return self.covers / f"{item.slug}-{os.path.basename(urlparse(url).path) or 'cover'}"

    def fetch_cover(self, item):
        """Bring the tile's picture over from the web, once; the tile changes when it is there."""
        url = self.cover_url(item)
        if not url:
            return
        self.tried_covers.add(url)  # once: a picture that cannot be fetched is not asked for again
        try:
            self.covers.mkdir(parents=True, exist_ok=True)
            fetch(url, self._cover_cache(item, url), timeout=15)
        except Exception as e:
            self.log(f"{item.slug}: cover could not be downloaded: {e}")
        self.changed.emit()

    # -- installing ------------------------------------------------------------
    def install(self, slug):
        """Download the release for this machine and put it in place; an installed game is replaced."""
        item = self.item(slug)
        build = item.game.build(self.target) if item and item.game else None
        if not build or slug in self.busy or self.running(slug):
            return
        game, dest = item.game, self.games_dir / slug
        self.errors.pop(slug, None)
        archive = self.downloads / os.path.basename(urlparse(build.url).path)

        def report(done, total):
            self.progress.emit(slug, done / total if total else 0, "Downloading")

        def work():
            fetch(build.url, archive, None if _mods.unpinned(build) else build.sha256, progress=report, timeout=60)
            self.progress.emit(slug, 1.0, "Installing")
            put_in_place(archive, dest)
            record = self.library.mark_installed(game, dest, build.version)
            if not (dest / build.exec[0]).exists():  # a build whose start command is not where the catalogue says
                guessed = guess_command(dest)
                if not guessed:
                    raise FileNotFoundError(f"{build.exec[0]} is not in the download and nothing else looks like the game")
                record.exec = tuple(guessed)
                self.library.save()
            self.sync_registry()

        self._spawn(slug, work, "Downloading")

    def uninstall(self, slug):
        """Remove a downloaded game: its files, its record and its OS entry. A game added by hand
        is only forgotten: its folder is the user's, whatever they ask for here."""
        item = self.item(slug)
        if not item or self.running(slug) or slug in self.busy:
            return
        self.errors.pop(slug, None)
        managed = bool(item.record and item.record.kind == "managed")
        self.library.remove(slug)
        self.processes.pop(slug, None)
        if managed and item.dir() and Path(item.dir()).resolve().is_relative_to(self.games_dir.resolve()):
            shutil.rmtree(item.dir(), ignore_errors=True)
        self.sync_registry()
        self.changed.emit()

    def forget(self, slug):
        """Drop a game added by hand from the launcher; its files are not touched."""
        item = self.item(slug)
        if not item or self.running(slug) or slug in self.busy:
            return
        self.errors.pop(slug, None)
        self.library.remove(slug)
        self.sync_registry()
        self.changed.emit()

    def add_manual(self, folder, title, command=()):
        record = self.library.add_manual(title, folder, tuple(command))
        self.sync_registry()
        self.changed.emit()
        return record

    def _spawn(self, key, work, word="Installing"):
        self.busy[key] = [0.0, word]
        self.changed.emit()

        def run():
            try:
                work()
            except Exception as e:
                self.fail(key, "install", e)
            finally:
                self.busy.pop(key, None)
                self.changed.emit()
        threading.Thread(target=run, daemon=True).start()

    def set_progress(self, slug, fraction, word):
        """How far a download is, for its tile. It arrives as a signal from the worker thread and
        lands here on the window's own thread; the tiles are redrawn when a whole percent passes."""
        if slug in self.busy and (int(fraction * 100) != int(self.busy[slug][0] * 100) or word != self.busy[slug][1]):
            self.busy[slug] = [max(0.0, min(1.0, fraction)), word]
            self.changed.emit()

    # -- the OS's own list of applications ----------------------------------------
    def sync_registry(self, wait=False):
        """Tell the OS which games are installed, and how to start each through this launcher.
        Runs in the background; `wait` is for the command line, which has no window to outlive it."""
        from .ui.art import icon_png

        def entry_for(item):
            if not item.playable() and not item.needs_update(self.target):
                return None
            icon = None
            try:
                icon = icon_png(item, self)
            except Exception:
                icon = None
            return AppEntry(item.slug, item.title(), tuple(launcher_argv() + ["--run", item.slug]), icon,
                            item.game.teaches if item.game else "Added to BLACKMETAL by hand",
                            tuple(launcher_argv() + ["--uninstall", item.slug])
                            if item.record and item.record.kind == "managed" else ())

        error = []

        def work():
            try:
                entries = [AppEntry(LAUNCHER, f"{NAME} launcher", tuple(launcher_argv()),
                                    str(PACK / "assets" / "logo.png"), "Install, update and start the games")]
                for item in self.items():
                    entry = entry_for(item)
                    if entry:
                        entries.append(entry)
                self.registry.sync(entries)
            except Exception as e:
                error.append(e)
                self.log(f"The application menu could not be updated: {e}")
                self.failed.emit("", f"The application menu could not be updated: {e}")
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        if wait:
            thread.join()
            if error:
                raise error[0]

    # -- running ---------------------------------------------------------------
    def start(self, slug):
        item = self.item(slug)
        if not item or not item.playable() or self.running(slug) or slug in self.busy:
            return
        command = item.command()
        self.errors.pop(slug, None)
        env = None
        try:
            command, env, _ = launchopts.prepare(
                command, self.machine(), self.home, slug, self.launch_choice(slug),
                engine=item.game.engine if item.game else "")
        except Exception as e:  # the contract is a help: a game still starts without it
            self.log(f"{slug}: launch options not applied: {e}")
        try:
            self.processes[slug] = process.launch(command, item.dir(), self.log_of(slug), env)
            self.settings.set("played", {**self.played(), slug: time.time()})
            self.timer.start()
        except OSError as e:
            self.fail(slug, "start", e)
        self.changed.emit()

    # -- this machine and the choices for each game ---------------------------------
    def screens(self):
        """The displays Qt knows, in physical pixels; empty without a GUI."""
        try:
            from PySide6.QtGui import QGuiApplication
            app = QGuiApplication.instance()
            out = []
            for s in (app.screens() if app else []):
                r = s.size()
                ratio = s.devicePixelRatio()
                out.append(hardware.Display(int(r.width() * ratio), int(r.height() * ratio),
                                            float(s.refreshRate() or 60.0), float(ratio), s == app.primaryScreen()))
            return out
        except Exception:
            return []

    def machine(self, refresh=False, screens=None):
        """What this machine is, asked once per run (the OS commands take a moment)."""
        if refresh or getattr(self, "_machine", None) is None:
            self._machine = hardware.detect(screens if screens is not None else self.screens(),
                                            ) if not os.environ.get("BLACKMETAL_NO_DETECT") else hardware.Machine()
        return self._machine

    def launch_choice(self, slug):
        """The player's own choices for a game, over the choices for all games, over 'auto'."""
        every = self.settings.get("launch", {})
        return {**every.get("*", {}), **every.get(slug, {})}

    def set_launch_choice(self, slug, **choice):
        every = dict(self.settings.get("launch", {}))
        merged = {**every.get(slug, {}), **choice}
        every[slug] = {k: v for k, v in merged.items() if v not in ("auto", None, "")}
        self.settings.set("launch", every)

    def stop(self, slug):
        proc = self.processes.get(slug)
        if not proc:
            return
        self.errors.pop(slug, None)
        del self.processes[slug]

        def work():
            proc.stop()
            self.changed.emit()
        self.changed.emit()
        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        ended = [slug for slug, proc in self.processes.items() if not proc.running()]
        for slug in ended:
            del self.processes[slug]
        if not self.processes:
            self.timer.stop()
        if ended:
            self.changed.emit()

    # -- without the window ----------------------------------------------------
    def prepare(self):
        """Read the catalogues on this machine without going online: what the command line needs
        (`--run` from the OS's menu). A manifest given as a file is a layer over the shipped one,
        as the published one is: it is kept when it was fetched, so a game that only the
        published catalogue lists still starts from the menu."""
        try:
            games = self.bundled = catalog.load_manifest()
            kept = self.home / "catalogue.json"
            if kept.is_file():
                games = merge(games, catalog.load_manifest(kept))
            if not urlparse(self.manifest_url).scheme in ("http", "https") and Path(self.manifest_url).is_file():
                games = merge(games, catalog.load_manifest(self.manifest_url))
            self.catalogue = listed(self.with_mods(games))
        except (OSError, catalog.ManifestError):
            pass

    def save_catalogue(self, games):
        """The published catalogue as it was last read, for a start without the network."""
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            text = json.dumps({"schema": catalog.SCHEMA, "games": [
                {**{"slug": g.slug, "title": g.title, "accent": g.accent, "teaches": g.teaches,
                    "note": g.note, "cover": list(g.cover), **({"engine": g.engine} if g.engine else {}),
                    **({"hero": g.hero, "focus": list(g.focus)} if g.hero else {}),
                    **({"thumb": g.thumb if g.thumb == "whole" else list(g.thumb)} if g.thumb else {})},
                 **({"path": g.path, "exec": list(g.exec)} if g.path else
                    {"builds": {t: {"version": b.version, "url": b.url, "exec": list(b.exec),
                                    "size": b.size, "sha256": b.sha256}
                                for t, b in g.builds.items()}})}
                for g in games]})
            tmp = self.home / "catalogue.tmp"
            tmp.write_text(text)
            tmp.replace(self.home / "catalogue.json")
        except OSError as e:
            self.log(f"The catalogue could not be kept: {e}")
            self.failed.emit("", f"The catalogue could not be kept: {e}")


def run_game(slug, home=None):
    """Start a game for the OS's own menu entry, with no window, and wait until it ends. The
    launcher has to stay: on Windows the game lives in a job that ends when the launcher does."""
    from PySide6.QtCore import QCoreApplication

    QCoreApplication.instance() or QCoreApplication([])
    controller = Controller(home)
    controller.prepare()
    if not controller.item(slug) or not controller.item(slug).playable():
        return False
    controller.start(slug)
    proc = controller.processes.get(slug)
    if proc is None:
        return False
    proc.proc.wait()
    return True
