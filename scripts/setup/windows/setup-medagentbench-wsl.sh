#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.."

if ! command -v git >/dev/null || ! command -v curl >/dev/null; then
    sudo apt-get update
    sudo apt-get install git curl ca-certificates
fi

uv_dir="$HOME/.local/share/clinical-agent-privacy/uv-0.12.18"
uv="$uv_dir/uv"
if [[ ! -x "$uv" ]]; then
    curl -fsSL https://astral.sh/uv/0.12.18/install.sh |
        UV_INSTALL_DIR="$uv_dir" UV_NO_MODIFY_PATH=1 sh
fi

# Keep the Linux virtual environment separate when using a Windows checkout.
checkout_hash=$(printf '%s' "$PWD" | sha256sum)
export UV_PROJECT_ENVIRONMENT="$HOME/.local/share/clinical-agent-privacy/venvs/${checkout_hash%% *}"

"$uv" python install 3.12.10
"$uv" run --project tools/harbor --locked python scripts/medagentbench.py bootstrap
printf '\nCheck that both new oracle jobs under jobs/ report reward 1 with no trial errors.\n'
printf 'For the live model command using this same environment, run this in Ubuntu from the repo root:\n'
printf 'UV_PROJECT_ENVIRONMENT=%q %q run --project tools/harbor --locked python scripts/medagentbench.py run --task task3_1 --model openai/gpt-4o-mini\n' "$UV_PROJECT_ENVIRONMENT" "$uv"
