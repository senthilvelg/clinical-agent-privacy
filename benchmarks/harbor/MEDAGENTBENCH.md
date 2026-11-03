# MedAgentBench in Harbor with OpenRouter

## Host setup

- **Windows:** In administrator PowerShell, install Ubuntu with
  `wsl --install -d Ubuntu` and restart if prompted. Start Docker Desktop in Linux
  container mode and enable Ubuntu under **Settings → Resources → WSL Integration**.
  In Ubuntu, install Git and curl with `sudo apt update && sudo apt install git curl`.
  Run the remaining commands in Ubuntu. [Docker Desktop with WSL 2](https://docs.docker.com/desktop/features/wsl/)
- **macOS:** Install and launch Docker Desktop for your chip (Apple silicon or Intel).
  Install Git with `xcode-select --install` if needed.
  [Docker Desktop for Mac](https://docs.docker.com/desktop/setup/install/mac-install/)
- **Linux:** Install Git and curl using your distribution's package manager.
  Install Docker Engine and the Compose plugin from Docker's distribution-specific
  instructions. Start Docker and configure access for the account running Harbor.
  [Docker Engine installation](https://docs.docker.com/engine/install/)

Install uv **inside the same shell environment** you will use for Harbor. Use the
project's pinned release (0.12.18) and reopen the shell if uv is not on PATH.
[uv installation](https://docs.astral.sh/uv/getting-started/installation/)

```sh
curl -LsSf https://astral.sh/uv/0.12.18/install.sh | sh
```

## Bootstrap and verify

Run from the project root. Use a separate checkout per OS or set
`UV_PROJECT_ENVIRONMENT` to a distinct absolute path for each OS if sharing the
same checkout between Windows and WSL. The command installs Python 3.12.10,
syncs pinned dependencies, checks Docker, fetches pinned upstream revisions,
prepares both tasks, and runs their oracles:

```sh
uv python install 3.12.10
uv run --project tools/harbor --locked python scripts/medagentbench.py bootstrap
```

The oracles need no model credentials. Check that both jobs under `jobs/` show
reward 1 and no trial errors before running a model. Check Docker independently
with the same runner and the `doctor` subcommand. Use `bootstrap --prepare-only`
to fetch and prepare tasks on a host without Docker. Bootstrap reuses prepared
tasks and rejects existing upstream checkouts at unexpected revisions.
The first run pulls the pinned FHIR image. The task requests 2 CPUs, 4 GiB of RAM
and roughly 9 GiB of storage. Allow additional storage for the image and logs.
On Apple silicon or Linux ARM64, check that Docker selects the image for your
architecture. If image startup fails, use a Linux x86-64 machine to isolate
architecture issues. The container path is pending validation on all three platforms.

Set `OPENROUTER_API_KEY` in the shell running Harbor. In bash you can enter it
without echoing it or putting the value in shell history:

```bash
read -rs -p 'OpenRouter API key: ' OPENROUTER_API_KEY
export OPENROUTER_API_KEY
```

Then launch one billable model trial. Pass the provider/model ID as listed by
OpenRouter. `openai/gpt-4o-mini` is the example model and can be replaced.

```sh
uv run --project tools/harbor --locked python scripts/medagentbench.py run --task task3_1 --model openai/gpt-4o-mini
```

The runner sets the OpenRouter endpoint and maps the key into the child Harbor
process environment for the adapted agent. Inference runs on the host.
FHIR reads and writes run against the seeded local server inside the trial container. The model receives benchmark
instructions and FHIR responses through OpenRouter. Review the dataset and
provider terms before enabling that transfer. Keep job artifacts local and use
a spending limit on the OpenRouter key. The wrapper runs one task at a time,
with eight model rounds and a 2,048-token completion limit per request. The
upstream agent may retry failed API calls. Find verifier results and the agent
transcript under `jobs/`.

The runner checks both source revisions and pins the upstream image by manifest
digest. The vendored reference grader comes from the pinned Harbor source.
Downloaded sources and generated tasks live under the ignored `data/external/`
directory. Run `prepare` separately for each additional task ID.

The read/write baseline uses the pinned upstream grader and adds a persistence
check. A POST must receive a create response before the agent gets an acknowledgment.
The verifier then reads the created resource by ID and checks its submitted fields.
The oracle also commits its expected writes. Start with task3_1 for a write check
and repeat the same prepare/oracle commands with task1_1 for a read check. Generated
read/write tasks are in a separate directory from older prepared tasks.

Task generation and Python checks passed locally. Docker and live inference still
need verification on a Docker-enabled machine. Compare results under this adapted
protocol separately from published transcript-based parity results.
Sources: [Harbor adapter at the pinned commit](https://github.com/harbor-framework/harbor/tree/fdba28fc411e47e8765420a1a063b4918fce3def/adapters/medagentbench),
[OpenRouter chat API](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request).
