# Changelog

## 0.2.0 - unreleased

- **Updates work.** The catalogue was read from an address that never existed and the start-up
  check was off, so no UPDATE ever showed. It is now read from the repository's own `games.json`
  (then from blackmetal.tech), at every start; the last one read is kept for a start with no
  network. `tools/update_catalogue.py` and a workflow keep `games.json` in step with the games'
  releases.
- **Launch options.** The launcher finds the graphics cards, memory and screens, and starts each
  game with what suits them: card (`--gpu-index`, and the driver's own switch on two-card
  laptops), resolution, window mode, renderer, quality, vsync. Per game, in F2 or the ... menu;
  "Auto" follows the machine. See `blackmetal/launchopts.py` for the contract games read.
- **Saves outlive the game.** Each game is given `BLACKMETAL_SAVE_DIR`, a folder that survives
  updates and reinstalls.
- **Assistant** (F3 or the ... menu): with your own API key (Anthropic, OpenAI or any compatible
  server), ask in words for new colours, for a game to be added from its releases page, or for a
  plugin. Every change is shown and approved by you first, is undoable, and a start that crashes
  turns changes off (`--safe-mode` too). Single-file games (AppImage, .exe) install now.

## 0.1.0 - 2026-12-10

- New look: one painted window for the whole launcher. The picture of the selected game fills
  the window and changes with a short fade; the games sit in a row of tiles below it.
- Keys: Left and Right move along a row, Up and Down between the top bar, the buttons and the
  rail, Enter or Space acts, Esc goes back, F5 checks for updates. Motion can be full, reduced
  or off (`--motion`, or the system's setting).
- A fresh install lists all seven games. Five can be installed from here; LOADPATH and LENSCRAFT
  say no build yet. Six games have a full-size picture, shipped inside the launcher.
- Install and update show progress in the window, with the buttons beside Play.
- Fixed the macOS and Windows builds: the macOS menu entries failed to write, and the Windows
  archive could not be made.
- Each release now carries a `SHA256SUMS` file, and publishes the archives that were built even
  when one system's build failed.
