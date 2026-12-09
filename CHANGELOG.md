# Changelog

## Unreleased

- New look: one painted window for the whole launcher. The picture of the selected game fills
  the window and changes with a short fade; the games sit in a row of tiles along the bottom.
- Keyboard and gamepad: arrows and Enter move through the games and start one. Motion can be
  full, reduced or off (`--motion`, or the system's setting).
- Install and update show progress in the window, with the buttons beside Play.
- Fixed the macOS and Windows builds: the macOS menu entries failed to write, and the Windows
  archive could not be made.
- Each release now carries a `SHA256SUMS` file, and publishes the archives that were built even
  when one system's build failed.
