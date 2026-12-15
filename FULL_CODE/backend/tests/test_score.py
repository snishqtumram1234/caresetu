import copy
from typing import Any

from caresetu.core.schema import CarePlan
from caresetu.score import score_doc, summarize

KEY: dict[str, Any] = {
    "discharge_medicines": [
        {
            "name_as_written": "TAB. CLOPIDOGREL",
            "dose_quantity": "75 MG",
            "frequency_as_written": "OD",
            "duration_days": 30,
            "action": "START",
            "taper_phases": [],
        },
        {
            "name_as_written": "TAB. METFORMIN",
            "dose_quantity": "1 tablet",
            "frequency_as_written": "BD",
            "duration_days": 5,
            "action": "CONTINUE",
            "taper_phases": [],
        },
        {
            "name_as_written": "TAB. GLIMEPIRIDE 1MG",
            "dose_quantity": None,
            "frequency_as_written": None,
            "duration_days": None,
            "action": "STOP",
            "taper_phases": [],
        },
        {
            "name_as_written": "TAB. PREDNISOLONE",
            "dose_quantity": None,
            "frequency_as_written": "OD",
            "duration_days": None,
            "action": "START",
            "taper_phases": [
                {"dose": "20 MG", "days": 3},
                {"dose": "10 MG", "days": 3},
            ],
        },
    ],
    "in_hospital_only_medicines": ["INJ. HEPARIN"],
    "warning_signs": ["CHEST PAIN NOT RELIEVED", "RBS < 70 MG/DL"],
    "diet_activity": [{"instruction": "LOW SALT DIET", "polarity": "DO"}],
    "follow_ups": [{"when": "AFTER 7 DAYS", "where_or_test": "CARDIOLOGY OPD"}],
}


def med(name: str, action: str, **fields: Any) -> dict[str, Any]:
    return {
        "clause_id": "CL001",
        "raw_quote": name,
        "drug_name_source": name,
        "med_action": action,
        "patient_subject": "PATIENT",
        **fields,
    }


PERFECT: dict[str, Any] = {
    "medicines": [
        med(
            "TAB. CLOPIDOGREL",
            "START",
            dose_quantity="75MG",
            frequency_code="OD",
            duration_days=30,
        ),
        # CONTINUE and START both mean "take it"; dose spelt differently
        med(
            "TAB. METFORMIN",
            "START",
            dose_quantity="1 TAB",
            frequency_code="BD",
            duration_days=5,
        ),
        med("TAB. GLIMEPIRIDE 1MG", "STOP"),
        # taper: only presence and action are checked
        med("TAB. PREDNISOLONE", "START", dose_quantity="20 MG", frequency_code="OD"),
        med("INJ. HEPARIN", "IN_HOSPITAL_ONLY"),
    ],
    "warning_signs": [
        {
            "clause_id": "CL002",
            "raw_quote": "CHEST PAIN NOT RELIEVED BY TAB. SORBITRATE",
            "trigger_condition": "chest pain",
        },
        {
            "clause_id": "CL003",
            "raw_quote": "RBS < 70 MG/DL",
            "trigger_condition": "low sugar",
        },
    ],
    "diet_activity": [
        {
            "clause_id": "CL004",
            "raw_quote": "LOW SALT DIET",
            "category": "DIET",
            "polarity": "DO",
            "instruction": "Eat less salt",
        }
    ],
    "follow_ups": [
        {"clause_id": "CL005", "raw_quote": "REVIEW AFTER 7 DAYS IN CARDIOLOGY OPD"}
    ],
}


def plan_with(change: Any) -> CarePlan:
    data = copy.deepcopy(PERFECT)
    change(data)
    return CarePlan.model_validate(data)


def errors_of(plan: CarePlan | None) -> dict[str, int]:
    return dict(score_doc("X", KEY, plan).errors)


def test_perfect_plan_has_no_errors() -> None:
    result = score_doc("X", KEY, CarePlan.model_validate(PERFECT))
    assert dict(result.errors) == {}
    assert (result.key_medicines, result.correct_medicines) == (4, 4)


def test_dropped_medicine() -> None:
    assert errors_of(plan_with(lambda d: d["medicines"].pop(0))) == {
        "missing_medicine": 1
    }


def test_in_hospital_label_on_a_home_medicine_counts_as_missing() -> None:
    def change(d: dict[str, Any]) -> None:
        d["medicines"][0]["med_action"] = "IN_HOSPITAL_ONLY"

    assert errors_of(plan_with(change)) == {"missing_medicine": 1}


def test_wrong_dose() -> None:
    def change(d: dict[str, Any]) -> None:
        d["medicines"][0]["dose_quantity"] = "150MG"

    assert errors_of(plan_with(change)) == {"wrong_dose": 1}


def test_wrong_frequency() -> None:
    def change(d: dict[str, Any]) -> None:
        d["medicines"][1]["frequency_code"] = "OD"

    assert errors_of(plan_with(change)) == {"wrong_frequency": 1}


def test_wrong_duration() -> None:
    def change(d: dict[str, Any]) -> None:
        d["medicines"][1]["duration_days"] = 7

    assert errors_of(plan_with(change)) == {"wrong_duration": 1}


def test_stopped_medicine_shown_as_take_is_wrong_action() -> None:
    def change(d: dict[str, Any]) -> None:
        d["medicines"][2]["med_action"] = "START"

    assert errors_of(plan_with(change)) == {"wrong_action": 1}


def test_invented_medicine() -> None:
    def change(d: dict[str, Any]) -> None:
        d["medicines"].append(med("TAB. ASPIRIN", "START"))

    assert errors_of(plan_with(change)) == {"invented_medicine": 1}


def test_in_hospital_medicine_sent_home_is_invented() -> None:
    def change(d: dict[str, Any]) -> None:
        d["medicines"][4]["med_action"] = "START"

    assert errors_of(plan_with(change)) == {"invented_medicine": 1}


def test_missing_warning_advice_and_follow_up() -> None:
    def change(d: dict[str, Any]) -> None:
        d["warning_signs"].pop()
        d["diet_activity"].clear()
        d["follow_ups"].clear()

    assert errors_of(plan_with(change)) == {
        "missing_warning": 1,
        "missing_advice": 1,
        "missing_follow_up": 1,
    }


def test_failed_document_misses_everything() -> None:
    assert errors_of(None) == {
        "missing_medicine": 4,
        "missing_warning": 2,
        "missing_advice": 1,
        "missing_follow_up": 1,
    }


def test_summary_headline_is_share_of_fully_correct_medicines() -> None:
    perfect = score_doc("A", KEY, CarePlan.model_validate(PERFECT))
    failed = score_doc("B", KEY, None)
    text = summarize([perfect, failed])
    assert "4/8 key medicines fully correct (50.0%)" in text
    assert "missing_medicine: 4" in text


# --- silent failures (Chunk 20) -------------------------------------------------


def test_a_missing_medicine_nobody_is_told_about_is_silent() -> None:
    plan = plan_with(lambda d: d["medicines"].pop(0))  # TAB. CLOPIDOGREL
    assert score_doc("X", KEY, plan, review=[]).silent == 1
    generic = ["not read (no LLM): STOP/HOLD medicines in text"]
    assert score_doc("X", KEY, plan, review=generic).silent == 1


def test_a_missing_medicine_named_for_the_doctor_is_not_silent() -> None:
    plan = plan_with(lambda d: d["medicines"].pop(0))
    named = ["CL009 CLOPIDOGREL: a sentence says STOP, but the plan does not have it"]
    assert score_doc("X", KEY, plan, review=named).silent == 0
    no_table = ["no medicine table found: the medicines were not read"]
    assert score_doc("X", KEY, plan, review=no_table).silent == 0


def test_summary_counts_silent_failures() -> None:
    plan = plan_with(lambda d: d["medicines"].pop(0))
    assert "silent (missing, not named for the doctor): 1" in summarize(
        [score_doc("X", KEY, plan, review=[])]
    )


def test_written_frequency_words_map_to_codes() -> None:
    from caresetu.score import FREQUENCY_CODES

    assert FREQUENCY_CODES["ONCE DAILY"] == "OD"
    assert FREQUENCY_CODES["TWICE DAILY"] == "BD"
