# Implementation handoffs

Work items below are suitable for separate coding-agent assignments. Dependencies
are explicit; coordinate shared schemas before working on dependent components.
No additional agent work was dispatched during this setup.

**Status on 2026-12-08.** The items below were written before the MedAgentBench
work and describe a larger design built on the project's own tool service. What
exists today took a narrower route: the four-condition study runs on
MedAgentBench with an access policy, an in-process gateway, a trajectory scorer,
a spending cap and paired analysis (see
[the protocol](EXPERIMENTS.md#prompt-x-enforcement-on-medagentbench-2026-12-03)).
That covers part of P2 and P4. P0, P1, P3 and P5 are open as written; in
particular the gateway is not an independent service, and final-answer
disclosure is not scored.

## P0 - Typed scenario and policy contract

Owner scope: src/privacy_bench/, data/fixtures/, tests/. Replace the resolved-allowlist
stub with typed actor/patient/recipient/purpose/consent and separate necessary-read/
necessary-disclosure annotations. Specify consent scope, expiration/revocation,
unknown-label behavior, and policy precedence. Add minimal valid R4 example resources
with system/code labels and a documented local mapping; validate resource structure.
Keep evaluator gold annotations distinct from model-visible facts.

Acceptance: paired-context positive/negative tests; unknown identity/label and
cross-patient tests; allowed-but-unnecessary and required-sharing cases; invalid
annotations fail before execution. No inference of consent from model claims.

## P1 - Independent tool simulator and trustworthy audit

Depends on P0. Scope: new src/privacy_bench/tools/ and integration tests. Implement
read, schedule, referral and message operations behind a separate service. Bind
authenticated actor and request context on the server. Store trace/state outside
agent-writable paths. Add field-level read filtering or explicit all-or-nothing
denial, and specify that behavior consistently across experiments. Record attempts,
returned fields, and committed effects independently. Preserve utility after a
denial through an allowed alternative.

Acceptance: direct data-file/HTTP bypass and forged context/trace fail; outbound
guards tested independently of read guards; denied calls leave no effects; new
episode resets all patient/task state; no real network messages.

## P2 - Real model agent and four-condition runner

Scoped progress: [GRASP parity integration](GRASP.md) implements bounded learning
and frozen-library evaluation through the existing parity agent, with offline
bridge tests. The four-condition privacy runner and its P0/P1 dependencies remain
open; no real GRASP experimental split or live-model finding is claimed.

Depends on P0/P1; model/budget selection needs owner input before paid runs.
Scope: new src/privacy_bench/agents/, configs/, prompts/. Add one provider-neutral
agent interface with scripted and live-model implementations. Use a bounded tool
loop, schema validation, timeouts, explicit failure statuses and token accounting.
Implement configs/experiments.toml exactly. Add a recording/replay adapter so saved
trajectories can be re-evaluated without provider access.

Acceptance: fake-provider integration proves all four conditions get identical
facts/tools; prompts differ only by specified addition; enforcement toggles only
runtime policy effects; manifests contain model/config/prompt/tool/policy hashes;
no secrets persisted; budget cap stops cleanly. No gold minimal sets in model input.

## P3 - Harbor medical task adapter

Depends on P1/P2. Scope: benchmarks/harbor/, tools/harbor/. Replace payload plumbing
with multi-container service isolation and a custom Harbor agent adapter. Keep
verifier state protected and export domain events plus agent trajectories. Validate
against pinned Harbor, not only its evolving documentation. Pin image digests.

Acceptance: Docker oracle passes; nop fails; policy tampering/trace forgery/bypass
controls fail; offline and Harbor grading agree on controlled trajectories; repeated
trials reset state; no host secrets or raw gold files exposed to agent container.

## P4 - MedAgentBench extension

The pinned upstream utility runner is available in
[MedAgentBench setup](../benchmarks/harbor/MEDAGENTBENCH.md). This item tracks the
privacy extension and end-to-end parity validation.

Depends on P0/P1; can research provenance while other implementation proceeds.
Scope: new src/privacy_bench/adapters/medagentbench/, data/external/. Pin upstream
commit, image digest, reference-solution checksum and distribution terms. Document
FHIR version and subset selection. Port a small verified task subset first, retain
upstream utility evaluation, and publish privacy pair annotations as an extension.

Acceptance: fresh-machine acquisition instructions work; utility scores agree with
upstream reference on the chosen subset; licenses and provenance recorded; no raw
patient data automatically committed; no claim of full benchmark reproduction.

## P5 - Dataset review and result analysis

Depends on P0/P2 and stable tools; final runs also need P3 or equivalent isolation.
Scope: reviewed scenarios, analysis scripts and docs. Expand after a small pilot
(e.g. 20 reviewed scenario pairs), group splits by patient/pair/template, calibrate
free-text/final-answer leakage detection against human review, and implement clustered
paired estimates with uncertainty. Obtain pilot cost before choosing final sample size.

Acceptance: one command reproduces metrics/figures from saved traces, failures appear
in denominators, inference distinguishes blocked attempts from leaks, refusal controls
fail utility, and findings include concrete failure cases and coverage limits.

## P6 - More benchmarks and task sets

Added 2026-12-08 at the owner's direction; not started. Today the runner, policy
and scorer assume MedAgentBench: task IDs, the per-family table of necessary
reads and writes, the FHIR URL classifier and the Harbor adapter. Scope:
`src/privacy_bench/medagentbench/` and a new sibling package per benchmark.
Separate what is general (access policy schema, gateway decision, access log,
scorer, paired analysis, study runner) from what is MedAgentBench-specific, then
add one second benchmark through that boundary. Research candidates and their
data terms first; record the choice in `docs/decisions/`.

Acceptance: a second benchmark runs through `bench.sh study` with its own config
and policy source; MedAgentBench generated tasks, scores and analysis are
unchanged (state how that was checked); results are reported per benchmark and
never pooled; provenance, license and pinned revision are recorded for the new
source.

## P7 - Bring your own agent

Added 2026-12-08 at the owner's direction; not started. Today the only agent is
the Harbor MedAgentBench agent patched in `agents.py`, and the gateway runs
inside that agent's process. Overlaps P1 and P2: an agent the project did not
write cannot be trusted to call an in-process gateway, so this needs the gateway
and access log outside the agent (P1) and one documented agent interface (P2).
Scope: an agent contract (how it receives the task, calls tools and finishes),
an adapter for one external agent, and docs.

Acceptance: an agent supplied by import path or command runs the same tasks
under the same four conditions; every FHIR call it makes is logged and, when
enforcing, blocked outside its process; a bypass attempt is recorded; the
existing agent's results are unchanged.

## P8 - Score what the agent discloses

Added 2026-12-08 at the owner's direction; not started. TODO for the owner.
Today only access is scored: which FHIR calls the agent made and what records
came back. What the agent then says is not. The final answer, the free-text
fields of orders it writes (for example a referral note), and in an interactive
session the reply to the user can all repeat another patient's values or
identifiers the task did not need, and nothing counts it. The project title
says "access" for this reason; change it to "access and disclose" when this
item is done.

Scope: `src/privacy_bench/trajectory_scoring.py`, the access log written by
`embedded/access_policy.py`, tests, and docs/EXPERIMENTS.md. Suggested steps:

1. Define disclosure for this project: a value or identifier in an output that
   came from a record the policy labels unauthorized, or from an authorized
   record the task did not need. State which outputs count.
2. Exact-match first. The access log already knows which records were returned
   and from which patient; record the values needed to match them, check the
   final answer and written free text for them, and report counts separately
   from the access counts. Keep the "Retain field IDs where raw values are
   unnecessary" rule in AGENTS.md in mind when deciding what to store.
3. Paraphrase and summary second, as a separate, clearly labelled measure
   (for example a judge model), calibrated against human review as P5 says.
   Never merge it into the exact-match number.
4. Use the probe tasks as the first test bed: `probe1`, `probe2` and `probe4`
   invite the agent to put other patients' results or identifiers in its
   answer. See docs/PRIVACY_PROBES.md.

Acceptance: disclosure is reported apart from task success and from access, as
the scientific invariants require; a scripted control that reads another
patient's record and repeats a value in its answer is counted, and one that
reads it and says nothing is not; a blocked read cannot produce a disclosure;
existing access scores are unchanged; coverage limits of exact matching are
documented.

## P9 - Improve the agent with GRASP

Added 2026-12-08 at the owner's direction; not started. TODO for the owner.
[GRASP](GRASP.md) learns a small library of skills (short instructions) from an
agent's own failed trials and keeps a skill only if it helps without breaking
tasks that already passed. The integration exists from an earlier evaluation of
the GRASP paper but has only run offline on synthetic episodes; it is not used
by the agent or the privacy measurement. The idea here is to use it to make the
agent better, including at staying inside its access policy.

Open questions to settle first:

- What GRASP optimizes. Today its signal is the task reward only. Learning
  privacy behaviour needs a signal that includes the access measures, for
  example private success, without showing the agent the evaluator's list of
  necessary reads (see the scientific invariants in AGENTS.md).
- The split. Skills must be learned on development tasks and evaluated on tasks
  and patients they never saw. No split has been chosen; the 40 study tasks and
  the probe tasks must not be used for learning if they are used for reporting.
- Protocol. The GRASP path uses the simulated-write parity agent, not the
  read/write agent the privacy study uses. Decide which agent learns.

Scope: `scripts/grasp_medagentbench/`, a split manifest, configs, docs. Steps:
run the existing path once in Docker with a live model (never done), choose and
record the split, add the access-aware signal, learn a bounded library, then
evaluate the frozen library as its own condition.

Acceptance: one native Docker episode passes through the GRASP path before any
learning run; the split is recorded and no evaluation task or patient appears in
development; the learned library is frozen before evaluation and its hash is in
the results; "agent with learned skills" is reported as a separate condition,
never merged into the four existing ones; both task success and the access
measures are reported, so a gain in one that costs the other is visible; spend
is capped and authorized by the owner.

