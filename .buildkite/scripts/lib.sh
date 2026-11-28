#!/usr/bin/env bash
# Sourced by the in-container scripts. Layout inside the container:
#   /workdir          persistent west workspace (volume keyed by west.yml hash)
#   /workdir/app      this repo, i.e. the Buildkite checkout mounted by the docker plugin
#   /workdir/zephyr   west-managed projects (zephyr, modules/...)
set -euo pipefail

APP_DIR="$(pwd)"
WS="$(dirname "$APP_DIR")"
export ZEPHYR_BASE="$WS/zephyr"

# The checkout is owned by the agent user; we run as root in the container.
git config --global --add safe.directory '*'

# Hand build outputs back to the agent user so artifact upload and the
# agent's next `git clean` work.
fix_ownership() {
  if [[ -n "${HOST_UID:-}" ]]; then
    chown -R "${HOST_UID}:${HOST_GID:-$HOST_UID}" "$APP_DIR" 2>/dev/null || true
  fi
}
trap fix_ownership EXIT

# Cheap on a warm workspace: west only fetches what moved.
prepare_workspace() {
  mkdir -p "$WS"
  (
    flock 9   # jobs on one agent share the workspace volume; serialize the update
    [[ -d "$WS/.west" ]] || west init -l "$APP_DIR"
    west update --narrow -o=--depth=1
  ) 9>"$WS/.prepare.lock"
}
