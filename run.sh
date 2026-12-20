#!/usr/bin/env bash
# Starts the piano. Everything it prints also goes to keyboard.log in this folder.
cd "$(dirname "$0")"
PY=python3
[[ -x .venv/bin/python ]] && PY=.venv/bin/python
# When started over SSH, show the app on the Pi's own screen.
if [[ -z "${WAYLAND_DISPLAY:-}" && -z "${DISPLAY:-}" ]]; then
  export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
  if [[ -S "$XDG_RUNTIME_DIR/wayland-0" ]]; then export WAYLAND_DISPLAY=wayland-0; else export DISPLAY=:0; fi
fi
"$PY" -u -m piano "$@" 2>&1 | tee keyboard.log
