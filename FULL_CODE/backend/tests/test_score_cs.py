"""Chunk 25: the scorer for test set 2 (testdata/synthetic)."""

import json
from pathlib import Path

from caresetu.core.schema import CarePlan, MedAction, Medicine, Subject
from caresetu.score_cs import SET, key_of, score, score_doc


def med(name: str, **kw: object) -> Medicine:
    fields: dict[str, object] = {
        "clause_id": "CL001",
        "raw_quote": name,
        "drug_name_source": name,
        "med_action": MedAction.START,
        "patient_subject": Subject.PATIENT,
    }
    return Medicine.model_validate(fields | kw)


def key(*meds: dict[str, object]) -> dict[str, object]:
    base = {
        "dose_quantity": None,
        "frequency_code": None,
        "duration": None,
        "med_action": "START",
        "taper_phases": None,
        "patient_subject": "PATIENT",
    }
    return {"medicines": [base | m for m in meds]}


def plan(*meds: Medicine) -> CarePlan:
    return CarePlan(
        medicines=list(meds), warning_signs=[], diet_activity=[], follow_ups=[]
    )


def test_key_of_drops_the_form_and_rx_number() -> None:
    assert key_of("Rx 1: Tab. Pan 40 1 tab OD") == "pan"
    assert key_of("Inj. Human Mixtard 30/70") == "human mixtard"


def test_a_correct_medicine() -> None:
    want = key(
        {
            "drug_name_source": "Pan 40",
            "dose_quantity": "1 tablet",
            "frequency_code": "OD",
            "duration": {"value": 2, "unit": "weeks"},
        }
    )
    got = med(
        "Tab. Pan 40", dose_quantity="1 tab", frequency_code="OD", duration_days=14
    )
    c, issues = score_doc(want, plan(got), [])
    assert (c["correct"], c["hard"], issues) == (1, 0, [])


def test_continue_matches_till_further_advice() -> None:
    want = key({"drug_name_source": "Ecosprin 75", "duration": "CONTINUE"})
    got = med("Tab. Ecosprin 75", duration_text="till further advice")
    assert score_doc(want, plan(got), [])[0]["correct"] == 1


def test_dropped_is_silent_unless_named_or_blocked() -> None:
    want = key({"drug_name_source": "Amaryl 2"})
    assert score_doc(want, plan(), [])[0]["silent"] == 1
    assert score_doc(want, plan(), ["CL009 Amaryl: check"])[0]["silent"] == 0
    blocked = ["no medicine table found: ..."]
    assert score_doc(want, plan(), blocked)[0]["silent"] == 0


def test_a_stop_line_read_as_a_medicine_to_take() -> None:
    want = key({"drug_name_source": "Amaryl 2", "med_action": "STOP"})
    got = med("Do not take Tab. Amaryl 2 anymore")
    c, _ = score_doc(want, plan(got), [])
    assert (c["dropped"], c["invented"], c["stop_shown_as_take"]) == (1, 1, 1)
    c, _ = score_doc(want, plan(med("Tab. Amaryl 2")), [])
    assert (c["found"], c["stop_shown_as_take"]) == (1, 1)
    prn = key({"drug_name_source": "Dolo 650", "med_action": "PRN_SOS"})
    assert score_doc(prn, plan(med("Tab. Dolo 650")), [])[0]["stop_shown_as_take"] == 0


def test_dose_frequency_and_invented_are_counted() -> None:
    want = key({"drug_name_source": "Azee 500", "dose_quantity": "1 tablet",
                "frequency_code": "OD"})  # fmt: skip
    got = [
        med("Tab. Azee 500", dose_quantity="2 tab", frequency_code="BD"),
        med("fever"),
    ]
    c, _ = score_doc(want, plan(*got), [])
    assert (c["dose_wrong"], c["freq_wrong"], c["invented"], c["hard"]) == (1, 1, 1, 2)


def test_the_set_and_its_split() -> None:
    split = json.loads((SET / "split.json").read_text(encoding="utf-8"))
    keys = {p.stem for p in (SET / "answer_keys").glob("*.json")}
    assert len(keys) == 200
    assert set(split["dev"]) | set(split["holdout"]) == keys
    assert not set(split["dev"]) & set(split["holdout"])


def test_score_with_no_outputs(tmp_path: Path) -> None:
    report = score(tmp_path, "dev", verbose=False)
    total = next(line for line in report.splitlines() if line.startswith("TOTAL"))
    assert total.split()[1] == "103"
