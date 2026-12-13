"""Chunk 16: the 7-day tick-box timetable. Boxes per day come from the frequency
code, labels and food words only from the table, days are greyed only after an
explicit duration or taper ends, and no clock time is ever written.

Real dev plans (rules only, no model) supply the cases.
"""

import io
import re
from typing import Any

import pytest
from pypdf import PdfReader

from caresetu.cli import ROOT, load_inputs, split_ids
from caresetu.core.hybrid import hybrid
from caresetu.core.repair import Result, finish
from caresetu.core.schema import MedAction

try:
    from caresetu.core.timetable import grid, timetable_html, timetable_pdf
except OSError as exc:  # Pango/HarfBuzz native libraries not installed
    pytest.skip(f"WeasyPrint native libraries missing: {exc}", allow_module_level=True)

DOCS = {
    doc_id: doc
    for path in sorted((ROOT / "synthetic").glob("batch_*.json"))
    for doc_id, doc in load_inputs(path)
    if doc_id in split_ids("dev")
}


def result(doc_id: str) -> Result:
    doc = DOCS[doc_id]
    plan, review = hybrid(doc, None)
    return finish(doc, plan, review, None)


def row(res: Result, name: str, lang: str = "en") -> dict[str, Any]:
    return next(r for r in grid(res, lang)["rows"] if name in r["brand"])


def boxes(r: dict[str, Any]) -> list[int]:
    return [len(d["boxes"]) for d in r["days"]]


def test_bd_gives_two_labelled_boxes_a_day_and_a_5_day_course_stops_on_day_6() -> None:
    r = row(result("FAKE0011"), "AUGMENTIN")
    assert boxes(r) == [2, 2, 2, 2, 2, 0, 0]
    assert [d["off"] for d in r["days"]] == [False] * 5 + [True, True]
    assert r["days"][0]["boxes"] == ["Morning", "Night"]
    assert r["food"] == "after food"


def test_tds_three_boxes_hs_one_at_night() -> None:
    res = result("FAKE0003")
    tds = row(res, "AUGMENTIN")
    assert tds["days"][0]["boxes"] == ["Morning", "Noon", "Evening"]
    assert boxes(tds) == [3] * 7  # a 7-day course fills the week
    assert row(res, "PREGABALIN")["days"][0]["boxes"] == ["Night"]


def test_hindi_labels_the_boxes_in_hindi() -> None:
    r = row(result("FAKE0011"), "AUGMENTIN", "hi")
    assert r["days"][0]["boxes"] == ["सुबह", "रात"]


def test_only_when_needed_has_no_boxes() -> None:
    r = row(result("FAKE0003"), "ZERODOL")
    assert boxes(r) == [0] * 7
    assert r["text"] == "Take only when needed"


def test_taper_shows_the_dose_each_day() -> None:
    r = row(result("FAKE0006"), "WYSOLONE")
    assert [d["dose"] for d in r["days"]] == ["30 mg"] * 3 + ["20 mg"] * 3 + ["10 mg"]
    assert boxes(r) == [1] * 7


def test_taper_that_ends_inside_the_week_greys_the_rest() -> None:
    r = row(result("FAKE0033"), "WYSOLONE")
    assert [d["dose"] for d in r["days"][:5]] == ["40 mg"] * 3 + ["20 mg"] * 2
    assert [d["off"] for d in r["days"]] == [False] * 5 + [True, True]


def test_taper_in_hindi() -> None:
    r = row(result("FAKE0033"), "WYSOLONE", "hi")
    assert r["days"][0]["dose"] == "40 मिलीग्राम"


def test_no_frequency_means_no_boxes_and_says_so() -> None:
    res = result("FAKE0011")
    m = next(m for m in res.plan.medicines if "AUGMENTIN" in m.drug_name_source)
    m.frequency_code, m.frequency_text, m.timing = None, None, None
    res = finish(DOCS["FAKE0011"], res.plan, [], None)
    r = row(res, "AUGMENTIN")
    assert boxes(r) == [0] * 7
    assert r["text"] == "Not specified in discharge summary"


def test_no_duration_keeps_every_day_and_says_how_long_is_not_written() -> None:
    res = result("FAKE0011")
    m = next(m for m in res.plan.medicines if "AUGMENTIN" in m.drug_name_source)
    m.duration_days, m.duration_text = None, None
    res = finish(DOCS["FAKE0011"], res.plan, [], None)
    r = row(res, "AUGMENTIN")
    assert boxes(r) == [2] * 7
    assert r["how_long"] == "Not specified in discharge summary"


def test_unclear_taper_is_not_split_by_day() -> None:
    res = result("FAKE0006")
    m = next(m for m in res.plan.medicines if "WYSOLONE" in m.drug_name_source)
    m.dose_quantity = "30 MG, THEN 20 MG X 3 DAYS"  # first phase has no day count
    r = row(res, "WYSOLONE")
    assert all(d["dose"] is None for d in r["days"])
    assert r["note_taper"]


def test_stop_medicine_is_listed_not_boxed() -> None:
    res = result("FAKE0011")
    m = next(m for m in res.plan.medicines if "AUGMENTIN" in m.drug_name_source)
    m.med_action = MedAction.STOP
    g = grid(res, "en")
    assert not any("AUGMENTIN" in r["brand"] for r in g["rows"])
    assert any("AUGMENTIN" in s for s in g["stop"])


CLOCK = re.compile(
    r"\b\d{1,2}(?::\d{2})?\s*(?:AM|PM|A\.M\.|P\.M\.)|\b\d{1,2}:\d{2}\b|बजे",
    re.IGNORECASE,
)


@pytest.mark.parametrize("doc_id", sorted(DOCS))
def test_every_dev_plan_has_every_home_medicine_and_no_clock_time(doc_id: str) -> None:
    res = result(doc_id)
    home = [
        m
        for m in res.plan.medicines
        if m.med_action
        not in (MedAction.IN_HOSPITAL_ONLY, MedAction.STOP, MedAction.HOLD)
    ]
    for lang in ("en", "hi"):
        g = grid(res, lang)
        assert len(g["rows"]) == len(home)
        html = timetable_html(res, lang)
        assert not CLOCK.search(html), (lang, CLOCK.search(html))
        for r in g["rows"]:
            assert len(r["days"]) == 7


@pytest.mark.parametrize("lang", ["en", "hi"])
def test_pdf_is_landscape_and_at_most_two_pages(lang: str) -> None:
    for doc_id in ("FAKE0003", "FAKE0006", "FAKE0018"):
        reader = PdfReader(io.BytesIO(timetable_pdf(result(doc_id), lang)))
        assert 1 <= len(reader.pages) <= 2, doc_id
        box = reader.pages[0].mediabox
        assert box.width > box.height


def test_follow_ups_are_listed_as_written() -> None:
    res = result("FAKE0011")
    lines = res.english["follow_ups"]
    assert lines and grid(res, "en")["follow_ups"] == lines
