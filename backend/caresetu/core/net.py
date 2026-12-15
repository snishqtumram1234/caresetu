"""Chunk 38: no medicine is silently dropped.

A line is shaped like a medicine when it has a form ("Tab. X"), a counted dose
("1 tab", "2 puffs", "15 ml") or a strength with a schedule ("500 mg ... BD").
Such a line with fewer read medicines than it holds is looked at again
(`catch.py`); if nothing reads it, it is named for a person.

Lines given in hospital are not flagged: they are listed as excluded with the
reason, so a reviewer can see each one. A line is given in hospital when it is
running text in the hospital course, or its sentence (which may start on an
earlier line) says IV, IM, stat, infusion, received or in ward. A list line,
a discharge-medicine line and a line that says discharge or home are never
excluded by section.
"""

import re
from typing import Any

from caresetu.core.ingest import _COUNT, _FORM_WORD, Block, Document, SectionTag

MISSED = "possible medicine not read"

# "Tab. X" but not the count in "1 tab OD".
# A name has 3+ characters ("Cap a es" is scan junk); "T." / "C." in capitals
# and not the start of "T.I.D." / "t.i.d.".
_FORM = re.compile(
    rf"(?<![\w.])(?<![\d\u00bd\u00bc\u00be]\s)"
    rf"(?:{_FORM_WORD}|(?-i:[TC]\.)(?![A-Za-z]\.))\s*[A-Za-z][\w-]{{2,}}",
    re.IGNORECASE,
)
# "1-0-1": a dosing pattern says medicine on its own.
_PATTERN = re.compile(r"(?<![\w-])[01\u00bd]-[01\u00bd]-[01\u00bd](?![\w-])")
# A home-medicine table row: a status word and a name with its strength
# ("ON HOLD  ATENOLOL 25"), not a time ("walking 30 minutes").
_STATUS = re.compile(
    r"\b(?:ON HOLD|HOLD|HELD|DISCONTINUED|STOPPED|STOP|CONTINUE[DS]?)\b", re.IGNORECASE
)
_NAMED_STRENGTH = re.compile(
    r"\b[A-Za-z][\w-]{2,}\s+\d+(?:\.\d+)?\b(?!\s*(?:MIN|HOUR|HR|DAY|WEEK|MONTH|YEAR"
    r"|KM|KG|%|TIMES))",
    re.IGNORECASE,
)
_COUNT_DOSE = re.compile(rf"(?<![\w/]){_COUNT}", re.IGNORECASE)
_STRENGTH = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:MG|MCG|GM?|IU|K)\b(?!\s*/)", re.IGNORECASE
)
_SCHEDULE = re.compile(
    r"(?<![\w.])(?:OD|BD|TDS|TID|QID|HS|SOS|PRN|BID|QD|Q\d{1,2}H|Q\.D\.|B\.I\.D\."
    r"|T\.I\.D\.|P\.R\.N\.|H\.S\.)(?![\w])"
    r"|\b[01½]-[01½]-[01½]\b"
    r"|\b(?:ONCE|TWICE|THRICE|[234] TIMES|THREE TIMES|FOUR TIMES)\s+(?:A\s+)?(?:DAY|DAILY)\b"
    r"|\b(?:DAILY|AT BED ?TIME|AT NIGHT|EVERY (?:DAY|MORNING|NIGHT|\w+DAY))\b",
    re.IGNORECASE,
)
# IV / IM in capitals only, and never a list number "iv)".
_WARD = re.compile(
    r"(?-i:\bI[VM]\b)(?!\))|\b(?:STAT|INFUSION|RECEIVED|GIVEN (?:IN|DURING|AT)"
    r"|IN (?:THE )?WARD|WARD ONLY)\b",
    re.IGNORECASE,
)
_HOME = re.compile(
    r"\b(?:DISCHARGED? ON|ON DISCHARGE|AT HOME|TAKE HOME|GO(?:ES)? HOME"
    r" ON|TO CONTINUE)\b",
    re.IGNORECASE,
)
_SENTENCE_START = re.compile(r"\.\s+(?=\S)|:\s*\n|\n\s*\n")
_LIST_ITEM = re.compile(r"\s*(?:\d{1,2}[.)]|[a-z][.)]|[ivx]{1,4}\)|[-\u2022*])\s")


def medicine_shaped(text: str) -> bool:
    return bool(
        _FORM.search(text)
        or _COUNT_DOSE.search(text)
        or _PATTERN.search(text)
        or (_STRENGTH.search(text) and _SCHEDULE.search(text))
        or (_STATUS.search(text) and _NAMED_STRENGTH.search(text))
    )


def _sentence(doc: Document, block: Block) -> str:
    """The block's text from the start of its sentence, at most 3 lines back."""
    if block.section_tag == SectionTag.DISCHARGE_MEDS or _LIST_ITEM.match(
        block.raw_text
    ):
        return block.raw_text
    at = doc.blocks.index(block)
    floor = doc.blocks[max(0, at - 3)].start
    before = doc.text[floor : block.start]
    starts = [m.end() for m in _SENTENCE_START.finditer(before)]
    return doc.text[floor + (starts[-1] if starts else 0) : block.end]


def hospital_reason(doc: Document, block: Block) -> str | None:
    """Why the block is given in hospital, or None. Never in the discharge
    medicines, never on a line that says discharge or home."""
    if block.section_tag == SectionTag.DISCHARGE_MEDS or _HOME.search(block.raw_text):
        return None
    # By section only for running text: a list there is a heading we missed
    # ("Dx: ..." then "Rx on discharge" then "i) Tab. X").
    if block.section_tag == SectionTag.HOSPITAL_COURSE and not _LIST_ITEM.match(
        block.raw_text
    ):
        return "in the hospital course"
    said = _WARD.search(_sentence(doc, block))
    return f"given in hospital ({said[0]})" if said else None


def excluded_lines(doc: Document) -> list[dict[str, Any]]:
    """Medicine-shaped lines left out as given in hospital, with the reason."""
    out = []
    for block in doc.blocks:
        if not medicine_shaped(block.raw_text):
            continue
        reason = hospital_reason(doc, block)
        if reason:
            out.append(
                {"clause_id": block.clause_id, "text": block.raw_text, "reason": reason}
            )
    return out


def missed_blocks(doc: Document, planned: dict[str, int]) -> list[Block]:
    """Medicine-shaped lines holding more medicines than were read from them
    (`planned`: clause_id -> medicines read). A line holds one, or one per form."""
    out = []
    for block in doc.blocks:
        text = block.raw_text
        if not medicine_shaped(text) or hospital_reason(doc, block):
            continue
        if planned.get(block.clause_id, 0) < max(1, len(_FORM.findall(text))):
            out.append(block)
    return out
