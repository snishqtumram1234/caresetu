"""Chunk 9: a failing simplified line is re-sent alone (at most 2 retries), then
the source text is kept and the plan goes to a human. Readability rewrites that
break a check are rolled back."""

import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from caresetu.core import repair
from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import Document, ingest_file
from caresetu.core.readability import en_grade, hi_words_per_sentence
from caresetu.core.repair import MAX_RETRIES, finish, simplify_checked
from caresetu.core.schema import CarePlan, Category, DietActivity, Polarity
from caresetu.core.simplify import free_texts
from caresetu.demo import stopped_in_text

FIXTURES = Path(__file__).parent / "fixtures"
# The 10 sample PDFs live in the top-level data/ folder, which is gitignored
# (hackathon files stay out of the zip): these tests skip without it.
SAMPLES = Path(__file__).resolve().parents[3] / "data" / "Discharge Summary Sample"
needs_samples = pytest.mark.skipif(not SAMPLES.exists(), reason="data/ not present")

DO_NOT_STOP = "DO NOT STOP TAB. CLOPIDOGREL AND ECOSPRIN AV WITHOUT ASKING CARDIOLOGIST"
SWEETS = "AVOID SWEETS AND SUGAR"
GOOD = {
    DO_NOT_STOP: (
        "Do not stop Clopidogrel and Ecosprin AV tablets without asking the heart doctor (cardiologist).",
        "हृदय रोग विशेषज्ञ (cardiologist) से पूछे बिना Clopidogrel और Ecosprin AV की गोलियाँ बंद न करें।",
    ),
    SWEETS: ("Avoid sweets and sugar.", "मिठाई और चीनी न खाएं।"),
}
# The negation is gone: "do not stop" became "stop".
FLIPPED = (
    "Stop Clopidogrel and Ecosprin AV tablets without asking the heart doctor (cardiologist).",
    "हृदय रोग विशेषज्ञ (cardiologist) से पूछे बिना Clopidogrel और Ecosprin AV की गोलियाँ बंद करें।",
)


def fake(
    answers: dict[str, list[tuple[str, str]]],
) -> tuple[Callable[[str], str], list[str]]:
    """An LLM that answers each item with the next answer listed for its text."""
    calls: list[str] = []

    def llm(prompt: str) -> str:
        calls.append(prompt)
        items = []
        for line in prompt.split("ITEMS:\n", 1)[1].splitlines():
            found = re.fullmatch(r"(T\d+): (.*)", line)
            if found and answers.get(found[2]):
                queue = answers[found[2]]
                en, hi = queue.pop(0) if len(queue) > 1 else queue[0]
                items.append({"id": found[1], "en": en, "hi": hi})
        return json.dumps({"items": items})

    return llm, calls


def fake01() -> tuple[Document, CarePlan]:
    doc = ingest_file(FIXTURES / "FAKE01_cardiac_diabetes.txt")
    plan, _ = hybrid(doc, None)
    blocks = {b.raw_text: b.clause_id for b in doc.blocks}
    plan.diet_activity = [
        DietActivity(
            clause_id=blocks[text],
            raw_quote=text,
            category=Category.OTHER,
            polarity=Polarity.AVOID,
            instruction=text,
        )
        for text in (DO_NOT_STOP, SWEETS)
    ]
    plan.medicines += stopped_in_text(doc)  # as the model adds them
    return doc, plan


TEXTS = [DO_NOT_STOP, SWEETS]
# The fixture's other free text: warning signs and one medicine condition.
OTHER = {
    "CHEST PAIN NOT RELIEVED BY TAB. SORBITRATE": (
        "Chest pain not relieved by TAB. SORBITRATE.",
        "TAB. SORBITRATE से सीने का दर्द ठीक नहीं होता।",
    ),
    "SOB": ("SOB.", "सांस फूलना (SOB)।"),
    "SWEATING WITH GHABRAHAT": ("Sweating with ghabrahat.", "पसीना और घबराहट।"),
    "GIDDINESS/RBS < 70 MG/DL": ("Giddiness/RBS < 70 mg/dL.", "चक्कर / RBS < 70 mg/dL।"),
    "SOS": ("SOS.", "ज़रूरत होने पर (SOS)।"),
}


def test_good_first_try_makes_one_call() -> None:
    llm, calls = fake({t: [GOOD[t]] for t in TEXTS})
    got = simplify_checked(TEXTS, llm)
    assert got.simple == GOOD
    assert got.flagged == []
    assert len(calls) == 1
    assert got.stats["first try"] == 2


def test_fixed_on_try_2() -> None:
    llm, calls = fake(
        {DO_NOT_STOP: [FLIPPED, GOOD[DO_NOT_STOP]], SWEETS: [GOOD[SWEETS]]}
    )
    got = simplify_checked(TEXTS, llm)
    assert got.simple[DO_NOT_STOP] == GOOD[DO_NOT_STOP]
    assert got.flagged == []
    assert got.stats["repaired"] == 1
    assert len(calls) == 2
    retry = calls[1]
    assert DO_NOT_STOP in retry and SWEETS not in retry  # sent alone
    assert "rejected" in retry  # with the reason


def test_never_fixed_keeps_source_and_flags() -> None:
    llm, calls = fake({DO_NOT_STOP: [FLIPPED], SWEETS: [GOOD[SWEETS]]})
    got = simplify_checked(TEXTS, llm)
    assert DO_NOT_STOP not in got.simple  # the source text is shown as written
    assert len(calls) == 1 + MAX_RETRIES
    assert MAX_RETRIES == 2
    assert len(got.flagged) == 1 and DO_NOT_STOP in got.flagged[0]
    assert got.stats["flagged"] == 1


def test_missing_item_is_retried_alone() -> None:
    llm, calls = fake({SWEETS: [GOOD[SWEETS]]})
    got = simplify_checked(TEXTS, llm)
    assert len(calls) == 1 + MAX_RETRIES
    assert got.stats["flagged"] == 1


def test_no_llm_keeps_everything_as_written_without_flagging() -> None:
    got = simplify_checked(TEXTS, None)
    assert got.simple == {}
    assert got.flagged == []
    assert got.notes and "no LLM" in got.notes[0]


@pytest.fixture
def sweets_is_hard(monkeypatch: pytest.MonkeyPatch) -> None:
    """The grade formula is tested below; here GOOD sweets reads at grade 12."""
    grades = {GOOD[SWEETS][0]: 12.0}
    monkeypatch.setattr(repair, "en_grade", lambda text: grades.get(text, 5.0))
    monkeypatch.setattr(repair, "SHORT_WORDS", 0)  # count it as a long line


def test_too_short_to_grade_gets_no_simpler_try(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Flesch-Kincaid is not meaningful on 6 words or fewer ("Persistent
    vomiting" = grade 20.6): no extra LLM call for such a line."""
    grades = {GOOD[SWEETS][0]: 12.0}
    monkeypatch.setattr(repair, "en_grade", lambda text: grades.get(text, 5.0))
    llm, calls = fake({DO_NOT_STOP: [GOOD[DO_NOT_STOP]], SWEETS: [GOOD[SWEETS]]})
    got = simplify_checked(TEXTS, llm)
    assert len(calls) == 1
    assert got.simple[SWEETS] == GOOD[SWEETS]
    assert got.stats["too short to grade"] == 1


def test_readability_marks_short_lines() -> None:
    doc, plan = fake01()
    llm, _ = fake({t: [GOOD[t]] for t in TEXTS} | {t: [p] for t, p in OTHER.items()})
    rows = {r["source"]: r for r in finish(doc, plan, [], llm).readability}
    assert rows[SWEETS]["too_short_to_grade"] is True  # "Avoid sweets and sugar."
    assert rows[DO_NOT_STOP]["too_short_to_grade"] is False


@pytest.mark.usefixtures("sweets_is_hard")
def test_too_hard_line_gets_one_simpler_try() -> None:
    simpler = ("Avoid sugar and sweets.", "चीनी और मिठाई न खाएं।")
    llm, calls = fake(
        {DO_NOT_STOP: [GOOD[DO_NOT_STOP]], SWEETS: [GOOD[SWEETS], simpler]}
    )
    got = simplify_checked(TEXTS, llm)
    assert got.simple[SWEETS] == simpler
    assert got.stats["made simpler"] == 1
    assert len(calls) == 2
    assert "Class 8" in calls[1]


@pytest.mark.usefixtures("sweets_is_hard")
def test_simpler_rewrite_that_breaks_a_check_is_rolled_back() -> None:
    eat = ("Eat sweets and sugar.", "मिठाई और चीनी खाएं।")
    llm, _ = fake({DO_NOT_STOP: [GOOD[DO_NOT_STOP]], SWEETS: [GOOD[SWEETS], eat]})
    got = simplify_checked(TEXTS, llm)
    assert got.simple[SWEETS] == GOOD[SWEETS]
    assert got.stats["rolled back"] == 1
    assert got.flagged == []  # hard to read is not unsafe


def test_finish_clean_plan_needs_no_review() -> None:
    doc, plan = fake01()
    llm, _ = fake({t: [GOOD[t]] for t in TEXTS} | {t: [p] for t, p in OTHER.items()})
    result = finish(doc, plan, [], llm)
    assert result.issues == []
    assert result.needs_human_review is False


def test_finish_flags_what_could_not_be_repaired() -> None:
    doc, plan = fake01()
    llm, _ = fake(
        {DO_NOT_STOP: [FLIPPED], SWEETS: [GOOD[SWEETS]]}
        | {t: [p] for t, p in OTHER.items()}
    )
    result = finish(doc, plan, [], llm)
    assert result.needs_human_review is True
    assert any(DO_NOT_STOP in r for r in result.review)
    assert result.issues == []  # the bad rewrite was never used


def test_finish_keeps_the_plan_review() -> None:
    doc, plan = fake01()
    llm, _ = fake({t: [GOOD[t]] for t in TEXTS} | {t: [p] for t, p in OTHER.items()})
    result = finish(doc, plan, ["CL1: table may be shifted, check the row"], llm)
    assert result.needs_human_review is True


@needs_samples
def test_layout_uncertain_rows_go_to_a_human_and_are_never_sent() -> None:
    doc = ingest_file(SAMPLES / "PA01.pdf")
    plan, review = hybrid(doc, None)
    llm, calls = fake({})
    result = finish(doc, plan, review, llm)
    assert result.needs_human_review is True
    assert any("may be shifted" in r for r in result.review)
    for name in ("LANZOL", "ZERODOL", "TAMSULOSIN", "DROTIN"):
        assert all(name not in c for c in calls)


def test_free_texts_of_fake01_are_the_two_lines() -> None:
    _, plan = fake01()
    assert free_texts(plan) == TEXTS + list(OTHER)


@pytest.mark.parametrize(
    ("text", "most"),
    [("Avoid sweets and sugar.", 8.0), ("Do not walk far. Rest at home.", 8.0)],
)
def test_easy_english_is_class_8_or_below(text: str, most: float) -> None:
    assert en_grade(text) <= most


def test_hard_english_is_above_class_8() -> None:
    hard = (
        "Avoid consuming confectionery sweets and supplementary sugar, particularly "
        "concentrated preparations, consistently and systematically every single day."
    )
    assert en_grade(hard) > 8.0


def test_drug_names_do_not_count() -> None:
    assert en_grade(GOOD[DO_NOT_STOP][0]) <= 8.0


def test_hindi_proxy_is_words_per_sentence() -> None:
    assert hi_words_per_sentence("मिठाई और चीनी न खाएं। आराम करें।") == 3.5
