"""Chunk 10: the A4 fridge sheet shows every line, escaped, at 11pt or more.

Hindi text does not extract reliably from a WeasyPrint PDF (see
test_pdf_hindi_smoke.py), so Hindi content is checked in the HTML; drug names
stay in English letters and are checked in both PDFs.
"""

import dataclasses
import io
import re
from pathlib import Path
from typing import cast

import pytest
from pypdf import PdfReader

from caresetu.core import english, hindi_phrases
from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import ingest_file
from caresetu.core.repair import Result, finish
from caresetu.core.schema import Frequency, MedAction, WarningSign

try:
    from caresetu.core.fridge import LABELS, PREFIX, TEMPLATE, sheet_html, sheet_pdf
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
    for m in res.plan.medicines:  # "TAB." becomes the form word under the name
        for word in PREFIX.sub("", m.drug_name_source).split():
            assert word in flat, m.drug_name_source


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
    assert "तुरंत अस्पताल जाएँ अगर" in html
    hi_line = res.hindi["medicines"][0]["display"]["how_long"]  # type: ignore[index]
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


def rows(html: str) -> list[str]:
    return html.split("<tbody>")[1].split("</tbody>")[0].split("<tr>")[1:]


def test_ticks_follow_the_table() -> None:
    res = result()
    for m, row in zip(res.plan.medicines, rows(sheet_html(res, "hi")), strict=True):
        given = {p.strip() for p in (m.timing or "").split(",")}
        ticks = re.findall(r'<td class="tick"[^>]*>(✓)?</td>', row)
        if given & {"Morning", "Noon", "Evening", "Night"}:
            on = [
                "Morning" in given,
                "Noon" in given,
                "Evening" in given,
                "Night" in given,
            ]
            assert [t == "✓" for t in ticks] == on, m.drug_name_source
        else:  # no time of day given: one merged cell with the words, no ticks
            assert ticks == [] and 'colspan="4"' in row, m.drug_name_source


def test_only_when_needed_says_so_instead_of_ticks() -> None:
    res = result()
    html = sheet_html(res, "en")
    sos = [r for r in rows(html) if "Take only when needed" in r]
    assert len(sos) == 1 and "✓" not in sos[0]


def test_every_line_of_every_medicine_is_on_the_sheet() -> None:
    res = result()
    for lang in ("en", "hi"):
        html = sheet_html(res, lang)
        if lang == "en":
            lines = cast(list[dict[str, str]], res.english["medicines"])
        else:
            hindi = cast(list[dict[str, dict[str, str]]], res.hindi["medicines"])
            lines = [m["display"] for m in hindi]
        notes = (*english.MG_ONLY.values(), *hindi_phrases.MG_ONLY_HI.values())
        for line in lines:
            for key in ("how_much", "how_long", "note"):
                text = line[key]
                for note in notes:  # shown as "*" and once under the table
                    if text.endswith(" " + note):
                        text = text[: -len(note) - 1] + "&nbsp;*"
                        assert LABELS[lang]["not_written"] in html
                assert text.replace("<", "&lt;") in html, (lang, key, line[key])


def test_frequency_is_written_when_ticks_do_not_say_it() -> None:
    res = result()
    m = res.plan.medicines[0]
    m.frequency_code, m.timing = Frequency.BD, "Morning"  # twice a day, one tick
    row = rows(sheet_html(res, "en"))[0]
    assert "twice daily" in row


def test_frequency_is_not_repeated_when_ticks_say_it() -> None:
    res = result()
    m = res.plan.medicines[0]
    m.frequency_code, m.timing = Frequency.BD, "Morning, Night"
    row = rows(sheet_html(res, "en"))[0]
    assert "twice daily" not in row and row.count("✓") == 2


def test_stop_medicine_goes_in_the_stop_list() -> None:
    doc = ingest_file(FIXTURES / "FAKE01_cardiac_diabetes.txt")
    plan, review = hybrid(doc, None)
    name = plan.medicines[0].drug_name_source
    plan.medicines[0].med_action = MedAction.STOP
    res = finish(doc, plan, review, None)
    html = sheet_html(res, "en")
    stop = html.split('<div class="stop">')[1].split("</div>")[0]
    assert "Stop taking this medicine" in stop and name in stop
    assert all(name not in r for r in rows(html))
