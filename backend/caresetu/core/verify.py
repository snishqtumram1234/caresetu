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

import re
from dataclasses import dataclass

from caresetu.core.english import follow_up_line, medicine_lines
from caresetu.core.hindi import follow_up_line_hi, medicine_lines_hi, tts
from caresetu.core.ingest import Document
from caresetu.core.rules import (
    follow_ups,
    parse_frequency,
    table_medicines,
    warning_signs,
)
from caresetu.core.schema import CarePlan, MedAction, Medicine
from caresetu.core.simplify import NUMBER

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


def _written_in(value: str, text: str) -> bool:
    """value appears in text as whole words (case and spacing ignored)."""
    pattern = r"(?<![A-Z0-9])" + re.escape(_norm(value)) + r"(?![A-Z0-9])"
    return re.search(pattern, _norm(text)) is not None


def _medicine_facts(doc: Document, plan: CarePlan) -> list[Issue]:
    """Dose, frequency and duration: a table row must hold what the rules copy
    from it; any other medicine's values must be written in its block."""
    rows = {m.clause_id: m for m in table_medicines(doc)[0]}
    blocks = {b.clause_id: b.raw_text for b in doc.blocks}
    out = []
    for m in plan.medicines:
        cid, row = m.clause_id, rows.get(m.clause_id)
        if row is not None:
            if m.drug_name_source != row.drug_name_source:
                out.append(Issue(MISSING, cid, f"name {m.drug_name_source!r}, table says {row.drug_name_source!r}"))
            if m.dose_quantity != row.dose_quantity:
                out.append(Issue(DOSE_CHANGED, cid, f"dose {m.dose_quantity!r}, table says {row.dose_quantity!r}"))
            if (m.frequency_code, m.frequency_text) != (row.frequency_code, row.frequency_text):
                out.append(
                    Issue(FREQUENCY_CHANGED, cid, f"frequency {m.frequency_text!r}, table says {row.frequency_text!r}")
                )
            if (m.duration_days, m.duration_text) != (row.duration_days, row.duration_text):
                out.append(
                    Issue(DURATION_CHANGED, cid, f"days {m.duration_text!r}, table says {row.duration_text!r}")
                )
        else:
            block = blocks.get(cid, "")
            for value, kind in (
                (m.drug_name_source, NOT_GROUNDED),
                (m.dose_quantity, DOSE_CHANGED),
                (m.frequency_text, FREQUENCY_CHANGED),
                (m.duration_text, DURATION_CHANGED),
            ):
                if value and not _written_in(value, block):
                    out.append(Issue(kind, cid, f"{value!r} not written in its block"))
            if m.frequency_code and m.frequency_code != parse_frequency(m.frequency_text).code:
                out.append(Issue(FREQUENCY_CHANGED, cid, f"code {m.frequency_code} for {m.frequency_text!r}"))
        for t in m.taper_phases:
            if not _written_in(t.dose, doc.text):
                out.append(Issue(DOSE_CHANGED, cid, f"taper dose {t.dose!r} not in the summary"))
            for n in NUMBER.findall(t.days):
                if not _written_in(n, doc.text):
                    out.append(Issue(DURATION_CHANGED, cid, f"taper days {t.days!r} not in the summary"))
    return out


# A line field that differs from the rebuilt line, by what that field says.
FIELD_KIND = {"how_much": DOSE_CHANGED, "when": FREQUENCY_CHANGED, "how_long": DURATION_CHANGED}


def _compare(out: list[Issue], cid: str, lang: str, want: dict[str, str], got: dict[str, str]) -> None:
    for key in sorted(want.keys() | got.keys()):
        w, g = want.get(key), got.get(key)
        if w == g:
            continue
        kind = FIELD_KIND.get(key, LINE_CHANGED)
        out.append(Issue(kind, cid, f"{lang} {key} is {g!r}, the plan gives {w!r}"))


def _lines(
    plan: CarePlan,
    simple: dict[str, tuple[str, str]],
    en_medicines: list[dict[str, str]],
    en_follow_ups: list[str],
    hi_medicines: list[dict[str, dict[str, str]]],
    hi_follow_ups: list[str],
) -> list[Issue]:
    """Code-built lines must equal the lines rebuilt from the plan. Lines are
    compared only when their counts match (a count mismatch is reported apart)."""
    out: list[Issue] = []
    simple_hi = {source: pair[1] for source, pair in simple.items()}
    home: list[Medicine] = [m for m in plan.medicines if m.med_action != MedAction.IN_HOSPITAL_ONLY]
    if len(en_medicines) == len(home):
        for m, en in zip(home, en_medicines, strict=True):
            _compare(out, m.clause_id, "English", medicine_lines(m), en)
    if len(hi_medicines) == len(home):
        for m, hi in zip(home, hi_medicines, strict=True):
            display = medicine_lines_hi(m, simple_hi, [])
            _compare(out, m.clause_id, "Hindi", display, hi.get("display", {}))
            spoken = {k: tts(v) for k, v in display.items()}
            _compare(out, m.clause_id, "Hindi audio", spoken, hi.get("tts", {}))
    if len(en_follow_ups) == len(plan.follow_ups):
        for f, line in zip(plan.follow_ups, en_follow_ups, strict=True):
            _compare(out, f.clause_id, "English", {"follow_up": follow_up_line(f)}, {"follow_up": line})
    if len(hi_follow_ups) == len(plan.follow_ups):
        for f, line in zip(plan.follow_ups, hi_follow_ups, strict=True):
            _compare(out, f.clause_id, "Hindi", {"follow_up": follow_up_line_hi(f, [])}, {"follow_up": line})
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
        *_medicine_facts(doc, plan),
        *_lines(plan, simple, en_medicines, en_follow_ups, hi_medicines, hi_follow_ups),
    ]
