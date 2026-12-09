# GRASP with the Harbor MedAgentBench parity agent

**Why this is here.** The owner built it in November 2026 while evaluating the
GRASP paper on self-improving agents. It is a side integration: GRASP is not
part of the agent the privacy experiment runs, and nothing in the privacy
measurement, the study command or the probe tasks uses it. Using it to improve
the agent is planned as [backlog item P9](BACKLOG.md#p9---improve-the-agent-with-grasp).

Implemented 2026-11-11 as a scoped P2 runner integration plus P5 split/reporting
support. This does not complete the privacy-enforcement four-condition experiment.
No model calls, Docker runs, or dataset acquisitions are needed for the offline demo.

## Pinned sources and lifecycle

GRASP is pinned to `9d7d125a3e9b46ed591692475eb07aff4ae67d34` in the separate
`tools/harbor/pyproject.toml` and regenerated `tools/harbor/uv.lock`. It adds only
`grasp-skills`; PyYAML was already in Harbor's dependency graph. The core Python
environment is unchanged. Initial locked sync requires Git, network access, and
package installation in that environment. No administrator access is normally
needed for that sync.

Primary sources inspected on 2026-11-11:

- [GRASP task contract](https://github.com/jomoll/GRASP/blob/9d7d125a3e9b46ed591692475eb07aff4ae67d34/docs/add_a_task.md)
- [GRASP learning loop](https://github.com/jomoll/GRASP/blob/9d7d125a3e9b46ed591692475eb07aff4ae67d34/grasp/cycle.py)
- [GRASP selector and injection](https://github.com/jomoll/GRASP/blob/9d7d125a3e9b46ed591692475eb07aff4ae67d34/grasp/skills/agent.py)
- [Harbor agent factory](https://github.com/harbor-framework/harbor/blob/fdba28fc411e47e8765420a1a063b4918fce3def/src/harbor/agents/factory.py)
- [Harbor trial lifecycle](https://github.com/harbor-framework/harbor/blob/fdba28fc411e47e8765420a1a063b4918fce3def/src/harbor/trial/trial.py)
- [Pinned parity executor](https://github.com/harbor-framework/harbor/blob/fdba28fc411e47e8765420a1a063b4918fce3def/adapters/medagentbench/medagentbench_parity_agent.py)

Harbor's `Trial.create` loads a local task, constructs the agent using
`AgentFactory.create_agent_from_config`, then `Trial.run` starts the environment,
runs setup/execution and invokes the original verifier. Agent configuration carries
`import_path`, `model_name`, and constructor `kwargs`; merely supplying a GRASP
agent object to an external Harbor launch would lose that object's candidate skills.

`MedAgentBenchTask.rollout(sample, agent)` snapshots the **supplied** object's
`skill_repo.load_all()`, preserving base-then-learned order. An unwrapped object
selects the original parity baseline. The snapshot gets a content hash and a unique
episode directory. A new host subprocess calls Harbor's native Trial API and passes
that snapshot's path/hash as constructor kwargs. Trial names include an episode
UUID because Harbor derives Docker Compose session names from trial names; unique
artifact paths alone would not prevent container collisions.

The generated `GraspParityAgent` inherits the project's generated parity agent
and `SkillInferenceMixin`. Only `_infer` and audit logging are extended. The supplied
GRASP agent's proposal backend is **not** substituted for executor inference: its
exact candidate library is transported into the fixed parity executor instead.
The delegate calls the original parity `_infer`, preserving its three HTTP attempts,
empty-response retries, model-prefix normalization, timeout and token handling.
The parity `run` method is inherited, including simulated POST acknowledgments,
GET calls and FINISH parsing. The existing generated baseline remains unchanged.

Executor defaults stay at eight rounds, temperature 0, 2,048 completion tokens and
120-second HTTP timeout. Task TOML retains container and agent/verifier limits.
The worker rejects the committed-write extension's verifier and unpinned images.
It does not apply the prompt-only privacy addition or modify the grader. No gold
answers, evaluator metadata, or manifests are appended to model inputs. Only the
native task prompt/tool responses and selected skills reach executor HTTP messages.
The native agent reads metadata to resolve the verifier FHIR base; it does not inject
that metadata into the prompt. This remains the existing cooperative parity trust
model, not a new security isolation guarantee.

## Selector and bounded learning

The pinned upstream `SkillAwareAgent` is used directly for selection/rendering:
recent 12,000 characters; tags, names, descriptions and When to Use text; stable
ranking; at most three skills; no `skeleton`. Skills prepend the task on the first
decision and append to the last user/system observation on later decisions.
The native parity loop represents environment feedback as user messages and model
turns as assistant messages. Injection works on a deep copy. Stored history, tool
calls, tool-result IDs, tool schemas and roles stay intact. Native tool-call message
structure is covered separately even though parity uses textual GET/POST/FINISH.

Development uses upstream `SkillCycleRunner`, `SkillUpdater`, regression-gated
candidate probes, repository editing and validation evaluation. The loop never asks
for the test split. Configuration explicitly bounds epochs, concurrency, proposals,
probe count and learned skills. Limits are ten learned skills globally (example:
three), 8,192 serialized bytes per skill, and 65,536 bytes per library. Budget-invalid
proposals are rejected before executor trials. Learned skill snapshots and candidate
files are retained under the run directory for attribution.

Deliberate upstream adaptations:

- `ArtifactRepository.fork` uses unique retained directories under the run instead
  of untracked OS temp directories that upstream deletes.
- `BoundedUpdater.validate` adds count/byte/schema bounds to upstream validation.
- `HarborSkillCycle` checkpoints baseline validation too, and permits a zero-score
  checkpoint. Upstream initializes its best score at zero and does not checkpoint
  its initial baseline; this could otherwise export a regressing final library.
- A small OpenRouter development-only proposal client implements the upstream
  `AgentClient` interface, records available usage, and sanitizes backend errors.
  It makes one HTTP attempt per proposal request; upstream may retry classification.
  This does not change executor retry settings.
- Rollout statuses distinguish `failed`, `timeout`, `infrastructure_error`, and
  `ungraded`, with native termination status and exception type retained separately.
  `invalid_action` maps to upstream `agent invalid action` for its extra penalty.
  Infrastructure errors/timeouts conservatively count as unsuccessful trials; they
  are not mapped to upstream's generic `error` noise-exclusion path.

Upstream can probe the first development batch itself using fresh executions when
there are no earlier batches. Such probes are development data, not held-out test
evidence. Validation selects checkpoints; test results never edit or select skills.

## Split manifest decision

`data/fixtures/grasp_splits.synthetic.json` is the versioned **offline-only** manifest.
The real experimental split is intentionally not selected. Before a live pilot,
the owner must review explicit dev/val/test task IDs and group patients, contextual
pairs and source families without consulting previous pass/fail outcomes.

A real manifest follows the same schema, sets `synthetic` to false, gives a new
version string, and uses actual task IDs. Each sample permits only `id`, optional
`patient_id`, `pair_id`, `description`, and `type`. All three splits must be nonempty;
task IDs must be globally unique; patient and pair IDs cannot cross splits. The
adapter also checks `tests/task_metadata.json`'s `eval_MRN` when available, even if
the manifest omitted patient identity. Null MRNs/name-and-DOB tasks and template
family grouping still require owner review; the adapter cannot infer every identity.
These checks occur on the evaluator side and never expose metadata to the model.
Live entry points reject the synthetic manifest.

## Offline reproduction

Run from the repository root with Python 3.12.10 and uv 0.12.18. On Windows use
Ubuntu under WSL 2 for the Harbor environment and keep it separate from the Windows
core venv as described in REPRODUCING.md. The pinned Harbor source must already be
available; `bootstrap --prepare-only` provisions sources without Docker, but may
download benchmark source data. Do that only as a separately authorized setup step.

```sh
uv sync --project tools/harbor --locked
PYTHONPATH=src uv run --project tools/harbor --locked python -B -m unittest discover -s tests -v
uv run --project tools/harbor --locked python -B -m unittest discover -s tools/harbor/tests -v
uv run --project tools/harbor --locked python -B -m scripts.grasp_medagentbench offline-demo --output outputs/grasp-demo-01
```

Use a fresh output path for every invocation. The demo uses the real GRASP proposal
parser, gate and learning loop; Harbor agent factory; generated parity execution
loop; skill injection; and original HTTP retry implementation. It stubs model
responses, environment I/O and grading with explicitly synthetic controls. It proves
an improving candidate is accepted, a candidate breaking a passing control is rejected,
the selected library is exported, and frozen evaluation never constructs an updater.
It is not a model baseline or evidence of clinical benchmark improvement.

The suite also tests concurrent A/B snapshots, native worker TrialConfig wiring,
tool/POST semantics and retry parity, role/tool-call preservation, no cumulative
injection, top-three/skeleton selection, split overlap, metadata patient grouping,
frozen tamper detection, bounds, and visible failed/timed-out/ungraded outcomes.

## Development and frozen commands (require future spend authorization)

No live commands below were executed for this integration. First follow the host
bootstrap guide, run both oracles and inspect their rewards/exceptions. Docker/WSL
installation or first-launch integration may require administrator access or user
interaction. Prepared tasks must be the original parity tasks, not the committed-write
extension. Set `OPENROUTER_API_KEY` in the invoking shell; this integration does not
autoload `.env`. Review the model and spend budget with the owner before running.

```sh
uv run --project tools/harbor --locked python -B -m scripts.grasp_medagentbench develop --config configs/grasp-development.json --manifest configs/grasp-splits.reviewed.json --output outputs/grasp-dev-01
uv run --project tools/harbor --locked python -B -m scripts.grasp_medagentbench evaluate --config configs/grasp-evaluation.json --manifest configs/grasp-splits.reviewed.json --library outputs/grasp-dev-01/selected-library.json --output outputs/grasp-test-01
```

`configs/grasp-splits.reviewed.json` is an owner-authored prerequisite, not a supplied
experimental split. Keep the executor model/configuration identical when comparing
libraries or the baseline. Example configs use a model alias; an authorized pilot
must record/provider-pin an available snapshot or acknowledge routing/version drift.

Development exports the validation-best library, including learned skills, as one
JSON document. Frozen evaluation requires `learning: false`, rejects cycle/updater
configuration, constructs no updater or mutable learned repository, and hashes the
source file/content before and after. Its in-memory snapshot is copied into each
isolated executor. Any external modification fails the evaluation and is reported.

## Artifacts and verification limits

All run artifacts live under outputs/ or jobs/; existing runs are never rewritten.
`provenance.json` records revisions, both dependency-lock hashes, model config,
executor settings, manifest hash and integration source hashes. Per-episode
`spec.json` adds task-file hashes, base prompt/tool-schema/source hashes, skill hash,
and native trial references. `outcome.json` retains conversation, actions, final
answer, native termination and grading outcome. `grasp-history.json` preserves full
model input history where the native debug log truncates observations.
`grasp-inference.jsonl` records each inference's selected skill names/versions/hashes
and library hash, without credential kwargs. Native Harbor logs/results remain
available. Skill text is untrusted instruction data and is not a policy guarantee.

Development and evaluation reports are separate. They include every planned episode,
statuses, all-episode success denominator, accepted-reply token totals and available
costs. Missing cost is explicitly counted, not assumed to be zero; proposal token/cost
usage is recorded separately in the development report. The parity client does not
report billed retry usage/cost, so aggregate spend is incomplete until reconciled
against provider billing. A process interrupted between spec and outcome leaves a
visible missing episode. Full logs contain benchmark values; keep them local.

Verification for this change is offline integration only, with the separately locked
Harbor installation. Docker/FHIR startup, native grader correctness in this new
adapter path, and live learning/evaluation remain unverified. Prior Docker results
from the baseline do not establish that the GRASP path works end to end in Docker.
The next authorized pilot needs a reviewed split, pinned model/provider, explicit
spend cap, fresh oracle checks and one native episode before scaling development.

Verified on 2026-11-11 in Ubuntu WSL 2: all 13 new integration tests passed;
all 28 existing tests passed in the Harbor environment; the documented offline CLI
demo completed 12 synthetic episodes with five distinct library snapshots, accepted
the improvement, rejected the regression, and left the exported library unchanged
through frozen evaluation. Artifacts are under
`outputs/grasp-verified-demo-20261111/`. Core locked sync, Ruff lint/format checks,
core unit tests (23 passed, five Harbor-dependent skips), and all 36 scripted smoke
trials also passed. No Docker or live-model verification was performed in this change.
