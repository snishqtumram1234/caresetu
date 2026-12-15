"""Stretch goal 1: a printable 7-day tick-box timetable (HTML -> WeasyPrint).

Like the fridge sheet it adds no fact; it only lays the checked lines out by
day. Boxes per day come from the frequency code (OD 1, BD 2, TDS 3, QID 4,
HS 1); a box is labelled with a time of day only when the table's own timing
columns give one per box. Never a clock time. A day is greyed only after an
explicit duration, or a taper written in the table's dose, has ended. A taper
whose dose text does not split cleanly into "X N DAYS" phases is not split by
day: the row points to the fridge sheet instead. Rows that are only taken when
needed, or have no frequency code, get their "when" line and no boxes.

ASSUMPTION: Day 1 is the first day at home. The discharge date is not in the
plan, so follow-ups are listed as written and no day is highlighted.

The Hindi words in LABELS were checked by a team member on 2026-12-14.
"""

from typing import Any, cast

from weasyprint import HTML

from caresetu.core import hindi_phrases
from caresetu.core.english import TAPER_DAYS, THEN, dose_words
from caresetu.core.fridge import _ENV, FONTS, PER_DAY, SLOTS, _row
from caresetu.core.hindi import dose_hi
from caresetu.core.repair import Result
from caresetu.core.schema import Frequency, MedAction, Medicine

DAYS = 7
BOXES = {**PER_DAY, Frequency.HS: 1}
LABELS = {
    "en": {
        "title": "My medicines for 7 days",
        "name": "Name",
        "draft": "Draft: a doctor must check this timetable before it is given to the patient.",
        "how": "Tick ✓ a box each time you take the medicine.",
        "medicine": "Medicine",
        "day": "Day",
        "how_long": "How long",
        "off": "finished",
        "taper": "The dose changes: see the medicine sheet.",
        "stop": "Do not take these medicines",
        "follow_up": "Next check-ups",
        "none": "None written in the discharge summary.",
        "day_one": "Day 1 = your first day at home.",
        "page": "Page",
        "of": "of",
    },
    "hi": {
        "title": "7 दिन की दवाई की तालिका",
        "name": "नाम",
        "draft": "ड्राफ़्ट: मरीज़ को देने से पहले डॉक्टर इसे जाँचें।",
        "how": "दवाई लेने पर हर बार एक खाने में ✓ लगाएँ।",
        "medicine": "दवाई",
        "day": "दिन",
        "how_long": "कितने दिन",
        "off": "खत्म",
        "taper": "खुराक बदलती है: दवाई का पर्चा देखें।",
        "stop": "ये दवाइयाँ न लें",
        "follow_up": "अगली जाँच",  # 2026-12-14, checked by the team
        "none": "डिस्चार्ज पर्चे में नहीं लिखा है।",
        "day_one": "दिन 1 = घर पर आपका पहला दिन।",
        "page": "पेज",
        "of": "/",
    },
}
TEMPLATE = "timetable.html"


def _taper(dose: str | None) -> list[tuple[str, int | None]] | None:
    """'30 MG X 3 DAYS, THEN 20 MG' -> [('30 MG', 3), ('20 MG', None)]. None if
    the dose is not a taper or a phase before the last has no day count."""
    parts = THEN.split(dose or "")
    if len(parts) < 2:
        return None
    phases: list[tuple[str, int | None]] = []
    for i, part in enumerate(parts):
        found = TAPER_DAYS.search(part)
        if found is None and i < len(parts) - 1:
            return None
        days = int(found[1]) if found else None
        phases.append((TAPER_DAYS.sub("", part).strip(), days))
    return phases


def _days(
    m: Medicine, labels: list[str], lang: str
) -> tuple[list[dict[str, Any]], bool]:
    """The 7 day cells, and whether a taper could not be split by day."""
    last = m.duration_days if m.duration_days else None  # 0 is unclear, not "none"
    phases = _taper(m.dose_quantity)
    unclear = bool(m.taper_phases) or (
        phases is None and THEN.search(m.dose_quantity or "")
    )
    per_day: list[str | None] = [None] * DAYS
    if phases:
        day = 0
        for dose, n in phases:
            words = dose_words(dose) if lang == "en" else dose_hi(dose)
            for _ in range(n if n is not None else DAYS - day):
                if day < DAYS:
                    per_day[day] = words
                day += 1
        if phases[-1][1] is not None:  # every phase counted: the taper ends
            last = min(last or day, day)
    cells = []
    for d in range(DAYS):
        off = last is not None and d >= last
        cells.append(
            {
                "boxes": [] if off else labels,
                "dose": None if off else per_day[d],
                "off": off,
            }
        )
    return cells, bool(unclear)


def grid(result: Result, lang: str) -> dict[str, Any]:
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
    slot_name = (
        dict(zip(SLOTS, SLOTS, strict=True)) if lang == "en" else hindi_phrases.SLOT
    )
    rows: list[dict[str, Any]] = []
    stop: list[str] = []
    for m, line in zip(home, lines, strict=True):
        if m.med_action in (MedAction.STOP, MedAction.HOLD):
            stop.append(
                " — ".join(p for p in (line["action"], line["what"], line["note"]) if p)
            )
            continue
        row = _row(m, line, lang, len(rows))
        count = BOXES.get(m.frequency_code) if m.frequency_code else None
        text = None
        if m.med_action == MedAction.PRN_SOS:
            text, count = cast(str, row["span"]), None
        elif count is None:
            text = line["when"]
        ticks = cast(list[bool], row["ticks"])
        named = [slot_name[s] for s, on in zip(SLOTS, ticks, strict=True) if on]
        labels = named if len(named) == count else [""] * (count or 0)
        days, unclear = _days(m, labels, lang)
        rows.append(
            {
                **row,
                "text": text,
                "days": days,
                "note_taper": unclear,
                "how_long": line["how_long"],
            }
        )
    return {"rows": rows, "stop": stop, "follow_ups": follow_ups}


def timetable_html(result: Result, lang: str) -> str:
    g = grid(result, lang)
    return _ENV.get_template(TEMPLATE).render(
        lang=lang,
        t=LABELS[lang],
        draft=result.needs_human_review,
        font_regular=(FONTS / "NotoSansDevanagari-Regular.ttf").as_uri(),
        font_bold=(FONTS / "NotoSansDevanagari-Bold.ttf").as_uri(),
        days=range(1, DAYS + 1),
        **g,
    )


def timetable_pdf(result: Result, lang: str) -> bytes:
    pdf: bytes | None = HTML(string=timetable_html(result, lang)).write_pdf()
    assert pdf is not None
    return pdf
