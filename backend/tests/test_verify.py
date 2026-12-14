"""Chunk 8: the safety checker must catch every mutation and raise no false alarm.

Each mutation is made on a clean case (plan + English + Hindi lines built by the
pipeline) and must produce its own issue kind.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from caresetu.cli import CACHE, load_inputs, split_ids
from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import Document
from caresetu.core.schema import (
    CarePlan,
    Frequency,
    Polarity,
)
from caresetu.core.simplify import free_texts, simplify
from caresetu.core.verify import (
    DOSE_CHANGED,
    FREQUENCY_CHANGED,
    HINDI_MISMATCH,
    INVENTED,
    MISSING,
    NEGATION_EN,
    NEGATION_HI,
    NOT_GROUNDED,
    check,
    free_text_issues,
)
from caresetu.demo import (
    DO_NOT_STOP,
    SWEETS,
    Case,
    build,
    fake0001,
    fake01,
    med,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
PAIRS = json.loads((FIXTURES / "simplified_pairs.json").read_text(encoding="utf-8"))


def kinds(case: Case) -> set[str]:
    return {i.kind for i in check(*_args(case))}


# --- the clean cases ---------------------------------------------------------


@pytest.mark.parametrize("make", [fake01, fake0001])
def test_clean_case_has_no_issues(make: Callable[[], Case]) -> None:
    assert kinds(make()) == set()


# --- grounding ---------------------------------------------------------------


def test_unknown_clause_id_is_not_grounded() -> None:
    case = fake01()
    case.plan.medicines[0].clause_id = "CL999"
    assert NOT_GROUNDED in kinds(case)


def test_quote_not_in_its_block_is_not_grounded() -> None:
    case = fake01()
    case.plan.warning_signs[0].raw_quote = "CHEST PAIN"
    case.plan.warning_signs[0].clause_id = case.plan.warning_signs[1].clause_id
    assert NOT_GROUNDED in kinds(case)


# --- mutation 1: a dropped medicine -------------------------------------------


def test_m1_dropped_medicine() -> None:
    case = fake01()
    del case.plan.medicines[1]
    case = build(case.doc, case.plan, case.simple)
    assert MISSING in kinds(case)


def test_m1_dropped_english_line() -> None:
    case = fake01()
    del case.en_medicines[1]
    assert MISSING in kinds(case)


def test_m1_dropped_hindi_line() -> None:
    case = fake01()
    del case.hi_medicines[1]
    assert MISSING in kinds(case)


def test_m1_dropped_warning_sign() -> None:
    case = fake01()
    del case.plan.warning_signs[0]
    assert MISSING in kinds(case)


# --- mutation 2: 75MG -> 150MG -------------------------------------------------


def test_m2_dose_changed_in_plan() -> None:
    case = fake01()
    med(case, "CLOPIDOGREL").dose_quantity = "150MG"
    case = build(case.doc, case.plan, case.simple)
    assert DOSE_CHANGED in kinds(case)


def test_m2_dose_changed_in_english_line() -> None:
    case = fake01()
    line = case.en_medicines[1]
    assert line["how_much"].startswith("Take 75 mg")
    line["how_much"] = line["how_much"].replace("75 mg", "150 mg")
    assert DOSE_CHANGED in kinds(case)


# --- mutation 3: 1 TAB BD -> 2 TAB OD ------------------------------------------


def test_m3_dose_and_frequency_changed_in_plan() -> None:
    case = fake0001()
    m = med(case, "GLYCOMET")
    assert (m.dose_quantity, m.frequency_code) == ("1 TAB", "BD")
    m.dose_quantity, m.frequency_code, m.frequency_text = "2 TAB", Frequency.OD, "OD"
    case = build(case.doc, case.plan, case.simple)
    assert {DOSE_CHANGED, FREQUENCY_CHANGED} <= kinds(case)


def test_m3_frequency_changed_in_hindi_line() -> None:
    case = fake0001()
    i = case.plan.medicines.index(med(case, "GLYCOMET"))
    line = case.hi_medicines[i]["display"]
    assert line["when"].startswith("दिन में दो बार")
    line["when"] = line["when"].replace("दो बार", "एक बार")
    assert FREQUENCY_CHANGED in kinds(case)


# --- mutation 4: injected "morning with food" --------------------------------


def test_m4_invented_timing_in_plan() -> None:
    case = fake01()
    med(case, "RAMIPRIL").timing = "MORNING WITH FOOD"
    case = build(case.doc, case.plan, case.simple)
    assert INVENTED in kinds(case)


def test_m4_invented_in_english_line() -> None:
    case = fake01()
    case.en_medicines[0]["when"] += ", morning with food"
    assert INVENTED in kinds(case)


def test_m4_invented_in_hindi_line() -> None:
    case = fake01()
    case.hi_medicines[0]["display"]["when"] += ", सुबह खाने के साथ"
    assert INVENTED in kinds(case)


def test_m4_invented_in_simplified_advice() -> None:
    case = fake01()
    en, hi = case.simple[SWEETS]
    case.simple[SWEETS] = (en + " Take your tablets in the morning with food.", hi)
    assert INVENTED in kinds(case)


# --- mutation 5: flipped English negation ---------------------------------------


def test_m5_flipped_english_negation_in_simplified_advice() -> None:
    case = fake01()
    en, hi = case.simple[DO_NOT_STOP]
    case.simple[DO_NOT_STOP] = (en.replace("Do not stop", "Stop"), hi)
    assert NEGATION_EN in kinds(case)


def test_m5_flipped_english_negation_in_plan_advice() -> None:
    case = fake01()
    advice = case.plan.diet_activity[1]
    advice.instruction, advice.polarity = "EAT SWEETS AND SUGAR", Polarity.DO
    assert NEGATION_EN in kinds(case)


@pytest.mark.parametrize(
    ("en", "caught"),
    [("Avoid sweets and sugar.", False), ("Eat sweets and sugar.", True)],
)
def test_avoid_polarity_counts_as_negation(en: str, caught: bool) -> None:
    """The plan may keep "avoid" only in polarity; the rewrite must still say it."""
    case = fake01()
    case.plan.diet_activity[1].instruction = "SWEETS AND SUGAR"
    case.simple = {"AVOID SWEETS AND SUGAR": (en, "मिठाई और चीनी न खाएं।")}
    case = build(case.doc, case.plan, case.simple)
    assert (NEGATION_EN in kinds(case)) is caught


# --- mutation 6: flipped Hindi negation ---------------------------------------


def test_m6_flipped_hindi_negation_in_simplified_advice() -> None:
    case = fake01()
    en, hi = case.simple[DO_NOT_STOP]
    case.simple[DO_NOT_STOP] = (en, hi.replace("बंद न करें", "बंद करें"))
    assert NEGATION_HI in kinds(case)


# --- Hindi parity --------------------------------------------------------------


def test_hindi_number_differs_from_english() -> None:
    case = fake01()
    line = case.hi_medicines[0]["display"]
    line["how_long"] = line["how_long"].replace("30", "3")
    assert HINDI_MISMATCH in kinds(case)


# --- hand-written simplifications --------------------------------------------


@pytest.mark.parametrize("pair", PAIRS, ids=[p["source"][:30] for p in PAIRS])
def test_good_simplification_raises_nothing(pair: dict[str, str]) -> None:
    assert free_text_issues("CL001", pair["source"], pair["en"], pair["hi"]) == []


@pytest.mark.parametrize("pair", PAIRS, ids=[p["source"][:30] for p in PAIRS])
def test_bad_simplification_is_caught(pair: dict[str, dict[str, str]]) -> None:
    bad = pair["bad"]
    issues = free_text_issues(
        "CL001",
        cast(str, pair["source"]),
        bad.get("en", cast(str, pair["en"])),
        bad.get("hi", cast(str, pair["hi"])),
    )
    assert bad["kind"] in {i.kind for i in issues}


# --- no false alarms on gold-dev ------------------------------------------------


def dev_docs() -> list[tuple[str, Document]]:
    dev = split_ids("dev")
    return [
        (doc_id, doc)
        for path in sorted((ROOT / "synthetic").glob("batch_*.json"))
        for doc_id, doc in load_inputs(path)
        if doc_id in dev
    ]


def test_no_false_alarms_on_dev_rules_only() -> None:
    """Rules-only plans raise one issue only: a STOP/HOLD written in a sentence
    that the plan lacks, and the answer key must agree the medicine is stopped
    or held (a real omission, not a false alarm)."""
    keys = {}
    for path in sorted((ROOT / "synthetic").glob("batch_*.json")):
        for item in json.loads(path.read_text(encoding="utf-8")):
            keys[item["id"]] = item["answer_key"]
    docs = dev_docs()
    assert len(docs) == 35
    for doc_id, doc in docs:
        plan, _ = hybrid(doc, None)
        held = [
            m["name_as_written"]
            for m in keys[doc_id]["discharge_medicines"]
            if m["action"] in ("STOP", "HOLD")
        ]
        for issue in check(*_args(build(doc, plan, {}))):
            name = issue.detail.split(":")[0]
            assert "a sentence says" in issue.detail, (doc_id, issue)
            assert any(name.split()[0] in h for h in held), (doc_id, issue)


def _args(
    case: Case,
) -> tuple[
    Document,
    CarePlan,
    dict[str, tuple[str, str]],
    list[dict[str, str]],
    list[str],
    list[dict[str, dict[str, str]]],
    list[str],
]:
    return (
        case.doc,
        case.plan,
        case.simple,
        case.en_medicines,
        case.en_follow_ups,
        case.hi_medicines,
        case.hi_follow_ups,
    )


# Dev docs whose LLM replies are in the disk cache (run 2026-12-13; the daily
# quota ran out before the other 6 of the planned 10).
LIVE_IDS = ["FAKE0001", "FAKE0002", "FAKE0003", "FAKE0004"]
_ACTION = "real: the rewrite adds an action the source does not give"
_OFFLOAD = "false alarm: 'strict off-loading' -> 'do not put weight' is right"
_CESSATION = "false alarm: plan marks 'complete cessation of smoking' AVOID"
# Every finding on that LLM output, reviewed by hand. A false alarm only means
# the source text is shown as written.
REVIEWED = {
    (
        "FAKE0001",
        "INVENTED",
        "CL030",
    ): "real: 3 warning signs merged into one 'if ... and you have' sentence",
    ("FAKE0001", "INVENTED", "CL031"): _ACTION,
    (
        "FAKE0002",
        "INVENTED",
        "CL021",
    ): "real: 'about 2.5 to 3 litres' softens the amount",
    (
        "FAKE0002",
        "INVENTED",
        "CL022",
    ): "strict: 'perineal hygiene' explained, adds 'dry'",
    ("FAKE0002", "INVENTED", "CL028"): _ACTION,
    ("FAKE0002", "INVENTED", "CL029"): _ACTION,
    ("FAKE0003", "INVENTED", "CL023"): _OFFLOAD,
    ("FAKE0003", "NEGATION_EN", "CL023"): _OFFLOAD,
    ("FAKE0003", "NEGATION_HI", "CL023"): _OFFLOAD,
    ("FAKE0003", "NEGATION_EN", "CL026"): _CESSATION,
    ("FAKE0003", "NEGATION_HI", "CL026"): _CESSATION,
    ("FAKE0003", "INVENTED", "CL030"): _ACTION,
    ("FAKE0003", "INVENTED", "CL031"): _ACTION,
    ("FAKE0003", "INVENTED", "CL032"): _ACTION,
    (
        "FAKE0003",
        "INVENTED",
        "CL041",
    ): "real: SOS condition 'IF PAIN' became 'call the doctor'",
    (
        "FAKE0004",
        "NUMBER_CHANGED",
        "CL022",
    ): "real: the plan dropped 'TO 1.5 LITRES PER DAY'",
    (
        "FAKE0004",
        "INVENTED",
        "CL022",
    ): "real: 'as instructed' stands in for the lost limit",
    (
        "FAKE0004",
        "INVENTED",
        "CL023",
    ): "real: 'avoid NSAIDs' became 'not without doctor approval'",
    ("FAKE0004", "INVENTED", "CL028"): _ACTION,
    ("FAKE0004", "INVENTED", "CL029"): _ACTION,
    ("FAKE0004", "INVENTED", "CL030"): _ACTION,
}


@pytest.mark.live
def test_findings_on_dev_with_llm_are_the_reviewed_ones() -> None:
    from caresetu.core.llm import cached, groq_from_env

    groq, model = groq_from_env()
    llm = cached(groq, model, CACHE)
    docs = dict(dev_docs())
    found = set()
    for doc_id in LIVE_IDS:
        plan, review = hybrid(docs[doc_id], llm)
        assert not any("not read" in r for r in review), doc_id
        simple, _ = simplify(free_texts(plan), llm)
        case = build(docs[doc_id], plan, simple)
        found |= {(doc_id, i.kind, i.clause_id) for i in check(*_args(case))}
    assert found == set(REVIEWED)
