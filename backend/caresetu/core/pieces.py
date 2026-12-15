"""Chunk 37: each medicine the finder marks -> its own piece of text -> our rules.

A piece runs from the medicine's sentence start to the end of what is said
about it: the next medicine, a clause such as ", and give", a sentence end, a
blank line, a heading or a new list item. Its fields are read with the same
code as a list line, and the piece becomes a row for `table_medicines`, so
every check a table row gets (stop words, unread fields, scans) it gets too.

Safety rules (one test each in test_pieces.py):
- a medicine is skipped only when its own name is already planned;
- a mark joined to the one before it ("Synflo 400 Rotacap", a generic in
  brackets) is part of that medicine, not a second one;
- a name marked again later (an addendum) is named for a person to check;
- hospital-only and "avoid" medicines are never on the plan;
- a missing dose, or a finder status the line's words do not say, is named;
- a mark that looks like a person, a bare dose or a lab value is not shown.
"""

import re

from caresetu.core.finder import (
    AVOID,
    HELD,
    HOSPITAL,
    IF_NEEDED,
    STOPPED,
    TAKE,
    Mark,
)
from caresetu.core.ingest import (
    _COUNT_ANY,
    _DAYS_FIELD,
    _ROUTE_FIELD,
    OCR,
    OCR_UNSURE,
    STATUS,
    Block,
    Cells,
    Document,
    SectionTag,
    _peel,
    _split_top,
    _stop_cells,
    match_heading,
)
from caresetu.core.net import hospital_reason
from caresetu.core.rules import table_medicines
from caresetu.core.schema import MedAction, Medicine

# Form words that start a name: "T. JANUMET" -> JANUMET (never "T").
_FORM = re.compile(
    r"(?:TABS?|TABLETS?|CAPS?|CAPSULES?|INJ|INH|SYP|SYR|SUSP|NEB|OINT|SOL|DROPS?"
    r"|GEL|CREAM|LOTION|SACHET|MDI|T|C)\b\.?\s*",
    re.IGNORECASE,
)
# A form word anywhere in a name: "Moxicip eye drops", "T. ROSUFIT".
_HAS_FORM = re.compile(
    r"\b(?:TABS?|TABLETS?|CAPS?|CAPSULES?|INJ|INH|INHALER|SYP|SYR|SYRUP|SUSP|NEB"
    r"|OINT|SOL|DROPS?|GEL|CREAM|LOTION|SACHET|MDI|ROTACAP)\b|\b[TC]\.",
    re.IGNORECASE,
)
# A person ("Mrs. Shabnam"), a bare dose ("10 mg") or no letters at all.
_NOT_A_MEDICINE = re.compile(
    r"(?:MRS?|MS|DR|SMT|SHRI|BABY OF)\b.*|[\d.,/\s]+(?:MG|MCG|G|ML|IU|UNITS?)?|\W*"
    r"|(?:INH|TAB|CAP|INJ|SYP|NEB|PO|IV|IM|SC|ORAL)\.?"  # a route or form alone
    r"|[A-Z]{1,3}-?\d{1,5}|ORD\W*\d*",  # an order number: "H-02", "ORD 2045"
    re.IGNORECASE,
)
# Given in hospital, not to take home ("received Inj. X IV"), or an allergy.
_IN_HOSPITAL = re.compile(
    r"\b(?:IV|IM|STAT|INFUSION|RECEIVED|GIVEN (?:IN|DURING|AT)|IN THE WARD"
    r"|ALLERG\w*)\b",
    re.IGNORECASE,
)
# A condition on the line that makes a medicine "only if needed" (Chunk 38).
_CONDITION = re.compile(
    r"\b(?:IF|WHEN|WHENEVER|UNLESS|IN CASE|ONLY|AS (?:NEEDED|REQUIRED|DIRECTED)|SOS"
    r"|PRN|ON (?:DAYS|NIGHTS))\b|P\.R\.N\.",
    re.IGNORECASE,
)
# A label for the patient on the mark's line: "Name: X", "| Name | X |".
# A PDF table's label cell has no colon: "Name Umesh Kumar".
_PERSON_LABEL = re.compile(
    r"\b(?:NAME|PATIENT|PT)\b\.?\s*[:|]|^\s*(?:PATIENT\s+)?NAME\s*$", re.IGNORECASE
)
# What ends a piece's fields after its name.
_SENTENCE_END = re.compile(
    r"(?<!\b[A-Za-z])\.(?:\s|$)|;|,\s*(?:and|but)\b"
    r"|\s+and\s+(?=(?:keep|give|take|continue|use|apply|stop)\b)",
    re.IGNORECASE,
)
# A dose written as a word: "one tablet", "two", "half tab".
_WORD_DOSE = re.compile(
    r"(?:ONE|TWO|THREE|FOUR|HALF|1/2)(?:\s+(?:TABS?|TABLETS?|CAPS?|CAPSULES?"
    r"|SACHETS?|PUFFS?|DROPS?))?",
    re.IGNORECASE,
)
# Days inside a frequency: "1-0-1 x 5 days before food".
_DAYS_INSIDE = re.compile(
    r"(?:^|\s)((?:X|FOR)\s*\d+\s*(?:DAYS?|D|WEEKS?|MONTHS?))\b", re.IGNORECASE
)
# Units of a test result, never of a medicine: "NT-proBNP 8,450 pg/ml".
_LAB_UNIT = re.compile(r"PG/ML|MG/DL|G/DL|MMOL|IU/L|\bU/L|%", re.IGNORECASE)
_FIELD_SEPS = (" - ", " – ", " — ", " | ", " │ ", "; ")
_LIST_START = re.compile(r"\s*(?:\d{1,2}[.)]|[a-z][.)]|\(?[ivx]{1,4}\)|[-•*])\s")
_FINDER_SAYS = {STOPPED: "STOPPED", HELD: "ON HOLD"}
_SHARED_FIRST_WORDS = {"HUMAN", "INSULIN", "VITAMIN", "VIT", "CALCIUM", "IRON"}


def name_key(name: str) -> str:
    """The name's first word after its form words, for matching."""
    rest = name.strip()
    while m := _FORM.match(rest):
        if not m.group():
            break
        rest = rest[m.end() :]
    words = [w.upper() for w in re.findall(r"[A-Za-z0-9][\w-]*", rest)]
    if len(words) > 1 and words[0] in _SHARED_FIRST_WORDS:
        return " ".join(words[:2])  # "HUMAN MIXTARD" is not "HUMAN ACTRAPID"
    return words[0] if words else ""


def _block_at(doc: Document, pos: int) -> Block | None:
    found = None
    for block in doc.blocks:
        if block.start <= pos:
            found = block
        else:
            break
    return found


def _joined(text: str, before: Mark, mark: Mark) -> bool | None:
    """Is `mark` part of `before`? True: one name ("Synflo 400 Rotacap").
    False: a bracket of it (a generic). None: a medicine of its own."""
    gap = text[before.end : mark.start]
    if gap.count("(") > gap.count(")"):
        return False
    if gap.strip() == "" and "\n" not in gap:
        return True
    return None


def _fields_end(text: str, start: int, limit: int) -> int:
    """Where what is said about one medicine ends: a sentence or clause end,
    or a later line that is blank, a heading or a new list item."""
    end = limit
    if m := _SENTENCE_END.search(text, start, limit):
        end = m.start()
    at = text.find("\n", start, end)
    while at != -1:
        line = text[at + 1 : text.find("\n", at + 1) % (len(text) + 1)]
        if not line.strip() or match_heading(line.strip()) or _LIST_START.match(line):
            return at
        at = text.find("\n", at + 1, end)
    return end


def _start(text: str, mark: Mark, floor: int) -> int:
    """The start of the medicine's own sentence, on its own line."""
    line_start = max(text.rfind("\n", 0, mark.start) + 1, floor)
    before = text[line_start : mark.start]
    ends = [m.end() for m in re.finditer(r"(?<!\b[A-Za-z])\.\s+|;\s*", before)]
    return line_start + (ends[-1] if ends else 0)


def _cells(name: str, after: str, mark: Mark) -> Cells:
    cells: Cells = {"sr_no": "-", "name": name}
    after = re.sub(r"^\s*\([^()]*\)", "", after)  # a generic in brackets
    after = after.strip().strip("-–—:|│,").strip()
    unread: list[str] = []
    found: dict[str, list[str]] = {}
    for part in _split_top(after, _FIELD_SEPS) if after else []:
        upper = " ".join(part.upper().rstrip(".").split())
        if STATUS.fullmatch(upper):
            found.setdefault("status", []).append(part)
        elif _DAYS_FIELD.fullmatch(upper):
            found.setdefault("days", []).append(part)
        elif _ROUTE_FIELD.fullmatch(upper):
            found.setdefault("route", []).append(part)
        else:
            rest, read = _peel(part, name_first=False)
            dose_read = any(key == "dose" and value for key, value in read)
            if rest and not dose_read and _WORD_DOSE.fullmatch(rest):
                read, rest = [*read, ("dose", rest)], ""
            for key, value in read:
                if value:
                    found.setdefault(key, []).append(value)
            if rest:
                unread.append(rest)
    for key, values in found.items():
        if key == "unread":
            unread += values
        elif key in ("frequency", "remarks") or len(values) == 1:
            cells[key] = " ".join(values)
        else:
            unread += values
    freq = cells.get("frequency")
    days = _DAYS_INSIDE.search(freq) if freq and "days" not in cells else None
    if freq and days and "THEN" not in freq.upper():
        cells["days"] = days[1]
        cells["frequency"] = " ".join(
            (freq[: days.start(1)] + freq[days.end(1) :]).split()
        )
    if mark.label in _FINDER_SAYS and "status" not in cells:
        cells["status"] = _FINDER_SAYS[mark.label]
    cells["unread"] = "; ".join(unread) or None
    return cells


def finder_medicines(
    doc: Document, marks: list[Mark], planned: list[Medicine]
) -> tuple[list[Medicine], list[str]]:
    text, review = doc.text, []
    # One name per medicine: joined marks become one, brackets are dropped.
    merged: list[Mark] = []
    for mark in sorted(marks, key=lambda m: m.start):
        if text[mark.start : mark.end].strip() == "":
            continue
        joined = _joined(text, merged[-1], mark) if merged else None
        if joined is True:
            merged[-1] = Mark(merged[-1].start, mark.end, merged[-1].label)
            continue
        if joined is False:
            continue
        merged.append(mark)
    planned_keys = {name_key(m.drug_name_source) for m in planned}
    seen: set[str] = set()
    rows: list[tuple[Block, Mark, Block]] = []
    for i, mark in enumerate(merged):
        name = text[mark.start : mark.end].strip()
        key = name_key(name)
        if mark.label in (HOSPITAL, AVOID) or key in planned_keys:
            continue
        if _NOT_A_MEDICINE.fullmatch(name) or not key:
            review.append(
                f"{name!r} was marked as a medicine but looks like a name or a "
                "dose: not shown, check the summary"
            )
            continue
        if key in seen:
            said = text[_start(text, mark, 0) : _fields_end(text, mark.end, len(text))]
            review.append(
                f"{name} is named again later: {' '.join(said.split())!r}; check "
                "which instruction applies"
            )
            continue
        seen.add(key)
        source = _block_at(doc, mark.start)
        if source is None or hospital_reason(doc, source):  # Chunk 38: by sentence
            continue
        line_start = text.rfind("\n", 0, mark.start) + 1
        if _PERSON_LABEL.search(text[line_start : mark.start]):
            continue
        # A scan's misread form word ("IN) HUMAN ACTRAPID") on a planned name.
        if OCR in source.flags and any(
            re.search(rf"\b{re.escape(k)}\b", name.upper()) for k in planned_keys if k
        ):
            continue
        limit = merged[i + 1].start if i + 1 < len(merged) else len(text)
        # Never into the line of the next medicine ("STOP TAB. X" below).
        next_line = text.rfind("\n", mark.end, limit)
        if next_line != -1:
            limit = next_line
        start = _start(text, mark, merged[i - 1].end if i else 0)
        end = _fields_end(text, mark.end, limit)
        piece = " ".join(text[start:end].split())
        if _IN_HOSPITAL.search(piece):
            continue
        cells = _cells(name, text[mark.end : end], mark)
        if stop_line := _stop_cells(piece):  # "STOP TAB. X": the line's own words
            cells["status"] = stop_line["status"]
        row = Block(
            clause_id=source.clause_id,
            page=source.page,
            section_tag=SectionTag.DISCHARGE_MEDS,
            heading=source.heading,
            start=start,
            end=end,
            raw_text=piece,
            row_cells=cells,
            flags=[f for f in source.flags if f in (OCR, OCR_UNSURE)],
        )
        rows.append((row, mark, source))
    meds, notes = table_medicines(Document(text=text, blocks=[r for r, _, _ in rows]))
    review += notes
    by_name = {
        (r.clause_id, (r.row_cells or {})["name"]): (r, m, s) for r, m, s in rows
    }
    shown = []
    for med in meds:
        row, mark, source = by_name[(med.clause_id, med.drug_name_source)]
        dose = med.dose_quantity or ""
        nothing_read = (
            not _HAS_FORM.search(med.drug_name_source)
            and not _COUNT_ANY.search(dose)
            and (
                med.frequency_text is None
                # on a scan, words after the name that are no frequency
                or (OCR in row.flags and med.frequency_code is None)
            )
        )
        if nothing_read and (
            OCR in row.flags  # a scan's misread words
            or (
                mark.label in (TAKE, IF_NEEDED)
                and (
                    not re.search(r"\d", med.drug_name_source)
                    or _LAB_UNIT.search(row.raw_text)
                )
            )
        ):
            review.append(
                f"{med.clause_id} {med.drug_name_source!r} was marked as a medicine "
                "but nothing on its line reads like one (no form, dose or "
                "frequency): not shown, check the summary"
            )
            continue
        shown.append(med)
        # The quote must sit inside its own block for the safety check.
        quote = doc.text[max(row.start, source.start) : min(row.end, source.end)]
        med.raw_quote = " ".join(quote.split()) or source.raw_text
        said_if_needed = med.med_action == MedAction.PRN_SOS
        if mark.label == IF_NEEDED and med.med_action in (
            MedAction.START,
            MedAction.CONTINUE,
        ):
            # The line decides (Chunk 38): "1 tab three times a day" stays daily.
            if _CONDITION.search(row.raw_text):
                med.med_action = MedAction.PRN_SOS
                note = "shown as only if needed, as the finder reads it and the line"
                note += " gives a condition; check"
            else:
                note = "the finder reads it as only if needed, but the line gives no"
                note += " condition; shown as written, check"
            review.append(f"{med.clause_id} {med.drug_name_source}: {note}")
        elif mark.label not in (IF_NEEDED, STOPPED, HELD) and said_if_needed:
            review.append(
                f"{med.clause_id} {med.drug_name_source}: the line says only if "
                "needed but the finder reads it as daily; check"
            )
        if (
            med.med_action in (MedAction.START, MedAction.CONTINUE, MedAction.PRN_SOS)
            and med.dose_quantity is None
        ):
            review.append(
                f"{med.clause_id} {med.drug_name_source}: no dose read, check the line"
            )
    return shown, review
