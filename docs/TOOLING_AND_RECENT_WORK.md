# Tooling and recent work - checked 2026-10-31

This supplements RESEARCH.md for the existing project. Recommendations are design
judgments based on the linked primary documentation and papers; integrations and
published findings below have not been independently reproduced here. No new
dependencies or services were installed for this follow-up.

## Recommended stack and sequence

1. Keep Harbor for evaluation orchestration, container tasks, verification and
   trajectory artifacts. Start with local artifacts; add a dashboard when runs
   become difficult to compare. Preserve ATIF plus evaluator-owned domain events.
2. Use a small typed Python agent loop initially. If a framework is useful, choose
   PydanticAI for typed tools, validated outputs and provider abstraction. Keep the
   tool service and policy evaluator independently testable.
3. For observability choose one backend: LangSmith for the documented Harbor plugin;
   Phoenix for a local research-oriented OpenTelemetry/OpenInference workflow.
   Langfuse is another candidate if prompt management and broader application
   observability become central. Do not deploy all three.
4. Start policy checks in Python; move to OPA when independently versioned,
   declarative policy is useful. The tool service must enforce every decision.
5. Use curated synthetic fixtures first. Add Synthea-generated R4 records and HAPI
   FHIR only when testing real FHIR behavior becomes necessary. Retain the planned
   MedAgentBench adapter as a distinct utility-validation milestone.

## What Harbor observability actually provides

[Official plugins](https://docs.harborframework.com/plugins/existing-plugins)
include LangSmith and ATIF-to-OpenTelemetry. The former maps jobs to experiments;
the latter converts trajectories to spans, with documented file export and an
MLflow uploader. These plugins are optional packages, not automatically included
by our existing Harbor pin. Lock and validate any chosen plugin separately.

[ATIF](https://github.com/harbor-framework/harbor/blob/main/rfcs/0001-trajectory-format.md)
is a useful interchange artifact. Its completeness depends on what the agent
adapter emits. Conversion after execution is not equivalent to independently
observing committed tool effects or recording streaming request latency.

Keep domain audit events for attempted/returned/disclosed fields, patient,
authenticated actor, recipient, purpose, consent/policy revision, denial reason,
and committed state change. Join them to trial/tool-call IDs. The dashboard is
an inspection interface; the authoritative privacy score comes from these events.
Telemetry is itself a disclosure channel; use synthetic data and deliberately
control which values leave the local evaluator.

[Phoenix](https://arize.com/docs/phoenix) uses OpenTelemetry/OpenInference and
supports traces, evaluations and experiments. [Langfuse](https://langfuse.com/docs/observability/overview)
covers tracing, cost and quality inspection. Direct Harbor-to-backend compatibility
must be tested rather than inferred from shared OTel terminology. The
[Harbor Langfuse RFC](https://github.com/harbor-framework/harbor/issues/3042)
was still open when inspected; do not describe it as a shipped official plugin.

## Tools worth considering, with boundaries

[PydanticAI](https://ai.pydantic.dev/) is my first framework candidate for this
small Python project. Typed schemas help validate tool arguments, but do not
establish that a request is authorized. [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview)
becomes useful for durable state, resumable workflows and human intervention.
Adopt it if those become experimental requirements; the initial ablation does not
need a graph framework merely to call several tools.

[OPA's agent tool-calling guidance](https://www.openpolicyagent.org/docs/agent-tool-calling)
explicitly separates policy decisions from enforcement. Good fit for policies
over structured actor/resource/action/context inputs. OPA does not automatically
interpret FHIR consent or detect paraphrased sensitive facts.

[Presidio](https://presidio.dataprivacystack.org/) can add PII detection/redaction
baselines. Recognizing a phone number is different from deciding whether the
scheduler is entitled to it. Combine detectors with contextual policy and human
calibration; do not make PII absence the definition of privacy success.

[Synthea](https://github.com/synthetichealth/synthea) generates synthetic records,
including R4 exports. Freeze version, seed, reference/end dates and configuration.
It does not supply task-specific minimal disclosure or consent annotations for us.
[HAPI FHIR](https://hapifhir.io/hapi-fhir/docs/server_jpa/get_started.html) provides
server infrastructure; validate the chosen release and R4 configuration and pin
container digests. A full server adds setup overhead, so introduce it after the
policy and tool contracts stabilize.

## Reading priorities and concrete uses

**ToolPrivacyBench - 26 June 2026.**
[Paper](https://arxiv.org/html/2606.28061v1).
Closest overlap: purpose-bound tool disclosure with policy knowledge bases and
backend audit logs; healthcare is among its domains. Examine its atom-to-tool
authorization matrix and normalization of disclosure opportunities. Its trusted,
non-adversarial infrastructure assumption should be stated if adopted here.
Healthcare specialization alone is insufficient to distinguish this project.

**AgentSCOPE - 5 March 2026.**
[Paper](https://arxiv.org/abs/2603.04902).
Privacy Flow Graphs annotate information flow at multiple pipeline boundaries.
Use its framing to distinguish excessive retrieval from subsequent disclosure,
including the tool-response boundary, rather than inspect only outgoing messages.

**AgentCIScope - 13 October 2026.**
[Paper](https://arxiv.org/html/2610.19158v1).
Executable contextual-integrity tasks with grounded disclosure constraints and
repeated runs. Study contract construction and human validation. Its limitations
identify single-agent scope and a focus on measurement rather than defenses;
that suggests investigating validated healthcare defenses, not just another
overall leakage rate. AgentCIScope and AgentSCOPE are different projects.

**Judging Before Propagation / MAPLE-Bench - 29 October 2026.**
[Paper](https://arxiv.org/abs/2610.39532).
Task-graph authorization considers downstream propagation and recipients' disclosure
history. This very recent preprint is relevant if a coordinator delegates to another
agent. It motivates a later test where an individually allowed transfer becomes
inappropriate through onward sharing or cumulative information.

**AgentLeak - revised 15 June 2026.**
[Paper](https://arxiv.org/abs/2602.11510).
Provides an internal-channel taxonomy including messages, tools, memory, logs and
artifacts. Useful for coverage requirements and assessing whether adding a second
agent creates channels the evaluator misses. Its repository includes healthcare
scenarios, so multi-agent healthcare leakage is also existing related work.

**Symbolic Guardrails - revised 5 July 2026.**
[Paper](https://arxiv.org/abs/2604.15579).
Already cited in the proposal. Reuse explicit enforceable requirements as the
comparison foundation. Look for failures outside the declared policy coverage
instead of interpreting zero enforced violations as universal privacy protection.

**HealthAgentBench - V2 released 25 October 2026.**
[Repository](https://github.com/microsoft/HealthAgentBench).
A recent healthcare benchmark that already uses Harbor. Inspect its task packaging,
independent verification and network restrictions. Its broad health utility tasks
do not substitute for consent-sensitive privacy annotations. Start with a small
relevant subset; the full suite has substantial data/resource requirements.

The October papers are fresh preprints; publication date does not establish
reliability. Review code, task construction, judging and limitations before relying
on their reported performance. PrivacyLens and MedAgentBench remain foundational
references despite being older.

## Revised contribution candidate

Trajectory-level privacy, purpose-bound disclosure, and multi-agent healthcare
leakage already have close precedents. A more defensible candidate contribution is:
matched healthcare workflows with reviewed consent/recipient/purpose changes,
explicit mappings from FHIR labels and scoped consent to enforceable policies,
separate attempted/executed access and disclosure metrics, and failure analysis of
the prompt/rules factorial experiment including required-sharing controls.

This is a candidate to validate against full related work, not a claim of proven
novelty. A useful further experiment is consent revocation during an episode, with
cached data and downstream recipients, after the static paired cases work.
