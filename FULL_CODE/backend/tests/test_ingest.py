import json
from pathlib import Path

import pytest

from caresetu.core.ingest import (
    LAYOUT_UNCERTAIN,
    Block,
    Document,
    SectionTag,
    ingest_file,
    ingest_text,
)

ROOT = Path(__file__).resolve().parents[2]
# The sample PDFs live in the top-level data/ folder (gitignored): skipped without it.
SAMPLES = ROOT.parent / "data" / "Discharge Summary Sample"
FIXTURES = Path(__file__).parent / "fixtures"
SYNTHETIC = sorted((ROOT / "synthetic").glob("batch_*.json"))


def synthetic_summaries() -> list[tuple[str, str, str]]:
    out = []
    for path in SYNTHETIC:
        for item in json.loads(path.read_text(encoding="utf-8")):
            out.append((item["id"], item["domain"], item["summary_text"]))
    return out


def check_ledger(doc: Document) -> None:
    """Offsets are exact, ids run CL001.. and nothing but whitespace is left out."""
    assert doc.blocks
    covered = [False] * len(doc.text)
    prev_end = 0
    for i, block in enumerate(doc.blocks, start=1):
        assert block.clause_id == f"CL{i:03d}"
        assert doc.text[block.start : block.end] == block.raw_text
        assert block.raw_text and block.raw_text == block.raw_text.strip()
        assert block.start >= prev_end
        prev_end = block.end
        for k in range(block.start, block.end):
            covered[k] = True
    left_out = "".join(c for c, cov in zip(doc.text, covered, strict=True) if not cov)
    assert left_out.strip() == ""


def find(doc: Document, needle: str) -> Block:
    hits = [b for b in doc.blocks if needle in b.raw_text]
    assert len(hits) == 1, (needle, [b.raw_text for b in hits])
    return hits[0]


def med_rows(doc: Document) -> list[Block]:
    return [
        b for b in doc.blocks if b.row_cells is not None and b.row_cells.get("sr_no")
    ]


def all_cell_values(doc: Document) -> list[str]:
    values = []
    for b in doc.blocks:
        for cells in (b.row_cells, b.row_cells_shifted):
            if cells:
                values += [v for v in cells.values() if v]
    return values


# --- every input we have: the ledger holds ---------------------------------


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.txt")), ids=lambda p: p.name)
def test_ledger_fake_fixtures(path: Path) -> None:
    check_ledger(ingest_file(path))


@pytest.mark.parametrize("item", synthetic_summaries(), ids=lambda x: x[0])
def test_ledger_synthetic(item: tuple[str, str, str]) -> None:
    doc = ingest_text(item[2])
    check_ledger(doc)
    # every table row becomes one block with all its cells
    rows = med_rows(doc)
    assert rows
    for row in rows:
        assert row.section_tag == SectionTag.DISCHARGE_MEDS
        assert row.row_cells is not None and row.row_cells["name"]


def test_synthetic_covers_all_five_domains() -> None:
    assert len({domain for _, domain, _ in synthetic_summaries()}) == 5


@pytest.mark.parametrize("path", sorted(SAMPLES.glob("*.pdf")), ids=lambda p: p.name)
def test_ledger_real_pdfs(path: Path) -> None:
    doc = ingest_file(path)
    check_ledger(doc)
    assert all(b.page is not None for b in doc.blocks)


# --- section tags -------------------------------------------------------------


def test_section_tags_fake01() -> None:
    doc = ingest_file(FIXTURES / "FAKE01_cardiac_diabetes.txt")
    assert find(doc, "NSTEMI").section_tag == SectionTag.DIAGNOSIS
    assert find(doc, "INJ.   HEPARIN").section_tag == SectionTag.HOSPITAL_COURSE
    assert find(doc, "LOW SALT").section_tag == SectionTag.DIET_ACTIVITY
    assert find(doc, "FOLLOW UP IN CARDIOLOGY").section_tag == SectionTag.FOLLOW_UP
    assert find(doc, "NOT RELIEVED BY").section_tag == SectionTag.WARNING_SIGNS
    assert find(doc, "TAB. CLOPIDOGREL   ").section_tag == SectionTag.DISCHARGE_MEDS
    history = find(doc, "SINCE 6 YEARS")
    assert history.section_tag == SectionTag.UNCLASSIFIED
    assert history.heading == "HISTORY"
    marker = doc.blocks[0]
    assert marker.raw_text.startswith("##### FAKE")
    assert marker.section_tag == SectionTag.UNCLASSIFIED and marker.heading is None


def test_text_without_headings_is_unclassified() -> None:
    doc = ingest_text("TAKE REST\nDRINK WATER\n\nCOME BACK IF FEVER\n")
    check_ledger(doc)
    assert [b.raw_text for b in doc.blocks] == [
        "TAKE REST",
        "DRINK WATER",
        "COME BACK IF FEVER",
    ]
    assert {b.section_tag for b in doc.blocks} == {SectionTag.UNCLASSIFIED}


def test_word_starting_with_heading_is_not_a_heading() -> None:
    doc = ingest_text("FOLLOW UP DETAIL :\nHISTORY OF FALL\n")
    assert find(doc, "HISTORY OF FALL").section_tag == SectionTag.FOLLOW_UP


def test_one_block_per_line_offsets_with_crlf() -> None:
    text = "ADVISE ON DISCHARGE :\r\n  SOFT DIET  \r\nWALK DAILY"
    doc = ingest_text(text)
    check_ledger(doc)
    assert [b.raw_text for b in doc.blocks] == [
        "ADVISE ON DISCHARGE :",
        "SOFT DIET",
        "WALK DAILY",
    ]


# --- tables from text ---------------------------------------------------------


def test_space_aligned_table_keeps_empty_cells() -> None:
    doc = ingest_file(FIXTURES / "FAKE01_cardiac_diabetes.txt")
    rows = med_rows(doc)
    assert len(rows) == 7
    assert rows[0].row_cells == {
        "sr_no": "1",
        "name": "TAB. ECOSPRIN AV",
        "dose": "75/20 MG",
        "frequency": "ONCE A DAY",
        "morning": "No",
        "noon": "No",
        "evening": "No",
        "night": "Yes",
        "days": "30",
    }
    ramipril = rows[6].row_cells
    assert ramipril is not None
    assert ramipril["name"] == "TAB. RAMIPRIL"
    assert ramipril["frequency"] is None
    assert ramipril["days"] == "30"


def test_space_aligned_table_missing_dose_and_days() -> None:
    copd = med_rows(ingest_file(FIXTURES / "FAKE03_respiratory_copd.txt"))
    assert copd[3].row_cells is not None
    assert copd[3].row_cells["name"] == "TAB. MONTELUKAST"
    assert copd[3].row_cells["dose"] is None
    lscs = med_rows(ingest_file(FIXTURES / "FAKE02_maternity_lscs.txt"))
    assert lscs[2].row_cells is not None
    assert lscs[2].row_cells["name"] == "TAB. OROFER XT"
    assert lscs[2].row_cells["days"] is None


def test_pipe_table() -> None:
    _, _, text = synthetic_summaries()[0]
    rows = med_rows(ingest_text(text))
    assert rows[0].row_cells is not None
    assert rows[0].row_cells["name"] == "INJ. INSULIN GLARGINE (LANTUS)"
    assert rows[0].row_cells["dose"] == "16 UNITS"
    assert rows[0].row_cells["frequency"] == "ONCE A DAY (AT NIGHT)"
    assert rows[0].row_cells["night"] == "YES"


# --- tables from the real PDFs (docs/phase0.md section 5) ----------------------


def pdf(name: str) -> Document:
    if not SAMPLES.exists():
        pytest.skip("data/ not present")
    return ingest_file(SAMPLES / f"{name}.pdf")


def test_pa01_wrapped_cell_is_flagged_and_never_completed() -> None:
    doc = pdf("PA01")
    rows = med_rows(doc)
    assert [r.row_cells["name"] for r in rows if r.row_cells] == [
        "TAB. AUGMENTIN",
        "TAB. LANZOL JUNIOR",
        "TAB. ZERODOL SP",
        "TAB. TAMSULOSIN",
        "TAB. DROTIN",
    ]
    assert all(r.page == 3 for r in rows)
    # as drawn in the PDF
    drawn = [r.row_cells["frequency"] for r in rows if r.row_cells]
    assert drawn == [
        "TWICE A DAY",
        "ONCE A  DAY BEFORE",
        "B",
        "TWICE A DAY",
        "ONCE A DAY",
    ]
    # wrapped line read as a continuation, later rows moved up one
    shifted = [
        r.row_cells_shifted["frequency"] for r in rows[1:] if r.row_cells_shifted
    ]
    assert shifted == [
        "ONCE A  DAY BEFORE B",
        "TWICE A DAY",
        "ONCE A DAY",
        "TWICE A DAY",
    ]
    assert LAYOUT_UNCERTAIN not in rows[0].flags
    assert rows[0].row_cells_shifted is None
    assert all(LAYOUT_UNCERTAIN in r.flags for r in rows[1:])
    # the orphan line below the last row is kept, flagged, in the medicine section
    orphan = doc.blocks[doc.blocks.index(rows[-1]) + 1]
    assert (
        orphan.row_cells is not None and orphan.row_cells["frequency"] == "TWICE A DAY"
    )
    assert LAYOUT_UNCERTAIN in orphan.flags
    assert orphan.section_tag == SectionTag.DISCHARGE_MEDS
    assert not any("BREAKFAST" in v for v in all_cell_values(doc))


def test_pa10_wrapped_cell_is_flagged_and_never_completed() -> None:
    doc = pdf("PA10")
    rows = med_rows(doc)
    assert len(rows) == 6
    assert rows[3].row_cells is not None and rows[3].row_cells["frequency"] == "MEA"
    assert rows[2].row_cells_shifted is not None
    assert rows[2].row_cells_shifted["frequency"] == "TWICE A DAY WITH MEA"
    assert rows[5].row_cells_shifted is not None
    assert rows[5].row_cells_shifted["frequency"] == "ONCE A DAY"
    assert [LAYOUT_UNCERTAIN in r.flags for r in rows] == [
        False,
        False,
        True,
        True,
        True,
        True,
    ]
    assert not any("MEAL" in v for v in all_cell_values(doc))
    # the page footer under the table is not read as a cell
    footer = find(doc, "Page 3 of 4")
    assert footer.row_cells is None


def test_pa02_empty_cells_stay_in_their_row() -> None:
    rows = med_rows(pdf("PA02"))
    assert len(rows) == 7
    cells = [r.row_cells for r in rows]
    assert cells[0] == {
        "sr_no": "1",
        "name": "PCM",
        "dose": None,
        "frequency": None,
        "morning": "No",
        "noon": "No",
        "evening": "No",
        "night": "No",
        "days": "0",
    }
    assert cells[2] is not None and cells[2]["frequency"] == "SOS"
    assert cells[4] is not None and cells[4]["dose"] == "0"
    assert cells[6] is not None
    assert cells[6]["name"] == "Q CHAMP LC"
    assert (
        cells[6]["dose"],
        cells[6]["frequency"],
        cells[6]["morning"],
        cells[6]["days"],
    ) == (
        None,
        None,
        "Yes",
        "7",
    )
    assert not any(r.flags for r in rows)


def test_pa04_empty_frequency_rows() -> None:
    rows = med_rows(pdf("PA04"))
    assert len(rows) == 6
    assert rows[0].row_cells is not None
    assert (rows[0].row_cells["name"], rows[0].row_cells["dose"]) == ("TAB PANTOP", "0")
    assert [r.row_cells["frequency"] for r in rows if r.row_cells] == [
        None,
        None,
        None,
        None,
        None,
        "TWICE A DAY",
    ]


def test_pa08_has_no_medicine_table() -> None:
    doc = pdf("PA08")
    assert med_rows(doc) == []
    assert not any(b.section_tag == SectionTag.DISCHARGE_MEDS for b in doc.blocks)


def test_pdf_section_tags_and_page_titles() -> None:
    doc = pdf("PA01")
    diagnosis = [b for b in doc.blocks if b.raw_text == "RIGHT GLUTEAL ABSCESS"]
    assert [b.section_tag for b in diagnosis] == [SectionTag.DIAGNOSIS]
    assert find(doc, "DIAGNOSIS - RIGHT").section_tag == SectionTag.HOSPITAL_COURSE
    assert find(doc, "HIGH PROTEIN DIET").section_tag == SectionTag.DIET_ACTIVITY
    assert find(doc, "FOLLOW UP AFTER 5 DAYS").section_tag == SectionTag.FOLLOW_UP
    assert find(doc, "PUS DISCHARGE").section_tag == SectionTag.WARNING_SIGNS
    titles = [b for b in doc.blocks if b.raw_text == "Discharge Summary"]
    assert [t.page for t in titles] == [1, 2, 3]
    assert all(
        t.section_tag == SectionTag.UNCLASSIFIED and t.heading is None for t in titles
    )


def test_unsupported_file_type(tmp_path: Path) -> None:
    path = tmp_path / "summary.docx"
    path.write_bytes(b"")
    with pytest.raises(ValueError):
        ingest_file(path)
