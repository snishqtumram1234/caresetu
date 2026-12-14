"""Hindi lines for medicines and follow-ups, built by code from the phrase bank.

Same facts as english.py, same keys. Drug names and doses are copied as written
in English letters (ASSUMPTION: evaluate.py's rule for drug-name script, Q3, is
not known). Text the phrase bank does not cover is copied as written and listed
for review, never guessed. Free text (conditions) uses the LLM's checked Hindi
from simplify.py when given.
"""

import re

from caresetu.core.english import (
    DOSE_UNIT,
    LENGTH,
    PER_TIME,
    TAPER_DAYS,
    THEN,
    mg_only,
)
from caresetu.core.hindi_phrases import (
    ACTION,
    AFTER_UNIT,
    FOLLOW_UP_HI,
    FREQUENCY,
    KEEP_TAKING_HI,
    MG_ONLY_HI,
    NOT_DAILY_HI,
    NOT_SPECIFIED_HI,
    NUMBER_WORD,
    ROUTE_HI,
    SLOT,
    SUBJECT,
    TIMES_HI,
    TIMING,
    TTS_UNIT,
    VERB,
    ZERO_DAYS_HI,
)
from caresetu.core.rules import NOT_DAILY, parse_frequency
from caresetu.core.schema import CarePlan, FollowUp, MedAction, Medicine

AFTER_N = re.compile(r"AFTER ([0-9]+) ([A-Z]+)")
UNIT_WORD = re.compile(r"\b[A-Z]+\b")
SAID_TWICE = re.compile(r"(?<=[0-9]) \([\u0900-\u097f]+\)")


def dose_hi(dose: str) -> str:
    """Unit words in Hindi, with the number in words for 1-10 ("2 (दो) गोली")."""

    def plain(found: re.Match[str]) -> str:
        number, unit = found[1], TTS_UNIT[found[2]]
        if number is None:
            return unit
        word = NUMBER_WORD.get(number)
        return f"{number} ({word}) {unit}" if word else f"{number} {unit}"

    dose = TAPER_DAYS.sub(lambda f: f" {f[1]} दिन तक", dose)
    return THEN.sub(", फिर", DOSE_UNIT.sub(plain, dose))


def _copy(text: str, review: list[str], clause_id: str) -> str:
    review.append(f"{clause_id}: not in Hindi phrase bank, copied as written: {text}")
    return text


def _when(m: Medicine, review: list[str]) -> str:
    parts = [p.strip() for p in (m.timing or "").split(",") if p.strip()]
    upper = " ".join((m.frequency_text or "").upper().split())
    if m.frequency_code:
        freq: str | None = FREQUENCY[m.frequency_code]
    elif upper in NOT_DAILY:
        freq = NOT_DAILY_HI[NOT_DAILY[upper]]
    elif m.frequency_text and not parse_frequency(m.frequency_text).timing:
        freq = _copy(m.frequency_text, review, m.clause_id)
    else:  # unstated, or the cell only gave a timing (shown below)
        freq = None
    words = ", ".join(
        TIMING.get(p) or _copy(p, review, m.clause_id) for p in parts if p not in SLOT
    )
    slots = ", ".join(SLOT[p] for p in parts if p in SLOT)
    timing = " ".join(filter(None, [words, f"({slots})" if slots else ""]))
    sep = ", " if words else " "
    if freq and timing:
        return freq + sep + timing
    return freq or timing or NOT_SPECIFIED_HI


def _how_long(m: Medicine, review: list[str]) -> str:
    if m.duration_days is not None:
        return f"{m.duration_days} दिन तक"
    if m.duration_text == "0":
        return ZERO_DAYS_HI
    written = " ".join((m.duration_text or "").upper().split())
    if written == "TO CONTINUE":
        return KEEP_TAKING_HI
    if found := LENGTH.fullmatch(written):
        return f"{found[1]} {AFTER_UNIT[found[2]]} तक"
    return (
        _copy(m.duration_text, review, m.clause_id)
        if m.duration_text
        else NOT_SPECIFIED_HI
    )


def _note(m: Medicine, simple_hi: dict[str, str], review: list[str]) -> str:
    parts = []
    if m.conditional_note:
        note = m.conditional_note
        parts.append(simple_hi.get(note) or _copy(note, review, m.clause_id))
    if m.route in ROUTE_HI:
        parts.append(ROUTE_HI[m.route])
    for t in m.taper_phases:
        freq = FREQUENCY[t.frequency_code] if t.frequency_code else ""
        dose = dose_hi(t.dose)
        parts.append(", ".join(filter(None, [f"दिन {t.days}: {dose}", freq])))
    return "; ".join(parts)


def medicine_lines_hi(
    m: Medicine, simple_hi: dict[str, str], review: list[str]
) -> dict[str, str]:
    verb = VERB.get(m.dose_form or "")
    if m.dose_quantity is None:
        how_much = NOT_SPECIFIED_HI
    else:
        dose = dose_hi(m.dose_quantity)
        if found := PER_TIME.fullmatch(m.dose_quantity.upper()):
            dose = " और ".join(
                f"{time} {dose_hi(f'{n} UNITS')}"
                for n, time in zip(found.groups(), TIMES_HI, strict=True)
                if n != "0"
            )
        how_much = f"{dose} {verb}" if verb else dose
        if mg_only(m):
            how_much += " " + MG_ONLY_HI[m.dose_form or ""]
    return {
        "action": ACTION[m.med_action],
        "what": SUBJECT[m.patient_subject] + m.drug_name_source,
        "how_much": how_much,
        "when": _when(m, review),
        "how_long": _how_long(m, review),
        "note": _note(m, simple_hi, review),
    }


def follow_up_line_hi(f: FollowUp, review: list[str]) -> str:
    when = None
    if f.when_text:
        found = AFTER_N.fullmatch(f.when_text)
        if found and found[2] in AFTER_UNIT:
            when = f"{found[1]} {AFTER_UNIT[found[2]]} बाद"
        else:
            when = _copy(f.when_text, review, f.clause_id)
    if f.calendar_date:
        when = f"{when} ({f.calendar_date})" if when else f.calendar_date
    parts = [p for p in (when, f.department_or_test) if p]
    return FOLLOW_UP_HI + (", ".join(parts) or NOT_SPECIFIED_HI)


def tts(text: str) -> str:
    """The spoken form: known units become Hindi words, all else stays."""
    text = SAID_TWICE.sub("", text)  # "1 (एक) गोली" is said "1 गोली"
    return UNIT_WORD.sub(lambda w: TTS_UNIT.get(w[0], w[0]), text)


def hindi_plan(
    plan: CarePlan, simple_hi: dict[str, str]
) -> tuple[list[dict[str, dict[str, str]]], list[str], list[str]]:
    """Medicine lines (display and tts), follow-up lines, and what was copied
    untranslated (for review). IN_HOSPITAL_ONLY medicines get no line."""
    review: list[str] = []
    medicines = []
    for m in plan.medicines:
        if m.med_action == MedAction.IN_HOSPITAL_ONLY:
            continue
        display = medicine_lines_hi(m, simple_hi, review)
        medicines.append(
            {"display": display, "tts": {k: tts(v) for k, v in display.items()}}
        )
    follow_ups = [follow_up_line_hi(f, review) for f in plan.follow_ups]
    return medicines, follow_ups, review
