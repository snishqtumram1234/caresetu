"""Rules, no LLM: table rows, warning signs and follow-ups copied from the blocks.

Values are copied as written. Anything the rules do not recognise is None and
listed for review, never guessed.

ASSUMPTION: the frequency words come from the sample PDFs and the synthetic
batches; the official glossary is not released.
"""

import re
from dataclasses import dataclass

from caresetu.core.ingest import (
    BABY_MEDS_HEADING,
    LAYOUT_UNCERTAIN,
    OCR,
    OCR_UNSURE,
    STATUS,
    STOPPED_HEADING,
    UNKNOWN_HEADING,
    Block,
    Document,
    SectionTag,
    match_heading,
)
from caresetu.core.schema import (
    FollowUp,
    Frequency,
    MedAction,
    Medicine,
    Subject,
    WarningSign,
)

# The one place that maps written frequencies to codes.
FREQUENCIES = {
    "OD": Frequency.OD,
    "ONCE A DAY": Frequency.OD,
    "ONCE A DAILY": Frequency.OD,
    "BD": Frequency.BD,
    "TWICE A DAY": Frequency.BD,
    "TWICE A DAILY": Frequency.BD,
    "TWICE ADAY": Frequency.BD,
    "TDS": Frequency.TDS,
    "THRICE A DAY": Frequency.TDS,
    "QID": Frequency.QID,
    "HS": Frequency.HS,
    "AT NIGHT": Frequency.HS,
    # Written out (Chunk 22). An interval ("every 8 hours") or "daily" alone is
    # not given a code: it is shown as written and flagged.
    "ONCE DAILY": Frequency.OD,
    "TWICE DAILY": Frequency.BD,
    "BID": Frequency.BD,
    "THREE TIMES A DAY": Frequency.TDS,
    "THREE TIMES DAILY": Frequency.TDS,
    "THRICE DAILY": Frequency.TDS,
    "TID": Frequency.TDS,
    "FOUR TIMES A DAY": Frequency.QID,
    "FOUR TIMES DAILY": Frequency.QID,
    "AT BEDTIME": Frequency.HS,
    "AT BED TIME": Frequency.HS,
    "QD": Frequency.OD,  # "q.d." (Chunk 28)
    # Letters and Hinglish notes (Chunk 37).
    "2 TIMES A DAY": Frequency.BD,
    "2 TIMES DAILY": Frequency.BD,
    "3 TIMES A DAY": Frequency.TDS,
    "3 TIMES DAILY": Frequency.TDS,
    "4 TIMES A DAY": Frequency.QID,
    "4 TIMES DAILY": Frequency.QID,
    "RAAT KO": Frequency.HS,
}
# A frequency that names its times of day (Chunk 37).
TIMED = {
    "MORNING AND NIGHT": (Frequency.BD, "Morning, Night"),
    "SUBAH": (Frequency.OD, "Morning"),
    "EVERY MORNING": (Frequency.OD, "Morning"),
}
PRN = re.compile(
    r"\b(SOS|PRN|AS NEEDED|WHEN NEEDED|WHEN REQUIRED|IF NEEDED|IF REQUIRED?"
    r"|AS PER NEED|IF CONSTIPATION)\b"
)
# A timing phrase written after (or instead of) the frequency.
TIMING = re.compile(
    r"(BEFORE|AFTER) (BREAKFAST|LUNCH|DINNER|MEALS?|FOOD)|WITH (FOOD|MEALS?)"
    r"|AT BED ?TIME|AT NIGHT|IN THE (MORNING|EVENING)|(ON )?(AN )?EMPTY STOMACH"
)
# A status column or list field (Chunk 22).
STATUS_ACTIONS = {
    "NEW": MedAction.START,
    "CONTINUE": MedAction.CONTINUE,
    "CONTINUED": MedAction.CONTINUE,
    "STOP": MedAction.STOP,
    "STOPPED": MedAction.STOP,
    "DISCONTINUED": MedAction.STOP,
    "ON HOLD": MedAction.HOLD,
    "HOLD": MedAction.HOLD,
    "HELD": MedAction.HOLD,
    "WITHHELD": MedAction.HOLD,
}
ROUTES = {
    "SC": "S/C",
    "S/C": "S/C",
    "SUBCUT": "S/C",
    "SUBCUTANEOUS": "S/C",
    "SL": "S/L",
    "S/L": "S/L",
    "SUBLINGUAL": "S/L",
}
BY_MOUTH = {"ORAL", "PO", "BY MOUTH"}  # the default: not written on the plan
EMPTY_CELL = {"-", "\u2013", "\u2014"}
DAY_COUNT = re.compile(r"(?:FOR |X ?)?([0-9]+) ?DAYS?")
FORMS = {
    "TAB": "tablet",
    "CAP": "capsule",
    "SYP": "syrup",
    "SYRUP": "syrup",
    "INJ": "injection",
    "INH": "inhaler",
    "DROPS": "drops",
}
SLOTS = ("morning", "noon", "evening", "night")
# Understood, but not taken every day: never ticked in a daily box.
NOT_DAILY = {
    "ONCE WEEKLY": "WEEKLY",
    "ONCE A WEEK": "WEEKLY",
    "WEEKLY": "WEEKLY",
    "ALTERNATE DAY": "ALTERNATE",
    "ALTERNATE DAYS": "ALTERNATE",
}
MEALS = {"AC": "BEFORE MEAL", "PC": "AFTER MEAL"}
ROUTE = re.compile(r"\bS/[CL]\b")  # under the skin / under the tongue
# "1-0-1": morning-noon-night (four parts add evening). Only 0 and 1: unequal
# counts would need a dose per time of day, which is not guessed.
DASHES = re.compile(r"([01])-([01])-([01])(?:-([01]))?")
# "OD X 3 DAYS THEN 30MG": once a day all along, the dose changes.
TAPER = re.compile(
    r"(OD|BD|TDS|QID) X ([0-9]+) DAYS? THEN ([0-9]+(?:\.[0-9]+)? ?(?:MG|MCG|ML))"
)
SEVENTHS = re.compile(r"(?:X ?)?([0-9]+)/7")  # "X 5/7" = for 5 days


@dataclass
class ParsedFrequency:
    code: Frequency | None = None
    timing: str | None = None
    prn: bool = False
    condition: str | None = None
    route: str | None = None


def parse_frequency(text: str | None) -> ParsedFrequency:
    if not text:
        return ParsedFrequency()
    upper = " ".join(text.upper().split())
    # "b.i.d." -> "BID", "q.d." -> "QD", "p.r.n." -> "PRN" (Chunk 28).
    upper = re.sub(
        r"\b([A-Z])\.([A-Z])\.(?:([A-Z])\.)?",
        lambda m: "".join(g for g in m.groups() if g),
        upper,
    )
    notes = re.findall(r"\((.*?)\)", " ".join(text.split()))  # as written
    base = " ".join(re.sub(r"\(.*?\)", " ", upper).split())
    routed = ROUTE.search(base)
    route = routed.group() if routed else None
    base = " ".join(ROUTE.sub(" ", base).split())
    if PRN.search(base):
        written = " ".join(ROUTE.sub(" ", text.upper()).split())
        # "SOS (IF PAIN)": the note is the condition. Anything more ("every
        # 6 hours as needed for fever") is kept whole.
        only_prn = notes and PRN.fullmatch(base)
        return ParsedFrequency(
            code=Frequency.SOS,
            prn=True,
            condition=notes[0] if only_prn else written if route else text.strip(),
            route=route,
        )
    if dashes := DASHES.fullmatch(base):
        parts = [p for p in dashes.groups() if p is not None]
        names = SLOTS if len(parts) == 4 else ("morning", "noon", "night")
        times = [n.title() for n, p in zip(names, parts, strict=False) if p == "1"]
        if not times:
            return ParsedFrequency()
        codes = [Frequency.OD, Frequency.BD, Frequency.TDS, Frequency.QID]
        return ParsedFrequency(code=codes[len(times) - 1], timing=", ".join(times))
    if taper := TAPER.fullmatch(base):
        return ParsedFrequency(code=Frequency(taper[1]), route=route)
    if base in TIMED:
        timed, slots = TIMED[base]
        return ParsedFrequency(code=timed, timing=slots, route=route)
    if base in FREQUENCIES:  # before a timing is cut off: "AT BEDTIME" is HS
        timing = ", ".join(notes) or None
        return ParsedFrequency(code=FREQUENCIES[base], timing=timing, route=route)
    first, _, last = base.rpartition(" ")
    if first and last in MEALS:
        code = FREQUENCIES.get(first)
        meal = ", ".join([MEALS[last], *notes])
        return ParsedFrequency(code=code, timing=meal if code else None, route=route)
    timing = ", ".join(notes) or None
    found = TIMING.search(base)
    if found and base.endswith(found.group()):
        base = base[: found.start()].strip()
        timing = ", ".join([re.sub(r"^ON (AN )?", "", found.group()), *notes])
        if not base:
            return ParsedFrequency(timing=timing, route=route)
        # "1-0-1 BEFORE FOOD", "MORNING AND NIGHT AFTER FOOD" (Chunk 37)
        if base in TIMED or DASHES.fullmatch(base):
            named = parse_frequency(base)
            both = ", ".join(t for t in (named.timing, timing) if t)
            return ParsedFrequency(code=named.code, timing=both or None, route=route)
    code = FREQUENCIES.get(base)
    return ParsedFrequency(code=code, timing=timing if code else None, route=route)


def _agreed(block: Block, key: str) -> str | None:
    """The cell value; None when a shifted row's two readings differ."""
    cells = block.row_cells or {}
    if LAYOUT_UNCERTAIN not in block.flags:
        return cells.get(key)
    if block.row_cells_shifted is None:
        return None
    value = cells.get(key)
    return value if block.row_cells_shifted.get(key) == value else None


# A dose count ("16 UNITS"); two in one dose cell are flagged (Chunk 30).
COUNT = re.compile(r"\b\d+(?:\.\d+)?\s*(?:UNITS?|U|IU|TABS?|TABLETS?|CAPS?|ML)\b")
# A Remarks cell that says whose medicine it is ("FOR BABY").
FOR_BABY = re.compile(r"\bFOR (?:THE )?(?:BABY|NEWBORN)\b")
# A Remarks cell that holds the medicine (Chunk 29): its condition is the note.
REMARK_HOLD = re.compile(r"(?:ON )?HOLD\s+((?:UNTIL|TILL)\s.+)", re.IGNORECASE)
# Outside brackets, these words mean the line stops or holds a medicine.
STOP_WORDS = re.compile(
    r"\b(?:STOP|STOPPED|DISCONTINUE|DISCONTINUED|DO NOT TAKE|DON'T TAKE|HOLD|"
    r"WITHHOLD|HELD)\b"
)


def table_medicines(doc: Document) -> tuple[list[Medicine], list[str]]:
    medicines: list[Medicine] = []
    review: list[str] = []
    for block in doc.blocks:
        if not (
            block.row_cells
            and block.row_cells.get("sr_no")
            and block.row_cells.get("name")
        ):
            continue
        name = str(block.row_cells["name"])
        written = _value(block, "frequency")
        freq = parse_frequency(written)
        dose = _value(block, "dose")
        days = _value(block, "days")
        action, status_note = _status(block, name, review)
        remarks = _value(block, "remarks")
        if action is None and remarks:  # "STOPPED", "HOLD until review" (Chunk 29)
            upper = " ".join(remarks.upper().split())
            if said := STATUS.fullmatch(upper):
                action, status_note, remarks = STATUS_ACTIONS[said[1]], said[2], None
            elif held := REMARK_HOLD.fullmatch(" ".join(remarks.split())):
                action, status_note, remarks = MedAction.HOLD, held[1], None
        if unread := block.row_cells.get("unread"):
            review.append(
                f"{block.clause_id} {name}: could not read {unread!r}, check the line"
            )
        if action is None and block.heading == STOPPED_HEADING:
            action = MedAction.STOP  # "Stop the following:" says it
        main = block.raw_text.replace(remarks, " ") if remarks else block.raw_text
        outside = re.sub(r"\([^)]*\)", " ", main.upper())
        outside = re.sub(r",?\s*THEN STOP\b", " ", outside)  # a taper's end
        if action not in (MedAction.STOP, MedAction.HOLD) and STOP_WORDS.search(
            outside
        ):
            # Never a stopped medicine on the plan as one to take (Chunk 26).
            review.append(
                f"{block.clause_id} {name}: the line says stop or hold but was not "
                "read as one, so it is not shown; check the line"
            )
            continue
        if dose and len(COUNT.findall(dose.upper())) > 1:
            review.append(
                f"{block.clause_id} {name}: two doses in one cell, shown as written: "
                f"{dose!r}; check it"
            )
        stop_remark = remarks and STOP_WORDS.search(remarks.upper())
        if action not in (MedAction.STOP, MedAction.HOLD) and stop_remark:
            # A remark on a medicine to take: shown as written, and checked.
            review.append(
                f"{block.clause_id} {name}: the remark says stop or hold, shown "
                f"as written: {remarks!r}; check it"
            )
        slots = [s.title() for s in SLOTS if (_agreed(block, s) or "").upper() == "YES"]
        upper = " ".join((written or "").upper().split())
        if DASHES.fullmatch(upper) and slots and freq.timing != ", ".join(slots):
            freq = ParsedFrequency()  # the words and the ticks disagree
        if (taper := TAPER.fullmatch(upper)) and dose:
            dose = f"{dose} X {taper[2]} DAYS THEN {taper[3]}"
        times = [
            t for t in [freq.timing, _timing_cell(_value(block, "timing")), *slots] if t
        ]
        timing = ", ".join(dict.fromkeys(", ".join(times).split(", "))) or None
        written_days = " ".join((days or "").upper().split())
        length = SEVENTHS.fullmatch(written_days) or DAY_COUNT.fullmatch(written_days)
        count = length[1] if length else days
        if OCR in block.flags:
            unsure = " (OCR was unsure of a word)" if OCR_UNSURE in block.flags else ""
            review.append(
                f"{block.clause_id} {name}: read from a scan by OCR{unsure}; check "
                "name, dose and frequency against the scan"
            )
        if LAYOUT_UNCERTAIN in block.flags:
            review.append(
                f"{block.clause_id} {name}: table may be shifted, check the row"
            )
        elif (
            written
            and freq.code is None
            and freq.timing is None
            and upper not in NOT_DAILY
        ):
            review.append(f"{block.clause_id} {name}: unknown frequency {written!r}")
        first_word = name.upper().replace(".", " ").split()[0]
        medicines.append(
            Medicine(
                clause_id=block.clause_id,
                raw_quote=block.raw_text,
                drug_name_source=name,
                dose_quantity=None if dose == "0" else dose,
                dose_form=FORMS.get(first_word),
                frequency_code=freq.code,
                frequency_text=written,
                timing=timing,
                duration_days=int(count)
                if count and count.isdigit() and int(count)
                else None,
                duration_text=days,
                route=freq.route or _route(_value(block, "route")),
                # A table's STOP or HOLD wins; then "only if needed".
                med_action=action
                if action in (MedAction.STOP, MedAction.HOLD)
                else MedAction.PRN_SOS
                if freq.prn
                else action or MedAction.START,
                # A bare "PRN" is no condition: then the line's remark is.
                conditional_note=(
                    freq.condition
                    if freq.condition
                    and not PRN.fullmatch(freq.condition.upper().replace(".", ""))
                    else None
                )
                or status_note
                or remarks
                or freq.condition,
                patient_subject=Subject.BABY
                if "BABY" in name.upper()
                or block.heading == BABY_MEDS_HEADING
                or (remarks and FOR_BABY.search(remarks.upper()))
                else Subject.PATIENT,
            )
        )
    return medicines, review


def _timing_cell(written: str | None) -> str | None:
    """A Timing column: "PC" -> "AFTER MEAL", "on empty stomach" -> "EMPTY STOMACH"."""
    upper = " ".join((written or "").upper().split())
    if not upper:
        return None
    return MEALS.get(upper) or re.sub(r"^ON (AN )?", "", upper)


def _value(block: Block, key: str) -> str | None:
    """The agreed cell, with "-" read as empty."""
    value = _agreed(block, key)
    return None if value is None or value.strip() in EMPTY_CELL else value


def _status(
    block: Block, name: str, review: list[str]
) -> tuple[MedAction | None, str | None]:
    """A status cell: "ON HOLD (do not take until review)" -> (HOLD, its note)."""
    written = " ".join((_value(block, "status") or "").split())
    if not written:
        return None, None
    said = STATUS.fullmatch(written)
    if said is None:
        review.append(f"{block.clause_id} {name}: unknown status {written!r}")
        return None, None
    return STATUS_ACTIONS[said[1].upper()], said[2]


def _route(written: str | None) -> str | None:
    upper = " ".join((written or "").upper().split())
    if not upper or upper in BY_MOUTH:
        return None
    return ROUTES.get(upper, written)


def _section_lines(doc: Document, tag: SectionTag) -> list[tuple[Block, str]]:
    """The section's text lines without heading, intro, bullets or empty markers."""
    out = []
    for block in doc.blocks:
        if block.section_tag != tag or UNKNOWN_HEADING in block.flags:
            continue
        text = block.raw_text
        if found := match_heading(text):
            text = found[1]
        text = re.sub(
            r"^PLEASE LOOK FOR FOLLOWING SIGNS\s*(&|AND)\s*SYMPTOMS(\s+LIKE)?[\s,:]*",
            "",
            text,
            flags=re.IGNORECASE,
        )
        text = text.lstrip("-•* \t").strip()
        if not re.search(r"[A-Za-z0-9]", text):
            continue
        if text.upper().rstrip(".") in ("NA", "NAD", "NIL", "DOCTOR INCHARGE"):
            continue
        out.append((block, text))
    return out


def warning_signs(doc: Document) -> list[WarningSign]:
    return [
        WarningSign(clause_id=b.clause_id, raw_quote=text, trigger_condition=text)
        for b, text in _section_lines(doc, SectionTag.WARNING_SIGNS)
    ]


def follow_ups(doc: Document) -> list[FollowUp]:
    out = []
    for block, text in _section_lines(doc, SectionTag.FOLLOW_UP):
        date = re.search(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b", text)
        relative = re.search(r"\bAFTER \d+ (DAY|WEEK|MONTH)S?\b", text, re.IGNORECASE)
        # Everything else (place, tests to bring) is kept as written.
        rest = re.sub(r"^(FOLL?OW[ -]?UP|REVIEW)\b", "", text, flags=re.IGNORECASE)
        if date:
            rest = re.sub(rf"(\bON )?{re.escape(date.group())}", " ", rest)
        if relative:
            rest = rest.replace(relative.group(), " ")
        rest = " ".join(rest.split()).strip(" .,:-")
        out.append(
            FollowUp(
                clause_id=block.clause_id,
                raw_quote=text,
                when_text=relative.group() if relative else None,
                calendar_date=date.group() if date else None,
                department_or_test=rest or None,
            )
        )
    return out


# STOP or HOLD for a medicine written in a sentence, found without the model,
# so the checker can name one that is missing from the plan.
_FORM = r"(?:TAB|CAP|INJ|SYP|SYRUP)\.?"
_NAME = r"([A-Z][A-Z\-]*(?: [A-Z][A-Z\-]*)*?)"  # words only: ends at the dose
_ACTION = {
    "STOP": "STOP",
    "STOPPED": "STOP",
    "DISCONTINUE": "STOP",
    "DISCONTINUED": "STOP",
    "HOLD": "HOLD",
    "HELD": "HOLD",
    "WITHHOLD": "HOLD",
    "WITHHELD": "HOLD",
}
# "STOP TAB. X 500 MG ..."; never after NOT ("DO NOT STOP TAB. X").
_STOP_FIRST = re.compile(
    rf"(?<!NOT )(?<!NEVER )(?<!DON'T )\b(STOP|DISCONTINUE|HOLD|WITHHOLD) {_FORM} {_NAME}"
    r"(?= ?[0-9(,.;]| (?:WHICH|AS|DUE|FOR|TILL|UNTIL|PRIOR|AND|IN|ON|POST|AFTER)\b|$)"
)
# "TAB. X WAS STOPPED", "TAB. X 2.5MG - HOLD", "TAB. X WITHHELD".
_NAME_FIRST = re.compile(
    rf"\b{_FORM} {_NAME}(?: [0-9.]+ ?(?:MG|MCG|G|IU|ML|U)\b)?"
    r"(?: -| WAS| IS| HAS BEEN)? (STOPPED|DISCONTINUED|WITHHELD|HELD|HOLD|STOP)\b"
)


_RESTARTED = re.compile(r"(?<!NOT )\bRESTARTED\b")


def sentence_stops(doc: Document) -> list[tuple[str, str, str]]:
    """(clause id, STOP or HOLD, medicine name) for each medicine a sentence
    stops or holds. Table rows are skipped: their action is read elsewhere."""
    out = []
    for block in doc.blocks:
        if block.row_cells:
            continue
        text = " ".join(block.raw_text.upper().split())
        if _RESTARTED.search(text):
            continue  # held in hospital, restarted: the table has the dose
        found = [(m.start(), m[1], m[2]) for m in _STOP_FIRST.finditer(text)]
        found += [(m.start(), m[2], m[1]) for m in _NAME_FIRST.finditer(text)]
        for _, verb, name in sorted(found):
            out.append((block.clause_id, _ACTION[verb], name))
    return out
