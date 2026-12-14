#!/usr/bin/env bash
# kit/sync.sh GAME_REPO...: copy the shared addon into each game's godot project (godot/addons/blackmetal) and make sure its
# project.godot has the BM autoload. Run after changing anything under kit/addons/blackmetal; the games vendor a copy because
# an exported game must carry its own files. `kit/sync.sh --check GAME_REPO...` only reports whether a copy is current.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
check=0; [ "${1:-}" = "--check" ] && { check=1; shift; }
rc=0
for repo in "$@"; do
  proj=$(ls -d "$repo"/godot 2>/dev/null || true); [ -n "$proj" ] || { echo "$repo: no godot/ folder" >&2; rc=1; continue; }
  dest="$proj/addons/blackmetal"
  if [ $check = 1 ]; then
    diff -rq -x '*.uid' "$here/addons/blackmetal" "$dest" >/dev/null 2>&1 && echo "$repo: current" || { echo "$repo: OUT OF DATE"; rc=1; }
    continue
  fi
  mkdir -p "$proj/addons"; rm -rf "$dest"; cp -r "$here/addons/blackmetal" "$dest"
  grep -q '^BM=' "$proj/project.godot" || python3 - "$proj/project.godot" <<'P'
import sys,re
p=sys.argv[1]; s=open(p).read()
line='BM="*res://addons/blackmetal/bm.gd"\n'
if re.search(r'^\[autoload\]\s*$',s,re.M): s=re.sub(r'(^\[autoload\]\s*\n)',r'\1'+line,s,count=1,flags=re.M)
else: s=s.replace('\n[display]','\n[autoload]\n\n'+line+'\n[display]',1) if '\n[display]' in s else s+'\n[autoload]\n\n'+line
open(p,'w').write(s)
P
  echo "$repo: synced"
done
exit $rc
