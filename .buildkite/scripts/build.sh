#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# usage: build.sh <board> <slug> [hil]
# Builds the firmware once. With "hil" it also builds the HIL tests (no run) and
# bundles the twister output dir, so the HIL agent only flashes and tests.
source "$(dirname "$0")/lib.sh"

BOARD="$1"
SLUG="$2"
HIL="${3:-}"

prepare_workspace
cd "$APP_DIR"

mkdir -p "build/${SLUG}"
# Per-job hit rate: `ccache -s` is cumulative over the shared /ccache volume and
# concurrent jobs, so log this job's results separately and report those.
export CCACHE_STATSLOG="$APP_DIR/build/${SLUG}/ccache-stats.log"
rm -f "$CCACHE_STATSLOG"
west build -b "$BOARD" -d "build/${SLUG}" . 2>&1 | tee "build/${SLUG}/build.log"
echo "--- ccache (this job)"
ccache --show-log-stats || true

if [[ "$HIL" == "hil" ]]; then
  west twister -T tests/hil -p "$BOARD" --build-only \
    --outdir "twister-hil/${SLUG}" --inline-logs
  # For QEMU boards (HIL_MODE=sim) save Zephyr's own `run` command line next to
  # each image, with the twister FIFO swapped for stdio. The HIL agent then boots
  # the prebuilt image without invoking ninja, which would rebuild there because
  # its checkout is newer than the bundle. `ninja -t commands` builds nothing.
  for elf in $(find "twister-hil/${SLUG}" -path '*/zephyr/zephyr.elf'); do
    bd="$(dirname "$(dirname "$elf")")"
    run="$(ninja -C "$bd" -t commands run | tail -n 1)"
    if [[ "$run" == *qemu-system-* ]]; then
      qemu="${run#*&& }"; qemu="${qemu#*&& }"          # drop "cd <bd> &&" and "cmake -E touch fifo &&"
      qemu="$(sed -E 's/-chardev pipe,id=con,mux=on,path=[^ ]+/-chardev stdio,id=con,mux=on,signal=off/' <<<"$qemu")"
      printf '#!/bin/sh\ncd "%s" || exit 1\nexec %s\n' "$PWD/$bd" "$qemu" > "$bd/sim-run.sh"
      chmod +x "$bd/sim-run.sh"
      echo "sim runner for $bd:"; cat "$bd/sim-run.sh"
    fi
  done
  # Absolute paths are baked into the build dirs; the HIL container uses the same
  # /workdir/app layout, so the bundle extracts to where it was built.
  tar czf "hil-bundle-${SLUG}.tar.gz" "twister-hil/${SLUG}"
fi
