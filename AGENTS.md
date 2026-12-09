# Instructions for coding agents

## Read before editing

Read README.md, docs/RESEARCH.md, docs/EXPERIMENTS.md, and docs/BACKLOG.md.
Pick one backlog item and state its acceptance criteria before implementing it.
Preserve the original proposal PDFs, comments, archives, and LaTeX sources.
Do not treat the existing template TeX as the project specification.

## Where code goes

| Path | What belongs there | Environment |
| --- | --- | --- |
| `src/privacy_bench/` | Standard-library logic: simulator, policy gateway, metrics, trajectory scorer, paired analysis and audit, reports, their CLIs | core, also installed in Harbor |
| `src/privacy_bench/medagentbench/` | MedAgentBench runner, one module per job: `pins`, `sources`, `agents`, `tasks`, `policy`, `runner`, `controls`, `experiment`, `study`, `interactive`, `exposure`, `cli`. Standard library only; Harbor is called as a command | both |
| `src/privacy_bench/medagentbench/embedded/` | Files copied or appended into generated tasks and agents. Any edit changes generated hashes and is a behaviour change | both |
| `scripts/grasp_medagentbench/` | GRASP integration. Its module path is embedded in generated executors; do not rename | Harbor |
| `scripts/*.py` launchers, `scripts/setup/`, `scripts/*.sh` | Thin entry points and platform setup. No logic | either |
| `scripts/build_figures.py`, `scripts/export_figure_pdfs.js`, `docs/figures/` | Figure generator, PDF export, and their committed output. Edit the generator and regenerate; never edit the SVG by hand | core |
| `tests/` | Tests that run in the core environment; Harbor-dependent cases skip when sources are absent | core |
| `tools/harbor/` | Harbor environment definition and tests that need Harbor or GRASP installed | Harbor |
| `data/fixtures/`, `configs/`, `prompts/` | Synthetic cases, experiment and split configuration, versioned prompt additions | n/a |
| `benchmarks/harbor/` | Generated Harbor task-format example; edit the generator, not the output | n/a |
| `docs/`, `docs/decisions/` | Protocols and guides; one-page numbered decision records | n/a |

Rules for placing new work:

- Put logic in a package module with tests. A file in `scripts/` that only starts
  packaged code must stay a launcher.
- `src/privacy_bench/` never imports Harbor or GRASP. The Harbor environment installs
  the package; the core environment never installs Harbor dependencies.
- Do not add a top-level directory, an environment, or a dependency without a
  record in `docs/decisions/`.
- Refactors keep documented commands working and state how unchanged behaviour
  was checked (tests, generated-file hashes, scorer output).

See [decision 0001](docs/decisions/0001-repository-layout.md) for the reasons and
the open items.

## Environment and checks

For the Docker baseline, follow the [host setup and bootstrap guide](benchmarks/harbor/MEDAGENTBENCH.md).
Use Ubuntu under WSL 2 on Windows, Docker Desktop on macOS, and Docker Engine
with Compose on Linux. Run the bootstrap oracles and inspect both rewards before
claiming the baseline works. Report any prerequisite that requires an installer,
administrator access, or user interaction. Live OpenRouter trials require a key
in the shell and owner authorization for model spend.

Use Python 3.12.10 and uv 0.12.18. Run commands from the repository root:

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -m unittest discover -s tests -v
uv run --locked privacy-bench
```

Harbor-side tests run in the Harbor environment:

```sh
uv run --project tools/harbor --locked python -B -m unittest discover -s tools/harbor/tests -v
PYTHONPATH=src uv run --project tools/harbor --locked python -B -m unittest discover -s tests -v
```

For approved dependency changes update pyproject.toml and regenerate uv.lock;
do not hand-edit a lockfile. The Harbor runner has its own pyproject and lockfile.
Do not install its dependencies into the core environment. Do not add API services
or a heavy orchestration framework unless the scoped task needs one.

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
Do not publish, push, or incur paid model/cloud costs without user authorization.
