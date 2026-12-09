#!/bin/sh
# Build the launcher as a standalone program with PyInstaller, then package it:
#
#   ./pack.sh windows-x86_64 | linux-x86_64 | linux-arm64 | macos-x86_64 | macos-arm64
#
# The result is dist/blackmetal-launcher-<target>.zip (Windows, macOS) or .tar.gz (Linux):
# the program with Python and Qt inside, so nothing has to be installed to run it.
# PyInstaller has to be available (`pip install pyinstaller`); PySide6 is the launcher's own.
set -eu
cd "$(dirname "$0")"
target="${1:?usage: pack.sh <system>-<arch>}"
name=blackmetal-launcher
out="dist/$name-$target"

# What the launcher reads beside its code goes where blackmetal expects it, next to the package.
# The Qt parts it never uses are left out: they are most of a PySide6 install.
pyinstaller --noconfirm --clean --onedir --windowed --name "$name" \
  --add-data "games.json:." --add-data "fonts:fonts" --add-data "assets:assets" \
  --collect-submodules blackmetal \
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets \
  --exclude-module PySide6.QtWebEngineQuick --exclude-module PySide6.QtWebChannel \
  --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQuickWidgets \
  --exclude-module PySide6.QtQuick3D --exclude-module PySide6.QtQml \
  --exclude-module PySide6.Qt3DCore --exclude-module PySide6.Qt3DRender \
  --exclude-module PySide6.Qt3DInput --exclude-module PySide6.Qt3DLogic \
  --exclude-module PySide6.Qt3DAnimation --exclude-module PySide6.Qt3DExtras \
  --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtCharts \
  --exclude-module PySide6.QtDataVisualization --exclude-module PySide6.QtPdf \
  --exclude-module PySide6.QtSql --exclude-module PySide6.QtTest --exclude-module PySide6.QtNetwork \
  --exclude-module tkinter --exclude-module unittest --exclude-module test \
  launcher.py >/dev/null

rm -rf "$out" "$out.zip" "$out.tar.gz"
case "$target" in
  # python is the one PyInstaller runs under and is on every runner; `zip` is not (Windows).
  # The folder goes in the archive, like the Linux one, so unzipping never spills into the cwd.
  windows-*) (cd dist && python -c "import shutil; shutil.make_archive('$name-$target', 'zip', '.', '$name')") ;;
  # PyInstaller makes the bundle itself on macOS.
  macos-*) ditto -c -k --keepParent "dist/$name.app" "$out.zip" ;;
  linux-*) (cd dist && tar -czf "../$out.tar.gz" -- "$name") ;;
  *) echo "pack.sh: unknown target $target" >&2; exit 2 ;;
esac
rm -rf "dist/$name" "dist/$name.app" "build"
echo "dist/$(basename "$out").$(
  case "$target" in windows-*|macos-*) echo zip ;; *) echo tar.gz ;; esac)"
