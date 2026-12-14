"""Chunk 21: a heading is found by its shape and its name, not by our template's
exact wording. Unknown headings never change the section; they are flagged
for the doctor."""

import json

import pytest

from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import (
    MEDS_HEADING,
    UNKNOWN_HEADING,
    Block,
    Document,
    SectionTag,
    ingest_text,
)
from caresetu.core.rules import follow_ups, warning_signs
from caresetu.layouts import LAYOUTS, OUTSIDE, load_items, render

RULE = "-" * 40


def flat(text: str) -> str:
    return " ".join(text.upper().split()).rstrip(".")


def block(doc: Document, text: str) -> Block:
    return next(b for b in doc.blocks if b.raw_text == text)


@pytest.mark.parametrize(
    "heading",
    [
        "## Discharge medications",
        "**Discharge Medications:**",
        "Discharge medications:",
        "Discharge Medications",
        "DISCHARGE MEDICATIONS",
        "3. Discharge medications:",
        "Medications on discharge :",
    ],
)
def test_a_known_name_in_any_shape_starts_its_section(heading: str) -> None:
    doc = ingest_text(f"{heading}\nTAB. X 5 MG\n")
    assert block(doc, "TAB. X 5 MG").section_tag == SectionTag.DISCHARGE_MEDS
    assert block(doc, "TAB. X 5 MG").heading == MEDS_HEADING


def test_a_known_name_between_rules_starts_its_section() -> None:
    doc = ingest_text(f"{RULE}\nRETURN TO HOSPITAL IMMEDIATELY IF\n{RULE}\n- FEVER\n")
    assert block(doc, "- FEVER").section_tag == SectionTag.WARNING_SIGNS
    assert [w.raw_quote for w in warning_signs(doc)] == ["FEVER"]


@pytest.mark.parametrize(
    ("heading", "tag"),
    [
        ("Return to hospital immediately if:", SectionTag.WARNING_SIGNS),
        ("Warning signs:", SectionTag.WARNING_SIGNS),
        ("Follow-up:", SectionTag.FOLLOW_UP),
        ("Discharge instructions:", SectionTag.DIET_ACTIVITY),
        ("Hospital course:", SectionTag.HOSPITAL_COURSE),
        ("Diagnosis:", SectionTag.DIAGNOSIS),
        ("Investigations:", SectionTag.UNCLASSIFIED),
    ],
)
def test_synonyms_map_to_our_sections(heading: str, tag: SectionTag) -> None:
    doc = ingest_text(f"{heading}\nSOME LINE\n")
    assert block(doc, "SOME LINE").section_tag == tag


def test_skipped_sections_keep_their_canonical_heading() -> None:
    doc = ingest_text("Investigations:\nHB 12\n")
    assert block(doc, "HB 12").heading == "INVESTIGATION"


def test_inline_text_after_a_known_heading_is_read() -> None:
    doc = ingest_text("Follow-up: REVIEW AFTER 5 DAYS IN SURGERY OPD.\n")
    [found] = follow_ups(doc)
    assert found.raw_quote == "REVIEW AFTER 5 DAYS IN SURGERY OPD."
    assert found.when_text == "AFTER 5 DAYS"
    doc = ingest_text("Return to hospital immediately if: FEVER. VOMITING.\n")
    assert [w.raw_quote for w in warning_signs(doc)] == ["FEVER. VOMITING."]


def test_a_name_is_matched_whole_never_by_part() -> None:
    """ "Medications before admission" is not the discharge list."""
    doc = ingest_text("Medications before admission:\nTAB. X 5 MG\n")
    assert block(doc, "TAB. X 5 MG").section_tag == SectionTag.UNCLASSIFIED
    doc = ingest_text("FOLLOW UP DETAIL :\nHISTORY OF FALL\n")
    assert block(doc, "HISTORY OF FALL").section_tag == SectionTag.FOLLOW_UP


@pytest.mark.parametrize(
    "line",
    [
        "- Fever:",  # a bullet
        "1. Fever:",  # a numbered item
        "PR: 90/MIN, BP: 130/80",  # a field with its value
        "TYPE 2 DIABETES MELLITUS",  # capitals alone: our template's body text
        "Patient name: FAKE0001",
        "SWELLING OF BOTH FEET OR SUDDEN WEIGHT GAIN OF MORE THAN 2 KG:",  # too long
    ],
)
def test_lines_that_are_not_headings(line: str) -> None:
    doc = ingest_text(f"Warning signs:\n{line}\n")
    assert block(doc, line).section_tag == SectionTag.WARNING_SIGNS
    assert UNKNOWN_HEADING not in block(doc, line).flags


def test_an_unknown_heading_is_flagged_and_keeps_the_section() -> None:
    """A sub-heading such as "Antibiotics:" must not end the medicine list."""
    doc = ingest_text(
        "Discharge medications:\nAntibiotics:\nTAB. X 5 MG\n"
        f"\n{RULE}\nTAKE HOME DRUGS\n{RULE}\nTAB. Y\n## Wound care\nKEEP DRY\n"
    )
    assert block(doc, "TAB. X 5 MG").section_tag == SectionTag.DISCHARGE_MEDS
    for line in ("Antibiotics:", "TAKE HOME DRUGS", "## Wound care"):
        assert UNKNOWN_HEADING in block(doc, line).flags, line
        assert block(doc, line).section_tag == SectionTag.DISCHARGE_MEDS


@pytest.mark.parametrize(
    "text",
    [
        "Room No. :\nFINAL DIAGNOSIS :\nX\n",  # the patient header: fields
        "FINAL DIAGNOSIS :\nX\nDoctor Incharge :\nHISTORY :\nY\n",  # empty field
        f"FINAL DIAGNOSIS :\n{RULE}\nSTABLE.\n{RULE}\n",  # a one-line body between rules
    ],
)
def test_fields_and_ruled_body_lines_are_not_unknown_headings(text: str) -> None:
    assert not [b for b in ingest_text(text).blocks if UNKNOWN_HEADING in b.flags]


def test_an_unknown_heading_is_not_copied_as_a_warning_sign() -> None:
    doc = ingest_text("Warning signs:\n- FEVER\nWound care:\n- KEEP IT DRY\n")
    assert [w.raw_quote for w in warning_signs(doc)] == ["FEVER", "KEEP IT DRY"]


def test_unknown_headings_are_named_for_the_doctor() -> None:
    doc = ingest_text("Warning signs:\n- FEVER\nWound care:\n- KEEP IT DRY\n")
    _, review = hybrid(doc, None)
    cid = block(doc, "Wound care:").clause_id
    assert (
        f"{cid} heading not recognised, its lines are read as the section above: Wound care:"
        in review
    )


# --- the Chunk 20 layouts --------------------------------------------------------


@pytest.mark.parametrize("layout", LAYOUTS)
def test_every_layout_finds_warning_signs_and_follow_ups(layout: str) -> None:
    for item in load_items():
        doc = ingest_text(render(item["summary_text"], layout))
        tags = {b.section_tag for b in doc.blocks}
        assert SectionTag.DISCHARGE_MEDS in tags, (item["id"], layout)
        assert not [b.raw_text for b in doc.blocks if UNKNOWN_HEADING in b.flags]
        warnings = flat(" ".join(w.raw_quote for w in warning_signs(doc)))
        for wanted in item["answer_key"]["warning_signs"]:
            assert flat(wanted) in warnings, (item["id"], layout, wanted)
        visits = flat(" ".join(f.raw_quote for f in follow_ups(doc)))
        for entry in item["answer_key"]["follow_ups"]:
            assert flat(entry["when"]) in visits, (item["id"], layout, entry)


def test_outside_sample_sections() -> None:
    [item] = json.loads(OUTSIDE.read_text(encoding="utf-8"))
    doc = ingest_text(item["summary_text"])
    key = item["answer_key"]
    assert [w.raw_quote for w in warning_signs(doc)] == key["warning_signs"]
    assert len(follow_ups(doc)) == len(key["follow_ups"])
    meds = [
        b.raw_text for b in doc.blocks if b.section_tag == SectionTag.DISCHARGE_MEDS
    ]
    assert meds[0] == "DISCHARGE MEDICATIONS" and "(do not take" in meds
    assert not any(line.startswith("Diet") for line in meds)
    assert not [b.raw_text for b in doc.blocks if UNKNOWN_HEADING in b.flags]
