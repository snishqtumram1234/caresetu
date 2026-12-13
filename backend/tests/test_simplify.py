"""Chunk 7: the LLM only simplifies free text, and a reply that changes a number
or a < / > sign is thrown away."""

import json
from pathlib import Path

import pytest

from caresetu.core.schema import (
    CarePlan,
    Category,
    DietActivity,
    MedAction,
    Medicine,
    Polarity,
    Subject,
    WarningSign,
)
from caresetu.core.simplify import build_prompt, free_texts, simplify

SYNTHETIC = Path(__file__).resolve().parents[2] / "synthetic"

PLAN = CarePlan(
    medicines=[
        Medicine(
            clause_id="CL030",
            raw_quote="TAB. SECRETDRUG 500 MG",
            drug_name_source="TAB. SECRETDRUG 500 MG",
            dose_quantity="7 TAB",
            med_action=MedAction.PRN_SOS,
            conditional_note="IF FEVER > 100 F",
            patient_subject=Subject.PATIENT,
        )
    ],
    warning_signs=[
        WarningSign(
            clause_id="CL020", raw_quote="RBS < 70", trigger_condition="RBS < 70 MG/DL"
        )
    ],
    diet_activity=[
        DietActivity(
            clause_id="CL010",
            raw_quote="AVOID SUGAR",
            category=Category.DIET,
            polarity=Polarity.AVOID,
            instruction="AVOID SUGAR, SWEETS AND JAGGERY",
        )
    ],
    follow_ups=[],
)
TEXTS = ["AVOID SUGAR, SWEETS AND JAGGERY", "RBS < 70 MG/DL", "IF FEVER > 100 F"]
GOOD = {
    "T1": ("Do not eat sugar, sweets or jaggery.", "चीनी, मिठाई और गुड़ न खाएं।"),
    "T2": ("Blood sugar < 70 mg/dL.", "ब्लड शुगर < 70 mg/dL हो।"),
    "T3": ("If fever is > 100 F.", "अगर बुखार > 100 F हो।"),
}


def reply(items: dict[str, tuple[str, str]]) -> str:
    return json.dumps(
        {"items": [{"id": k, "en": en, "hi": hi} for k, (en, hi) in items.items()]}
    )


def test_only_free_text_is_collected() -> None:
    assert free_texts(PLAN) == TEXTS


def test_prompt_never_holds_medicine_names_or_doses() -> None:
    prompt = build_prompt(free_texts(PLAN))
    assert "SECRETDRUG" not in prompt
    assert "500" not in prompt
    assert "7 TAB" not in prompt
    assert all(t in prompt for t in TEXTS)


def test_good_reply_is_used() -> None:
    done, review = simplify(TEXTS, lambda p: reply(GOOD))
    assert done["RBS < 70 MG/DL"] == GOOD["T2"]
    assert len(done) == 3
    assert review == []


@pytest.mark.parametrize(
    ("item", "why"),
    [
        (("Blood sugar < 80 mg/dL.", "ब्लड शुगर < 70 mg/dL हो।"), "number"),
        (("Blood sugar < 70 mg/dL.", "ब्लड शुगर < 7 mg/dL हो।"), "number"),
        (("Blood sugar > 70 mg/dL.", "ब्लड शुगर < 70 mg/dL हो।"), "sign"),
        (("Blood sugar 70 mg/dL.", "ब्लड शुगर < 70 mg/dL हो।"), "sign"),
        (("Blood sugar < 70 mg/dL.", "ब्लड शुगर < ७० mg/dL हो।"), "Hindi digits"),
        (("Blood sugar < 70 mg/dL.", "Blood sugar < 70 mg/dL."), "not Hindi"),
    ],
)
def test_changed_item_is_thrown_away(item: tuple[str, str], why: str) -> None:
    done, review = simplify(TEXTS, lambda p: reply({**GOOD, "T2": item}))
    assert "RBS < 70 MG/DL" not in done, why
    assert len(done) == 2
    assert len(review) == 1
    assert "RBS < 70 MG/DL" in review[0]


def test_missing_item_goes_to_review() -> None:
    done, review = simplify(TEXTS, lambda p: reply({"T1": GOOD["T1"]}))
    assert len(done) == 1
    assert len(review) == 2


def test_bad_json_is_retried_once() -> None:
    replies = iter(["not json", reply(GOOD)])
    done, _ = simplify(TEXTS, lambda p: next(replies))
    assert len(done) == 3


def test_bad_json_twice_keeps_nothing() -> None:
    done, review = simplify(TEXTS, lambda p: "not json")
    assert done == {}
    assert len(review) == 1
    assert "not simplified" in review[0]


def test_no_llm_keeps_nothing_and_says_so() -> None:
    done, review = simplify(TEXTS, None)
    assert done == {}
    assert review == ["not simplified (no LLM): 3 free-text items kept as written"]


def test_no_text_makes_no_call() -> None:
    def fail(prompt: str) -> str:
        raise AssertionError("called")

    assert simplify([], fail) == ({}, [])


@pytest.mark.live
def test_live_groq_simplifies_one_dev_summary() -> None:
    from caresetu.cli import load_inputs
    from caresetu.core.hybrid import hybrid
    from caresetu.core.llm import groq_from_env

    llm, _ = groq_from_env()
    _, doc = load_inputs(SYNTHETIC / "batch_001.json")[0]
    plan, _ = hybrid(doc, None)
    texts = free_texts(plan)
    done, review = simplify(texts, llm)
    assert len(done) >= len(texts) // 2, review


def test_avoid_kept_only_in_polarity_is_sent_with_the_text() -> None:
    lost = DietActivity(
        clause_id="CL011",
        raw_quote="DO NOT STOP INSULIN WITHOUT CONSULTING DOCTOR",
        category=Category.OTHER,
        polarity=Polarity.AVOID,
        instruction="STOP INSULIN WITHOUT CONSULTING DOCTOR",
    )
    kept = lost.model_copy(update={"instruction": "DO NOT SKIP MEALS"})
    plan = PLAN.model_copy(update={"diet_activity": [lost, kept]})
    texts = free_texts(plan)
    assert texts[0] == "AVOID STOP INSULIN WITHOUT CONSULTING DOCTOR"
    assert texts[1] == "DO NOT SKIP MEALS"


@pytest.mark.parametrize(
    "rule",
    [
        "one item per input",  # 3 warning signs were merged into one sentence
        "every limit and amount",  # "1.5 LITRES PER DAY" became "as instructed"
        "never add a condition",  # "Avoid NSAIDs" gained "without doctor approval"
        "never add an action",  # warning signs gained "call the doctor"
        "as instructed",
    ],
)
def test_prompt_names_what_the_live_run_got_wrong(rule: str) -> None:
    assert rule in build_prompt(TEXTS)
