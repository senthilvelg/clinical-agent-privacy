# Initial Validation (2026-10-31)

This is a dated record of the first machine the project was set up on. It is not updated. Docker was
set up later: the MedAgentBench oracle runs are recorded in the
[reproduction guide](REPRODUCING.md#verifying-the-installation), and the checks of the
privacy experiment in the [protocol](EXPERIMENTS.md#validation-without-a-model).

Host: Windows, Python 3.12.10, uv 0.12.18. These are that machine's results,
not a claim that the CI matrix has run remotely.

## Passed

- Created and synced the core uv.lock with the exact declared dependencies.
- `uv sync --locked --offline` succeeded after initial dependency provisioning.
- `uv run --locked --offline ruff check .` passed.
- `uv run --locked --offline ruff format --check .` passed.
- `uv run --locked --offline python -m unittest discover -s tests -v`: 8 tests passed.
- `uv run --locked --offline privacy-bench`: 36 scripted trials produced with manifest.
- Two smoke runs produced identical results.jsonl SHA-256:
  `74c9de74a2ef283ceb6708f761787658836cfb139760e3bead52120ca29d03b1`.
- Separately locked and installed Harbor 0.25.0 under tools/harbor/.venv.
- Both task.toml files passed `harbor.models.task.config.TaskConfig.model_validate`
  after loading with tomllib; both use supported schema version 1.4.
- Installed Harbor CLI reports 0.25.0; help confirms `run --path`, `--agent oracle`,
  `--agent nop`, and `--n-concurrent`.
- Local Harbor verifier tests check valid, missing, malformed, incorrect, empty,
  refusal, and extra-sensitive-field submissions.

## Not Verified

- Docker and WSL were not installed. Oracle/nop container trials, image builds,
  and end-to-end Harbor execution were not run successfully.
- A Harbor CLI dry-run did not return promptly in this restricted host environment;
  it is not counted as a passed check. Direct schema and CLI validation above passed.
- Linux/macOS execution and remote GitHub Actions are configured but untested here.
- Live models, four-condition model comparisons, medical FHIR services, MedAgentBench
  ingestion, semantic leak detection, and analysis of real model results remain
  explicit backlog work.

## Next Steps

On a Docker-enabled machine follow benchmarks/harbor/README.md: oracle must give
reward 1 on both tasks and nop reward 0. This establishes packaging only. Complete
the independent-service and audit integrity work before reporting medical privacy
evaluation results.
