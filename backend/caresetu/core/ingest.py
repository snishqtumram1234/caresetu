"""Ingestion: a discharge summary -> numbered blocks (CL001...) with exact offsets.

One block per non-blank line, and one per medicine-table row. Every block's
raw_text is exactly document.text[start:end], and only whitespace is left
outside the blocks, so nothing is lost.

For a .txt file or a string, document.text is the input unchanged. A PDF has no
text of its own to point into, so we build it: one line per printed line, and
one " | "-joined line per table row (docs/phase0.md section 5).

ASSUMPTION: the official input format is not released. The headings and the
table columns below come from the 10 sample PDFs, the FAKE fixtures and the
synthetic batches only.
"""

import csv
import io
import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import pymupdf
from pydantic import BaseModel, ConfigDict

from caresetu.core.emr_json import json_to_text


class SectionTag(StrEnum):
    DISCHARGE_MEDS = "DISCHARGE_MEDS"
    HOSPITAL_COURSE = "HOSPITAL_COURSE"
    WARNING_SIGNS = "WARNING_SIGNS"
    DIET_ACTIVITY = "DIET_ACTIVITY"
    FOLLOW_UP = "FOLLOW_UP"
    DIAGNOSIS = "DIAGNOSIS"
    UNCLASSIFIED = "UNCLASSIFIED"


# Table cells may be shifted by the PDF itself; a human must check the row.
LAYOUT_UNCERTAIN = "LAYOUT_UNCERTAIN"
# Shaped like a heading, but its name is not in HEADINGS or SYNONYMS. It does
# not change the section (it may be a sub-heading such as "Antibiotics:").
UNKNOWN_HEADING = "UNKNOWN_HEADING"
# A line in the medicine section the code did not read: not a heading, rule,
# label line or row, and not joined to a row (Chunk 23). A doctor must read it.
NOT_READ = "NOT_READ"
# A line read by OCR from a scanned page (Chunk 33): a doctor checks it
# against the scan. OCR_UNSURE: OCR was unsure of a word in it.
OCR = "OCR"
OCR_UNSURE = "OCR_UNSURE"
OCR_DPI = 300
# Tesseract's word confidence (0-100) below which a word is "unsure". Chosen
# on one clean scan (CS-0010), where every real word scored above it.
OCR_MIN_CONFIDENCE = 85
WINDOWS_TESSERACT = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")

MEDS_HEADING = "ADVICE ON DISCHARGE MEDICINE"
# Medicine lists whose heading says what they are (Chunk 27): every medicine
# under the first is stopped, every one under the second is the baby's.
STOPPED_HEADING = "STOPPED MEDICINES"
BABY_MEDS_HEADING = "BABY'S MEDICINES"

# The one place that maps headings to tags. Headings outside the spec's tags are
# listed so their text is kept in Block.heading; they tag as UNCLASSIFIED.
HEADINGS: dict[str, SectionTag] = {
    "ICD CODE": SectionTag.UNCLASSIFIED,
    "FINAL DIAGNOSIS": SectionTag.DIAGNOSIS,
    "CHIEF COMPLAINTS & REASON FOR ADMISIION": SectionTag.UNCLASSIFIED,  # template typo
    "CHIEF COMPLAINTS & REASON FOR ADMISSION": SectionTag.UNCLASSIFIED,
    "HISTORY": SectionTag.UNCLASSIFIED,
    "LOCAL EXAMINATION": SectionTag.UNCLASSIFIED,
    "HOSPITAL COURSE & TREATMENT GIVEN": SectionTag.HOSPITAL_COURSE,
    "SURGERY DETAILS": SectionTag.HOSPITAL_COURSE,
    "CONDITION AT DISCHARGE": SectionTag.UNCLASSIFIED,
    "ADVISE ON DISCHARGE": SectionTag.DIET_ACTIVITY,
    "FOLLOW UP DETAIL": SectionTag.FOLLOW_UP,
    "WHEN AND HOW TO OBTAIN EMERGENCY CARE": SectionTag.WARNING_SIGNS,
    "INVESTIGATION": SectionTag.UNCLASSIFIED,
    MEDS_HEADING: SectionTag.DISCHARGE_MEDS,
    STOPPED_HEADING: SectionTag.DISCHARGE_MEDS,
    BABY_MEDS_HEADING: SectionTag.DISCHARGE_MEDS,
    # Not in our template; they end the section before them.
    "PATIENT INFORMATION": SectionTag.UNCLASSIFIED,
    "DISCHARGE SUMMARY": SectionTag.UNCLASSIFIED,
    "ADMITTING DIAGNOSIS": SectionTag.UNCLASSIFIED,
    "ALLERGIES": SectionTag.UNCLASSIFIED,
    "PREPARED BY": SectionTag.UNCLASSIFIED,
}

# Other names for the headings above (Chunk 21). A name is matched whole, after
# upper case, "&" -> "AND" and punctuation -> space; never by part, so
# "MEDICATIONS BEFORE ADMISSION" is not the discharge list.
# ASSUMPTION: common English heading names, not taken from the official data.
SYNONYMS: dict[str, str] = {
    **dict.fromkeys(
        [
            "DIAGNOSIS",
            "DIAGNOSES",
            "DISCHARGE DIAGNOSIS",
            "DISCHARGE DIAGNOSES",
            "DIAGNOSIS AT DISCHARGE",
            "PROVISIONAL FINAL DIAGNOSIS",
            "DX",
        ],
        "FINAL DIAGNOSIS",
    ),
    **dict.fromkeys(
        ["PROVISIONAL DIAGNOSIS", "ADMISSION DIAGNOSIS"], "ADMITTING DIAGNOSIS"
    ),
    **dict.fromkeys(
        [
            "CHIEF COMPLAINT",
            "CHIEF COMPLAINTS",
            "PRESENTING COMPLAINTS",
            "REASON FOR ADMISSION",
        ],
        "CHIEF COMPLAINTS & REASON FOR ADMISSION",
    ),
    **dict.fromkeys(
        [
            "PAST HISTORY",
            "PAST MEDICAL HISTORY",
            "HISTORY OF PRESENT ILLNESS",
            "SOCIAL HISTORY",
            "FAMILY HISTORY",
        ],
        "HISTORY",
    ),
    **dict.fromkeys(
        [
            "EXAMINATION",
            "CLINICAL EXAMINATION",
            "PHYSICAL EXAMINATION",
            "GENERAL EXAMINATION",
            "EXAMINATION ON ADMISSION",
            "ON EXAMINATION",
        ],
        "LOCAL EXAMINATION",
    ),
    **dict.fromkeys(
        [
            "HOSPITAL COURSE",
            "COURSE IN HOSPITAL",
            "COURSE IN THE HOSPITAL",
            "TREATMENT GIVEN",
            "HOSPITAL COURSE AND TREATMENT",
            "SUMMARY OF STAY",
            "BRIEF CLINICAL SUMMARY",
            "CLINICAL SUMMARY",
        ],
        "HOSPITAL COURSE & TREATMENT GIVEN",
    ),
    **dict.fromkeys(
        ["PROCEDURE", "PROCEDURES", "PROCEDURE DONE", "OPERATIVE DETAILS"],
        "SURGERY DETAILS",
    ),
    **dict.fromkeys(
        ["CONDITION ON DISCHARGE", "DISCHARGE CONDITION"], "CONDITION AT DISCHARGE"
    ),
    **dict.fromkeys(
        [
            "ADVICE ON DISCHARGE",
            "DISCHARGE ADVICE",
            "DISCHARGE INSTRUCTIONS",
            "INSTRUCTIONS",
            "ADVICE",
            "DIET",
            "ACTIVITY",
            "DIET AND ACTIVITY",
            "DIET ACTIVITY",
            "LIFESTYLE ADVICE",
            "GENERAL ADVICE",
            "DO S AND DON TS",
        ],
        "ADVISE ON DISCHARGE",
    ),
    **dict.fromkeys(
        [
            "FOLLOW UP",
            "FOLLOWUP",
            "FOLLOW UP DETAILS",
            "FOLLOW UP ADVICE",
            "FOLLOW UP PLAN",
            "FOLLOW UP APPOINTMENTS",
            "NEXT REVIEW",
            "REVIEW",
            "NEXT VISIT",
            "REVISIT",
            "FOLLOW UP APPOINTMENT",
        ],
        "FOLLOW UP DETAIL",
    ),
    **dict.fromkeys(
        [
            "RETURN TO HOSPITAL IMMEDIATELY IF",
            "WARNING SIGNS",
            "DANGER SIGNS",
            "RED FLAG SIGNS",
            "WHEN TO SEEK EMERGENCY CARE",
            "SEEK MEDICAL ATTENTION IF",
            "RED FLAGS",
            "RETURN IMMEDIATELY IF",
            "DANGER SIGNS REPORT TO EMERGENCY",
            "WHEN TO COME BACK URGENTLY",
        ],
        "WHEN AND HOW TO OBTAIN EMERGENCY CARE",
    ),
    **dict.fromkeys(
        [
            "INVESTIGATIONS",
            "LAB INVESTIGATIONS",
            "LABORATORY INVESTIGATIONS",
            "MICROBIOLOGY",
            "IMAGING",
        ],
        "INVESTIGATION",
    ),
    **dict.fromkeys(
        [
            "DISCHARGE MEDICATIONS",
            "DISCHARGE MEDICATION",
            "DISCHARGE MEDICINES",
            "DISCHARGE MEDICINE",
            "MEDICATIONS ON DISCHARGE",
            "MEDICINES ON DISCHARGE",
            "MEDICATIONS AT DISCHARGE",
            "DISCHARGE PRESCRIPTION",
            # Test set 2 (Chunk 27).
            "TAKE HOME MEDICINES",
            "DISCHARGE RX",
            "RX AT DISCHARGE",
            "RX",
            "TT",
            "TREATMENT ADVISED",
            "ADVICE ON DISCHARGE MEDICINES",
            "CHANGES TO OLD MEDICINES",
            # "Adv:" heads the medicines in test set 2's short layout. A line
            # under it with no form or dose is not read as one (_list_cells).
            "ADV",
        ],
        MEDS_HEADING,
    ),
    **dict.fromkeys(
        [
            "DISCONTINUED MEDICATIONS",
            "DISCONTINUED MEDICINES",
            "STOP THE FOLLOWING",
            "MEDICINES STOPPED",
            "MEDICATIONS STOPPED",
        ],
        STOPPED_HEADING,
    ),
    **dict.fromkeys(
        [
            "BABY",
            "BABY MEDICINES",
            "NEWBORN MEDICINES",
            "NEWBORN ADVICE",
            "ADVICE FOR BABY",
        ],
        BABY_MEDS_HEADING,
    ),
    **dict.fromkeys(
        [
            "DEMOGRAPHICS",
            "PATIENT DETAILS",
            "PT DETAILS",
            "IDENTIFICATION",
        ],
        "PATIENT INFORMATION",
    ),
    **dict.fromkeys(
        ["DISCHARGE CARD", "DISCHARGE SUMMARY DISCHARGE CARD"], "DISCHARGE SUMMARY"
    ),
    **dict.fromkeys(["SIGNATURE", "SIGNED BY"], "PREPARED BY"),
}

# Medicine-table column labels -> cell keys. The drug-name column has no label
# in the PDFs and the FAKE fixtures.
COLUMNS: dict[str, str] = {
    "S.NO": "sr_no",
    "MEDICINE": "name",
    "DOSE": "dose",
    "FREQUENCY": "frequency",
    "MORNING": "morning",
    "NOON": "noon",
    "EVENING": "evening",
    "NIGHT": "night",
    "DAYS": "days",
    # Other hospitals' labels (Chunk 22).
    "#": "sr_no",
    "SR.NO": "sr_no",
    "NO": "sr_no",
    "MEDICATION": "name",
    "MEDICATIONS": "name",
    "MEDICINE NAME": "name",
    "DRUG": "name",
    "DRUG NAME": "name",
    "NAME": "name",
    "DOSAGE": "dose",
    "ROUTE": "route",
    "DURATION": "days",
    "STATUS": "status",
    # Test set 2 (Chunk 29).
    "TIMING": "timing",
    "REMARKS": "remarks",
    "QTY": "dose",
    "WHEN": "frequency",
    "FOOD": "timing",
    "FOR": "days",
    "NOTES": "remarks",
}
CELL_KEYS = [
    "sr_no",
    "name",
    "dose",
    "frequency",
    "morning",
    "noon",
    "evening",
    "night",
    "days",
]

# Repeated on every PDF page; never part of the section it lands in.
PAGE_FURNITURE = re.compile(r"(Discharge Summary|Reff Summary|Page \d+ of \d+)")

# A cell may start this far left of its column label (points or characters).
COLUMN_TOLERANCE = 2.0

# A list line's status word: "ON HOLD (do not take until review)".
STATUS = re.compile(
    r"(NEW|CONTINUED?|STOPPED|STOP|DISCONTINUED|ON HOLD|HOLD|HELD|WITHHELD)\b"
    r"\s*(?:\((.*)\))?\.?",
    re.IGNORECASE,
)

Cells = dict[str, str | None]


class Block(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause_id: str
    page: int | None
    section_tag: SectionTag
    heading: str | None
    start: int
    end: int
    raw_text: str
    row_cells: Cells | None = None
    # Only for LAYOUT_UNCERTAIN rows: the reading with the wrapped cell joined
    # and later cells moved up one row. Both readings are as printed.
    row_cells_shifted: Cells | None = None
    flags: list[str] = []


class Document(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    blocks: list[Block]


@dataclass
class _Line:
    start: int
    text: str
    page: int | None = None
    cells: Cells | None = None
    cells_shifted: Cells | None = None
    flags: list[str] = field(default_factory=list)


def ingest_file(path: Path) -> Document:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return ingest_pdf(path)
    if suffix == ".json":  # an EMR export (Chunk 30)
        data = json.loads(path.read_text(encoding="utf-8"))
        return ingest_text(json_to_text(data))
    if suffix in (".txt", ".md"):
        return ingest_text(path.read_text(encoding="utf-8"))
    raise ValueError(f"unsupported input type: {path.name}")


def ingest_text(text: str) -> Document:
    lines = []
    pos = 0
    for raw in text.splitlines(keepends=True):
        lines.append(_Line(start=pos, text=raw.rstrip("\r\n")))
        pos += len(raw)
    return _build(text, lines, parse_tables=True)


def ingest_pdf(path: Path) -> Document:
    lines: list[_Line] = []
    with pymupdf.open(path) as pdf:  # type: ignore[no-untyped-call]
        for page_no, page in enumerate(pdf, start=1):
            lines += _pdf_page_lines(page, page_no)
    pos = 0
    for line in lines:
        line.start = pos
        pos += len(line.text) + 1
    # A scan's OCR text is plain lines: read them like a text file's.
    scanned = any(OCR in line.flags for line in lines)
    return _build("\n".join(line.text for line in lines), lines, parse_tables=scanned)


# --- shared: lines -> blocks --------------------------------------------------


def _name_key(name: str) -> str:
    name = name.upper().replace("&", " AND ")
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", name).split())


_NAMES = {_name_key(h): h for h in HEADINGS} | {
    _name_key(s): h for s, h in SYNONYMS.items()
}
_BULLET = re.compile(r"[-\u2022*+\u2013]\s")
_NUMBER = re.compile(r"(?:\d{1,2}|[A-Z]|[IVX]{1,4})[.)]\s+")
_MARKDOWN = re.compile(r"#{1,6} (?! )")  # "#  Medication" is a table header
_RULE = re.compile(r"[-=_*\s]{3,}")
# An unknown heading is short: a name, not a sentence.
UNKNOWN_MAX_WORDS = 6


@dataclass
class _Heading:
    name: str | None  # a HEADINGS key; None when unknown
    rest: str  # text after the heading on the same line
    strong: bool  # marked as a heading (#, bold, ends ":"), not only by its name


def _parse_heading(text: str) -> _Heading | None:
    """The heading this line starts with, by shape and name; None for body text.

    Shapes: "## Name", "**Name**", "Name:", "Name: text", "3. Name:", or a
    line that is only a known name. A bullet is never a heading.
    """
    line = text.strip()
    upper = line.upper()
    if upper.startswith(MEDS_HEADING):  # also with the table's column labels
        rest = upper[len(MEDS_HEADING) :].lstrip()
        if rest == "" or rest.startswith(":") or "DOSE" in rest:
            return _Heading(MEDS_HEADING, line[len(MEDS_HEADING) :].lstrip(" :"), True)
    if _BULLET.match(line):
        return None
    strong = False
    if bracketed := re.fullmatch(r"\[([^\]]+)\]", line):  # "[Discharge Rx]"
        line, strong = bracketed[1], True
    if m := _MARKDOWN.match(line):
        line, strong = line[m.end() :], True
    if line.startswith(("**", "__")):
        line, strong = line.replace("**", "").replace("__", ""), True
    numbered = _NUMBER.match(line)
    if numbered:
        line = line[numbered.end() :]
    name, colon, rest = line.partition(":")
    known = _NAMES.get(_name_key(name))
    bare = not (strong or colon or numbered)
    if (
        known is not None
        and bare
        and ("(" in name or ")" in name or (" " not in name and name != name.upper()))
    ):
        known = None  # "review)" or "Baby" wrapped from a cell, not a heading
    if known is not None:
        return _Heading(known, rest.strip(), strong or bool(colon))
    if (strong or colon) and not rest.strip() and not numbered:
        return _Heading(None, "", True)
    return None


def match_heading(text: str) -> tuple[str, str] | None:
    """(HEADINGS key, text after the heading) for a line with a known heading."""
    found = _parse_heading(text)
    return (found.name, found.rest) if found and found.name else None


def _is_rule(text: str) -> bool:
    return bool(_RULE.fullmatch(text.strip()))


def _unknown_heading(texts: list[str], i: int) -> bool:
    """Shaped like a heading, with a short name that is not known.

    Shapes: marked ("## Name", "**Name**", "Name:") or boxed (a rule line
    above and below, and a blank line before the box: a one-line section body
    also sits between two rules). It must head some text: an empty field such
    as "Doctor Incharge :" is followed straight away by the next heading.
    """
    line = texts[i].strip()
    found = _parse_heading(line)
    if found is None:
        boxed = (
            0 < i < len(texts) - 1
            and not _is_rule(line)
            and _is_rule(texts[i - 1])
            and _is_rule(texts[i + 1])
            and (i < 2 or not texts[i - 2].strip())
        )
        if not boxed:
            return False
    elif found.name is not None:
        return False
    after = next((t for t in texts[i + 1 :] if t.strip() and not _is_rule(t)), "")
    words = line.strip("#*_: ").split()
    return (
        0 < len(words) <= UNKNOWN_MAX_WORDS
        and not any(c.isdigit() for c in line)
        and bool(after)
        and match_heading(after) is None
    )


def _build(text: str, lines: list[_Line], parse_tables: bool) -> Document:
    blocks: list[Block] = []
    tag, heading = SectionTag.UNCLASSIFIED, None
    columns: list[tuple[str, float]] | None = None  # space-aligned table
    pipe_keys: list[str] | None = None  # pipe table
    # Space table with a labelled name column: the row a wrapped line joins.
    last_row: int | None = None
    rows_seen, centred = 0, False
    texts = [line.text for line in lines]
    for i, line in enumerate(lines):
        content = line.text.strip()
        if not content:
            last_row = None  # a wrapped line follows its row directly
            continue
        if (
            tag == SectionTag.DISCHARGE_MEDS
            and line.cells is None
            and pipe_keys is None
            and not columns
            and match_heading(content) is None
            and (parts := _sentences(line))
        ):
            lines[i : i + 1] = parts
            texts[i : i + 1] = [p.text for p in parts]
            line, content = parts[0], parts[0].text
        start = line.start + len(line.text) - len(line.text.lstrip())
        cells = line.cells
        flags = line.flags
        read = False  # a medicine-section line used without cells of its own
        if PAGE_FURNITURE.fullmatch(content):
            block_tag, block_heading = SectionTag.UNCLASSIFIED, None
        else:
            known = match_heading(content)
            found, rest = known if known else (None, "")
            # Before the first known heading is the patient header (fields).
            if found is None and heading is not None and _unknown_heading(texts, i):
                flags = [*flags, UNKNOWN_HEADING]
            if found is not None:
                tag, heading = HEADINGS[found], found
                columns = (
                    _label_columns(line.text)
                    if MEDS_HEADING in line.text.upper()
                    else None
                )
                pipe_keys, last_row, rows_seen, centred = None, None, 0, False
                if tag == SectionTag.DISCHARGE_MEDS and not _labels_only(rest):
                    flags = [*flags, NOT_READ]  # medicines on the heading's line
            elif parse_tables and tag == SectionTag.DISCHARGE_MEDS:
                values = _pipe_split(content) if "|" in content else []
                indent = len(line.text) - len(line.text.lstrip())
                name_x = dict(columns or []).get("name")
                header = None if values else _header_columns(line.text)
                if values and all(_PIPE_RULE.fullmatch(v) for v in values):
                    read = True  # markdown's "|---|---|" under the labels
                elif re.fullmatch(r"\+[-=+]+\+", content):
                    read = True  # an ASCII table's "+----+----+" border
                elif values and not values[0].isdigit():
                    keys = [_column_key(v) for v in values]
                    if "name" in keys:  # else a note, not the labels
                        pipe_keys, read, rows_seen = keys, True, 0
                    elif pipe_keys is not None and "sr_no" not in pipe_keys:
                        # A table with no number column: rows are numbered here.
                        cells = _pipe_cells(content, pipe_keys)
                        if cells is not None:
                            rows_seen += 1
                            cells["sr_no"] = str(rows_seen)
                elif header is not None:
                    columns, last_row, rows_seen, centred = header, None, 0, False
                    read = True
                elif (content[0].isdigit() or (values and values[0].isdigit())) and (
                    name_x is None or indent < name_x - COLUMN_TOLERANCE
                ):
                    if pipe_keys is not None:
                        cells = _pipe_cells(content, pipe_keys)
                    elif columns:
                        cells, crossed = _aligned_cells(line.text, columns)
                        last_row, rows_seen = len(blocks), rows_seen + 1
                        if centred or crossed:
                            flags = [*flags, LAYOUT_UNCERTAIN]
                    else:
                        cells = _list_cells(content)
                elif (
                    columns
                    and name_x is not None
                    and indent >= name_x - COLUMN_TOLERANCE
                    and not _is_rule(content)
                ):
                    if rows_seen == 0:
                        # Wrapped text above the first row: the table centres
                        # a row's number, so a wrapped line may belong to the
                        # row above or below it. Every row is flagged.
                        centred = True
                    elif last_row is not None and not centred:
                        _continue_row(blocks[last_row], line.text, columns)
                        read = True
                elif pipe_keys is None and not columns:
                    cells = cells or _list_cells(content)
            if (
                found is None
                and tag == SectionTag.DISCHARGE_MEDS
                and cells is None
                and not read
                and UNKNOWN_HEADING not in flags
                and (stop := _stop_cells(content))
            ):
                cells = {"sr_no": "-", **stop}  # unnumbered, like a "-" bullet
            if (
                found is None
                and tag == SectionTag.DISCHARGE_MEDS
                and cells is None
                and not read
                and not _is_rule(content)
                and not _labels_only(content)  # a table's own label row
                and UNKNOWN_HEADING not in flags  # named as a heading already
            ):
                flags = [*flags, NOT_READ]
            block_tag, block_heading = tag, heading
        blocks.append(
            Block(
                clause_id=f"CL{len(blocks) + 1:03d}",
                page=line.page,
                section_tag=block_tag,
                heading=block_heading,
                start=start,
                end=start + len(content),
                raw_text=content,
                row_cells=cells,
                row_cells_shifted=line.cells_shifted,
                flags=flags,
            )
        )
    return Document(text=text, blocks=blocks)


def _label_key(label: str) -> str:
    return " ".join(re.sub(r"[.:]", " ", label.upper()).split())


_LABELS = {_label_key(k): v for k, v in COLUMNS.items()}
_LABEL_WORDS = {w for k in _LABELS for w in k.split()}


def _labels_only(text: str) -> bool:
    """Column labels after the meds heading ("Dose  Frequency  Days"), or nothing."""
    return set(_label_key(text).split()) <= _LABEL_WORDS


_PIPE_RULE = re.compile(r":?-+:?")


def _column_key(label: str) -> str:
    label = label.strip()
    return _LABELS.get(_label_key(label), label.lower())


def _pipe_split(content: str) -> list[str]:
    """Cells of a "|" line. Markdown's outer "|" are not cells; without a
    leading "|" a trailing one ends an empty last cell ("... | NO |")."""
    inner = content.strip()
    if inner.startswith("|"):
        inner = inner[1:-1] if inner.endswith("|") else inner[1:]
    return [v.strip() for v in inner.split("|")]


def _header_columns(text: str) -> list[tuple[str, float]] | None:
    """A table's own label line ("#  Medication  Dose  Frequency"): every piece
    is a column label and the name column is labelled."""
    pieces = [(m.start(), m.group()) for m in re.finditer(r"\S+(?: \S+)*", text)]
    keys = [_LABELS.get(_label_key(p)) for _, p in pieces]
    if len(pieces) < 3 or "name" not in keys:
        return None
    columns = []
    for (x, _), key in zip(pieces, keys, strict=True):
        if key is None:
            return None
        if key != "sr_no":  # the row number is found by its place (_split_columns)
            columns.append((key, float(x)))
    return columns


def _pipe_cells(content: str, keys: list[str]) -> Cells | None:
    values = _pipe_split(content)
    if len(values) != len(keys):
        return None
    return {k: v or None for k, v in zip(keys, values, strict=True)}


def _label_columns(header: str) -> list[tuple[str, float]]:
    """Column key and start position of each label after the meds heading."""
    upper = header.upper()
    after = upper.index(MEDS_HEADING) + len(MEDS_HEADING)
    found = []
    for label, key in COLUMNS.items():
        m = re.search(rf"\b{re.escape(label)}\b", upper[after:])
        if m:
            found.append((key, float(after + m.start())))
    return sorted(found, key=lambda c: c[1])


def _split_columns(
    pieces: list[tuple[float, str]], columns: list[tuple[str, float]]
) -> dict[str, list[int]]:
    """Put each (x, text) piece of one row into its column: key -> piece indices.

    Indices are in x order. The first piece is the Sr. no. when it is a number;
    pieces left of the first label belong to the drug name. A column with no
    piece is missing.
    """
    parts: dict[str, list[int]] = {}
    order = sorted(range(len(pieces)), key=lambda i: pieces[i][0])
    for n, i in enumerate(order):
        x, text = pieces[i]
        if n == 0 and text.strip().isdigit():
            key = "sr_no"
        else:
            key = "name"
            for col_key, col_x in columns:
                if col_x <= x + COLUMN_TOLERANCE:
                    key = col_key
        parts.setdefault(key, []).append(i)
    return parts


def _column_at(x: float, columns: list[tuple[str, float]]) -> str:
    key = "name"
    for col_key, col_x in columns:
        if col_x <= x + COLUMN_TOLERANCE:
            key = col_key
    return key


def _cut_overflow(
    line: str, spans: list[tuple[int, int]], columns: list[tuple[str, float]]
) -> tuple[list[tuple[int, int]], bool]:
    """A cell that runs one space into the next column ("Once daily at bedtime
    Ongoing"): the word that starts under the next label is that column's,
    unless that column has text of its own (then it is the overflow's).

    Also says whether a cell still runs across a column that has no text of
    its own: then the cells after it may sit under the wrong labels, and the
    row is unclear.
    """
    taken = {_column_at(s, columns) for s, _ in spans}
    out, crossed = [], False
    for s, e in spans:
        piece = [(s, e)]
        for key, x in columns:
            if not s < x < e or key in taken:
                continue
            starts = [s + m.start() for m in re.finditer(r"(?<= )\S", line[s:e])]
            cut = next((p for p in starts if x <= p <= x + COLUMN_TOLERANCE), None)
            if cut is not None:
                piece = [(s, cut - 1), (cut, e)]
            else:
                crossed = True
            break
        out += piece
    return out, crossed


def _continue_row(row: Block, text: str, columns: list[tuple[str, float]]) -> None:
    """A wrapped cell's next line: each piece is added to its column's cell."""
    cells = row.row_cells if row.row_cells is not None else {}
    for m in re.finditer(r"\S+(?: \S+)*", text):
        key = _column_at(float(m.start()), columns)
        cells[key] = " ".join(filter(None, [cells.get(key), m.group()]))
    row.row_cells = cells


def _aligned_cells(line: str, columns: list[tuple[str, float]]) -> tuple[Cells, bool]:
    """The row's cells, and whether a cell runs across a column (unclear)."""
    # A piece is a run of text without two spaces in a row. A cell made of more
    # than one piece is cut from the source so its inner spacing is kept.
    spans = [m.span() for m in re.finditer(r"\S+(?: \S+)*", line)]
    spans, crossed = _cut_overflow(line, spans, columns)
    parts = _split_columns([(float(s), line[s:e]) for s, e in spans], columns)
    cells: Cells = dict.fromkeys(CELL_KEYS)
    for key, idx in parts.items():
        cells[key] = line[spans[idx[0]][0] : spans[idx[-1]][1]]
    return cells, crossed


# --- one medicine per line ----------------------------------------------------

_LIST_ITEM = re.compile(
    r"(?:(\d{1,2})[.)]|([-\u2022*\u2013])|RX\s*(\d{1,2})\s*:)\s+(\S.*)", re.IGNORECASE
)
# Words that start a frequency or timing ("1 tablet three times a day").
_FREQ_START = re.compile(
    r"(?<![\w.])(?:Q\.D\.|B\.I\.D\.|T\.I\.D\.|Q\.I\.D\.|H\.S\.|P\.R\.N\.)"
    r"|\b(?:OD|QD|BD|BID|TDS|TID|QID|HS|SOS|PRN|ONCE|TWICE|THRICE|THREE TIMES"
    r"|FOUR TIMES|EVERY|Q\d{1,2}H|AT BED ?TIME|AT NIGHT|IN THE MORNING|AS NEEDED"
    r"|IF NEEDED|IF REQUIRED|WHEN NEEDED|WHEN REQUIRED|BEFORE|AFTER|WITH|DAILY"
    r"|WEEKLY|ALTERNATE|[01\u00bd]-[01\u00bd]-[01\u00bd](?:-[01\u00bd])?"
    r"|[234] TIMES|MORNING AND NIGHT|SUBAH|RAAT KO)\b",  # Chunk 37
    re.IGNORECASE,
)
_DAYS = (
    r"(?:FOR\s+|X\s*)?\d+\s*(?:DAYS?|D|WEEKS?|MONTHS?|YEARS?)\b"
    r"|ONGOING|TO CONTINUE|CONTINUE|LONG TERM|TILL FURTHER ADVICE|LIFE ?LONG"
)
_DAYS_AT_END = re.compile(rf"(?:^|\s)({_DAYS})$", re.IGNORECASE)
_DAYS_FIELD = re.compile(_DAYS, re.IGNORECASE)
_ROUTE_AT_END = re.compile(
    r"\s(ORAL|PO|SUBLINGUAL|S/?L|S/?C|SUBCUT(?:ANEOUS)?|INHALED|TOPICAL)$",
    re.IGNORECASE,
)
_ROUTE_FIELD = re.compile(
    r"ORAL|PO|BY MOUTH|S/?C|SUBCUT(?:ANEOUS)?|IV|IM|S/?L|SUBLINGUAL|INHALED|TOPICAL",
    re.IGNORECASE,
)
# Only a count is read as the dose at the end of a name: "5 mg" stays in it.
_COUNT = (
    r"(?:\d+(?:\.\d+)?|\d+/\d+|[\u00bd\u00bc\u00be])\s*(?:TABS?|TABLETS?|CAPS?|"
    r"CAPSULES?|ML|UNITS?|U|IU|PUFFS?|DROPS?|SPRAYS?|SACHETS?|RESPULES?|TSP|GOLI)\b\.?"
)
_COUNT_AT_END = re.compile(rf"(?:^|\s)({_COUNT})$", re.IGNORECASE)
_COUNT_ANY = re.compile(rf"(?<![\w/]){_COUNT}", re.IGNORECASE)


def _split_top(text: str, seps: tuple[str, ...]) -> list[str]:
    """Split at separators outside brackets."""
    parts, depth, start, i = [], 0, 0, 0
    while i < len(text):
        sep = next((s for s in seps if text.startswith(s, i)), None)
        if text[i] in "([":
            depth += 1
        elif text[i] in ")]":
            depth = max(0, depth - 1)
        elif depth == 0 and sep is not None:
            parts.append(text[start:i])
            i = start = i + len(sep)
            continue
        i += 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def _mask(text: str) -> str:
    return re.sub(r"\(.*?\)", lambda m: " " * len(m[0]), text)


def _peel(text: str, name_first: bool) -> tuple[str, list[tuple[str, str | None]]]:
    """(rest, [(cell key, value)]) of one field.

    The frequency starts at its first timing word (outside brackets) and the
    days end it; a bracket after the days is a remark. With name_first the
    rest is the name, a route word at its end is the route and only a count
    at its end is the dose; otherwise a rest starting with a number is the
    dose. A taper ("30 MG X 3 DAYS, THEN 20 MG") keeps its days in the dose.
    A second count in the frequency ("16 units before breakfast and 8 units
    before dinner", or a taper's "then 3 tablets") means no one dose: none is
    read and the line is flagged.
    """
    rest = text.strip().rstrip(".,")
    dose = freq = days = route = note = None
    read: list[tuple[str, str | None]] = []
    if found := _FREQ_START.search(_mask(rest)):
        freq, rest = rest[found.start() :].strip(), rest[: found.start()].rstrip(" ,")
        tail = re.search(r"\s*\(([^()]*)\)$", freq)
        if tail and _DAYS_AT_END.search(freq[: tail.start()]):
            note, freq = tail[1], freq[: tail.start()]  # "TDS x 5D (via nebuliser)"
        if (end := _DAYS_AT_END.search(freq)) and "THEN" not in freq.upper():
            days, freq = end[1], freq[: end.start(1)].rstrip(" ,") or None
    elif (end := _DAYS_AT_END.search(rest)) and "THEN" not in rest.upper():
        days, rest = end[1], rest[: end.start(1)].rstrip(" ,")
    # Also a taper whose later steps change the dose ("4 tablets OD x 5 days,
    # then 3 tablets ..."): its first dose alone is not the dose (Chunk 32).
    split = bool(freq and _COUNT_ANY.search(_mask(freq)))
    if name_first:
        if (at_end := _ROUTE_AT_END.search(rest)) and freq:
            route, rest = at_end[1], rest[: at_end.start()].rstrip(" ,")
        if count := _COUNT_AT_END.search(rest):
            dose, rest = count[1], rest[: count.start(1)].rstrip(" ,")
    elif rest[:1].isdigit():
        dose, rest = rest, ""
    if split:
        read.append(("unread", f"{dose} {freq}" if dose else freq))
        dose = None
    read += [("dose", dose), ("frequency", freq), ("days", days), ("route", route)]
    return rest.strip(), [*read, ("remarks", note)]


# A stopped or held medicine written as a sentence (Chunk 26). The name must
# start with its form ("Tab.", "INJ"), so "Stop smoking" is never a medicine.
_FORM_WORD = (
    r"(?:TAB|CAP|INJ|INH|SYP|SYR|NEB|OINT|SOL|DROPS?|SUSP|GEL|CREAM|LOTION|SACHET|"
    r"PATCH|SUPP|(?:NASAL |EYE |EAR )?SPRAY|EYE DROPS|EAR DROPS)\b\.?"
)
_FORM = rf"{_FORM_WORD}\s+\S.*?"
# Medicines written as sentences (Chunk 32): a sentence starts with a form
# ("Tab."), a word that only introduces it ("Take", "To take", "Advised") or a
# stop / hold word before a form.
_LEAD = re.compile(r"(?:(?:TO )?TAKE|ADVISED)\s+(?=\S)", re.IGNORECASE)
_SENTENCE_START = re.compile(
    rf"{_LEAD.pattern}|(?:(?:STOP|HOLD|DO NOT TAKE)\s+)?{_FORM_WORD}\s",
    re.IGNORECASE,
)
_FORM_SOON = re.compile(
    rf"(?:(?:STOP|HOLD|DO NOT TAKE)\s+)?(?:[^\s\d]\S*\s+){{0,2}}{_FORM_WORD}\s",
    re.IGNORECASE,
)
# A sentence ends at ". " before a capital, unless the dot ends a form or title.
_SENTENCE_END = re.compile(r"\.\s+(?=[A-Z])")
_NOT_AN_END = re.compile(rf"(?:{_FORM_WORD}|DR\.|MR\.|MRS\.|NO\.|VIT\.)", re.IGNORECASE)
_STOP_LINES = [
    re.compile(
        rf"(?:DO NOT|DON'T) TAKE\s+(?P<name>{_FORM})(?:\s+ANY ?MORE)?", re.IGNORECASE
    ),
    re.compile(rf"(?:STOP|DISCONTINUE)\s+(?P<name>{_FORM})", re.IGNORECASE),
    re.compile(
        rf"(?P<name>{_FORM})\s*[-:\u2013]\s*(?:STOPPED|DISCONTINUED)", re.IGNORECASE
    ),
]
_HOLD_LINE = re.compile(
    rf"(?:HOLD|WITHHOLD)\s+(?P<name>{_FORM})(?:\s+(?P<note>(?:UNTIL|TILL)\s.+))?",
    re.IGNORECASE,
)


# A list line is a medicine only with a form ("Tab.") or a dose in a medicine
# unit (Chunk 27): "Sitz bath twice daily" under "Adv:" is advice, not a drug.
_MEDICINE_HINT = re.compile(
    rf"^{_FORM}|\b\d+(?:\.\d+)?\s*(?:MG|MCG|ML|IU|UNITS?|U|TABS?|TABLETS?|CAPS?|"
    r"CAPSULES?|PUFFS?|DROPS?|RESPULES?|SPRAYS?|SACHETS?|PATCH(?:ES)?)\b",
    re.IGNORECASE,
)


def _stop_cells(text: str) -> Cells | None:
    """ "Do not take Tab. X anymore", "Hold Tab. X until review" -> name + status."""
    text = text.strip().rstrip(".").strip()
    for pattern in _STOP_LINES:
        if m := pattern.fullmatch(text):
            return {"name": m["name"], "status": "STOPPED"}
    if m := _HOLD_LINE.fullmatch(text):
        return {
            "name": m["name"],
            "status": f"ON HOLD ({m['note']})" if m["note"] else "ON HOLD",
        }
    return None


def _sentences(line: _Line) -> list[_Line] | None:
    """A medicine-section line that starts like a medicine sentence -> one line
    per sentence, as printed, each read like a list line; a sentence that is
    not one gets no cells (NOT_READ)."""
    content = line.text.strip()
    if not _SENTENCE_START.match(content):
        return None
    offset = line.start + len(line.text) - len(line.text.lstrip())
    parts, pos = [], 0
    for m in _SENTENCE_END.finditer(content):
        word = content[: m.start() + 1].split()[-1]
        if not _NOT_AN_END.fullmatch(word):
            parts.append((pos, content[pos : m.start() + 1]))
            pos = m.end()
    parts.append((pos, content[pos:]))
    return [
        _Line(offset + at, text, line.page, _sentence_cells(text)) for at, text in parts
    ]


def _sentence_cells(text: str) -> Cells | None:
    """A sentence is read only with a form ("Tab.", "Drops") in its first
    words: "Take Levofloxacin 750 mg ... and keep Lisinopril" may hold two."""
    body = _LEAD.sub("", text, count=1)
    if not _FORM_SOON.match(body):
        return None
    if body.endswith(".") and not re.search(r"(?:\b\w\.){2,}$", body):
        body = body[:-1]  # the full stop, not an abbreviation's ("b.i.d.")
    return _list_cells(f"- {body}")


def _list_cells(content: str) -> Cells | None:
    """One medicine per line: "1. NAME - DOSE - FREQUENCY - DAYS" (or with ";"
    or ","), or "- Tab X 5 mg 1 tab OD x 5 days" read from the right.

    Fields are known by their words, not their order. A field that is not
    understood, or a second dose or duration, is kept in "unread".
    """
    item = _LIST_ITEM.fullmatch(content)
    if item is None:
        return None
    number, text = item[1] or item[2] or item[3], item[4]
    if stop := _stop_cells(text):
        return {"sr_no": number, **stop}
    if not _MEDICINE_HINT.search(text):
        return None
    fields = _split_top(text, (" - ", " \u2013 ", " \u2014 ", "; "))
    if len(fields) == 1:
        fields = _split_top(text, (", ",))
    found: dict[str, list[str]] = {}
    whole = len(fields) == 1 or bool(_FREQ_START.search(_mask(fields[0])))
    if whole:  # name, dose and frequency in the first field; the rest remarks
        name, read = _peel(fields[0], name_first=True)
    else:
        name, read = fields[0], []
    for part in fields[1:]:
        upper = " ".join(part.upper().rstrip(".").split())
        if STATUS.fullmatch(upper):
            read.append(("status", part))
        elif _DAYS_FIELD.fullmatch(upper):
            read.append(("days", part))
        elif _ROUTE_FIELD.fullmatch(upper):
            read.append(("route", part))
        elif whole:
            read.append(("remarks", part))
        else:
            rest, more = _peel(part, name_first=False)
            read += [*more, ("unread", rest)]
    for key, value in read:
        if value:
            found.setdefault(key, []).append(value)
    if not name:
        return None
    cells: Cells = {"sr_no": number, "name": name}
    unread = found.pop("unread", [])
    for key, values in found.items():
        if key == "remarks":
            cells[key] = "; ".join(values)
        elif key == "frequency" or len(values) == 1:
            cells[key] = " ".join(values)
        else:
            unread += values
    cells["unread"] = "; ".join(unread) or None
    return cells


def _join(pieces: list[str]) -> str:
    out = ""
    for piece in pieces:
        if out and not out[-1].isspace() and not piece[:1].isspace():
            out += " "
        out += piece
    return out


# --- PDF ----------------------------------------------------------------------

_Piece = tuple[float, float, float, str]  # x0, y0, y1, text


def tesseract() -> str | None:
    """The Tesseract program, or None: then a scanned page stays unread."""
    if found := shutil.which("tesseract"):
        return found
    return str(WINDOWS_TESSERACT) if WINDOWS_TESSERACT.exists() else None


def _tsv_pieces(tsv: str, scale: float) -> tuple[list[_Piece], set[str]]:
    """Tesseract's TSV words -> one piece per OCR line (PDF points), and the
    words it was unsure of."""
    lines: dict[tuple[str, str, str], list[dict[str, str]]] = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] == "5" and row["text"].strip():
            key = (row["block_num"], row["par_num"], row["line_num"])
            lines.setdefault(key, []).append(row)
    pieces: list[_Piece] = []
    unsure: set[str] = set()
    for words in lines.values():
        x0 = min(int(w["left"]) for w in words) * scale
        y0 = min(int(w["top"]) for w in words) * scale
        y1 = max(int(w["top"]) + int(w["height"]) for w in words) * scale
        pieces.append((x0, y0, y1, " ".join(w["text"] for w in words)))
        unsure |= {w["text"] for w in words if float(w["conf"]) < OCR_MIN_CONFIDENCE}
    return pieces, unsure


def _ocr_pieces(page: pymupdf.Page) -> tuple[list[_Piece], set[str]]:
    exe = tesseract()
    if exe is None:
        return [], set()
    png = page.get_pixmap(dpi=OCR_DPI).tobytes("png")  # type: ignore[no-untyped-call]
    tsv = subprocess.run(
        [exe, "stdin", "stdout", "--psm", "6", "tsv"],
        input=png,
        capture_output=True,
        check=True,
        timeout=120,
    ).stdout.decode("utf-8")
    return _tsv_pieces(tsv, scale=72 / OCR_DPI)


def _pdf_page_lines(page: pymupdf.Page, page_no: int) -> list[_Line]:
    pieces: list[_Piece] = []
    for block in page.get_text("dict")["blocks"]:  # type: ignore[no-untyped-call]
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"])
            if text.strip():
                x0, y0, _, y1 = line["bbox"]
                pieces.append((x0, y0, y1, text))
    if pieces or not page.get_images():  # type: ignore[no-untyped-call]
        return _piece_lines(pieces, page_no)
    # A scanned page: only an image, no text.
    pieces, unsure = _ocr_pieces(page)
    lines = _piece_lines(pieces, page_no)
    for line in lines:
        words = set(line.text.split())
        line.flags = [*line.flags, OCR, *([OCR_UNSURE] if words & unsure else [])]
    return lines


def _piece_lines(pieces: list[_Piece], page_no: int) -> list[_Line]:

    header = next(
        (p for p in pieces if p[3].strip().upper().startswith(MEDS_HEADING)), None
    )
    table: list[_Line] = []
    if header is not None:
        table, used = _pdf_table(pieces, header, page_no)
        at = header[1]
    else:
        table, used, at = _pdf_label_table(pieces, page_no)
    pieces = [p for p in pieces if id(p) not in used]

    rows = _group_rows(pieces)
    lines = [_Line(0, _join([p[3] for p in sorted(r)]).rstrip(), page_no) for r in rows]
    if not table:
        return lines
    # table lines replace the header's printed line at its position
    before = [ln for ln, r in zip(lines, rows, strict=True) if r[0][1] < at]
    after = [ln for ln, r in zip(lines, rows, strict=True) if r[0][1] >= at]
    return before + table + after


def _pdf_label_table(
    pieces: list[_Piece], page_no: int
) -> tuple[list[_Line], set[int], float]:
    """A table whose labels are a printed row of their own ("Medicine Dose
    Frequency ...", test set 2, Chunk 29) and whose rows have no number.

    A row starts where its frequency cell is printed; a line printed below it
    in a column (a wrapped cell) joins that row's cell. The table ends at the
    first line printed left of its first column (the next heading).
    """
    for row in _group_rows(pieces):
        labels = sorted(row)
        keys = [_LABELS.get(_label_key(p[3].strip())) for p in labels]
        if len(labels) >= 3 and None not in keys and "name" in keys:
            break
    else:
        return [], set(), 0.0
    columns = [(str(k), p[0]) for k, p in zip(keys, labels, strict=True)]
    first_x, top = columns[0][1], max(p[2] for p in labels)
    body: list[_Piece] = []
    for p in sorted((p for p in pieces if p[1] >= top - 1 and p not in labels),
                    key=lambda p: p[1]):  # fmt: skip
        if p[0] < first_x - COLUMN_TOLERANCE:
            break
        body.append(p)
    starter = dict(columns).get("frequency", columns[1][1])
    starts = sorted(
        {round(p[1], 1) for p in body if abs(p[0] - starter) <= COLUMN_TOLERANCE}
    )
    texts: list[dict[str, list[str]]] = [{} for _ in starts]
    for p in body:
        row_at = [i for i, y in enumerate(starts) if y <= p[1] + 1]
        if not row_at:
            continue
        key = _column_at(p[0], columns)
        texts[row_at[-1]].setdefault(key, []).append(p[3].strip())
    header_line = _join([p[3] for p in labels]).rstrip()
    out = [_Line(0, header_line, page_no)]
    for i, cells_text in enumerate(texts):
        cells: Cells = dict.fromkeys(CELL_KEYS)
        cells |= {k: " ".join(v) or None for k, v in cells_text.items()}
        cells["sr_no"] = str(i + 1)
        text = " | ".join(cells.get(k) or "" for k, _ in columns)
        out.append(_Line(0, text, page_no, cells))
    return out, {id(p) for p in [*labels, *body]}, labels[0][1]


def _group_rows(pieces: list[_Piece]) -> list[list[_Piece]]:
    """Pieces whose vertical centre falls inside a row's first piece share a row."""
    rows: list[list[_Piece]] = []
    for p in sorted(pieces, key=lambda p: (p[1] + p[2]) / 2):
        centre = (p[1] + p[2]) / 2
        if rows and rows[-1][0][1] <= centre <= rows[-1][0][2]:
            rows[-1].append(p)
        else:
            rows.append([p])
    return rows


def _pdf_table(
    pieces: list[_Piece], header: _Piece, page_no: int
) -> tuple[list[_Line], set[int]]:
    """Rebuild the medicine table from piece positions (docs/phase0.md section 5).

    Rows are anchored by the Sr. no. pieces. A line printed below the last row
    means a cell wrapped and the PDF drew every later cell in that column one
    row too low. Then both readings are kept and the rows are flagged; a
    cut-off cell is never completed.
    """
    centre = (header[1] + header[2]) / 2
    labels = [p for p in pieces if p is not header and p[1] <= centre <= p[2]]
    columns = sorted(
        (
            (COLUMNS[p[3].strip().upper()], p[0])
            for p in labels
            if p[3].strip().upper() in COLUMNS
        ),
        key=lambda c: c[1],
    )
    first_x = columns[0][1] if columns else header[0]
    anchors = sorted(
        (
            p
            for p in pieces
            if p[1] > header[2] and p[0] < first_x and p[3].strip().isdigit()
        ),
        key=lambda p: p[1],
    )
    used = {id(header)} | {id(p) for p in labels}
    if not anchors:
        header_line = _join([p[3] for p in sorted([header, *labels])]).rstrip()
        return [_Line(0, header_line, page_no)], used

    height = anchors[0][2] - anchors[0][1]
    limit = anchors[-1][1] + 1.6 * height  # one extra printed line at most
    slots: list[list[_Piece]] = [[] for _ in range(len(anchors) + 1)]  # last = orphans
    for p in pieces:
        if p[1] <= header[2] or p[1] > limit or id(p) in used:
            continue
        nearest = min(range(len(anchors)), key=lambda i: abs(anchors[i][1] - p[1]))
        if abs(anchors[nearest][1] - p[1]) < 0.6 * height:
            slots[nearest].append(p)
        elif p[1] > anchors[-1][1]:
            slots[-1].append(p)
        else:
            continue
        used.add(id(p))

    # raw keeps each cell as printed, trailing space included (it marks a wrap)
    raw: list[dict[str, str | None]] = []
    for slot in slots:
        parts = _split_columns([(p[0], p[3]) for p in slot], columns)
        raw.append(
            {
                k: _join([slot[i][3] for i in parts[k]]) if k in parts else None
                for k in CELL_KEYS
            }
        )
    rows: list[Cells] = [
        {k: (v.strip() or None) if v else None for k, v in r.items()} for r in raw
    ]
    shifted: list[Cells | None] = [None] * len(slots)
    flagged = [False] * len(slots)
    orphan_keys = [k for k in CELL_KEYS if rows[-1][k] is not None]
    if orphan_keys:
        flagged[-1] = True
        wrap = _wrapped_row(raw, orphan_keys)
        for i in range(wrap if wrap is not None else 0, len(anchors)):
            flagged[i] = True
        if wrap is not None:
            for i in range(wrap, len(anchors)):
                alt = dict(rows[i])
                for k in orphan_keys:
                    below = raw[i + 1][k] or ""
                    alt[k] = (
                        ((raw[i][k] or "") + below).strip()
                        if i == wrap
                        else below.strip()
                    )
                    alt[k] = alt[k] or None
                shifted[i] = alt

    header_line = _join([p[3] for p in sorted([header, *labels])]).rstrip()
    out = [_Line(0, header_line, page_no)]
    for i, cells in enumerate(rows):
        if i == len(anchors) and not orphan_keys:
            break
        text = " | ".join(cells[k] or "" for k in CELL_KEYS)
        out.append(
            _Line(
                0,
                text,
                page_no,
                cells,
                shifted[i],
                [LAYOUT_UNCERTAIN] if flagged[i] else [],
            )
        )
    return out, used


def _wrapped_row(raw: list[dict[str, str | None]], keys: list[str]) -> int | None:
    """The row whose cell wrapped: the one printed line ending in a space.

    Only one wrapped cell in one column is handled; anything else returns None
    and the whole table is flagged with no shifted reading.
    """
    if len(keys) != 1:
        return None
    ends = [i for i, r in enumerate(raw[:-1]) if (r[keys[0]] or "x")[-1].isspace()]
    return ends[0] if len(ends) == 1 else None
