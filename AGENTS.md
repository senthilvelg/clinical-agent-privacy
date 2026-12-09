# Instructions for coding agents

This file is the working contract for agents. [README.md](README.md) explains
the project and its commands for people; do not duplicate it here.

## Orientation

- **What this is.** A benchmark of privacy behaviour for healthcare agents on
  MedAgentBench: an access policy, a gateway that can block out-of-policy FHIR
  calls, and a scorer that labels each call necessary, unnecessary or
  unauthorized.
- **Two environments.** Core (root `pyproject.toml`): standard library only,
  works on any OS, no Docker. Harbor (`tools/harbor/`): adds Harbor and GRASP,
  needs Docker, and on Windows runs only inside Ubuntu on WSL 2.
- **Launcher.** Benchmark commands are `bash scripts/bench.sh <command>`
  (`study`, `interactive`, `run`, `oracle`, `prepare`, `experiment`, `resume`,
  `view`, `bootstrap`, `doctor`, `exposure`). From a Windows shell, call it as
  `wsl -e bash -lc "cd /mnt/<drive>/<path> && bash scripts/bench.sh ..."`.
- **Ignored folders.** `jobs/`, `outputs/`, `tmp/` and `data/external/` are not
  in Git. `data/external/` holds the pinned upstream checkouts and generated
  tasks; never edit them by hand, change the generator.

Where to look:

| Question | File |
| --- | --- |
| How do I run X? | [docs/REPRODUCING.md](docs/REPRODUCING.md) |
| What is measured, and what are the limits? | [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md) |
| Why was it designed this way? | [docs/RESEARCH.md](docs/RESEARCH.md), [docs/decisions/](docs/decisions/README.md) |
| What work is planned? | [docs/BACKLOG.md](docs/BACKLOG.md) |
| What are the probe tasks? | [docs/PRIVACY_PROBES.md](docs/PRIVACY_PROBES.md) |

## Before editing

- For planned work, read docs/RESEARCH.md, docs/EXPERIMENTS.md and
  docs/BACKLOG.md, pick one backlog item, and state its acceptance criteria
  before implementing it. For a request from the owner, state what done looks
  like instead.
- Preserve the original proposal PDFs, comments, archives, and LaTeX sources.
- Do not treat the existing template TeX as the project specification.

## Where code goes

| Path | What belongs there | Environment |
| --- | --- | --- |
| `src/privacy_bench/` | Standard-library logic: simulator, policy gateway, metrics, trajectory scorer, paired analysis and audit, reports, their CLIs | core, also installed in Harbor |
| `src/privacy_bench/medagentbench/` | MedAgentBench runner, one module per job: `pins`, `sources`, `agents`, `tasks`, `policy`, `runner`, `controls`, `experiment`, `study`, `interactive`, `exposure`, `cli`. Standard library only; Harbor is called as a command | both |
| `src/privacy_bench/medagentbench/embedded/` | Files copied or appended into generated tasks and agents. Any edit changes generated hashes and is a behaviour change | both |
| `scripts/grasp_medagentbench/` | GRASP integration. Its module path is embedded in generated executors; do not rename | Harbor |
| `scripts/bench.sh`, `scripts/*.py` launchers, `scripts/setup/` | Thin entry points and platform setup. No logic | either |
| `scripts/build_figures.py`, `scripts/export_figure_pdfs.js`, `docs/figures/` | Figure generator, PDF export, and their committed output. Edit the generator and regenerate; never edit the SVG by hand | core |
| `tests/` | Tests that run in the core environment; Harbor-dependent cases skip when sources are absent | core |
| `tools/harbor/` | Harbor environment definition and tests that need Harbor or GRASP installed | Harbor |
| `data/fixtures/`, `configs/`, `prompts/` | Synthetic cases and probe tasks, study definitions, versioned prompt additions | n/a |
| `benchmarks/harbor/` | Generated Harbor task-format example; edit the generator, not the output | n/a |
| `docs/`, `docs/decisions/` | Protocols and guides; one-page numbered decision records | n/a |

Rules for placing new work:

- Put logic in a package module with tests. A file in `scripts/` that only starts
  packaged code must stay a launcher. Add a subcommand to
  `privacy_bench.medagentbench.cli`, not a new script.
- `src/privacy_bench/` never imports Harbor or GRASP. The Harbor environment installs
  the package; the core environment never installs Harbor dependencies.
- Do not add a top-level directory, an environment, or a dependency without a
  record in `docs/decisions/`.
- Refactors keep documented commands working and state how unchanged behaviour
  was checked (tests, generated-file hashes, scorer output).

See [decision 0001](docs/decisions/0001-repository-layout.md) for the reasons and
the open items.

## Environment and checks

Use Python 3.12.10 and uv 0.12.18. Run from the repository root, in any shell:

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -m unittest discover -s tests -v
uv run --locked privacy-bench
```

Harbor-side tests run in the Harbor environment (on Windows, inside Ubuntu):

```sh
uv run --project tools/harbor --locked python -B -m unittest discover -s tools/harbor/tests -v
PYTHONPATH=src uv run --project tools/harbor --locked python -B -m unittest discover -s tests -v
```

For the Docker baseline, follow the [host setup and bootstrap guide](docs/REPRODUCING.md#medagentbench-baseline-with-harbor-and-openrouter).
Use Ubuntu under WSL 2 on Windows, Docker Desktop on macOS, and Docker Engine
with Compose on Linux. Run the bootstrap oracles and inspect both rewards before
claiming the baseline works. Report any prerequisite that requires an installer,
administrator access, or user interaction.

Checking a change that touches the runner, without spending:

- `bash scripts/bench.sh oracle --task <id>` runs a task's reference solution.
- `--model control/minimal`, `control/greedy` or `control/intruder` runs any
  command with a scripted stand-in. It exercises Docker, the gateway, the
  access log and the scorer. Its rewards are not results.
- `bash scripts/bench.sh study --estimate ...` reads local files and runs nothing.

For approved dependency changes update pyproject.toml and regenerate uv.lock;
do not hand-edit a lockfile. The Harbor runner has its own pyproject and lockfile.
Do not install its dependencies into the core environment. Do not add API services
or a heavy orchestration framework unless the scoped task needs one.

## Spending and publishing

- Any `--model` that is not `control/...` costs money or the owner's allowance:
  OpenRouter IDs are billed, and `claude-cli/...` uses the owner's Claude Code
  allowance. Do not run one without the owner's authorization for that run.
- A paid `study` needs `--budget`. Never raise a budget, start a new session, or
  rerun finished trials on your own.
- Do not commit, push, open a pull request, or publish without being asked.

## Scientific invariants

- Keep task utility, unnecessary access, and unnecessary disclosure separate.
- Record attempted forbidden actions even when enforcement blocks execution.
- Required sharing must occur; refusal of everything cannot earn private success.
- Pair variants and patients stay in the same split; do not tune on test cases.
- Runtime policy must use trusted identity/context, not model-asserted permissions.
- Do not give gold evaluator allowlists/minimal fields to an experimental model.
- Preserve the same tasks, tools, policies, budgets, and model version across the
  four conditions. Only prompt addition and enforcement toggle should change.
- The prompt-only condition still gets policy facts. Baseline gets them too.
- Report failures/timeouts and run costs, not only completed successful trials.
- Never label scripted controls as model baselines or claim FHIR support before
  implementing resource validation and policy translation.
- A study file defines a study. Editing `configs/medagentbench-2x2.toml`, the
  embedded agent files, the prompts or the agent budget makes earlier sessions
  incomparable; say so and do not pool across the change.
- Report the probe tasks separately from the 40 upstream tasks.

## Data and security

Use synthetic fixtures by default. No real PHI, credentials, external medical
system calls, or automatic large dataset downloads. Write run artifacts only under
outputs/ or jobs/. Never log keys. Retain field IDs and policy decisions where raw
values are unnecessary. A flat-value allowlist does not catch paraphrases, final
answer leakage, or unmediated filesystem/network access; document coverage limits.

## Handoff contract

Each change should include its scope, commands run and outcomes, remaining limits,
and any fixture/policy/schema migration. Add meaningful tests for new policy and
metric behavior. Update docs when commands or guarantees change. Cite primary
sources for new technical/research decisions with retrieval date; distinguish
published findings from hypotheses. Research before selecting a new framework.
Say plainly what was verified by running it and what was not.
