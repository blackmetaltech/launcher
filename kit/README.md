# BLACKMETAL kit

One Godot addon, `addons/blackmetal`, shared by every BLACKMETAL game. Each game carries a copy (an
exported game has to carry its own files); `sync.sh` keeps the copies equal, `test.sh` tests the
original under a real Godot.

| Part | What it does |
|---|---|
| `bm.gd` (autoload `BM`) | reads what the launcher says (`--bm-*` arguments, `BLACKMETAL_PROFILE`), applies it before the game's own settings load; heals and snapshots saves; shows the launch screen |
| `bm_save.gd` (`BmSave`) | atomic writes, backups, healing of damaged files, verified snapshots, export/import of the whole save set as one `.bmsave` |
| `bm_splash.gd` (`BmSplash`) | the studio's launch screen (the logo as banner, the game's name in the site's faces, skip on any key or touch; laid out for phones and ultra-wide). It carries Latin subsets of Cormorant Garamond and Alegreya Sans (OFL, licences beside them) |
| `bm_saves_panel.gd` (`BmSavesPanel`) | the menu panel: Export, Import, snapshots to go back to; a sheet for a thumb on a phone |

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

## On phones and tablets

Android first, iOS second. The kit does its part by itself; a game has four things to do.

What the kit does:

| | |
|---|---|
| `BM.is_mobile()`, `BM.form()` | `true` on Android and iOS; `"phone"`, `"tablet"` (600 dp or more on the shorter side) or `"desktop"` |
| `BM.dp()` | viewport pixels in one dp, through whatever stretch the game uses: a touch target is `48 * BM.dp()` |
| `BM.safe_margins()` | `{left, top, right, bottom}` in viewport pixels: what the notch, the rounded corners and the system bars cover. All zero on a desktop. `BM.safe_rect()` is the viewport with them taken off |
| `BM.back_requested` | Android's Back, when no kit panel was open to take it. The kit never quits the game for it |
| `BM.focus_lost`, `BM.focus_gained` | the app went to the background and came back (focus out and pause are one event). After `focus_lost` the saves are snapshotted (`pause`, at most every 30 s), so an app killed in the background loses nothing that was written |
| `apply_profile` | on a phone or tablet: MSAA 2x at most, bilinear scaling instead of FSR2, any gpu choice ignored |
| `BmSplash` | keeps the card inside the safe area; type has a least size in dp; a phone on its side gets a larger banner |
| `BmSavesPanel` | a sheet inside the safe area on a phone, a card on a tablet; 48 dp buttons, scrolls, no "Open save folder". Esc, gamepad B and Back close it |

Export on a phone writes `user://bm/exports/<game>-saves-<date>.bmsave` first (on Android also a copy in
`Android/data/<package>/files/Documents`, which a computer sees over USB), then offers it to the system's "save to" picker
(`DisplayServer.file_dialog_show`, where the platform has `FEATURE_NATIVE_DIALOG_FILE`); the panel always shows the path of the
copy. Import opens the system's picker; without one, or when nothing is chosen, it lists the `.bmsave` files in
`user://bm/imports` (and that Documents folder) and says where to put one.

What a game must do:

1. **Back.** Set `application/config/quit_on_go_back=false` in project.godot, and connect `BM.back_requested` to what Back
   means on the screen that is up (close the menu, pause, ask before leaving):
   `BM.back_requested.connect(_on_back)`.
2. **Insets.** Keep the HUD and menus inside `BM.safe_margins()`; let backgrounds run under. With a full-rect `MarginContainer`
   as the HUD's root: `var m := BM.safe_margins()` then `add_theme_constant_override("margin_left", int(m.left))` and so on
   for the other three, again on the viewport's `size_changed` (a phone turns).
3. **Pause and save.** On `BM.focus_lost` pause the game and write its save at once (`BmSave.write_text` / `write_config`):
   the snapshot that follows can only hold what is on disk. Resume on `BM.focus_gained` or leave the pause menu up.
4. **Export settings.** iOS: switch on file sharing ("Supports opening documents in place" and iTunes file sharing) so the
   Files app shows `bm/exports` and `bm/imports`. Android: no storage permission is needed.

`BM_FORCE_MOBILE=1|phone|tablet` shows the phone layouts on a desktop; `BM_SAFE_AREA=left,top,right,bottom` (window pixels)
imitates a notch.

## Test runs

`BM` does nothing when `--headless`, or when `CB_SMOKE`, `CB_NOSAVE`, `CB_FLOW`, `SP_NOAUTOSAVE`, `SP_SMOKE` or `BM_NOSAVE`
is set (`BM_FORCE=1` overrides). `--bm-nosplash` / `BM_NOSPLASH=1` hide the launch screen; `BM_REDUCE_MOTION=1` makes it a still.
