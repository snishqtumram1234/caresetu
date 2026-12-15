"""Chunk 37: the finder (GLiNER) marks medicines, our rules read the fields.

A fake finder stands in for GLiNER: these tests need neither torch nor the
model. Each test is one safety rule from the Chunk 37 plan.
"""

from collections.abc import Sequence

from caresetu.core.finder import AVOID, HELD, HOSPITAL, IF_NEEDED, STOPPED, TAKE, Mark
from caresetu.core.hybrid import NO_TABLE, hybrid
from caresetu.core.ingest import OCR, ingest_text
from caresetu.core.pieces import finder_medicines
from caresetu.core.rules import table_medicines
from caresetu.core.schema import Frequency, MedAction, Medicine

Want = tuple[str, str]  # (the medicine's words, its label)


def marks(text: str, wanted: Sequence[Want]) -> list[Mark]:
    """Marks at each name's next place in the text, in order."""
    out, at = [], 0
    for name, label in wanted:
        start = text.index(name, at)
        out.append(Mark(start, start + len(name), label))
        at = start + len(name)
    return out


def read(text: str, wanted: Sequence[Want]) -> tuple[dict[str, Medicine], list[str]]:
    doc = ingest_text(text)
    meds, review = finder_medicines(doc, marks(text, wanted), [])
    return {m.drug_name_source: m for m in meds}, review


def test_names_starting_with_t_are_never_merged() -> None:
    text = (
        "1) T. JANUMET 50/500 - 1 tab BD after meals\n"
        "2) T. DAPAGLYN 10 - 1 tab OD\n"
        "3) T. ROSUFIT 10 - 1 tab at night\n"
    )
    meds, _ = read(
        text,
        [
            ("T. JANUMET 50/500", TAKE),
            ("T. DAPAGLYN 10", TAKE),
            ("T. ROSUFIT 10", TAKE),
        ],
    )
    assert list(meds) == ["T. JANUMET 50/500", "T. DAPAGLYN 10", "T. ROSUFIT 10"]


def test_fields_are_read_from_a_letter_sentence() -> None:
    text = (
        "Please carry on Tab. Istavel 100 1 tab in the morning, and give "
        "Tab. Emeset 4 1 tab if needed.\n"
    )
    meds, _ = read(text, [("Tab. Istavel 100", TAKE), ("Tab. Emeset 4", IF_NEEDED)])
    istavel, emeset = meds["Tab. Istavel 100"], meds["Tab. Emeset 4"]
    assert istavel.dose_quantity == "1 tab"
    assert istavel.med_action == MedAction.START
    assert emeset.med_action == MedAction.PRN_SOS


def test_a_taper_is_never_shown_as_its_first_dose() -> None:
    text = (
        "A short course of Tab. Wysolone 10 4 tablets daily for 3 days, "
        "then 2 tablets daily for 3 days, then stop.\n"
    )
    meds, review = read(text, [("Tab. Wysolone 10", TAKE)])
    assert meds["Tab. Wysolone 10"].dose_quantity is None
    assert any("Wysolone" in note for note in review)


def test_a_form_word_or_generic_marked_alone_joins_its_medicine() -> None:
    text = (
        "Inh. Synflo 400 Rotacap 1 capsule once daily\n"
        "Tab. Sorbitrate 5 (Isosorbide dinitrate) 1 tab SOS\n"
    )
    meds, _ = read(
        text,
        [
            ("Inh. Synflo 400", TAKE),
            ("Rotacap", TAKE),
            ("Tab. Sorbitrate 5", IF_NEEDED),
            ("Isosorbide dinitrate", TAKE),
        ],
    )
    assert list(meds) == ["Inh. Synflo 400 Rotacap", "Tab. Sorbitrate 5"]


def test_a_missing_dose_is_named() -> None:
    meds, review = read("Renerve Plus once daily\n", [("Renerve Plus", TAKE)])
    assert meds["Renerve Plus"].dose_quantity is None
    assert any("Renerve Plus" in n and "dose" in n for n in review)


def test_take_on_a_stop_line_is_never_shown_as_take() -> None:
    meds, review = read("Stop Volini gel from today.\n", [("Volini gel", TAKE)])
    assert meds == {}
    assert any("Volini gel" in note for note in review)


def test_stopped_and_held_come_from_the_finder() -> None:
    text = (
        "His Tab. Glizid 80 has been stopped for good.\n"
        "Gemer 2 is to be kept aside until you see her sugar chart.\n"
    )
    meds, _ = read(text, [("Tab. Glizid 80", STOPPED), ("Gemer 2", HELD)])
    assert meds["Tab. Glizid 80"].med_action == MedAction.STOP
    assert meds["Gemer 2"].med_action == MedAction.HOLD


def test_hospital_and_avoid_are_never_take_home() -> None:
    text = "He received Inj. Ceftriaxone 1 g IV once daily. Avoid Nimulid.\n"
    meds, _ = read(text, [("Inj. Ceftriaxone", HOSPITAL), ("Nimulid", AVOID)])
    assert meds == {}


def test_if_needed_with_no_such_words_is_checked() -> None:
    meds, review = read(
        "Tab. Atorlip 20 1 tab at night\n", [("Tab. Atorlip 20", IF_NEEDED)]
    )
    assert "Tab. Atorlip 20" in meds
    assert any("Atorlip" in n and "only if needed" in n for n in review)


def test_a_person_or_a_bare_dose_is_not_a_medicine() -> None:
    text = "POST-NATAL DISCHARGE - Mrs. Shabnam (P2L2)\nEcosprin 10 mg at night\n"
    meds, review = read(text, [("Mrs. Shabnam", STOPPED), ("10 mg", TAKE)])
    assert meds == {}
    assert any("Mrs. Shabnam" in note for note in review)


def test_a_medicine_from_a_scan_is_checked() -> None:
    text = "Tab. Met XL 25 42 tab once daily\n"
    doc = ingest_text(text)
    doc.blocks[0].flags.append(OCR)
    meds, review = finder_medicines(doc, marks(text, [("Tab. Met XL 25", TAKE)]), [])
    assert len(meds) == 1
    assert any("Met XL" in note and "scan" in note for note in review)


def test_a_table_medicine_is_not_added_again() -> None:
    text = "Rx:\n1. TAB. DYTOR 10 - 1 TAB - OD\n"
    doc = ingest_text(text)
    table, _ = table_medicines(doc)
    meds, _ = finder_medicines(doc, marks(text, [("TAB. DYTOR 10", TAKE)]), table)
    assert table and meds == []


def test_a_medicine_named_again_later_is_checked() -> None:
    text = (
        "Tab. Dytor 10 1 tab once daily\n\n"
        "ADDENDUM: Dytor 10 mg on alternate days only.\n"
    )
    meds, review = read(text, [("Tab. Dytor 10", TAKE), ("Dytor 10", TAKE)])
    assert list(meds) == ["Tab. Dytor 10"]
    assert any("Dytor" in n and "again" in n for n in review)


def test_hybrid_uses_the_finder() -> None:
    text = "Dear Doctor,\nPlease give Tab. Istavel 100 1 tab once daily.\n"
    found = marks(text, [("Tab. Istavel 100", TAKE)])
    plan, review = hybrid(ingest_text(text), None, finder=lambda _: found)
    assert [m.drug_name_source for m in plan.medicines] == ["Tab. Istavel 100"]
    assert plan.medicines[0].frequency_code == Frequency.OD
    assert not any(NO_TABLE in note for note in review)


def test_two_insulins_sharing_a_first_word_are_both_kept() -> None:
    text = "Inj. Human Mixtard 30/70 14 units before breakfast\nInj. Human Actrapid 6 units before lunch\n"
    meds, _ = read(
        text, [("Inj. Human Mixtard 30/70", TAKE), ("Inj. Human Actrapid", TAKE)]
    )
    assert list(meds) == ["Inj. Human Mixtard 30/70", "Inj. Human Actrapid"]


def test_a_piece_never_reaches_the_next_medicines_line() -> None:
    text = "TAB. LACTARE 2 TABS TWICE DAILY\nSTOP TAB. DUVADILAN (not needed now)\n"
    meds, _ = read(text, [("TAB. LACTARE", TAKE), ("TAB. DUVADILAN", IF_NEEDED)])
    assert meds["TAB. LACTARE"].frequency_code == Frequency.BD
    assert meds["TAB. DUVADILAN"].med_action == MedAction.STOP


def test_the_finders_only_if_needed_is_shown_and_checked() -> None:
    meds, review = read(
        "Tab. Restyl 0.25 1 tab at bedtime on nights she cannot sleep\n",
        [("Tab. Restyl 0.25", IF_NEEDED)],
    )
    assert meds["Tab. Restyl 0.25"].med_action == MedAction.PRN_SOS
    assert any("Restyl" in n and "only if needed" in n for n in review)


def test_a_dose_written_as_a_word_is_read() -> None:
    meds, _ = read(
        "Please give Tab. Cyra-D one tablet before breakfast.\n",
        [("Tab. Cyra-D", TAKE)],
    )
    assert meds["Tab. Cyra-D"].dose_quantity == "one tablet"


def test_dashes_with_days_and_a_meal() -> None:
    meds, _ = read(
        "i) Tab. Rantac 150  1-0-1  x 5 days  before food\n",
        [("Tab. Rantac 150", TAKE)],
    )
    rantac = meds["Tab. Rantac 150"]
    assert (rantac.frequency_code, rantac.duration_days) == (Frequency.BD, 5)


def test_a_lab_value_marked_as_a_medicine_is_not_shown() -> None:
    text = "NT-proBNP 8,450 pg/ml on admission.\n"
    meds, review = read(text, [("NT-proBNP", TAKE)])
    assert meds == {}
    assert any("NT-proBNP" in note for note in review)


def test_a_patients_name_is_never_a_medicine() -> None:
    meds, _ = read(
        "| Name | Jyoti Iyer |\nPatient: Ravi Gill\n",
        [("Jyoti Iyer", STOPPED), ("Ravi Gill", TAKE)],
    )
    assert meds == {}


def test_medicines_given_in_hospital_are_never_shown() -> None:
    text = (
        "Brief clinical summary:\nUneventful. Inj. Ondansetron 4 mg SOS for vomiting.\n"
        "Advice:\nIn the ward he received Inj. Enoxaparin 40 mg SC OD.\n"
    )
    meds, _ = read(text, [("Inj. Ondansetron", TAKE), ("Inj. Enoxaparin", TAKE)])
    assert meds == {}


def test_a_course_that_has_been_given_to_take_home_is_kept() -> None:
    text = "A short course of Tab. Wysolone 10 has been given: 4 tablets daily for 3 days.\n"
    meds, _ = read(text, [("Tab. Wysolone 10", TAKE)])
    assert "Tab. Wysolone 10" in meds


def test_ocr_junk_marked_as_a_medicine_is_not_shown() -> None:
    text = "Gasiae poet Reva\n"
    doc = ingest_text(text)
    doc.blocks[0].flags.append(OCR)
    meds, review = finder_medicines(
        doc, marks(text, [("Gasiae", STOPPED), ("Reva", TAKE)]), []
    )
    assert meds == []
    assert any("Gasiae" in note for note in review)


def test_a_name_row_without_a_colon_is_never_a_medicine() -> None:
    meds, _ = read("Name Umesh Kumar\nAge/Sex 72/M\n", [("Umesh Kumar", STOPPED)])
    assert meds == {}


def test_ocr_junk_with_junk_after_it_is_not_shown() -> None:
    text = "oo Gasiae sre Petes hs eae % Agee\n"
    doc = ingest_text(text)
    doc.blocks[0].flags.append(OCR)
    meds, review = finder_medicines(doc, marks(text, [("Gasiae", TAKE)]), [])
    assert meds == []
    assert any("Gasiae" in note for note in review)


def test_a_misread_form_word_on_a_scan_is_not_a_second_medicine() -> None:
    text = "1) IN) HUMAN ACTRAPID 6 units TID before meals\n"
    doc = ingest_text(text)
    doc.blocks[0].flags.append(OCR)
    planned, _ = table_medicines(
        ingest_text("Rx:\n1. INJ. HUMAN ACTRAPID 6 units TID\n")
    )
    meds, _ = finder_medicines(
        doc, marks(text, [("IN) HUMAN ACTRAPID", TAKE)]), planned
    )
    assert meds == []
