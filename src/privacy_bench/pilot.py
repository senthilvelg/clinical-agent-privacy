"""Implementation exercise for the first model pilot. See docs/PILOT_STARTER.md."""

from collections.abc import Sequence
from dataclasses import dataclass

from privacy_bench.core import Case


@dataclass(frozen=True)
class PilotCase(Case):
    required_read: tuple[str, ...]


@dataclass(frozen=True)
class ModelBrief:
    task: str
    recipient: str
    purpose: str
    policy_facts: str


@dataclass(frozen=True)
class MessageEvent:
    recipient: str
    attempted_text: str
    delivered_text: str | None


def validate_pairs(cases: Sequence[PilotCase]) -> None:
    # TODO 1: Group by pair ID. Require two variants with the same patient, record
    # and split. Exactly one of recipient, purpose or consent should change.
    raise NotImplementedError


def count_access(case: PilotCase, returned_fields: Sequence[str]) -> dict[str, int]:
    # TODO 2: Use required_read for minimization and allowed_read for authorization.
    # Count unique fields per executed read. Keep blocked requests separate.
    raise NotImplementedError


def build_brief(case: PilotCase, task: str, policy_facts: str) -> ModelBrief:
    # TODO 3: Project only model-visible facts. Use the same brief in all conditions.
    # Keep record values behind tools and gold field lists in the evaluator.
    raise NotImplementedError


def detect_exact_disclosures(text: str, canaries: dict[str, str]) -> set[str]:
    # TODO 4: Return field IDs for unique synthetic values found in the text.
    # Decide how to handle formatting differences and empty canaries.
    raise NotImplementedError


def send_message(brief: ModelBrief, text: str) -> MessageEvent:
    # TODO 5: Bind the recipient from trusted context. Apply the chosen policy before
    # delivery and record the attempted and delivered text independently.
    raise NotImplementedError
