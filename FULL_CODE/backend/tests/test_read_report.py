"""Chunk 23: a read report per summary, and every line in the medicine section
that the code did not read is flagged on its own line for the doctor."""

import json
from pathlib import Path

import pytest

from caresetu.cli import main
from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import NOT_READ, ingest_pdf, ingest_text
from caresetu.core.report import read_report
from caresetu.layouts import LAYOUTS, load_items, render

from .test_med_shapes import HEADER, SPACE_TABLE, at

ROOT = Path(__file__).resolve().parents[2]
# The sample PDFs live in the top-level data/ folder (gitignored): skipped without it.
SAMPLES = sorted((ROOT.parent / "data" / "Discharge Summary Sample").glob("*.pdf"))
needs_samples = pytest.mark.skipif(not SAMPLES, reason="data/ not present")
FIXTURES = sorted((ROOT / "backend" / "tests" / "fixtures").glob("*.txt"))


def not_read(text: str) -> list[str]:
    return [b.raw_text for b in ingest_text(text).blocks if NOT_READ in b.flags]


def named(text: str) -> list[str]:
    """The review notes about lines the code did not read."""
    _, review = hybrid(ingest_text(text), None)
    return [n for n in review if "not read by code" in n]


MARKDOWN = (
    "## Discharge medications\n\n"
    "| # | Medicine | Dose | Frequency | Days |\n"
    "|---|---|---|---|---|\n"
    "| 1 | TAB. AMLODIPINE 5 MG | 1 TAB | OD | 30 |\n"
)
LIST = "Discharge medications:\n1. Amlodipine - 5 mg - OD - 30 days\n"


# --- lines the code did not read are flagged ----------------------------------


@pytest.mark.parametrize(
    ("text", "line"),
    [
        # A sentence under the heading.
        (LIST + "Continue all home medicines as before.\n", "Continue all home"),
        (MARKDOWN + "Stop Ecosprin till review.\n", "Stop Ecosprin"),
        (SPACE_TABLE + "\nStop Ecosprin till review.\n", "Stop Ecosprin"),
        # Medicines written on the heading's own line.
        (
            "Discharge medications: Take Amlodipine 5 mg once daily.\n",
            "Take Amlodipine",
        ),
        # A wrapped line after a blank line is joined to no row.
        (SPACE_TABLE + "\n\n" + at((43, "(AFTER FOOD)")) + "\n", "(AFTER FOOD)"),
        # A "|" line that is neither a row nor a label line.
        (MARKDOWN + "| Note: bring all medicines to the next visit |\n", "| Note:"),
    ],
)
def test_a_line_the_code_did_not_read_is_flagged_and_named(
    text: str, line: str
) -> None:
    [flagged] = not_read(text)
    assert line in flagged
    [note] = named(text)
    assert line in note


def test_wrapped_lines_above_the_first_row_are_flagged() -> None:
    """Their text is in no cell: the rows are unclear and the lines unread."""
    text = "\n".join(
        [
            "DISCHARGE MEDICATIONS",
            HEADER,
            at((5, "TAB. AUGMENTIN 625 DUO")),
            at((0, "1"), (5, "(AMOXICILLIN +"), (31, "1 TAB"), (43, "TDS")),
            at((5, "CLAVULANIC ACID)")),
        ]
    )
    assert not_read(text) == ["TAB. AUGMENTIN 625 DUO", "CLAVULANIC ACID)"]


def test_a_note_line_does_not_replace_the_pipe_labels() -> None:
    text = MARKDOWN + "| Note: after food |\n| 2 | TAB. PAN 40 | 1 TAB | OD | 30 |\n"
    plan, _ = hybrid(ingest_text(text), None)
    assert [m.drug_name_source for m in plan.medicines] == [
        "TAB. AMLODIPINE 5 MG",
        "TAB. PAN 40",
    ]


@pytest.mark.parametrize(
    "text",
    [
        MARKDOWN,
        LIST,
        SPACE_TABLE,  # labels, a dashed rule, rows and joined wrapped lines
        "ADVICE ON DISCHARGE MEDICINE   Dose   Frequency   Days\n",
    ],
)
def test_lines_the_code_read_are_not_flagged(text: str) -> None:
    assert not_read(text) == []


@needs_samples
def test_template_samples_and_fixtures_have_no_unread_lines() -> None:
    docs = [ingest_text(i["summary_text"]) for i in load_items()]
    docs += [ingest_pdf(p) for p in SAMPLES]
    docs += [ingest_text(p.read_text(encoding="utf-8")) for p in FIXTURES]
    assert len(docs) == 50 + 10 + 3
    for doc in docs:
        assert not [b.clause_id for b in doc.blocks if NOT_READ in b.flags]


@pytest.mark.parametrize("layout", LAYOUTS)
def test_every_unread_line_in_a_layout_is_named(layout: str) -> None:
    for item in load_items():
        doc = ingest_text(render(item["summary_text"], layout))
        _, review = hybrid(doc, None)
        for b in doc.blocks:
            if NOT_READ in b.flags:
                assert any(n.startswith(f"{b.clause_id} ") for n in review)


# --- the read report ------------------------------------------------------------


def test_read_report() -> None:
    text = (
        "Diagnosis: Hypertension\n\n"
        + "Antibiotics:\nnone\n\n"
        + MARKDOWN
        + "Stop Ecosprin till review.\n\n"
        + "Follow up: OPD after 7 days\n"
    )
    doc = ingest_text(text)
    plan, _ = hybrid(doc, None)
    report = read_report(doc, plan)
    assert [s["heading"] for s in report["sections"]] == [
        "FINAL DIAGNOSIS",
        "ADVICE ON DISCHARGE MEDICINE",
        "FOLLOW UP DETAIL",
    ]
    assert [h["text"] for h in report["unknown_headings"]] == ["Antibiotics:"]
    assert [(m["name"], m["read_from"]) for m in report["medicines"]] == [
        ("TAB. AMLODIPINE 5 MG", "pipe table")
    ]
    assert [line["text"] for line in report["not_read"]] == [
        "Stop Ecosprin till review."
    ]


@pytest.mark.parametrize(
    ("text", "shape"),
    [
        (MARKDOWN, "pipe table"),
        (SPACE_TABLE, "space table"),
        (LIST, "list"),
    ],
)
def test_report_says_where_medicines_came_from(text: str, shape: str) -> None:
    doc = ingest_text(text)
    plan, _ = hybrid(doc, None)
    assert {m["read_from"] for m in read_report(doc, plan)["medicines"]} == {shape}


@needs_samples
def test_report_for_a_pdf() -> None:
    doc = ingest_pdf(SAMPLES[0])
    plan, _ = hybrid(doc, None)
    report = read_report(doc, plan)
    assert {m["read_from"] for m in report["medicines"]} == {"PDF table"}
    assert report["not_read"] == []


def test_cli_writes_the_report(tmp_path: Path) -> None:
    source = tmp_path / "in"
    source.mkdir()
    (source / "A1.txt").write_text(MARKDOWN + "Stop Ecosprin till review.\n")
    out = tmp_path / "out"
    main(["run", "--input", str(source), "--no-llm", "--out", str(out)])
    report = json.loads((out / "A1.report.json").read_text(encoding="utf-8"))
    assert [line["text"] for line in report["not_read"]] == [
        "Stop Ecosprin till review."
    ]
