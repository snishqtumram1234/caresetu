"""Chunk 10: the A4 fridge sheet shows every line, escaped, at 11pt or more.

Hindi text does not extract reliably from a WeasyPrint PDF (see
test_pdf_hindi_smoke.py), so Hindi content is checked in the HTML; drug names
stay in English letters and are checked in both PDFs.
"""

import dataclasses
import io
import re
from pathlib import Path

import pytest
from pypdf import PdfReader

from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import ingest_file
from caresetu.core.repair import Result, finish
from caresetu.core.schema import MedAction, WarningSign

try:
    from caresetu.core.fridge import TEMPLATE, sheet_html, sheet_pdf
except OSError as exc:  # Pango/HarfBuzz native libraries not installed
    pytest.skip(f"WeasyPrint native libraries missing: {exc}", allow_module_level=True)

FIXTURES = Path(__file__).parent / "fixtures"


def result(extra_warning: str | None = None) -> Result:
    doc = ingest_file(FIXTURES / "FAKE01_cardiac_diabetes.txt")
    plan, review = hybrid(doc, None)
    if extra_warning:
        plan.warning_signs.append(
            WarningSign(
                clause_id=plan.warning_signs[0].clause_id,
                raw_quote=extra_warning,
                trigger_condition=extra_warning,
            )
        )
    return finish(doc, plan, review, None)


def pdf_text(pdf: bytes) -> tuple[int, str]:
    reader = PdfReader(io.BytesIO(pdf))
    return len(reader.pages), "\n".join(p.extract_text() for p in reader.pages)


@pytest.mark.parametrize("lang", ["en", "hi"])
def test_every_medicine_name_is_on_the_sheet(lang: str) -> None:
    res = result()
    pages, text = pdf_text(sheet_pdf(res, lang))
    assert pages == 1
    flat = " ".join(text.split())
    for m in res.plan.medicines:
        assert " ".join(m.drug_name_source.split()) in flat, m.drug_name_source


def test_comparison_signs_are_escaped() -> None:
    res = result("RBS > 200")
    html = sheet_html(res, "en")
    assert "RBS &gt; 200" in html
    assert "RBS > 200" not in html
    assert "RBS > 200" in pdf_text(sheet_pdf(res, "en"))[1]


def test_hindi_sheet_has_hindi_lines_and_headings() -> None:
    res = result()
    html = sheet_html(res, "hi")
    assert "दवाइयाँ" in html
    assert "इनमें से कुछ भी दिखे तो तुरंत अस्पताल जाएं" in html
    hi_line = res.hindi["medicines"][0]["display"]["when"]  # type: ignore[index]
    assert hi_line in html


def test_long_plan_spills_onto_a_labelled_page_2() -> None:
    res = result()
    res.plan.medicines *= 12
    res.english["medicines"] = res.english["medicines"] * 12  # type: ignore[operator]
    pages, text = pdf_text(sheet_pdf(res, "en"))
    assert pages >= 2
    assert f"Page 2 of {pages}" in text


def test_no_font_is_smaller_than_11pt() -> None:
    css = TEMPLATE.read_text(encoding="utf-8")
    sizes = re.findall(r"font-size:\s*([0-9.]+)(\w+|%)", css)
    assert sizes
    for value, unit in sizes:
        assert unit == "pt", unit
        assert float(value) >= 11, value


def test_plan_that_needs_review_says_draft() -> None:
    res = result()
    assert res.needs_human_review
    assert "a doctor must check this sheet" in sheet_html(res, "en")
    assert "डॉक्टर इसे जाँचें" in sheet_html(res, "hi")


def test_checked_plan_has_no_draft_banner() -> None:
    res = dataclasses.replace(result(), review=[])
    assert "a doctor must check this sheet" not in sheet_html(res, "en")


def test_in_hospital_only_medicine_is_not_on_the_sheet() -> None:
    doc = ingest_file(FIXTURES / "FAKE01_cardiac_diabetes.txt")
    plan, review = hybrid(doc, None)
    name = plan.medicines[0].drug_name_source
    plan.medicines[0].med_action = MedAction.IN_HOSPITAL_ONLY
    res = finish(doc, plan, review, None)
    assert name not in sheet_html(res, "en")
    assert name not in sheet_html(res, "hi")


def test_free_text_is_shown_as_written_when_not_simplified() -> None:
    res = result()
    html = sheet_html(res, "en")
    for w in res.plan.warning_signs:
        assert w.trigger_condition.replace("<", "&lt;") in html


def test_time_of_day_boxes_follow_the_table() -> None:
    res = result()
    timing = res.plan.medicines[0].timing or ""
    given = {p.strip() for p in timing.split(",")}
    first = sheet_html(res, "hi").split('class="slots"')[1].split("</div>")[0]
    for slot, label in (
        ("Morning", "सुबह"),
        ("Noon", "दोपहर"),
        ("Evening", "शाम"),
        ("Night", "रात"),
    ):
        on = slot in given
        assert (f'class="slot on">{label}<' in first) is on, slot
        assert (f'class="slot">{label}<' in first) is not on, slot
    assert given & {"Morning", "Noon", "Evening", "Night"}


def test_only_when_needed_medicine_gets_no_boxes() -> None:
    res = result()
    sos = [m for m in res.plan.medicines if m.med_action == MedAction.PRN_SOS]
    assert sos and not sos[0].timing
    html = sheet_html(res, "en")
    assert html.count('class="slots"') == sum(1 for m in res.plan.medicines if m.timing)
