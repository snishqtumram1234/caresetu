"""A STOP or HOLD medicine written in a sentence is found by code, without the
model. When the model is rate-limited or misses it, the checker names the exact
medicine for the doctor instead of dropping it silently."""

import json

import pytest

from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import ingest_text
from caresetu.core.repair import finish
from caresetu.core.rules import sentence_stops


def stops(text: str) -> list[tuple[str, str]]:
    doc = ingest_text(f"HOSPITAL COURSE & TREATMENT GIVEN :\n{text}\n")
    return [(action, name) for _, action, name in sentence_stops(doc)]


@pytest.mark.parametrize(
    "text, want",
    [
        # the real misses from the dev and holdout runs
        ("STOP TAB. TRANEXAMIC ACID 500 MG WHICH PATIENT WAS TAKING PRIOR", [("STOP", "TRANEXAMIC ACID")]),
        ("HOLD TAB. ECOSPRIN 75 MG FOR 5 DAYS POST-OP", [("HOLD", "ECOSPRIN")]),
        ("HOLD TAB. TELMISARTAN 40 MG PRIOR TO INITIATING ARNI.", [("HOLD", "TELMISARTAN")]),
        ("K\\C\\O HTN ON TAB. AMLODIPINE 5 MG OD. STOP TAB. ALPRAZOLAM 0.5 MG WHICH", [("STOP", "ALPRAZOLAM")]),
        ("STOP INJ. HUMAN MIXTARD 30/70 POST DELIVERY", [("STOP", "HUMAN MIXTARD")]),
        ("STOP TAB. METFORMIN 1000 MG AND STOP TAB. GLIMEPIRIDE 4 MG IN VIEW", [("STOP", "METFORMIN"), ("STOP", "GLIMEPIRIDE")]),
        # written after the name
        ("HENCE TAB. METFORMIN WAS STOPPED AND TAB. RAMIPRIL WITHHELD.", [("STOP", "METFORMIN"), ("HOLD", "RAMIPRIL")]),
        ("TAB. RAMIPRIL 2.5MG - HOLD TILL REPEAT CREATININE", [("HOLD", "RAMIPRIL")]),
        ("TAB. GLIMEPIRIDE 1MG - STOPPED. DO NOT RESTART", [("STOP", "GLIMEPIRIDE")]),
        ("TAB. METFORMIN 500MG - STOPPED. DO NOT RESTART WITHOUT ADVICE", [("STOP", "METFORMIN")]),
        # not a stop: never flagged
        ("HOLD TAB. METFORMIN 1000 MG ON ADMISSION, RESTARTED AT LOWER DOSE AT DISCHARGE.", []),
        ("DO NOT STOP TAB. CLOPIDOGREL AND ECOSPRIN AV WITHOUT ASKING", []),
        ("DO NOT TAKE ASPIRIN OR BRUFEN PAINKILLERS", []),
        ("INJ. HEPARIN, NTG INFUSION (TAPERED AND STOPPED), I\\V FLUIDS", []),
        ("VOMITING STOPPED. TOLERATING SOFT DIET", []),
    ],
)  # fmt: skip
def test_stop_and_hold_in_sentences_are_found(
    text: str, want: list[tuple[str, str]]
) -> None:
    assert stops(text) == want


SUMMARY = """HOSPITAL COURSE & TREATMENT GIVEN :
STOP TAB. TRANEXAMIC ACID 500 MG WHICH PATIENT WAS TAKING PRIOR TO SURGERY.

ADVICE ON DISCHARGE MEDICINE :
S.NO | MEDICINE | DOSE | FREQUENCY | MORNING | NOON | EVENING | NIGHT | DAYS
1 | TAB. PAN 40 | 1 TAB | OD | YES | NO | NO | NO | 15
"""


def review_without_model() -> list[str]:
    doc = ingest_text(SUMMARY)
    plan, plan_review = hybrid(doc, None)
    return finish(doc, plan, plan_review, None).review


def test_a_stop_the_plan_does_not_have_is_named_for_the_doctor() -> None:
    named = [r for r in review_without_model() if "TRANEXAMIC ACID" in r]
    assert named and "STOP" in named[0]


def test_no_flag_when_the_plan_has_the_stop() -> None:
    doc = ingest_text(SUMMARY)
    clause = next(b.clause_id for b in doc.blocks if "TRANEXAMIC" in b.raw_text)
    stop = {
        "clause_id": clause,
        "raw_quote": "STOP TAB. TRANEXAMIC ACID 500 MG",
        "name": "TAB. TRANEXAMIC ACID 500 MG",
        "med_action": "STOP",
        "patient_subject": "PATIENT",
    }
    empty: dict[str, object] = {
        "row_notes": [],
        "warning_signs": [],
        "diet_activity": [],
        "follow_ups": [],
    }
    reply = json.dumps(empty | {"other_medicines": [stop]})
    plan, plan_review = hybrid(doc, lambda _: reply)
    review = finish(doc, plan, plan_review, None).review
    assert not [r for r in review if "TRANEXAMIC ACID" in r and "sentence" in r]


def test_a_table_medicine_a_sentence_stops_is_flagged() -> None:
    text = SUMMARY.replace("TRANEXAMIC ACID 500 MG", "PAN 40 MG")
    doc = ingest_text(text)
    plan, plan_review = hybrid(doc, None)
    review = finish(doc, plan, plan_review, None).review
    assert [r for r in review if "PAN" in r and "says to take it" in r]
