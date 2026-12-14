"""Chunk 6: English lines are built by code from the care plan, never by an LLM."""

import pytest

from caresetu.core.english import (
    NOT_SPECIFIED,
    english_plan,
    follow_up_line,
    medicine_lines,
)
from caresetu.core.schema import (
    CarePlan,
    FollowUp,
    Frequency,
    MedAction,
    Medicine,
    Subject,
    TaperPhase,
)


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


@pytest.mark.parametrize(
    ("code", "words"),
    [
        (Frequency.OD, "once daily"),
        (Frequency.BD, "twice daily"),
        (Frequency.TDS, "three times daily"),
        (Frequency.QID, "four times daily"),
        (Frequency.HS, "at bedtime"),
        (Frequency.SOS, "only when needed"),
    ],
)
def test_every_frequency_code_has_words(code: Frequency, words: str) -> None:
    assert medicine_lines(med(frequency_code=code))["when"] == words


@pytest.mark.parametrize(
    ("action", "words"),
    [
        (MedAction.START, "Start taking"),
        (MedAction.CONTINUE, "Keep taking"),
        (MedAction.STOP, "Stop taking this medicine"),
        (MedAction.HOLD, "Do not take this medicine for now"),
        (MedAction.PRN_SOS, "Take only when needed"),
    ],
)
def test_every_action_has_words(action: MedAction, words: str) -> None:
    assert medicine_lines(med(med_action=action))["action"] == words


def test_in_hospital_only_gets_no_line() -> None:
    plan = CarePlan(
        medicines=[med(med_action="IN_HOSPITAL_ONLY"), med()],
        warning_signs=[],
        diet_activity=[],
        follow_ups=[],
    )
    assert len(english_plan(plan)["medicines"]) == 1


def test_line_has_what_how_much_when_how_long() -> None:
    lines = medicine_lines(
        med(frequency_code="BD", timing="AFTER FOOD, Morning, Night", duration_days=30)
    )
    assert lines == {
        "action": "Start taking",
        "what": "TAB. PANTOCID 40 MG",
        "how_much": "Take 1 tablet",
        "when": "twice daily, after food (morning, night)",
        "how_long": "for 30 days",
        "note": "",
    }


@pytest.mark.parametrize(
    ("form", "verb"),
    [
        ("tablet", "Take"),
        ("capsule", "Take"),
        ("syrup", "Drink"),
        ("drops", "Put"),
        ("inhaler", "Inhale"),
        ("cream", "Apply"),
        ("injection", "Inject"),
    ],
)
def test_verb_follows_dose_form(form: str, verb: str) -> None:
    lines = medicine_lines(med(dose_form=form, dose_quantity="2 PUFFS"))
    assert lines["how_much"] == f"{verb} 2 puffs"


def test_unknown_form_gets_no_verb_and_no_unit_is_added() -> None:
    assert medicine_lines(med(dose_form=None, dose_quantity="2"))["how_much"] == "2"
    assert medicine_lines(med(dose_form="inhaler", dose_quantity="2"))["how_much"] == (
        "Inhale 2"
    )


@pytest.mark.parametrize(
    ("dose", "words"),
    [
        ("1 TAB", "1 tablet"),
        ("2 TAB", "2 tablets"),
        ("1/2 TAB", "1/2 tablet"),
        ("1 CAP", "1 capsule"),
        ("2 PUFFS", "2 puffs"),
        ("8 UNITS", "8 units"),
        ("14 UNITS - 0 - 10 UNITS", "14 units - 0 - 10 units"),
        ("5 ML", "5 ml"),
        ("2 SPRAYS EACH NOSTRIL", "2 sprays EACH NOSTRIL"),
    ],
)
def test_dose_units_in_words_numbers_unchanged(dose: str, words: str) -> None:
    assert medicine_lines(med(dose_form=None, dose_quantity=dose))["how_much"] == words


def test_mg_only_tablet_dose_is_never_turned_into_a_count() -> None:
    lines = medicine_lines(med(dose_quantity="40 MG"))
    assert lines["how_much"] == ("Take 40 mg (number of tablets not written)")
    taper = "30 MG X 3 DAYS, THEN 20 MG X 3 DAYS"
    assert medicine_lines(med(dose_quantity=taper))["how_much"] == (
        "Take 30 mg for 3 days, then 20 mg for 3 days (number of tablets not written)"
    )
    caps = medicine_lines(med(dose_form="capsule", dose_quantity="100 MG"))
    assert caps["how_much"].endswith("(number of capsules not written)")


def test_mg_in_a_syrup_gets_no_tablet_note() -> None:
    lines = medicine_lines(med(dose_form="syrup", dose_quantity="250 MG"))
    assert lines["how_much"] == "Drink 250 mg"


def test_unstated_fields_say_not_specified() -> None:
    lines = medicine_lines(
        med(
            dose_quantity=None,
            frequency_code=None,
            frequency_text=None,
            timing=None,
            duration_days=None,
            duration_text=None,
        )
    )
    assert lines["how_much"] == NOT_SPECIFIED
    assert lines["when"] == NOT_SPECIFIED
    assert lines["how_long"] == NOT_SPECIFIED
    assert NOT_SPECIFIED == "Not specified in discharge summary"


def test_unknown_frequency_text_is_copied_not_guessed() -> None:
    lines = medicine_lines(med(frequency_code=None, frequency_text="Q72H"))
    assert lines["when"] == "Q72H"


def test_days_written_as_zero_is_not_hidden_or_guessed() -> None:
    lines = medicine_lines(med(duration_days=None, duration_text="0"))
    assert lines["how_long"] == "Not clear in discharge summary (written as 0)"


def test_duration_text_without_days_is_copied() -> None:
    lines = medicine_lines(med(duration_days=None, duration_text="TILL NEXT REVIEW"))
    assert lines["how_long"] == "TILL NEXT REVIEW"


def test_condition_and_taper_go_in_the_note() -> None:
    lines = medicine_lines(
        med(
            med_action="PRN_SOS",
            frequency_code="SOS",
            conditional_note="IF FEVER > 100 F",
            taper_phases=[
                TaperPhase(days="1-3", dose="30 MG", frequency_code=Frequency.OD),
                TaperPhase(days="4-6", dose="20 MG"),
            ],
        )
    )
    assert lines["note"] == (
        "IF FEVER > 100 F; Days 1-3: 30 mg, once daily; Days 4-6: 20 mg"
    )


@pytest.mark.parametrize(
    ("subject", "prefix"),
    [(Subject.BABY, "For baby: "), (Subject.MOTHER, "For mother: ")],
)
def test_baby_and_mother_are_named(subject: Subject, prefix: str) -> None:
    assert medicine_lines(med(patient_subject=subject))["what"] == (
        prefix + "TAB. PANTOCID 40 MG"
    )


def test_follow_up_line() -> None:
    fu = FollowUp(
        clause_id="CL025",
        raw_quote="REVIEW AFTER 7 DAYS",
        when_text="AFTER 7 DAYS",
        calendar_date="12/01/27",
        department_or_test="MEDICINE OPD",
    )
    assert follow_up_line(fu) == "Next check-up: MEDICINE OPD – AFTER 7 DAYS (12/01/27)"


def test_follow_up_with_nothing_stated() -> None:
    fu = FollowUp(clause_id="CL025", raw_quote="REVIEW")
    assert follow_up_line(fu) == f"Next check-up: {NOT_SPECIFIED}"


def test_follow_up_with_only_a_date() -> None:
    fu = FollowUp(clause_id="CL025", raw_quote="R", calendar_date="12/01/27")
    assert follow_up_line(fu) == "Next check-up: 12/01/27"


@pytest.mark.parametrize(
    "when, date, what, line",
    [
        # the reviewer's sample: a test is not "see the doctor", and the
        # order is always what/where first, then when
        (None, "11-Dec-2026", "Blood tests (creatinine, electrolytes)",
         "Next check-up: Blood tests (creatinine, electrolytes) – 11-Dec-2026"),
        (None, "19-Jan-2027", "Repeat chest X-ray",
         "Next check-up: Repeat chest X-ray – 19-Jan-2027"),
        ("AFTER 14 DAYS", None, "ASTHMA CLINIC",
         "Next check-up: ASTHMA CLINIC – AFTER 14 DAYS"),
        # a missing time is said, not left out
        (None, None, "CARDIOLOGY OPD",
         f"Next check-up: CARDIOLOGY OPD – {NOT_SPECIFIED}"),
    ],
)  # fmt: skip
def test_follow_up_line_has_one_order(
    when: str | None, date: str | None, what: str, line: str
) -> None:
    fu = FollowUp(
        clause_id="C",
        raw_quote="R",
        when_text=when,
        calendar_date=date,
        department_or_test=what,
    )
    assert follow_up_line(fu) == line


def test_frequency_cell_that_only_repeats_the_timing_is_not_repeated() -> None:
    lines = medicine_lines(
        med(
            frequency_code=None,
            frequency_text="BEFORE BREAKFAST",
            timing="BEFORE BREAKFAST, Morning",
        )
    )
    assert lines["when"] == "before breakfast (morning)"


def test_taper_words_are_plain() -> None:
    lines = medicine_lines(
        med(dose_form=None, dose_quantity="40 MG X 1 DAY, THEN 20 MG X 2 DAYS")
    )
    assert lines["how_much"] == "40 mg for 1 day, then 20 mg for 2 days"
