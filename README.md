# BLACKMETAL launcher

Installs, updates, registers and starts the BLACKMETAL engineering games on Windows, macOS and
Linux, Intel and ARM. One window, one tile per game.

## Install

Download the launcher for your system from the [releases](https://github.com/blackmetaltech/launcher/releases)
and run it; Python and Qt are inside it, nothing has to be installed.

| System | File |
|---|---|
| Windows, Intel or ARM | `blackmetal-launcher-windows-x86_64.zip`: unzip anywhere, run `blackmetal-launcher\blackmetal-launcher.exe` |
| macOS, Apple silicon | `blackmetal-launcher-macos-arm64.zip`: unzip, drag to Applications |
| macOS, Intel | `blackmetal-launcher-macos-x86_64.zip` |
| Linux, Intel and AMD | `blackmetal-launcher-linux-x86_64.tar.gz`: unpack, run `blackmetal-launcher/blackmetal-launcher` |
| Linux, ARM64 | `blackmetal-launcher-linux-arm64.tar.gz` |

## Run from source

Needs Python 3.10+ and PySide6 (`pip install -r launcher/requirements.txt`).

```
python3 launcher/launcher.py
```

or `launcher/blackmetal-launcher` from anywhere. `launcher/Makefile` has the rest:

```
make -C launcher run       # start it
make -C launcher test      # run the tests
make -C launcher shot      # start it, save a screenshot to $TMPDIR/blackmetal-launcher-shots/after.png, close it
make -C launcher install   # put the launcher and its games in the application menu
make -C launcher clean     # remove the Python caches
```

`shot` takes `SHOT=<file> SHOT_W=<width> SHOT_H=<height>`. It runs on a throwaway library, so a
screenshot never touches the real one.

## What it does

- **Downloads and installs games.** A game that is released for this machine and not installed
  shows **INSTALL**; the launcher fetches the release for its system and architecture, checks it
  against the catalogue's SHA-256, unpacks it and puts it in place all at once. An interrupted
  download continues where it stopped.
- **Updates them.** When the catalogue lists a newer version than the one installed, the tile
  says so and shows **UPDATE** beside **PLAY** (the old release still plays until then). The new
  release replaces the old files whole. **CHECK FOR UPDATES** (top right) re-reads the catalogue.
- **Games installed by hand.** **ADD GAME** takes the game's folder; the launcher fills in a name
  and a start command, both of which can be changed. Nothing is copied or moved: the launcher
  only remembers the folder. Its files are never deleted, by anything, including uninstall.
- **Tells the operating system.** Every installed game, and the launcher itself, is registered
  with the OS and removed again when it is gone, so the games turn up in the applications menu
  and in search like any other application:

  | OS | What is written |
  |---|---|
  | Linux | a `.desktop` entry per game in `$XDG_DATA_HOME/applications`, with its own icon |
  | macOS | an `.app` bundle per game in `~/Applications`, holding a script that starts the game |
  | Windows | a shortcut per game in the Start Menu; a downloaded game also gets an entry under
    Programs and Features, whose uninstaller runs through the launcher |

  The entries start the game through the launcher (`--run <slug>`), so a game starts the same
  way from the menu as from the window.
- It looks like blackmetal.tech: black, off-white type, hairline rules, the site's wordmark in
  the header. The site's two typefaces (Cormorant Garamond for the game names, Alegreya Sans
  for the rest) ship in `launcher/fonts` under the SIL Open Font License and are registered for
  the launcher's own process; nothing is installed on the machine.
- One tile per game, always 384 x 420 px whatever the window size: the game's name, its art whole,
  one line of fact (running, version, update available, added by hand...) and a short note. The
  window adds or removes tiles per row to fit and keeps the rows centred; it never gets narrower
  than two tiles.
- **PLAY** starts the installed game. **STOP** ends it and everything it started. **LOG** opens
  the output of the last start. **OPEN** opens the game's folder. **\u22ef** offers *Uninstall* for a
  downloaded game, *Forget this game* for one added by hand.

It touches no game repository.

## Launch options and the assistant

- **Launch options** (F2, or the ... menu of a tile): the launcher looks at the graphics cards,
  memory and screens, picks what suits them (the better card, the screen's own resolution, a quality
  tier, vsync) and starts every game with it. Per game you can fix the card, resolution, window mode,
  quality and vsync; "Auto" follows the machine. Games get Godot's own options (`--gpu-index`,
  `--rendering-method`, `--resolution`, `--fullscreen`) plus `--bm-*` after `--`, the driver's switch
  for a second card on Linux, and `BLACKMETAL_PROFILE` / `BLACKMETAL_SAVE_DIR` in the environment. The
  contract is written down in `blackmetal/launchopts.py`; the games read it with `kit/`.
- **Assistant** (F3, or the ... menu): put your own API key in (Anthropic, OpenAI, or any
  compatible server) and ask in words: *make it dark blue*, *add SuperTux from its GitHub releases*,
  *find me a free city-builder for Linux and install it*. The assistant may read web pages and
  GitHub releases; it only **proposes**. Each change (colours, a game entry, a plugin) is shown
  to you in full, applied only when you approve it, and can be undone from the same window.
  Downloads without a published checksum are marked as unverifiable. If the launcher fails to
  start after a change, the next start turns all changes off (`--safe-mode` does it on request).
  Your key is kept in `llm.json` in the launcher's folder, readable by you only.
- **Catalogue and updates.** `games.json` in this repository is what every launcher reads at start
  (blackmetal.tech/launcher/games.json is the mirror). `tools/update_catalogue.py`, run by the
  `Catalogue` workflow every six hours, moves it to each game's latest GitHub release; a game's
  release workflow may send `repository_dispatch` `game-released` to do it at once.

## kit/

The Godot addon every game carries: saves that cannot be lost (atomic writes, backups, healing,
snapshots, export/import of everything as one `.bmsave`), the launch contract above, and the launch
screen with the studio's banner. `kit/sync.sh GAME` installs it, `kit/test.sh` tests it under a real
Godot. See `kit/README.md`.

## The catalogue

`launcher/games.json` lists the games shipped with the launcher. On start the launcher also reads
the published catalogue, `https://blackmetal.tech/launcher/games.json` (override with
`BLACKMETAL_MANIFEST` or `--manifest`); a game listed there replaces the shipped listing. A
catalogue entry with a build looks like this:

```json
{"slug": "grid", "title": "GRID", "accent": "#f2b705",
 "teaches": "Power systems: AC circuits, transformers, load flow, protection",
 "note": "v1.19.0 released.",
 "cover": ["covers/grid.jpg"],
 "builds": {
   "linux-x86_64":  {"version": "1.19.0", "url": "grid-1.19.0-linux-x86_64.zip",
                     "sha256": "<64 hex digits>", "exec": ["grid"]},
   "linux-arm64":   {"version": "1.19.0", "url": "grid-1.19.0-linux-arm64.zip", "...": "..."},
   "macos-x86_64":  {"version": "1.19.0", "url": "grid-1.19.0-macos.zip", "...": "..."},
   "macos-arm64":   {"version": "1.19.0", "url": "grid-1.19.0-macos-arm64.zip", "...": "..."},
   "windows-x86_64": {"version": "1.19.0", "url": "grid-1.19.0-win64.zip", "...": "..."},
   "windows-arm64":  {"version": "1.19.0", "url": "grid-1.19.0-win-arm64.zip", "...": "..."}}}
```

- `builds` is keyed by `<system>-<arch>`: `linux`, `macos` or `windows`, then `x86_64` or `arm64`.
  A game with no build for the machine it runs on says so on its tile.
- `url` and `cover` are relative to the catalogue's own location, so one manifest works from a
  file and from a web address.
- A release is a zip or tar archive (`zip`, `tar.gz`, `tar.xz`). An archive holding a single
  folder installs as that folder's contents; a single `.app` bundle is left whole, and its
  `exec` is then `Grid.app/Contents/MacOS/Grid`.
- `exec` is the start command relative to the install folder. A program named without a path
  (`grid`, `run.sh`) is run from that folder, not looked up on PATH.
- `sha256` is required: a file that does not match is discarded.

An entry may instead have `path` (a folder relative to the catalogue) and `exec`, for a game that
lives in a folder already: the source checkouts on a development machine. Where that folder
exists the game is played from it; where it does not, the game is listed anyway, as a download when
it also has `builds` and as "no build yet" when it has none. The shipped `games.json` lists the
seven games that way, with the release assets of the five that have been released (GIGAWATT, SPIKE,
GRID, EQUILIBRIUM, CIRCUITS); LOADPATH and LENSCRAFT have none yet. A new release of a game is a
new `builds` entry in `games.json`.

### A game folder that describes itself

A game added by hand, or shipped in an archive, can carry a `blackmetal.json` beside its
executable, which the launcher reads:

```json
{"title": "GRID", "accent": "#f2b705", "note": "Power systems.",
 "cover": ["cover.png"], "exec": ["grid"]}
```

Without one, the launcher takes the folder's name, looks for a `cover.*` / `icon.*` picture, and
starts the first of `run`, `start`, `play`, `launch` it finds (`.sh` on Linux and macOS, `.exe`,
`.bat`, `.cmd` on Windows; a macOS `.app` bundle by its own `Info.plist`).

## The window

One painted stage: the selected game's picture, its liner notes and a rail of the other games. Games with a `hero` image in `games.json` (with an optional `focus` point, `[x, y]` from 0 to 1) get it full-bleed; the rest get their cover shown whole on a generated plate. A rail tile crops around `thumb` (`[x, y]`, or `"whole"` for a very wide picture; default: the hero's `focus`, else the middle).

Six games have a 3840 x 2160 `hero` (WebP in `assets/hero/`, shipped inside the launcher; the rail tile crops the same picture). LENSCRAFT has none yet and shows its cover whole on a generated plate. Over a light picture (SPIKE) the scrims go darker so the text stays readable.

Keys: Left/Right move along a row, Up/Down move between the top bar, the buttons and the rail, Enter or Space acts, Esc goes back to the rail, F5 checks for updates, Menu opens More.

Motion: `--motion full|reduced|off`, `BLACKMETAL_MOTION`, `BLACKMETAL_REDUCED_MOTION=1`, the `motion` setting in `settings.json`, then the OS preference (read on Linux only; the Windows and macOS branches are not run). `python3 launcher.py --bench` times paints; `make shot-offscreen` draws every state and size with `tools/shot.py`.

## Command line

```
python3 launcher.py                      the window
python3 launcher.py --run SLUG           start a game, no window (what the OS's menu entries call)
python3 launcher.py --add DIR [--title T] [--exec CMD]
                                         a game installed by hand
python3 launcher.py --uninstall SLUG      remove a downloaded game (one added by hand is forgotten, files kept)
python3 launcher.py --list                the games and their state
python3 launcher.py --register            rewrite the OS menu entries
```

`--home DIR` keeps the library somewhere else; so does `BLACKMETAL_HOME`.

## Building the binaries

`./pack.sh <system>-<arch>` packs the launcher with PyInstaller into `dist/` (`pip install
pyinstaller` first). GitHub Actions does this for all five targets on every push
(`.github/workflows/build.yml`). A `v*` tag publishes the archives that were built, with a
`SHA256SUMS` file, as a release, even when one build failed; "Re-run failed jobs" on that run
builds the missing archive and adds it to the same release.

## Where it keeps its files

One folder per OS; nothing else is written outside it, apart from the OS's own menu entries.

| OS | Folder |
|---|---|
| Linux | `~/.local/share/BLACKMETAL` (`$XDG_DATA_HOME`) |
| macOS | `~/Library/Application Support/BLACKMETAL` |
| Windows | `%LOCALAPPDATA%\BLACKMETAL` |

`library.json` is what is installed; `games/` the downloaded games; `downloads/` the archives;
`covers/`, `icons/`, `logs/` what they say. The worktree-variant shelf of the earlier launcher is
gone, with its entries.

## Limits

- Written and tested on Linux. The macOS and Windows branches (the `.app` bundle, the PowerShell
  shortcut, the uninstall registry entry, the job object that ends a game's whole process tree)
  are implemented but have not been run on those systems.
- The published catalogue's address is a placeholder until the manifest is hosted; until then the
  window says it could not read the catalogue and lists the shipped games.
- It does not see a game that was started outside the launcher.
- Stop ends what the game it started had started, found by parentage. A helper another session
  started for the same game is left alone.
- The notes in `games.json` go stale.

## Tests

```
make -C launcher test      # or: cd launcher && python3 -m unittest test_launcher
```

Covers the catalogue, the library and each tile's state, downloading (checksum, resume, unsafe
archives, replacing an update), the OS entries and their removal, starting and stopping (the
whole process tree, a helper that left the process group, another session's helper left alone),
the window's layout offscreen, and the install, update, uninstall and add-by-hand flows through
the controller against a local web server.
