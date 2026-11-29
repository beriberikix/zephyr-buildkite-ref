#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# usage: prune-hosttools.sh <hosttools dir> <qemu-system-binary-to-keep>...
# Drops parts of the Zephyr SDK host tools this pipeline never uses (measured on
# SDK 1.0.1 aarch64 host tools, 1.2 GB unpacked):
#   usr/lib/locale             516 MB  glibc locale archive; QEMU and dtc don't need it
#   *-standalone-*.sh           65 MB  installer, already extracted
#   other qemu-system-*        ~190 MB  emulators for boards we don't run
set -euo pipefail
dir="$1"; shift
sysroot="$(echo "$dir"/sysroots/*-pokysdk-linux)"

rm -f "$dir"/*-hosttools-standalone-*.sh
rm -rf "$sysroot/usr/lib/locale"

for bin in "$sysroot"/usr/bin/qemu-system-*; do
  name="$(basename "$bin")"
  keep=0
  for k in "$@"; do [[ "$name" == "$k" ]] && keep=1; done
  if [[ $keep == 0 ]]; then rm -f "$bin"; fi
done

for k in "$@"; do "$sysroot/usr/bin/$k" --version | head -1; done
du -sh "$dir"
