"""The catalogue: which games there are, what they look like, and where each OS gets its build.

A manifest is JSON:

    {"schema": 2, "games": [
        {"slug": "grid", "title": "GRID", "accent": "#f2b705",
         "note": "Two lines at most.", "teaches": "Power systems",
         "cover": ["covers/grid.jpg"],            # relative to the manifest; or http(s) URLs
         "builds": {"linux-x86_64": {"version": "1.19.0", "url": "grid-1.19.0-linux.zip",
                                     "size": 12345678, "sha256": "<64 hex>",
                                     "exec": ["grid"]}}}]}

`exec` is the command to start the installed game, relative to its install folder. A game with
`path` instead of `builds` lives in that folder already (source checkouts on a development
machine); it is listed only while the folder exists.

Covers and `url` are resolved against the manifest's own location, so a manifest works from a
file and from a web address alike.
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from . import NAME, VERSION
from . import platform as _platform

SCHEMA = 2
PACK = Path(__file__).resolve().parent.parent  # the launcher folder, one above the package
BUNDLED_MANIFEST = PACK / "games.json"
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
COLOUR = re.compile(r"^#[0-9a-f]{6}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
USER_AGENT = f"{NAME}-launcher/{VERSION}"


class ManifestError(ValueError):
    """A manifest the launcher refuses to read; the message says which entry and why."""


@dataclass(frozen=True)
class Build:
    """One game, built for one target."""
    version: str
    url: str
    exec: tuple
    size: int = 0
    sha256: str = ""

    @classmethod
    def parse(cls, data, base, where):
        for key in ("version", "url", "sha256", "exec"):
            if not data.get(key):
                raise ManifestError(f"{where}: a build needs {key}")
        if not SHA256.match(data["sha256"]):
            raise ManifestError(f"{where}: sha256 must be 64 hex digits")
        return cls(str(data["version"]), urljoin(base, data["url"]), tuple(data["exec"]),
                   int(data.get("size") or 0), data["sha256"].lower())


@dataclass(frozen=True)
class Game:
    slug: str
    title: str
    accent: str
    teaches: str = ""
    note: str = ""
    cover: tuple = ()  # picture files or URLs; the first one that loads is shown
    path: str = ""  # set for a game that lives in a folder already
    exec: tuple = ()  # its start command, relative to `path`
    builds: dict = field(default_factory=dict)  # target -> Build

    def build(self, target=None):
        """The build for this machine, or None when the game is not released for it."""
        return self.builds.get(target or _platform.target())


def parse_game(entry, base=""):
    where = entry.get("slug", "?")
    for key in ("slug", "title", "accent"):
        if not entry.get(key):
            raise ManifestError(f"{where}: {key} is missing")
    if not SLUG.match(entry["slug"]):
        raise ManifestError(f"{where}: slug is lower-case letters, digits and dashes")
    if not COLOUR.match(entry["accent"]):
        raise ManifestError(f"{where}: accent must be #rrggbb")
    builds = {}
    for key, data in (entry.get("builds") or {}).items():
        system, _, arch = key.partition("-")
        builds[_platform.target(system, arch)] = Build.parse(data, base, f"{where} {key}")
    if not builds and not entry.get("path"):
        raise ManifestError(f"{where}: neither builds nor path")
    return Game(
        slug=entry["slug"], title=entry["title"], accent=entry["accent"],
        teaches=entry.get("teaches", ""), note=entry.get("note", ""),
        cover=tuple(_locate(c, base) for c in entry.get("cover") or ()),
        path=str(Path(base) / entry["path"]) if entry.get("path") and base else entry.get("path", ""),
        exec=tuple(entry.get("exec") or ()), builds=builds)


def _locate(ref, base):
    """A cover reference against the manifest's location: a URL stays a URL, a path becomes absolute."""
    if urlparse(ref).scheme in ("http", "https") or not base:
        return ref
    if urlparse(base).scheme in ("http", "https"):
        return urljoin(base, ref)
    return str(Path(base) / ref)


def parse_manifest(text, base=""):
    """`base` is the manifest's own URL or folder, for what its entries refer to."""
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ManifestError(f"not JSON: {e}") from None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ManifestError(f"schema must be {SCHEMA}")
    games = [parse_game(e, base) for e in data.get("games", [])]
    slugs = [g.slug for g in games]
    if len(slugs) != len(set(slugs)):
        raise ManifestError("a slug is listed twice")
    return games


def load_manifest(path=BUNDLED_MANIFEST):
    return parse_manifest(Path(path).read_text(), str(Path(path).resolve().parent))


def fetch_manifest(url, timeout=20):
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=timeout) as response:
        return parse_manifest(response.read(), response.geturl() or url)


def merge(*catalogues):
    """One catalogue out of several, first one last: a later listing replaces an earlier game."""
    by_slug = {}
    for games in catalogues:
        by_slug.update({g.slug: g for g in games})
    return list(by_slug.values())


def listed(games):
    """The games to show: a game that lives in a folder is dropped when the folder is gone."""
    return [g for g in games if not g.path or Path(g.path).is_dir()]
