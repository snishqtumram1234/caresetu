"""Chunk 31: a drug named in the summary but missing from the plan is named in
a review note, whatever the layout."""

from pathlib import Path

from caresetu.core.drug_names import DRUG_NOTE, Names, load_names, unplanned_drugs
from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import ingest_text

TABLE = """brand,generic,strength,dose_form,route
Pan 40,Pantoprazole,40 mg,Tablet,Oral
Ecosprin AV 75/20,Aspirin,75 mg,Capsule,Oral
Ecosprin AV 75/20,Atorvastatin,20 mg,Capsule,Oral
Dolo 650,Paracetamol,650 mg,Tablet,Oral
Ultracet,Tramadol,37.5 mg,Tablet,Oral
Ultracet,Paracetamol,325 mg,Tablet,Oral
Orofer XT,Ferrous ascorbate,100 mg,Tablet,Oral
Glycomet,Metformin,500 mg,Tablet,Oral
Glycomet-GP 1,Glimepiride,1 mg,Tablet,Oral
"""


def _names(tmp_path: Path) -> Names:
    path = tmp_path / "drug_table.csv"
    path.write_text(TABLE, encoding="utf-8")
    return load_names(path)


def test_load_names_keeps_brand_without_strength(tmp_path: Path) -> None:
    names = _names(tmp_path)
    assert names["PAN"] == {"PAN", "PANTOPRAZOLE"}
    assert names["ECOSPRIN AV"] == {"ECOSPRIN AV", "ASPIRIN", "ATORVASTATIN"}
    # A generic belongs to every brand that holds it.
    assert names["PARACETAMOL"] == {"PARACETAMOL", "DOLO", "ULTRACET", "TRAMADOL"}
    assert names.brands == {
        "PAN", "ECOSPRIN AV", "DOLO", "ULTRACET", "OROFER XT", "GLYCOMET",
        "GLYCOMET-GP",
    }  # fmt: skip


def test_a_name_inside_a_longer_one_is_not_named_again(tmp_path: Path) -> None:
    doc = ingest_text("Advice:\n- Tab. Glycomet-GP 1 OD, then Tab. Glycomet BD\n")
    [note] = unplanned_drugs(doc, [], _names(tmp_path))
    assert "not in the plan: Glycomet-GP, Glycomet;" in note


def test_a_generic_before_a_brand_does_not_hide_it(tmp_path: Path) -> None:
    doc = ingest_text("Advice:\n- Paracetamol only, and Ultracet if needed\n")
    [note] = unplanned_drugs(doc, [], _names(tmp_path))
    assert "Paracetamol, Ultracet;" in note


def test_a_drug_in_a_sentence_is_named(tmp_path: Path) -> None:
    doc = ingest_text(
        "DISCHARGE MEDICATIONS:\n"
        "Take Tab. Pan 40 1 tab OD. Tab. Orofer XT 1 tab OD PC x 3 months.\n"
    )
    [note] = unplanned_drugs(doc, [], _names(tmp_path))
    assert note.startswith("CL002 " + DRUG_NOTE)
    assert "Pan, Orofer XT" in note


def test_a_drug_in_the_plan_is_not_named(tmp_path: Path) -> None:
    doc = ingest_text("ADVICE ON DISCHARGE MEDICINE:\n1. Tab. Pan 40 1 tab OD\n")
    assert unplanned_drugs(doc, ["Tab. Pan 40"], _names(tmp_path)) == []


def test_a_generic_counts_as_its_brand(tmp_path: Path) -> None:
    doc = ingest_text("Advice:\n- Continue Pantoprazole as before\n")
    assert unplanned_drugs(doc, ["Tab. Pan 40"], _names(tmp_path)) == []
    [note] = unplanned_drugs(doc, ["Tab. Dolo 650"], _names(tmp_path))
    assert "Pantoprazole" in note


def test_generics_in_brackets_after_their_brand_are_not_named_twice(
    tmp_path: Path,
) -> None:
    doc = ingest_text(
        "Medications:\n- Cap. Ecosprin AV 75/20 (Aspirin + Atorvastatin)\n"
    )
    [note] = unplanned_drugs(doc, [], _names(tmp_path))
    assert note.endswith("not in the plan: Ecosprin AV; check the line: "
                         "- Cap. Ecosprin AV 75/20 (Aspirin + Atorvastatin)")  # fmt: skip


def test_hospital_drugs_are_not_named(tmp_path: Path) -> None:
    doc = ingest_text(
        "HOSPITAL COURSE:\nTreated with Tab. Dolo 650 and Inj. Pan 40.\n"
        "Advice:\n- Inj. Paracetamol 1 g IV given in casualty\n"
        "- Received Ultracet in the ward\n"
        "Allergies: Aspirin\n"
    )
    assert unplanned_drugs(doc, [], _names(tmp_path)) == []


def test_whole_words_only(tmp_path: Path) -> None:
    doc = ingest_text("Advice:\n- Use a non-stick pan; Panadol is a different drug\n")
    assert unplanned_drugs(doc, [], _names(tmp_path)) == []


def test_hybrid_adds_the_note() -> None:
    """With the drug table in the repo (testdata, until the official one)."""
    doc = ingest_text(
        "DISCHARGE MEDICATIONS:\n"
        "Take Tab. Meftal Spas 1 tab SOS. Tab. Shelcal 500 1 tab OD PC x 3 months.\n"
    )
    _, review = hybrid(doc, None)
    assert any(DRUG_NOTE in n and "Meftal Spas, Shelcal" in n for n in review)
