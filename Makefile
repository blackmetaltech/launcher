# BLACKMETAL launcher: run, test, shot, install, clean. Works from any folder (`make -C launcher run`).
DIR := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
SHOTS ?= $(or $(TMPDIR),/tmp)/blackmetal-launcher-shots
SHOT ?= $(SHOTS)/after.png
SHOT_W ?= 1280
SHOT_H ?= 800
# A screenshot never touches the real library or application menu.
SHOT_STATE ?= $(SHOTS)/state

.PHONY: help run test shot shot-offscreen bench install clean

help:
	@echo "make run      start the launcher"
	@echo "make test     run the tests"
	@echo "make shot     start it, save a screenshot to $(SHOT), close it  (SHOT=..., SHOT_W=..., SHOT_H=...)"
	@echo "make shot-offscreen  draw every state and size with no window on any display, into $(SHOTS)/accept  (OUT=...)"
	@echo "make bench    time start-up, selection changes and pointer movement offscreen"
	@echo "make install  put the launcher and its games in the application menu"
	@echo "make clean    remove the Python caches"

run:
	cd "$(DIR)" && python3 launcher.py

test:
	cd "$(DIR)" && python3 -m unittest test_launcher

# Its own state folder, so it never opens the real library; found by PID and stopped by the same
# PID: never pkill, which also matches this recipe.
shot:
	@mkdir -p "$(SHOTS)" "$(SHOT_STATE)/xdg"
	@(cd "$(DIR)" && BLACKMETAL_HOME="$(SHOT_STATE)/home" XDG_DATA_HOME="$(SHOT_STATE)/xdg" \
	  exec python3 launcher.py > /dev/null 2>&1) & pid=$$!; \
	trap 'kill $$pid 2>/dev/null' EXIT; \
	wid=""; for i in $$(seq 1 50); do \
	  wid=$$(for w in $$(xdotool search --pid $$pid 2>/dev/null); do \
	    case $$(xdotool getwindowname $$w 2>/dev/null) in BLACKMETAL*) echo $$w;; esac; done | tail -1); \
	  [ -n "$$wid" ] && break; sleep 0.2; done; \
	[ -n "$$wid" ] || { echo "shot: the launcher window never appeared" >&2; exit 1; }; \
	xdotool windowsize $$wid $(SHOT_W) $(SHOT_H); sleep 2; \
	import -window $$wid "$(SHOT)"; \
	kill $$pid 2>/dev/null; wait $$pid 2>/dev/null; \
	echo "$(SHOT)"

# No window on any display: Qt's offscreen platform, a throwaway library and application menu.
OUT ?= $(SHOTS)/accept
shot-offscreen:
	@mkdir -p "$(OUT)" "$(SHOT_STATE)/xdg"
	cd "$(DIR)" && QT_QPA_PLATFORM=offscreen BLACKMETAL_HOME="$(SHOT_STATE)/home" XDG_DATA_HOME="$(SHOT_STATE)/xdg" \
	  python3 tools/shot.py --out "$(OUT)"

bench:
	cd "$(DIR)" && QT_QPA_PLATFORM=offscreen BLACKMETAL_HOME="$(SHOT_STATE)/home" XDG_DATA_HOME="$(SHOT_STATE)/xdg" \
	  python3 launcher.py --bench

install:
	cd "$(DIR)" && python3 launcher.py --register

clean:
	rm -rf "$(DIR)__pycache__" "$(DIR)blackmetal/__pycache__" "$(DIR)blackmetal/ui/__pycache__"
