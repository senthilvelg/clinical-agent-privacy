#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.."

if ! command -v git >/dev/null || ! command -v curl >/dev/null; then
    printf 'Install the Xcode Command Line Tools first: xcode-select --install\n' >&2
    exit 1
fi

docker_ready() {
    command -v docker >/dev/null 2>&1 &&
        [ "$(docker info --format '{{.OSType}}' 2>/dev/null)" = linux ] &&
        docker compose version >/dev/null 2>&1
}

while ! docker_ready; do
    if [ -d /Applications/Docker.app ] || [ -d "$HOME/Applications/Docker.app" ]; then
        open -g -a Docker || true
        printf 'Waiting for Docker Desktop to finish starting in Linux container mode.\n'
    else
        printf 'Install Docker Desktop for Mac for your chip, then retry here:\n'
        printf 'https://docs.docker.com/desktop/setup/install/mac-install/\n'
    fi
    read -r -p 'Press Enter to check again, or type q to exit: ' answer
    if [ "$answer" = q ]; then
        exit 1
    fi
done

if [ "$(uname -m)" = arm64 ]; then
    printf 'Apple silicon: the pinned FHIR image may run emulated as x86-64.\n'
    printf 'If the container fails to start, enable Rosetta for x86_64/amd64\n'
    printf 'emulation in Docker Desktop settings and rerun this script.\n'
fi

# Same uv and virtual environment layout as the Windows setup, so
# scripts/run-medagentbench-pilot.sh works unchanged on both platforms.
uv_dir="$HOME/.local/share/clinical-agent-privacy/uv-0.12.18"
uv="$uv_dir/uv"
if [ ! -x "$uv" ]; then
    curl -fsSL https://astral.sh/uv/0.12.18/install.sh |
        UV_INSTALL_DIR="$uv_dir" UV_NO_MODIFY_PATH=1 sh
fi

# macOS ships shasum rather than sha256sum; both print the same hex digest,
# so this matches the environment path the other platform scripts compute.
checkout_hash=$(printf '%s' "$PWD" | shasum -a 256)
export UV_PROJECT_ENVIRONMENT="$HOME/.local/share/clinical-agent-privacy/venvs/${checkout_hash%% *}"

"$uv" python install 3.12.10
"$uv" run --project tools/harbor --locked python scripts/medagentbench.py bootstrap
printf '\nCheck that both new oracle jobs under jobs/ report reward 1 with no trial errors.\n'
printf 'For a live model trial using this same environment, run this from the repo root:\n'
printf 'UV_PROJECT_ENVIRONMENT=%q %q run --project tools/harbor --locked python scripts/medagentbench.py run --task task3_1 --model openai/gpt-4o-mini\n' "$UV_PROJECT_ENVIRONMENT" "$uv"
