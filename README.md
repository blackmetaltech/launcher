# COBANANA launcher

A small desktop window that lists the games in this folder and starts them. For this machine only.

## Run

```
python3 launcher/launcher.py
```

or `launcher/cobanana-launcher` from anywhere. `launcher/Makefile` has the rest:

```
make -C launcher run       # start it
make -C launcher test      # run the tests
make -C launcher shot      # start it, save a screenshot to /tmp/opencode/launcher-shots/after.png, close it
make -C launcher install   # put it in the application menu
make -C launcher clean     # remove launcher/logs/
```

`shot` takes `SHOT=<file> SHOT_W=<width> SHOT_H=<height>`.

## What it does

- A dark window with a card per game: the game's own art as the cover, its accent colour, what it
  teaches, the git branch checked out, whether there are uncommitted
  changes, and a short note on where the game stands.
- **Play** runs `make run` in that game's folder, so it starts whatever is checked out there.
  The first start builds the sidecar if it is missing, which can take a minute.
- **Stop** ends the game: `make`, the shell, Godot and the sidecar Godot started.
- **Log** opens `launcher/logs/<slug>.log` (the output of the last start).
- **Folder** opens the game's folder.
- **Fresh save** starts the game with an empty, separate save and leaves your own save alone.
  It exists for SPIKE (`make play-fresh`), GRID and CIRCUITS (`make run SAVE=fresh`). LOADPATH,
  EQUILIBRIUM, LENSCRAFT and GIGAWATT have no such option and run against your real save.
- **Worktree variants** (switch, top right) hides or shows the extra worktree folders (EQUILIBRIUM v0.14, the
  CIRCUITS wires branch, the LOADPATH 3D look branch).

It touches no game repo. Its only output is `launcher/logs/`.

How each game starts:

| Game | Folder | Play | Fresh save |
|---|---|---|---|
| GIGAWATT | `ai-factory` | `sh godot/run.sh` (from source) | none |
| SPIKE | `spikes` | `make play` (the exported build in `build/export/linux`) | `make play-fresh` |
| GRID, LOADPATH, EQUILIBRIUM, CIRCUITS, LENSCRAFT | same name | `make run` | GRID, CIRCUITS: `SAVE=fresh` |

## The list of games

`launcher/games.json`: title, what it teaches, the folder, an accent colour, a note, the commands
for Play and Fresh save, and a list of candidate cover images (relative to the game folder; the first
one that exists is used). Add a game by adding an entry. The branch is read live from each
folder; the notes are hand-written.

## Limits

- It does not see a game that was started outside the launcher.
- SPIKE plays the exported build, which is only as new as the last export (2026-11-30).
- Stop only ends the sidecar that the game it started itself launched. A sidecar another session
  started for the same game is left alone.
- The notes in `games.json` go stale; they were written on 2026-12-05.

## Tests

```
cd launcher && python3 -m unittest test_launcher
```

Covers the config, branch detection, fresh-save detection, starting, and stopping (including a
sidecar that escapes the process group, and leaving another session's sidecar alone). The window itself is not covered by tests.
