#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# twister --flash-command for HIL_MODE=sim. Called as:
#   flash.sh --build-dir <dir> [--board-id <id>] [extra args]
# "Flashing" a simulated board only records which image the serial-pty script
# should boot next. Nothing is built; the image was built on the build queue.
set -euo pipefail
bd=""
while [[ $# -gt 0 ]]; do
  case "$1" in --build-dir) bd="$2"; shift 2 ;; *) shift ;; esac
done
[[ -x "$bd/sim-run.sh" ]] || { echo "sim flash: no $bd/sim-run.sh in the bundle" >&2; exit 1; }
state="${SIM_STATE:?}"
mkdir -p "$state"
echo "$bd" > "$state/next.tmp" && mv "$state/next.tmp" "$state/next"
echo "sim flash: staged $bd"
