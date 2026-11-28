#!/usr/bin/env bash
# Runs on the host agent. Needs python3 + PyYAML (apt install python3-yaml).
set -euo pipefail

plan="$(mktemp --suffix=.json)"
python3 .buildkite/generate.py > "$plan"

# Keep the generated pipeline as an artifact so "why did/didn't X run" is answerable.
cp "$plan" pipeline.generated.json
buildkite-agent artifact upload pipeline.generated.json

buildkite-agent pipeline upload "$plan"
