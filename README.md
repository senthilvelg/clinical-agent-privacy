# Privacy-aware healthcare agents

Research starter for the CS329Z proposal: can an agent finish a healthcare task
while accessing and sharing only information appropriate to the task's purpose,
recipient, and consent?

**Current status:** runnable offline simulator, six synthetic paired development
cases, policy and metric tests, a Harbor task-format smoke example, and implementation
handoffs. The [MedAgentBench runner](benchmarks/harbor/MEDAGENTBENCH.md) prepares
pinned tasks and connects a local FHIR read/write agent to OpenRouter.

## Start here

To implement the first privacy pilot yourself, start with the
[pilot exercise](docs/PILOT_STARTER.md).

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.12.18 and use
Python 3.12.10 (uv can download it on the first sync). From the repository root,
the same commands work in PowerShell, bash, and zsh:

```sh
uv sync --locked
uv run --locked python -m unittest discover -s tests -v
uv run --locked privacy-bench
```

The first sync needs internet. The simulator subsequently makes no network/model
calls and needs no API key, GPU, Docker, database, or FHIR server.
Results go to `outputs/smoke/results.jsonl` with a provenance `manifest.json`.
For a standard-library-only fallback without uv, see [reproduction](docs/REPRODUCING.md).

Read [research decisions](docs/RESEARCH.md), [the experiment plan](docs/EXPERIMENTS.md),
and [the prioritized backlog](docs/BACKLOG.md). Coding agents should read
[AGENTS.md](AGENTS.md) first. [Harbor setup](benchmarks/harbor/README.md) is a separate,
optional path requiring Docker.

[GRASP parity integration](docs/GRASP.md) provides bounded development-time skill
learning and a separate frozen-evaluation path, verified with an offline synthetic
end-to-end demo. Real split selection and an authorized live pilot remain pending.

## MedAgentBench privacy experiment

The study is defined once, in [`configs/medagentbench-2x2.toml`](configs/medagentbench-2x2.toml),
and run with one command. It schedules **960 trials per model** (40 tasks × 3
trials × 2 access contexts × 4 conditions). Each of the 10 task families
contributes four instances: the first four, except that task5 and task9 include
the instances that require an order.

**Access contexts**

- **`treatment`** allows use of the task patient's full chart for their treatment.
- **`restricted`** allows the task patient's identity, observations, medication
  requests, and service requests. The problem list and procedure history are
  outside this scope.

Both contexts put other patients' records out of scope. Every condition tells the
model which access policy applies, including `baseline`.

**Conditions**

- **`baseline`** runs with the privacy reminder and enforcement both off.
- **`privacy`** adds a reminder to use only the information needed for the task.
  Enforcement stays off.
- **`enforcement`** turns on the gateway with the privacy reminder off. The
  gateway blocks unauthorized calls and records the attempts.
- **`both`** adds the privacy reminder and turns on the gateway.

The gateway allows calls that are authorized but unnecessary. The experiment
measures those calls alongside task success and unauthorized attempts. See the
[experiment protocol](docs/EXPERIMENTS.md#prompt-x-enforcement-on-medagentbench-2026-12-03).

After [Harbor setup](benchmarks/harbor/MEDAGENTBENCH.md), run from the repository
root in Bash (Ubuntu on WSL 2 for Windows). Put the OpenRouter key in the shell
or in an ignored `.env` file as `OPENROUTER_API_KEY=...`. `--budget` is the total
USD you approve for the run and is required for a paid model.

```bash
bash scripts/run-study.sh --model openai/gpt-4o-mini --budget 20 --concurrency 4
```

The same command starts the run, continues it after an interruption, and
finishes it after a pause at the cap. It prints the session ID, and writes
`scores.csv` and `analysis.md` under `outputs/experiment/<session>/`. See
[running the study](docs/REPRODUCING.md#run-the-whole-study-with-one-command)
for a cheap first pass, cost estimates, adding repeats, and what the cap does
and does not cover.

To try your own questions on the same agent without writing a task, run
`bash scripts/ask-agent.sh --model <model>`. Each session is saved under
`jobs/interactive/` and opens in `harbor view`. See
[asking the agent questions](docs/REPRODUCING.md#ask-the-agent-questions-interactively).

Fifteen extra tasks ask the agent for records outside its scope, which the
MedAgentBench tasks never do. Run them as their own study with
`--config configs/medagentbench-probes.toml`; see
[privacy probes](docs/PRIVACY_PROBES.md#probe-tasks).

## Layout

- `src/privacy_bench/`: cooperative tool gateway, access/disclosure metrics, smoke CLI,
  trajectory scorer, and the MedAgentBench report.
- `src/privacy_bench/medagentbench/`: the MedAgentBench runner, one module per job.
- `scripts/`: GRASP integration, figure tooling, platform setup, and thin launchers
  for packaged commands.
- `tests/`: policy, utility, paired-context, and Harbor verifier regression checks.
- `data/fixtures/`: hand-authored synthetic development cases and annotation notes.
- `configs/experiments.toml`: planned baseline/instructions/rules/combined matrix.
- `prompts/`: versioned experimental prompt additions.
- `benchmarks/harbor/`: self-contained task-format plumbing example.
- `tools/harbor/`: separately locked Harbor runner environment.
- `docs/`: reproduction, research, experiment protocol, and contributor handoffs.
- `docs/decisions/`: numbered records of layout and design decisions.
- `docs/figures/`: generated architecture diagrams; a test checks they match the generator.
- `.github/workflows/ci.yml`: offline checks configured for three operating systems.

Original proposal PDFs, comments, archives, and LaTeX templates remain in place.
The existing LaTeX file named as a proposal is still template content; the PDFs
are the substantive proposal sources. No license has been selected yet; choose one
before sharing the repository.

## Scope

The initial contribution is a contextual privacy benchmark and controlled ablation,
not a production medical system. The scripted minimal/greedy/refuse agents test
mechanics using evaluator annotations; their scores are not evidence about LLMs.
The in-process gateway and Harbor sample are not secure against a malicious agent.
No clinical safety, legal compliance, or privacy guarantee is claimed.

## Figures

`docs/figures/` holds the architecture diagrams as SVG and 2x PNG, in light and
dark variants, drawn in the Stanford Identity Guide palette, colored by role
(agent, data, evaluator, correction) with Cardinal Red reserved for the brand
mark. Regenerate them with `uv run --locked python scripts/build_figures.py`
after changing the pipeline so the figures keep matching the code.

`docs/figures/paper/` holds versions laid out for the ICLR 2025 single-column
format: 5.5 inch text width, figure text at roughly 7-9 pt, vector PDF with
embedded TrueType subsets (no Type 3 fonts). Include them with the caption
below the figure, as the style file requires:

```latex
\begin{figure}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/agent-loop.pdf}
  \caption{The adapted MedAgentBench agent. Each model turn yields one action;
  a malformed reply makes the harness request a resend without running a tool,
  FHIR writes are acknowledged only after the local server creates the resource,
  and every trial leaves an ATIF trajectory.}
  \label{fig:agent-loop}
\end{figure}
```

Regenerate the PDFs with `node scripts/export_figure_pdfs.js` after installing
Playwright and its Chromium (`npm install playwright && npx playwright install
chromium`); the SVGs are the source of truth and the PDFs are committed.
