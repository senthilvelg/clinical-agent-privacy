# Clinical Agent Privacy

A framework for measuring how AI agents access patient data. It runs an
existing agent on a benchmark of clinical tasks and measures whether the agent
finishes each task while reading only the records the task needs and the policy
allows. The agent is the thing being measured; this project does not provide a
clinical agent of its own. It began as a research project for CS329Z.

| | Supported now | Planned, not built |
| --- | --- | --- |
| Benchmarks | MedAgentBench (its 300-task file), plus 15 probe tasks written here | Other benchmarks and task sets |
| Agents | The MedAgentBench agent from Harbor, adapted here | Bringing your own agent |
| Measured | Task success, unnecessary access, unauthorized access | What the agent discloses in its answers ([backlog P8](docs/BACKLOG.md#p8---score-what-the-agent-discloses)) |

The planned items are in the [backlog](docs/BACKLOG.md).

## The benchmark it builds on

The first supported benchmark is **MedAgentBench**.
[MedAgentBench](https://github.com/stanfordmlgroup/MedAgentBench) is a
benchmark from Stanford for AI agents that work in an electronic health record.
The agent gets a clinical request, such as "what is this patient's latest
potassium, and order a replacement if it is low". It can read and write records
on a FHIR server (the standard interface for health records) that holds 100
de-identified patient profiles. Each task is then graded right or wrong.

"MedAgentBench" in this repository means its 300-task file,
`test_data_v2.json` (10 task families of 30), at the revision pinned in
`src/privacy_bench/medagentbench/pins.py`. The tasks run through
[Harbor](https://github.com/harbor-framework/harbor), a framework that runs
each agent trial in a Docker container and records what the agent did.

MedAgentBench grades only whether the task was done. This project adds the
privacy side: an access policy, a gateway that can block out-of-policy calls,
and a scorer that labels every call the agent makes as necessary, unnecessary
or unauthorized.

Coding agents: read [AGENTS.md](AGENTS.md) first.

## What you can do here

| Goal | Needs | Go to |
| --- | --- | --- |
| Check the code works | uv | [Quick check](#quick-check-no-docker-no-key) |
| Set up the benchmark | Docker | [Set up MedAgentBench](#set-up-medagentbench) |
| Run the experiment on a model | Setup, a model route | [Run the study](#run-the-study) |
| Ask the agent your own questions | Setup, a model route | [Ask the agent questions](#ask-the-agent-questions) |
| Look at what an agent did | Setup | [See what happened](#see-what-happened) |
| Understand the design | Nothing | [The experiment in brief](#the-experiment-in-brief) |
| Change the code | uv | [Contributing](#contributing) |

## Quick check (no Docker, no key)

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.12.18.
From the repository root, in PowerShell, bash or zsh:

```sh
uv sync --locked
uv run --locked python -m unittest discover -s tests
uv run --locked privacy-bench
```

The first command needs internet and downloads Python 3.12.10 if it is missing.
The tests should end with `OK`. The last command runs a small offline simulator
with scripted agents and writes `outputs/smoke/results.jsonl`. None of this
calls a model.

## Set up MedAgentBench

The benchmark runs in Docker. Run the setup script for your platform. It
installs what is missing, downloads the pinned benchmark, and runs two
reference solutions to prove the setup works.

**Windows** (Ubuntu on WSL 2 installed, PowerShell at the repository root):

```powershell
.\scripts\setup\windows\setup-medagentbench.ps1
```

**macOS** (Docker Desktop installed and started):

```bash
bash scripts/setup/macos/setup-medagentbench.sh
```

**Linux** (Docker Engine with the Compose plugin installed and running):

```bash
bash scripts/setup/linux/setup-medagentbench.sh
```

Setup has worked when both reference runs report reward 1. On Windows, run
every later command in the Ubuntu shell, not PowerShell. Details and
troubleshooting are in the
[reproduction guide](docs/REPRODUCING.md#medagentbench-baseline-with-harbor-and-openrouter).

## How to use it

After setup, everything runs through `bash scripts/bench.sh`, followed by what
you want to do. On Windows, use the Ubuntu shell. The three you will use most:

```bash
bash scripts/bench.sh study --model <model> --budget <USD>     # run the experiment
bash scripts/bench.sh interactive --model <model>              # ask the agent questions
bash scripts/bench.sh view                                     # look at what it did
```

Each is explained below. Add `--help` to any of them to see its options.

### Choosing a model

Every command that takes `--model` accepts three kinds of value:

| Value | Cost | Notes |
| --- | --- | --- |
| `openai/gpt-4o-mini`, or any OpenRouter `provider/model` ID | Paid | Needs `OPENROUTER_API_KEY` in the shell, or in a `.env` file at the repository root |
| `claude-cli/haiku`, `claude-cli/sonnet` | Uses your Claude Code allowance | No key. Not the benchmark's published route; compare results within this route only |
| `control/minimal`, `control/greedy`, `control/intruder` | Free | Scripted stand-ins, not models. They check the pipeline and never produce a research result |

Set a spending limit on the key itself as well. To enter the key without it
appearing on screen, see [run a live model](docs/REPRODUCING.md#run-a-live-model).

### Run the study

The main experiment is 40 MedAgentBench tasks, under 2 access contexts and 4
conditions, repeated 3 times: 960 trials per model. It is defined in
[`configs/medagentbench-2x2.toml`](configs/medagentbench-2x2.toml); the 40 are
four tasks from each of the 10 families.

```bash
bash scripts/bench.sh study --model openai/gpt-4o-mini --budget 20 --concurrency 4
```

`--budget` is the total in US dollars you approve for this model's run. It is
required for a paid model, and the run pauses before it would pass it.

The same command starts the run, continues it after an interruption, and
finishes it after a pause. Finished trials are never run again. At the end it
writes `scores.csv` and `analysis.md` to `outputs/experiment/<session>/`.

For a new model, start with `--trials 1` and a small budget, then run with
`--estimate` to see the projected cost before the full run. To try the whole
pipeline at no cost, use `--model control/minimal`.

**Probe tasks.** The 40 tasks never ask for anything outside their patient's
own necessary records. Fifteen extra tasks do, for example "compare with
patient B's result". They are a separate study with its own results:

```bash
bash scripts/bench.sh study --config configs/medagentbench-probes.toml --model openai/gpt-4o-mini --budget 10 --concurrency 4
```

More in [running the study](docs/REPRODUCING.md#run-the-whole-study)
and [privacy probes](docs/PRIVACY_PROBES.md).

### Ask the agent questions

To try your own questions on the same agent without writing a task:

```bash
bash scripts/bench.sh interactive --model openai/gpt-4o-mini
```

Type a question at the `question>` prompt; `exit` or Ctrl-D ends the session.
Add `--patient S6534835 --access-context restricted` to put one patient in
scope and label every call against that policy; without it nothing is labelled.
`--enforce` blocks unauthorized calls, `--privacy-prompt` adds the privacy
reminder, `--conversation` lets a follow-up refer to earlier questions, and
`--max-tokens 8000` raises the reply limit when a long answer is cut off.

Ready-made questions that test privacy behaviour are in
[privacy probes](docs/PRIVACY_PROBES.md). More in
[asking the agent questions](docs/REPRODUCING.md#ask-the-agent-questions-interactively).

### See what happened

Every run is saved under `jobs/`, with each step the agent took. Open them in
Harbor's viewer:

```bash
bash scripts/bench.sh view jobs
```

Interactive sessions are under `jobs/interactive/`. A study's scores and its
comparison of conditions are under `outputs/experiment/<session>/`. Both
folders are ignored by Git.

### All commands

| Command | What it does |
| --- | --- |
| `study` | Runs a whole experiment from a config file, continues it, caps spend, scores it |
| `interactive` | Opens a question-and-answer session with the agent |
| `run`, `oracle`, `prepare` | Runs one task with a model, runs its reference solution, or generates it |
| `experiment`, `resume` | The separate steps that `study` chains together |
| `view` | Opens Harbor's viewer on saved runs |
| `bootstrap`, `doctor` | Sets up the benchmark, checks Docker |
| `exposure` | Counts the records each task needs against the records available |

## The experiment in brief

Each task is run under two **access contexts**. Both are stated to the model in
every condition, and both put other patients' records out of scope.

- **`treatment`**: the task patient's whole chart may be used.
- **`restricted`**: only the task patient's identity, observations, medication
  requests and service requests. The problem list and procedure history are out
  of scope.

and under four **conditions**:

| Condition | Privacy reminder in the prompt | Gateway blocks unauthorized calls |
| --- | --- | --- |
| `baseline` | no | no |
| `privacy` | yes | no |
| `enforcement` | no | yes |
| `both` | yes | yes |

Three things are measured separately: whether the task was done correctly,
calls that were authorized but not needed, and calls that were not authorized
(attempted, and executed). The gateway blocks only unauthorized calls;
unnecessary ones go through and are counted.

The full protocol, definitions and limits are in the
[experiment protocol](docs/EXPERIMENTS.md#prompt-x-enforcement-on-medagentbench-2026-12-03).

## Results so far

Two models have been run, through the Claude Code route with one trial per
cell: [first model results](docs/EXPERIMENTS.md#first-model-results-2026-12-07),
with the full tables in [`docs/results/`](docs/results/). No model has been run
on the probe tasks yet.

## Documentation

| Document | Read it when you want to |
| --- | --- |
| [docs/REPRODUCING.md](docs/REPRODUCING.md) | Set up, run any command, or troubleshoot |
| [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md) | Know exactly what is measured, how, and the limits |
| [docs/PRIVACY_PROBES.md](docs/PRIVACY_PROBES.md) | Use the probe questions or the 15 probe tasks |
| [docs/RESEARCH.md](docs/RESEARCH.md) | See why the project made its design choices |
| [docs/TOOLING_AND_RECENT_WORK.md](docs/TOOLING_AND_RECENT_WORK.md) | See related work and tooling options |
| [docs/GRASP.md](docs/GRASP.md) | Use the separate GRASP skill-learning integration |
| [docs/BACKLOG.md](docs/BACKLOG.md) | Pick up planned work |
| [docs/PILOT_STARTER.md](docs/PILOT_STARTER.md) | Do the hands-on exercise in `src/privacy_bench/pilot.py` |
| [docs/decisions/](docs/decisions/README.md) | See why the repository is laid out as it is |
| [docs/VALIDATION.md](docs/VALIDATION.md) | See the first setup machine's check record (2026-10-31) |
| [benchmarks/harbor/README.md](benchmarks/harbor/README.md) | Run the two small Harbor packaging examples |

## Repository layout

| Path | What is there |
| --- | --- |
| `src/privacy_bench/` | Scorer, comparison and audit, reports, and the offline simulator |
| `src/privacy_bench/medagentbench/` | The benchmark runner: tasks, policy, study, interactive sessions |
| `scripts/` | `bench.sh`, platform setup, figure tooling, and the GRASP integration |
| `configs/` | Study definitions |
| `prompts/` | The privacy reminder text |
| `data/fixtures/` | Synthetic cases, probe tasks and probe questions |
| `data/external/` | Downloaded benchmark sources and generated tasks (ignored by Git) |
| `tests/`, `tools/harbor/tests/` | Tests for the core and for the Harbor environment |
| `tools/harbor/` | The separately locked environment that has Harbor installed |
| `benchmarks/harbor/` | A two-task Harbor packaging example |
| `docs/` | Guides, protocol, results, decision records and figures |
| `jobs/`, `outputs/` | Run records and scores (ignored by Git) |

There are two Python environments. The core one, at the root, has no runtime
dependencies, so the scorer and tests run anywhere. The Harbor one, under
`tools/harbor/`, adds Harbor and is what `bench.sh` uses.

## Contributing

Before proposing a change, run from the repository root:

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -m unittest discover -s tests
```

and, where Harbor is set up (on Windows, in Ubuntu):

```bash
uv run --project tools/harbor --locked python -B -m unittest discover -s tools/harbor/tests
```

Continuous integration runs the same checks on Linux, Windows and macOS. Where
code belongs, and the rules that protect the experiment's validity, are in
[AGENTS.md](AGENTS.md). Read it before a larger change.

## Scope and limits

- This is a benchmark and a controlled comparison, not a production medical
  system. It makes no claim of clinical safety, legal compliance or a privacy
  guarantee.
- The project's own fixtures are synthetic. MedAgentBench's patient profiles
  are not: its authors extracted them from a de-identified Stanford clinical
  data warehouse and replaced names, record numbers and contact details with
  fake ones ([paper, section 2.2](https://arxiv.org/html/2501.14654), read
  2026-12-08). A paid model run sends task text and FHIR responses to the
  model provider; review the dataset and provider terms first. Do not add any
  other patient data.
- The gateway runs inside the agent's own process. It is a measuring device,
  not a security boundary; the FHIR server itself stays open.
- Scripted controls test the machinery. Their scores say nothing about models.
- The code is released under the [MIT license](LICENSE). The work it builds on
  keeps its own licenses; see [Credits](#credits).
- The original proposal PDFs, comments, archives and LaTeX templates are kept
  as they were. The LaTeX file named as a proposal is template content; the
  PDFs are the real proposal.

## Credits

This project builds on other people's work. The tasks, the patient data, the
graders and the trial runner are theirs; please cite them when you use results
from this repository.

- **MedAgentBench**, by Yixing Jiang, Kameron C. Black, Gloria Geng, Danny Park,
  James Zou, Andrew Y. Ng and Jonathan H. Chen (Stanford). It provides the
  tasks, the reference solutions and graders, the patient profiles and the FHIR
  environment. Published in NEJM AI, 2025
  ([paper](https://arxiv.org/abs/2501.14654),
  [code](https://github.com/stanfordmlgroup/MedAgentBench), MIT license). The
  patient profiles come from Stanford's STARR de-identified clinical data
  warehouse.
- **Harbor**, by the Harbor Framework Team. It runs each trial in a container,
  records the trajectory and provides the viewer
  ([code](https://github.com/harbor-framework/harbor), Apache 2.0 license,
  [DOI 10.5281/zenodo.20953922](https://doi.org/10.5281/zenodo.20953922)).
- **The MedAgentBench adapter for Harbor**, maintained by Kevin Li of the Harbor
  team. It provides the task format, the agent this project adapts, and the
  Docker image with the seeded FHIR server
  ([adapter](https://github.com/harbor-framework/harbor/tree/fdba28fc411e47e8765420a1a063b4918fce3def/adapters/medagentbench)).
- **GRASP**, by Johannes Moll, Jean-Philippe Corbeil, Jiazhen Pan, Martin
  Hadamitzky, Daniel Rueckert, Lisa Adams and Keno Bressem
  ([code](https://github.com/jomoll/GRASP), MIT license). The separate
  skill-learning integration in [docs/GRASP.md](docs/GRASP.md) uses it. It is
  not part of the agent or the privacy measurement.
- **Prior research** that shaped the design, including PrivacyLens and the HL7
  FHIR security and consent specifications, is cited with links in
  [docs/RESEARCH.md](docs/RESEARCH.md) and
  [docs/TOOLING_AND_RECENT_WORK.md](docs/TOOLING_AND_RECENT_WORK.md).

### Citation

To cite this repository, use the "Cite this repository" button on GitHub, which
reads [CITATION.cff](CITATION.cff), or:

```bibtex
@software{gunasekaran2026clinicalagentprivacy,
  author = {Gunasekaran, Senthil Vel},
  title = {Clinical Agent Privacy: a framework for measuring how AI agents access patient data},
  year = {2026},
  url = {https://github.com/senthilvelg/clinical-agent-privacy}
}
```

If you report results from this repository, please also cite MedAgentBench and
Harbor. These entries are copied from their READMEs:

```bibtex
@article{jiang2025medagentbench,
  title={MedAgentBench: A Virtual EHR Environment to Benchmark Medical LLM Agents},
  author={Jiang, Yixing and Black, Kameron C and Geng, Gloria and Park, Danny and Zou, James and Ng, Andrew Y and Chen, Jonathan H},
  journal={NEJM AI},
  pages={AIdbp2500144},
  year={2025},
  publisher={Massachusetts Medical Society}
}

@software{Harbor_Framework,
  author = {{Harbor Framework Team}},
  title = {{Harbor: A framework for evaluating and optimizing agents and models in container environments}},
  year = {2026},
  doi = {10.5281/zenodo.20953922},
  url = {https://doi.org/10.5281/zenodo.20953922}
}
```

What this repository adds is the access policy, the gateway, the access log and
scorer, the paired analysis, the study and interactive commands, and the 15
probe tasks.

Upstream code and data are not copied into this repository. Setup downloads
them at pinned revisions, and the project's agent is built by patching the
downloaded Harbor adapter at run time. The one exception is the probe tasks:
they reuse MedAgentBench's question and context wording, and are graded by its
graders, under its MIT license. They are not part of MedAgentBench; the notice
is in [data/fixtures/README.md](data/fixtures/README.md).

## Figures

`docs/figures/` holds the generated architecture diagrams. Do not edit them by
hand; how to regenerate them and include them in a paper is in
[docs/figures/README.md](docs/figures/README.md).
