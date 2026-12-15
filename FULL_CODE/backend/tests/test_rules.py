"""Rules that copy the follow-up section."""

import pytest

from caresetu.core.ingest import ingest_text
from caresetu.core.rules import follow_ups


@pytest.mark.parametrize(
    "line, when, date, rest",
    [
        (
            "FOLLOW UP IN PULMONOLOGY OPD ON 19/12/2026 WITH CXR, S. CREATININE AND S. ELECTROLYTES",
            None,
            "19/12/2026",
            "IN PULMONOLOGY OPD WITH CXR, S. CREATININE AND S. ELECTROLYTES",
        ),
        ("FOLLOW UP AFTER 5 DAYS TO GENERAL SURGERY OPD", "AFTER 5 DAYS", None, "TO GENERAL SURGERY OPD"),
        ("FOLOW UP IN OPD ON MONDAY 06/10/25", None, "06/10/25", "IN OPD ON MONDAY"),
        ("FOLLOW UP ON 13/12/2026 (POST OP DAY 7) FOR S/R IN OPD.", None, "13/12/2026", "(POST OP DAY 7) FOR S/R IN OPD"),
        ("FOLLOW UP AFTER 5 DAYS IN OPD WITH CBC/RFT/URINE R/E .", "AFTER 5 DAYS", None, "IN OPD WITH CBC/RFT/URINE R/E"),
        ("BABY - PAEDIATRIC OPD AFTER 1 WEEK.", "AFTER 1 WEEK", None, "BABY - PAEDIATRIC OPD"),
        ("FOLLOW UP ON 15/1/24", None, "15/1/24", None),
    ],
)  # fmt: skip
def test_follow_up_keeps_place_and_tests(
    line: str, when: str | None, date: str | None, rest: str | None
) -> None:
    """Nothing in the follow-up sentence is lost: what is not the date or the
    'after N days' goes to department_or_test, as written."""
    doc = ingest_text(f"FOLLOW UP DETAIL :\n    {line}\n")
    (got,) = follow_ups(doc)
    assert (got.when_text, got.calendar_date, got.department_or_test) == (
        when,
        date,
        rest,
    )
