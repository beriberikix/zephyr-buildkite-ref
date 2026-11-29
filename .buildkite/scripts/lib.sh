#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Sourced by the in-container scripts. Layout inside the container:
#   /workdir          persistent west workspace (named volume zci-ws-<west.yml hash>)
#   /workdir/app      this repo, i.e. the Buildkite checkout mounted by the docker plugin
#   /workdir/zephyr   west-managed projects (zephyr, modules/...)
#   /ccache           persistent ccache (named volume zci-ccache)
# The container runs as the agent's UID (propagate-uid-gid), so no ownership fix-up
# is needed on exit.
set -euo pipefail

APP_DIR="$(pwd)"
WS="$(dirname "$APP_DIR")"
export ZEPHYR_BASE="$WS/zephyr"

# Docker Desktop's file sharing can report the checkout under a different owner
# than the container UID, which trips git's safe.directory check. HOME is per-container.
git config --global --add safe.directory '*'

# Cheap on a warm workspace: west only fetches what moved. Concurrent jobs on one
# Docker host share the volume, so serialize init/update with flock on the volume
# (a real kernel filesystem inside the Docker VM, so flock works across containers).
prepare_workspace() {
  local t0=$SECONDS
  # GitHub Actions: action-zephyr-setup has already run west init/update.
  if [[ "${ZCI_WEST_READY:-}" == 1 ]]; then echo "west workspace prepared by the caller"; return; fi
  (
    flock 9
    [[ -d "$WS/.west" ]] || west init -l "$APP_DIR"
    west update --narrow -o=--depth=1
  ) 9>"$WS/.prepare.lock"
  echo "west workspace ready in $(( SECONDS - t0 ))s"
}
