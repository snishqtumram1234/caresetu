"""The A4 fridge sheet: one printable page per language (HTML -> WeasyPrint).

It shows only what the earlier stages made and checked: template lines for
medicines and follow-ups, the checked simplified free text, or the source text
as written where nothing passed. The layout only rearranges those lines (time
of day as ticks, the name as big brand + small detail); it adds no fact. Name,
discharge date and hospital phone are blanks to fill in by hand (not in the
plan). STOP / HOLD medicines get their own list. Every string is escaped (autoescape). Nothing
is below 11pt; a long plan spills onto page 2 instead of shrinking. A plan that
still needs a human gets a "draft" banner.

The Hindi words in LABELS and FORM were checked by a team member on
2026-12-13, like the phrase bank; the QR caption ("scan") on 2026-12-14.
"""

import re
from pathlib import Path
from typing import cast

from jinja2 import Environment, FileSystemLoader
from weasyprint import HTML

from caresetu.core import english, hindi_phrases
from caresetu.core.repair import Result
from caresetu.core.rules import parse_frequency
from caresetu.core.schema import Frequency, MedAction, Medicine, Polarity
from caresetu.core.simplify import as_read

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "templates" / "fridge.html"
FONTS = HERE.parent / "fonts"
_ENV = Environment(loader=FileSystemLoader(TEMPLATE.parent), autoescape=True)

LABELS = {
    "en": {
        "title": "My medicine sheet",
        "name": "Name",
        "discharged": "Discharged on",
        "draft": "Draft: a doctor must check this sheet before it is given to the patient.",
        "warnings": "Go to hospital immediately if:",
        "phone": "Hospital phone",
        "medicines": "Medicines",
        "medicine": "Medicine",
        "how_much": "How much",
        "how_long": "Days",
        "legend_on": "take the medicine at this time",
        "legend_off": "empty box = not at this time",
        "not_written": "* = number of tablets or capsules not written: ask your doctor",
        "stop": "Stop these medicines",
        "diet": "Food and daily activity",
        "do": "Do",
        "dont": "Don't",
        "follow_up": "Next check-ups",
        "none": "None written in the discharge summary.",
        "page": "Page",
        "of": "of",
        "scan": "Scan to open this sheet on a phone",
    },
    "hi": {
        "title": "मेरी दवाई का पर्चा",
        "name": "नाम",
        "discharged": "अस्पताल से छुट्टी",
        "draft": "ड्राफ़्ट: मरीज़ को देने से पहले डॉक्टर इसे जाँचें।",
        "warnings": "तुरंत अस्पताल जाएँ अगर:",
        "phone": "अस्पताल का फ़ोन",
        "medicines": "दवाइयाँ",
        "medicine": "दवाई",
        "how_much": "कितनी",
        "how_long": "कितने दिन",
        "legend_on": "इस समय दवाई लें",
        "legend_off": "खाली = इस समय नहीं",
        # Added 2026-12-14, checked by the team on 2026-12-14.
        "not_written": "* = कितनी गोली या कैप्सूल, यह नहीं लिखा: डॉक्टर से पूछें",
        "stop": "ये दवाइयाँ बंद करें",
        "diet": "खाना और रोज़ का काम",
        "do": "करें",
        "dont": "न करें",
        "follow_up": "अगली जाँच",  # 2026-12-14, checked by the team
        "none": "डिस्चार्ज पर्चे में नहीं लिखा है।",
        "page": "पेज",
        "of": "/",
        "scan": "फ़ोन पर यह पर्चा खोलने के लिए स्कैन करें",
    },
}
# The form word shown under the name, in place of the "TAB." prefix.
FORM = {
    "en": {
        "tablet": "tablet",
        "capsule": "capsule",
        "syrup": "syrup",
        "drops": "drops",
        "inhaler": "inhaler (pump)",
        "cream": "cream",
        "injection": "injection",
    },
    "hi": {
        "tablet": "गोली",
        "capsule": "कैप्सूल",
        "syrup": "सिरप",
        "drops": "बूंदें",
        "inhaler": "इनहेलर (पंप)",
        "cream": "क्रीम",
        "injection": "इंजेक्शन",
    },
}
PREFIX = re.compile(r"^(?:TABS?|CAPS?|INJ|INH|SYP|SYRUP|DROPS?|OINT|CREAM)\.?\s+")
SLOTS = ("Morning", "Noon", "Evening", "Night")
PER_DAY = {Frequency.OD: 1, Frequency.BD: 2, Frequency.TDS: 3, Frequency.QID: 4}
# Row colours (dot, tint): only to help the eye follow a row, no meaning.
COLORS = [
    ("#c92a2a", "#fff0f0"),
    ("#5f3dc4", "#f3f0ff"),
    ("#1864ab", "#e7f5ff"),
    ("#2b8a3e", "#ebfbee"),
    ("#d9480f", "#fff4e6"),
    ("#a61e4d", "#fff0f6"),
]


def _row(m: Medicine, line: dict[str, str], lang: str, i: int) -> dict[str, object]:
    """One table row from a medicine and its checked line. Every fact of the
    line is shown: the name split into big brand and small detail, the time of
    day as ticks, and the frequency words only where the ticks do not say it."""
    hi = lang == "hi"
    form = FORM[lang].get(m.dose_form or "")
    name = PREFIX.sub("", m.drug_name_source) if form else m.drug_name_source
    brand, paren, rest = name.partition("(")
    subject = line["what"][: len(line["what"]) - len(m.drug_name_source)]
    parts = [p.strip() for p in (m.timing or "").split(",") if p.strip()]
    # Ticks mean "every day". Weekly, alternate-day or a frequency the code does
    # not understand gets words instead, never a tick.
    daily = bool(
        m.frequency_code
        or not m.frequency_text
        or parse_frequency(m.frequency_text).timing
    )
    ticks = [daily and s in parts for s in SLOTS]
    freq_bank = hindi_phrases.FREQUENCY if hi else english.FREQUENCY
    freq = freq_bank[m.frequency_code] if m.frequency_code else None
    said_by_ticks = (
        m.frequency_code in PER_DAY and sum(ticks) == PER_DAY[m.frequency_code]
    )
    words = [
        (hindi_phrases.TIMING.get(p, p) if hi else p.lower())
        for p in parts
        if p not in SLOTS
    ]
    action = (hindi_phrases.ACTION if hi else english.ACTION)[m.med_action]
    span = None
    if m.med_action == MedAction.PRN_SOS:
        span = action
    elif not any(ticks):
        span = freq or line["when"]
    elif freq and not said_by_ticks:
        words.insert(0, freq)
    how_much, much_note = line["how_much"], ""
    for note in (*english.MG_ONLY.values(), *hindi_phrases.MG_ONLY_HI.values()):
        if how_much.endswith(" " + note):  # shown on its own small line
            how_much, much_note = how_much[: -len(note) - 1], note
    dot, tint = COLORS[i % len(COLORS)]
    return {
        "subject": subject,
        "brand": brand.strip(),
        # A very long word would run into the next column at the big size.
        "long": max((len(w) for w in brand.split()), default=0) > 11,
        "detail": (paren + rest).strip(),
        "form": form or "",
        "action": action if m.med_action == MedAction.CONTINUE else "",
        "how_much": how_much,
        "much_note": much_note,
        "ticks": ticks,
        "span": span,
        "food": ", ".join(words),
        "note": line["note"],
        "how_long": line["how_long"],
        "dot": dot,
        "tint": tint,
    }


def qr(url: str) -> str:
    """The share link as a QR code (an SVG data URI: no file, no extra library
    for WeasyPrint). The link holds no patient data: only a random token."""
    import segno

    return str(segno.make(url, error="m").svg_data_uri(scale=4, border=2))


def sheet_html(result: Result, lang: str, share_url: str | None = None) -> str:
    def free(text: str) -> str:
        en, hi = result.simple.get(text, (text, None))
        return en if lang == "en" else hi or text  # not simplified: as written

    if lang == "en":
        lines = cast(list[dict[str, str]], result.english["medicines"])
        follow_ups = cast(list[str], result.english["follow_ups"])
    else:
        hindi = cast(list[dict[str, dict[str, str]]], result.hindi["medicines"])
        lines = [m["display"] for m in hindi]
        follow_ups = cast(list[str], result.hindi["follow_ups"])
    home = [
        m for m in result.plan.medicines if m.med_action != MedAction.IN_HOSPITAL_ONLY
    ]
    rows: list[dict[str, object]] = []
    stop: list[str] = []
    for m, line in zip(home, lines, strict=True):
        if m.med_action in (MedAction.STOP, MedAction.HOLD):
            stop.append(
                " — ".join(p for p in (line["action"], line["what"], line["note"]) if p)
            )
        else:
            rows.append(_row(m, line, lang, len(rows)))
    warnings = [
        " — ".join(free(t) for t in (w.trigger_condition, w.action) if t)
        for w in result.plan.warning_signs
    ]
    advice = result.plan.diet_activity
    slot_names = SLOTS if lang == "en" else [hindi_phrases.SLOT[s] for s in SLOTS]
    return _ENV.get_template(TEMPLATE.name).render(
        lang=lang,
        t=LABELS[lang],
        draft=result.needs_human_review,
        font_regular=(FONTS / "NotoSansDevanagari-Regular.ttf").as_uri(),
        font_bold=(FONTS / "NotoSansDevanagari-Bold.ttf").as_uri(),
        warnings=warnings,
        slots=list(zip(SLOTS, slot_names, strict=True)),
        rows=rows,
        stop=stop,
        do=[free(as_read(d)) for d in advice if d.polarity == Polarity.DO],
        dont=[free(as_read(d)) for d in advice if d.polarity == Polarity.AVOID],
        follow_ups=follow_ups,
        qr=qr(share_url) if share_url else None,
    )


def sheet_pdf(result: Result, lang: str, share_url: str | None = None) -> bytes:
    html = sheet_html(result, lang, share_url)
    pdf: bytes | None = HTML(string=html).write_pdf()
    assert pdf is not None
    return pdf
