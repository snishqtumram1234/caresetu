"""An official H2 summary through the website (review page, fridge sheet,
timetable, audio). Values come from core/h2.py (rules only, official drug
reference) and the words from core/h2_text.py: the same tables that write
submission/H2_predictions.jsonl. Every item points at the block of the line it
was read from, so the review page can show its source.
"""

import re
from collections import Counter
from pathlib import Path

from caresetu.core.h2 import MED_HEADS, H2Plan, Med, load_drugs, read_h2
from caresetu.core.h2_text import _continue as continue_line
from caresetu.core.h2_text import (
    advice,
    build,
    follow_up,
    medicine_fields,
    stop_fields,
)
from caresetu.core.hindi import tts
from caresetu.core.ingest import Block, Document
from caresetu.core.readability import en_grade, hi_words_per_sentence
from caresetu.core.repair import Result
from caresetu.core.schema import (
    CarePlan,
    Category,
    DietActivity,
    FollowUp,
    Frequency,
    MedAction,
    Medicine,
    Polarity,
    Subject,
    TaperPhase,
    WarningSign,
)
from caresetu.core.verify import Issue

FORMS = {
    "tablet": "tablet",
    "capsule": "capsule",
    "injection": "injection",
    "syrup": "syrup",
    "inhaler": "inhaler",
    "rotacap": "inhaler",
    "eye drops": "drops",
    "ointment": "cream",
}
ROUTES = {"SC": "S/C", "SL": "S/L"}
# "1-0-1" -> Morning, Night; the fridge sheet ticks these. Never guessed: a
# line with no slots ("BD") gets no ticks, only its words.
SLOT_NAMES = {
    3: ("Morning", "Noon", "Night"),
    4: ("Morning", "Noon", "Evening", "Night"),
}


def is_h2(text: str) -> bool:
    """The official H2 format: the pack's hospital and one of its medicine headings."""
    if "CHANDRAPURI DISTRICT HOSPITAL" not in text.upper():
        return False
    return any(line.strip() in MED_HEADS for line in text.splitlines())


def _norm(text: str) -> str:
    return " ".join(text.upper().split())


class _Finder:
    """The block holding each source line, searched in reading order."""

    def __init__(self, doc: Document) -> None:
        self.blocks: list[Block] = doc.blocks
        self.next = 0

    def block(self, line: str) -> Block | None:
        want = _norm(line.splitlines()[0]) if line.strip() else ""
        order: list[int] = [*range(self.next, len(self.blocks)), *range(self.next)]
        for i in order:
            block = self.blocks[i]
            if want and want in _norm(block.raw_text):
                self.next = i + 1
                return block
        return None


def _days(duration: str) -> int | None:
    m = re.fullmatch(r"(\d+) (day|week)s?", duration)
    if not m:
        return None
    return int(m.group(1)) * (7 if m.group(2) == "week" else 1)


def _code(code: str | None) -> Frequency | None:
    return Frequency(code) if code and code in Frequency.__members__ else None


def _medicine(m: Med, block: Block) -> Medicine:
    parts = m.slots.split("-") if m.slots else []
    names = SLOT_NAMES.get(len(parts), ())
    slots = [n for n, p in zip(names, parts, strict=False) if p not in ("0", "")]
    days = None if m.taper else _days(m.duration)
    return Medicine(
        clause_id=block.clause_id,
        raw_quote=block.raw_text,
        drug_name_source=m.name,
        dose_quantity=m.dose or None,
        dose_form=FORMS.get(m.form),
        route=ROUTES.get(m.route or ""),
        frequency_code=_code(m.freq_code),
        frequency_text=m.freq_written or None,
        timing=", ".join(slots) or None,
        duration_days=days,
        duration_text=None if days is not None or m.taper else m.duration or None,
        med_action=MedAction.PRN_SOS if m.freq_code == "SOS" else MedAction.START,
        taper_phases=[
            TaperPhase(days=du, dose=dose, frequency_code=_code(c))
            for dose, c, du in m.taper
        ],
        patient_subject=Subject.PATIENT,
    )


def _texts(plan: H2Plan) -> dict[str, tuple[str, str]]:
    """Source line -> (plain English, Hindi) for advice and warning signs.
    Lines with no plain wording are in build()'s review notes already."""
    unused: list[str] = []
    out = {}
    for line in plan.continue_previous:
        out[line] = continue_line(line, unused)
    for line in [
        *plan.warning_signs,
        *plan.diet,
        *plan.activity,
        *plan.wound_care,
        *plan.other_advice,
    ]:
        out.setdefault(line, advice(line, unused))
    return out


def _check(
    plan: CarePlan, en: list[dict[str, str]], hi: list[dict[str, str]]
) -> list[Issue]:
    """Each line names its own medicine, in both languages, with every number
    of its dose: a line can never lose or change a dose silently."""
    out = []
    for m, e, h in zip(plan.medicines, en, hi, strict=True):
        nums = re.findall(r"\d+(?:\.\d+)?", m.dose_quantity or "")
        for lang, line in (("en", e), ("hi", h)):
            if line["what"] != m.drug_name_source:
                out.append(Issue("MISSING", m.clause_id, f"{lang}: name differs"))
            for n in nums:
                if not re.search(
                    rf"(?<![\d.]){re.escape(n)}(?![\d.])", line["how_much"]
                ):
                    out.append(
                        Issue(
                            "DOSE_CHANGED", m.clause_id, f"{lang}: dose {n} not in line"
                        )
                    )
    return out


def _line(
    en: dict[str, str], hi: dict[str, str]
) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    return en, {"display": hi, "tts": {k: tts(v) for k, v in hi.items()}}


def h2_result(doc: Document, drug_reference: Path) -> Result:
    """Read an H2 summary and write its lines. A line that cannot be placed in
    the document, or a phrase with no plain wording, goes to the review notes:
    nothing is dropped silently."""
    plan = read_h2(doc.text, load_drugs(drug_reference))
    sheet = build(plan)
    review = list(sheet.review)
    find = _Finder(doc)
    meds: list[Medicine] = []
    en_meds: list[dict[str, str]] = []
    hi_meds: list[dict[str, dict[str, str]]] = []
    for m in plan.medicines:
        block = find.block(m.line)
        if block is None:
            review.append(f"H2 line not placed in the document: {m.line}")
            continue
        meds.append(_medicine(m, block))
        en, hi = _line(*medicine_fields(m, []))  # notes: in sheet.review already
        en_meds.append(en)
        hi_meds.append(hi)
    for name, why in plan.stops:
        block = find.block(name)
        if block is None:
            review.append(f"H2 stop line not placed in the document: {name}")
            continue
        meds.append(
            Medicine(
                clause_id=block.clause_id,
                raw_quote=block.raw_text,
                drug_name_source=name,
                med_action=MedAction.STOP,
                patient_subject=Subject.PATIENT,
            )
        )
        en, hi = _line(*stop_fields(name, why))
        en_meds.append(en)
        hi_meds.append(hi)
    warnings = []
    for w in plan.warning_signs:
        if block := find.block(w):
            warnings.append(
                WarningSign(
                    clause_id=block.clause_id,
                    raw_quote=block.raw_text,
                    trigger_condition=w,
                )
            )
        else:
            review.append(f"H2 warning sign not placed in the document: {w}")
    advice_items = []
    for items, category in (
        (plan.diet, Category.DIET),
        (plan.activity, Category.ACTIVITY),
        (plan.wound_care + plan.other_advice + plan.continue_previous, Category.OTHER),
    ):
        for a in dict.fromkeys(items):
            if block := find.block(a):
                advice_items.append(
                    DietActivity(
                        clause_id=block.clause_id,
                        raw_quote=block.raw_text,
                        category=category,
                        polarity=Polarity.DO,  # the plain wording keeps any "do not"
                        instruction=a,
                    )
                )
            else:
                review.append(f"H2 advice not placed in the document: {a}")
    fus, en_fus, hi_fus = [], [], []
    for f in plan.follow_ups:
        block = find.block(f.line)
        if block is None:
            review.append(f"H2 follow-up not placed in the document: {f.line}")
            continue
        fus.append(
            FollowUp(
                clause_id=block.clause_id,
                raw_quote=block.raw_text,
                calendar_date=f.date,
                department_or_test=f.line,
            )
        )
        l_en, l_hi, _, _ = follow_up(f.line, f.date, [])
        en_fus.append(l_en)
        hi_fus.append(l_hi)
    care = CarePlan(
        medicines=meds,
        warning_signs=warnings,
        diet_activity=advice_items,
        follow_ups=fus,
    )
    issues = _check(care, en_meds, [h["display"] for h in hi_meds])
    review += [f"{i.kind} {i.clause_id}: {i.detail}" for i in issues]
    return Result(
        plan=care,
        simple=_texts(plan),
        english={"medicines": en_meds, "follow_ups": en_fus},
        hindi={"medicines": hi_meds, "follow_ups": hi_fus},
        issues=issues,
        review=review,
        notes=[],
        stats=Counter(),
        readability=[
            {
                "source": "whole care plan (H2)",
                "en_grade": en_grade(sheet.en),
                "too_short_to_grade": False,
                "hi_words_per_sentence_proxy": round(
                    hi_words_per_sentence(sheet.hi), 1
                ),
            }
        ],
    )
