"""Mods and the assistant: what may be proposed, what is refused, that nothing applies without approval,
that every change can be undone, and that a start that crashed turns mods off."""
import json
import os
os.environ.setdefault("BLACKMETAL_NO_DETECT", "1")
import tempfile
import unittest
from pathlib import Path

from blackmetal import assistant as ai, catalog, mods as m

GAME = {"kind": "game", "entry": {"slug": "supertux", "title": "SuperTux", "accent": "#3a7bd5", "builds": {
    "linux-x86_64": {"version": "0.6.3", "url": "https://example.org/SuperTux.AppImage", "exec": ["SuperTux.AppImage"]}}}}
PLUGIN = {"kind": "plugin", "name": "hello", "source": "CALLS = []\ndef register(controller):\n    CALLS.append(controller)\n"}


class ModsTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.mods = m.Mods(self.home)

    def test_a_game_without_a_checksum_is_accepted_and_marked_unpinned(self):
        self.mods.apply(GAME)
        (game,) = self.mods.games()
        build = game.builds["linux-x86_64"]
        self.assertTrue(m.unpinned(build))
        title, lines, risky = self.mods.describe(self.mods.check(GAME))
        self.assertTrue(risky)
        self.assertTrue(any("cannot be verified" in l for l in lines))

    def test_refused_changes_say_why(self):
        bad = [({"kind": "theme", "colours": {"night": "red"}}, "not a colour"),
               ({"kind": "theme", "colours": {"night": "#ffffff", "bone": "#fefefe"}}, "hard to read"),
               ({"kind": "theme", "colours": {"sparkle": "#ffffff"}}, "not a colour of the launcher"),
               ({"kind": "game", "entry": {**GAME["entry"], "builds": {"linux-x86_64": {"version": "1", "url": "http://x/y.zip", "exec": ["y"]}}}}, "https"),
               ({"kind": "game", "entry": {"slug": "x", "title": "X", "accent": "#000000", "path": "/etc"}}, "builds"),
               ({"kind": "plugin", "name": "Bad Name", "source": "def register(c): pass"}, "name"),
               ({"kind": "plugin", "name": "ok", "source": "def register(c: pass"}, "not valid Python"),
               ({"kind": "plugin", "name": "ok", "source": "x = 1"}, "register"),
               ({"kind": "wallpaper"}, "theme, a game or a plugin")]
        for change, word in bad:
            with self.assertRaises(m.ModError, msg=str(change)) as r:
                self.mods.apply(change)
            self.assertIn(word, str(r.exception))
        self.assertFalse(self.mods.dir.exists())  # a refusal leaves no trace

    def test_every_change_can_be_rolled_back(self):
        self.mods.apply({"kind": "theme", "colours": {"night": "#101010"}})
        self.mods.apply(GAME)
        self.mods.apply(PLUGIN)
        self.assertEqual(self.mods.listing(), {"theme": {"night": "#101010"}, "games": ["supertux"], "plugins": ["hello"]})
        self.assertTrue(self.mods.rollback())
        self.assertEqual(self.mods.listing()["plugins"], [])
        self.assertTrue(self.mods.rollback())
        self.assertEqual(self.mods.listing()["games"], [])
        self.assertTrue(self.mods.rollback())
        self.assertEqual(self.mods.listing()["theme"], {})
        self.assertFalse(self.mods.rollback())

    def test_remove_and_reset(self):
        self.mods.apply(GAME)
        self.mods.apply(PLUGIN)
        self.mods.remove("game", "supertux")
        self.mods.remove("plugin", "hello")
        self.assertEqual(self.mods.listing()["games"] + self.mods.listing()["plugins"], [])
        self.mods.reset()
        self.assertFalse(self.mods.dir.exists())

    def test_a_start_that_never_finished_turns_mods_off_for_the_next_one(self):
        self.mods.apply(PLUGIN)
        self.assertTrue(self.mods.begin())  # start 1 ... crashes before finished()
        again = m.Mods(self.home)
        self.assertFalse(again.begin())
        self.assertIn("did not finish", again.notice)
        self.assertEqual(again.run_plugins(object()), [])
        third = m.Mods(self.home)
        self.assertTrue(third.begin())  # the marker was consumed: mods come back
        third.finished()
        self.assertTrue(m.Mods(self.home).begin())

    def test_safe_mode_flag(self):
        self.mods.apply(PLUGIN)
        self.assertFalse(self.mods.begin(safe=True))

    def test_plugins_run_and_a_broken_one_is_left_out(self):
        self.mods.apply(PLUGIN)
        self.mods.apply({"kind": "plugin", "name": "boom", "source": "def register(c):\n    raise RuntimeError('no')\n"})
        logs = []
        ran = self.mods.run_plugins("controller", logs.append)
        self.assertEqual(ran, ["hello"])
        self.assertIn("boom failed", logs[0])

    def test_a_theme_is_applied_to_the_theme_module(self):
        class T: NIGHT = "#000000"; BONE = "#ece6da"
        self.mods.apply({"kind": "theme", "colours": {"night": "#0a0a14"}})
        self.mods.begin()
        self.mods.apply_theme(T)
        self.assertEqual((T.NIGHT, T.BONE), ("#0a0a14", "#ece6da"))


class AssistantTest(unittest.TestCase):
    def setUp(self):
        self.mods = m.Mods(Path(tempfile.mkdtemp()))

    def scripted(self, *replies):
        replies = list(replies)
        self.seen = []
        return lambda system, messages: (self.seen.append(list(messages)), replies.pop(0))[1]

    def test_it_researches_then_proposes_and_nothing_is_applied(self):
        asked = []
        a = ai.Assistant(self.scripted(
            json.dumps({"tool": "github_releases", "repo": "SuperTux/supertux"}),
            "Here you go:\n```json\n" + json.dumps({"propose": GAME, "why": "AppImage from the release"}) + "\n```",
            json.dumps({"final": "Added SuperTux."})), self.mods,
            tools={"github_releases": lambda args: asked.append(args["repo"]) or [{"tag": "v0.6.3"}]})
        events = []
        self.assertEqual(a.run("add supertux", lambda k, t: events.append(k)), "Added SuperTux.")
        self.assertEqual(asked, ["SuperTux/supertux"])
        self.assertEqual(events, ["tool", "proposal", "final"])
        self.assertEqual(len(a.proposals), 1)
        self.assertEqual(self.mods.games(), [])  # approval is the player's, not the model's
        self.assertIn("v0.6.3", self.seen[1][-1]["content"])

    def test_a_refused_proposal_goes_back_to_the_model_to_fix(self):
        bad = {"kind": "theme", "colours": {"night": "blue"}}
        good = {"kind": "theme", "colours": {"night": "#001133"}}
        a = ai.Assistant(self.scripted(json.dumps({"propose": bad}), json.dumps({"propose": good}), json.dumps({"final": "ok"})), self.mods)
        a.run("make it blue")
        self.assertEqual([p["change"]["colours"] for p in a.proposals], [{"night": "#001133"}])
        self.assertIn("refused", self.seen[1][-1]["content"])

    def test_nonsense_is_asked_again_and_it_cannot_loop_forever(self):
        a = ai.Assistant(self.scripted("hmm", json.dumps({"final": "done"})), self.mods)
        self.assertEqual(a.run("x"), "done")
        loop = ai.Assistant(lambda s, msgs: json.dumps({"tool": "list_mods"}), self.mods)
        self.assertIn("ran out of steps", loop.run("x"))

    def test_a_tool_error_is_reported_to_the_model_not_raised(self):
        a = ai.Assistant(self.scripted(json.dumps({"tool": "http_get", "url": "http://127.0.0.1/"}), json.dumps({"final": "no"})), self.mods)
        a.run("x")
        self.assertIn("Error", self.seen[1][-1]["content"])

    def test_urls_that_point_inward_are_refused(self):
        for url in ("http://example.org/", "https://127.0.0.1/", "https://localhost/x", "https://169.254.169.254/latest", "https://10.0.0.2/", "file:///etc/passwd"):
            with self.assertRaises(ai.AssistantError, msg=url):
                ai.safe_url(url)

    def test_actions_are_found_in_fences_and_prose(self):
        self.assertEqual(ai.parse_action('Sure! {"final": "a {brace} here"} bye'), {"final": "a {brace} here"})
        self.assertEqual(ai.parse_action('```json\n{"tool": "list_mods"}\n```'), {"tool": "list_mods"})
        self.assertIsNone(ai.parse_action("no json"))

    def test_github_release_listing_keeps_what_the_model_needs(self):
        data = json.dumps([{"tag_name": "v1", "prerelease": False, "assets": [
            {"name": "g.zip", "browser_download_url": "https://x/g.zip", "size": 5, "digest": "sha256:" + "ab" * 32}]}])
        out = ai.github_releases("a/b", fetch=lambda url: data)
        self.assertEqual(out[0]["assets"][0], {"name": "g.zip", "url": "https://x/g.zip", "size": 5, "sha256": "ab" * 32})
        with self.assertRaises(ai.AssistantError):
            ai.github_releases("a b/c", fetch=lambda u: "")

    def test_the_key_is_kept_private_and_the_environment_is_a_fallback(self):
        home = Path(tempfile.mkdtemp())
        s = ai.Secrets(home)
        self.assertEqual(s.config()["provider"], "anthropic")
        s.save("openai", "gpt-x", "sk-secret")
        self.assertEqual(oct(os.stat(s.path).st_mode & 0o777), "0o600")
        self.assertEqual(s.config()["key"], "sk-secret")
        with self.assertRaises(ai.AssistantError):
            ai.chat({"provider": "anthropic", "key": "", "model": "x", "url": "https://x"}, "s", [])


class RawProgramTest(unittest.TestCase):
    def test_a_single_executable_is_installed_as_the_game_and_started(self):
        import subprocess
        from blackmetal import download
        d = Path(tempfile.mkdtemp())
        (d / "Game.AppImage").write_bytes(b"#!/bin/sh\necho hi\n")
        dest = d / "games" / "g"
        download.install(d / "Game.AppImage", dest)
        self.assertEqual(subprocess.run([str(dest / "Game.AppImage")], capture_output=True, text=True).stdout, "hi\n")
        (d / "notes.txt").write_text("not a program")
        with self.assertRaises(download.DownloadError):
            download.install(d / "notes.txt", d / "games" / "h")
        self.assertFalse((d / "games" / "h").exists())


class CatalogueToolTest(unittest.TestCase):
    def test_a_release_moves_each_build_whose_file_it_has(self):
        import sys
        sys.path.insert(0, str(Path(__file__).parent / "tools"))
        import update_catalogue as u
        entry = {"slug": "circuits", "builds": {
            "linux-x86_64": {"version": "0.7.0", "url": "https://h/v0.7.0/CIRCUITS-v0.7.0-linux.tar.gz", "size": 1, "sha256": "0" * 64, "exec": ["c.sh"]},
            "windows-x86_64": {"version": "0.7.0", "url": "https://h/v0.7.0/CIRCUITS-v0.7.0-windows.zip", "size": 1, "sha256": "0" * 64, "exec": ["C.exe"]},
            "macos-arm64": {"version": "0.7.0", "url": "https://h/v0.7.0/CIRCUITS-v0.7.0-macos.zip", "size": 1, "sha256": "0" * 64, "exec": ["m"]}}}
        release = {"tag_name": "v0.7.1", "assets": [
            {"name": "CIRCUITS-v0.7.1-linux.tar.gz", "browser_download_url": "https://h/v0.7.1/CIRCUITS-v0.7.1-linux.tar.gz", "size": 9, "digest": "sha256:" + "a" * 64},
            {"name": "CIRCUITS-v0.7.1-windows.zip", "browser_download_url": "https://h/v0.7.1/CIRCUITS-v0.7.1-windows.zip", "size": 8}]}
        entry, notes = u.update_game(entry, release, {"CIRCUITS-v0.7.1-windows.zip": "b" * 64})
        b = entry["builds"]
        self.assertEqual((b["linux-x86_64"]["version"], b["linux-x86_64"]["sha256"], b["linux-x86_64"]["exec"]), ("0.7.1", "a" * 64, ["c.sh"]))
        self.assertEqual((b["windows-x86_64"]["size"], b["windows-x86_64"]["sha256"]), (8, "b" * 64))
        self.assertEqual(b["macos-arm64"]["version"], "0.7.0")  # not in the release: left alone, and said
        self.assertTrue(any("macos-arm64" in n for n in notes))
        catalog.parse_game({**entry, "title": "C", "accent": "#000000"})  # still a valid entry


if __name__ == "__main__":
    unittest.main()
