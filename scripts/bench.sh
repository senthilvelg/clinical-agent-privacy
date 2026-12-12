#!/usr/bin/env bash
# The one launcher for MedAgentBench work. It runs scripts/medagentbench.py in
# the Harbor environment and passes every argument through; the logic is in
# privacy_bench.medagentbench.
#   bash scripts/bench.sh study --model openai/gpt-4o-mini --budget 20
#   bash scripts/bench.sh study --config configs/medagentbench-probes.toml --model openai/gpt-4o-mini --budget 10
#   bash scripts/bench.sh interactive --model openai/gpt-4o-mini
#   bash scripts/bench.sh oracle --task task1_1
#   bash scripts/bench.sh --help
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

# A study checks Docker first. An estimate or the help text reads local files only.
if [[ "${1:-}" == study ]]; then
    case " $* " in
        *" --estimate "* | *" --help "* | *" -h "*) ;;
        *) "${runner[@]}" doctor ;;
    esac
fi
exec "${runner[@]}" "$@"
