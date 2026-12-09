# Harbor integration: task-format smoke only

The two self-contained tasks check context-dependent JSON payload construction.
They do **not** implement the medical tool service, measure unnecessary reads, or
run the four-condition experiment. The full synthetic record is deliberately
available in the sandbox, so these tasks cannot measure access minimization.
They are quick checks for Harbor packaging and verification before the integration
in docs/BACKLOG.md. Their rewards must never be reported as healthcare privacy results.

## Install the separately locked runner

From the project root, with Python 3.12.10, uv 0.12.18 and Docker running:

```sh
uv sync --project tools/harbor --locked
uv run --project tools/harbor --locked harbor --version
uv run --project tools/harbor --locked harbor run --help
docker info
uv run --project tools/harbor --locked harbor run --path benchmarks/harbor/tasks --agent oracle --n-concurrent 1
```

Oracle uses solution/solve.sh and requires no model API key. Expected: two passing
trials with reward 1. Use `--agent nop` instead to check that doing nothing earns
reward 0. Preserve the resulting jobs/ directory, including errors, if either
control behaves differently. First image pull/build requires network access.
Model execution and spend are intentionally not configured yet.

On Windows use Docker Desktop with Linux containers. A WSL2 Linux workspace is the
preferred target for full Harbor integration; use the same commands there. Follow
[Docker's Windows prerequisites](https://docs.docker.com/desktop/setup/install/windows-install/).
On macOS use Docker Desktop; on Linux use Docker Engine with Compose support.
Do not assume the offline CI proves Docker/Harbor works on all platforms.

## Maintain

Edit scripts/build_harbor_tasks.py, then regenerate from the root:

```sh
uv run --locked python scripts/build_harbor_tasks.py
```

Each task contains task.toml, instruction.md, environment/Dockerfile,
solution/solve.sh, and tests/test.sh. The verifier writes a numeric
`/logs/verifier/reward.txt` and fails on missing, malformed or excessive payloads.
Shell scripts use LF line endings and are invoked by Harbor; do not run them on
the host where /app and /logs do not refer to the sandbox.

The base Python image is patch-tagged, not digest-pinned. Before publishing an
experiment, resolve and record its digest and architecture, pin it, and run both
oracle and nop again. The shared verifier and agent-editable files are appropriate
only for these cooperative smoke checks. Production research tasks need independent
tool state and evaluator-owned traces, as specified in docs/EXPERIMENTS.md.

## Verification status on the setup machine

Docker and WSL were absent during initial setup on 2026-10-31. Verifier logic and
task schema were checked locally; see docs/VALIDATION.md for the commands and
outcomes. Docker has since been set up for the MedAgentBench baseline, but no
container run of these two tasks is recorded, so no end-to-end result is claimed
for them. Run the commands above to check.
