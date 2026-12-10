# Changelog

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
