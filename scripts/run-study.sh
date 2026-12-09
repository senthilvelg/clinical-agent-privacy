#!/usr/bin/env bash
# Launcher for the study in configs/medagentbench-2x2.toml. Arguments go to
# `scripts/medagentbench.py study`; the logic is in privacy_bench.medagentbench.study.
#   bash scripts/run-study.sh --model openai/gpt-4o-mini --budget 20 --concurrency 4
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

# Prefer the uv and environment the platform setup script provisioned.
runtime="$HOME/.local/share/clinical-agent-privacy"
uv="$runtime/uv-0.12.18/uv"
if [[ -x "$uv" ]]; then
    # macOS ships shasum rather than sha256sum; both print the same hex digest.
    if command -v sha256sum >/dev/null; then
        checkout_hash=$(printf '%s' "$PWD" | sha256sum)
    else
        checkout_hash=$(printf '%s' "$PWD" | shasum -a 256)
    fi
    export UV_PROJECT_ENVIRONMENT="$runtime/venvs/${checkout_hash%% *}"
elif command -v uv >/dev/null; then
    uv=uv
else
    printf 'Run your platform setup script under scripts/setup/ first.\n' >&2
    exit 1
fi

runner=("$uv" run)
# A key exported in the shell wins; otherwise uv reads the ignored .env file.
if [[ -z "${OPENROUTER_API_KEY:-}" && -f .env ]]; then
    runner+=(--env-file .env)
fi
runner+=(--project tools/harbor --locked python scripts/medagentbench.py)

# An estimate or the help text reads local files only and needs no Docker.
case " $* " in
    *" --estimate "* | *" --help "* | *" -h "*) ;;
    *) "${runner[@]}" doctor ;;
esac
exec "${runner[@]}" study "$@"
