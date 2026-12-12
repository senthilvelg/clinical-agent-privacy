#!/usr/bin/env bash
# Linux setup, matching the Windows and macOS scripts: pinned uv and Python in a
# private location, then the bootstrap, which runs two reference solutions.
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.."

if ! command -v git >/dev/null || ! command -v curl >/dev/null; then
    printf 'Install git and curl with your package manager, then rerun this script.\n' >&2
    exit 1
fi

if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
    printf 'Install Docker Engine and the Compose plugin, then rerun this script:\n' >&2
    printf 'https://docs.docker.com/engine/install/\n' >&2
    exit 1
fi
if ! docker info >/dev/null 2>&1; then
    printf 'Docker is installed but this account cannot reach it. Start Docker, and\n' >&2
    printf 'give this account access (for example the docker group), then rerun:\n' >&2
    printf 'https://docs.docker.com/engine/install/linux-postinstall/\n' >&2
    exit 1
fi

# Same uv and virtual environment layout as the other platforms, so
# scripts/bench.sh works unchanged.
uv_dir="$HOME/.local/share/clinical-agent-privacy/uv-0.12.18"
uv="$uv_dir/uv"
if [[ ! -x "$uv" ]]; then
    curl -fsSL https://astral.sh/uv/0.12.18/install.sh |
        UV_INSTALL_DIR="$uv_dir" UV_NO_MODIFY_PATH=1 sh
fi

checkout_hash=$(printf '%s' "$PWD" | sha256sum)
export UV_PROJECT_ENVIRONMENT="$HOME/.local/share/clinical-agent-privacy/venvs/${checkout_hash%% *}"

"$uv" python install 3.12.10
"$uv" run --project tools/harbor --locked python scripts/medagentbench.py bootstrap
printf '\nCheck that both new oracle jobs under jobs/ report reward 1 with no trial errors.\n'
printf 'Next, from the repo root: bash scripts/bench.sh --help\n'
printf 'One live model trial: bash scripts/bench.sh run --task task3_1 --model openai/gpt-4o-mini\n'
