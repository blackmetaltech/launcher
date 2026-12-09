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
        env = dict(os.environ, BLACKMETAL_HOME="/tmp/opencode/nowhere")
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

    def test_a_game_whose_folder_is_gone_is_not_listed(self):
        games = catalog.parse_manifest(manifest("a", path="missing", **{"builds": {}}), str(self.dir))
        self.assertEqual(catalog.listed(games), [])
        (self.dir / "here").mkdir()
        games = catalog.parse_manifest(manifest("a", path="here", **{"builds": {}}), str(self.dir))
        self.assertEqual(catalog.listed(games), games)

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
        # Its games are source checkouts beside the launcher. Where they exist (a development
        # machine) each is ready with a picture; where they do not (a checkout of this repository
        # alone, or a packaged launcher) each is left out, not shown as missing.
        shipped = catalog.load_manifest()
        self.assertEqual(len({g.slug for g in shipped}), len(shipped))
        self.assertGreaterEqual(len(shipped), 7)
        for g in shipped:
            self.assertTrue(g.path, g.slug)
        for g in catalog.listed(shipped):
            self.assertEqual(status(Item(g), TARGET), "ready", g.slug)
            self.assertTrue(Item(g).covers(), g.slug)
        self.assertTrue(all(Path(g.path).is_dir() for g in catalog.listed(shipped)))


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


@unittest.skipUnless(_platform.LINUX, "the Linux desktop entry")
class RegistryTest(Scratch):
    def registry(self):
        self.apps = self.dir / "xdg" / "applications"
        return registry.Registry(self.dir, self.apps)

    def entry(self, slug="alpha", title="Alpha", icon=None):
        return registry.AppEntry(slug, title, ("/usr/bin/python3", "/l/launcher.py", "--run", slug), icon)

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
        from PySide6.QtWidgets import QApplication  # one application for the whole run: a core one cannot draw
        app = QApplication.instance() or QApplication([])
        return wait_until(lambda: (app.processEvents(), check())[1], timeout)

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

    def test_the_published_catalogue_is_not_asked_for_at_start_until_its_address_is_live(self):
        from blackmetal import CATALOGUE_LIVE
        self.assertFalse(CATALOGUE_LIVE)
        self.assertFalse(Controller(self.dir / "h1").auto_check)
        self.assertTrue(Controller(self.dir / "h2", str(self.dir / "games.json")).auto_check)
        calls = []
        controller = Controller(self.dir / "h3")
        controller.refresh = lambda: calls.append(1)
        controller.sync_registry = lambda *a, **k: None
        controller.load()
        self.assertEqual(calls, [])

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
        self.assertEqual((v.status, v.primary, v.primary_kind, v.fraction, v.rail),
                         ("Downloading v1.0.0", "Downloading 42%", "track", 0.42, "progress"))
        v = self.view(item, busy=[1.0, "Downloading"])
        self.assertEqual((v.status, v.fraction), ("Checking the file", None))
        v = self.view(item, busy=[1.0, "Installing"])
        self.assertEqual((v.status, v.fraction, v.buttons), ("Unpacking", None, ()))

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


class WindowTest(unittest.TestCase):
    """The real window, offscreen."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from blackmetal.ui import art
        from blackmetal.ui.window import QSS
        cls.app = QApplication.instance() or QApplication([])
        art.load_fonts()
        cls.app.setStyleSheet(QSS)

    def build(self, folder):
        from blackmetal.ui.window import Window
        write(folder / "games.json", manifest(targets=(TARGET, OTHER), **{"note": "N" * 400}))
        controller = Controller(folder / "home", str(folder / "games.json"))
        controller.bundled = catalog.parse_manifest(Path(folder / "games.json").read_text(), str(folder))
        controller.catalogue = controller.bundled
        local = controller.library.add_manual("Local", folder, ["true"])
        folder.mkdir(parents=True, exist_ok=True)
        window = Window(controller)
        window.show()
        self.app.processEvents()
        return window, controller, local

    def test_tiles_follow_the_window_width_and_keep_their_size(self):
        dir_ = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, dir_, ignore_errors=True)
        window, controller, local = self.build(dir_)
        tiles = window.grid.tiles
        by_slug = {t.slug: t for t in tiles}
        self.assertEqual(sorted(by_slug), ["alpha", "local"])
        for width, per_row in ((1240, 2), (900, 2), (1900, 3)):
            window.resize(width, 880)
            for _ in range(4):
                self.app.processEvents()
            self.assertEqual(window.grid.width(), window.view.viewport().width())
            first_row = [t for t in tiles if t.y() == 0]
            width_now = window.grid.width()
            n = min(per_row, len(tiles))
            self.assertEqual(len(first_row), n, width)
            for t in tiles:
                self.assertEqual((t.width(), t.height()), (402, 438))
                self.assertTrue(0 <= t.x() and t.x() + t.width() <= width_now, (width, t.slug))
                self.assertTrue(0 <= t.y() and t.y() + t.height() <= window.grid.height(), (width, t.slug))
            from blackmetal.ui.art import columns
            self.assertEqual(first_row[0].x(), (width_now - columns(width_now) * 402) // 2, width)  # the rows are centred
        window.close()

    def test_a_game_that_is_not_installed_offers_install(self):
        dir_ = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, dir_, ignore_errors=True)
        window, controller, local = self.build(dir_)
        alpha = window.tile("alpha")
        self.assertEqual([alpha.row.itemAt(i).widget().text() for i in range(alpha.row.count())], ["INSTALL"])
        self.assertIsNone(window.tile("nowhere"))
        window.close()

    def row_texts(self, tile):
        return [tile.row.itemAt(i).widget().text() for i in range(tile.row.count())]

    def test_an_out_of_date_game_offers_update_beside_play(self):
        dir_ = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, dir_, ignore_errors=True)
        write(dir_ / "games.json", manifest(version="2.0.0"))
        controller = Controller(dir_ / "home", str(dir_ / "games.json"))
        (dir_ / "home" / "games" / "alpha").mkdir(parents=True)
        controller.library.mark_installed(
            catalog.parse_manifest(manifest(version="1.0.0"))[0], dir_ / "home" / "games" / "alpha", "1.0.0")
        controller.bundled = catalog.parse_manifest(Path(dir_ / "games.json").read_text(), str(dir_))
        controller.catalogue = list(controller.bundled)
        from blackmetal.ui.window import Window
        window = Window(controller)
        tile = window.tile("alpha")
        self.assertEqual(self.row_texts(tile), ["PLAY", "STOP", "LOG", "OPEN", "UPDATE", "\u22ef"])
        self.assertTrue(tile.row.itemAt(0).widget().isEnabled(), "the old release still plays")
        self.assertIn("Update available", tile.state.text())
        window.close()

    def test_the_add_dialog_fills_in_the_name_and_the_command_from_the_folder(self):
        from blackmetal.ui.window import AddGameDialog
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        write(folder / "run.sh", "#!/bin/sh\n")
        dialog = AddGameDialog(None, str(folder))
        self.assertEqual(dialog.values()[:2], (str(folder), folder.name))
        self.assertEqual(dialog.values()[2], ["run.sh"])
        dialog.command.setText('bin/game --save "my save"')
        self.assertEqual(dialog.values()[2], ["bin/game", "--save", "my save"])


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


if __name__ == "__main__":
    unittest.main()
