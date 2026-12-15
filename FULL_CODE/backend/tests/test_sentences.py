"""Chunk 32: medicines written as sentences in the medicine section ("Take Tab.
X 1 tab OD. Tab. Y ...") are split into one line per medicine and read like a
list line. Anything not understood stays NOT_READ for a doctor."""

from caresetu.core.ingest import NOT_READ, ingest_text
from caresetu.core.rules import table_medicines
from caresetu.core.schema import Frequency, MedAction, Subject

LINE = (
    "Take Tab. Meftal Spas 1 tab SOS (for abdominal pain; max 3 tablets in a day). "
    "Tab. Orofer XT 1 tab OD PC x 3 months. To take Tab. Shelcal 500 1 tab OD PC "
    "x 3 months. STOP Tab. Voveran 50 (Diclofenac)."
)


def test_each_sentence_is_its_own_line_as_printed() -> None:
    doc = ingest_text("DISCHARGE MEDICATIONS:\n" + LINE + "\n")
    rows = [b for b in doc.blocks if b.row_cells]
    assert [b.raw_text for b in rows] == [
        "Take Tab. Meftal Spas 1 tab SOS (for abdominal pain; max 3 tablets in a day).",
        "Tab. Orofer XT 1 tab OD PC x 3 months.",
        "To take Tab. Shelcal 500 1 tab OD PC x 3 months.",
        "STOP Tab. Voveran 50 (Diclofenac).",
    ]
    for b in rows:  # offsets point at the sentence in the source
        assert doc.text[b.start : b.end] == b.raw_text
    assert not [b for b in doc.blocks if NOT_READ in b.flags]


def test_sentences_are_read_like_list_lines() -> None:
    found, _ = table_medicines(ingest_text("DISCHARGE MEDICATIONS:\n" + LINE + "\n"))
    meftal, orofer, shelcal, voveran = found
    assert (meftal.drug_name_source, meftal.med_action) == (
        "Tab. Meftal Spas",
        MedAction.PRN_SOS,
    )
    assert meftal.conditional_note == "for abdominal pain; max 3 tablets in a day"
    assert (orofer.dose_quantity, orofer.frequency_code, orofer.duration_text) == (
        "1 tab",
        Frequency.OD,
        "x 3 months",
    )
    assert shelcal.drug_name_source == "Tab. Shelcal 500"
    assert voveran.med_action == MedAction.STOP


def test_one_sentence_with_a_lead_word_and_no_form() -> None:
    doc = ingest_text("ADVICE FOR BABY:\nAdvised D-Vion Drops 1 ml OD x 6 months.\n")
    [m] = table_medicines(doc)[0]
    assert (m.drug_name_source, m.dose_quantity, m.patient_subject) == (
        "D-Vion Drops",
        "1 ml",
        Subject.BABY,
    )


def test_a_bare_line_is_read() -> None:
    doc = ingest_text("Discharge medications:\nTab. Pan 40 1 tab OD x 5 days\n")
    [m] = table_medicines(doc)[0]
    assert (m.drug_name_source, m.frequency_code) == ("Tab. Pan 40", Frequency.OD)


def test_a_sentence_not_understood_stays_not_read() -> None:
    doc = ingest_text(
        "Discharge medications:\n"
        "Tab. Pan 40 1 tab OD. Continue the old sugar tablets as before.\n"
    )
    assert [b.raw_text for b in doc.blocks if NOT_READ in b.flags] == [
        "Continue the old sugar tablets as before."
    ]


def test_a_taper_sentence_is_never_read_as_one_dose() -> None:
    doc = ingest_text(
        "Discharge medications:\n"
        "Advised Tab. Wysolone 10 mg (Prednisolone) - 4 tablets OD x 5 days, then "
        "3 tablets OD x 5 days, then stop. Tab. Azee 500 1 tab q.d. x 3 days.\n"
    )
    found, review = table_medicines(doc)
    wysolone = next(m for m in found if "Wysolone" in m.drug_name_source)
    assert wysolone.dose_quantity is None
    assert any("Wysolone" in n and "then 3 tablets" in n for n in review)
    assert [m.drug_name_source for m in found][-1] == "Tab. Azee 500"


def test_sentences_outside_the_medicine_section_are_left_alone() -> None:
    doc = ingest_text(
        "HOSPITAL COURSE:\nPatient was stable. Inj. Lasix 40 mg IV given. "
        "Tab. Pan 40 started.\n"
    )
    assert len(doc.blocks) == 2
    assert table_medicines(doc)[0] == []
