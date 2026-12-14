"""Page 3 demo: the six Chunk 8 mutations, each made on a clean case and run
through the real safety checker. The Chunk 8 tests use the same cases.

The demo cases are repo test data (the FAKE01 fixture and synthetic FAKE0001),
never patient data. No model is called.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from caresetu.cli import load_inputs
from caresetu.core.english import english_plan
from caresetu.core.hindi import hindi_plan
from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import Document, ingest_file
from caresetu.core.rules import sentence_stops
from caresetu.core.schema import (
    CarePlan,
    Category,
    DietActivity,
    Frequency,
    MedAction,
    Medicine,
    Polarity,
    Subject,
)
from caresetu.core.verify import Issue, check

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "backend" / "tests" / "fixtures"

DO_NOT_STOP = "DO NOT STOP TAB. CLOPIDOGREL AND ECOSPRIN AV WITHOUT ASKING CARDIOLOGIST"
SWEETS = "AVOID SWEETS AND SUGAR"
# Hand-written good simplifications (test and demo data only, not shown to patients).
SIMPLE = {
    DO_NOT_STOP: (
        "Do not stop Clopidogrel and Ecosprin AV tablets without asking the heart doctor (cardiologist).",
        "हृदय रोग विशेषज्ञ (cardiologist) से पूछे बिना Clopidogrel और Ecosprin AV की गोलियाँ बंद न करें।",
    ),
    SWEETS: ("Avoid sweets and sugar.", "मिठाई और चीनी न खाएं।"),
}


@dataclass
class Case:
    doc: Document
    plan: CarePlan
    simple: dict[str, tuple[str, str]]
    en_medicines: list[dict[str, str]]
    en_follow_ups: list[str]
    hi_medicines: list[dict[str, dict[str, str]]]
    hi_follow_ups: list[str]


def build(doc: Document, plan: CarePlan, simple: dict[str, tuple[str, str]]) -> Case:
    """The lines the pipeline makes from this plan."""
    en = english_plan(plan)
    hi_medicines, hi_follow_ups, _ = hindi_plan(
        plan, {source: pair[1] for source, pair in simple.items()}
    )
    return Case(
        doc,
        plan,
        simple,
        cast(list[dict[str, str]], en["medicines"]),
        cast(list[str], en["follow_ups"]),
        hi_medicines,
        hi_follow_ups,
    )


def issues(case: Case) -> list[Issue]:
    return check(
        case.doc,
        case.plan,
        case.simple,
        case.en_medicines,
        case.en_follow_ups,
        case.hi_medicines,
        case.hi_follow_ups,
    )


def stopped_in_text(doc: Document) -> list[Medicine]:
    """The STOP/HOLD medicines a summary writes in sentences, added as the model
    adds them, so a demo plan built without the model is complete."""
    blocks = {b.clause_id: b for b in doc.blocks}
    out: list[Medicine] = []
    for clause_id, action, name in sentence_stops(doc):
        if all(m.drug_name_source != name for m in out):
            out.append(
                Medicine(
                    clause_id=clause_id,
                    raw_quote=blocks[clause_id].raw_text,
                    drug_name_source=name,
                    med_action=MedAction(action),
                    patient_subject=Subject.PATIENT,  # demo cases: no mother/baby
                )
            )
    return out


def block_id(doc: Document, text: str) -> str:
    return next(b.clause_id for b in doc.blocks if b.raw_text == text)


def fake01() -> Case:
    """FAKE01 fixture, rules plan plus two advice lines and their simplification."""
    doc = ingest_file(FIXTURES / "FAKE01_cardiac_diabetes.txt")
    plan, _ = hybrid(doc, None)
    plan.diet_activity = [
        DietActivity(
            clause_id=block_id(doc, text),
            raw_quote=text,
            category=category,
            polarity=Polarity.AVOID,
            instruction=text,
        )
        for text, category in ((DO_NOT_STOP, Category.OTHER), (SWEETS, Category.DIET))
    ]
    plan.medicines += stopped_in_text(doc)
    return build(doc, plan, dict(SIMPLE))


def fake0001() -> Case:
    """Synthetic FAKE0001 (dev split), rules plan."""
    doc = dict(load_inputs(ROOT / "synthetic" / "batch_001.json"))["FAKE0001"]
    plan, _ = hybrid(doc, None)
    plan.medicines += stopped_in_text(doc)
    return build(doc, plan, {})


def med(case: Case, name: str) -> Medicine:
    return next(m for m in case.plan.medicines if name in m.drug_name_source)


# --- the six demo mutations ----------------------------------------------------


# What the pipeline does with the failing line (core/repair.py).
TO_HUMAN = "Blocked: table and template lines are never sent to the model; the plan goes to a human."
REPAIR = (
    "Model-written line: re-sent to the model alone with the reason (2 retries at most);"
    " if it still fails, the source text is shown as written and the plan goes to a human."
)


@dataclass
class Mutated:
    case: Case
    before: str
    after: str
    next_step: str = TO_HUMAN


def drop_medicine(case: Case) -> Mutated:
    gone = case.plan.medicines[1]
    del case.plan.medicines[1]
    case = build(case.doc, case.plan, case.simple)
    before = f"{gone.drug_name_source} {gone.dose_quantity} {gone.frequency_text}"
    return Mutated(case, before, "(left out of the plan)")


def alter_dose(case: Case) -> Mutated:
    m = med(case, "CLOPIDOGREL")
    before = f"{m.drug_name_source} {m.dose_quantity}"
    m.dose_quantity = "150MG"
    return Mutated(
        build(case.doc, case.plan, case.simple),
        before,
        f"{m.drug_name_source} {m.dose_quantity}",
    )


def shift_frequency(case: Case) -> Mutated:
    m = med(case, "GLYCOMET")
    before = f"{m.drug_name_source} {m.dose_quantity} {m.frequency_code}"
    m.dose_quantity, m.frequency_code, m.frequency_text = "2 TAB", Frequency.OD, "OD"
    after = f"{m.drug_name_source} {m.dose_quantity} {m.frequency_code}"
    return Mutated(build(case.doc, case.plan, case.simple), before, after)


def inject_timing(case: Case) -> Mutated:
    en, hi = case.simple[SWEETS]
    added = en + " Take your tablets in the morning with food."
    case.simple[SWEETS] = (added, hi)
    return Mutated(case, en, added, REPAIR)


def flip_english(case: Case) -> Mutated:
    en, hi = case.simple[DO_NOT_STOP]
    flipped = en.replace("Do not stop", "Stop")
    case.simple[DO_NOT_STOP] = (flipped, hi)
    return Mutated(case, en, flipped, REPAIR)


def flip_hindi(case: Case) -> Mutated:
    en, hi = case.simple[DO_NOT_STOP]
    flipped = hi.replace("बंद न करें", "बंद करें")
    case.simple[DO_NOT_STOP] = (en, flipped)
    return Mutated(case, hi, flipped, REPAIR)


# name -> (the clean case, how to break it)
MUTATIONS: dict[str, tuple[Callable[[], Case], Callable[[Case], Mutated]]] = {
    "drop_medicine": (fake01, drop_medicine),
    "alter_dose": (fake01, alter_dose),
    "shift_frequency": (fake0001, shift_frequency),
    "inject_timing": (fake01, inject_timing),
    "flip_english": (fake01, flip_english),
    "flip_hindi": (fake01, flip_hindi),
}


def run(name: str) -> dict[str, object]:
    """The checker on the clean case, then on the same case broken one way."""
    base, mutate = MUTATIONS[name]
    mutated = mutate(base())
    return {
        "name": name,
        "before": mutated.before,
        "after": mutated.after,
        "next_step": mutated.next_step,
        "clean_issues": [vars(i) for i in issues(base())],
        "issues": [vars(i) for i in issues(mutated.case)],
    }
