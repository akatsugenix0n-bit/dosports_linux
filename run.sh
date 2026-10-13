#!/usr/bin/env bash
# doSports WiFi – run script for NixOS
# Usage: ./run.sh [--autostart] [--port PORT]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

exec nix-shell \
  -p "python3.withPackages(ps: [ ps.pyqt6 ps.pygame ])" \
  --run "python3 '$SCRIPT_DIR/main.py' $*"
