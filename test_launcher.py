import os
os.environ.setdefault("BLACKMETAL_NO_DETECT", "1")
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from blackmetal import NAME, catalog, download, platform as _platform, process, registry  # noqa: E402
from blackmetal.app import Controller  # noqa: E402
from blackmetal.ui import model  # noqa: E402
from blackmetal.ui.model import view_for  # noqa: E402
from blackmetal.library import Item, Library, guess_command, status  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])  # one application for the whole run; a core one cannot draw

# A controller's worker thread holds the last reference to it when a test lets go. Python would then
# free the Qt object on that thread while its timer is registered on the main one, and Qt crashes
# in the next event loop. The real application keeps its one controller for its whole life, so
# the tests do the same.
_ALIVE = []
_controller_init = Controller.__init__


def _keep(self, *args, **kwargs):
    _controller_init(self, *args, **kwargs)
    _ALIVE.append(self)


Controller.__init__ = _keep

TARGET = _platform.target()
OTHER = "macos-arm64" if TARGET != "macos-arm64" else "linux-x86_64"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def manifest(slug="alpha", version="1.0.0", targets=(TARGET,), **extra):
    return json.dumps({"schema": 2, "games": [{
        "slug": slug, "title": slug.upper(), "accent": "#ff7a1a", "note": "A note.", **extra,
        "builds": {t: {"version": version, "url": f"{slug}-{version}.zip", "sha256": "0" * 64,
                       "exec": [slug]} for t in targets}}]})


def write(path, text):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text)
    return str(path)


def wait_until(check, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.03)
    return False


class Scratch(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)


class PlatformTest(unittest.TestCase):
    def test_targets_are_spelt_the_same_on_every_os(self):
        self.assertEqual(_platform.target("linux", "x86_64"), "linux-x86_64")
        self.assertEqual(_platform.target("linux", "aarch64"), "linux-arm64")
        self.assertEqual(_platform.target("win32", "AMD64"), "windows-x86_64")
        self.assertEqual(_platform.target("darwin", "arm64"), "macos-arm64")
        self.assertIn(_platform.target(), _platform.TARGETS)

    def test_home_can_be_moved(self):
        env = dict(os.environ, BLACKMETAL_HOME="/nonexistent/nowhere")
        self.assertEqual(_platform.default_home().name, NAME)
        self.assertEqual(Path(env["BLACKMETAL_HOME"]).name, "nowhere")


class CatalogTest(Scratch):
    def test_a_manifest_parses_and_resolves_against_its_own_location(self):
        path = write(self.dir / "m" / "games.json", manifest(cover=["c/a.png"]))
        (game,) = catalog.load_manifest(path)
        build = game.build()
        self.assertEqual(game.builds, {TARGET: build})
        self.assertEqual((game.cover, game.exec), ((str(self.dir / "m" / "c" / "a.png"),), ()))

    def test_a_build_for_another_machine_is_kept_under_its_own_key(self):
        (game,) = catalog.parse_manifest(manifest(targets=(TARGET, OTHER)))
        self.assertEqual(set(game.builds), {TARGET, OTHER})
        self.assertIsNone(catalog.parse_manifest(manifest(targets=(OTHER,)))[0].build())

    def test_urls_are_joined_onto_a_web_manifest(self):
        (game,) = catalog.parse_manifest(manifest(), "https://example.test/x/games.json")
        self.assertEqual(game.builds[TARGET].url, "https://example.test/x/alpha-1.0.0.zip")

    def test_bad_manifests_say_what_is_wrong(self):
        for text, why in (("not json", "not JSON"), ('{"schema": 1}', "schema must be 2"),
                          (manifest(slug="Bad Slug"), "slug"), (manifest().replace("#ff7a1a", "red"), "accent"),
                          (manifest().replace("0" * 64, "zz"), "sha256"),
                          ('{"schema": 2, "games": [{"slug": "a", "title": "A", "accent": "#000000"}]}',
                           "neither builds nor path")):
            with self.subTest(why), self.assertRaisesRegex(catalog.ManifestError, why):
                catalog.parse_manifest(text)

    def test_a_slug_listed_twice_is_refused(self):
        two = json.loads(manifest())
        two["games"].append(dict(two["games"][0]))
        with self.assertRaisesRegex(catalog.ManifestError, "twice"):
            catalog.parse_manifest(json.dumps(two))

    def test_merge_lets_the_published_catalogue_replace_a_game_and_keeps_the_rest(self):
        extra = json.loads(manifest("a"))
        extra["games"].append({"slug": "b", "title": "B", "accent": "#000000", "path": "b"})
        shipped = catalog.parse_manifest(json.dumps(extra))
        published = catalog.parse_manifest(manifest("a", "2.0.0"))
        merged = catalog.merge(shipped, published)
        self.assertEqual([(g.slug, g.builds[TARGET].version if g.builds else None) for g in merged],
                         [("a", "2.0.0"), ("b", None)])

    def test_a_game_whose_folder_is_gone_is_still_listed_without_it(self):
        # A packaged launcher has no source checkouts: every game stays on the shelf, as a download
        # when it has a build and as "no build yet" when it has not.
        games = catalog.parse_manifest(json.dumps({"schema": 2, "games": [
            {"slug": "a", "title": "A", "accent": "#ff7a1a", "path": "missing"}]}), str(self.dir))
        (a,) = catalog.listed(games)
        self.assertEqual((a.slug, a.path, a.exec, status(Item(a), TARGET)), ("a", "", (), "unavailable"))
        games = catalog.parse_manifest(manifest("a", path="missing"), str(self.dir))
        (a,) = catalog.listed(games)
        self.assertEqual((a.path, status(Item(a), TARGET)), ("", "install"))

    def test_a_game_whose_folder_is_here_is_played_from_it_not_downloaded(self):
        (self.dir / "here").mkdir()
        games = catalog.parse_manifest(manifest("a", path="here", exec=["run.sh"]), str(self.dir))
        (a,) = catalog.listed(games)
        self.assertEqual((a.path, a.builds, status(Item(a), TARGET)), (str(self.dir / "here"), {}, "ready"))

    def test_hero_and_focus_are_optional_and_checked(self):
        base = {"slug": "a", "title": "A", "accent": "#ff7a1a", "path": "."}
        plain = catalog.parse_game(base, str(self.dir))
        self.assertEqual((plain.hero, plain.focus), ("", catalog.DEFAULT_FOCUS))
        full = catalog.parse_game({**base, "hero": "art/h.jpg", "focus": [0.2, 1]}, str(self.dir))
        self.assertEqual(full.hero, str(self.dir / "art" / "h.jpg"))
        self.assertEqual(full.focus, (0.2, 1.0))
        for bad in ([0.5], [0.5, 1.5], "centre", [True, 0.5], [0.1, "x"]):
            with self.assertRaises(catalog.ManifestError, msg=bad):
                catalog.parse_game({**base, "focus": bad}, str(self.dir))

    def test_thumb_is_optional_a_point_or_whole_and_checked(self):
        base = {"slug": "a", "title": "A", "accent": "#ff7a1a", "path": "."}
        self.assertIsNone(catalog.parse_game(base, str(self.dir)).thumb)
        self.assertEqual(catalog.parse_game({**base, "thumb": [0, 0.5]}, str(self.dir)).thumb, (0.0, 0.5))
        self.assertEqual(catalog.parse_game({**base, "thumb": "whole"}, str(self.dir)).thumb, "whole")
        for bad in ([0.5], [0.5, 1.5], "centre", [True, 0.5], 3):
            with self.assertRaises(catalog.ManifestError, msg=bad):
                catalog.parse_game({**base, "thumb": bad}, str(self.dir))

    def test_the_shipped_catalogue_bleeds_only_pictures_with_no_lettering(self):
        games = {g["slug"]: g for g in json.loads((catalog.PACK / "games.json").read_text())["games"]}
        self.assertEqual({slug for slug, g in games.items() if g.get("hero")},
                         {"gigawatt", "spikes", "grid", "loadpath", "equilibrium", "circuits"})  # lenscraft has none
        self.assertNotIn("cover", games["lenscraft"])  # it is the generated plate until it has a picture
        self.assertNotIn("thumb", games["lenscraft"])
        self.assertEqual(games["circuits"]["hero"], "assets/hero/circuits.webp")
        for g in games.values():
            if g.get("hero"):
                self.assertTrue((catalog.PACK / g["hero"]).is_file(), g["slug"])

    def test_a_catalogue_kept_for_offline_starts_keeps_the_thumb(self):
        game = catalog.parse_game({"slug": "a", "title": "A", "accent": "#ff7a1a", "path": ".", "thumb": [0.1, 0.5]},
                                  str(self.dir))
        c = Controller(self.dir / "home", "http://127.0.0.1:9/none.json")
        c.save_catalogue([game])
        again = json.loads((self.dir / "home" / "catalogue.json").read_text())["games"][0]
        self.assertEqual(again["thumb"], [0.1, 0.5])

    def test_a_hero_that_is_not_on_this_machine_is_not_offered(self):
        write(self.dir / "art" / "h.jpg", "x")
        game = catalog.parse_game({"slug": "a", "title": "A", "accent": "#ff7a1a", "path": ".",
                                   "hero": "art/h.jpg"}, str(self.dir))
        self.assertEqual(Item(game).hero(), str(self.dir / "art" / "h.jpg"))
        (self.dir / "art" / "h.jpg").unlink()
        self.assertIsNone(Item(game).hero())
        self.assertIsNone(Item(None, Library(self.dir).add_manual("B", self.dir)).hero())

    def test_the_shipped_copy_follows_the_text_rules(self):
        for g in catalog.load_manifest():
            for text in (g.teaches, g.note):
                self.assertNotRegex(text, r"(?i)\breal\b", g.slug)
                self.assertNotRegex(text, r"\bowner\b|\bnot played\b", g.slug)
            self.assertRegex(g.teaches, r"^[A-Z][^:]*: \S", g.slug)  # kicker, then a plain list
            self.assertNotIn(g.teaches[-1], ".!", g.slug)

    def test_the_shipped_catalogue_reads(self):
        # On a development machine the seven source checkouts sit beside the launcher and each is
        # ready; elsewhere they do not exist, and the same catalogue still lists all seven.
        shipped = catalog.load_manifest()
        self.assertEqual(len({g.slug for g in shipped}), len(shipped))
        self.assertGreaterEqual(len(shipped), 7)
        for g in catalog.listed(shipped):
            if g.path:
                self.assertEqual(status(Item(g), TARGET), "ready", g.slug)
                self.assertTrue(Item(g).covers(), g.slug)

    def test_a_fresh_install_lists_every_game(self):
        # The catalogue as a packaged launcher sees it: beside games.json there are no checkouts.
        elsewhere = self.dir / "pack"
        elsewhere.mkdir()
        shutil.copy(catalog.BUNDLED_MANIFEST, elsewhere / "games.json")
        games = catalog.listed(catalog.load_manifest(elsewhere / "games.json"))
        self.assertEqual([g.slug for g in games], ["gigawatt", "spikes", "grid", "loadpath", "equilibrium",
                                                   "circuits", "lenscraft"])
        released = {"gigawatt", "spikes", "grid", "equilibrium", "circuits"}
        for target in ("linux-x86_64", "windows-x86_64", "macos-arm64"):
            for g in games:
                self.assertEqual(status(Item(g), target), "install" if g.slug in released else "unavailable",
                                 f"{g.slug} {target}")
        for g in games:
            for b in g.builds.values():
                self.assertRegex(b.url, r"^https://github\.com/blackmetaltech/", g.slug)
                self.assertTrue(b.exec and len(b.sha256) == 64, g.slug)

    def test_the_shipped_pictures_are_in_the_launcher(self):
        # Packaged, the launcher has only its own folder: every hero is a file inside it.
        pack = catalog.PACK.resolve()
        heroes = {g.slug: Path(g.hero) for g in catalog.load_manifest() if g.hero}
        self.assertEqual(set(heroes), {"gigawatt", "spikes", "grid", "loadpath", "equilibrium", "circuits"})
        for slug, hero in heroes.items():
            self.assertTrue(hero.is_file() and pack in hero.resolve().parents, slug)


class LibraryTest(Scratch):
    def library(self):
        self.path = self.dir / "library.json"
        write(self.path, json.dumps({"games": [
            {"kind": "manual", "slug": "old", "title": "OLD", "dir": str(self.dir), "exec": ["old"]}]}))
        return Library(self.dir)

    def test_records_are_read_back_as_they_were_saved(self):
        lib = self.library()
        self.assertEqual((lib.get("old").kind, lib.get("old").exec), ("manual", ("old",)))
        record = lib.add_manual("A Game", self.dir, ["run"])
        again = Library(self.dir)
        self.assertEqual(again.get("old").exec, ("old",))
        self.assertEqual(again.get(record.slug).title, "A Game")

    def test_two_games_with_one_name_get_their_own_slugs(self):
        lib = self.library()
        first, second = lib.add_manual("Grid", self.dir), lib.add_manual("Grid", self.dir)
        self.assertEqual((first.slug, second.slug), ("grid", "grid-2"))

    def test_a_downloaded_game_is_remembered_with_its_version_and_forgotten(self):
        lib = Library(self.dir)
        (game,) = catalog.parse_manifest(manifest())
        lib.mark_installed(game, self.dir / "games/alpha", "1.0.0")
        (self.dir / "games/alpha").mkdir(parents=True)
        self.assertEqual(status(Item(game, Library(self.dir).get("alpha"))), "ready")
        lib.remove("alpha")
        self.assertEqual(Library(self.dir).records, {})

    def test_an_installed_game_is_ready_then_out_of_date(self):
        (old,) = catalog.parse_manifest(manifest(version="1.0.0"))
        (new,) = catalog.parse_manifest(manifest(version="2.0.0"))
        self.assertEqual(status(Item(new)), "install")
        item = Item(new, Library.mark_installed(Library(self.dir), old, self.dir, "1.0.0"))
        self.assertEqual(status(item), "update")

    def test_a_release_that_is_not_for_this_machine(self):
        (game,) = catalog.parse_manifest(manifest(targets=(OTHER,)))
        self.assertEqual(status(Item(game)), "unavailable")

    def test_a_folder_added_by_hand_that_is_gone(self):
        gone = Library(self.dir).add_manual("Gone", self.dir / "nope", ["x"])
        self.assertEqual(status(Item(None, gone)), "missing")

    def test_a_download_that_has_been_deleted_offers_itself_again(self):
        (game,) = catalog.parse_manifest(manifest())
        record = Library(self.dir).mark_installed(game, self.dir / "games/alpha", "1.0.0")
        self.assertEqual(status(Item(game, record)), "install")
        (self.dir / "games/alpha").mkdir(parents=True)
        self.assertEqual(status(Item(game, record)), "ready")

    def test_a_descriptor_in_the_folder_names_the_start_command_and_the_cover(self):
        game_dir = self.dir / "g"
        write(game_dir / "blackmetal.json", json.dumps(
            {"title": "Real Name", "accent": "#123456", "note": "From the folder.",
             "exec": ["bin", "game"], "cover": ["art.png"]}))
        write(game_dir / "art.png", "x")
        item = Item(None, Library(self.dir).add_manual("g", game_dir))
        self.assertEqual((item.title(), item.accent(), item.note()), ("Real Name", "#123456", "From the folder."))
        self.assertEqual(item.command(), ["bin", "game"])
        self.assertEqual(item.covers()[0], str(game_dir / "art.png"))

    def test_an_obvious_start_script_is_found_and_nothing_invented(self):
        write(self.dir / "run.sh", "#!/bin/sh\n")
        self.assertEqual(guess_command(self.dir), ["run.sh"])
        self.assertEqual(guess_command(self.dir / "nope"), [])
        (self.dir / "Grid.app/Contents/MacOS").mkdir(parents=True)
        write(self.dir / "Grid.app/Contents/Info.plist", plist("GridBin"))
        self.assertEqual(guess_command(self.dir / "Grid.app"), ["Contents/MacOS/GridBin"])


def plist(executable):
    import plistlib
    return plistlib.dumps({"CFBundleExecutable": executable}).decode()


class DownloadTest(Scratch):
    def serve(self, payload, headers=()):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                start = int(self.headers.get("Range", "bytes=0-").replace("bytes=", "").split("-")[0])
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(payload) - start))
                for key, value in headers:
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(payload[start:])
                del self.path

            def log_message(self, *_):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/game.zip"

    def zip_of(self, files, mode="w"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, mode) as z:
            for name, data in files.items():
                z.writestr(name, data)
        return buf.getvalue()

    def test_a_download_is_checked_and_put_in_place(self):
        payload = b"release"
        seen = []
        dest = self.dir / "d" / "game.zip"
        download.fetch(self.serve(payload), dest, sha256(payload), progress=lambda d, t: seen.append((d, t)))
        self.assertEqual(dest.read_bytes(), payload)
        self.assertEqual(seen[-1], (len(payload), len(payload)))

    def test_a_file_that_does_not_match_its_checksum_is_discarded(self):
        dest = self.dir / "game.zip"
        with self.assertRaises(download.ChecksumError):
            download.fetch(self.serve(b"tampered"), dest, "0" * 64)
        self.assertFalse(dest.exists())
        self.assertFalse(dest.with_name("game.zip.part").exists())

    def test_an_interrupted_download_continues(self):
        payload = b"0123456789" * 1000
        url = self.serve(payload)
        dest = self.dir / "game.zip"
        dest.with_name("game.zip.part").write_bytes(payload[:4000])
        download.fetch(url, dest, sha256(payload), resume=True)
        self.assertEqual(dest.read_bytes(), payload)

    def test_an_archive_is_unpacked_and_a_single_top_folder_lifted(self):
        archive = self.dir / "a.zip"
        archive.write_bytes(self.zip_of({"alpha-1.0.0/alpha": "#!/bin/sh\n", "alpha-1.0.0/data/x": "1"}))
        dest = download.install(archive, self.dir / "games" / "alpha")
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["alpha", "data"])

    def test_an_update_replaces_the_old_files_whole(self):
        dest = self.dir / "games" / "alpha"
        archive = self.dir / "a.zip"
        archive.write_bytes(self.zip_of({"old.txt": "1"}))
        download.install(archive, dest)
        archive.write_bytes(self.zip_of({"new.txt": "2"}))
        download.install(archive, dest)
        self.assertEqual([p.name for p in dest.iterdir()], ["new.txt"])
        self.assertFalse((self.dir / "games" / "alpha.old").exists())

    def test_a_mac_bundle_is_left_whole(self):
        archive = self.dir / "a.zip"
        archive.write_bytes(self.zip_of({"Alpha.app/Contents/MacOS/Alpha": "#!/bin/sh\n"}))
        dest = download.install(archive, self.dir / "games" / "alpha")
        self.assertEqual([p.name for p in dest.iterdir()], ["Alpha.app"])

    def test_an_archive_writing_outside_its_folder_is_refused(self):
        archive = self.dir / "a.zip"
        archive.write_bytes(self.zip_of({"../../escape.sh": "x"}))
        with self.assertRaises(download.UnsafeArchive):
            download.install(archive, self.dir / "games" / "alpha")
        self.assertFalse((self.dir / "escape.sh").exists())

    def test_a_tarball_unpacks_with_its_permissions(self):
        script = self.dir / "build" / "alpha"
        write(script, "#!/bin/sh\n")
        script.chmod(0o755)
        archive = self.dir / "a.tar.gz"
        with tarfile.open(archive, "w:gz") as t:
            t.add(script, arcname="alpha")
        download.install(archive, self.dir / "games" / "alpha")
        self.assertTrue(os.access(self.dir / "games" / "alpha" / "alpha", os.X_OK))


class RegistryFiles:
    """OS entries written into a scratch folder, for any system: only files, so any OS can test.
    A mixin, not a test case: the classes below say which system's entries they read."""

    @property
    def apps(self):
        return self.dir / "xdg" / "applications"

    def entry(self, slug="alpha", title="Alpha", icon=None):
        return registry.AppEntry(slug, title, ("/usr/bin/python3", "/l/launcher.py", "--run", slug), icon)


@unittest.skipUnless(_platform.LINUX, "reads the Linux desktop entry it wrote")
class RegistryTest(RegistryFiles, Scratch):
    def registry(self):
        return registry.Registry(self.dir, self.apps)

    def test_each_game_gets_a_desktop_entry_with_an_absolute_icon(self):
        icon = write(self.dir / "icons" / "alpha.png", "png")
        self.registry().sync([self.entry(icon=icon)])
        text = (self.apps / "blackmetal-alpha.desktop").read_text()
        self.assertIn("Name=Alpha\n", text)
        self.assertIn("Exec=/usr/bin/python3 /l/launcher.py --run alpha\n", text)
        self.assertIn(f"Icon={self.dir}/icons/alpha.png\n", text)
        self.assertEqual(json.loads((self.dir / "registry.json").read_text()),
                         {"alpha": str(self.apps / "blackmetal-alpha.desktop")})

    def test_a_game_that_is_gone_leaves_the_menu(self):
        icon = write(self.dir / "icons" / "alpha.png", "png")
        self.registry().sync([self.entry(icon=icon)])
        self.registry().sync([])
        self.assertEqual(list(self.apps.iterdir()), [])
        self.assertFalse((self.dir / "icons" / "alpha.png").exists())

    def test_a_sync_that_fails_half_way_is_retried_on_the_next_one(self):
        self.registry().sync([self.entry()])
        Path(self.dir / "registry.json").write_text("{")
        self.registry().sync([self.entry(slug="beta", title="Beta")])
        self.assertTrue((self.apps / "blackmetal-beta.desktop").is_file())


class MacBundleTest(RegistryFiles, Scratch):
    def test_on_macOS_each_game_is_an_app_bundle(self):
        # Written here, on whatever OS runs the tests: the bundle is only files.
        import plistlib
        icon = write(self.dir / "icons" / "alpha.png", "png")
        registry.Registry(self.dir, self.apps, system="macos").sync([self.entry(icon=icon)])
        bundle = self.apps / "Alpha.app"
        with open(bundle / "Contents" / "Info.plist", "rb") as f:
            plist = plistlib.load(f)
        self.assertEqual(plist["CFBundleExecutable"], "blackmetal-alpha")
        self.assertEqual(plist["CFBundleIdentifier"], "tech.blackmetal.alpha")
        self.assertNotIn("LSBackgroundOnly", plist)
        script = bundle / "Contents" / "MacOS" / "blackmetal-alpha"
        self.assertEqual(script.read_text(),
                         "#!/bin/sh\nexec '/usr/bin/python3' '/l/launcher.py' '--run' 'alpha' \"$@\"\n")
        self.assertTrue(os.access(script, os.X_OK))
        self.assertEqual((bundle / "Contents" / "Resources" / "icon.png").read_text(), "png")
        registry.Registry(self.dir, self.apps, system="macos").sync([])  # and it leaves again
        self.assertFalse(bundle.exists())


class ExecLineTest(unittest.TestCase):
    def test_arguments_with_reserved_characters_are_escaped(self):
        line = registry.desktop_exec(["/opt/a b/game", "it's", "50%; done", "plain"])
        self.assertEqual(line, "/opt/a b/game it\\'s 50\\%\\; done plain")


class ProcessTest(Scratch):
    def test_a_program_named_without_a_path_is_run_from_the_games_folder(self):
        # `run.sh` on its own would be looked up on PATH, and the game would not start.
        write(self.dir / "run.sh", "#!/bin/sh\necho from the folder\n")
        self.assertEqual(process.resolve(["run.sh", "--full"], self.dir), [str(self.dir / "run.sh"), "--full"])
        self.assertEqual(process.resolve(["make", "run"], self.dir), ["make", "run"])
        self.assertEqual(process.resolve(["bin/game"], self.dir), ["bin/game"])

    def game(self, makefile):
        write(self.dir / "Makefile", makefile)
        return process.launch(["make", "run"], self.dir, self.dir / "run.log")

    SIDECAR = ("#!/usr/bin/env python3\nimport signal, time\n"
               "signal.signal(signal.SIGTERM, signal.SIG_IGN)\ntime.sleep(300)\n")
    FAKE_GAME = """#!/usr/bin/env python3
import subprocess, sys, time
# Like a game with a helper of its own: start it in a session of its own, then keep running.
subprocess.Popen([sys.executable, sys.argv[1], "saves"], start_new_session=True)
time.sleep(300)
"""

    def fake(self, sleep=300):
        bridge = write(self.dir / "bridge.py", self.SIDECAR)
        game = write(self.dir / "fake.py", self.FAKE_GAME)
        write(self.dir / "Makefile", f"run:\n\t@python3 {game} {bridge}\n")
        return bridge

    def sidecars(self, path):
        out = process._run(["pgrep", "-f", f"python3 {path} saves"]).split()
        return [int(p) for p in out if int(p) not in (os.getpid(), os.getppid())]

    @unittest.skipIf(_platform.WINDOWS, "a POSIX process group")
    def test_launch_runs_the_command_and_logs_its_output(self):
        proc = self.game("run:\n\t@echo started\n\tsleep 300\n")
        try:
            self.assertTrue(wait_until(lambda: "started" in proc.log.read_text()))
            self.assertTrue(proc.running())
        finally:
            proc.stop()
        self.assertFalse(proc.running())

    @unittest.skipIf(_platform.WINDOWS, "a POSIX process group")
    def test_stop_ends_the_whole_process_group(self):
        # `make run` pipes through tee in the real games, so the child must die too.
        proc = self.game("run:\n\t@sleep 301 | tee\n")
        time.sleep(0.3)
        proc.stop()
        self.assertFalse(proc.running())
        self.assertTrue(wait_until(lambda: not process._run(["pgrep", "-f", "sleep 301"]).strip()))

    @unittest.skipIf(_platform.WINDOWS, "a POSIX process group")
    def test_stop_ends_a_helper_that_left_the_process_group(self):
        bridge = self.fake()
        proc = process.launch(["make", "run"], self.dir, self.dir / "run.log")
        self.assertTrue(wait_until(lambda: self.sidecars(bridge)), "the helper never started")
        proc.stop()
        self.assertTrue(wait_until(lambda: not self.sidecars(bridge)), "the helper survived the stop")

    @unittest.skipIf(_platform.WINDOWS, "a POSIX process group")
    def test_stop_leaves_another_sessions_helper_alone(self):
        bridge = self.fake()
        write(self.dir / "Makefile", "run:\n\t@sleep 306\n")
        theirs = subprocess.Popen([sys.executable, bridge, "saves"], start_new_session=True)
        self.addCleanup(theirs.kill)
        proc = process.launch(["make", "run"], self.dir, self.dir / "run.log")
        proc.stop()
        self.assertIsNone(theirs.poll(), "another session's helper was killed")

    def test_stop_on_an_exited_game_is_harmless(self):
        proc = self.game("run:\n\t@true\n")
        proc.proc.wait()
        proc.stop()


class ControllerTest(Scratch):
    def setUp(self):
        super().setUp()
        self.apps = self.dir / "xdg" / "applications"

    def controller(self, slug="alpha", version="1.0.0", **extra):
        write(self.dir / "games.json", manifest(slug, version, **extra))
        controller = Controller(self.dir / "home", str(self.dir / "games.json"))
        controller.registry.apps = self.apps
        return controller

    def test_install_downloads_unpacks_remembers_and_registers(self):
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w") as z:
            z.writestr("alpha-1.0.0/alpha", "#!/bin/sh\n")
        payload = payload.getvalue()
        box = io.BytesIO()
        with zipfile.ZipFile(box, "w") as z:
            z.writestr("alpha-1.0.0/alpha", "#!/bin/sh\n")
        payload = box.getvalue()
        served = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                served["url"] = self.path
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        text = json.loads(manifest())
        text["games"][0]["builds"][TARGET].update(url=f"http://127.0.0.1:{server.server_port}/alpha-1.0.0.zip",
                                                  sha256=sha256(payload))
        write(self.dir / "games.json", json.dumps(text))
        controller = Controller(self.dir / "home", str(self.dir / "games.json"))
        controller.registry.apps = self.apps
        controller.prepare()
        self.assertEqual(status(controller.item("alpha")), "install")
        controller.install("alpha")
        self.assertTrue(wait_until(lambda: "alpha" not in controller.busy))
        self.assertEqual(status(controller.item("alpha")), "ready")
        self.assertTrue((self.dir / "home" / "games" / "alpha" / "alpha").is_file())
        self.assertTrue(wait_until(lambda: (self.apps / "blackmetal-alpha.desktop").is_file()))

    def pump(self, check, timeout=10):
        return wait_until(lambda: (APP.processEvents(), check())[1], timeout)

    def test_a_failed_download_is_one_plain_sentence_and_the_log_has_the_rest(self):
        text = json.loads(manifest())
        text["games"][0]["builds"][TARGET].update(url="http://127.0.0.1:9/never.zip")
        write(self.dir / "games.json", json.dumps(text))
        controller = Controller(self.dir / "home", str(self.dir / "games.json"))
        controller.prepare()
        controller.install("alpha")
        self.assertTrue(wait_until(lambda: "alpha" in controller.errors and "alpha" not in controller.busy))
        kind, sentence = controller.errors["alpha"]
        self.assertEqual(kind, "install")
        self.assertNotRegex(sentence, r"Error|Errno|http|127")
        self.assertIn("alpha: install failed", (self.dir / "home" / "logs" / "launcher.log").read_text())
        controller.start("alpha")  # nothing is installed to start: it is left alone, not a crash
        self.assertIn("alpha", controller.errors)

    def test_a_game_that_will_not_start_is_an_error_and_a_start_is_remembered(self):
        folder = self.dir / "g"
        write(folder / "run.sh", "#!/bin/sh\nexit 0\n")
        controller = self.controller()
        controller.prepare()
        record = controller.add_manual(str(folder), "G", ["sh", "run.sh"])
        controller.errors[record.slug] = ("start", "An old failure.")
        controller.start(record.slug)
        self.assertNotIn(record.slug, controller.errors)
        self.assertIn(record.slug, controller.played())
        self.assertAlmostEqual(controller.played()[record.slug], time.time(), delta=5)
        controller.processes[record.slug].proc.wait()
        controller.stop(record.slug)
        broken = controller.add_manual(str(folder), "H", ["missing-program"])
        controller.start(broken.slug)
        self.assertEqual(controller.errors[broken.slug][0], "start")
        self.assertNotIn(broken.slug, controller.played())

    def test_an_unreachable_catalogue_is_a_notice_with_the_reason_kept_apart(self):
        controller = self.controller()
        controller.manifest_url = str(self.dir / "not-there.json")
        controller.refresh()
        self.assertTrue(self.pump(lambda: controller.notice is not None))
        self.assertIn("not-there.json", controller.notice)
        self.assertFalse(controller.checking)
        self.assertIn("Catalogue not reached", (self.dir / "home" / "logs" / "launcher.log").read_text())
        controller.manifest_url = str(self.dir / "games.json")
        controller.refresh()
        self.assertTrue(self.pump(lambda: controller.notice is None and not controller.checking))

    def test_the_http_reason_names_the_status_and_the_address(self):
        from urllib.error import HTTPError, URLError
        from blackmetal.app import reason
        self.assertEqual(reason(HTTPError("http://x/y", 404, "Not Found", {}, None), "http://x/y"), "HTTP 404, http://x/y")
        self.assertEqual(reason(URLError("offline"), "http://x/y"), "offline, http://x/y")

    def test_the_published_catalogue_is_asked_for_at_start(self):
        from blackmetal import CATALOGUE_LIVE
        self.assertTrue(CATALOGUE_LIVE)
        self.assertTrue(Controller(self.dir / "h1").auto_check)
        calls = []
        controller = Controller(self.dir / "h3")
        controller.refresh = lambda: calls.append(1)
        controller.sync_registry = lambda *a, **k: None
        controller.load()
        self.assertEqual(calls, [1])

    def test_the_second_published_address_answers_when_the_first_does_not(self):
        import blackmetal.app as app
        controller = self.controller()
        good = str(self.dir / "games.json")
        old = app.MANIFEST_URLS
        try:
            app.MANIFEST_URLS = (str(self.dir / "gone.json"), good)
            controller.manifest_url = app.MANIFEST_URLS[0]
            self.assertEqual(controller.manifest_urls, app.MANIFEST_URLS)
            controller.refresh()
            self.assertTrue(self.pump(lambda: not controller.checking))
            self.assertIsNone(controller.notice)
            app.MANIFEST_URLS = (str(self.dir / "gone.json"), str(self.dir / "gone2.json"))
            controller.manifest_url = app.MANIFEST_URLS[0]
            controller.refresh()
            self.assertTrue(self.pump(lambda: controller.notice is not None))
            self.assertIn("gone.json", controller.notice)
        finally:
            app.MANIFEST_URLS = old

    def test_a_newer_version_read_online_is_still_known_after_a_start_with_no_network(self):
        import json as _json
        controller = self.controller()
        newer = _json.loads((self.dir / "games.json").read_text())
        slug = next(g["slug"] for g in newer["games"] if g.get("builds"))
        for g in newer["games"]:
            if g["slug"] == slug:
                for b in g["builds"].values():
                    b["version"] = "99.0.0"
        (self.dir / "newer.json").write_text(_json.dumps(newer))
        controller.manifest_url = str(self.dir / "newer.json")
        controller.refresh()
        self.assertTrue(self.pump(lambda: not controller.checking and controller.notice is None))
        again = Controller(self.dir / "home")
        again.sync_registry = lambda *a, **k: None
        again.auto_check = False
        again.load()
        versions = {b.version for b in again.item(slug).game.builds.values()}
        self.assertEqual(versions, {"99.0.0"})

    def test_a_game_whose_folder_moved_is_pointed_at_the_new_one(self):
        controller = self.controller()
        controller.prepare()
        record = controller.add_manual(str(self.dir / "old"), "Moved", ["run.sh"])
        write(self.dir / "new" / "run.sh", "#!/bin/sh\n")
        self.assertEqual(status(controller.item(record.slug)), "missing")
        controller.relocate(record.slug, str(self.dir / "new"))
        self.assertEqual(status(controller.item(record.slug)), "ready")

    def test_a_published_game_still_starts_from_the_menu_without_the_network(self):
        # The window reads the published catalogue; `--run` is another process and does not.
        controller = self.controller()
        controller.save_catalogue(catalog.parse_manifest(manifest("beta")))
        later = Controller(self.dir / "home", str(self.dir / "not-there.json"))
        later.prepare()
        self.assertEqual(status(later.item("beta")), "install")
        later.library.mark_installed(
            next(g for g in later.catalogue if g.slug == "beta"), self.dir / "home" / "games" / "beta", "1.0.0")
        (self.dir / "home" / "games" / "beta").mkdir(parents=True)
        self.assertEqual((status(later.item("beta")), later.item("beta").command()), ("ready", ["beta"]))
        self.assertTrue(later.item("beta").playable())

    def test_uninstall_removes_files_record_and_entry(self):
        controller = self.controller()
        controller.prepare()
        game = next(g for g in controller.catalogue if g.slug == "alpha")
        (self.dir / "home" / "games" / "alpha").mkdir(parents=True)
        write(self.dir / "home" / "games" / "alpha" / "alpha", "#!/bin/sh\n")
        controller.library.mark_installed(game, self.dir / "home" / "games" / "alpha", "1.0.0")
        controller.sync_registry(wait=True)
        self.assertTrue((self.apps / "blackmetal-alpha.desktop").is_file())
        controller.uninstall("alpha")
        self.assertTrue(wait_until(lambda: not (self.apps / "blackmetal-alpha.desktop").exists()))
        self.assertFalse((self.dir / "home" / "games" / "alpha").exists())
        self.assertEqual(controller.item("alpha").record, None)

    def test_uninstall_never_deletes_a_folder_the_user_added(self):
        controller = self.controller()
        controller.prepare()
        write(self.dir / "mine" / "run.sh", "#!/bin/sh\n")
        controller.add_manual(str(self.dir / "mine"), "Mine", ["run.sh"])
        controller.uninstall("mine")
        self.assertIsNone(controller.item("mine"))
        self.assertTrue((self.dir / "mine" / "run.sh").is_file())

    def test_a_game_added_by_hand_is_listed_playable_and_registered(self):
        folder = self.dir / "my game"
        write(folder / "run.sh", "#!/bin/sh\n")
        controller = self.controller()
        controller.prepare()
        record = controller.add_manual(str(folder), "My Game", ["run.sh"])
        item = controller.item(record.slug)
        self.assertEqual((status(item), item.command()), ("ready", ["run.sh"]))
        self.assertEqual(view_for(item).status, "Added by hand")
        controller.forget(record.slug)
        self.assertIsNone(controller.item(record.slug))
        self.assertEqual([p.name for p in folder.iterdir()], ["run.sh"])

    def test_start_and_stop(self):
        folder = self.dir / "g"
        write(folder / "run.sh", "#!/bin/sh\nsleep 300\n")
        controller = self.controller()
        controller.prepare()
        controller.add_manual(str(folder), "G", ["sh", "run.sh"])
        controller.start("g")
        self.assertTrue(controller.running("g"))
        controller.stop("g")
        self.assertFalse(controller.running("g"))
        self.assertTrue(wait_until(lambda: not process._run(["pgrep", "-f", "sleep 300"]).strip()))

    def test_a_running_game_is_never_installed_over(self):
        controller = self.controller()
        controller.prepare()
        controller.library.add_manual("alpha", self.dir, ["sleep", "300"])
        controller.start("alpha")
        try:
            controller.install("alpha")
            time.sleep(0.2)
            self.assertNotIn("alpha", controller.busy)
        finally:
            controller.stop("alpha")
        self.assertTrue(wait_until(lambda: not controller.running("alpha")))



class ModelTest(Scratch):
    """What a game looks like as words, one test per row of the design's table of states."""

    def item(self, version="1.0.0", installed=None, targets=(TARGET,), running=False):
        (game,) = catalog.parse_manifest(manifest(version=version, targets=targets))
        record = None
        if installed:
            (old,) = catalog.parse_manifest(manifest(version=installed))
            record = Library(self.dir).mark_installed(old, self.dir, installed)
        return Item(game, record)

    def view(self, item, **kw):
        return view_for(item, TARGET, **kw)

    def test_not_installed_offers_install_and_nothing_else(self):
        v = self.view(self.item())
        self.assertEqual((v.state, v.status, v.primary, v.action, v.buttons, v.rail),
                         ("not_installed", "Not installed \u00b7 v1.0.0", "Install", "install", (), "down"))
        self.assertEqual(v.glyph, "ring")

    def test_a_release_for_another_system_says_so_and_cannot_be_installed(self):
        v = view_for(self.item(targets=(OTHER,)), "linux-arm64")
        self.assertEqual((v.status, v.primary_enabled, v.action), ("No build for Linux ARM yet", False, ""))
        self.assertEqual(model.friendly_target("windows-arm64"), "Windows ARM")
        self.assertEqual(model.friendly_target("macos-x86_64"), "macOS")

    def test_a_game_with_no_release_at_all_says_coming_soon_and_has_no_install_button(self):
        (game,) = catalog.parse_manifest(json.dumps({"schema": 2, "games": [
            {"slug": "a", "title": "A", "accent": "#ff7a1a", "path": "missing"}]}), str(self.dir))
        (game,) = catalog.listed([game])
        v = view_for(Item(game), TARGET)
        self.assertEqual((v.state, v.status, v.primary, v.action, v.buttons), ("unavailable", "Coming soon", "", "", ()))
        from blackmetal.ui import layout
        self.assertEqual(layout.buttons_for(v, False), ())

    def test_installed_current_and_out_of_date(self):
        v = self.view(self.item(installed="1.0.0"))
        self.assertEqual((v.state, v.status, v.primary, v.buttons), ("installed", "Installed \u00b7 v1.0.0", "Play", ("folder",)))
        self.assertEqual(v.more, (("uninstall", "Uninstall"),))
        v = self.view(self.item(version="2.0.0", installed="1.0.0"))
        self.assertEqual((v.state, v.status, v.primary, v.buttons, v.rail),
                         ("update", "Update to v2.0.0 \u00b7 v1.0.0 installed", "Play", ("update", "folder"), "up"))
        self.assertEqual(v.glyph, "pip_up")
        self.assertEqual(self.view(self.item(installed="1.0.0"), log_exists=True).buttons, ("log", "folder"))

    def test_running_swaps_play_for_stop_and_has_no_more(self):
        v = self.view(self.item(installed="1.0.0"), running=True)
        self.assertEqual((v.status, v.primary, v.primary_kind, v.action, v.more, v.glyph),
                         ("Running", "Stop", "outline", "stop", (), "pip_pulse"))

    def test_progress_has_words_for_each_stage(self):
        item = self.item()
        v = self.view(item, busy=[0.42, "Downloading"])
        # the button says the stage; a status line above it would say it twice, so there is none
        self.assertEqual((v.status, v.primary, v.primary_kind, v.fraction, v.rail),
                         ("", "Downloading 42%", "track", 0.42, "progress"))
        v = self.view(item, busy=[1.0, "Downloading"])
        self.assertEqual((v.status, v.primary, v.fraction), ("", "Checking", None))
        v = self.view(item, busy=[1.0, "Installing"])
        self.assertEqual((v.status, v.primary, v.fraction, v.buttons), ("", "Unpacking", None, ()))

    def test_a_failure_is_one_plain_sentence_with_try_again(self):
        item = self.item()
        err = ("install", model.plain_error("install", download.ChecksumError("x.zip: checksum mismatch")))
        v = self.view(item, error=err)
        self.assertEqual((v.state, v.primary, v.action, v.glyph, v.rail),
                         ("error", "Try again", "install", "triangle", "triangle"))
        self.assertEqual(v.status, "The download did not match its checksum. Nothing was installed.")
        self.assertEqual(self.view(item, error=("start", "x")).action, "play")
        for text in (v.status, model.plain_error("start", OSError("boom")), model.plain_error("install", ValueError("x"))):
            self.assertNotRegex(text, r"Error|Exception|HTTP|Traceback")

    def test_a_folder_that_is_gone_offers_to_find_it(self):
        gone = Library(self.dir).add_manual("Gone", self.dir / "nope", ["x"])
        v = self.view(Item(None, gone))
        self.assertEqual((v.state, v.primary, v.action, v.path), ("missing", "Locate folder", "locate", str(self.dir / "nope")))
        self.assertEqual(v.more[0][0], "forget")

    def test_a_game_from_a_folder_and_one_added_by_hand(self):
        (game,) = catalog.parse_manifest(manifest(), str(self.dir))
        folder = self.dir / "src"
        write(folder / "run.sh", "x")
        local = catalog.Game("g", "G", "#ff7a1a", path=str(folder), exec=("run.sh",))
        self.assertEqual(self.view(Item(local)).status, "Local folder \u00b7 src")
        manual = Library(self.dir).add_manual("Mine", folder, ["run.sh"])
        self.assertEqual(self.view(Item(None, manual)).status, "Added by hand")

    def test_teaches_splits_into_a_kicker_and_a_line(self):
        self.assertEqual(model.split_teaches("Power systems: ac circuits, load flow"),
                         ("Power systems", "Ac circuits, load flow"))
        self.assertEqual(model.split_teaches("just a line"), ("", "Just a line"))

    def test_the_rail_runs_first_then_last_played_then_the_catalogue_order(self):
        items = [Item(catalog.Game(s, s.upper(), "#ff7a1a", path=".", exec=("x",))) for s in "abcd"]
        order = lambda running, played: [i.slug for i in model.rail_order(items, running, played)]
        self.assertEqual(order(set(), {}), list("abcd"))
        self.assertEqual(order(set(), {"c": 5, "d": 9}), list("dcab"))
        self.assertEqual(order({"b"}, {"c": 5, "d": 9}), list("bdca"))

    def test_hero_mode_follows_the_art_a_game_has(self):
        write(self.dir / "h.jpg", "x")
        hero = catalog.Game("a", "A", "#ff7a1a", path=".", hero=str(self.dir / "h.jpg"))
        self.assertEqual(model.hero_mode(Item(hero), "c.png"), "bleed")
        plain = catalog.Game("a", "A", "#ff7a1a", path=".")
        self.assertEqual(model.hero_mode(Item(plain), "c.png"), "print")
        self.assertEqual(model.hero_mode(Item(plain), None), "plate")


class TextTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QFontMetricsF
        from PySide6.QtWidgets import QApplication
        from blackmetal.ui import art, theme
        cls.app = QApplication.instance() or QApplication([])
        art.load_fonts()
        cls.fm = QFontMetricsF(theme.font(theme.BODY_FONT, 19))

    def test_text_that_fits_is_left_alone(self):
        self.assertEqual(model.wrap("A short line", self.fm, 600, 2), ["A short line"])

    def test_text_wraps_at_words_and_the_last_line_ends_in_an_ellipsis(self):
        text = "Stoichiometry, equilibrium, kinetics, reactors, separation, heat integration and control of plants"
        lines = model.wrap(text, self.fm, 300, 2)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].endswith("\u2026"), lines)
        self.assertFalse(lines[0].endswith("\u2026"))
        self.assertTrue(all(self.fm.horizontalAdvance(l) <= 300 for l in lines))
        self.assertEqual(model.wrap(text, self.fm, 300, 1)[0][-1], "\u2026")

    def test_a_path_is_cut_between_folders_and_keeps_the_last_ones_whole(self):
        path = "/tmp/blackmetal-scratch/home/rig3/gone/circuits"
        sep_parts = path.split("/")
        for width in (150, 230, 300):
            cut = model.elide_path(path, self.fm, width)
            self.assertLessEqual(self.fm.horizontalAdvance(cut), width, cut)
            self.assertTrue(cut.startswith("/tmp/") and cut.endswith("/circuits") and "\u2026" in cut, cut)
            for piece in cut.split("/"):
                self.assertTrue(piece == "\u2026" or piece in sep_parts, (width, piece, cut))  # no folder is cut in two
        self.assertEqual(model.elide_path("/a/b", self.fm, 400), "/a/b")
        self.assertEqual(model.elide_path("C:\\Games\\Some\\Deep\\Folder\\circuits", self.fm, 150).split("\\")[-1], "circuits")

    def test_a_path_is_cut_in_the_middle(self):
        path = "/home/someone/games/a/very/long/folder/name/that/goes/on"
        cut = model.elide_path(path, self.fm, 200)
        self.assertTrue(cut.startswith("/home") and cut.endswith("goes/on") and "\u2026" in cut, cut)
        self.assertLessEqual(self.fm.horizontalAdvance(cut), 200)


class ThemeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_accent_ink_is_lifted_only_as_far_as_it_has_to_be(self):
        from blackmetal.ui import theme
        for accent, ink in (("#2f6f8f", "#3e93bd"), ("#d94f30", "#de654a"), ("#ff7a1a", "#ff7a1a"),
                            ("#f2b705", "#f2b705"), ("#4fa3d1", "#4fa3d1"), ("#5cb85c", "#5cb85c"),
                            ("#b07fd6", "#b07fd6")):
            got = theme.accent_ink(accent)
            self.assertEqual(got.name(), ink, accent)
            self.assertGreaterEqual(theme.contrast_on_black(got), 6.0, accent)
        self.assertGreaterEqual(theme.contrast_on_black(theme.BONE), 16)
        self.assertGreaterEqual(theme.contrast_on_black(theme.ASH), 7.5)

    def test_sizes_for_the_three_windows_of_the_design(self):
        from blackmetal.ui.theme import metrics
        a, b, c = metrics(1280, 800), metrics(1920, 1080), metrics(760, 620)
        self.assertEqual((a.margin, a.wordmark, a.column, a.title_max, a.primary, a.tile, a.gap, a.print_w),
                         (48, (142, 52), 512, 84, (200, 52), (200, 112), 16, 608))
        self.assertEqual((b.margin, b.wordmark, b.title_max, b.primary, b.secondary_h, b.tile, b.gap, b.print_w),
                         (65, (191, 70), 112, (270, 70), 60, (240, 135), 20, 912))
        self.assertEqual((c.margin, c.wordmark, c.column, c.primary, c.tile, c.gap, c.narrow),
                         (24, (120, 44), 712, (160, 48), (168, 94), 12, True))
        self.assertEqual((c.s, c.ts), (0.8, 1.0))  # type never shrinks

    def test_motion_is_chosen_in_a_fixed_order(self):
        from blackmetal.ui.theme import resolve_motion as pick
        self.assertEqual(pick(env={}), "full")
        self.assertEqual(pick(env={}, os_reduced=True), "reduced")
        self.assertEqual(pick(env={}, setting="off", os_reduced=True), "off")
        self.assertEqual(pick(env={"BLACKMETAL_REDUCED_MOTION": "1"}, setting="full"), "reduced")
        self.assertEqual(pick(env={"BLACKMETAL_REDUCED_MOTION": "0"}), "full")
        self.assertEqual(pick(env={"BLACKMETAL_MOTION": "off", "BLACKMETAL_REDUCED_MOTION": "1"}), "off")
        self.assertEqual(pick(cli="full", env={"BLACKMETAL_MOTION": "off"}), "full")
        self.assertEqual(pick(cli="nonsense", env={}, setting="reduced"), "reduced")

    def test_settings_are_kept_and_a_broken_file_is_ignored(self):
        from blackmetal.settings import Settings
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        s = Settings(d / "home")
        self.assertIsNone(s.get("motion"))
        s.set("motion", "reduced")
        self.assertEqual(Settings(d / "home").get("motion"), "reduced")
        (d / "home" / "settings.json").write_text("{nope")
        self.assertEqual(Settings(d / "home").get("motion", "full"), "full")


SIZES = ((1280, 800), (1920, 1080), (760, 620), (720, 560))
TEXT_OVER_PICTURE = ("kicker", "title", "teaches", "status", "note", "top", "header", "notice", "rail", "rail_peek",
                     "heading", "body")


class StageTest(unittest.TestCase):
    """The real window, offscreen, with the seven games of the shipped catalogue as released builds."""

    @classmethod
    def setUpClass(cls):
        from blackmetal.ui import art
        from blackmetal.ui.window import QSS
        from tools.rig import Rig
        art.load_fonts()
        APP.setStyleSheet(QSS)
        cls.dir = Path(tempfile.mkdtemp())
        cls.rig = Rig(cls.dir)
        cls.slugs = [i.slug for i in cls.rig.s.items]

    @classmethod
    def tearDownClass(cls):
        cls.rig.close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        self.rig.reset()
        self.rig.settle()

    @property
    def s(self):
        return self.rig.s

    def layout_at(self, size):
        from blackmetal.ui.layout import compute_layout
        from blackmetal.ui.theme import metrics
        m = metrics(*size)
        return m, compute_layout(m, self.s.content(m))

    def every_state(self):
        """(slug, state) for all seven games in every state, the game selected."""
        from tools.rig import STATES
        for slug in self.slugs:
            for state in STATES:
                self.rig.reset()
                self.rig.put(slug, state)
                self.rig.select(slug)
                yield slug, state

    # -- the numbered checks of the design --------------------------------------------------------
    def test_1_no_text_is_smaller_than_14_px_at_any_size_in_any_state(self):
        for slug, state in self.every_state():
            for size in SIZES:
                m, L = self.layout_at(size)
                for rec in L.recs:
                    self.assertGreaterEqual(rec.px, 14, (slug, state, size, rec.kind, rec.text))
        for w in self.s.findChildren(QWidget_()):
            if hasattr(w, "font") and w.font().pixelSize() > 0:
                self.assertGreaterEqual(w.font().pixelSize(), 14, w)
        import re
        from blackmetal.ui.window import QSS
        for px in re.findall(r"font-size:\s*(\d+)px", QSS):
            self.assertGreaterEqual(int(px), 14)
        self.assertNotRegex(QSS, r"font-size:\s*\d+pt")

    def test_2_nothing_overlaps_leaves_the_window_or_is_cut_but_the_few_that_may(self):
        from PySide6.QtCore import QRectF
        for slug, state in self.every_state():
            for size in SIZES:
                m, L = self.layout_at(size)
                window = QRectF(0, 0, m.w, m.h)
                boxes = [(f"{r.kind}:{r.text[:20]}", r.rect) for r in L.recs if not r.control and r.kind != "rail_peek"]
                boxes += [(f"control:{k}", QRectF(r)) for k, r in L.controls.items()]
                boxes += [("wordmark", L.rects["wordmark"])]
                if "print_box" in L.rects:
                    boxes.append(("print", L.rects["print_box"]))
                for name, rect in boxes:
                    self.assertTrue(window.contains(rect), (slug, state, size, name, rect))
                for i, (a, ra) in enumerate(boxes):
                    for b, rb in boxes[i + 1:]:
                        self.assertFalse(ra.intersects(rb), (slug, state, size, a, ra, b, rb))
                for r in L.recs:  # no cut text, but rail titles, the teaches line and a path
                    if r.kind not in ("rail", "rail_peek", "teaches") and not (r.kind == "status" and state == "missing"):
                        self.assertNotIn("\u2026", r.text, (slug, state, size, r.kind))

    def test_2b_the_empty_library_and_the_notice_fit_too(self):
        from PySide6.QtCore import QRectF
        from blackmetal.ui.layout import Content, compute_layout
        from blackmetal.ui.theme import metrics
        for size in SIZES:
            m = metrics(*size)
            for notice in ("", "Catalogue not reached. Showing the games on this computer.", "Up to date"):
                L = compute_layout(m, Content(empty=True, notice=notice, try_again=notice.startswith("Cat")))
                boxes = [(r.text, r.rect) for r in L.recs if not r.control]
                boxes += [(k, QRectF(r)) for k, r in L.controls.items()] + [("wordmark", L.rects["wordmark_empty"])]
                for name, rect in boxes:
                    self.assertTrue(QRectF(0, 0, m.w, m.h).contains(rect), (size, name))
                for i, (a, ra) in enumerate(boxes):
                    for b, rb in boxes[i + 1:]:
                        self.assertFalse(ra.intersects(rb), (size, a, b))
        for size in SIZES:  # a library of one game with the notice: the header row holds both
            m = metrics(*size)
            self.rig.reset()
            c = self.s.content(m)
            from dataclasses import replace
            c = replace(c, notice="Catalogue not reached. Showing the games on this computer.", try_again=True)
            L = compute_layout(m, c)
            names = [(r.text, r.rect) for r in L.recs if r.kind in ("header", "notice")] + \
                [("try", QRectF(L.controls["try"]))]
            for i, (a, ra) in enumerate(names):
                self.assertGreaterEqual(ra.left(), 0)
                self.assertLessEqual(ra.right(), m.w)
                for b, rb in names[i + 1:]:
                    self.assertFalse(ra.intersects(rb), (size, a, b))

    def test_3_text_over_a_picture_has_a_dark_enough_background(self):
        from blackmetal.ui import scene
        from blackmetal.ui.theme import TEXT_ON_PICTURE_MAX_L, metrics
        art_ = self.rig.art
        for size in ((1280, 800), (1920, 1080), (760, 620)):
            m = metrics(*size)
            for slug in self.slugs:
                self.rig.select(slug)
                item = self.s.selected()
                sc = self.s.request_scene(item, m)
                self.assertIsNotNone(sc, (slug, size))
                bg = scene.compose(sc.a.toImage(), sc.b.toImage(), m)
                L = self.layout_at(size)[1]
                for rec in L.recs:
                    if rec.kind not in TEXT_OVER_PICTURE:
                        continue
                    r = rec.rect.toAlignedRect().intersected(bg.rect())
                    if rec.control:
                        r = L.controls[rec.control].intersected(bg.rect())
                    if r.isEmpty():  # a title wholly off the window: nothing there to read
                        continue
                    lum = scene.p95_luminance(bg, r)
                    self.assertLessEqual(lum, TEXT_ON_PICTURE_MAX_L, (slug, size, rec.kind, rec.text, round(lum, 3)))

    def test_4_every_control_is_at_least_44_by_44_at_1280_by_800(self):
        for slug, state in self.every_state():
            m, L = self.layout_at((1280, 800))
            for key, rect in L.controls.items():
                self.assertGreaterEqual(rect.width(), 44, (slug, state, key))
                self.assertGreaterEqual(rect.height(), 44, (slug, state, key))

    def test_5_the_set_of_font_families_is_exactly_the_two(self):
        from blackmetal.ui import art, theme
        from PySide6.QtGui import QFontInfo
        base = lambda font: next(f for f in theme.FAMILIES if QFontInfo(font).family().startswith(f))
        self.assertEqual({base_ for base_ in (next(f for f in theme.FAMILIES if k.startswith(f)) for k in art.load_fonts())},
                         set(theme.FAMILIES))  # the five files are two families (a weight may carry its own name)
        families = set()
        for slug, state in self.every_state():
            for rec in self.layout_at((1280, 800))[1].recs:
                families.add(base(theme.role_font(rec.role, self.s.m, rec.px)))
        from PySide6.QtWidgets import QLabel, QLineEdit
        from blackmetal.ui.widgets import StageButton
        for kind in (StageButton, QLabel, QLineEdit):
            for w in self.s.findChildren(kind):
                families.add(base(w.font()))
        self.assertEqual(families, set(theme.FAMILIES))
        import re
        from blackmetal.ui.window import QSS
        self.assertEqual(set(re.findall(r'font-family:\s*"([^"]+)"', QSS)), {"Alegreya Sans"})
        self.assertNotRegex(QSS + Path(catalog.PACK / "blackmetal" / "ui" / "stage.py").read_text(), r"(?i)monospace|courier")

    def test_6_outside_the_pictures_only_black_bone_the_accent_and_the_fault_colour(self):
        from PySide6.QtGui import QColor
        from blackmetal.ui import theme
        for slug, state in (("lenscraft", "installed"), ("lenscraft", "error"), ("lenscraft", "update")):
            self.rig.reset()
            self.rig.put(slug, state)
            self.rig.select(slug)
            img = self.rig.s.grab().toImage()
            accent = QColor(self.s.selected().accent())
            keep = [self.s.lay.rects.get("print_box")] if self.s.lay.rects.get("print_box") else []
            keep += [self.s.tile_rect(i) for i in range(len(self.s.items))]
            ramps = [(QColor(0, 0, 0), QColor(theme.BONE)), (QColor(0, 0, 0), accent),
                     (QColor(0, 0, 0), QColor(theme.FAULT)), (QColor(0, 0, 0), self.s.ink),
                     (QColor(theme.BONE), self.s.ink)]
            bad = total = 0
            for y in range(0, img.height(), 5):
                for x in range(0, img.width(), 5):
                    if any(r.contains(x, y) for r in keep if r is not None):
                        continue
                    c = img.pixelColor(x, y)
                    total += 1
                    if not any(_near_segment(c, a, b) <= 14 for a, b in ramps):
                        bad += 1
            self.assertLessEqual(bad / total, 0.005, (slug, state, bad, total))

    def test_7_the_paint_is_fast_enough_for_software_rendering(self):
        from blackmetal.ui import bench
        self.rig.reset()
        self.s.motion = "full"
        r = bench.measure(self.s, APP, steps=8)
        self.s.motion = "off"
        self.assertGreater(r["frames"], 30)
        self.assertLessEqual(r["p95_ms"], 8.0, r)  # dropped frames are in the bench's own report, not here: a shared machine

    def test_8_an_idle_window_paints_nothing_and_a_running_game_only_its_own_corners(self):
        from PySide6.QtCore import QRect
        from PySide6.QtTest import QTest
        s = self.s
        s.motion = "full"
        s.anim.motion = "full"
        self.rig.settle()
        QTest.qWait(300)  # whatever was already queued
        s.record_paints = True
        s.paints.clear()
        QTest.qWait(1500)
        self.assertEqual(s.paints, [], "idle: no paint, no timer")
        self.assertTrue(s.anim.idle)
        self.assertFalse(s.anim.timer.isActive())
        self.rig.put("grid", "running")
        self.rig.select("grid")
        QTest.qWait(700)  # the crossfade and the lifts have ended
        self.assertTrue(s.run_timer.isActive())
        s.paints.clear()
        QTest.qWait(1000)
        i = s.index()
        allowed = s.tile_rect(i).toAlignedRect().adjusted(-8, -8, 8, 8).united(
            s.lay.rects["glyph"].toAlignedRect().adjusted(-8, -8, 8, 8))
        self.assertTrue(s.paints)
        self.assertLessEqual(len(s.paints), 12, "10 Hz or less")
        for r in s.paints:
            self.assertTrue(allowed.contains(r), r)
        s.record_paints = False
        s.motion = s.anim.motion = "off"
        self.rig.reset()
        self.rig.settle()
        self.assertFalse(s.run_timer.isActive())

    def test_9_reduced_motion_starts_nothing_longer_than_150_ms_and_leaves_no_timer_running(self):
        from PySide6.QtTest import QTest
        s = self.s
        for motion in ("reduced", "off"):
            s.motion = s.anim.motion = motion
            s.anim.longest = 0
            for slug in ("gigawatt", "grid", "spikes"):
                s.select(slug)
                QTest.qWait(60)
            s.open_drawer()
            QTest.qWait(60)
            s.close_drawer()
            s.set_startup_time(None)
            s.begin_startup()
            self.rig.put("grid", "installing")
            self.rig.reset()
            self.rig.settle()
            QTest.qWait(300)
            self.assertLessEqual(s.anim.longest, 150 if motion == "reduced" else 0, motion)
            self.assertTrue(s.anim.idle, motion)
            self.assertFalse(s.anim.timer.isActive(), motion)
            self.assertFalse(s.run_timer.isActive())
            self.assertIsNone(s.start_ms)
        s.motion = s.anim.motion = "off"

    def test_10_the_whole_window_works_from_the_keyboard(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        rig, s = self.rig, self.s
        rig.put("grid", "update")
        rig.select("gigawatt")
        rig.w.activateWindow()
        s.setFocus(Qt.FocusReason.TabFocusReason)
        calls = []
        c = rig.c
        c.install = lambda slug: calls.append(("install", slug))
        c.start = lambda slug: calls.append(("start", slug))
        c.forget = lambda slug: calls.append(("forget", slug))
        key = lambda k, w=None: QTest.keyClick(w or s, k)
        focus = lambda: APP.focusWidget()
        self.assertIs(focus(), s)
        key(Qt.Key.Key_Right)  # in the rail: the next game
        self.assertEqual(s.slug, "spikes")
        key(Qt.Key.Key_End)
        self.assertEqual(s.slug, "lenscraft")
        key(Qt.Key.Key_Home)
        self.assertEqual(s.slug, "gigawatt")
        key(Qt.Key.Key_PageDown)
        self.assertEqual(s.slug, "spikes")
        key(Qt.Key.Key_PageUp)
        key(Qt.Key.Key_Return)  # on a tile: its primary action
        self.assertEqual(calls[-1], ("install", "gigawatt"))
        key(Qt.Key.Key_Right)
        key(Qt.Key.Key_Left)
        key(Qt.Key.Key_Up)  # to the actions row: the primary
        self.assertIs(focus(), s.buttons["primary"])
        key(Qt.Key.Key_Space, focus())
        self.assertEqual(calls[-1], ("install", "gigawatt"))
        key(Qt.Key.Key_Up, focus())  # the top bar
        self.assertIs(focus(), s.buttons["add"])
        key(Qt.Key.Key_Right, focus())
        self.assertIs(focus(), s.buttons["check"])
        key(Qt.Key.Key_Down, focus())
        self.assertIs(focus(), s.buttons["primary"])
        key(Qt.Key.Key_Down, focus())  # back to the rail
        self.assertIs(focus(), s)
        for _ in range(3):  # Tab walks every control and never loses focus
            seen = set()
            for _ in range(12):
                key(Qt.Key.Key_Tab, focus())
                self.assertIsNotNone(focus())
                seen.add(focus())
            reachable = {b for b in s.buttons.values() if b.isVisible() and b.isEnabled()} | {s}
            self.assertEqual(seen, reachable)
            break
        rig.select("grid")  # an update is offered: Play, Update, Open folder, More, all by keys
        s.buttons["update"].setFocus(Qt.FocusReason.TabFocusReason)
        key(Qt.Key.Key_Return, focus())
        self.assertEqual(calls[-1], ("install", "grid"))
        s.buttons["primary"].setFocus(Qt.FocusReason.TabFocusReason)
        key(Qt.Key.Key_Return, focus())
        self.assertEqual(calls[-1], ("start", "grid"))
        # the More menu opens on its first item, from the keyboard, and picks without a pointer
        rig.reset()
        rig.put("equilibrium", "missing")
        rig.select("equilibrium")
        s.setFocus(Qt.FocusReason.TabFocusReason)
        key(Qt.Key.Key_Menu)
        self.assertIsNotNone(s.menu)
        self.assertEqual(s.menu.activeAction().text(), "Forget this game (files stay)")
        s.menu.actions()[0].trigger()
        self.assertEqual(calls[-1], ("forget", "equilibrium"))
        s.menu.close()
        rig.w.activateWindow()  # the offscreen platform does not hand activation back after a popup
        APP.processEvents()
        # the drawer: Esc closes it and focus comes back
        s.setFocus(Qt.FocusReason.TabFocusReason)
        s.buttons["add"].setFocus(Qt.FocusReason.TabFocusReason)
        key(Qt.Key.Key_Return, focus())
        self.assertTrue(s.drawer.isVisible())
        self.assertIsNotNone(focus())
        for _ in range(7):
            key(Qt.Key.Key_Tab, focus())
            self.assertIsNotNone(focus())
            self.assertTrue(s.drawer.isAncestorOf(focus()), focus())
        key(Qt.Key.Key_Escape, focus())
        QTest.qWait(50)
        self.assertFalse(s.drawer.isVisible())
        self.assertIsNotNone(focus())

    def test_11_nothing_shown_is_an_exception_a_traceback_or_a_note_in_a_packed_build(self):
        import re
        from blackmetal.ui.layout import compute_layout
        from blackmetal.ui.theme import metrics
        m = metrics(1280, 800)
        for slug, state in self.every_state():
            for rec in compute_layout(m, self.s.content(m)).recs:
                self.assertNotRegex(rec.text, r"Error|Exception|Traceback|HTTP|Errno|\bNone\b|0x[0-9a-f]+", (slug, rec.text))
            self.assertFalse([r for r in compute_layout(m, self.s.content(m)).recs if r.kind == "note"])
        self.rig.reset()
        self.rig.c.notice = "HTTP 404, https://example.invalid/games.json"
        self.rig.select("grid")
        recs = compute_layout(m, self.s.content(m)).recs
        self.assertTrue([r for r in recs if r.kind == "notice"])
        for rec in recs:
            self.assertNotRegex(rec.text, r"HTTP|404|https?://", rec.text)
        # in a source checkout the note is one dim line
        self.s.source_checkout = True
        self.rig.reset()
        self.rig.select("grid")
        notes = [r for r in compute_layout(m, self.s.content(m)).recs if r.kind == "note"]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].color, "ash")
        self.s.source_checkout = False

    # -- what the window does ---------------------------------------------------------------------------
    def test_the_first_hero_is_the_games_own_art_by_the_kind_of_art_it_has(self):
        modes = {slug: self.s.art_of[slug][0] for slug in self.slugs}
        self.assertEqual(modes, {"gigawatt": "bleed", "grid": "bleed", "circuits": "bleed", "spikes": "bleed",
                                 "loadpath": "bleed", "equilibrium": "bleed", "lenscraft": "plate"})
        self.rig.select("grid")
        sc = self.s.request_scene(self.s.selected())
        self.assertEqual(sc.mode, "bleed")
        self.rig.select("lenscraft")
        sc = self.s.request_scene(self.s.selected())
        self.assertEqual(sc.mode, "plate")  # no picture: the generated plate
        # a game with nothing to show is the generated plate, and the plate is the same each time
        from blackmetal.ui import scene
        from blackmetal.ui.theme import metrics
        m = metrics(1280, 800)
        a = scene.plate_layer("none", "NONE", "#5cb85c", m)
        b = scene.plate_layer("none", "NONE", "#5cb85c", m)
        c_ = scene.plate_layer("other", "NONE", "#5cb85c", m)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c_)
        self.assertEqual(scene.seed_of("grid"), scene.seed_of("grid"))

    def test_the_plate_title_is_only_for_a_game_with_no_picture(self):
        from blackmetal.ui import scene
        from blackmetal.ui.theme import metrics
        m = metrics(1280, 800)
        bare = scene.plate_layer("none", "NONE", "#5cb85c", m, ghost=True)
        quiet = scene.plate_layer("none", "NONE", "#5cb85c", m, ghost=False)
        self.assertNotEqual(bare, quiet)
        art = self.s.art
        by = {i.slug: i for i in self.s.items}
        self.assertTrue(art.plate_scene("x", "X", "#5cb85c", m, 1.0, ghost=True) is not
                        art.plate_scene("x", "X", "#5cb85c", m, 1.0, ghost=False))
        # a printed cover (SPIKE) stands on the quiet plate, a game with no art at all gets the ghost
        self.rig.select("spikes")
        quiet_key = ("plate", "spikes", "SPIKE", by["spikes"].accent(), m.w, m.h, 1.0, False)
        self.assertIn(quiet_key, art.scenes)

    def test_the_scrim_follows_how_bright_the_picture_is(self):
        from blackmetal.ui import scene
        self.assertAlmostEqual(scene.scrim_strength(0.0), 0.60)
        self.assertAlmostEqual(scene.scrim_strength(0.06), 0.60)
        self.assertGreater(scene.scrim_strength(0.5), 0.85)
        self.assertAlmostEqual(scene.scrim_strength(1.0), 0.92)

    # -- the rail's brightness (round 2, item 1) -----------------------------------------------
    def tile_window(self, i):
        """The left 60 % of tile i without its frame, as an integer rectangle (the glyph disc is right)."""
        from PySide6.QtCore import QRect
        r = self.s.tile_rect(i)
        return QRect(round(r.x()) + 4, round(r.y()) + 4, round(r.width() * 0.6), round(r.height()) - 8)

    def mean_lum(self, img):
        from blackmetal.ui.theme import luminance
        small = img.scaled(24, 14)
        return sum(luminance(small.pixelColor(x, y)) for x in range(24) for y in range(14)) / (24 * 14)

    def test_the_selected_tile_is_painted_at_full_brightness_whatever_came_before_it(self):
        s = self.s
        for slug in self.slugs:
            self.rig.select(slug)
            i = s.index()
            frame = s.grab().toImage()
            thumb = self.thumb_of(s.selected())
            win = self.tile_window(i)
            r = s.tile_rect(i)
            from PySide6.QtCore import QRect
            same = thumb.copy(QRect(win.x() - round(r.x()), win.y() - round(r.y()), win.width(), win.height()))
            shown, raw = self.mean_lum(frame.copy(win)), self.mean_lum(same)
            self.assertAlmostEqual(shown, raw, delta=0.02 + 0.03 * raw, msg=(slug, shown, raw))

    def test_an_unselected_tile_is_darkened_by_the_dim_and_no_more(self):
        s = self.s
        self.rig.select("grid")
        frame = s.grab().toImage()
        for i, item in enumerate(s.items):
            if item.slug == "grid":
                continue
            r = s.tile_rect(i)
            if r.left() < s.m.margin or r.right() > s.m.w - s.m.margin:
                continue  # scrolled out of sight
            from PySide6.QtCore import QRect
            win = self.tile_window(i)
            thumb = self.thumb_of(item)
            same = thumb.copy(QRect(win.x() - round(r.x()), win.y() - round(r.y()), win.width(), win.height()))
            shown, raw = self.mean_lum(frame.copy(win)), self.mean_lum(same)
            # black at DIM over the picture: linear light falls by about the same share
            from blackmetal.ui import scene
            dim = model.tile_dark(model.DIM, scene.mean_luminance(thumb))  # a light picture is pushed back harder
            expected = raw * (1 - dim) ** 2.2
            self.assertAlmostEqual(shown, expected, delta=0.01 + 0.1 * raw, msg=(item.slug, shown, raw))

    def test_a_tile_crops_around_its_thumb_point_or_shows_the_whole_picture(self):
        from PySide6.QtGui import QColor, QImage, QPainter
        from blackmetal.ui import scene
        src = QImage(400, 100, QImage.Format.Format_ARGB32_Premultiplied)
        p = QPainter(src)
        p.fillRect(0, 0, 200, 100, QColor("#d03030"))
        p.fillRect(200, 0, 200, 100, QColor("#3030d0"))
        p.end()
        left = scene._crop(src, 160, 90, 1.0, (0.0, 0.5))
        right = scene._crop(src, 160, 90, 1.0, (1.0, 0.5))
        self.assertEqual(left.pixelColor(150, 45).name(), "#d03030")
        self.assertEqual(right.pixelColor(10, 45).name(), "#3030d0")
        centre = scene._crop(src, 160, 90, 1.0, (0.5, 0.5))
        self.assertEqual((centre.pixelColor(10, 45).name(), centre.pixelColor(150, 45).name()), ("#d03030", "#3030d0"))
        whole = scene._crop(src, 160, 90, 1.0, "whole")
        self.assertEqual((whole.pixelColor(5, 45).name(), whole.pixelColor(155, 45).name()), ("#d03030", "#3030d0"))
        self.assertEqual(whole.pixelColor(80, 2).name(), "#000000")  # the bars above and below it

    def test_the_item_gives_its_thumb_point_the_catalogue_thumb_then_the_hero_focus_then_the_middle(self):
        by = {i.slug: i for i in self.s.items}
        self.assertEqual(by["lenscraft"].thumb(), (0.5, 0.5))
        for slug in ("equilibrium", "grid", "spikes"):  # a hero is the tile's picture too, kept at its focus
            self.assertEqual(by[slug].thumb(), by[slug].focus(), slug)

    def thumb_of(self, item):
        """The tile's picture as the stage draws it: the cover or hero crop, or the generated plate."""
        s = self.s
        path = s.art_of[item.slug][1]
        pix = s.art.thumb(path, *s.m.tile, s.dpr, item.thumb()) if path else None
        return (pix or s.art.plate_thumb(item.slug, item.title(), item.accent(), *s.m.tile, s.dpr)).toImage()

    def test_no_thumbnail_is_a_black_box(self):
        from blackmetal.ui import scene
        s = self.s
        for item in s.items:
            raw = self.thumb_of(item)
            self.assertGreaterEqual(self.mean_lum(raw), scene.THUMB_FLOOR - 0.005, item.slug)

    def test_lifting_a_dark_picture_stops_at_the_floor_and_leaves_a_bright_one_alone(self):
        from PySide6.QtGui import QColor, QImage
        from blackmetal.ui import scene
        dark = QImage(40, 22, QImage.Format.Format_ARGB32_Premultiplied)
        dark.fill(QColor("#101010"))
        bright = QImage(40, 22, QImage.Format.Format_ARGB32_Premultiplied)
        bright.fill(QColor("#e0e0e0"))
        self.assertGreaterEqual(scene.mean_luminance(scene.lift_dark(dark)), scene.THUMB_FLOOR)
        self.assertEqual(scene.lift_dark(bright), bright)
        black = QImage(40, 22, QImage.Format.Format_ARGB32_Premultiplied)
        black.fill(QColor("#000000"))
        scene.lift_dark(black)  # pure black has nothing to lift: it must not loop for ever

    def test_the_selected_tile_is_always_fully_in_view_with_context(self):
        from blackmetal.ui.layout import rail_scroll
        from blackmetal.ui.theme import metrics
        m = metrics(1280, 800)
        pitch = m.tile[0] + m.gap
        for n in (8, 12):
            for sel in range(n - 1):
                x = rail_scroll(m, n, sel, 0)
                for i in {max(0, sel - 1), sel, min(n - 1, sel + 1)}:
                    left = m.margin + i * pitch - x
                    self.assertGreaterEqual(left, m.margin - 1, (n, sel, i))
                    self.assertLessEqual(left + m.tile[0], m.w - m.margin + 1, (n, sel, i))
        self.assertEqual(rail_scroll(metrics(1920, 1080), 8, 3, 0), 0)  # all of them fit

    def test_the_rail_does_not_scroll_at_1920_when_all_seven_games_fit(self):
        from blackmetal.ui.layout import rail_scroll
        from blackmetal.ui.theme import metrics
        m = metrics(1920, 1080)
        for sel in range(7):
            self.assertEqual(rail_scroll(m, 8, sel, 0), 0, sel)
            self.assertEqual(rail_scroll(m, 8, sel, 400.0), 0, sel)  # not even from a scrolled rail
        self.assertGreater(rail_scroll(metrics(1280, 800), 8, 6, 0), 0)  # narrower windows still do

    def test_a_rail_title_is_never_clipped_at_rest_or_while_scrolling(self):
        from blackmetal.ui.layout import rail_band, rail_title_alpha
        from blackmetal.ui.theme import metrics
        for size in SIZES:
            m = metrics(*size)
            lo, hi = rail_band(m)
            self.assertAlmostEqual(lo, 0.6 * m.margin)
            self.assertAlmostEqual(hi, m.w - 0.6 * m.margin)
            from PySide6.QtCore import QRectF
            tw = m.tile[0]
            self.assertEqual(rail_title_alpha(m, QRectF(m.margin, 0, tw, 20)), 1.0)
            self.assertEqual(rail_title_alpha(m, QRectF(m.w - m.margin - tw, 0, tw, 20)), 1.0)
            self.assertEqual(rail_title_alpha(m, QRectF(-tw + 30, 0, tw, 20)), 0.0)  # a sliver of its tile on screen
            self.assertEqual(rail_title_alpha(m, QRectF(m.w - 40, 0, tw, 20)), 0.0)
            self.assertEqual(rail_title_alpha(m, QRectF(lo - 1, 0, tw, 20)), 0.0)
            mid = rail_title_alpha(m, QRectF(lo + 6, 0, tw, 20))
            self.assertTrue(0.0 < mid < 1.0, mid)
        for slug, state in self.every_state():
            for size in SIZES:
                m, L = self.layout_at(size)
                lo, hi = rail_band(m)
                for rec in L.recs:
                    if rec.kind == "rail":
                        self.assertGreaterEqual(rec.rect.left(), lo - 0.01, (slug, size, rec.text))
                        self.assertLessEqual(rec.rect.right(), hi + 0.01, (slug, size, rec.text))

    def test_a_click_selects_a_double_click_acts_and_the_wheel_steps(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        rig, s = self.rig, self.s
        calls = []
        rig.c.install = lambda slug: calls.append(slug)
        rig.select("gigawatt")
        target = s.tile_rect(2).center().toPoint()
        QTest.mouseClick(s, Qt.MouseButton.LeftButton, pos=target)
        self.assertEqual(s.slug, s.items[2].slug)
        QTest.mouseDClick(s, Qt.MouseButton.LeftButton, pos=s.tile_rect(s.index()).center().toPoint())
        self.assertEqual(calls, [s.items[2].slug])
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QWheelEvent
        def wheel(dy):
            pos = QPointF(s.tile_rect(s.index()).center())
            s.wheelEvent(QWheelEvent(pos, s.mapToGlobal(pos), QPoint(0, 0), QPoint(0, dy), Qt.MouseButton.NoButton,
                                     Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
        before = s.index()
        wheel(-120)
        self.assertEqual(s.index(), before + 1)
        wheel(120)
        self.assertEqual(s.index(), before)

    def test_the_selection_changes_the_ink_and_the_liner(self):
        from blackmetal.ui.theme import accent_ink
        self.rig.select("grid")
        self.assertEqual(self.s.ink.name(), accent_ink("#f2b705").name())
        self.assertEqual(self.s.content().title, "GRID")
        self.rig.select("spikes")
        self.assertEqual(self.s.ink.name(), "#3e93bd")
        self.assertEqual(self.s.content().kicker, "Neuroscience")

    def test_a_picture_arriving_mid_change_does_not_swap_the_liner_early(self):
        s = self.s
        s.motion = s.anim.motion = "full"
        self.rig.install("gigawatt")
        self.rig.install("grid")
        self.rig.select("gigawatt")
        s.last_change = -1e9
        t = [s.anim.clock()]
        s.anim.clock = lambda: t[0]
        try:
            s.select("grid")
            self.assertEqual(s.content_.title, "GIGAWATT")  # the old liner fades out first
            s.on_art()  # a picture finishing in the background, 20 ms in
            t[0] += 0.02
            s.anim.tick(t[0])
            s.on_art()
            self.assertEqual(s.content_.title, "GIGAWATT")
            t[0] += 0.2
            s.anim.tick(t[0])
            self.assertEqual(s.content_.title, "GRID")  # swapped when the fade-out ended, not before
        finally:
            s.anim.clock = __import__("time").monotonic
            s.motion = s.anim.motion = "off"
            s.anim.items.clear()
            s.anim.loops.clear()
            s.liner_mix, s.liner_rise, s.blend, s.prev = 1.0, 0.0, 1.0, None
            self.rig.settle()

    def test_the_buttons_fade_and_rise_with_the_liner_and_end_fully_visible(self):
        s = self.s
        s.motion = s.anim.motion = "full"
        self.rig.install("gigawatt")
        self.rig.install("grid")
        self.rig.select("gigawatt")
        s.last_change = -1e9
        t = [s.anim.clock() + 5]
        s.anim.clock = lambda: t[0]
        b = s.buttons["primary"]
        try:
            for _ in range(40):  # let anything left from the set-up run out
                t[0] += 0.016
                s.anim.tick(t[0])
            self.assertEqual(b.alpha, 1.0)
            s.select("grid")
            seen = []
            for ms in range(0, 400, 16):
                t[0] += 0.016
                s.anim.tick(t[0])
                seen.append((ms, b.alpha, s.liner_mix))
            self.assertLess(min(a for _, a, _ in seen), 0.2, seen)  # it went out with the old liner
            self.assertTrue(all(abs(a - m) < 1e-6 or a <= 1.0 for _, a, m in seen))
            mid = [a for ms, a, _ in seen if 100 <= ms <= 200]
            self.assertTrue(any(0.0 < a < 1.0 for a in mid), seen)  # and came back in step with the new one
            self.assertEqual(b.alpha, 1.0)  # at rest it is fully there
            self.assertTrue(b.isVisible())
        finally:
            s.anim.clock = __import__("time").monotonic
            s.motion = s.anim.motion = "off"
            s.anim.items.clear()
            s.anim.loops.clear()
            s.liner_mix, s.liner_rise, s.blend, s.prev = 1.0, 0.0, 1.0, None
            self.rig.settle()

    def test_the_buttons_beside_the_primary_move_with_it_while_it_narrows(self):
        s, rig = self.s, self.rig
        s.motion = s.anim.motion = "full"
        rig.put("spikes", "installing")
        rig.select("spikes")
        t = [s.anim.clock() + 5]
        s.anim.clock = lambda: t[0]
        try:
            for _ in range(40):
                t[0] += 0.016
                s.anim.tick(t[0])
            rig.c.busy.clear()
            rig.install("spikes")
            rig.c.changed.emit()
            gaps = []
            for _ in range(30):
                t[0] += 0.016
                s.anim.tick(t[0])
                p, f = s.buttons["primary"], s.buttons["folder"]
                if f.isVisible():
                    gaps.append(f.x() - (p.x() + p.width()))
            self.assertTrue(gaps and min(gaps) >= 0, gaps)  # never over its neighbour
            self.assertGreater(max(gaps) - min(gaps) + 1, 0)
            final = s.lay.controls["folder"].x() - (s.lay.controls["primary"].right() + 1)
            self.assertEqual(gaps[-1], final)  # and at rest exactly where the layout puts it
        finally:
            s.anim.clock = __import__("time").monotonic
            s.motion = s.anim.motion = "off"
            s.anim.items.clear()
            s.anim.loops.clear()
            s.liner_mix, s.liner_rise, s.blend, s.prev = 1.0, 0.0, 1.0, None
            rig.settle()

    def test_a_crossfade_retargets_instead_of_stacking(self):
        s = self.s
        s.motion = s.anim.motion = "full"
        t = [50.0]
        s.anim.clock = lambda: t[0]
        s.select("grid")
        t[0] += 0.1
        s.anim.tick(t[0])
        s.select("spikes")  # inside 200 ms: no fade of the text, the picture retargets
        self.assertEqual((s.liner_mix, s.liner_rise), (1.0, 0.0))
        t[0] += 0.5
        s.anim.tick(t[0])
        self.assertEqual(s.blend, 1.0)
        self.assertIsNone(s.prev)
        import time
        s.anim.clock = time.monotonic
        s.motion = s.anim.motion = "off"

    def test_install_progress_follows_the_fraction_and_the_buttons_follow_the_state(self):
        rig, s = self.rig, self.s
        rig.put("gigawatt", "installing")
        rig.select("gigawatt")
        b = s.buttons["primary"]
        self.assertEqual((b.kind, b.text(), b.fraction), ("track", "Downloading 42%", 0.42))
        self.assertEqual([k for k in ("update", "log", "folder", "more") if s.buttons[k].isVisible()], [])
        rig.c.busy["gigawatt"] = [1.0, "Installing"]
        rig.settle()
        self.assertEqual((b.text(), b.fraction), ("Unpacking", None))
        rig.reset()
        rig.put("gigawatt", "update")
        rig.settle()
        self.assertEqual((b.kind, b.text(), s.buttons["update"].isVisible(), s.buttons["update"].kind), ("fill", "Play", True, "outline"))
        rig.reset()
        rig.put("gigawatt", "running")
        rig.settle()
        self.assertEqual((b.text(), b.kind), ("Stop", "outline"))

    def test_the_narrow_window_moves_log_and_open_folder_into_more(self):
        from blackmetal.ui.layout import buttons_for, more_items
        from blackmetal.ui.model import view_for
        self.rig.put("grid", "installed")
        item = self.rig.c.item("grid")
        view = view_for(item, TARGET, log_exists=True)
        self.assertEqual([k for k, _, _ in buttons_for(view, False)], ["primary", "log", "folder", "more"])
        self.assertEqual([k for k, _, _ in buttons_for(view, True)], ["primary", "more"])
        self.assertEqual([k for k, _ in more_items(view, True)], ["log", "folder", "uninstall"])
        running = view_for(item, TARGET, running=True, log_exists=True)
        self.assertEqual([k for k, _, _ in buttons_for(running, True)], ["primary", "more"])

    def test_the_catalogue_notice_is_calm_and_keeps_its_reason_in_the_tooltip(self):
        rig, s = self.rig, self.s
        rig.c.notice = "HTTP 404, https://example.invalid/games.json"
        rig.settle()
        L = s.lay
        notice = next(r for r in L.recs if r.kind == "notice")
        self.assertEqual(notice.text, "Catalogue not reached. Showing the games on this computer.")
        self.assertEqual(notice.color, "ash")
        self.assertTrue(s.buttons["try"].isVisible())
        self.assertEqual(s.buttons["try"].text(), "Try again")
        for rec in L.recs:
            self.assertNotEqual(rec.color, "fault")
        rig.c.notice = None
        rig.settle()
        self.assertFalse(s.buttons["try"].isVisible())

    def test_a_failure_is_a_bone_sentence_with_a_red_glyph_and_rule_only(self):
        self.rig.put("equilibrium", "error")
        self.rig.select("equilibrium")
        status = next(r for r in self.s.lay.recs if r.kind == "status")
        self.assertEqual(status.color, "bone")
        self.assertEqual(self.s.views["equilibrium"].glyph, "triangle")
        self.s.fault_t = 1.0
        img = self.s.grab().toImage()
        rule = self.s.lay.rects["status"]
        from blackmetal.ui import theme
        from PySide6.QtGui import QColor
        red = QColor(theme.FAULT)
        y = round(rule.top() - self.s.m.px(6))
        near = lambda c: abs(c.red() - red.red()) + abs(c.green() - red.green()) + abs(c.blue() - red.blue()) < 90
        self.assertTrue(any(near(img.pixelColor(x, y + dy)) for x in (60, 200) for dy in (0, 1)), "the 2 px rule")
        text = rule.toAlignedRect()
        reds = sum(near(img.pixelColor(x, y2)) for x in range(text.left(), text.left() + 360)
                   for y2 in range(text.top(), text.bottom()))
        self.assertEqual(reds, 0, "no red in the sentence")

    def test_while_installing_there_is_no_status_line_and_no_gap_for_one(self):
        self.rig.put("spikes", "installing")
        self.rig.select("spikes")
        L = self.s.lay
        self.assertFalse([r for r in L.recs if r.kind == "status"])
        self.rig.reset()
        self.rig.put("spikes", "installed")
        self.rig.select("spikes")
        gap = lambda L: L.rects["tile_top"] and (L.controls["primary"].top() - [r for r in L.recs if r.kind == "teaches"][0].rect.bottom())
        busy_gap = None
        self.rig.reset()
        self.rig.put("spikes", "installing")
        self.rig.select("spikes")
        busy_gap = gap(self.s.lay)
        self.rig.reset()
        self.rig.put("spikes", "installed")
        self.rig.select("spikes")
        self.assertLess(busy_gap, gap(self.s.lay) - 20)

    def test_the_check_for_updates_button_says_so_while_it_works(self):
        rig, s = self.rig, self.s
        started = []
        rig.c.refresh = lambda: (setattr(rig.c, "checking", True), started.append(1))
        s.buttons["check"].click()
        self.assertEqual(started, [1])
        self.assertTrue(s.buttons["check"].text().startswith("Checking"))
        s.buttons["check"].click()  # a second click while it works does nothing
        self.assertEqual(started, [1])
        rig.c.checking = False
        s.on_checked(True, "")
        self.assertEqual(s.content().notice, "Up to date")
        self.assertEqual(s.buttons["check"].text(), "Check for updates")
        s.clear_flash()
        self.assertEqual(s.content().notice, "")

    def test_the_empty_library_shows_the_wordmark_and_two_ways_forward(self):
        rig, s = self.rig, self.s
        rig.c.catalogue = []
        rig.settle()
        self.assertTrue(s.content_.empty)
        self.assertEqual([r.text for r in s.lay.recs if r.kind in ("heading", "body")][0], "No games yet.")
        self.assertTrue(s.buttons["check"].isVisible() and s.buttons["add"].isVisible())
        self.assertEqual(s.buttons["check"].kind, "bone")
        self.assertFalse(s.buttons["primary"].isVisible())
        img = s.grab().toImage()
        self.assertGreater(img.width(), 0)

    def test_the_drawer_keeps_its_display_heading_and_is_opaque_black(self):
        from PySide6.QtGui import QFontDatabase
        rig, s = self.rig, self.s
        rig.reset()
        rig.select("spikes")
        s.open_drawer()
        s.set_drawer(1.0)
        rig.settle()
        d = s.drawer
        d.heading.ensurePolished()
        self.assertEqual(d.heading.font().family(), "Cormorant Garamond")
        self.assertEqual(d.heading.font().weight(), 500)
        self.assertEqual(d.heading.font().pixelSize(), s.m.tx(36))
        img = s.grab().toImage()
        # empty places of the panel, over the print, the top-bar labels and the rail: pure black
        for rel in ((14, 120), (d.width() // 2, 200), (14, 330), (d.width() - 14, 20), (d.width() // 2, s.height() - 20),
                    (d.width() - 14, s.height() - 90)):
            c = img.pixelColor(d.x() + rel[0], rel[1])
            self.assertEqual(c.name(), "#000000", (rel, c.name()))
        s.set_drawer(0.0)
        s.drawer_closed()

    def test_add_game_in_the_drawer_fills_in_the_name_and_the_command_from_the_folder(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        write(folder / "run.sh", "#!/bin/sh\n")
        s = self.s
        s.open_drawer()
        d = s.drawer
        self.assertFalse(d.add.isEnabled(), "nothing to add yet")
        d.reset(str(folder))
        self.assertEqual(d.values()[:2], (str(folder), folder.name))
        self.assertEqual(d.values()[2], ["run.sh"])
        self.assertTrue(d.add.isEnabled())
        d.command.setText('bin/game --save "my save"')
        self.assertEqual(d.values()[2], ["bin/game", "--save", "my save"])
        d.command.setText("run.sh")
        d.add.click()
        self.assertIn(folder.name, [i.title() for i in s.items])
        record = next(r for r in self.rig.c.library.records.values() if r.dir == str(folder.resolve()))
        self.assertEqual(record.kind, "manual")
        s.set_drawer(0.0)
        s.drawer_closed()

    def test_more_offers_uninstall_for_a_download_and_forget_for_a_folder(self):
        rig, s = self.rig, self.s
        calls = []
        rig.c.uninstall = lambda slug: calls.append(("uninstall", slug))
        rig.c.forget = lambda slug: calls.append(("forget", slug))
        rig.put("grid", "installed")
        rig.select("grid")
        s.confirm = lambda text: False
        s.more_chosen("uninstall")
        self.assertEqual(calls, [], "asked first")
        s.confirm = lambda text: True
        s.more_chosen("uninstall")
        self.assertEqual(calls, [("uninstall", "grid")])
        s.open_more()
        self.assertEqual([a.text() for a in s.menu.actions()], ["Uninstall", "Launch options...  (F2)", "Assistant...  (F3)"])
        s.menu.close()
        rig.reset()
        rig.put("grid", "missing")
        s.open_more()
        self.assertEqual([a.text() for a in s.menu.actions()], ["Forget this game (files stay)", "Launch options...  (F2)", "Assistant...  (F3)"])
        s.menu.close()

    def test_locate_folder_points_a_game_at_its_new_folder(self):
        rig, s = self.rig, self.s
        rig.put("grid", "missing")
        rig.select("grid")
        self.assertEqual(s.buttons["primary"].text(), "Locate folder")
        found = self.dir / "found"
        write(found / "run.sh", "x")
        import blackmetal.ui.stage as stage_module
        original = stage_module.QFileDialog.getExistingDirectory
        stage_module.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(found))
        self.addCleanup(setattr, stage_module.QFileDialog, "getExistingDirectory", original)
        s.buttons["primary"].click()
        rig.settle()
        self.assertEqual(rig.c.library.records["grid"].dir, str(found.resolve()))
        self.assertEqual(s.buttons["primary"].text(), "Play")

    def test_play_stop_and_install_reach_the_controller(self):
        rig, s = self.rig, self.s
        calls = []
        rig.c.install = lambda slug: calls.append(("install", slug))
        rig.c.start = lambda slug: calls.append(("start", slug))
        rig.c.stop = lambda slug: calls.append(("stop", slug))
        rig.select("gigawatt")
        s.buttons["primary"].click()
        rig.put("gigawatt", "installed")
        s.buttons["primary"].click()
        rig.reset()
        rig.put("gigawatt", "running")
        s.buttons["primary"].click()
        self.assertEqual(calls, [("install", "gigawatt"), ("start", "gigawatt"), ("stop", "gigawatt")])
        rig.reset()
        rig.put("gigawatt", "installing")
        n = len(calls)
        s.buttons["primary"].click()
        self.assertEqual(len(calls), n, "a click while it downloads does nothing")

    def test_start_up_runs_1150_ms_and_any_key_ends_it(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from blackmetal.ui.stage import startup_phase
        a, b, c = startup_phase(0), startup_phase(900), startup_phase(1150)
        self.assertEqual((a["reveal"], a["move"], a["hero"], a["rail"]), (0.0, 0.0, 0.0, 0.0))
        self.assertEqual(startup_phase(520)["reveal"], 1.0)
        self.assertEqual(startup_phase(700)["move"], 0.0)
        self.assertTrue(0 < b["move"] < 1 and 0 < b["hero"] < 1)
        self.assertEqual((c["move"], c["hero"], c["rail"], c["liner"]), (1.0, 1.0, 1.0, [1.0] * 5))
        self.assertLess(startup_phase(1000)["liner"][4], startup_phase(1000)["liner"][0])  # the bottom line comes last
        s = self.s
        s.motion = s.anim.motion = "full"
        s.pending_startup = True
        s.begin_startup()
        self.assertIsNotNone(s.start_ms)
        QTest.keyClick(s, Qt.Key.Key_Escape)
        self.assertIsNone(s.start_ms)
        self.assertEqual(s.line_alpha, [1.0] * 5)
        s.motion = s.anim.motion = "off"

    def test_the_pointer_moves_the_picture_a_little_and_the_timer_stops(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent, Qt
        s = self.s
        s.motion = s.anim.motion = "full"
        pos = QPointF(10, 10)
        s.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, pos, s.mapToGlobal(pos), Qt.MouseButton.NoButton,
                                     Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        self.assertAlmostEqual(s.parallax_target[0], 12 * (1 - 2 * 10 / 1280) , delta=0.2)
        self.assertLessEqual(abs(s.parallax_target[0]), 12)
        self.assertLessEqual(abs(s.parallax_target[1]), 8)
        for _ in range(200):
            s.anim.tick()
        self.assertTrue(s.anim.idle)
        self.assertEqual(s.parallax, s.parallax_target)
        s.parallax_target = [0.0, 0.0]
        s.parallax = [0.0, 0.0]
        s.motion = s.anim.motion = "off"
        self.assertFalse(s.parallax_on())

    def test_a_huge_window_turns_the_parallax_off(self):
        s = self.s
        s.motion = "full"
        self.assertTrue(s.parallax_on())
        s.resize(3840, 2160)
        self.assertFalse(s.parallax_on())
        s.resize(1280, 800)
        s.low_rate = True
        self.assertFalse(s.parallax_on())
        s.low_rate = False
        s.motion = "off"


def QWidget_():
    from PySide6.QtWidgets import QWidget
    return QWidget


def _near_segment(c, a, b):
    """How far, in RGB, the colour `c` is from the straight line between colours a and b."""
    p = (c.red(), c.green(), c.blue())
    u, v = (a.red(), a.green(), a.blue()), (b.red(), b.green(), b.blue())
    d = [v[i] - u[i] for i in range(3)]
    n = sum(x * x for x in d) or 1
    t = max(0.0, min(1.0, sum((p[i] - u[i]) * d[i] for i in range(3)) / n))
    return sum((p[i] - (u[i] + t * d[i])) ** 2 for i in range(3)) ** 0.5


class NameTest(unittest.TestCase):
    def test_the_launcher_is_named_blackmetal(self):
        self.assertEqual(NAME, "BLACKMETAL")
        here = Path(catalog.PACK)
        for name in ("launcher.py", "README.md", "Makefile", "blackmetal-launcher", "games.json"):
            text = (here / name).read_text()
            self.assertNotIn("COBANANA", text, name)
            self.assertNotIn("cobanana-launcher", text, name)

    def test_there_is_no_worktree_shelf_any_more(self):
        text = Path(catalog.PACK / "games.json").read_text()
        self.assertNotIn("variant", text)
        self.assertNotIn("worktree", text.lower())


class GradeTest(Scratch):
    """Round 3 of the look: bright pictures graded darker, no overhang at 4K, the bright rail tile pushed back."""

    def picture(self, grey, w=3840, h=2160):
        from PySide6.QtGui import QColor, QImage
        img = QImage(w, h, QImage.Format.Format_RGB32)
        img.fill(QColor(grey, grey, grey))
        return img

    def test_a_bright_picture_is_graded_darker_before_the_scrim(self):
        from blackmetal.ui import scene
        from blackmetal.ui.theme import metrics
        self.assertEqual(scene.hero_black(0.2), 0.12)
        self.assertEqual(scene.hero_black(0.61), 0.40)
        m = metrics(1280, 800)
        art = scene.Art(sync=True)
        path = self.dir / "paper.png"
        self.picture(235, 1920, 1080).save(str(path))
        sc = art.scene("p", "P", "#2f6f8f", "bleed", str(path), (0.5, 0.5), m)
        dark = scene.Art(sync=True)
        path2 = self.dir / "slate.png"
        self.picture(90, 1920, 1080).save(str(path2))
        sd = dark.scene("d", "D", "#2f6f8f", "bleed", str(path2), (0.5, 0.5), m)
        px = scene.pad_of(m)
        grey = lambda sc_: sc_.a.toImage().pixelColor(px[0] + 640, px[1] + 400).red()
        self.assertLess(grey(sc), 235 * 0.62)  # 235 with 40 % black over it is 141; 12 % would leave 207
        self.assertGreater(grey(sd), 90 * 0.8)  # a dark picture keeps its 12 %

    def test_a_4k_window_draws_the_master_one_to_one(self):
        from blackmetal.ui import scene
        from blackmetal.ui.theme import metrics
        big = metrics(3840, 2160)
        self.assertEqual(scene.pad_of(big, 1.0), (0, 0))
        small = metrics(1280, 800)
        self.assertEqual(scene.pad_of(small, 1.0), (round(1280 * 0.02), round(800 * 0.02)))
        a = scene.hero_layer(self.picture(100), (0.5, 0.5), "#2f6f8f", big)
        self.assertEqual((a.width(), a.height()), (3840, 2160))

    def test_a_bright_unselected_rail_tile_is_darkened_harder(self):
        self.assertEqual(model.tile_dark(model.DIM, 0.8), 0.70)
        self.assertEqual(model.tile_dark(model.DIM, 0.3), model.DIM)
        self.assertEqual(model.tile_dark(model.DIM_UNAVAILABLE, 0.8), 0.70)


class VersionTest(unittest.TestCase):
    def test_the_version_in_the_code_is_the_one_the_changelog_ends_on(self):
        from blackmetal import VERSION
        first = next(l for l in (catalog.PACK / "CHANGELOG.md").read_text().splitlines() if l.startswith("## "))
        self.assertTrue(first.startswith(f"## {VERSION} "), (VERSION, first))


if __name__ == "__main__":
    unittest.main()
