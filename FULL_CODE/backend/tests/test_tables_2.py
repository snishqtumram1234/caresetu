"""Chunk 29: markdown and ASCII tables without a number column, and their
Timing and Remarks columns."""

from pathlib import Path

import pytest

from caresetu.core.ingest import NOT_READ, ingest_pdf, ingest_text
from caresetu.core.rules import table_medicines
from caresetu.core.schema import Frequency, MedAction, Subject

MARKDOWN = """## Take-home medicines

| Medicine | Dose | Frequency | Timing | Duration | Remarks |
|---|---|---|---|---|---|
| Tab. Lasix 40 (Furosemide) | 1 tablet | q.d. | - | x 5D | morning dose; skip if feeling dizzy |
| Tab. Pan 40 (Pantoprazole) | 1 tablet | q.d. | on empty stomach | for 3 months | - |
| Tab. Sorbitrate 5 | 1 tablet | p.r.n. | - | - | for chest pain; max 3 tablets |
| Tab. Amaryl 2 (Glimepiride) | - | - | - | - | STOPPED |
| Tab. Acitrom 2 | - | - | - | - | HOLD until INR report is reviewed |
"""

ASCII = """Take-home medicines:
+-----------------------------+-------+-----------+-------------+-----------+--------+
| Medicine                    | Dose  | Frequency | Timing      | Duration  | Remarks|
+-----------------------------+-------+-----------+-------------+-----------+--------+
| Tab. Taxim-O 200 (Cefixime) | 1 tab | BD        | after meals | x 5 days  | -      |
| Tab. Xarelto 10             | 1 tab | OD        | -           | x 35 days | -      |
+-----------------------------+-------+-----------+-------------+-----------+--------+
"""


@pytest.mark.parametrize("text", [MARKDOWN, ASCII])
def test_no_line_of_the_table_is_left_unread(text: str) -> None:
    assert not [b.raw_text for b in ingest_text(text).blocks if NOT_READ in b.flags]


def test_markdown_table_without_a_number_column() -> None:
    found, _ = table_medicines(ingest_text(MARKDOWN))
    lasix, pan, sorbitrate, amaryl, acitrom = found
    assert (lasix.drug_name_source, lasix.dose_quantity) == (
        "Tab. Lasix 40 (Furosemide)",
        "1 tablet",
    )
    assert (lasix.frequency_code, lasix.duration_text) == (Frequency.OD, "x 5D")
    assert lasix.conditional_note == "morning dose; skip if feeling dizzy"
    assert (pan.timing, pan.duration_text) == ("EMPTY STOMACH", "for 3 months")
    assert sorbitrate.med_action == MedAction.PRN_SOS
    assert sorbitrate.conditional_note == "for chest pain; max 3 tablets"
    assert amaryl.med_action == MedAction.STOP
    assert (acitrom.med_action, acitrom.conditional_note) == (
        MedAction.HOLD,
        "until INR report is reviewed",
    )


def test_ascii_table() -> None:
    found, _ = table_medicines(ingest_text(ASCII))
    assert [(m.drug_name_source, m.frequency_code, m.timing) for m in found] == [
        ("Tab. Taxim-O 200 (Cefixime)", Frequency.BD, "AFTER MEALS"),
        ("Tab. Xarelto 10", Frequency.OD, None),
    ]


def test_a_remark_that_mentions_stop_keeps_the_medicine_and_is_named() -> None:
    """ "stop only on doctor's advice" does not stop it: the medicine stays,
    the remark is shown as written, and the doctor checks it."""
    text = MARKDOWN.replace(
        "morning dose; skip if feeling dizzy",
        "check BP daily; stop only on doctor's advice",
    )
    found, review = table_medicines(ingest_text(text))
    assert found[0].med_action == MedAction.START
    assert found[0].conditional_note == "check BP daily; stop only on doctor's advice"
    assert any("Lasix" in n and "stop or hold" in n for n in review)


# --- PDF tables with their own label row (test set 2) ---------------------------

PDFS = Path(__file__).resolve().parents[2] / "testdata" / "synthetic" / "summaries"


def test_pdf_table_with_wrapped_cells() -> None:
    doc = ingest_pdf(PDFS / "CS-0017_cardiac.pdf")
    found, _ = table_medicines(doc)
    names = [m.drug_name_source for m in found]
    assert names[:3] == [
        "Tab. Brilinta 90 (Ticagrelor)",
        "Tab. Cardace 2.5 (Ramipril)",
        "Tab. Sorbitrate 5 (Isosorbide dinitrate)",
    ]
    sorbitrate = found[2]
    assert sorbitrate.med_action == MedAction.PRN_SOS
    assert sorbitrate.conditional_note == (
        "for chest pain; keep under the tongue; may repeat after 5 minutes, max 3 "
        "tablets; if pain continues go to emergency"
    )
    pan = next(m for m in found if m.drug_name_source.startswith("Tab. Pan 40"))
    assert (pan.timing, pan.duration_text) == ("EMPTY STOMACH", "x 3 months")
    assert not [b.raw_text for b in doc.blocks if NOT_READ in b.flags]


def test_pdf_table_with_the_other_labels() -> None:
    """ "Drug | Qty | When | Food | For | Notes"."""
    found, _ = table_medicines(ingest_pdf(PDFS / "CS-0006_diabetes.pdf"))
    glycomet, telma, lantus, amaryl = found[:4]
    assert glycomet.drug_name_source == "Tab. Glycomet-GP 1 (Metformin + Glimepiride)"
    assert (glycomet.dose_quantity, glycomet.frequency_code, glycomet.timing) == (
        "1 tablet",
        Frequency.OD,
        "BEFORE MEAL",
    )
    assert (lantus.dose_quantity, lantus.frequency_code) == ("14 units", Frequency.HS)
    assert telma.duration_text == "long term"
    assert amaryl.med_action == MedAction.STOP


def test_a_remark_for_baby_makes_it_the_babys() -> None:
    text = (
        MARKDOWN
        + "| D-Vion Drops | 1 ml | once daily | - | for 6 months | FOR BABY |\n"
    )
    found, _ = table_medicines(ingest_text(text))
    assert [m.patient_subject for m in found][-2:] == [Subject.PATIENT, Subject.BABY]
