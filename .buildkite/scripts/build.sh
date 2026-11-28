#!/usr/bin/env bash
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
west build -b "$BOARD" -d "build/${SLUG}" . 2>&1 | tee "build/${SLUG}/build.log"
ccache -s || true

if [[ "$HIL" == "hil" ]]; then
  west twister -T tests/hil -p "$BOARD" --build-only \
    --outdir "twister-hil/${SLUG}" --inline-logs
  # Absolute paths are baked into the build dirs; the HIL container uses the same
  # /workdir/app layout, so the bundle extracts to where it was built.
  tar czf "hil-bundle-${SLUG}.tar.gz" "twister-hil/${SLUG}"
fi
