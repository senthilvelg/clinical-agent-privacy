#!/usr/bin/env bash
# Launcher for the study in configs/medagentbench-2x2.toml. Arguments go to
# `scripts/medagentbench.py study`; the logic is in privacy_bench.medagentbench.study.
#   bash scripts/run-study.sh --model openai/gpt-4o-mini --budget 20 --concurrency 4
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
source scripts/harbor-env.sh

# An estimate or the help text reads local files only and needs no Docker.
case " $* " in
    *" --estimate "* | *" --help "* | *" -h "*) ;;
    *) "${runner[@]}" doctor ;;
esac
exec "${runner[@]}" study "$@"
