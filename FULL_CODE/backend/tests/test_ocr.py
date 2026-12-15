"""Chunk 33: a scanned PDF page (an image, no text) is read by Tesseract OCR.
Every medicine read from a scan is named for a doctor to check against the
scan; a line with a word OCR is unsure of is flagged."""

from pathlib import Path

import pytest

from caresetu.core.hybrid import NUMBER_GAP, SCANNED, hybrid
from caresetu.core.ingest import (
    OCR,
    OCR_UNSURE,
    _tsv_pieces,
    ingest_pdf,
    ingest_text,
    tesseract,
)
from caresetu.core.rules import table_medicines
from caresetu.core.schema import Frequency, Subject

SET = Path(__file__).resolve().parents[2] / "testdata" / "synthetic" / "summaries"
needs_tesseract = pytest.mark.skipif(tesseract() is None, reason="no Tesseract")

ROWS = [
    "level page_num block_num par_num line_num word_num left top width height conf text",
    "1 1 0 0 0 0 0 0 2480 3508 -1 -",
    "5 1 1 1 1 1 300 600 120 40 96.1 1)",
    "5 1 1 1 1 2 450 600 130 40 95.0 Tab.",
    "5 1 1 1 1 3 600 600 200 40 61.5 Shelcal",
    "5 1 1 1 2 1 300 700 120 40 93.0 2)",
    "5 1 1 1 2 2 450 700 130 42 91.0 Tab.",
]
# Tesseract TSV: tab-separated; the page row has no text.
TSV = "\n".join(
    r.replace(" ", "\t").removesuffix("\t-") + ("\t" if r.endswith("-") else "")
    for r in ROWS
)


def test_tsv_words_become_one_piece_per_line_in_pdf_points() -> None:
    pieces, unsure = _tsv_pieces(TSV, scale=72 / 300)
    assert [p[3] for p in pieces] == ["1) Tab. Shelcal", "2) Tab."]
    x0, y0, y1, _ = pieces[0]
    assert (x0, y0, y1) == pytest.approx((72.0, 144.0, 153.6))
    assert unsure == {"Shelcal"}


@needs_tesseract
def test_a_scanned_pdf_is_read_and_every_medicine_is_named_for_checking() -> None:
    doc = ingest_pdf(SET / "CS-0010_maternity.pdf")
    found, review = table_medicines(doc)
    assert [m.drug_name_source for m in found] == [
        "Tab. Shelcal 500",
        "Tab. Orofer XT",
        "Tab. Meftal Spas",
        "D-Vion Drops",
    ]
    shelcal = found[0]
    assert (shelcal.dose_quantity, shelcal.frequency_code) == ("1 tab", Frequency.BD)
    assert found[-1].patient_subject == Subject.BABY
    rows = [b for b in doc.blocks if b.row_cells]
    assert all(OCR in b.flags for b in rows)
    for m in found:
        assert any(m.drug_name_source in n and "scan" in n for n in review)


@needs_tesseract
def test_a_pdf_with_text_is_never_ocrd() -> None:
    # the top-level data/ folder (gitignored), next to FULL_CODE/
    sample = next((SET.parents[3] / "data").rglob("*.pdf"), None)
    if sample is None:
        pytest.skip("no sample PDF")
    doc = ingest_pdf(sample)
    assert not [b for b in doc.blocks if OCR in b.flags or OCR_UNSURE in b.flags]


def test_a_gap_in_the_medicine_numbers_is_named() -> None:
    """OCR (or a cut page) can lose a whole line: "2)" with no "1)"."""
    doc = ingest_text(
        "Discharge medications:\nSTEROIDS\n2) Syp. Ascoril LS 10 ml TID x 5 days\n"
        "4) Tab. Azee 500 1 tab OD x 3 days\n"
        "Stop the following:\n1) Tab. Voveran 50\n"
    )
    _, review = hybrid(doc, None)
    gap = f"{NUMBER_GAP} 1, 3 under 'Discharge medications:': a medicine may be "
    assert [n for n in review if n.startswith(NUMBER_GAP)] == [
        gap + "missing, check the summary"
    ]


def test_numbers_in_order_have_no_gap_note() -> None:
    doc = ingest_text(
        "Discharge medications:\n1) Tab. Pan 40 1 tab OD\n2) Tab. Dolo 650 1 tab SOS\n"
        "Baby's medicines:\n1) D-Vion Drops 1 ml OD\n"
    )
    _, review = hybrid(doc, None)
    assert not [n for n in review if n.startswith(NUMBER_GAP)]


@needs_tesseract
def test_a_scanned_summary_says_so_once() -> None:
    _, review = hybrid(ingest_pdf(SET / "CS-0010_maternity.pdf"), None)
    note = f"{SCANNED}: OCR can lose or misread a line; compare the whole medicine "
    assert [n for n in review if n.startswith(SCANNED)] == [note + "list with the scan"]
