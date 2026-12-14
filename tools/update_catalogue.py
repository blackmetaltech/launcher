#!/usr/bin/env python3
"""Bring games.json up to date with each game's latest GitHub release.

    python3 tools/update_catalogue.py [--org blackmetaltech] [--check]

For every game with `builds`, the latest release of github.com/<org>/<slug> is read. A build whose
file is in that release moves to it: the file name is the old one with the old version replaced by
the new (`GRID-v1.19.0-linux.tar.gz` -> `GRID-v1.20.0-linux.tar.gz`; a name with no version stays),
and size and SHA-256 come from GitHub's own digest of the asset or, failing that, the release's
`SHA256SUMS`. `exec` is kept. A build whose file is not in the release is left as it was, and said
so. `--check` changes nothing and exits 1 when something is out of date. Set GITHUB_TOKEN to avoid
the anonymous rate limit.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent


def api(url):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "blackmetal-catalogue"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    with urlopen(Request(url, headers=headers), timeout=30) as r:
        return r.read()


def checksums(release, fetch=lambda u: api(u)):
    """{file name: sha256} from the release's SHA256SUMS asset, or {}."""
    for a in release.get("assets", []):
        if a["name"].upper().startswith("SHA256SUMS"):
            text = fetch(a["browser_download_url"]).decode()
            return {m.group(2).lstrip("*"): m.group(1).lower() for m in re.finditer(r"^([0-9a-fA-F]{64})\s+(\S+)$", text, re.M)}
    return {}


def update_game(entry, release, sums=None):
    """The entry moved to `release` (a GitHub release dict); returns (entry, notes)."""
    notes = []
    version = release["tag_name"].lstrip("v")
    assets = {a["name"]: a for a in release.get("assets", [])}
    sums = sums or {}
    for target, build in (entry.get("builds") or {}).items():
        old_name = build["url"].rsplit("/", 1)[-1]
        new_name = old_name.replace(str(build["version"]), version)
        asset = assets.get(new_name)
        if asset is None:
            if build["version"] != version:
                notes.append(f"{entry['slug']} {target}: {new_name} is not in {release['tag_name']}; kept at {build['version']}")
            continue
        digest = (asset.get("digest") or "").removeprefix("sha256:") or sums.get(new_name, "")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            notes.append(f"{entry['slug']} {target}: no checksum for {new_name}; kept at {build['version']}")
            continue
        build.update(version=version, url=asset["browser_download_url"], size=asset["size"], sha256=digest)
    return entry, notes


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--org", default="blackmetaltech")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--file", default=str(ROOT / "games.json"))
    args = ap.parse_args(argv)
    path = Path(args.file)
    data = json.loads(path.read_text())
    before = json.dumps(data, sort_keys=True)
    for entry in data["games"]:
        if not entry.get("builds"):
            continue
        try:
            release = json.loads(api(f"https://api.github.com/repos/{args.org}/{entry['slug']}/releases/latest"))
        except Exception as e:
            print(f"{entry['slug']}: no release read ({e})", file=sys.stderr)
            continue
        _, notes = update_game(entry, release, checksums(release))
        for n in notes:
            print(n, file=sys.stderr)
    changed = json.dumps(data, sort_keys=True) != before
    if changed and not args.check:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print("games.json " + ("changed" if changed else "is up to date"))
    return 1 if changed and args.check else 0


if __name__ == "__main__":
    sys.exit(main())
