#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Runs on the host agent. Needs python3 + PyYAML; the agent environment hook
# points ZCI_PYTHON at a venv that has it (see agent/agentctl).
set -euo pipefail

plan="$(mktemp "${TMPDIR:-/tmp}/pipeline.XXXXXX")"   # portable: no GNU --suffix
trap 'rm -f "$plan"' EXIT
"${ZCI_PYTHON:-python3}" .buildkite/generate.py > "$plan"

# Keep the generated pipeline as an artifact so "why did/didn't X run" is answerable.
cp "$plan" pipeline.generated.json
buildkite-agent artifact upload pipeline.generated.json

buildkite-agent pipeline upload "$plan"
