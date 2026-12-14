"""Chunk 27: test set 2's heading names, "[Section]" headings, stopped-medicine
and baby-medicine headings, and lines that are not medicines in the list."""

import pytest

from caresetu.core.ingest import (
    BABY_MEDS_HEADING,
    MEDS_HEADING,
    NOT_READ,
    STOPPED_HEADING,
    ingest_text,
    match_heading,
)
from caresetu.core.rules import follow_ups, table_medicines, warning_signs
from caresetu.core.schema import MedAction, Subject


@pytest.mark.parametrize(
    ("line", "key"),
    [
        ("Take-home medicines:", MEDS_HEADING),
        ("## Discharge Rx", MEDS_HEADING),
        ("Rx at discharge:", MEDS_HEADING),
        ("TREATMENT ADVISED", MEDS_HEADING),
        ("Advice on discharge - medicines:", MEDS_HEADING),
        ("ADVICE ON DISCHARGE - MEDICINES", MEDS_HEADING),
        ("Rx:", MEDS_HEADING),
        ("Tt:", MEDS_HEADING),
        ("Changes to old medicines:", MEDS_HEADING),
        ("[Discharge Rx]", MEDS_HEADING),
        ("Discontinued medications:", STOPPED_HEADING),
        ("STOP THE FOLLOWING", STOPPED_HEADING),
        ("## MEDICINES STOPPED", STOPPED_HEADING),
        ("Baby's medicines:", BABY_MEDS_HEADING),
        ("BABY'S MEDICINES", BABY_MEDS_HEADING),
        ("Baby:", BABY_MEDS_HEADING),
        ("[Newborn advice]", BABY_MEDS_HEADING),
        ("ADVICE FOR BABY:", BABY_MEDS_HEADING),
        ("RED FLAGS:", "WHEN AND HOW TO OBTAIN EMERGENCY CARE"),
        ("## Return immediately if", "WHEN AND HOW TO OBTAIN EMERGENCY CARE"),
        (
            "Danger signs - report to emergency:",
            "WHEN AND HOW TO OBTAIN EMERGENCY CARE",
        ),
        ("When to come back urgently:", "WHEN AND HOW TO OBTAIN EMERGENCY CARE"),
        ("[RED FLAGS]", "WHEN AND HOW TO OBTAIN EMERGENCY CARE"),
        ("Review:", "FOLLOW UP DETAIL"),
        ("## Next visit", "FOLLOW UP DETAIL"),
        ("REVISIT", "FOLLOW UP DETAIL"),
        ("Follow-up appointment:", "FOLLOW UP DETAIL"),
        ("Lifestyle advice:", "ADVISE ON DISCHARGE"),
        ("General advice:", "ADVISE ON DISCHARGE"),
        ("## Diet / Activity", "ADVISE ON DISCHARGE"),
        ("Do's and Don'ts:", "ADVISE ON DISCHARGE"),
        ("Diagnosis at discharge:", "FINAL DIAGNOSIS"),
        ("## Provisional / Final Diagnosis", "FINAL DIAGNOSIS"),
        ("Dx: Type 2 diabetes", "FINAL DIAGNOSIS"),
        ("Summary of stay:", "HOSPITAL COURSE & TREATMENT GIVEN"),
        ("Brief clinical summary:", "HOSPITAL COURSE & TREATMENT GIVEN"),
        ("Demographics:", "PATIENT INFORMATION"),
        ("PATIENT DETAILS:", "PATIENT INFORMATION"),
        ("## IDENTIFICATION", "PATIENT INFORMATION"),
        ("Pt. details:", "PATIENT INFORMATION"),
        ("DISCHARGE SUMMARY / DISCHARGE CARD", "DISCHARGE SUMMARY"),
    ],
)
def test_heading_names(line: str, key: str) -> None:
    found = match_heading(line)
    assert found is not None and found[0] == key


def test_a_bracketed_line_that_is_not_a_heading_name() -> None:
    assert match_heading("[see attached report]") is None


SUMMARY = """Dx: Type 2 diabetes mellitus

Take-home medicines:
1. Tab. Jardiance 10 1 tab OD for 3 months
2. Tab. Glycomet 500 mg 1 tab BID after food till further advice

Stop the following:
1. Tab. Amaryl 2
2. Hold Tab. Galvus 50 until next review

Baby's medicines:
1. D-Vion Drops 1 ml OD x 6 months

RED FLAGS:
1. blood sugar above 300 mg/dl on two readings
2. fever, redness or pus from the foot wound

Lifestyle advice:
- Limit rice to 1 small bowl per meal

Review:
Review in Endocrinology OPD with FBS, PPBS after 10 days.
"""


def test_each_section_ends_at_the_next_heading() -> None:
    doc = ingest_text(SUMMARY)
    found, _ = table_medicines(doc)
    assert [(m.drug_name_source, m.med_action, m.patient_subject) for m in found] == [
        ("Tab. Jardiance 10", MedAction.START, Subject.PATIENT),
        ("Tab. Glycomet 500 mg", MedAction.START, Subject.PATIENT),
        ("Tab. Amaryl 2", MedAction.STOP, Subject.PATIENT),
        ("Tab. Galvus 50", MedAction.HOLD, Subject.PATIENT),
        ("D-Vion Drops", MedAction.START, Subject.BABY),
    ]
    assert len(warning_signs(doc)) == 2
    assert len(follow_ups(doc)) == 1


@pytest.mark.parametrize(
    "line",
    [
        "- Sitz bath twice daily",
        "- Avoid intercourse for 6 weeks",
        "- Exclusive breastfeeding",
    ],
)
def test_a_list_line_without_a_form_or_dose_is_not_a_medicine(line: str) -> None:
    doc = ingest_text("Rx:\n- Tab. Shelcal 500 1 tab BD\n" + line + "\n")
    found, _ = table_medicines(doc)
    assert [m.drug_name_source for m in found] == ["Tab. Shelcal 500"]
    assert [b.raw_text for b in doc.blocks if NOT_READ in b.flags] == [line]


def test_a_taper_ending_then_stop_is_kept() -> None:
    line = (
        "- Tab. Wysolone 10mg - 4 tablets OD x 5 days, then 3 tablets OD x 3 days, "
        "then stop"
    )
    found, review = table_medicines(ingest_text("Rx:\n" + line + "\n"))
    assert [m.drug_name_source for m in found] == ["Tab. Wysolone 10mg"]
    assert not [n for n in review if "stop or hold" in n]
