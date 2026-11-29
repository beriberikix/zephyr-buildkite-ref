#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# usage: twister-emu.sh <platform>...
# One Buildkite parallel job runs one twister shard.
source "$(dirname "$0")/lib.sh"

prepare_workspace
cd "$APP_DIR"

JOB="${BUILDKITE_PARALLEL_JOB:-0}"
COUNT="${BUILDKITE_PARALLEL_JOB_COUNT:-1}"

platforms=()
for p in "$@"; do platforms+=(-p "$p"); done

west twister -T tests/emu "${platforms[@]}" \
  --subset "$((JOB + 1))/${COUNT}" \
  --outdir "twister-out/emu-${JOB}" \
  --inline-logs
