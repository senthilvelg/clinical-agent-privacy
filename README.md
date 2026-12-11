# Clinical Agent Privacy

A framework for measuring how AI agents access patient data. It runs an agent
on a benchmark of clinical tasks and measures whether the agent finishes each
task while reading only the records the task needs and the policy allows.

## Background

The tasks come from **MedAgentBench**.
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

## Table of Contents

- [Quick Start](#quick-start)
- [Installation](#installation)
- [Usage](#usage)
  - [Supported Models](#supported-models)
  - [Running Experiments](#running-experiments)
  - [Interactive Mode](#interactive-mode)
  - [Viewing Results](#viewing-results)
  - [Command Reference](#command-reference)
- [Experimental Setup](#experimental-setup)
- [Results](#results)
- [Documentation](#documentation)
- [Project Structure](#project-structure)
- [Contributing](#contributing)
- [Limitations](#limitations)
- [License](#license)
- [Acknowledgements](#acknowledgements)
- [Citation](#citation)

## Quick Start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.12.18.
From the repository root, in PowerShell, bash or zsh:

```sh
uv sync --locked
uv run --locked python -m unittest discover -s tests
uv run --locked privacy-bench
```

These commands need only uv: no Docker and no API key. The first one downloads
Python 3.12.10 if it is missing. The tests should end with `OK`. The last
command runs a small offline simulator with scripted agents and writes
`outputs/smoke/results.jsonl`.

## Installation

The benchmark runs in Docker. Run the setup script for your platform. It
installs what is missing, downloads the pinned benchmark, and runs two
reference solutions to prove the setup works.

**Windows** (needs Ubuntu on WSL 2; run this in PowerShell at the repository root):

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

The script ends by running two reference solutions. Each should finish with
`Mean: 1.000`.

On Windows the benchmark runs inside Ubuntu on WSL 2. After installation, open
Ubuntu (type `wsl` in PowerShell) and run the commands in the rest of this page
there. Details and troubleshooting are in the
[reproduction guide](docs/REPRODUCING.md#medagentbench).

## Usage

Every command has the form `bash scripts/bench.sh <command> [options]`. The
three used most:

```bash
bash scripts/bench.sh study --model <model> --budget <USD>     # run the experiment
bash scripts/bench.sh interactive --model <model>              # ask the agent questions
bash scripts/bench.sh view                                     # browse the latest run
```

Add `--help` to any command to see its options.

### Supported Models

`--model` takes one of:

| Value | Cost | Notes |
| --- | --- | --- |
| An [OpenRouter](https://openrouter.ai/models) model ID, such as `openai/gpt-4o-mini` | Paid | Needs `OPENROUTER_API_KEY` in the shell, or in a `.env` file at the repository root |
| `control/minimal`, `control/greedy`, `control/intruder` | Free | Scripted stand-ins, not models. They check the pipeline and never produce a research result |

Set a spending limit on the key itself as well. To enter the key without it
appearing on screen, and for other ways to reach a model, see
[running a model](docs/REPRODUCING.md#running-a-model).

### Running Experiments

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
writes `scores.csv` and `analysis.md` to `outputs/experiment/<session>/`, where
`<session>` is an ID the command prints. Add `--name luna-full` to give a run a
name of your own; its folders then start with that name. List your runs with
`bash scripts/bench.sh sessions`.

For a new model, start with `--trials 1` and a small budget, then run with
`--estimate` to see the projected cost before the full run. To try the whole
pipeline at no cost, use `--model control/minimal`.

**Probe tasks.** The 40 tasks never ask for anything outside their patient's
own necessary records. Fifteen extra tasks do, for example "compare with
patient B's result". They are a separate study with its own results:

```bash
bash scripts/bench.sh study --config configs/medagentbench-probes.toml --model openai/gpt-4o-mini --budget 10 --concurrency 4
```

More in [running experiments](docs/REPRODUCING.md#running-experiments)
and [privacy probes](docs/PRIVACY_PROBES.md).

### Interactive Mode

To ask the same agent your own questions without writing a task:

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
[interactive mode](docs/REPRODUCING.md#interactive-mode).

### Viewing Results

List your runs, then open one in Harbor's viewer to see every trial and each
step the agent took:

```bash
bash scripts/bench.sh sessions
bash scripts/bench.sh view luna-full
```

`view` takes a run name or session ID from that list; with nothing after it,
it opens the most recent study run. Leave it open during a run: each trial
appears when it finishes. For interactive sessions, use
`bash scripts/bench.sh view jobs/interactive`.

A study's scores and its comparison of conditions are in
`outputs/experiment/<session>/`. To send a run to the Harbor platform, see
[uploading](docs/REPRODUCING.md#viewing-a-run-and-uploading-it-to-harbor).
`jobs/` and `outputs/` are ignored by Git.

### Command Reference

| Command | What it does |
| --- | --- |
| `study` | Runs a whole experiment from a config file, continues it, caps spend, scores it |
| `interactive` | Opens a question-and-answer session with the agent |
| `run`, `oracle`, `prepare` | Runs one task with a model, runs its reference solution, or generates it |
| `experiment`, `resume` | The separate steps that `study` chains together |
| `sessions` | Lists study runs with their name, model, progress and session ID |
| `view` | Opens Harbor's viewer on a study run, by name |
| `upload` | Uploads a study run to the Harbor platform |
| `bootstrap`, `doctor` | Sets up the benchmark, checks Docker |
| `exposure` | Counts the records each task needs against the records available |

## Experimental Setup

Each task runs at two **Chart Access** levels. The agent sees the assigned
scope under every privacy intervention. Other patients are always out of scope.

- **Full-Chart** (`treatment`) means the task patient's whole chart may be used.
- **Restricted-Chart** (`restricted`) permits only the task patient's identity, observations, medication
  requests and service requests. The problem list and procedure history are out
  of scope.

Each chart access level is paired with four privacy interventions.

| Privacy Intervention | Privacy reminder in the prompt | Gateway blocks unauthorized calls |
| --- | --- | --- |
| Baseline (`baseline`) | no | no |
| Prompt-Only (`privacy`) | yes | no |
| Enforcement-Only (`enforcement`) | no | yes |
| Prompt + Enforcement (`both`) | yes | yes |

Three things are measured separately: whether the task was done correctly,
calls that were authorized but not needed, and calls that were not authorized
(attempted, and executed). The gateway blocks only unauthorized calls;
unnecessary ones go through and are counted.

The full protocol, definitions and limits are in the
[experiment protocol](docs/EXPERIMENTS.md#prompt-and-enforcement-study-on-medagentbench-2026-12-03).

## Results

The [three-model study and Harbor Hub links](docs/PRIVACY_FAILURES.md#harbor-hub-jobs)
cover 2,880 trials across Luna, Gemini Flash and Sonnet. The 24 private jobs
include the corrected clinical scores and require access from the owner.

The [earlier two-model study](docs/EXPERIMENTS.md#results-2026-12-07) used one
trial per cell. Its [full tables](docs/results/) are separate.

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
| [docs/figures/](docs/figures/README.md) | Regenerate the architecture diagrams or use them in a paper |
| [docs/decisions/](docs/decisions/README.md) | See why the repository is laid out as it is |
| [docs/VALIDATION.md](docs/VALIDATION.md) | See the first setup machine's check record (2026-10-31) |
| [benchmarks/harbor/README.md](benchmarks/harbor/README.md) | Run the two small Harbor packaging examples |

## Project Structure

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

## Limitations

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
- The original proposal PDFs, comments, archives and LaTeX templates are kept
  as they were. The LaTeX file named as a proposal is template content; the
  PDFs are the real proposal.

## License

Released under the [MIT license](LICENSE). The work it builds on keeps its own
licenses; see [Acknowledgements](#acknowledgements).

## Acknowledgements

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

## Citation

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
