"""Care plan schema. All values here are FAKE."""

import json
from typing import Any

import pytest
from pydantic import ValidationError

from caresetu.core.schema import CarePlan


def plan() -> dict[str, Any]:
    return {
        "medicines": [
            {
                "clause_id": "CL001",
                "raw_quote": "TAB. FAKEMED 75/20 MG | 1 TAB | OD",
                "drug_name_source": "TAB. FAKEMED 75/20 MG",
                "ingredients": [{"generic": "aspirin", "strength": "75 mg"}],
                "dose_quantity": "1 TAB",
                "dose_form": "tablet",
                "route": "oral",
                "frequency_code": "OD",
                "frequency_text": "ONCE A DAY",
                "timing": "AFTER FOOD",
                "duration_days": 30,
                "duration_text": "30",
                "med_action": "CONTINUE",
                "taper_phases": [
                    {"days": "1-5", "dose": "1 tablet", "frequency_code": "OD"}
                ],
                "conditional_note": None,
                "patient_subject": "PATIENT",
            }
        ],
        "warning_signs": [
            {
                "clause_id": "CL002",
                "raw_quote": "IF RBS > 200",
                "trigger_condition": "RBS > 200",
                "action": None,
            }
        ],
        "diet_activity": [
            {
                "clause_id": "CL003",
                "raw_quote": "AVOID SALTY FOOD",
                "category": "DIET",
                "polarity": "AVOID",
                "instruction": "Avoid salty food",
                "numeric_limit": None,
            }
        ],
        "follow_ups": [
            {
                "clause_id": "CL004",
                "raw_quote": "ON 15/1/24 IN OPD",
                "when_text": "ON 15/1/24",
                "calendar_date": "15/1/24",
                "department_or_test": "OPD",
            }
        ],
    }


def parse(data: dict[str, Any]) -> CarePlan:
    # LLM output arrives as JSON text, so validate it that way.
    return CarePlan.model_validate_json(json.dumps(data))


def test_valid_plan_round_trips() -> None:
    assert parse(plan()).model_dump(mode="json") == plan()


@pytest.mark.parametrize(
    "item, required",
    [
        (
            "medicines",
            [
                "clause_id",
                "raw_quote",
                "drug_name_source",
                "med_action",
                "patient_subject",
            ],
        ),
        ("warning_signs", ["clause_id", "raw_quote", "trigger_condition"]),
        (
            "diet_activity",
            ["clause_id", "raw_quote", "category", "polarity", "instruction"],
        ),
        ("follow_ups", ["clause_id", "raw_quote"]),
    ],
)
def test_unstated_fields_become_null(item: str, required: list[str]) -> None:
    data = plan()
    data[item][0] = {key: data[item][0][key] for key in required}

    parsed = parse(data).model_dump(mode="json")[item][0]

    for key, value in parsed.items():
        if key not in required:
            assert value in (None, []), key


@pytest.mark.parametrize(
    "item, field, bad",
    [
        ("medicines", "med_action", "PAUSE"),
        ("medicines", "med_action", None),
        ("medicines", "frequency_code", "ONCE A DAY"),
        ("medicines", "patient_subject", "FATHER"),
        ("medicines", "dose_quantity", 1),
        ("medicines", "duration_days", "30"),
        ("medicines", "duration_days", True),
        ("medicines", "duration_days", -1),
        ("medicines", "ingredients", "aspirin"),
        ("diet_activity", "category", "WOUND"),
        ("diet_activity", "polarity", "MAYBE"),
        ("follow_ups", "calendar_date", 20240115),
    ],
)
def test_bad_value_rejected(item: str, field: str, bad: object) -> None:
    data = plan()
    data[item][0][field] = bad

    with pytest.raises(ValidationError) as error:
        parse(data)

    assert field in str(error.value)


@pytest.mark.parametrize(
    "item", ["medicines", "warning_signs", "diet_activity", "follow_ups"]
)
def test_unknown_field_rejected(item: str) -> None:
    data = plan()
    data[item][0]["frequency"] = "OD"

    with pytest.raises(ValidationError, match="Extra inputs"):
        parse(data)


@pytest.mark.parametrize(
    "name", ["medicines", "warning_signs", "diet_activity", "follow_ups"]
)
def test_missing_list_rejected(name: str) -> None:
    data = plan()
    del data[name]

    with pytest.raises(ValidationError, match=name):
        parse(data)


def test_zero_duration_is_kept() -> None:
    data = plan()
    data["medicines"][0]["duration_days"] = 0

    assert parse(data).medicines[0].duration_days == 0
