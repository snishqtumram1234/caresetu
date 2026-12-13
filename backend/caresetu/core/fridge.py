"""The A4 fridge sheet: one printable page per language (HTML -> WeasyPrint).

It shows only what the earlier stages made and checked: template lines for
medicines and follow-ups, the checked simplified free text, or the source text
as written where nothing passed. Every string is escaped (autoescape). Nothing
is below 11pt; a long plan spills onto page 2 instead of shrinking. A plan that
still needs a human gets a "draft" banner.

The Hindi headings in LABELS are new wording, checked by a team member before
merge like the phrase bank.
"""

from pathlib import Path
from typing import cast

from jinja2 import Environment, FileSystemLoader
from weasyprint import HTML

from caresetu.core.hindi_phrases import SLOT
from caresetu.core.repair import Result
from caresetu.core.schema import MedAction, Medicine, Polarity
from caresetu.core.simplify import as_read

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "templates" / "fridge.html"
FONTS = HERE.parent / "fonts"
_ENV = Environment(loader=FileSystemLoader(TEMPLATE.parent), autoescape=True)

LABELS = {
    "en": {
        "title": "Discharge care plan",
        "draft": "Draft: a doctor must check this sheet before it is given to the patient.",
        "warnings": "Get emergency care if you notice",
        "medicines": "Medicines",
        "medicine": "Medicine",
        "how_much": "How much",
        "when": "When",
        "how_long": "How long",
        "note": "Note",
        "diet": "Diet and activity",
        "do": "Do",
        "dont": "Don't",
        "follow_up": "Follow-up",
        "none": "None written in the discharge summary.",
        "page": "Page",
        "of": "of",
    },
    "hi": {
        "title": "डिस्चार्ज के बाद देखभाल",
        "draft": "ड्राफ़्ट: मरीज़ को देने से पहले डॉक्टर इसे जाँचें।",
        "warnings": "इनमें से कुछ भी दिखे तो तुरंत अस्पताल जाएं",
        "medicines": "दवाइयाँ",
        "medicine": "दवाई",
        "how_much": "कितनी",
        "when": "कब",
        "how_long": "कितने दिन",
        "note": "ध्यान दें",
        "diet": "खाना और काम-काज",
        "do": "करें",
        "dont": "न करें",
        "follow_up": "दोबारा दिखाना",
        "none": "डिस्चार्ज पर्चे में नहीं लिखा है।",
        "page": "पेज",
        "of": "/",
    },
}


def _slots(m: Medicine, lang: str) -> list[dict[str, object]]:
    """Morning / noon / evening / night boxes, filled where the table says YES.
    None at all when the plan gives no time of day (e.g. only when needed)."""
    given = {p.strip() for p in (m.timing or "").split(",")}
    if not given & SLOT.keys():
        return []
    return [
        {"label": slot if lang == "en" else SLOT[slot], "on": slot in given}
        for slot in SLOT
    ]


def sheet_html(result: Result, lang: str) -> str:
    def free(text: str) -> str:
        en, hi = result.simple.get(text, (text, None))
        return en if lang == "en" else hi or text  # not simplified: as written

    if lang == "en":
        medicines = cast(list[dict[str, str]], result.english["medicines"])
        follow_ups = cast(list[str], result.english["follow_ups"])
    else:
        hindi = cast(list[dict[str, dict[str, str]]], result.hindi["medicines"])
        medicines = [m["display"] for m in hindi]
        follow_ups = cast(list[str], result.hindi["follow_ups"])
    home = [
        m for m in result.plan.medicines if m.med_action != MedAction.IN_HOSPITAL_ONLY
    ]
    rows = [
        {**line, "slots": _slots(m, lang)}
        for m, line in zip(home, medicines, strict=True)
    ]
    warnings = [
        " — ".join(free(t) for t in (w.trigger_condition, w.action) if t)
        for w in result.plan.warning_signs
    ]
    advice = result.plan.diet_activity
    return _ENV.get_template(TEMPLATE.name).render(
        lang=lang,
        t=LABELS[lang],
        draft=result.needs_human_review,
        font_regular=(FONTS / "NotoSansDevanagari-Regular.ttf").as_uri(),
        font_bold=(FONTS / "NotoSansDevanagari-Bold.ttf").as_uri(),
        warnings=warnings,
        medicines=rows,
        do=[free(as_read(d)) for d in advice if d.polarity == Polarity.DO],
        dont=[free(as_read(d)) for d in advice if d.polarity == Polarity.AVOID],
        follow_ups=follow_ups,
    )


def sheet_pdf(result: Result, lang: str) -> bytes:
    pdf: bytes | None = HTML(string=sheet_html(result, lang)).write_pdf()
    assert pdf is not None
    return pdf
