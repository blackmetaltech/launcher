import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import launcher


class ConfigTest(unittest.TestCase):
    def test_shipped_config_loads_and_is_well_formed(self):
        games = launcher.load_config()
        self.assertGreaterEqual(len(games), 7)
        slugs = [g.slug for g in games]
        self.assertEqual(len(slugs), len(set(slugs)), "slug must be unique")
        for g in games:
            self.assertTrue(g.title and g.teaches and g.repo and g.accent, g.slug)
            self.assertTrue(g.accent.startswith("#") and len(g.accent) == 7, g.accent)
            self.assertIn(g.kind, ("game", "variant"), g.slug)
        
    def test_missing_file_raises_with_path(self):
        p = Path(tempfile.mkdtemp()) / "nope.json"
        with self.assertRaises(FileNotFoundError):
            launcher.load_config(p)


class RepoTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_missing_repo(self):
        self.assertFalse(launcher.repo_exists(self.dir / "nope"))

    def test_git_info_on_non_repo(self):
        self.assertEqual(launcher.git_info(self.dir), ("", False))

    def test_git_info_reports_branch_and_dirty(self):
        launcher.gitify(self.dir, "layer-0.7")
        branch, dirty = launcher.git_info(self.dir)
        self.assertEqual(branch, "layer-0.7")
        self.assertFalse(dirty)
        (self.dir / "x.txt").write_text("hi")
        self.assertEqual(launcher.git_info(self.dir), ("layer-0.7", True))

    def test_git_info_on_detached_head(self):
        launcher.gitify(self.dir)
        launcher.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                      "--allow-empty", "-m", "c"], cwd=self.dir)
        launcher.run(["git", "checkout", "-q", "--detach"], cwd=self.dir)
        branch, dirty = launcher.git_info(self.dir)
        self.assertTrue(branch.startswith("detached at "), branch)
        self.assertFalse(dirty)

    def test_shipped_config_has_a_start_command_per_game(self):
        games = launcher.load_config()
        for g in games:
            self.assertTrue(g.run, g.slug)
            if g.fresh is not None:
                self.assertTrue(g.fresh, g.slug)
        self.assertEqual({g.slug for g in games if g.kind == "game"},
                         {"gigawatt", "spikes", "grid", "loadpath", "equilibrium", "circuits",
                          "lenscraft"})

    def test_cover_is_the_first_candidate_that_exists(self):
        (self.dir / "a.png").write_bytes(b"x")
        here = launcher.Game("a", "game", self.dir.name, "A", "t", "#000000", "n", ["make", "run"],
                             None, [str(self.dir / "missing.png"), str(self.dir / "a.png")])
        self.assertEqual(launcher.cover_path(here), self.dir / "a.png")
        none = launcher.Game("a", "game", self.dir.name, "A", "t", "#000000", "n", ["make", "run"],
                             None, [str(self.dir / "missing.png")])
        self.assertIsNone(launcher.cover_path(none))

    def test_every_shipped_game_has_a_cover(self):
        for g in launcher.load_config():
            self.assertIsNotNone(launcher.cover_path(g), g.slug)

    def test_fresh_is_opt_in_per_game(self):
        plain = launcher.Game("a", "game", "a", "A", "t", "#000000", "n", ["make", "run"], None)
        fresh = launcher.Game("a", "game", "a", "A", "t", "#000000", "n", ["make", "play"],
                              ["make", "play-fresh"])
        self.assertIsNone(plain.fresh)
        self.assertEqual(fresh.fresh, ["make", "play-fresh"])


class LookTest(unittest.TestCase):
    def test_columns_fit_fixed_tiles(self):
        self.assertEqual(launcher.columns(900), 2)
        self.assertEqual(launcher.columns(1240), 3)
        self.assertEqual(launcher.columns(2000), 4)
        self.assertEqual(launcher.columns(300), 2, "never fewer than two tiles")

    def test_ink_follows_accent_brightness(self):
        self.assertEqual(launcher.ink_for("#f2b705"), "#0b0c10")
        self.assertEqual(launcher.ink_for("#2f6f8f"), "#ffffff")

    def test_rgba_and_rgb(self):
        self.assertEqual(launcher.rgba("#ff7a1a", 0.5), "rgba(255,122,26,0.5)")
        self.assertEqual(launcher.accent_rgb("#000000"), (0, 0, 0))


class LaunchTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.log = self.dir / "run.log"

    def test_launch_runs_make_run_and_logs_output(self):
        (self.dir / "Makefile").write_text("run:\n\t@echo started SAVE=$(SAVE)\n\tsleep 30\n")
        proc = launcher.launch(self.dir, self.log, ["make", "run"])
        try:
            launcher.wait_for_log(self.log, "started")
            self.assertIn("started SAVE=", self.log.read_text())
        finally:
            launcher.stop(proc)
        self.assertIsNotNone(proc.poll())

    def test_fresh_save_passes_make_variable(self):
        (self.dir / "Makefile").write_text("run:\n\t@echo SAVE=$(SAVE)\n\tsleep 30\n")
        proc = launcher.launch(self.dir, self.log, ["make", "run", "SAVE=fresh"])
        try:
            launcher.wait_for_log(self.log, "SAVE=fresh")
            self.assertIn("SAVE=fresh", self.log.read_text())
        finally:
            launcher.stop(proc)

    def test_stop_ends_the_whole_process_group(self):
        # `make run` pipes through tee in the real games, so the child must die too.
        (self.dir / "Makefile").write_text("run:\n\t@sleep 301 | tee\n")
        proc = launcher.launch(self.dir, self.log, ["make", "run"])
        launcher.wait_for_log(self.log, "")  # give make a moment to spawn
        launcher.stop(proc)
        self.assertIsNotNone(proc.poll())
        out = launcher.run(["pgrep", "-f", "sleep 301"]).stdout
        self.assertEqual(out.strip(), "", "a child of make survived the stop")

    SIDECAR = ("#!/usr/bin/env python3\nimport signal, time\n"
               "signal.signal(signal.SIGTERM, signal.SIG_IGN)\ntime.sleep(300)\n")
    FAKE_GODOT = """#!/usr/bin/env python3
import subprocess, sys, time
# Like Godot: start the sidecar in its own session, then keep running.
subprocess.Popen([sys.executable, sys.argv[1], "saves"], start_new_session=True)
time.sleep(300)
"""

    def make_fake_game(self):
        sidecar = self.dir / "godot" / "sidecar"
        sidecar.mkdir(parents=True)
        bridge = sidecar / "bridge.mjs"
        bridge.write_text(self.SIDECAR)
        godot = self.dir / "fake_godot.py"
        godot.write_text(self.FAKE_GODOT)
        (self.dir / "Makefile").write_text(f"run:\n\t@python3 {godot} {bridge}\n")
        return bridge

    def test_stop_ends_a_sidecar_that_left_the_process_group(self):
        bridge = self.make_fake_game()
        proc = launcher.launch(self.dir, self.log, ["make", "run"])
        self.assertTrue(launcher.wait_for_pids(self.dir), "the fake sidecar never started")
        before = launcher.sidecar_pids(self.dir)
        self.assertEqual(len(before), 1)
        launcher.stop(proc, self.dir)
        self.assertIsNotNone(proc.poll())
        self.assertEqual(launcher.sidecar_pids(self.dir), [], "the sidecar survived the stop")

    def test_stop_leaves_another_sessions_sidecar_alone(self):
        # Same game folder, but started by someone else: must survive our Stop.
        bridge = self.make_fake_game()
        (self.dir / "Makefile").write_text("run:\n\t@sleep 306\n")
        theirs = subprocess.Popen([sys.executable, str(bridge), "saves"], start_new_session=True)
        self.addCleanup(theirs.kill)
        launcher.wait_for_pids(self.dir)
        proc = launcher.launch(self.dir, self.log, ["make", "run"])
        launcher.stop(proc, self.dir)
        self.assertIsNone(theirs.poll(), "another session's sidecar was killed")
        self.assertEqual(launcher.sidecar_pids(self.dir), [theirs.pid])

    def test_stop_on_already_exited_process_is_harmless(self):
        (self.dir / "Makefile").write_text("run:\n\t@true\n")
        proc = launcher.launch(self.dir, self.log, ["make", "run"])
        proc.wait()
        launcher.stop(proc)


if __name__ == "__main__":
    unittest.main()
