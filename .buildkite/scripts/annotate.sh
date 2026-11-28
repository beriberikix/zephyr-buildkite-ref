#!/usr/bin/env bash
# Runs on the host agent after the builds. Posts per-board memory usage to the build page.
set -euo pipefail

mkdir -p ann
buildkite-agent artifact download "build/*/build.log" ann/ || { echo "no build logs to report"; exit 0; }

md=ann/report.md
{
  echo "#### Memory usage"
  if [[ -n "${PLAN_REASON:-}" ]]; then echo "_Plan: ${PLAN_REASON}_"; fi
  echo
  for log in ann/build/*/build.log; do
    [[ -f "$log" ]] || continue
    echo "**$(basename "$(dirname "$log")")**"
    echo '```'
    grep -A8 'Memory region' "$log" | head -n 9 || true
    echo '```'
  done
} > "$md"

buildkite-agent annotate --style info --context memory < "$md"
