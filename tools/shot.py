#!/usr/bin/env python3
"""Acceptance screenshots of the launcher, with no window on any display.

    QT_QPA_PLATFORM=offscreen BLACKMETAL_HOME=... XDG_DATA_HOME=... python3 tools/shot.py --out DIR

`make shot-offscreen` sets all of that up on a throwaway folder. It draws the real Stage on Qt's
offscreen platform and saves what `QWidget.grab()` returns: the picture, the liner, the rail, the
buttons. The library is a fixture: the seven games as released builds, put in the state each
shot shows. The real library, the OS menu and the network are never touched.
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # the launcher folder

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv[:1])

from blackmetal.ui import art  # noqa: E402
from blackmetal.ui.window import QSS  # noqa: E402
from tools.rig import LONG, Rig  # noqa: E402

art.load_fonts()
app.setStyleSheet(QSS)


def contact_sheet(shots, path, width=426):
    h = round(width * 800 / 1280)
    sheet = QImage(width * len(shots), h, QImage.Format.Format_RGB32)
    sheet.fill(Qt.GlobalColor.black)
    p = QPainter(sheet)
    for i, img in enumerate(shots):
        p.drawImage(i * width, 0, img.scaled(width, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))
    p.end()
    sheet.save(str(path))


def overlay(img, widget, stage):
    """A popup (a menu) drawn onto the stage's grab, where it would be on screen."""
    p = QPainter(img)
    p.drawPixmap(stage.mapFromGlobal(widget.mapToGlobal(QPoint(0, 0))), widget.grab())
    p.end()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="", help="a part of a file name: make just those")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "games").mkdir(exist_ok=True)
    work = Path(os.environ.get("BLACKMETAL_HOME") or tempfile.mkdtemp(prefix="blackmetal-shot-"))
    wanted = lambda name: args.only in name
    made = []

    def save(rig, name):
        if wanted(name):
            rig.snap(out / name)
            made.append(name)

    n = [0]

    def fresh(**kw):
        n[0] += 1
        return Rig(work / f"rig{n[0]}", **kw)

    # -- start-up frames ---------------------------------------------------------------
    rig = fresh(motion="full", startup=True)
    rig.s.begin_startup() if rig.s.start_ms is None else None
    for ms in (400, 900):
        rig.s.set_startup_time(ms)
        save(rig, f"01-start-{ms:04d}.png")
    rig.s.set_startup_time(None)
    rig.close()

    # -- the three kinds of hero, installed ----------------------------------------------
    rig = fresh(strip_art=("lenscraft",))
    for slug in ("grid", "equilibrium", "spikes", "lenscraft"):
        rig.install(slug)
    rig.select("grid")
    save(rig, "02-bleed-installed.png")
    rig.select("equilibrium")
    save(rig, "03-print-installed.png")
    rig.select("lenscraft")
    save(rig, "04-plate-nocover.png")
    rig.close()

    # -- one state per game ------------------------------------------------------------------
    rig = fresh()
    rig.select("gigawatt")
    save(rig, "05-not-installed.png")
    rig.c.busy["spikes"] = [0.42, "Downloading"]
    rig.select("spikes")
    save(rig, "06-installing-42.png")
    rig.c.busy.clear()
    rig.install("grid", "1.18.2")
    rig.select("grid")
    save(rig, "07-update.png")
    rig.install("loadpath")
    rig.c.processes["loadpath"] = Running()
    rig.select("loadpath")
    save(rig, "08-running.png")
    rig.c.processes.clear()
    rig.c.errors["equilibrium"] = ("install", "The download did not match its checksum. Nothing was installed.")
    rig.select("equilibrium")
    save(rig, "09-error.png")
    circuits = next(g for g in rig.c.catalogue if g.slug == "circuits")
    rig.c.library.mark_installed(circuits, "/home/nobody/games/circuits-0.7/data/circuits", "0.7.0")
    rig.c.library.records["circuits"].kind = "manual"
    rig.select("circuits")
    save(rig, "10-folder-missing.png")
    rig.select("gigawatt")
    rig.c.notice = "HTTP 404, https://blackmetal.tech/launcher/games.json"
    rig.settle()
    save(rig, "11-offline.png")
    rig.c.notice = None
    rig.settle()

    # -- keys and overlays -------------------------------------------------------------------------
    rig.select("spikes")
    rig.install("spikes")
    rig.settle()
    rig.s.ring_visible = True
    rig.w.activateWindow()
    rig.s.setFocus(Qt.FocusReason.TabFocusReason)
    save(rig, "13-focus-rail.png")
    rig.s.buttons["primary"].setFocus(Qt.FocusReason.TabFocusReason)
    rig.s.ring_visible = True
    save(rig, "14-focus-primary.png")
    if wanted("15-more-menu.png"):
        rig.s.open_more()
        rig.settle()
        img = rig.snap(out / "15-more-menu.png")
        overlay(img, rig.s.menu, rig.s)
        img.save(str(out / "15-more-menu.png"))
        made.append("15-more-menu.png")
        rig.s.menu.close()
    rig.s.open_drawer()
    rig.s.set_drawer(1.0)
    rig.s.drawer.folder.setText(str(work))
    rig.s.drawer.follow()
    save(rig, "16-drawer.png")
    rig.s.drawer_t = 0.0
    rig.s.drawer.hide()
    rig.close()

    # -- sizes ------------------------------------------------------------------------------------------
    for name, size, slug in (("17-1080-bleed.png", (1920, 1080), "grid"), ("18-1080-print.png", (1920, 1080), "spikes"),
                             ("19-narrow.png", (760, 620), "circuits"), ("20-min.png", (720, 560), "equilibrium"),
                             ("25-4k.png", (3840, 2160), "gigawatt")):
        if wanted(name):
            rig = fresh(size=size)
            rig.install("grid")
            rig.select(slug)
            save(rig, name)
            rig.close()

    # -- the lightest picture and the longest text ---------------------------------------------------------
    if wanted("21-brightest.png"):
        rig = fresh()
        best = max((i for i in rig.s.items if i.hero()), key=lambda i: rig.s.request_scene(i).l95)
        rig.select(best.slug)
        save(rig, "21-brightest.png")
        rig.close()
    if wanted("22-longest.png"):
        rig = fresh(teaches={"equilibrium": LONG})
        rig.select("equilibrium")
        save(rig, "22-longest.png")
        rig.close()

    # -- the crossfade at its midpoint and reduced motion --------------------------------------------------------
    if wanted("23-crossfade-160.png"):
        rig = fresh(motion="full")
        t = [100.0]
        rig.s.anim.clock = lambda: t[0]
        rig.s.select("grid")
        t[0] += 0.160
        rig.s.anim.tick(t[0])
        save(rig, "23-crossfade-160.png")
        rig.close()
    if wanted("24-reduced.png"):
        rig = fresh(motion="reduced")
        rig.select("circuits")
        save(rig, "24-reduced.png")
        rig.close()

    # -- empty library -------------------------------------------------------------------------------------------
    if wanted("12-empty.png"):
        rig = fresh()
        rig.c.catalogue = []
        rig.settle()
        save(rig, "12-empty.png")
        rig.close()

    # -- each game selected, at two sizes, and the set as a set ------------------------------------------------------------
    if wanted("games") or wanted("contact"):
        shots = []
        for size in ((1280, 800), (1920, 1080)):
            rig = fresh(size=size)
            for i, item in enumerate(list(rig.s.items)):
                rig.select(item.slug)
                img = rig.snap(out / "games" / f"{item.slug}-{size[0]}x{size[1]}.png")
                if size[0] == 1280:
                    shots.append(img)
            rig.close()
        contact_sheet(shots, out / "contact-sheet.png")
    print("\n".join(made))


if __name__ == "__main__":
    main()
