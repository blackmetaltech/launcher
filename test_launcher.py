import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import cairo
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


class NameTest(unittest.TestCase):
    def test_the_launcher_is_named_blackmetal(self):
        # The window, the menu entry and the docs all carry one name, and it is not the old one.
        self.assertEqual(launcher.NAME, "BLACKMETAL")
        here = Path(launcher.__file__).parent
        shipped = ("launcher.py", "README.md", "Makefile", "blackmetal-launcher",
                   "blackmetal-launcher.desktop")
        self.assertFalse((here / "cobanana-launcher").exists())
        for name in shipped:
            text = (here / name).read_text()
            self.assertNotIn("COBANANA", text, name)
            self.assertNotIn("cobanana-launcher", text, name)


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
        self.assertEqual(launcher.columns(300), 1, "a width too narrow for a tile still gets one")

    def test_the_palette_is_the_site_s(self):
        # blackmetal.tech/style.css: night, bone, dim, rule; its two typefaces.
        self.assertEqual((launcher.NIGHT, launcher.BONE, launcher.DIM, launcher.RULE),
                         ("#000000", "#ece6da", "#8d8d8d", "#222222"))
        self.assertEqual(launcher.DISPLAY_FONT, "Cormorant Garamond")
        self.assertEqual(launcher.BODY_FONT, "Alegreya Sans")

    def test_the_brand_fonts_ship_with_the_launcher_and_load(self):
        # Neither face is installed on this machine: the launcher registers its own copies.
        found = launcher.register_fonts()
        for family in (launcher.DISPLAY_FONT, launcher.BODY_FONT):
            self.assertIsNotNone(found.get(family), family)
            self.assertTrue(str(launcher.FONTS) in found[family], found[family])


DISPLAY = launcher.Gtk.init_check()[0]  # the tile and window tests open real windows


@unittest.skipUnless(DISPLAY, "needs a display")
class TileTest(unittest.TestCase):
    class App:
        # The launcher's real stylesheet: sizes of buttons and labels depend on it.
        css = launcher.Gtk.CssProvider()
        css.load_from_data((launcher.BASE_CSS + "".join(
            launcher.game_css(g) for g in launcher.load_config())).encode())
        # On the screen, as the launcher does: a provider on one widget does not reach its children.
        launcher.Gtk.StyleContext.add_provider_for_screen(
            launcher.Gdk.Screen.get_default(), css, launcher.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def card(self, game):
        return launcher.Card(game, self.App())

    def test_tile_has_fixed_size(self):
        for g in launcher.load_config():
            self.assertEqual(self.card(g).tile.get_size_request(), (384, 420), g.slug)

    def test_tile_keeps_its_size_once_laid_out(self):
        # What the user sees: the allocated size, not the request. Wide buttons must not stretch a tile.
        games = launcher.load_config()
        win = launcher.Gtk.Window()
        flow = launcher.Gtk.FlowBox(min_children_per_line=2, max_children_per_line=2)
        cards = [self.card(g) for g in games]
        for c in cards:
            c.set_repo_info("main", True)  # the longest state line
            flow.add(c)
        win.add(flow)
        win.show_all()
        while launcher.Gtk.events_pending():
            launcher.Gtk.main_iteration()
        for c in cards:
            alloc = c.tile.get_allocation()
            self.assertEqual((alloc.width, alloc.height), (384, 420), c.game.slug)

    def test_nothing_in_a_tile_is_clipped_away(self):
        # The frame clips whatever is too big, so a sound tile size proves nothing on its own:
        # measured on a shown window, with the real text, the content has to fit.
        games = launcher.load_config()
        win = launcher.Gtk.Window()
        flow = launcher.Gtk.FlowBox(min_children_per_line=2, max_children_per_line=2)
        cards = [self.card(g) for g in games]
        for c in cards:
            c.set_repo_info("main", True)
            flow.add(c)
        win.add(flow)
        win.show_all()
        while launcher.Gtk.events_pending():
            launcher.Gtk.main_iteration()
        for c in cards:
            self.assertLessEqual(c.controls.get_preferred_width().minimum_width, launcher.TEXT_W, c.game.slug)
            self.assertLessEqual(c.state.get_preferred_width().minimum_width, launcher.TEXT_W, c.game.slug)
            self.assertLessEqual(c.inner.get_preferred_height().minimum_height, launcher.TILE_H, c.game.slug)
            self.assertEqual((c.inner.get_allocated_width(), c.inner.get_allocated_height()),
                             (launcher.TILE_W, launcher.TILE_H), c.game.slug)


    def test_play_button_is_the_site_s_bone_button(self):
        g = next(g for g in launcher.load_config() if g.slug == "grid")
        ctx = self.card(g).play.get_style_context()
        self.assertTrue(ctx.has_class("play"))
        self.assertFalse(ctx.has_class("suggested-action"))
        play = rule(launcher.BASE_CSS, "button.play")
        self.assertIn("background-color: #ece6da", play)
        self.assertIn("color: #000000", play)
        self.assertIn("letter-spacing", play)
        self.assertEqual(self.card(g).play.get_label(), "PLAY")
        for game in launcher.load_config():  # no accent fills any more: black, bone, and the picture
            self.assertNotIn("background-image", launcher.game_css(game), game.slug)

    def test_tiles_do_not_show_the_short_description(self):
        # "What it teaches" was dropped from the tiles at the owner's request.
        for g in launcher.load_config():
            texts = [w.get_text() for w in self.descendants(self.card(g))
                     if isinstance(w, launcher.Gtk.Label)]
            self.assertNotIn(g.teaches, texts, g.slug)

    def test_titles_are_set_in_the_brand_serif(self):
        self.card(launcher.load_config()[0])  # the stylesheet goes on the screen
        launcher.register_fonts()
        win = launcher.Gtk.Window()
        cards = [self.card(g) for g in launcher.load_config()]
        flow = launcher.Gtk.FlowBox()
        for c in cards:
            flow.add(c)
        win.add(flow)
        win.show_all()
        while launcher.Gtk.events_pending():
            launcher.Gtk.main_iteration()
        for c in cards:
            font = c.title.get_style_context().get_property("font", launcher.Gtk.StateFlags.NORMAL)
            self.assertEqual(font.get_family(), "Cormorant Garamond", c.game.slug)
            self.assertGreaterEqual(font.get_weight(), 600, c.game.slug)

    def painted(self, game):
        """The cover drawn at the full cover size, as a function (x, y) -> (r, g, b, a)."""
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 384, 216)
        cover = launcher.Cover(game)
        cover.get_allocated_width = lambda: 384  # an unrealised widget reports 1 x 1
        cover.get_allocated_height = lambda: 216
        cover.on_draw(cairo.Context(surface))
        surface.flush()
        data = surface.get_data()

        def px(x, y):
            i = 4 * (y * 384 + x)
            return tuple(data[i:i + 4])
        return px, cover

    def assert_placeholder_at_full_width(self, game):
        # A quiet grey at the top-left, fading into black along the whole width.
        px, cover = self.painted(game)
        self.assertIsNone(cover.pixbuf)

        def close(actual, expected):  # BGRA from the surface, RGB expected
            self.assertLessEqual(max(abs(a - e) for a, e in zip(actual[:3][::-1], expected)), 8, (x, actual))

        # Just inside the top corners: grey fading to black, all the way across (a linear
        # gradient from the top-left to the bottom-right corner).
        # A linear gradient from the top-left to the bottom-right corner: grey there, black at the
        # far corner, and the same fade running along the bottom edge, all across the cover.
        for (x, y), expected in (((20, 6), (24, 24, 24)), ((364, 6), (7, 7, 7)),
                                 ((2, 214), (19, 19, 19)), ((190, 214), (10, 10, 10)),
                                 ((381, 214), (4, 4, 4))):
            close(px(x, y), expected)

    def test_cover_with_no_art_draws_the_placeholder_at_full_width(self):
        game = launcher.Game("a", "game", "nope", "A", "t", "#ff7a1a", "n", ["make", "run"], None, [])
        self.assert_placeholder_at_full_width(game)

    def test_cover_with_an_unreadable_file_draws_the_placeholder(self):
        bad = Path(tempfile.mkdtemp()) / "cover.png"
        bad.write_bytes(b"not an image")
        game = launcher.Game("a", "game", "nope", "A", "t", "#ff7a1a", "n", ["make", "run"], None,
                             [str(bad)])
        self.assert_placeholder_at_full_width(game)

    def descendants(self, widget):
        if not hasattr(widget, "get_children"):  # a leaf such as the cover
            return
        for child in widget.get_children():
            yield child
            yield from self.descendants(child)

    def test_tile_has_no_fresh_save_option(self):
        # There used to be a "Fresh save" checkbox; it is gone, for every game, even where the
        # game's folder still has the command for it.
        for g in launcher.load_config():
            kinds = {type(w).__name__ for w in self.descendants(self.card(g))}
            self.assertNotIn("CheckButton", kinds, g.slug)

    def test_the_pulse_starts_with_the_game_and_stops_with_it(self):
        # Stop after a running game used to fail on the tick callback's handle and leave the tile
        # saying "running".
        win = launcher.Gtk.Window()
        card = self.card(launcher.load_config()[0])
        win.add(card)
        win.show_all()
        card.set_repo_info("master", False)
        self.assertFalse(card.ticking)
        card.set_running(True)
        self.assertTrue(card.ticking)
        self.assertTrue(card.tile.get_style_context().has_class("running"))
        card.set_running(False)
        self.assertFalse(card.ticking)
        self.assertFalse(card.tile.get_style_context().has_class("running"))


def rule(css, selector):
    """The declarations of the rule with exactly this `selector` in a stylesheet."""
    for chunk in css.split("}"):
        head, _, body = chunk.partition("{")
        if head.strip() == selector:
            return body
    raise AssertionError(f"no rule for {selector!r}")


def in_app(check, settle_ms=700):
    """Run the launcher's real window, hand it to `check` once it has settled, and report back."""
    app = launcher.Launcher(application_id="in.ixaxaar.blackmetal.launcher.test")
    result = {}

    def look():
        try:
            result["value"] = check(app)
        except Exception as e:  # surfaced after the loop; an error escaping a callback would hang it
            result["error"] = e
        app.quit()

    app.connect("activate", lambda _a: launcher.GLib.timeout_add(settle_ms, look))
    app.run([])
    if "error" in result:
        raise result["error"]
    if "value" not in result:
        # The launcher is single-instance: with one already open, this one hands over to it and
        # returns at once. That must never read as a pass.
        raise AssertionError("the launcher's own window never came up: is another launcher already running?")
    return result["value"]


def pump():
    while launcher.Gtk.events_pending():
        launcher.Gtk.main_iteration()


def settle(width, timeout=5):
    """Resize the window and wait until the layout has really followed: the window manager's
    resize, then the shelf's deferred reflow. GTK reports the requested size long before either."""
    app = launcher.Gtk.Application.get_default()
    app.win.resize(width, 900)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pump()
        if app.win.get_size()[0] == width and app.width_now == width and not app.reflow_pending:
            break
        time.sleep(0.02)
    for _ in range(5):  # let the reflow's own resize land too
        pump()
        time.sleep(0.03)
    return app.win.get_size()[0]


@unittest.skipUnless(DISPLAY, "needs a display")
class WindowTest(unittest.TestCase):
    """The real window, checked on screen. It is one test: a second launcher instance in the same
    process ignores resize requests, so all the `check_` methods share one session, and each is
    reported by name."""

    def test_window(self):
        failures = []

        def check(app):
            for name in sorted(dir(self)):
                if name.startswith("check_"):
                    try:
                        getattr(self, name)(app)
                    except AssertionError as e:
                        failures.append(f"{name[6:]}: {e}")
        in_app(check)
        self.assertEqual(failures, [], "\n".join(failures))

    def check_the_header_shows_the_wordmark(self, app):
        self.assertEqual(app.win.get_title(), "BLACKMETAL")
        self.assertTrue(app.crest.get_visible())
        self.assertEqual(app.crest_path, str(launcher.LOGO))
        self.assertEqual(app.crest.get_pixbuf().get_width(), 220)

    def check_the_games_start_at_the_top_and_only_the_variants_shelf_has_a_heading(self, app):
        # No "GAMES" heading and no rule above the games (owner's request). The second shelf keeps
        # its heading: it is what tells it apart from the games.
        games = app.sections["game"]
        self.assertIs(games.get_parent().get_children()[0], games)
        heading = app.sections["variant"].get_parent().get_children()[0]
        self.assertEqual(heading.get_text(), "WORKTREE VARIANTS")
        self.assertTrue(heading.get_style_context().has_class("section"))
        self.assertIn("border-bottom: 1px solid #222222", rule(launcher.BASE_CSS, ".section"))

    def check_games_and_variants_live_in_their_own_sections(self, app):
        self.assertEqual(set(app.sections), {"game", "variant"})
        self.assertEqual(sorted(c.game.kind for c in app.sections["game"].cards), ["game"] * 7)
        self.assertEqual(sorted(c.game.kind for c in app.sections["variant"].cards), ["variant"] * 3)

    def check_variants_section_follows_the_switch(self, app):
        block = app.variants_block
        self.assertTrue(block.get_visible())
        app.variants.set_active(False)
        pump()
        self.assertFalse(block.get_visible())
        app.variants.set_active(True)
        pump()
        self.assertTrue(block.get_visible())

    def check_window_never_goes_below_two_tiles(self, app):
        settle(100)
        expected = 2 * launcher.TILE_W + 4 * launcher.PAD + 2 * launcher.GRID_MARGIN
        self.assertEqual(expected, 828)
        self.assertGreaterEqual(app.content.get_allocated_width(), expected,
                                "the window's content went below the two-tile floor")

    def check_rows_follow_the_window_width_and_tiles_stay_the_same_size_and_centred(self, app):
        for width, per_row in ((1240, 3), (900, 2), (1900, 4)):
            settle(width)
            for shelf in app.sections.values():
                self.assertEqual(sum(row == 0 for _c, _col, row in shelf.places),
                                 min(per_row, len(shelf.cards)),
                                 (width, "tiles in the first row", app.width_now))
                for card in shelf.cards:
                    alloc = card.tile.get_allocation()
                    self.assertEqual((alloc.width, alloc.height), (384, 420),
                                     (width, card.game.slug, "a tile changed size"))
            shelf = app.sections["game"]
            first, last = shelf.cards[0], shelf.cards[per_row - 1]
            left = first.translate_coordinates(shelf, 0, 0)[0]
            right = shelf.get_allocated_width() - last.translate_coordinates(shelf, 0, 0)[0] \
                - last.get_allocated_width()
            self.assertLessEqual(abs(right - left), 2, (width, "leftover space is not split evenly"))

    def check_play_runs_the_plain_start_command(self, app):
        # A stand-in process for the game, so no Godot build is started on the desktop.
        game = next(g for g in launcher.load_config() if g.slug == "grid")  # a game with a fresh-save command
        seen = []
        real_launch = launcher.launch
        launcher.launch = lambda repo, log, cmd: (seen.append(cmd), real_launch(repo, log, ["sleep", "300"]))[1]
        try:
            app.start(game)
            pump()
            proc = app.cards["grid"].proc
            app.stop(game)
            for _ in range(80):  # Stop works in a helper thread: give it time to end the process
                if proc.poll() is not None:
                    break
                pump()
                time.sleep(0.1)
        finally:
            launcher.launch = real_launch
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        self.assertEqual(seen, [game.run])
        self.assertIsNotNone(proc.poll(), "Stop left the game running")
        self.assertTrue(app.cards["grid"].state.get_text().startswith("Stopped"))

    def check_every_tile_is_inside_its_shelf(self, app):
        # A tile placed outside its shelf would be cut off or push the window wider.
        for width in (1240, 900, 1900, 2200):
            settle(width)
            for shelf in app.sections.values():
                wd, ht = shelf.get_allocated_width(), shelf.get_allocated_height()
                for card in shelf.cards:
                    x, y = card.translate_coordinates(shelf, 0, 0)
                    self.assertTrue(0 <= x and x + card.get_allocated_width() <= wd,
                                    (width, card.game.slug, x, wd))
                    self.assertTrue(0 <= y and y + card.get_allocated_height() <= ht,
                                    (width, card.game.slug, y, ht))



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
