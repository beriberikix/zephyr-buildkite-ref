#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# usage: hil.sh <board> <slug>
# Runs on a hil-queue agent inside the CI container. The artifacts plugin has
# already downloaded hil-bundle-<slug>.tar.gz into the checkout. Nothing is compiled here.
#
# HIL_MODE (set per board in boards.yml):
#   device  flash and test the real board: twister --device-testing with the host's
#           hardware map. The board is reached either through devices passed into
#           the container (Linux host, udev rules) or over the network via
#           agent/hil-serial-bridge (RFC2217; what the POC Mac uses for esp32c6).
#   sim     run the same prebuilt bundle under QEMU with a normal twister run.
#           This proves queue targeting, artifact handoff, gating, retries and the
#           per-board lock. It does NOT exercise flashing, probes or real I/O.
source "$(dirname "$0")/lib.sh"

BOARD="$1"
SLUG="$2"
MODE="${HIL_MODE:-device}"
OUT="twister-hil/${SLUG}"

echo "--- HIL_MODE=${MODE} board=${BOARD}"
prepare_workspace
cd "$APP_DIR"
tar xzf "hil-bundle-${SLUG}.tar.gz"

case "$MODE" in
  device)
    : "${HWMAP:?no hardware map: is this a device-mode hil agent with ZCI_HOME/hil/hwmap.yml?}"
    west twister -T tests/hil -p "$BOARD" \
      --test-only --device-testing --hardware-map "$HWMAP" \
      --no-clean --outdir "$OUT" --inline-logs
    ;;
  sim)
    # A normal twister QEMU run goes through `ninja run`, which would rebuild here
    # (this checkout is newer than the bundle). Instead use twister's device-testing
    # path with QEMU standing in for the board: --flash-command stages the prebuilt
    # image, --device-serial-pty boots it via the sim-run.sh captured at build time.
    # Same harness and reports as device mode; no compiler or ninja on the rig.
    # No --flash-before: twister must open the serial port before QEMU boots, or
    # pyserial's flush-on-open discards the boot output. serial-pty.sh waits for
    # flash.sh, which gives exactly that order.
    export SIM_STATE; SIM_STATE="$(mktemp -d)"
    sim="$APP_DIR/.buildkite/scripts/sim"
    west twister -T tests/hil -p "$BOARD" \
      --test-only --no-clean --device-testing \
      --flash-command "$sim/flash.sh" --device-serial-pty "$sim/serial-pty.sh" \
      --outdir "$OUT" --inline-logs
    ;;
  *)
    echo "HIL_MODE must be device or sim, got '${MODE}'"; exit 2 ;;
esac
