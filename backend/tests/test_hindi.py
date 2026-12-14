"""Chunk 7: Hindi lines are built by code from the phrase bank, with the same facts."""

import re
from pathlib import Path

import pytest

from caresetu.cli import load_inputs, split_ids
from caresetu.core import english, hindi_phrases
from caresetu.core.english import medicine_lines
from caresetu.core.hindi import follow_up_line_hi, hindi_plan, medicine_lines_hi, tts
from caresetu.core.hindi_phrases import NOT_SPECIFIED_HI
from caresetu.core.hybrid import hybrid
from caresetu.core.rules import TIMING
from caresetu.core.schema import (
    CarePlan,
    FollowUp,
    Frequency,
    MedAction,
    Medicine,
    Subject,
    TaperPhase,
)

SYNTHETIC = Path(__file__).resolve().parents[2] / "synthetic"


def med(**fields: object) -> Medicine:
    base: dict[str, object] = {
        "clause_id": "CL001",
        "raw_quote": "TAB. X",
        "drug_name_source": "TAB. PANTOCID 40 MG",
        "dose_quantity": "1 TAB",
        "dose_form": "tablet",
        "frequency_code": "OD",
        "frequency_text": "OD",
        "timing": None,
        "duration_days": 5,
        "duration_text": "5",
        "med_action": "START",
        "patient_subject": "PATIENT",
    }
    base.update(fields)
    return Medicine.model_validate(base)


def hi(m: Medicine) -> dict[str, str]:
    review: list[str] = []
    return medicine_lines_hi(m, {}, review)


def numbers(text: str) -> list[str]:
    return sorted(re.findall(r"[0-9]+(?:\.[0-9]+)?", text))


def test_every_english_key_has_hindi() -> None:
    assert set(hindi_phrases.FREQUENCY) == set(english.FREQUENCY)
    assert set(hindi_phrases.ACTION) == set(english.ACTION)
    assert set(hindi_phrases.VERB) == set(english.VERB)
    assert set(hindi_phrases.SUBJECT) == set(english.SUBJECT)
    assert set(hindi_phrases.SLOT) == english.SLOTS


@pytest.mark.parametrize("when", ["BEFORE", "AFTER"])
@pytest.mark.parametrize(
    "meal", ["BREAKFAST", "LUNCH", "DINNER", "MEAL", "MEALS", "FOOD"]
)
def test_every_timing_the_rules_can_find_has_hindi(when: str, meal: str) -> None:
    assert TIMING.fullmatch(f"{when} {meal}")
    assert f"{when} {meal}" in hindi_phrases.TIMING


def test_every_hindi_phrase_is_devanagari_without_hindi_digits() -> None:
    texts = [
        *hindi_phrases.FREQUENCY.values(),
        *hindi_phrases.ACTION.values(),
        *hindi_phrases.VERB.values(),
        *hindi_phrases.TIMING.values(),
        *hindi_phrases.SLOT.values(),
        NOT_SPECIFIED_HI,
    ]
    for text in texts:
        assert re.search("[ऀ-ॿ]", text), text
        assert not re.search("[०-९]", text), text


@pytest.mark.parametrize(
    ("code", "words"),
    [
        (Frequency.OD, "दिन में एक बार"),
        (Frequency.BD, "दिन में दो बार"),
        (Frequency.TDS, "दिन में तीन बार"),
        (Frequency.QID, "दिन में चार बार"),
        (Frequency.HS, "रात को सोने से पहले"),
        (Frequency.SOS, "ज़रूरत होने पर ही"),
    ],
)
def test_every_frequency_code(code: Frequency, words: str) -> None:
    assert hi(med(frequency_code=code))["when"] == words


def test_stop_uses_the_spec_wording() -> None:
    assert hi(med(med_action=MedAction.STOP))["action"] == "यह दवाई बंद कर दें"


@pytest.mark.parametrize(
    ("form", "verb"),
    [
        ("tablet", "खाएं"),
        ("capsule", "खाएं"),
        ("syrup", "पिएं"),
        ("drops", "डालें"),
        ("inhaler", "लें"),
        ("cream", "लगाएं"),
        ("injection", "लगाएं"),
    ],
)
def test_verb_follows_dose_form(form: str, verb: str) -> None:
    assert hi(med(dose_form=form, dose_quantity="2 PUFFS"))["how_much"] == (
        f"2 (दो) पफ {verb}"
    )


def test_drug_name_and_dose_are_copied_as_written() -> None:
    lines = hi(med(dose_form=None, dose_quantity="14 UNITS - 0 - 10 UNITS"))
    assert lines["what"] == "TAB. PANTOCID 40 MG"
    assert lines["how_much"] == "14 यूनिट - 0 - 10 (दस) यूनिट"


def test_full_line() -> None:
    lines = hi(
        med(frequency_code="BD", timing="AFTER FOOD, Morning, Night", duration_days=30)
    )
    assert lines == {
        "action": "यह दवाई शुरू करें",
        "what": "TAB. PANTOCID 40 MG",
        "how_much": "1 (एक) गोली खाएं",
        "when": "दिन में दो बार, खाना खाने के बाद (सुबह, रात)",
        "how_long": "30 दिन तक",
        "note": "",
    }


def test_unstated_fields() -> None:
    lines = hi(
        med(
            dose_quantity=None,
            frequency_code=None,
            frequency_text=None,
            duration_days=None,
            duration_text=None,
        )
    )
    assert lines["how_much"] == lines["when"] == lines["how_long"] == NOT_SPECIFIED_HI


def test_days_written_as_zero() -> None:
    assert hi(med(duration_days=None, duration_text="0"))["how_long"] == (
        "डिस्चार्ज पर्चे में साफ़ नहीं है (0 लिखा है)"
    )


def test_unknown_words_are_copied_and_sent_for_review() -> None:
    review: list[str] = []
    lines = medicine_lines_hi(
        med(
            timing="DILUTED IN WATER, Morning",
            frequency_code=None,
            frequency_text="Q72H",
            duration_days=None,
            duration_text="TILL NEXT REVIEW",
            conditional_note="IF PAIN",
        ),
        {},
        review,
    )
    assert lines["when"] == "Q72H, DILUTED IN WATER (सुबह)"
    assert lines["how_long"] == "TILL NEXT REVIEW"
    assert lines["note"] == "IF PAIN"
    assert len(review) == 4
    assert all("not in Hindi" in r for r in review)


def test_note_uses_the_simplified_hindi_when_given() -> None:
    review: list[str] = []
    lines = medicine_lines_hi(
        med(
            conditional_note="IF FEVER > 100 F",
            taper_phases=[
                TaperPhase(days="1-3", dose="30 MG", frequency_code=Frequency.OD)
            ],
        ),
        {"IF FEVER > 100 F": "बुखार 100 F से ऊपर हो तो"},
        review,
    )
    assert lines["note"] == "बुखार 100 F से ऊपर हो तो; दिन 1-3: 30 मिलीग्राम, दिन में एक बार"
    assert review == []


@pytest.mark.parametrize(
    ("subject", "prefix"),
    [(Subject.BABY, "बच्चे के लिए: "), (Subject.MOTHER, "माँ के लिए: ")],
)
def test_baby_and_mother(subject: Subject, prefix: str) -> None:
    assert hi(med(patient_subject=subject))["what"] == prefix + "TAB. PANTOCID 40 MG"


@pytest.mark.parametrize(
    ("when_text", "words"),
    [
        ("AFTER 7 DAYS", "7 दिन बाद"),
        ("AFTER 1 DAY", "1 दिन बाद"),
        ("AFTER 2 WEEKS", "2 हफ़्ते बाद"),
        ("AFTER 1 MONTH", "1 महीने बाद"),
    ],
)
def test_follow_up_after_n(when_text: str, words: str) -> None:
    review: list[str] = []
    fu = FollowUp(
        clause_id="C", raw_quote="R", when_text=when_text, calendar_date="1/2/27"
    )
    assert follow_up_line_hi(fu, review) == f"अगली जाँच: {words} (1/2/27)"
    assert review == []


def test_follow_up_other_text_is_copied_for_review() -> None:
    review: list[str] = []
    fu = FollowUp(clause_id="C", raw_quote="R", when_text="ON MONDAY")
    assert follow_up_line_hi(fu, review) == "अगली जाँच: ON MONDAY"
    assert len(review) == 1
    assert follow_up_line_hi(FollowUp(clause_id="C", raw_quote="R"), review) == (
        f"अगली जाँच: {NOT_SPECIFIED_HI}"
    )


def test_follow_up_line_hi_has_the_english_order() -> None:
    fu = FollowUp(
        clause_id="C",
        raw_quote="R",
        when_text="AFTER 7 DAYS",
        calendar_date="12/01/27",
        department_or_test="MEDICINE OPD",
    )
    assert follow_up_line_hi(fu, []) == "अगली जाँच: MEDICINE OPD – 7 दिन बाद (12/01/27)"
    no_time = FollowUp(clause_id="C", raw_quote="R", department_or_test="X-RAY")
    assert follow_up_line_hi(no_time, []) == f"अगली जाँच: X-RAY – {NOT_SPECIFIED_HI}"


def test_tts_speaks_units_and_keeps_numbers() -> None:
    assert tts("2 TAB, 40 MG, 8 UNITS, 2 PUFFS, 5 ML") == (
        "2 गोली, 40 मिलीग्राम, 8 यूनिट, 2 पफ, 5 मिलीलीटर"
    )
    assert tts("TAB. DOLO 650") == "गोली. DOLO 650"


def test_plan_skips_in_hospital_only_and_gives_display_and_tts() -> None:
    plan = CarePlan(
        medicines=[med(med_action="IN_HOSPITAL_ONLY"), med()],
        warning_signs=[],
        diet_activity=[],
        follow_ups=[],
    )
    medicines, _, _ = hindi_plan(plan, {})
    assert len(medicines) == 1
    line = medicines[0]
    assert line["display"]["how_much"] == "1 (एक) गोली खाएं"
    assert line["tts"]["how_much"] == "1 गोली खाएं"


def test_numbers_match_english_on_every_dev_plan() -> None:
    dev = split_ids("dev")
    checked = 0
    for path in sorted(SYNTHETIC.glob("batch_*.json")):
        for doc_id, doc in load_inputs(path):
            if doc_id not in dev:
                continue
            plan, _ = hybrid(doc, None)
            for m in plan.medicines:
                review: list[str] = []
                en = " ".join(medicine_lines(m).values())
                hi_text = " ".join(medicine_lines_hi(m, {}, review).values())
                assert numbers(en) == numbers(hi_text), (doc_id, en, hi_text)
                checked += 1
    assert checked > 100


def test_frequency_cell_that_only_repeats_the_timing_is_not_repeated() -> None:
    review: list[str] = []
    lines = medicine_lines_hi(
        med(
            frequency_code=None,
            frequency_text="BEFORE BREAKFAST",
            timing="BEFORE BREAKFAST, Morning",
        ),
        {},
        review,
    )
    assert lines["when"] == "नाश्ते से पहले (सुबह)"
    assert review == []


@pytest.mark.parametrize(
    ("dose", "words"),
    [
        ("1 TAB", "1 (एक) गोली"),
        ("2 TAB", "2 (दो) गोली"),
        ("1/2 TAB", "1/2 गोली"),
        ("2 PUFFS", "2 (दो) पफ"),
        ("8 UNITS", "8 (आठ) यूनिट"),
        ("5 ML", "5 (पाँच) मिलीलीटर"),
        ("16 UNITS", "16 यूनिट"),
        ("2 SPRAYS EACH NOSTRIL", "2 (दो) स्प्रे EACH NOSTRIL"),
    ],
)
def test_dose_in_hindi_words(dose: str, words: str) -> None:
    assert hi(med(dose_form=None, dose_quantity=dose))["how_much"] == words


def test_mg_only_tablet_dose_is_never_turned_into_a_count_hi() -> None:
    assert hi(med(dose_quantity="40 MG"))["how_much"] == (
        "40 मिलीग्राम खाएं (कितनी गोली, यह नहीं लिखा)"
    )
    caps = hi(med(dose_form="capsule", dose_quantity="100 MG"))["how_much"]
    assert caps.endswith("(कितने कैप्सूल, यह नहीं लिखा)")


def test_number_words_are_not_spoken_twice() -> None:
    assert tts("1 (एक) गोली खाएं") == "1 गोली खाएं"


def test_every_number_word_is_one_to_ten() -> None:
    assert sorted(hindi_phrases.NUMBER_WORD) == sorted(str(n) for n in range(1, 11))


def test_taper_words_in_hindi() -> None:
    dose = "30 MG X 3 DAYS, THEN 20 MG X 3 DAYS"
    assert hi(med(dose_form=None, dose_quantity=dose))["how_much"] == (
        "30 मिलीग्राम 3 दिन तक, फिर 20 मिलीग्राम 3 दिन तक"
    )


def test_a_phrase_bank_miss_names_its_line() -> None:
    """The note carries the clause id, so the review page flags that line
    instead of listing it as checked."""
    from caresetu.core.hindi import follow_up_line_hi
    from caresetu.core.schema import FollowUp

    f = FollowUp(
        clause_id="CL161",
        raw_quote="DR. P. NAIR - NEXT TUESDAY - REVIEW BP",
        when_text="NEXT TUESDAY",
        calendar_date=None,
        department_or_test="REVIEW BP",
    )
    review: list[str] = []
    follow_up_line_hi(f, review)
    assert review and review[0].startswith("CL161: not in Hindi phrase bank")
