import json
import os
os.environ.setdefault("BLACKMETAL_NO_DETECT", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import time
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

APP = QApplication.instance() or QApplication([])

from blackmetal import hardware as hw
from blackmetal.app import Controller
from blackmetal.ui.dialogs import AssistantDialog, LaunchDialog
from test_assistant import GAME


def pump(check, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        APP.processEvents()
        if check():
            return True
        time.sleep(0.01)
    return False


class DialogTest(unittest.TestCase):
    def setUp(self):
        self.c = Controller(Path(tempfile.mkdtemp()))
        self.c.sync_registry = lambda *a, **k: None
        self.c._machine = hw.Machine("linux", "x86_64", 8, 16384,
                                     [hw.Gpu("Intel UHD", "intel", "integrated", 0, 0), hw.Gpu("RTX 4070", "nvidia", "discrete", 12288, 1)],
                                     [hw.Display(2560, 1440, 144.0, 1.0, True)])
        self.c.load()

    def test_launch_options_are_kept_per_game_and_reach_the_launch(self):
        slug = self.c.items()[0].slug
        d = LaunchDialog(self.c, slug)
        self.assertIn("RTX 4070", d.gpu.itemText(2))
        d.gpu.setCurrentIndex(1)  # the Intel card
        d.mode.setCurrentIndex(2)  # windowed
        d.resolution.setCurrentIndex(d.resolution.findData("1600x900"))
        d.save()
        self.assertEqual(self.c.launch_choice(slug), {"gpu": "0", "fullscreen": False, "resolution": "1600x900"})
        from blackmetal import launchopts
        cmd, env, _ = launchopts.prepare(["g"], self.c.machine(), self.c.home, slug, self.c.launch_choice(slug), "godot", {})
        self.assertEqual(cmd[cmd.index("--resolution") + 1], "1600x900")
        self.assertIn("--windowed", cmd)
        self.assertEqual(cmd[cmd.index("--gpu-index") + 1], "0")
        d2 = LaunchDialog(self.c, slug)  # reopened: shows what was saved
        self.assertEqual((d2.gpu.currentData(), d2.mode.currentData()), ("0", False))
        self.assertEqual(self.c.launch_choice(self.c.items()[1].slug), {})

    def test_a_game_the_assistant_proposes_waits_for_approval_then_appears_in_the_list(self):
        replies = [json.dumps({"propose": GAME, "why": "AppImage"}), json.dumps({"final": "Proposed SuperTux."})]
        d = AssistantDialog(self.c, ask=lambda system, messages: replies.pop(0))
        d.request.setText("add supertux")
        d.send()
        self.assertTrue(pump(lambda: d.send_button.isEnabled() and d.list.count() == 1))
        self.assertEqual(d.log.toPlainText().count("Proposed SuperTux."), 1)
        self.assertNotIn("supertux", [i.slug for i in self.c.items()])
        self.assertIn("cannot be verified", d.detail.toPlainText())
        # A program from the internet: the warning shows, and approving waits for the tick under it.
        self.assertFalse(d.risk.isHidden())
        self.assertFalse(d.approve.isEnabled())
        d.approve_current()
        self.assertNotIn("supertux", [i.slug for i in self.c.items()])
        d.read_it.setChecked(True)
        self.assertTrue(d.approve.isEnabled())
        d.approve_current()
        self.assertIn("supertux", [i.slug for i in self.c.items()])
        item = self.c.item("supertux")
        self.assertTrue(item.installable(self.c.target) or self.c.target != "linux-x86_64")
        d.undo()
        self.assertNotIn("supertux", [i.slug for i in self.c.items()])


if __name__ == "__main__":
    unittest.main()
