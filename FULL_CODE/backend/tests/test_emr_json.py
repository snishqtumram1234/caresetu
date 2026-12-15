"""Chunk 30: an EMR export in JSON is written out as a text summary and read
by the same code."""

import json
from pathlib import Path
from typing import Any

import pytest

from caresetu.cli import load_inputs
from caresetu.core.emr_json import json_to_text
from caresetu.core.ingest import NOT_READ, UNKNOWN_HEADING, ingest_file, ingest_text
from caresetu.core.rules import follow_ups, table_medicines, warning_signs
from caresetu.core.schema import Frequency, MedAction, Subject

SET = Path(__file__).resolve().parents[2] / "testdata" / "synthetic" / "summaries"

STRINGS: dict[str, Any] = {
    "document_type": "discharge_summary",
    "facility": "Deccan Heart & General Hospital, Hyderabad",
    "patient": {"name": "Arjun Solanki", "age": 58, "sex": "M"},
    "diagnosis": "Laparoscopic cholecystectomy",
    "hospital_course": "Received Inj. Paracetamol 1 g IV Q8H.",
    "discharge_medications": [
        "Tab. Pan 40 1 tablet q.d. on empty stomach for 10 days",
        "For baby: D-Vion Drops 1 ml OD x 12 months",
        "Do not take Tab. Voveran 50 (Diclofenac) anymore",
    ],
    "warning_signs": {
        "action": "Come to casualty immediately",
        "signs": ["pain or swelling in the calf", "bleeding that soaks the dressing"],
    },
    "lifestyle": ["Avoid fatty foods for 4 weeks"],
    "follow_up": ["Surgery OPD with suture removal after 5 days"],
}

OBJECTS = {
    "facility": "Sahyadri Life Hospital, Nashik",
    "dx": "Atrial fibrillation",
    "medications": [
        {"name": "Tab. Dolo 650 (Paracetamol)", "dose": "1 tablet", "frequency": "PRN",
         "timing": "-", "duration": "-", "remarks": "for pain or fever"},
        {"name": "Tab. Amaryl 2", "dose": "-", "frequency": "-", "timing": "-",
         "duration": "-", "remarks": "-", "status": "stop"},
        {"name": "D-Vion Drops", "dose": "1 ml", "frequency": "OD", "timing": "-",
         "duration": "x 6 months", "remarks": "-", "for": "baby"},
    ],
    "return_if": {"action": "Contact the hospital immediately",
                  "signs": ["fainting or giddiness"]},
    "review": ["Cardiology OPD with Lipid profile on 10-Mar-2026"],
}  # fmt: skip


def test_strings_schema() -> None:
    doc = ingest_text(json_to_text(STRINGS))
    found, _ = table_medicines(doc)
    assert [(m.drug_name_source, m.med_action, m.patient_subject) for m in found] == [
        ("Tab. Pan 40", MedAction.START, Subject.PATIENT),
        ("Tab. Voveran 50 (Diclofenac)", MedAction.STOP, Subject.PATIENT),
        ("D-Vion Drops", MedAction.START, Subject.BABY),
    ]
    assert (found[0].dose_quantity, found[0].frequency_code) == (
        "1 tablet",
        Frequency.OD,
    )
    # The action line, then one line per sign (as in the text layouts).
    assert [w.raw_quote for w in warning_signs(doc)] == [
        "Come to casualty immediately if any of the following:",
        "pain or swelling in the calf",
        "bleeding that soaks the dressing",
    ]
    assert len(follow_ups(doc)) == 1
    # In-hospital drugs stay in the hospital course, never in the plan.
    assert "Paracetamol" not in " ".join(m.drug_name_source for m in found)
    assert not [b.raw_text for b in doc.blocks if NOT_READ in b.flags]


def test_objects_schema() -> None:
    doc = ingest_text(json_to_text(OBJECTS))
    found, _ = table_medicines(doc)
    dolo, amaryl, dvion = found
    assert (dolo.med_action, dolo.conditional_note) == (
        MedAction.PRN_SOS,
        "for pain or fever",
    )
    assert amaryl.med_action == MedAction.STOP
    assert (dvion.patient_subject, dvion.dose_quantity) == (Subject.BABY, "1 ml")
    assert len(warning_signs(doc)) == 2  # the action line and the sign
    assert not [b.raw_text for b in doc.blocks if NOT_READ in b.flags]


def test_values_are_copied_as_written() -> None:
    text = json_to_text(STRINGS)
    for line in [
        *STRINGS["discharge_medications"][::2],
        "Laparoscopic cholecystectomy",
    ]:
        assert line in text
    assert "D-Vion Drops 1 ml OD x 12 months" in text


def test_an_unknown_key_is_a_named_heading() -> None:
    doc = ingest_text(json_to_text({**STRINGS, "implant_card": "Mesh 15 x 15 cm"}))
    assert [b.raw_text for b in doc.blocks if UNKNOWN_HEADING in b.flags] == [
        "Implant card:"
    ]


def test_not_a_summary() -> None:
    with pytest.raises(TypeError, match="not a discharge summary"):
        json_to_text([1, 2])  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "name", ["CS-0004_post_op.json", "CS-0015_maternity.json", "CS-0022_cardiac.json"]
)
def test_the_three_schemas_in_the_set(name: str) -> None:
    doc = ingest_file(SET / name)
    found, _ = table_medicines(doc)
    assert len(found) >= 5
    assert not [b.raw_text for b in doc.blocks if NOT_READ in b.flags]


def test_cli_reads_a_folder_with_json_and_a_batch_file(tmp_path: Path) -> None:
    (tmp_path / "A1.json").write_text(json.dumps(STRINGS), encoding="utf-8")
    assert [i for i, _ in load_inputs(tmp_path)] == ["A1"]
    assert [i for i, _ in load_inputs(tmp_path / "A1.json")] == ["A1"]
    batch = tmp_path / "batch.json"
    batch.write_text(json.dumps([{"id": "B1", "summary_text": "x"}]), encoding="utf-8")
    assert [i for i, _ in load_inputs(batch)] == ["B1"]


def test_a_split_dose_in_a_dose_cell_is_shown_as_written_and_named() -> None:
    data = {
        "medications": [
            {"name": "Inj. Human Mixtard 30/70", "frequency": "BD",
             "dose": "16 units before breakfast and 10 units before dinner"}
        ]
    }  # fmt: skip
    [m], review = table_medicines(ingest_text(json_to_text(data)))
    assert m.dose_quantity == "16 units before breakfast and 10 units before dinner"
    assert any("Mixtard" in n and "two doses" in n for n in review)


def test_a_half_tablet_with_unequal_dashes() -> None:
    """ "½-0-0": the dose is read; the frequency is never guessed."""
    data = {"medications": ["Tab. Met XL 25 ½ tab ½-0-0 till further advice"]}
    [m], review = table_medicines(ingest_text(json_to_text(data)))
    assert (m.dose_quantity, m.frequency_code) == ("½ tab", None)
    assert any("Met XL" in n and "unknown frequency" in n for n in review)


def test_advice_with_grams_is_not_a_medicine() -> None:
    doc = ingest_text(
        "Rx:\n- Tab. Pan 40 1 tab OD\n- Restrict salt to less than 5 g per day\n"
    )
    assert [m.drug_name_source for m in table_medicines(doc)[0]] == ["Tab. Pan 40"]
