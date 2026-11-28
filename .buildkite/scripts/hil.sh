#!/usr/bin/env bash
# usage: hil.sh <board> <slug>
# Runs on a hil-queue agent inside the CI container with the board's serial
# device and the USB bus passed through. Nothing is compiled here.
source "$(dirname "$0")/lib.sh"

BOARD="$1"
SLUG="$2"
: "${HWMAP:?hardware map not provided; is this running on a hil agent?}"

prepare_workspace
cd "$APP_DIR"

buildkite-agent artifact download "hil-bundle-${SLUG}.tar.gz" .
tar xzf "hil-bundle-${SLUG}.tar.gz"

west twister -T tests/hil -p "$BOARD" \
  --test-only --device-testing --hardware-map "$HWMAP" \
  --no-clean --outdir "twister-hil/${SLUG}" --inline-logs
