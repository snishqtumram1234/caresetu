"""Chunk 10 prep: throwaway proof that WeasyPrint renders Hindi with the vendored font.

Shaping (conjuncts, reph, pre-base matras, nukta) was checked by eye on a
rendered PNG and is correct. Text extraction is NOT reliable for Hindi:
WeasyPrint's ToUnicode map is per glyph, so pypdf and pdfium both read back
e.g. "बंद" as "बिंद", "दर्द" as "ददई", "दिन" as "दन". Only clusters that
round-trip are asserted below; don't test Hindi PDF content by extraction.
"""

import html
import io
from pathlib import Path
from typing import cast

import pytest
from pypdf import PdfReader
from pypdf.generic import DictionaryObject

try:
    from weasyprint import HTML
except OSError as exc:  # Pango/HarfBuzz native libraries not installed
    pytest.skip(f"WeasyPrint native libraries missing: {exc}", allow_module_level=True)

FONTS = Path(__file__).resolve().parents[1] / "caresetu" / "fonts"

LINES = [
    "डॉक्टर से पूछे बिना यह दवाई बंद न करें",
    "Do not stop this medicine without asking your doctor.",
    "एस्पिरिन (Aspirin) 75 mg — दिन में दो बार, खाना खाने के बाद",
    "Aspirin 75 mg — twice a day, after food",
    "रक्षा, मूत्र, ज्ञान, चिकित्सक",
    "दर्द या सर्दी हो तो ज़्यादा पानी पिएँ, फ़ोन करें",
    "5 दिन, 10 ml, 08:00 बजे",
    "RBS > 200",
]


def sample_html() -> str:
    body = "\n".join(f"<p>{html.escape(line)}</p>" for line in LINES)
    return f"""<!DOCTYPE html>
<html lang="hi"><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 15mm; }}
@font-face {{ font-family: "Noto Sans Devanagari";
  src: url("{(FONTS / "NotoSansDevanagari-Regular.ttf").as_uri()}"); font-weight: 400; }}
@font-face {{ font-family: "Noto Sans Devanagari";
  src: url("{(FONTS / "NotoSansDevanagari-Bold.ttf").as_uri()}"); font-weight: 700; }}
body {{ font-family: "Noto Sans Devanagari", sans-serif; font-size: 12pt; }}
h1 {{ font-size: 16pt; }}
</style></head><body>
<h1>दवाई की जानकारी / Medicine sheet</h1>
{body}
</body></html>"""


def render_pdf() -> bytes:
    pdf: bytes | None = HTML(string=sample_html()).write_pdf()
    assert pdf is not None
    return pdf


def test_hindi_pdf_renders_with_vendored_font() -> None:
    pdf = render_pdf()
    assert pdf.startswith(b"%PDF")

    reader = PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) == 1
    page = reader.pages[0]

    text = page.extract_text()
    for expected in [
        "RBS > 200",
        "Aspirin 75 mg",
        "दवाई की जानकारी",
        "डॉक्टर से पूछे",
        "रक्षा, मूत्र, ज्ञान",
        "ज़्यादा पानी",
        "फ़ोन करें",
    ]:
        assert expected in text, expected

    resources = cast(DictionaryObject, page["/Resources"])
    fonts = cast(DictionaryObject, resources["/Font"].get_object())
    base_fonts = [str(cast(DictionaryObject, f.get_object())["/BaseFont"]) for f in fonts.values()]
    assert any("Noto-Sans-Devanagari" in name for name in base_fonts), base_fonts
