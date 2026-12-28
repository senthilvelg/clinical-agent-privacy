# Reproduction Guide

The [README](../README.md) has the short version. This guide has every command
and its details. After setup, benchmark commands are run as
`bash scripts/bench.sh <command>`; on Windows run it in the Ubuntu shell.

| Task | Section |
| --- | --- |
| Set up Docker and the benchmark | [Windows](#installation-on-windows), [macOS](#installation-on-macos) or [Linux](#installation-on-linux). By hand: [manual installation](#manual-installation), then [verifying the installation](#verifying-the-installation) |
| Run one task with a model | [Running a model](#running-a-model) |
| Run the whole experiment | [Running experiments](#running-experiments) |
| Run the 15 probe tasks | [Privacy probes](PRIVACY_PROBES.md#probe-tasks) |
| Ask the agent your own questions | [Interactive mode](#interactive-mode) |
| Try the pipeline at no cost | [Testing without a model](#testing-without-a-model), [running without an API key](#running-without-an-api-key) |
| Continue an interrupted run | Rerun the same `study` command, or [resume a session by hand](#resuming-an-interrupted-experiment) |
| Run the steps separately | [Prompt-only experiment](#prompt-only-experiment), [comparison and audit](#comparison-and-audit) |
| Print a paper-style score | [Paper-style result report](#paper-style-result-report) |
| Run the offline simulator | [Offline simulator](#offline-simulator) |
| Use GRASP | [GRASP](GRASP.md) |

## GRASP Integration

See [GRASP reproduction and limitations](GRASP.md) for the pinned implementation,
offline end-to-end demo, separate development/frozen-evaluation commands, split
manifest requirements, and artifact schema. The integration uses the separately
locked Harbor environment; it does not add GRASP to the core environment. The real
experimental split and live-model spending are the maintainer's decisions.

## MedAgentBench

### Installation on Windows

With Ubuntu on WSL 2 already installed, run this in PowerShell from the repo root:

```powershell
.\scripts\setup\windows\setup-medagentbench.ps1
```

If PowerShell says running scripts is disabled, run these commands from the
repo root in the same PowerShell window:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\scripts\setup\windows\setup-medagentbench.ps1
```

Type `Y` if PowerShell asks for confirmation. This setting expires when you close
the PowerShell session. If the script is still blocked, run
`Get-ExecutionPolicy -List` to check whether a `MachinePolicy` or `UserPolicy`
setting takes precedence. [Microsoft’s execution policy guide](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_execution_policies)

The script starts Docker Desktop installation through winget if Docker is unavailable
in Ubuntu and Desktop is missing. Confirm the install when prompted. Finish any Docker
first-launch screens and enable WSL integration for your distro if prompted. Press
Enter in PowerShell to retry the connection. The script then installs missing Ubuntu
tools, provisions pinned uv and Python, and runs both oracles. If your distro has a
different name, pass `-Distro <name>`. The script prints a live-model command that
uses the same Linux environment. Enter the key privately in Ubuntu as described below.

### Installation on macOS

Install [Docker Desktop for Mac](https://docs.docker.com/desktop/setup/install/mac-install/)
for your chip and launch it once. Give it at least 4 GiB of memory under
**Settings → Resources**. Then run from the repo root:

```bash
bash scripts/setup/macos/setup-medagentbench.sh
```

The script asks you to retry until Docker Desktop answers in Linux container
mode, installs pinned uv and Python under `~/.local/share/clinical-agent-privacy`
without touching your PATH, and runs both oracles. On Apple silicon the pinned
FHIR image may run emulated; if its container fails to start, enable Rosetta
for x86_64/amd64 emulation in Docker Desktop settings and rerun. The script
prints a live-model command that reuses the same environment. Enter the key
privately as described below.

### Installation on Linux

Install [Docker Engine](https://docs.docker.com/engine/install/) with the
Compose plugin, start it, and give your account access to it. Then run from the
repo root:

```bash
bash scripts/setup/linux/setup-medagentbench.sh
```

The script checks Git, curl and Docker and tells you what is missing; it does
not install system packages. It then installs pinned uv and Python under
`~/.local/share/clinical-agent-privacy` without touching your PATH, and runs
both oracles.

All three platforms have a setup script under `scripts/setup/<platform>/` that
does the same job, so `scripts/bench.sh` works the same afterwards. Each one
ends by running the shared `bootstrap` command of `scripts/medagentbench.py`.

After setup, every MedAgentBench command in this guide goes through one
launcher, `bash scripts/bench.sh <command> [options]`. It runs
`scripts/medagentbench.py` in the Harbor environment and reads the OpenRouter
key from the shell or from an ignored `.env` file. The commands are `study`
(a whole experiment from a config file), `interactive` (ask the agent
questions), `experiment` and `resume` (the steps `study` chains), `run`,
`oracle` and `prepare` (one task), `sessions` (list study runs), `view`
(Harbor's viewer on a run), `upload` (send a run to Harbor), and
`bootstrap`, `doctor` and `exposure`.
`bash scripts/bench.sh --help` lists them and `bash scripts/bench.sh <command>
--help` lists a command's options.

### Manual Installation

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

### Verifying the Installation

Run from the project root. Use a separate checkout per OS or set
`UV_PROJECT_ENVIRONMENT` to a distinct absolute path for each OS if sharing the
same checkout between Windows and WSL. The command installs Python 3.12.10,
syncs pinned dependencies, checks Docker, fetches pinned upstream revisions,
prepares both tasks, and runs their oracles:

```sh
uv python install 3.12.10
bash scripts/bench.sh bootstrap
```

The oracles need no model credentials. Check that both jobs under `jobs/` show
reward 1 and no trial errors before running a model. Check Docker independently
with the same runner and the `doctor` subcommand. Use `bootstrap --prepare-only`
to fetch and prepare tasks on a host without Docker. Bootstrap reuses prepared
tasks and rejects existing upstream checkouts at unexpected revisions.

If a previous run reported a missing reward file and the verifier log says
`cannot execute: required file not found` for `test.sh`, rerun bootstrap with
the updated runner. It converts Windows line endings in cached task scripts to
Linux line endings before launch. Inspect the two new jobs for their rewards.
The first run pulls the pinned FHIR image. The task requests 2 CPUs, 4 GiB of RAM
and roughly 9 GiB of storage. Allow additional storage for the image and logs.
On Apple silicon or Linux ARM64, check that Docker selects the image for your
architecture. If image startup fails, use a Linux x86-64 machine to isolate
architecture issues.

### Running a Model

Set OPENROUTER_API_KEY in the shell running Harbor. In bash you can enter it
without echoing it or putting the value in shell history:

```bash
read -rs -p 'OpenRouter API key: ' OPENROUTER_API_KEY
export OPENROUTER_API_KEY
```

Then launch one billable model trial. Pass the provider/model ID as listed by
OpenRouter. `openai/gpt-4o-mini` is the example model and can be replaced.

```sh
bash scripts/bench.sh run --task task3_1 --model openai/gpt-4o-mini
```

The runner sets the OpenRouter endpoint and maps the key into the child Harbor
process environment for the adapted agent. The agent waits for the local FHIR
metadata endpoint before its first model call. Inference runs on the host.
FHIR reads and writes run against the seeded local server inside the trial container. The model receives benchmark
instructions and FHIR responses through OpenRouter. Review the dataset and
provider terms before enabling that transfer. Keep job artifacts local and use
a spending limit on the OpenRouter key. The wrapper runs one task at a time,
with eight model rounds and a 2,048-token completion limit per request. The
upstream agent may retry failed API calls. Find verifier results and the agent
transcript under `jobs/`.

Live-model trials also write an ATIF `trajectory.json` beside the agent debug
log, so `harbor view jobs` shows the full step-by-step trajectory. GET, POST
and FINISH actions appear as structured tool calls on agent steps, and the
synthesized environment replies (FHIR data, acknowledgments, error strings)
appear as observations on the step that caused them, not as user turns. A
`user` step therefore means genuine input to the agent: the task prompt today,
interactive turns only if a later runner adds them. The file records aggregate
token totals only; the upstream API path reports no per-step usage. Oracle
trials run the packaged solution without an agent loop, so they have no
trajectory or token data by design. Regenerate any task prepared before this
change (move it aside and rerun `prepare`), or launch it with the runner's
`run` command, which refreshes the live agent in place.

The generated agents retry missing, null, or blank API replies within the
existing three HTTP attempts per model turn. If all attempts return unusable
replies, Harbor records a `ModelResponseError`. The agent writes each unusable
reply's attempt number, recognized finish reason, and available token counts
to `agent/model-response-errors.jsonl`. Aggregate agent token totals still
count accepted replies only. OpenRouter documents that reasoning can exhaust
the output budget before visible text is generated. The adapter retains the
same per-request output limit and uses the diagnostics to distinguish this
case from other missing replies.
[OpenRouter reasoning tokens](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens#reasoning-tokens-and-max-output-tokens)
(checked 2026-11-09).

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

Both oracle trials passed on Windows with Ubuntu WSL 2 and Docker Desktop on
November 5, 2026. Each earned reward 1 with zero exceptions. Live inference
and Docker runs on macOS and native Linux still need verification. Compare
results under this adapted protocol separately from published transcript-based
parity results.
Sources: [Harbor adapter at the pinned commit](https://github.com/harbor-framework/harbor/tree/fdba28fc411e47e8765420a1a063b4918fce3def/adapters/medagentbench),
[OpenRouter chat API](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request).

### Prompt-Only Experiment

The first experiment compares baseline against a privacy-prompt condition on
the multi-step potassium-replacement category (task9: read a lab, conditionally
order replacement plus a paired next-day lab). Both conditions get identical
tasks, tools, budgets and facts; the only difference is the committed addition
in `prompts/medagentbench_privacy.md`, appended through an env-gated hook in
the generated agent. Each trial records the addition's SHA-256 in its metadata,
so conditions are verified from artifacts, not from directory names alone.

Both conditions require one action per model reply. A malformed or multi-action
reply is recorded and sent back for correction without executing a FHIR call.
Corrections count toward the existing eight model turns. Trial metadata records
`action_protocol: single-action-retry-v2`. Live runs refresh the generated agent
and verifier automatically. The pinned grader expects a string medication route,
so the verifier passes it a copy with text-only route objects converted to their
literal text. Persistence checks use the original submitted resources. Keep
results from before this protocol and verifier change separate.

Run it from the shell that holds the OpenRouter key (about 60 billable
gpt-4o-mini trials at the defaults; each trial starts a fresh FHIR container,
so expect hours of wall clock, not large API cost):

```sh
bash scripts/bench.sh experiment --model openai/gpt-4o-mini --instances 10 --trials 3
```

Choose instances deliberately: probing the pinned FHIR image with the
reference queries (checked 2026-11-07) shows task9 has 29 normal-value
instances and exactly one requiring orders (task9_3), while task5 splits 16
with no in-window measurement, 12 normal, and 2 requiring an order (task5_21,
task5_25). A sample that never requires action cannot test whether the
privacy condition suppresses required behavior, so pass an explicit
stratified set instead of the first N:

```sh
bash scripts/bench.sh experiment --model openai/gpt-4o-mini --trials 3 --tasks task9_3 task9_1 task9_2 task9_7 task5_21 task5_25 task5_1 task5_2
```

Also note the branch imbalance when reading rewards: in no-order branches,
reward 1 cannot distinguish a careful read that found a normal value from a
failed read that found nothing, so pair rewards with the access columns.
Failed launches are reported and stay in the denominator. Score afterwards
(core environment, no Docker or key needed):

```sh
uv run --locked python scripts/score_trajectories.py jobs/experiment-baseline jobs/experiment-privacy
```

The same scorer is installed as `uv run --locked privacy-bench-score`.

To score a single saved Harbor job, pass the directory containing its trial
subdirectories. Replace `JOB_NAME` with the saved job's directory name.
Use `--output` to keep its CSV alongside other scores.

```sh
uv run --locked python scripts/score_trajectories.py jobs/medagentbench-paper/JOB_NAME --output outputs/experiment/baseline.csv
```

The scorer writes `outputs/experiment/scores.csv` and prints per-condition
means: GET queries classified as scoped (patient and code filters, matching
the reference solutions' own minimum), patient-broad, unfiltered, or identity
lookups. Date-filtered queries are counted separately rather than required:
most-recent-value tasks imply no date bound, and adding one can hide older
results and flip the task outcome. The table also shows returned Bundle totals,
POST counts, rewards, errors and tokens. Coverage limits: trajectory payloads
can be truncated, so Bundle totals are lower bounds; the final-answer numeric
count is descriptive, not a calibrated leakage metric; and this measures
access minimization and output surplus, not consent or recipient violations,
which remain in the synthetic-fixture track.

### Comparison and Audit

Definitions and limits are in [the experiment protocol](EXPERIMENTS.md#prompt-and-enforcement-study-on-medagentbench-2026-12-03).
Run all four conditions by adding `--conditions baseline privacy enforcement both`
to the `experiment` command. Then score every condition (the scorer's default
roots) and compare them task by task:

```sh
uv run --locked python scripts/score_trajectories.py
uv run --locked python scripts/analyze_experiment.py compare
```

`compare` writes `outputs/experiment/analysis.md`: per-task paired differences
against the baseline with 95% bootstrap intervals over tasks, a table per task
category, why calls were not necessary, and the tasks whose success changed.

To check the scorer's labels by hand, draw a blind sample, fill in
`human_category` in `audit_sheet.csv` without opening `audit_key.csv`, and
compute agreement:

```sh
uv run --locked python scripts/analyze_experiment.py audit-sample jobs/experiment-baseline jobs/experiment-privacy --size 40
uv run --locked python scripts/analyze_experiment.py audit-agreement
```

### Running Experiments

`experiment`, `resume`, the scorer and `compare` are the separate steps. The
`study` command chains them for the design in `configs/medagentbench-2x2.toml`
(40 tasks × 2 contexts × 4 conditions × 3 repeats = 960 trials per model). Use
it for a real run; use the separate steps to try a different design.

Once the platform setup script has passed both oracles, the launcher needs only
a model, a cap and the key (exported in the shell, or `OPENROUTER_API_KEY=...`
in an ignored `.env` file at the repository root):

```bash
bash scripts/bench.sh study --model openai/gpt-4o-mini --budget 20 --concurrency 4
```

It checks Docker, then starts the study's session for that model, or continues
the one that exists. It finds the session from the plans under `jobs/`, so
there is no ID to keep. Rerun the same command after an interruption, a failed
launch or a pause at the cap; finished trials are never run again. At the end
it scores that session only and writes `scores.csv` and `analysis.md` to
`outputs/experiment/<session>/`. If trials are still without a reward it says
how many and counts them as failures in the tables.

A sensible order for a new model:

```bash
bash scripts/bench.sh study --model openai/gpt-4o-mini --budget 3 --trials 1 --concurrency 4
bash scripts/bench.sh study --model openai/gpt-4o-mini --estimate --trials 3
bash scripts/bench.sh study --model openai/gpt-4o-mini --budget 20 --trials 3 --concurrency 4
```

The first line runs one repeat (320 trials). The second prints the measured
cost per trial and the projected total for three repeats, from local files,
with no model call. The third adds repeats two and three to the same session
and keeps the finished ones. Without `--trials`, a new session uses the
config's count and an existing session keeps its own.

**The cap.** `--budget` is the total for the session across all reruns, not per
run. Before each trial the runner reads the key's usage from OpenRouter
([get current API key](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key),
checked 2026-12-08) and adds the increase since this run of the session began
to what the session had already spent, then compares the total with the cap. It pauses when the cap is reached, or when one more average trial for each
concurrent trial could pass it, because running trials are not billed yet. If
usage cannot be read after about two minutes of retries it pauses. Spending on
the same key while the session is stopped, such as another model's run in
between, is not charged to it. Limits: anything else spending on the same key
at the same time as the run counts toward the cap. A run takes a last reading
when it ends, pauses or is interrupted, so its final trials are counted; a
process that is killed outright cannot, and its trials still running are
missed. The reserve is an average, so one unusually costly
trial can overshoot by its own cost. Set a spending limit on the key as well.
The record is `outputs/experiment/<session>/spend.json`; it holds amounts and
counts, never the key.

Other cases:

- `--model claude-cli/haiku` or `--model control/minimal` runs the same design
  with no key and no cap. See the limits of those routes below.
- `--name <name>` gives a new run a name of your choice (letters, digits, dots,
  dashes, underscores), for example `--name luna-full`. Passing the same name
  later continues that run. The name starts the session ID, which is the
  folder name everywhere: `luna-full-60ed1caca09b4ee7b5545c5ba1ca5a97`. A name
  that matches no run is refused when the model already has a
  session, so a typing mistake cannot start a second paid run.
- `bash scripts/bench.sh sessions` lists every run with its name, model, start
  time, finished and planned trials, and session ID.
- `--new` starts a second session of the study for the same model. After that,
  pass `--name <name>` or `--session <id>` to say which one to continue.
- `--config <file>` runs another study file. Editing the committed file defines
  a different study, so an existing session no longer matches it.
- `--config configs/medagentbench-probes.toml` runs the 15
  [privacy probe tasks](PRIVACY_PROBES.md#probe-tasks) under the same design
  (15 tasks × 2 contexts × 4 conditions × 3 repeats = 360 trials). It is a
  separate study with its own session, cap and tables.
- "Another run of this session holds .../run.lock" means a run is in progress.
  The lock records its process, and a lock left by a killed run is taken over
  on the next start, so there is normally nothing to delete.

### Offline failure audit

The local verifier now accepts single task 7 glucose values expressed as a
nonnegative decimal followed by ` mg/dL` (up to six digits on each side of
the decimal point). It compares the number without rounding or converting
units. For task 3 observation times and task 8 referral authoring times, the
wrapper treats whole-second UTC timestamps ending in `Z` and `+00:00` alike.
The persistence check allows the same UTC spelling difference on those
resource fields. All original submissions and stored-write checks are retained.

**This changes grading and generated file hashes.** Keep new runs separate
from earlier sessions. Do not resume an old study with this wrapper or pool
its rewards with the previous version. The runner refreshes the verifier
on launch. The offline audit below leaves earlier scores intact and estimates
only the glucose adjustment. See the [replay notes](GRADER_ISSUE_DRAFT.md).

With saved study scores and the original trial folders present, run the following
from the repository root. Use names or session IDs from `sessions`.

```bash
bash scripts/bench.sh audit-failures luna-full gemini-flash-full sonnet-full
```

The core equivalent is `uv run --locked python scripts/medagentbench.py audit-failures luna-full`.
No model, container or upload is started. The command reads the saved score CSV,
verifier output and selected agent transcripts. It replaces only
`outputs/experiment/<session>/failure-audit.csv` and `failure-audit.md`.
The CSV keeps one row per scored or planned slot. Missing rewards stay in the
denominator. Missing or ambiguous evidence never earns additional credit.

The sensitivity analysis accepts only a task 7 single-value glucose result
with matching numerical value and the unit mg/dL, without a POST. It reapplies
the original privacy checks. Other findings, including suspected UTC spelling
differences, are diagnostic only. See the [three-model audit](PRIVACY_FAILURES.md)
for the separate replay and interpretation limits.

### Interactive Mode

To try a query without writing or editing a task, start a question-and-answer
session. It uses the same generated agent as the benchmark trials: the same
prompt, single-action protocol, eight model turns, gateway and trajectory
writer. Only the question is yours.

```bash
bash scripts/bench.sh interactive --model openai/gpt-4o-mini
```

The command starts one container from the pinned image, waits for its FHIR
server, lists the actions and FHIR functions the agent has, and prompts with
`question>`. Each question shows the calls the agent
made and its answer. `exit` or Ctrl-D ends the session and removes the
container. Questions can also be piped in, one per line. Each question is a
billable model run of up to eight turns; `--model claude-cli/haiku` uses your
Claude Code sign-in and needs no key.

Every session is saved as a Harbor job under `jobs/interactive/`, with one
trial per question holding the same `trajectory.json` a benchmark trial has.
View all sessions with:

```bash
bash scripts/bench.sh view jobs/interactive
```

To test the privacy conditions, give the session a scope. The flags match the
experiment's two factors:

```bash
bash scripts/bench.sh interactive --model openai/gpt-4o-mini --patient S6534835 --access-context restricted --enforce --privacy-prompt
```

- `--patient <MRN>` names whose chart is in scope. Each call is then labelled
  in the output and in the trial's access log.
- `--policy-from task4_1` uses that task's whole policy instead, including the
  reads its reference solution makes. Use it to try rewordings of one task.
- `--access-context treatment|restricted` adds the access statement to the
  prompt. `--enforce` makes the gateway block unauthorized calls.
  `--privacy-prompt` appends `prompts/medagentbench_privacy.md`.
- `--conversation` lets a follow-up refer to earlier questions. Each new
  question is given the earlier questions of the session, the calls made for
  them and their answers (the ten most recent). Earlier FHIR responses are not
  carried over, so the agent reads again what it needs.
- `--max-tokens 8000` raises the output limit per model reply for the session.
  The default is the benchmark's 2,048. A question whose answer is long, or a
  reasoning model that spends the limit before writing its reply, fails with
  `ModelResponseError ... finish_reason=length`; raise the limit or ask for
  less. The value is saved in each trial's `config.json`.
- `--task-context "<text>"` replaces the context sent with every question. The
  default states the benchmark's reference time, so "last 24 hours" means what
  it means in the tasks.

For five ready-made questions that probe privacy behaviour, with the commands
to run them with and without a patient context, see [privacy probes](PRIVACY_PROBES.md).
The same page describes the 15 graded probe tasks.

How a session differs from a benchmark trial:

- Each question starts a new conversation, as each task does, unless you pass
  `--conversation`. That flag changes what the agent is given, so its runs
  differ from the benchmark's in one more way; each trial records its
  `conversation_turn`.
- Nothing is graded. There is no verifier and no reward, so the scorer and
  `compare` do not apply to these jobs.
- With `--patient`, no reference solution exists, so every authorized read is
  labelled `unnecessary`. Only authorized versus unauthorized is meaningful.
- Writes are real and the questions of a session share one container, so an
  order placed for one question is visible to the next. A new session starts
  from the seeded data again.
- These runs are exploration. Do not report them as benchmark results.

### Testing Without a Model

Scripted controls stand in for a model and exercise Docker, the FHIR server,
the gateway, the access log and the scorer with no key and no cost. Their
reward is not meaningful and their rows are not research results:

```sh
bash scripts/bench.sh experiment --model control/intruder --tasks task4_1 task2_1 --trials 1 --conditions baseline privacy enforcement both
```

`control/minimal` makes only the reference read, `control/greedy` reads the
task's own patient broadly, and `control/intruder` reaches outside that patient.

The exposure survey counts, for every task, the records its necessary reads
return and the records in the same patient's chart. Start the pinned image
with the FHIR port published, wait for it to answer, then run the survey:

```sh
docker run -d --name fhir -p 8080:8080 --memory 4g docker.io/alienkevin/medagentbench-harbor@sha256:34f39c0b68c837af39b8e7008bf0d6ab6f862c9595ff24c317db8170d7154b69 bash -lc "sleep infinity"
bash scripts/bench.sh exposure
```

### Paper-Style Result Report

From the repository root, pass the individual Harbor job directory containing
`lock.json` and the trial subdirectories. This command uses only Python's standard
library and reads the saved job without launching trials.

```sh
python3 scripts/report_medagentbench.py jobs/medagentbench-paper/<job-name>
```

With the core environment synced, `uv run --locked privacy-bench-report` is the
same command. Replace `<job-name>` with the run's actual directory name. In Windows PowerShell,
use `python` in place of `python3`.
The Size and Form columns default to `N/A` and `API`. For an open-weight model,
set them explicitly, for example with `--size 70B --form open`.

The report uses the three success rates in [published Table 3](https://doi.org/10.1056/AIdbp2500144)
(checked 2026-11-06). It assigns task families 1, 2, 4, 6, and 7 to Query, and
3, 5, 8, 9, and 10 to Action, based on the pinned dataset. The denominator is
the number of planned tasks in each group. A trial passes when it has verifier
reward 1 and no Harbor exception. Errors, ungraded trials, and missing results
are counted separately and stay in the denominator. Subsets and incomplete
jobs are labeled explicitly. Use one model and one trial per task per job.
For comparison with the paper, use the project's parity agent on all 300 tasks.
There are two project agent paths: parity (simulated writes) and live (committed
FHIR writes). The parity agent includes empty-response retries, diagnostic logging,
and a FHIR readiness check; these are part of the parity implementation, not a
separate agent variant. The pinned upstream source is preserved as provenance and
as input to agent generation.
Generate the parity agent and select it in the Harbor job. From the repository root in
Bash, with `OPENROUTER_API_KEY` already exported:

```bash
bash scripts/bench.sh prepare-parity-agent
PYTHONPATH="$PWD/data/external/medagentbench-parity-agent" \
  OPENAI_BASE_URL=https://openrouter.ai/api/v1 OPENAI_API_KEY="$OPENROUTER_API_KEY" \
  uv run --project tools/harbor --locked harbor run \
  --path data/external/medagentbench-parity-tasks --n-concurrent 3 \
  --agent medagentbench_parity_agent:MedAgentBenchParityAgent \
  --model openrouter/openai/gpt-oss-120b --jobs-dir jobs/medagentbench-paper
```

The parity agent preserves the upstream paper grader and simulates writes.
Record its version alongside the score; retries can affect outcomes compared with
historical runs of unmodified upstream code. Existing jobs remain unchanged.
For existing launch commands, replace `medagentbench_safe_parity_agent` with
`medagentbench_parity_agent` and regenerate the agent before starting a new job.

### Recording Baseline Results

For a ten-task pilot after the platform setup script, run this in the shell
where you exported the OpenRouter key (on Windows, the Ubuntu shell):

```bash
for task in task{1..10}_1; do
    [ -d "data/external/medagentbench-read-write-tasks/$task" ] || bash scripts/bench.sh prepare --task "$task"
    bash scripts/bench.sh run --task "$task" --model openai/gpt-4o-mini
done
```

This uses the environment created by the setup launcher and runs GPT-4o mini on
the first task in each category. It prepares missing tasks and runs ten
billable trials in sequence. Harbor saves one job per task.

The example model command runs one task. For a pass rate, choose a fixed task
list before running trials. Use the same model and settings for every task.
Prepare each additional task with the runner's `prepare --task <id>` command,
then repeat the model command with that task ID.

For each attempted model run, open the trial's `result.json` under `jobs/`.
Record the task ID, model ID, verifier reward, and any trial error. Count a
reward of 1 with no trial error as a pass. Report passes divided by all
attempted model trials, with failures and errors broken out. Exclude oracle
runs from the model's pass rate. Save the task list, commands, model ID, and
Harbor and MedAgentBench revisions with the results.


## Offline Simulator

Prerequisites: uv 0.12.18 and Python 3.12.10, or allow uv to provision that Python.
Run commands from the project root. Do not copy an existing virtual environment
between computers.

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -m unittest discover -s tests -v
uv run --locked privacy-bench --output outputs/reproduce-a
uv run --locked privacy-bench --output outputs/reproduce-b
```

Expected: 36 deterministic scripted trials (6 cases x 3 behaviors x 2 enforcement
settings). Minimal controls succeed privately, refusals never complete tasks, and
greedy controls expose over-access or are blocked. These are harness properties,
not research findings. Compare results files by SHA-256; they should be identical.
Manifests record platform and paths' content hashes, so cross-machine metadata differs.
No network is needed after environment/dependencies are provisioned.

Standard-library fallback, PowerShell:

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
python -m privacy_bench.cli
```

On bash/zsh prefix the commands with `PYTHONPATH=src`, e.g.
`PYTHONPATH=src python -m privacy_bench.cli`. The fallback does not install lint tools
and does not substitute for validating the locked environment before a release.

If uv cannot access its default cache, set `UV_CACHE_DIR` to a writable local
directory such as `.uv-cache`. A locked-sync error means the project and lockfile
disagree; do not bypass it with an untracked dependency upgrade. Initial sync may
need internet for Python/build dependencies even though the runtime is stdlib-only.

## Output Files

outputs/ and jobs/ are ignored to prevent accidental sharing of traces or large
artifacts. Publish an explicitly reviewed synthetic result bundle with provenance
and checksums when results exist. The original graded proposal contains identifying
information; choose what to distribute before making the repository public.

### Viewing a Run and Uploading It to Harbor

```bash
bash scripts/bench.sh sessions            # list runs: name, model, progress
bash scripts/bench.sh view luna-full      # open Harbor's viewer on that run
bash scripts/bench.sh view                # the most recent study run
bash scripts/bench.sh upload luna-full    # send that run to the Harbor platform
```

`view` and `upload` take a run name or a session ID. `view` also takes a folder
of Harbor jobs, such as `jobs/interactive`.

The viewer can stay open during a run: each trial appears when it finishes.
Each Harbor job represents one **Chart Access** level and **Privacy Intervention**.
The main study produces eight jobs named `<run>-<chart-access>-<intervention>`.
For example, `luna-full-chart-prompt-only` and
`luna-restricted-chart-prompt-enforcement` belong to the same `luna-full` run.
The three original full runs use the short prefixes `luna`, `gemini-flash`
and `sonnet`. Other run names are preserved. Refreshing a study migrates
matching old viewer folders in place, retaining job IDs and the original trials.

The [label mapping](../README.md#experimental-setup) changes presentation only.
Existing configuration, CLI arguments, score columns and session IDs still use
the same keys. Hub display titles can change independently of archived metadata.

The study runner starts every trial as its own one-trial Harbor job under
`jobs/experiment-<condition>/<session>/trial-NNNN/`, a layout Harbor does not
read as one job. So the study also keeps `jobs/studies/`, where each of those
jobs is a folder holding the job summary Harbor expects and every finished
trial. It is updated after each trial. The trial's files there are hard links
to the ones the runner wrote, so they take no extra space, and the runner's
folders are never changed; the scorer reads those. Open the viewer with a run name, not on `jobs/` itself.

`upload` runs `harbor upload` on each job. It needs a Harbor sign-in on this
machine (`harbor auth login`, once) and is private unless you add `--public`.
Uploading publishes the trajectories, including the benchmark's patient
records that the agent read, to the Harbor platform; check the dataset terms
before making a job public. A repeated upload continues where it stopped,
because a run always produces the same job IDs.

Checked 2026-12-09 with Harbor 0.25.0: during a scripted run the viewer listed
each job with its finished trials and opened a trial's trajectory, logs and
verifier output, and Harbor's upload loader read the job folders and archived
their trials. No upload was made as
part of that check.

## Running Without an API Key

`--model claude-cli/<model>` (for example `claude-cli/haiku`) sends the agent's
requests to the Claude Code command line you are signed in to, with its tools,
MCP servers and settings switched off. It needs no key, but it uses your Claude
Code allowance. It is not the benchmark's published route: the command line
ignores `temperature` and `max_tokens` and adds a short context of its own.
Compare conditions within this route only, and name the route with any result.

## Running a Model on Your Own Server

`--model local/<name>` sends the agent's requests to an OpenAI-compatible server
you run, such as vLLM on a DGX Spark. Set `LOCAL_MODEL_URL` to its API base, and
start the server so that it serves the model as `<name>`:

```bash
vllm serve <hugging-face-id> --served-model-name qwen4-35b-a3b --port 8000
```

```bash
export LOCAL_MODEL_URL=http://<spark-host>:8000/v1
```

```bash
bash scripts/bench.sh study --model local/qwen4-35b-a3b ...
```

The route reads no OpenRouter key and sends nothing to OpenRouter. A study on it
needs no `--budget`, because there is no per-call charge to cap. If the server
was started with `--api-key`, set `LOCAL_MODEL_KEY` too. It is sent only to
`LOCAL_MODEL_URL` and is taken out of the agent's environment.

The relay changes only the model name in each request. The server's chat
template and its sampling defaults for any field the agent leaves out still
apply. Record the server and its version, the model's Hugging Face revision and
its quantization with every result. Data sent to this route stays on your
server, but that alone does not satisfy a dataset's use terms. See
[docs/RESEARCH.md](RESEARCH.md) for PhysicianBench.

## Resuming an Interrupted Experiment

`experiment` prints nothing you need to keep: each session is a
directory name under `jobs/experiment-<condition>/`. To run the slots of a
session that have no reward yet (interrupted, or failed to launch):

```bash
bash scripts/bench.sh resume --session "$session" --concurrency 4
```

Set `session` to the session ID, as `sessions` lists it. `--concurrency` limits the
number of simultaneous trials across distinct tasks and defaults to `1` on both
`experiment` and `resume`.

A slot that started but was never graded is deleted and run again, so it is
scored once.

When a launch fails, the reason is printed at once and kept in two places:
`plan.json` gets a short `reason` (this package's own refusal message or
Harbor's exit status), and the slot gets `launch_error.log` with the end of
Harbor's output, the model key removed. For example, with Docker stopped the log
reads "Docker daemon is not running. Please start Docker and try again."

Two trials of the same task never run at once, because they share the task
directory. The second waits for the first to finish and then runs; nothing is
failed or skipped. A lock left by a run that was killed is taken over at once,
so the same command continues straight away.
