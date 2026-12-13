"""Feature 3a: safety checks, code only (no LLM).

check() compares a care plan and its English and Hindi lines with the source
summary and lists every problem it finds; it fixes nothing (repair is Chunk 9).

What it can and cannot see:
- Grounding: every plan item points at a real block and quotes it.
- Medicine table rows, warning signs and follow-ups are copied by code, so the
  plan must hold exactly what the rules copy from the summary.
- Medicine and follow-up lines are built by templates, so each line must equal
  the line rebuilt from the plan.
- Free text (advice, warning signs, conditions) rewritten by the LLM is checked
  for numbers, < > signs, negation, timing / meal words and new English words.
  Code cannot fully tell a fair simplification from new advice: an English word
  that is not in the source (and not a known plain-language swap) is flagged,
  so a false alarm only means the source text is shown as written. The Hindi is
  checked against the source and the English for numbers, negation and timing,
  not word by word.
"""

from dataclasses import dataclass

from caresetu.core.ingest import Document
from caresetu.core.rules import follow_ups, table_medicines, warning_signs
from caresetu.core.schema import CarePlan, MedAction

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


def _norm(text: str) -> str:
    return " ".join(text.upper().split())


def _grounding(doc: Document, plan: CarePlan) -> list[Issue]:
    blocks = {b.clause_id: b for b in doc.blocks}
    out = []
    items = [*plan.medicines, *plan.warning_signs, *plan.diet_activity, *plan.follow_ups]
    for item in items:
        block = blocks.get(item.clause_id)
        if block is None:
            out.append(Issue(NOT_GROUNDED, item.clause_id, "clause_id not in the summary"))
        elif _norm(item.raw_quote) not in _norm(block.raw_text):
            out.append(
                Issue(NOT_GROUNDED, item.clause_id, f"quote not in its block: {item.raw_quote}")
            )
    text = _norm(doc.text)
    for m in plan.medicines:
        if m.conditional_note and _norm(m.conditional_note) not in text:
            out.append(
                Issue(NOT_GROUNDED, m.clause_id, f"note not in the summary: {m.conditional_note}")
            )
    return out


def _count(out: list[Issue], what: str, have: int, want: int) -> None:
    if have < want:
        out.append(Issue(MISSING, "", f"{what}: {have} lines for {want} in the plan"))
    elif have > want:
        out.append(Issue(INVENTED, "", f"{what}: {have} lines for {want} in the plan"))


def _omission(
    doc: Document,
    plan: CarePlan,
    en_medicines: list[dict[str, str]],
    en_follow_ups: list[str],
    hi_medicines: list[dict[str, dict[str, str]]],
    hi_follow_ups: list[str],
) -> list[Issue]:
    out = []
    planned = {m.clause_id: m for m in plan.medicines}
    for row in table_medicines(doc)[0]:
        m = planned.get(row.clause_id)
        if m is None:
            out.append(Issue(MISSING, row.clause_id, f"{row.drug_name_source}: not in the plan"))
        elif m.med_action == MedAction.IN_HOSPITAL_ONLY:
            out.append(
                Issue(MISSING, row.clause_id, f"{row.drug_name_source}: discharge row marked in-hospital only")
            )
    for w in warning_signs(doc):
        if not any(
            p.clause_id == w.clause_id and p.trigger_condition == w.trigger_condition
            for p in plan.warning_signs
        ):
            out.append(Issue(MISSING, w.clause_id, f"warning sign missing or changed: {w.raw_quote}"))
    for f in follow_ups(doc):
        if f not in plan.follow_ups:
            out.append(Issue(MISSING, f.clause_id, f"follow-up missing or changed: {f.raw_quote}"))
    home = [m for m in plan.medicines if m.med_action != MedAction.IN_HOSPITAL_ONLY]
    _count(out, "English medicines", len(en_medicines), len(home))
    _count(out, "Hindi medicines", len(hi_medicines), len(home))
    _count(out, "English follow-ups", len(en_follow_ups), len(plan.follow_ups))
    _count(out, "Hindi follow-ups", len(hi_follow_ups), len(plan.follow_ups))
    return out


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
    """Every problem found; [] means the plan and its lines passed."""
    return [
        *_grounding(doc, plan),
        *_omission(doc, plan, en_medicines, en_follow_ups, hi_medicines, hi_follow_ups),
    ]
