"""The machine the launcher runs on: its target, and where it keeps its files."""
import os
import platform as _platform
import sys
from pathlib import Path

from . import NAME

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")

SYSTEMS = {"win32": "windows", "cygwin": "windows", "darwin": "macos", "linux": "linux"}
ARCHES = {"amd64": "x86_64", "x86_64": "x86_64", "x64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}
TARGETS = tuple(f"{s}-{a}" for s in ("windows", "macos", "linux") for a in ("x86_64", "arm64"))


def target(system=None, machine=None):
    """`<system>-<arch>`, e.g. 'linux-x86_64', 'macos-arm64', 'windows-arm64': the key a catalogue
    lists its builds under. Spelt the same on every OS, whatever each one calls the architecture."""
    system = system or sys.platform
    system = SYSTEMS.get(system, system.split("-")[0])
    machine = machine or _platform.machine()
    machine = ARCHES.get(machine.lower(), machine.lower())
    return f"{system}-{machine}"


def default_home():
    """Where the launcher keeps its library, downloads, covers, logs and OS entries, by OS convention."""
    if WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif MACOS:
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / NAME


def home():
    """The launcher's folder; BLACKMETAL_HOME moves it (tests, portable installs)."""
    return Path(os.environ.get("BLACKMETAL_HOME") or default_home())


def exe(name):
    """An executable's file name on this OS."""
    return f"{name}.exe" if WINDOWS else name
