# BLACKMETAL kit

One Godot addon, `addons/blackmetal`, shared by every BLACKMETAL game. Each game carries a copy (an
exported game has to carry its own files); `sync.sh` keeps the copies equal, `test.sh` tests the
original under a real Godot.

| Part | What it does |
|---|---|
| `bm.gd` (autoload `BM`) | reads what the launcher says (`--bm-*` arguments, `BLACKMETAL_PROFILE`), applies it before the game's own settings load; heals and snapshots saves; shows the launch screen |
| `bm_save.gd` (`BmSave`) | atomic writes, backups, healing of damaged files, verified snapshots, export/import of the whole save set as one `.bmsave` |
| `bm_splash.gd` (`BmSplash`) | the studio's launch screen (the logo as banner, the game's name in the site's faces, skip on any key or touch; laid out for phones and ultra-wide). It carries Latin subsets of Cormorant Garamond and Alegreya Sans (OFL, licences beside them) |
| `bm_saves_panel.gd` (`BmSavesPanel`) | the menu panel: Export, Import, snapshots to go back to |

## Putting it in a game

```
kit/sync.sh path/to/game      # copies the addon, adds  BM="*res://addons/blackmetal/bm.gd"  to project.godot
```

then give the game's pause or settings menu a button: `BmSavesPanel.open(self)`.

## What a game gets from the launcher

Godot's own options come first (`--gpu-index`, `--rendering-method`, `--resolution`, `--fullscreen`), then after `--`:
`--bm-quality=low|medium|high|ultra --bm-scale=0.75 --bm-msaa=0|2|4|8 --bm-shadows=off|low|high|ultra --bm-vsync=0|1 --bm-fps=N`.
`BM.settings` holds them; `BM.profile` holds the launcher's whole profile file (the machine's GPUs, memory, screens).
`BLACKMETAL_SAVE_DIR` is where snapshots are also copied, outside the game's own data folder.
A player's choice made inside the game is applied after this and wins.

## Test runs

`BM` does nothing when `--headless`, or when `CB_SMOKE`, `CB_NOSAVE`, `CB_FLOW`, `SP_NOAUTOSAVE`, `SP_SMOKE` or `BM_NOSAVE`
is set (`BM_FORCE=1` overrides). `--bm-nosplash` / `BM_NOSPLASH=1` hide the launch screen; `BM_REDUCE_MOTION=1` makes it a still.
