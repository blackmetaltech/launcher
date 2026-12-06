# BLACKMETAL launcher

A small desktop window that lists the games in this folder and starts them. For this machine only.

## Run

```
python3 launcher/launcher.py
```

or `launcher/blackmetal-launcher` from anywhere. `launcher/Makefile` has the rest:

```
make -C launcher run       # start it
make -C launcher test      # run the tests
make -C launcher shot      # start it, save a screenshot to /tmp/opencode/launcher-shots/after.png, close it
make -C launcher install   # put blackmetal-launcher.desktop in the application menu
make -C launcher clean     # remove launcher/logs/
```

`shot` takes `SHOT=<file> SHOT_W=<width> SHOT_H=<height>`.

## What it does

- A dark window like a console game library. One tile per game, always 384 x 420 px whatever the
  window size: the game's own art across the top with the title on it, what it teaches, the git
  branch checked out, whether there are uncommitted changes, and a short note on where the game
  stands. The window adds or removes tiles per row to fit and keeps them centred; it never gets
  narrower than two tiles.
- Each game's accent colour fills its Play button and glows around the tile: a little all the time,
  strongly under the pointer, and pulsing while the game runs. The window's background carries a
  faint pool of each game's colour behind its tile.
- **Play** runs `make run` in that game's folder, so it starts whatever is checked out there.
  The first start builds the sidecar if it is missing, which can take a minute.
- **Stop** ends the game: `make`, the shell, Godot and the sidecar Godot started.
- **Log** opens `launcher/logs/<slug>.log` (the output of the last start).
- **Folder** opens the game's folder.
- Every game runs against your real save. (There is no "fresh save" option any more; GRID and
  CIRCUITS can still be started by hand with `make run SAVE=fresh`, SPIKE with `make play-fresh`.)
- **Worktree variants** (switch, top right) hides or shows the second shelf, "Worktree variants": the
  extra worktree folders (EQUILIBRIUM v0.14, the CIRCUITS wires branch, the LOADPATH 3D look
  branch), in the same tile size as the games.

It touches no game repo. Its only output is `launcher/logs/`.

How each game starts:

| Game | Folder | Play |
|---|---|---|
| GIGAWATT | `ai-factory` | `sh godot/run.sh` (from source) |
| SPIKE | `spikes` | `make play` (the exported build in `build/export/linux`) |
| GRID, LOADPATH, EQUILIBRIUM, CIRCUITS, LENSCRAFT | same name | `make run` |

## The list of games

`launcher/games.json`: title, what it teaches, the folder, an accent colour, a note, the command
for Play, and a list of candidate cover images (relative to the game folder; the first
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
make -C launcher test      # or: cd launcher && python3 -m unittest test_launcher
```

Covers the config, branch detection, starting, and stopping (including a
sidecar that escapes the process group, and leaving another session's sidecar alone). The look is
covered too: tiles per row and readable ink colours; the tile keeps 384 x 420 with its content
inside it for every game; and the real window (sections, the variants switch, the two-tile floor,
rows that follow the window width, centring). The window tests open the launcher's window on screen
for about ten seconds and are skipped without a display.

`make shot` gives a screenshot of the window (default 1240 x 880; that is the size of the X window,
which includes an invisible 55 px shadow on each side).
