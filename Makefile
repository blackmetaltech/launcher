# BLACKMETAL launcher: run, test, shot, install, clean. Works from any folder (`make -C launcher run`).
DIR := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
SHOTS ?= /tmp/opencode/launcher-shots
SHOT ?= $(SHOTS)/after.png
SHOT_W ?= 1240
SHOT_H ?= 880

.PHONY: help run test shot install clean

help:
	@echo "make run      start the launcher"
	@echo "make test     run the tests"
	@echo "make shot     start it, save a screenshot to $(SHOT), close it  (SHOT=..., SHOT_W=..., SHOT_H=...)"
	@echo "make install  put blackmetal-launcher.desktop in the application menu"
	@echo "make clean    remove the launcher logs (logs/)"

run:
	cd "$(DIR)" && python3 launcher.py

test:
	cd "$(DIR)" && python3 -m unittest test_launcher

# Starts the launcher by PID and stops it by the same PID: never pkill, which also matches this recipe.
shot:
	@mkdir -p "$(SHOTS)"
	@(cd "$(DIR)" && exec python3 launcher.py > /dev/null 2>&1) & pid=$$!; \
	trap 'kill $$pid 2>/dev/null' EXIT; \
	wid=""; for i in $$(seq 1 50); do \
	  wid=$$(xdotool search --name '^BLACKMETAL' 2>/dev/null | tail -1); \
	  [ -n "$$wid" ] && break; sleep 0.2; done; \
	[ -n "$$wid" ] || { echo "shot: the launcher window never appeared" >&2; exit 1; }; \
	xdotool windowsize $$wid $(SHOT_W) $(SHOT_H); sleep 2; \
	import -window $$wid "$(SHOT)"; \
	kill $$pid 2>/dev/null; wait $$pid 2>/dev/null; \
	echo "$(SHOT)"

install:
	mkdir -p ~/.local/share/applications
	cp "$(DIR)blackmetal-launcher.desktop" ~/.local/share/applications/

clean:
	rm -rf "$(DIR)logs"
