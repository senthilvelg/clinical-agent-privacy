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
