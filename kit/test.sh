#!/usr/bin/env bash
# kit/test.sh: run the kit's tests in a throwaway project. Needs `godot` (4.4 or later) on PATH or in GODOT.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/addons"
cp -r "$here/addons/blackmetal" "$tmp/addons/"
mkdir -p "$tmp/tests" && cp "$here/tests/bm_test.gd" "$tmp/tests/"
mkdir -p "$tmp/tests" && cp "$here/tests/bm_test.gd" "$tmp/tests/"
cat > "$tmp/project.godot" <<P
config_version=5
[application]
config/name="KITTEST"
config/version="1.2.3"
run/main_scene=""
[autoload]
BM="*res://addons/blackmetal/bm.gd"
P
GODOT=${GODOT:-godot}
HOME="$tmp/home" XDG_DATA_HOME="$tmp/data" "$GODOT" --headless --path "$tmp" --import >/dev/null 2>&1 || true
HOME="$tmp/home" XDG_DATA_HOME="$tmp/data" "$GODOT" --headless --path "$tmp" -s res://tests/bm_test.gd -- --bm-quality=low --bm-vsync=0 --bm-scale=0.75 2>&1 | grep -v "^Godot Engine\|^$\|len == 0\|^   at: "
exit ${PIPESTATUS[0]}
