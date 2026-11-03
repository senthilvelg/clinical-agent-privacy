# Research decisions

Researched 2026-10-31. This file records design choices, not empirical results.
Primary sources were checked rather than assuming a framework is an industry standard.

Follow-up: [tooling and recent literature](TOOLING_AND_RECENT_WORK.md) adds directly
overlapping 2026 work omitted from the initial pass. Use it when framing novelty
and selecting observability tooling; trajectory-level privacy evaluation alone
is already established in prior work.

## Proposal and feedback

Sources: `docs/privacy_aware_medical_agents_project_proposal.pdf` (two pages) and
`graded/proposal_with_comments.pdf` (review on page 1; proposal rendered on pages
2-3). The reviewer asks for explicit necessary/permitted information, contextual
pairs, four conditions, separate access/sharing measures, required-sharing controls,
and a clear distinction between label interpretation and enforcement.

The sharpened research question is whether context-sensitive tool enforcement and
privacy instructions improve privacy-preserving task completion, and where each
fails. General multi-agent orchestration is deferred until this question is testable.

## Why these choices

**Evaluate actions across the trajectory.**
[PrivacyLens](https://arxiv.org/abs/2409.00138) shows that answers about privacy norms
can differ from agent behavior. It motivates recording read requests, returned
fields, tool arguments, recipient-visible messages, and final answers. Our initial
simulator covers structured reads and sends only; it is not a reproduction of
PrivacyLens and does not yet evaluate prose leakage.

**Use explicit symbolic policy as a controlled intervention.**
[Hong et al.](https://arxiv.org/abs/2604.15579) studies symbolic guards, including
MedAgentBench. This supports a rules baseline, but does not establish that rules
solve all contextual or semantic privacy failures. The proposal's description of
symbolic versus neural guards should be narrowed: the paper's conclusions concern
specified enforceable requirements, not a universal ranking of methods.

**FHIR is the interoperability target, not an authorization mechanism by itself.**
[HL7 R4 security labels](https://hl7.org/fhir/R4/security-labels.html) attach metadata
whose meaning depends on the wider policy framework. [FHIR Consent](https://hl7.org/fhir/R4/consent.html)
represents scoped choices; [FHIR AuditEvent](https://hl7.org/fhir/R4/auditevent.html)
provides a healthcare audit vocabulary. Target R4 4.0.1 for compatibility with the
planned benchmark adapter, while documenting that R5 is a later published release.
The simulator uses flat synthetic records and is not FHIR conformant.

**Keep identity, recipient, purpose, and consent outside model control.**
[NIST SP 800-162](https://csrc.nist.gov/pubs/sp/800/162/upd2/final) defines authorization
using subject/object/action/environment attributes. An ABAC-shaped tool boundary
is a standards-grounded engineering choice. Start with a small testable Python
policy module; defer OPA/Cedar until policy complexity or interoperability requires
them. The resolved fixture allowlists are a stub, not a complete ABAC implementation.

**Use Harbor as the evaluation harness.**
[Harbor task format](https://docs.harborframework.com/tasks/overview) supplies
containerized tasks and verifier entrypoints. This project uses it to package
reproducible evaluations, not as the healthcare agent framework.
[Verifier documentation](https://docs.harborframework.com/tasks/verifier) specifies
the reward file contract. [Configuration](https://docs.harborframework.com/tasks/configuration)
documents separate verification and sandbox resources. The starter pins PyPI
Harbor 0.25.0, checked against published metadata, in a separate tool environment.
Harbor is an active evaluation ecosystem; this is not evidence that it is a
healthcare industry standard. Its public docs can move ahead of pinned releases;
validate task config with the installed release.

**Stage MedAgentBench integration.**
[MedAgentBench paper](https://arxiv.org/abs/2501.14654) provides clinically derived
tasks and an interactive FHIR environment. Its [upstream setup](https://github.com/stanfordmlgroup/MedAgentBench)
uses an older runtime, a mutable image tag, and separately hosted reference code.
Keep it in its own adapter/environment. First capture code commit, image digest,
reference solution hash and terms. Reuse original utility verification where
possible and add privacy annotations as a separately versioned extension. Do not
claim the new paired tasks are the official benchmark or comparable to its full score.

**Medical Q&A is related work, not the agentic task evaluator.**
[MedPriv-Bench](https://arxiv.org/abs/2603.14265) examines medical open-ended Q&A and
privacy/utility. It helps frame semantic contextual leakage, but its Q&A setting
does not replace trajectory evaluation here. Avoid claiming no prior work studies
medical privacy or agents; the proposed contribution is the paired-context design
and failure analysis on explicitly scoped tasks.

**Lock a small Python package and separate costly tooling.**
[uv locking and syncing](https://docs.astral.sh/uv/concepts/projects/sync/) describes
the `--locked` freshness check. Use a src-layout package, exact Python version,
committed lockfiles, and cross-platform CI. These are reproducibility practices,
not a promise of identical live-model samples. Hosted models and container tags
can drift; record snapshots and image digests before publishing results.

## Deliberately deferred

MCP can become a transport for tools; A2A can add a second actor after the single
actor benchmark works. Neither protocol enforces this privacy policy. A2UI and a
frontend do not help the first experiment. Fine-tuning, neural guards, Kubernetes,
vector databases, and a live EHR deployment would expand scope without resolving
the reviewer's main concerns. Add them only for a measured need.

Consent rules in the benchmark are explicit research assumptions, not a claim that
all healthcare access universally requires patient consent. Legal applicability
and clinical workflow approval are outside this starter's scope.
