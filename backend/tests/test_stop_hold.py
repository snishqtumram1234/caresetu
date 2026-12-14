"""Chunk 26: a stopped or held medicine is never shown as one to take."""

import pytest

from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import ingest_text
from caresetu.core.rules import table_medicines
from caresetu.core.schema import MedAction, Medicine

HEAD = "Discharge medications:\n1. Tab. Pan 40 1 tab OD x 5 days\n"


def meds(lines: str) -> tuple[list[Medicine], list[str]]:
    return table_medicines(ingest_text(HEAD + lines))


@pytest.mark.parametrize(
    ("line", "name", "action", "note"),
    [
        ("2. Do not take Tab. Amaryl 2 anymore", "Tab. Amaryl 2", "STOP", None),
        ("2. Do not take INJ HUMAN MIXTARD 30/70 anymore.", "INJ HUMAN MIXTARD 30/70",
         "STOP", None),
        ("2. STOP TAB AMARYL 2 (GLIMEPIRIDE)", "TAB AMARYL 2 (GLIMEPIRIDE)", "STOP", None),
        ("2. Stop Tab. Voveran 50 (Diclofenac).", "Tab. Voveran 50 (Diclofenac)",
         "STOP", None),
        ("2. Tab. Folvite 5 - discontinued", "Tab. Folvite 5", "STOP", None),
        ("2. Tab. Voveran 50: stopped", "Tab. Voveran 50", "STOP", None),
        ("2. Hold Tab. Galvus 50 until next review", "Tab. Galvus 50", "HOLD",
         "until next review"),
        ("2. HOLD TAB ACITROM 2 (ACENOCOUMAROL) until INR report is reviewed",
         "TAB ACITROM 2 (ACENOCOUMAROL)", "HOLD", "until INR report is reviewed"),
        # Without a number or bullet, under the medicine heading.
        ("Do not take Tab. Amaryl 2 anymore", "Tab. Amaryl 2", "STOP", None),
        ("Hold Tab. Galvus 50 until next review", "Tab. Galvus 50", "HOLD",
         "until next review"),
    ],
)  # fmt: skip
def test_stop_and_hold_lines(
    line: str, name: str, action: str, note: str | None
) -> None:
    found, _ = meds(line + "\n")
    assert [m.drug_name_source for m in found] == ["Tab. Pan 40", name]
    stop = found[1]
    assert (stop.med_action, stop.conditional_note) == (MedAction(action), note)
    assert (stop.dose_quantity, stop.frequency_code) == (None, None)


def test_under_a_discontinued_heading() -> None:
    found, _ = meds(
        "\nDiscontinued medications:\n1. Do not take Tab. Amaryl 2 anymore\n"
        "2. Hold Tab. Galvus 50 until next review\n"
    )
    assert [(m.drug_name_source, m.med_action) for m in found] == [
        ("Tab. Pan 40", MedAction.START),
        ("Tab. Amaryl 2", MedAction.STOP),
        ("Tab. Galvus 50", MedAction.HOLD),
    ]


@pytest.mark.parametrize(
    "line",
    [
        "2. Do not take Ecosprin anymore",  # no Tab./Cap. form: not read
        "2. Hold Ecosprin 75 mg 1 tab OD before surgery",
    ],
)
def test_a_stop_word_never_leaves_a_medicine_to_take(line: str) -> None:
    """Not read as a clean stop or hold: not shown as a medicine to take, and
    named for the doctor."""
    doc = ingest_text(HEAD + line + "\n")
    found, _ = table_medicines(doc)
    _, review = hybrid(doc, None)
    takes = [m for m in found if m.med_action not in (MedAction.STOP, MedAction.HOLD)]
    assert [m.drug_name_source for m in takes] == ["Tab. Pan 40"]
    # Named either as a stop line not read, or (no form or dose) as a line
    # the code did not read.
    assert any("Ecosprin" in n for n in review)


@pytest.mark.parametrize(
    ("line", "remark"),
    [
        ("2. Tab. Ecosprin 75 1 tab OD - stop after 5 days if no pain",
         "stop after 5 days if no pain"),
        ("2. Tab. Ecosprin 75 1 tab OD, withhold before surgery",
         "withhold before surgery"),
    ],
)  # fmt: skip
def test_a_stop_word_in_a_remark_is_shown_as_written_and_named(
    line: str, remark: str
) -> None:
    """The remark is about a medicine to take: it stays, with the remark as
    its note word for word, and the doctor checks it (Chunk 29)."""
    found, review = meds(line + "\n")
    assert (found[1].med_action, found[1].conditional_note) == (MedAction.START, remark)
    assert any("Ecosprin" in n and "stop or hold" in n for n in review)


def test_a_stop_condition_in_brackets_keeps_the_medicine() -> None:
    """ "(stop if bleeding)" is advice on a medicine to take, not a stop."""
    found, _ = meds("2. Tab. Ecosprin 75 1 tab OD (stop if bleeding)\n")
    assert found[1].med_action == MedAction.START
