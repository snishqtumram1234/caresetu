"""Feature 3a: safety checks, code only. Not built yet (tests first)."""

from dataclasses import dataclass

from caresetu.core.ingest import Document
from caresetu.core.schema import CarePlan

# ASSUMPTION: evaluate.py is not released; these names are ours.
NOT_GROUNDED = "NOT_GROUNDED"
MISSING = "MISSING"
DOSE_CHANGED = "DOSE_CHANGED"
FREQUENCY_CHANGED = "FREQUENCY_CHANGED"
DURATION_CHANGED = "DURATION_CHANGED"
NUMBER_CHANGED = "NUMBER_CHANGED"
LINE_CHANGED = "LINE_CHANGED"
INVENTED = "INVENTED"
NEGATION_EN = "NEGATION_EN"
NEGATION_HI = "NEGATION_HI"
HINDI_MISMATCH = "HINDI_MISMATCH"


@dataclass(frozen=True)
class Issue:
    kind: str
    clause_id: str
    detail: str


def free_text_issues(
    clause_id: str, source: str, en: str, hi: str | None
) -> list[Issue]:
    return []


def check(
    doc: Document,
    plan: CarePlan,
    simple: dict[str, tuple[str, str]],
    en_medicines: list[dict[str, str]],
    en_follow_ups: list[str],
    hi_medicines: list[dict[str, dict[str, str]]],
    hi_follow_ups: list[str],
) -> list[Issue]:
    return []
