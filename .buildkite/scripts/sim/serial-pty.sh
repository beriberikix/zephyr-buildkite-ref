#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# twister --device-serial-pty for HIL_MODE=sim. twister talks to this process as
# if it were the board's serial port. Waits for flash.sh to stage an image, then
# replaces itself with QEMU so twister's terminate kills the emulator directly.
set -euo pipefail
state="${SIM_STATE:?}"
for _ in $(seq 1 600); do
  if [[ -f "$state/next" ]]; then
    bd="$(cat "$state/next")"; rm -f "$state/next"
    exec "$bd/sim-run.sh"
  fi
  sleep 0.1
done
echo "sim serial: nothing was flashed within 60s" >&2
exit 1
