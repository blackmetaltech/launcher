#!/usr/bin/env python3
"""BLACKMETAL launcher: installs, updates, registers and starts the BLACKMETAL engineering games
on Windows, macOS and Linux, Intel and ARM.

    python3 launcher.py                 the window
    python3 launcher.py --run SLUG      start a game without the window (what the OS's menu calls)
    python3 launcher.py --register      (re)write the launcher's and the games' OS menu entries
    python3 launcher.py --add DIR [--title T] [--exec CMD] [--register]
                                        a game installed by hand: its folder
    python3 launcher.py --uninstall SLUG
    python3 launcher.py --list
"""
import argparse
import os
import sys


def gui(args):
    """The window. Needs PySide6, which the commands that only start a game do not."""
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        sys.exit("The launcher's window needs PySide6: pip install PySide6")
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QApplication(sys.argv[:1])
    from blackmetal import mods as _mods, platform as _platform
    mods = _mods.Mods(args.home or _platform.home())
    if mods.begin(safe=args.safe_mode):  # the player's own changes: colours now, plugins once the window is up
        from blackmetal.ui import theme as _theme
        mods.apply_theme(_theme)
    app.setApplicationName("BLACKMETAL")
    app.setDesktopFileName("blackmetal-blackmetal-launcher")
    from blackmetal.app import Controller
    from blackmetal.ui import art
    from blackmetal.ui.window import QSS, Window
    art.load_fonts()  # before anything is measured: the typefaces decide the sizes
    app.setStyleSheet(QSS)
    from blackmetal.ui import theme
    controller = Controller(args.home, args.manifest)
    controller.mods = mods
    motion = theme.resolve_motion(args.motion, setting=controller.settings.get("motion"),
                                  os_reduced=theme.os_prefers_reduced_motion())
    window = Window(controller, motion)
    window.show()
    controller.load()
    mods.run_plugins(controller, controller.log)
    if mods.notice:
        controller.log(mods.notice)
        controller.failed.emit("", mods.notice)
    from PySide6.QtCore import QTimer
    QTimer.singleShot(3000, mods.finished)  # three quiet seconds with the window up: this start was good
    sys.exit(app.exec())


def main(argv=None):
    # A windowed build on Windows has no console: printing would fail on a missing stdout.
    for stream in ("stdout", "stderr"):
        if getattr(sys, stream) is None:
            setattr(sys, stream, open(os.devnull, "w"))
    parser = argparse.ArgumentParser(prog="blackmetal-launcher", description=__doc__.split("\n")[0])
    parser.add_argument("--run", metavar="SLUG", help="start a game, no window, and wait for it")
    parser.add_argument("--register", action="store_true", help="rewrite the OS menu entries and exit")
    parser.add_argument("--add", metavar="DIR", help="a game installed by hand: its folder")
    parser.add_argument("--title", default="", help="with --add: its name (default: the folder's)")
    parser.add_argument("--exec", default="", help="with --add: what to start in it")
    parser.add_argument("--uninstall", metavar="SLUG", help="remove a downloaded game")
    parser.add_argument("--safe-mode", action="store_true", help="start with the assistant's changes (colours, plugins, added games) off")
    parser.add_argument("--list", action="store_true", help="print the games and exit")
    parser.add_argument("--bench", action="store_true",
                        help="time the start-up, selection changes and pointer movement offscreen, and exit")
    parser.add_argument("--manifest", default=None, help="the catalogue's URL or file")
    parser.add_argument("--home", default=None, help="where the launcher keeps its files")
    parser.add_argument("--motion", choices=("full", "reduced", "off"), default=None,
                        help="how much the window moves (default: the settings file, BLACKMETAL_MOTION, "
                             "BLACKMETAL_REDUCED_MOTION=1, then what the system asks for)")
    args = parser.parse_args(argv)
    if args.bench:
        from blackmetal.ui import bench
        return bench.main(args)
    if not (args.run or args.register or args.add or args.uninstall or args.list):
        return gui(args)
    return cli(args)


def cli(args):
    import shlex
    from PySide6.QtCore import QCoreApplication
    from blackmetal import platform as _platform
    from blackmetal.app import Controller, run_game
    from blackmetal.library import describe, guess_command
    QCoreApplication.instance() or QCoreApplication([])
    if args.run:
        return 0 if run_game(args.run, args.home) else 2
    controller = Controller(args.home, args.manifest)
    controller.mods = mods
    controller.prepare()
    controller.failed.connect(lambda slug, text: print(text, file=sys.stderr))
    if args.list:
        from blackmetal.library import status
        for item in controller.items():
            print(f"{item.slug:24} {status(item, controller.target):11} {item.title()}")
        return 0
    if args.add:
        folder = os.path.abspath(os.path.expanduser(args.add))
        known = describe(folder)
        title = args.title or known.get("title") or os.path.basename(folder)
        command = shlex.split(args.exec) if args.exec else known.get("exec") or guess_command(folder)
        record = controller.add_manual(folder, title, command)
        controller.sync_registry(wait=True)
        print(f"Added {record.title} ({record.slug})")
    elif args.uninstall:
        if not controller.item(args.uninstall):
            print(f"{args.uninstall}: not a game the launcher knows", file=sys.stderr)
            return 2
        controller.uninstall(args.uninstall)
        controller.sync_registry(wait=True)
    else:
        controller.sync_registry(wait=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
