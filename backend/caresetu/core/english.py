"""English lines for medicines and follow-ups, built by code (no LLM).

ASSUMPTION: evaluate.py is not released. The wording follows the phrase bank in
docs/spec.pdf ("once daily", not "OD"); if evaluate.py wants other strings, only
the dicts below change. Doses, dates and source text are copied as written: no
unit is ever added and nothing unstated is filled in. Only the unit words in a
dose are made plain ("1 TAB" -> "1 tablet"); numbers never change. A tablet dose
given only in mg is never turned into a count (that would need the tablet's
strength): the line says the count is not written.
"""

import re

from caresetu.core.rules import NOT_DAILY, parse_frequency
from caresetu.core.schema import (
    CarePlan,
    FollowUp,
    Frequency,
    MedAction,
    Medicine,
    Subject,
)

NOT_SPECIFIED = "Not specified in discharge summary"

FREQUENCY = {
    Frequency.OD: "once daily",
    Frequency.BD: "twice daily",
    Frequency.TDS: "three times daily",
    Frequency.QID: "four times daily",
    Frequency.HS: "at bedtime",
    Frequency.SOS: "only when needed",
}
NOT_DAILY_WORDS = {"WEEKLY": "once a week", "ALTERNATE": "every other day"}
ROUTE_WORDS = {"S/C": "inject under the skin", "S/L": "put under the tongue"}
KEEP_TAKING = "keep taking (no end date written)"
# Insulin written per time of day: "18U-0-12U" is morning-noon-night.
PER_TIME = re.compile(r"([0-9]+) ?U-([0-9]+) ?U?-([0-9]+) ?U?")
TIMES = ("in the morning", "at noon", "at night")
LENGTH = re.compile(r"([0-9]+) (WEEK|MONTH)S?")
ACTION = {
    MedAction.START: "Start taking",
    MedAction.CONTINUE: "Keep taking",
    MedAction.STOP: "Stop taking this medicine",
    MedAction.HOLD: "Do not take this medicine for now",
    MedAction.PRN_SOS: "Take only when needed",
}
VERB = {
    "tablet": "Take",
    "capsule": "Take",
    "syrup": "Drink",
    "drops": "Put",
    "inhaler": "Inhale",
    "cream": "Apply",
    "injection": "Inject",
}
SUBJECT = {
    Subject.PATIENT: "",
    Subject.MOTHER: "For mother: ",
    Subject.BABY: "For baby: ",
}
SLOTS = {"Morning", "Noon", "Evening", "Night"}
# A unit in a dose, with the number before it if any ("2 PUFFS", "1/2 TAB").
DOSE_UNIT = re.compile(
    r"(?:([0-9]+(?:\.[0-9]+)?(?:/[0-9]+)?)\s*)?(?<![A-Z])"
    r"(TABS?|CAPS?|PUFFS?|UNITS?|DROPS?|SPRAYS?|ML|MG|MCG|GM|IU)(?![A-Z])"
)
# Taper words in a dose: "30 MG X 3 DAYS, THEN 20 MG ..."
TAPER_DAYS = re.compile(r"\s*X\s*([0-9]+)\s*DAYS?(?![A-Z])")
THEN = re.compile(r",?\s*THEN(?![A-Z])")
COUNT_UNITS = {"TAB", "TABS", "CAP", "CAPS", "PUFF", "PUFFS", "UNIT", "UNITS"}
COUNT_UNITS |= {"DROP", "DROPS", "SPRAY", "SPRAYS", "ML"}
UNIT = {  # (one, many)
    "TAB": ("tablet", "tablets"),
    "CAP": ("capsule", "capsules"),
    "PUFF": ("puff", "puffs"),
    "UNIT": ("unit", "units"),
    "DROP": ("drop", "drops"),
    "SPRAY": ("spray", "sprays"),
    "ML": ("ml", "ml"),
    "MG": ("mg", "mg"),
    "MCG": ("mcg", "mcg"),
    "GM": ("g", "g"),
    "IU": ("IU", "IU"),
}
MG_ONLY = {
    "tablet": "(number of tablets not written)",
    "capsule": "(number of capsules not written)",
}


def unit_key(unit: str) -> str:
    """TABS -> TAB, PUFFS -> PUFF; ML, MG and the like stay."""
    return unit[:-1] if unit.endswith("S") and unit[:-1] in UNIT else unit


def mg_only(m: Medicine) -> bool:
    """A tablet/capsule dose given in mg (or mcg, g) with no count of tablets."""
    units = {found[2] for found in DOSE_UNIT.finditer(m.dose_quantity or "")}
    return m.dose_form in MG_ONLY and bool(units) and not units & COUNT_UNITS


def dose_words(dose: str) -> str:
    def plain(found: re.Match[str]) -> str:
        number, unit = found[1], UNIT[unit_key(found[2])]
        if number is None:
            return unit[0]
        return f"{number} {unit[0] if number == '1' or '/' in number else unit[1]}"

    dose = TAPER_DAYS.sub(
        lambda f: f" for {f[1]} {'day' if f[1] == '1' else 'days'}", dose
    )
    return THEN.sub(", then", DOSE_UNIT.sub(plain, dose))


def _frequency(m: Medicine) -> str | None:
    if m.frequency_code:
        return FREQUENCY[m.frequency_code]
    upper = " ".join((m.frequency_text or "").upper().split())
    if upper in NOT_DAILY:
        return NOT_DAILY_WORDS[NOT_DAILY[upper]]
    if parse_frequency(m.frequency_text).timing:  # the cell only gave a timing
        return None
    return m.frequency_text


def _when(m: Medicine) -> str:
    freq = _frequency(m)
    parts = [p.strip() for p in (m.timing or "").split(",") if p.strip()]
    words = ", ".join(p.lower() for p in parts if p not in SLOTS)
    slots = ", ".join(p.lower() for p in parts if p in SLOTS)
    timing = " ".join(filter(None, [words, f"({slots})" if slots else ""]))
    sep = ", " if words else " "
    if freq and timing:
        return freq + sep + timing
    return freq or timing or NOT_SPECIFIED


def _how_long(m: Medicine) -> str:
    if m.duration_days is not None:
        return f"for {m.duration_days} days"
    if m.duration_text == "0":
        return "Not clear in discharge summary (written as 0)"
    written = " ".join((m.duration_text or "").upper().split())
    if written == "TO CONTINUE":
        return KEEP_TAKING
    if found := LENGTH.fullmatch(written):
        unit = found[2].lower() + ("" if found[1] == "1" else "s")
        return f"for {found[1]} {unit}"
    return m.duration_text or NOT_SPECIFIED


def _note(m: Medicine) -> str:
    parts = [m.conditional_note] if m.conditional_note else []
    if m.route in ROUTE_WORDS:
        parts.append(ROUTE_WORDS[m.route])
    for t in m.taper_phases:
        freq = FREQUENCY[t.frequency_code] if t.frequency_code else ""
        dose = dose_words(t.dose)
        parts.append(", ".join(filter(None, [f"Days {t.days}: {dose}", freq])))
    return "; ".join(parts)


def medicine_lines(m: Medicine) -> dict[str, str]:
    verb = VERB.get(m.dose_form or "")
    if m.dose_quantity is None:
        how_much = NOT_SPECIFIED
    else:
        dose = dose_words(m.dose_quantity)
        if found := PER_TIME.fullmatch(m.dose_quantity.upper()):
            dose = " and ".join(
                f"{n} {'unit' if n == '1' else 'units'} {time}"
                for n, time in zip(found.groups(), TIMES, strict=True)
                if n != "0"
            )
        how_much = f"{verb} {dose}" if verb else dose
        if mg_only(m):
            how_much += " " + MG_ONLY[m.dose_form or ""]
    return {
        "action": ACTION[m.med_action],
        "what": SUBJECT[m.patient_subject] + m.drug_name_source,
        "how_much": how_much,
        "when": _when(m),
        "how_long": _how_long(m),
        "note": _note(m),
    }


def follow_up_line(f: FollowUp) -> str:
    when = f.when_text
    if f.calendar_date:
        when = f"{when} ({f.calendar_date})" if when else f.calendar_date
    return FOLLOW_UP + _what_then_when(f.department_or_test, when, NOT_SPECIFIED)


# A test or scan is not "see the doctor": one label for every follow-up.
FOLLOW_UP = "Next check-up: "


def _what_then_when(what: str | None, when: str | None, missing: str) -> str:
    """Always what/where first, then when; a missing time is said."""
    if not what:
        return when or missing
    return f"{what} – {when or missing}"


def english_plan(plan: CarePlan) -> dict[str, list[dict[str, str]] | list[str]]:
    """Medicine and follow-up lines; IN_HOSPITAL_ONLY medicines get no line."""
    return {
        "medicines": [
            medicine_lines(m)
            for m in plan.medicines
            if m.med_action != MedAction.IN_HOSPITAL_ONLY
        ],
        "follow_ups": [follow_up_line(f) for f in plan.follow_ups],
    }
