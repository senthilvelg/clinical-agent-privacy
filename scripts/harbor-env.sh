#!/usr/bin/env bash
# Sourced by the launchers in this directory, from the repository root. Sets
# `runner`, the command that runs scripts/medagentbench.py in the Harbor environment.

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
