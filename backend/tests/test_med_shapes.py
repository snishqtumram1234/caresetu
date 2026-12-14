"""Chunk 22: medicines read by code in other shapes: markdown tables, space
tables with a header line and wrapped cells, one-per-line lists, timing words
and status words. A row the code cannot read cleanly is named for the doctor."""

import json
import re

import pytest

from caresetu.core.hybrid import Leftovers, RowNote, _merge
from caresetu.core.ingest import LAYOUT_UNCERTAIN, Document, ingest_text
from caresetu.core.rules import parse_frequency, table_medicines
from caresetu.core.schema import (
    CarePlan,
    Frequency,
    MedAction,
    Medicine,
    Subject,
)
from caresetu.layouts import OUTSIDE, load_items, render
from caresetu.score import _key_word, dose_norm, norm


def at(*cells: tuple[int, str]) -> str:
    """A text line with each piece starting at its column."""
    out = ""
    for x, text in cells:
        assert len(out) < x or not out, (out, x)
        out = out.ljust(x) + text
    return out


def meds(text: str) -> tuple[list[Medicine], list[str]]:
    return table_medicines(ingest_text(text))


def one(text: str) -> Medicine:
    [m] = meds(text)[0]
    return m


# --- tables ------------------------------------------------------------------------


def test_markdown_table() -> None:
    m = one(
        "## Discharge medications\n\n"
        "| # | Medicine | Dose | Frequency | Days |\n"
        "|---|---|---|---|---|\n"
        "| 1 | TAB. AMLODIPINE 5 MG | 1 TAB | OD (AFTER FOOD) | 30 |\n"
    )
    assert (m.drug_name_source, m.dose_quantity) == ("TAB. AMLODIPINE 5 MG", "1 TAB")
    assert (m.frequency_code, m.timing, m.duration_days) == (
        Frequency.OD,
        "AFTER FOOD",
        30,
    )


HEADER = at(
    (0, "#"), (5, "Medication"), (31, "Dose"), (43, "Frequency"), (67, "Duration")
)
ROW_1 = at(
    (0, "1"),
    (5, "TAB. AUGMENTIN 625 DUO"),
    (31, "1 TAB"),
    (43, "SOS (IF PAIN OR FEVER"),
)
ROW_1 = at((0, ROW_1), (67, "7 days"))
ROW_2 = at((0, "2"), (5, "TAB. PAN 40"), (31, "1 TAB"), (43, "OD"), (67, "30 days"))
SPACE_TABLE = "\n".join(
    [
        "DISCHARGE MEDICATIONS",
        HEADER,
        "---  " + "-" * 24 + "  " + "-" * 10 + "  " + "-" * 22 + "  " + "-" * 10,
        ROW_1,
        at((5, "(AMOXICILLIN +"), (43, "> 100 F)")),
        at((5, "CLAVULANIC ACID)")),
        ROW_2,
    ]
)


def test_space_table_with_wrapped_cells() -> None:
    first, second = meds(SPACE_TABLE)[0]
    assert (
        first.drug_name_source
        == "TAB. AUGMENTIN 625 DUO (AMOXICILLIN + CLAVULANIC ACID)"
    )
    assert first.frequency_text == "SOS (IF PAIN OR FEVER > 100 F)"
    assert (first.med_action, first.conditional_note) == (
        MedAction.PRN_SOS,
        "IF PAIN OR FEVER > 100 F",
    )
    assert (first.duration_days, second.drug_name_source) == (7, "TAB. PAN 40")
    assert (second.frequency_code, second.duration_days) == (Frequency.OD, 30)


@pytest.mark.parametrize(
    "after",
    [
        "\n\n" + at((43, "(AFTER FOOD)")),  # after a blank line
        "\n(AFTER FOOD) continue other medicines",  # at the margin
    ],
)
def test_text_after_a_blank_line_or_at_the_margin_is_not_part_of_a_row(
    after: str,
) -> None:
    _, second = meds(SPACE_TABLE + after + "\n")[0]
    assert second.drug_name_source == "TAB. PAN 40"
    assert second.timing is None


def test_a_cell_running_one_space_into_the_next_column() -> None:
    """ "Once daily at bedtime Ongoing": the word under "Duration" is the duration."""
    text = (
        "DISCHARGE MEDICATIONS\n"
        "#  Medication         Dose        Route  Frequency            Duration  Status\n"
        "2  Insulin glargine   14 units    SC     Once daily at bedtime Ongoing  NEW\n"
        "3  Paracetamol        650 mg      Oral   Every 6 hours as     As needed NEW\n"
        "                                         needed for fever\n"
    )
    insulin, paracetamol = meds(text)[0]
    assert (insulin.frequency_code, insulin.timing) == (Frequency.OD, "AT BEDTIME")
    assert (insulin.duration_text, insulin.duration_days) == ("Ongoing", None)
    assert (insulin.dose_quantity, insulin.route) == ("14 units", "S/C")
    assert paracetamol.duration_text == "As needed"
    assert paracetamol.med_action == MedAction.PRN_SOS
    assert paracetamol.conditional_note == "Every 6 hours as needed for fever"


def test_an_overflowing_name_is_not_cut_into_a_filled_column() -> None:
    """ "XR" starts under "Dose", but the dose column has its own text."""
    header = at((0, "#"), (3, "Medication"), (26, "Dose"), (34, "Frequency"))
    row = at((0, "1"), (3, "TAB. METFORMIN SR 1000 XR"), (30, "1 TAB"), (37, "BD"))
    assert row.index("XR") == 26
    m = one(f"DISCHARGE MEDICATIONS\n{header}\n{row}\n")
    assert (m.drug_name_source, m.dose_quantity) == (
        "TAB. METFORMIN SR 1000 XR",
        "1 TAB",
    )
    assert m.frequency_code == Frequency.BD


def test_wrapped_lines_above_the_first_row_make_the_table_unclear() -> None:
    """Some tables centre a row's number on its middle line: then a wrapped
    line may belong to the row above or below, so every row is flagged."""
    text = "\n".join(
        [
            "DISCHARGE MEDICATIONS",
            HEADER,
            at((5, "TAB. AUGMENTIN 625 DUO")),
            at((0, "1"), (5, "(AMOXICILLIN +"), (31, "1 TAB"), (43, "TDS")),
            at((5, "CLAVULANIC ACID)")),
        ]
    )
    doc = ingest_text(text)
    rows = [b for b in doc.blocks if b.row_cells]
    assert rows and all(LAYOUT_UNCERTAIN in b.flags for b in rows)
    found, review = table_medicines(doc)
    assert found[0].frequency_code is None
    assert any("table may be shifted" in note for note in review)


# --- lists ---------------------------------------------------------------------------


def test_numbered_list_with_dashes() -> None:
    m = one(
        "Discharge medications:\n"
        "1. TAB. GLYCOMET SR 500 (METFORMIN) - 1 TAB - BD (AFTER FOOD) - 30 days\n"
    )
    assert m.drug_name_source == "TAB. GLYCOMET SR 500 (METFORMIN)"
    assert (m.dose_quantity, m.frequency_code, m.timing) == (
        "1 TAB",
        Frequency.BD,
        "AFTER FOOD",
    )
    assert m.duration_days == 30


def test_list_with_timing_words() -> None:
    m = one(
        "Discharge medications:\n"
        "1. Tab. Augmentin 625 Duo - 1 tablet three times a day (after food) for 7 days\n"
    )
    assert (m.drug_name_source, m.dose_quantity) == (
        "Tab. Augmentin 625 Duo",
        "1 tablet",
    )
    assert (m.frequency_code, m.duration_days) == (Frequency.TDS, 7)


def test_one_field_list_line_is_read_from_the_right() -> None:
    m = one("Discharge medications:\n- Tab Amlodipine 5 mg 1 tab OD x 30 days\n")
    assert (m.drug_name_source, m.dose_quantity) == ("Tab Amlodipine 5 mg", "1 tab")
    assert (m.frequency_code, m.duration_days) == (Frequency.OD, 30)


def test_a_strength_stays_in_the_name() -> None:
    m = one("Discharge medications:\n- Amlodipine 5 mg once daily\n")
    assert (m.drug_name_source, m.dose_quantity) == ("Amlodipine 5 mg", None)
    assert m.frequency_code == Frequency.OD


@pytest.mark.parametrize(
    "line",
    [
        "1. TAB. X - 1 TAB - OD - 5 days - crush and mix",  # unknown words
        "1. INJ. INSULIN - 14 UNITS - 0 - 10 UNITS - 30 days",  # three doses
    ],
)
def test_a_list_field_that_cannot_be_read_is_named(line: str) -> None:
    found, review = meds(f"Discharge medications:\n{line}\n")
    name = found[0].drug_name_source
    assert any(name in note and "could not read" in note for note in review), review


# --- status words and timing words ------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "action"),
    [
        ("NEW", MedAction.START),
        ("CONTINUED", MedAction.CONTINUE),
        ("STOPPED", MedAction.STOP),
        ("ON HOLD", MedAction.HOLD),
        ("Discontinued", MedAction.STOP),
    ],
)
def test_status_words(status: str, action: MedAction) -> None:
    m = one(f"Discharge medications:\n1. Amlodipine - 5 mg - once daily - {status}\n")
    assert m.med_action == action


def test_status_note_is_kept() -> None:
    header = at(
        (0, "#"), (3, "Medication"), (16, "Dose"), (24, "Frequency"), (37, "Status")
    )
    row = at(
        (0, "6"), (3, "Lisinopril"), (16, "10 mg"), (24, "Once daily"), (37, "ON HOLD")
    )
    m = one(
        f"DISCHARGE MEDICATIONS\n{header}\n{row}\n"
        + at((37, "(do not take"))
        + "\n"
        + at((37, "until review)"))
    )
    assert (m.med_action, m.conditional_note) == (
        MedAction.HOLD,
        "do not take until review",
    )


def test_unknown_status_is_named() -> None:
    _, review = meds("Discharge medications:\n1. Amlodipine - 5 mg - OD - PAUSED\n")
    assert any("Amlodipine" in note for note in review), review


@pytest.mark.parametrize(
    ("written", "code", "timing"),
    [
        ("Once daily", Frequency.OD, None),
        ("twice daily with meals", Frequency.BD, "WITH MEALS"),
        ("three times a day", Frequency.TDS, None),
        ("Four times daily", Frequency.QID, None),
        ("BID", Frequency.BD, None),
        ("TID", Frequency.TDS, None),
        ("at bedtime", Frequency.HS, None),
        ("Once daily at bedtime", Frequency.OD, "AT BEDTIME"),
        ("as needed", Frequency.SOS, None),
        # never guessed: an interval or "daily" is shown as written and flagged
        ("every 8 hours", None, None),
        ("q8h", None, None),
        ("daily", None, None),
    ],
)
def test_timing_words(written: str, code: Frequency | None, timing: str | None) -> None:
    found = parse_frequency(written)
    assert (found.code, found.timing) == (code, timing)


def test_as_needed_keeps_the_whole_instruction() -> None:
    found = parse_frequency("Every 6 hours as needed for fever (max 3 g/day)")
    assert (found.code, found.prn) == (Frequency.SOS, True)
    assert found.condition == "Every 6 hours as needed for fever (max 3 g/day)"
    assert parse_frequency("SOS (IF PAIN)").condition == "IF PAIN"


# --- the model can never undo a table's STOP or HOLD ----------------------------------


def test_a_model_note_does_not_undo_a_table_hold() -> None:
    held = Medicine(
        clause_id="CL009",
        raw_quote="6  Lisinopril  10 mg",
        drug_name_source="Lisinopril",
        med_action=MedAction.HOLD,
        patient_subject=Subject.PATIENT,
    )
    plan = CarePlan(medicines=[held], warning_signs=[], diet_activity=[], follow_ups=[])
    note = RowNote(
        clause_id="CL009",
        med_action=MedAction.CONTINUE,
        patient_subject=Subject.PATIENT,
    )
    review: list[str] = []
    empty = Leftovers(
        row_notes=[note],
        other_medicines=[],
        warning_signs=[],
        diet_activity=[],
        follow_ups=[],
    )
    _merge(plan, empty, review)
    assert plan.medicines[0].med_action == MedAction.HOLD
    assert any("Lisinopril" in note for note in review)


# --- the Chunk 20 layouts and the outside sample ------------------------------------------


def _reading(m: Medicine) -> tuple[object, ...]:
    return (
        norm(m.drug_name_source),
        m.med_action,
        dose_norm(m.dose_quantity),
        m.frequency_code,
        m.duration_days,
    )


@pytest.mark.parametrize("layout", ["dashed", "numbered", "markdown", "words"])
def test_a_layout_reads_like_the_template_or_names_the_difference(layout: str) -> None:
    for item in load_items():
        want = table_medicines(ingest_text(item["summary_text"]))[0]
        got, review = table_medicines(ingest_text(render(item["summary_text"], layout)))
        assert len(got) == len(want), (item["id"], layout)
        for g, w in zip(got, want, strict=True):
            if _reading(g) != _reading(w):
                word = re.escape(_key_word(w.drug_name_source))
                assert any(re.search(rf"\b{word}\b", n.upper()) for n in review), (
                    item["id"],
                    layout,
                    _reading(g),
                    _reading(w),
                )


def test_outside_sample_medicines() -> None:
    [item] = json.loads(OUTSIDE.read_text(encoding="utf-8"))
    doc: Document = ingest_text(item["summary_text"])
    found, _ = table_medicines(doc)
    key = item["answer_key"]["discharge_medicines"]
    assert [m.drug_name_source for m in found] == [k["name_as_written"] for k in key]
    assert [m.med_action for m in found] == [MedAction(k["action"]) for k in key]
    assert [m.dose_quantity for m in found] == [k["dose_quantity"] for k in key]
    assert [m.duration_days for m in found] == [k["duration_days"] for k in key]
