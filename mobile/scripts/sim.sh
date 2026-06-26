#!/usr/bin/env bash
# SWAP iOS simulator helper.
#   ./scripts/sim.sh up   [device]  — boot sim + start Expo on iOS (foreground; Ctrl-C stops)
#   ./scripts/sim.sh boot [device]  — just boot the simulator + open Simulator.app
#   ./scripts/sim.sh shot <name>    — screenshot the booted sim into ./.shots/<name>.png
# Default device: "iPhone 17".
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cmd="${1:-up}"; shift || true

boot() {
  local device="${1:-iPhone 17}" udid
  udid=$(xcrun simctl list devices available | grep -F "$device (" | head -1 | grep -oiE '[0-9a-f-]{36}')
  [ -z "$udid" ] && { echo "device '$device' not found" >&2; exit 1; }
  xcrun simctl boot "$udid" 2>/dev/null || true
  open -a Simulator
  echo "$udid"
}

case "$cmd" in
  boot) boot "${1:-}" ;;
  up) boot "${1:-}" >/dev/null; cd "$ROOT" && exec npx expo start --ios ;;
  shot)
    name="${1:-shot}"; mkdir -p "$ROOT/.shots"
    xcrun simctl io booted screenshot "$ROOT/.shots/$name.png" >/dev/null
    echo "$ROOT/.shots/$name.png" ;;
  *) echo "usage: sim.sh up|boot|shot [arg]" >&2; exit 1 ;;
esac
