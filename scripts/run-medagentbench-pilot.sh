#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

uv="$HOME/.local/share/clinical-agent-privacy/uv-0.12.18/uv"
if [[ ! -x "$uv" ]]; then
    printf 'Run your platform setup script under scripts/setup/ before starting the pilot.\n' >&2
    exit 1
fi
if [[ -z "${OPENROUTER_API_KEY:-}" ]]; then
    printf 'Export OPENROUTER_API_KEY in this shell first.\n' >&2
    exit 1
fi

# macOS ships shasum rather than sha256sum; both print the same hex digest.
if command -v sha256sum >/dev/null; then
    checkout_hash=$(printf '%s' "$PWD" | sha256sum)
else
    checkout_hash=$(printf '%s' "$PWD" | shasum -a 256)
fi
export UV_PROJECT_ENVIRONMENT="$HOME/.local/share/clinical-agent-privacy/venvs/${checkout_hash%% *}"
runner=("$uv" run --project tools/harbor --locked python scripts/medagentbench.py)

for task in task{1..10}_1; do
    printf '\nRunning pilot task %s\n' "$task"
    if [[ ! -f "data/external/medagentbench-read-write-tasks/$task/task.toml" ]]; then
        "${runner[@]}" prepare --task "$task"
    fi
    "${runner[@]}" run --task "$task" --model openai/gpt-4o-mini
done
