#!/usr/bin/env bash
# Launcher for a question-and-answer session with the live agent. Arguments go to
# `scripts/medagentbench.py interactive`; the logic is in
# privacy_bench.medagentbench.interactive.
#   bash scripts/ask-agent.sh --model openai/gpt-4o-mini
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
source scripts/harbor-env.sh

exec "${runner[@]}" interactive "$@"
