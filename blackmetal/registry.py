"""Telling the operating system which games are installed, so they turn up in its menus and
search like any other application, and vanish from there when they are gone.

Written per OS, all at once (`sync`): each game and the launcher itself get one entry, and an
entry whose game is no longer listed is removed. What was written is remembered in
`registry.json`, so a removal finds it even after a game was renamed.

  Linux    a .desktop file per game in the applications folder, with its own icon file
  macOS    an .app bundle per game in ~/Applications, holding a script that starts the game
  Windows  a shortcut per game in the Start Menu, and for a downloaded game an entry under
           Programs and Features that uninstalls it through the launcher
"""
import json
import os
import plistlib
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import platform as _platform

LAUNCHER = "blackmetal-launcher"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"


@dataclass(frozen=True)
class AppEntry:
    """What the OS is told about one thing to start. `argv` is the full command, `icon` a PNG."""
    slug: str
    title: str
    argv: tuple
    icon: object = None  # Path, or None
    comment: str = ""
    uninstall: tuple = ()  # the command that removes it; set for a downloaded game only

    @property
    def named(self):
        return f"blackmetal-{self.slug}"


def desktop_exec(argv):
    """Arguments as a Desktop Entry's Exec line wants them: escaped per the specification."""
    def quote(arg):
        reserved = frozenset('"><~|;&$*?#\'`()\\%')
        out = ""
        for ch in arg:
            out += ("\\" + ch) if (ch in reserved or ord(ch) < 32) else ch
        return out
    return " ".join([argv[0].replace("\\", "\\\\")] + [quote(a) for a in argv[1:]])


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class Registry:
    def __init__(self, home, apps_dir=None, system=None):
        """`system` is the OS whose entries to write ('linux', 'macos', 'windows'): this one,
        unless a test says otherwise."""
        self.home = Path(home)
        self.apps = Path(apps_dir) if apps_dir else default_apps_dir()
        self.system = system or ("linux" if _platform.LINUX else "macos" if _platform.MACOS
                                else "windows" if _platform.WINDOWS else "linux")
        self.index_path = self.home / "registry.json"
        try:
            self.written = json.loads(self.index_path.read_text())  # slug -> path written
        except (OSError, ValueError):
            self.written = {}

    def sync(self, entries):
        wanted = {e.slug for e in entries}
        for slug in [s for s in self.written if s not in wanted]:
            self._remove(slug, self.written[slug])
        paths = {}
        for entry in entries:
            path = self._write_entry(entry)
            if path:
                paths[entry.slug] = str(path)
        self.written = paths
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(json.dumps(paths, indent=2))

    # -- Linux -----------------------------------------------------------------
    def _linux(self, entry):
        icon = self._copy_icon(entry)
        text = ("[Desktop Entry]\n"
                "Type=Application\n"
                f"Name={entry.title}\n"
                f"Comment={entry.comment or 'A BLACKMETAL game'}\n"
                f"Exec={desktop_exec(entry.argv)}\n"
                f"Icon={icon or 'applications-games'}\n"
                "Terminal=false\n"
                "Categories=Game;\n"
                "StartupNotify=false\n")
        path = self.apps / f"{entry.named}.desktop"
        _write(path, text)
        return path

    def _linux_remove(self, path):
        Path(path).unlink(missing_ok=True)

    # -- macOS -----------------------------------------------------------------
    def _macos(self, entry):
        root = self.apps / f"{entry.title}.app"
        contents = root / "Contents"
        script = contents / "MacOS" / entry.named
        _write(script, "#!/bin/sh\nexec " + " ".join(_sh(a) for a in entry.argv) + " \"$@\"\n")
        script.chmod(0o755)
        if entry.icon:
            (contents / "Resources").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(entry.icon, contents / "Resources" / "icon.png")
        # plistlib gives bytes; written as a text file, an Info.plist has to be a str.
        # No LSBackgroundOnly: the bundle starts a game through the launcher, and the game
        # has to be allowed its own windows.
        _write(contents / "Info.plist", plistlib.dumps({
            "CFBundleName": entry.title, "CFBundleDisplayName": entry.title,
            "CFBundleExecutable": entry.named, "CFBundleIdentifier": f"tech.blackmetal.{entry.slug}",
            "CFBundlePackageType": "APPL", "CFBundleVersion": "1",
            "CFBundleIconFile": "icon" if entry.icon else ""}, fmt=plistlib.FMT_XML).decode("utf-8"))
        return root

    # -- Windows ---------------------------------------------------------------
    def _windows(self, entry):
        link = self.apps / f"{entry.title}.lnk"
        script = (
            "$s = (New-Object -ComObject WScript.Shell).CreateShortcut('%s'); "
            "$s.TargetPath = '%s'; $s.Arguments = '%s'; $s.Description = '%s'; "
            "$s.IconLocation = '%s'; $s.Save()" % (
                _ps(str(link)), _ps(entry.argv[0]), _ps(" ".join(_win(a) for a in entry.argv[1:])),
                _ps(entry.comment), _ps(str(entry.icon or entry.argv[0]))))
        # quoted to pass to PowerShell
        ok = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True).returncode == 0
        if not ok:
            return None
        if entry.uninstall:
            import winreg
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{UNINSTALL}\\{entry.named}") as key:
                winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, entry.title)
                winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, "BLACKMETAL")
                winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(entry.icon or entry.argv[0]))
                winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ,
                                  subprocess.list2cmdline(list(entry.uninstall)))
        return link

    def _write_entry(self, entry):
        if not entry.argv:
            return None
        return {"linux": self._linux, "macos": self._macos, "windows": self._windows}[self.system](entry)

    def _remove(self, slug, path):
        path = Path(path)
        if path.suffix == ".app":
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
        (self.home / "icons" / f"{slug}.png").unlink(missing_ok=True)
        if self.system == "windows":
            import winreg
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, f"{UNINSTALL}\\blackmetal-{slug}")
            except OSError:
                pass

    def _copy_icon(self, entry):
        if not entry.icon:
            return None
        icon = self.home / "icons" / f"{entry.slug}.png"
        icon.parent.mkdir(parents=True, exist_ok=True)
        if Path(entry.icon).resolve() != icon.resolve():
            shutil.copyfile(entry.icon, icon)
        return icon


def default_apps_dir():
    """The folder the OS reads its per-user application entries from."""
    if _platform.WINDOWS:
        base = os.environ.get("APPDATA") or Path.home() / "AppData/Roaming"
        return Path(base) / "Microsoft/Windows/Start Menu/Programs"
    if _platform.MACOS:
        return Path.home() / "Applications"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"


def _sh(arg):
    return "'" + str(arg).replace("'", "'\\''") + "'"


def _ps(text):
    return str(text).replace("'", "''")


def _win(arg):
    arg = str(arg)
    return f'"{arg}"' if " " in arg and not arg.startswith('"') else arg
