"""English lines for medicines and follow-ups, built by code (no LLM).

ASSUMPTION: evaluate.py is not released. The wording follows the phrase bank in
docs/spec.pdf ("once daily", not "OD"); if evaluate.py wants other strings, only
the dicts below change. Doses, dates and source text are copied as written: no
unit is ever added and nothing unstated is filled in.
"""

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


def _when(m: Medicine) -> str:
    freq = FREQUENCY[m.frequency_code] if m.frequency_code else m.frequency_text
    parts = [p.strip() for p in (m.timing or "").split(",") if p.strip()]
    if not m.frequency_code and freq in parts:  # the cell only gave a timing
        freq = None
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
    return m.duration_text or NOT_SPECIFIED


def _note(m: Medicine) -> str:
    parts = [m.conditional_note] if m.conditional_note else []
    for t in m.taper_phases:
        freq = FREQUENCY[t.frequency_code] if t.frequency_code else ""
        parts.append(", ".join(filter(None, [f"Days {t.days}: {t.dose}", freq])))
    return "; ".join(parts)


def medicine_lines(m: Medicine) -> dict[str, str]:
    verb = VERB.get(m.dose_form or "")
    if m.dose_quantity is None:
        how_much = NOT_SPECIFIED
    else:
        how_much = f"{verb} {m.dose_quantity}" if verb else m.dose_quantity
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
    parts = [p for p in (when, f.department_or_test) if p]
    return "See the doctor: " + (", ".join(parts) or NOT_SPECIFIED)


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
