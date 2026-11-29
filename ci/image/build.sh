#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build the CI image for the local architecture and load it into Docker.
#
#   ci/image/build.sh           build with the pinned constraints.txt
#   ci/image/build.sh --lock    build unconstrained, then rewrite constraints.txt
#                               from the resolved environment (do this on Zephyr bumps)
#
# The tag comes from .buildkite/ci-image, so the pipeline and the image never disagree.
# For a team setup, build both arches and push:  PLATFORMS=linux/amd64,linux/arm64 PUSH=1
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(git rev-parse --show-toplevel)"
TAG="$(grep -v '^#' "$ROOT/.buildkite/ci-image" | grep -m1 .)"

if [[ "${1:-}" == "--lock" ]]; then : > constraints.txt; fi

args=(--tag "$TAG")
if [[ -n "${PLATFORMS:-}" ]]; then args+=(--platform "$PLATFORMS"); fi
if [[ -n "${PUSH:-}" ]]; then args+=(--push); else args+=(--load); fi

start=$(date +%s)
docker buildx build "${args[@]}" .
echo "built $TAG in $(( $(date +%s) - start ))s"

if [[ "${1:-}" == "--lock" ]]; then
  {
    echo "# Resolved by ci/image/build.sh --lock on $(date -u +%F) ($(uname -m)). Do not edit by hand."
    docker run --rm --entrypoint pip "$TAG" freeze --all --exclude pip
  } > constraints.txt
  echo "wrote $(grep -vc '^#' constraints.txt) pins to constraints.txt; rebuild to apply"
fi
docker image inspect "$TAG" --format 'size={{.Size}} arch={{.Architecture}} id={{.Id}}'
