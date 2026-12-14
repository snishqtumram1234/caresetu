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

import re
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import pymupdf
from pydantic import BaseModel, ConfigDict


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

MEDS_HEADING = "ADVICE ON DISCHARGE MEDICINE"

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
        ["DIAGNOSIS", "DIAGNOSES", "DISCHARGE DIAGNOSIS", "DISCHARGE DIAGNOSES"],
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
        ],
        MEDS_HEADING,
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
    if suffix == ".txt":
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
    return _build("\n".join(line.text for line in lines), lines, parse_tables=False)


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
    if m := _MARKDOWN.match(line):
        line, strong = line[m.end() :], True
    if line.startswith(("**", "__")):
        line, strong = line.replace("**", "").replace("__", ""), True
    numbered = _NUMBER.match(line)
    if numbered:
        line = line[numbered.end() :]
    name, colon, rest = line.partition(":")
    known = _NAMES.get(_name_key(name))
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
    texts = [line.text for line in lines]
    for i, line in enumerate(lines):
        content = line.text.strip()
        if not content:
            continue
        start = line.start + len(line.text) - len(line.text.lstrip())
        cells = line.cells
        flags = line.flags
        if PAGE_FURNITURE.fullmatch(content):
            block_tag, block_heading = SectionTag.UNCLASSIFIED, None
        else:
            known = match_heading(content)
            found = known[0] if known else None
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
                pipe_keys = None
            elif parse_tables and tag == SectionTag.DISCHARGE_MEDS:
                if "|" in content and not content[0].isdigit():
                    pipe_keys = [_column_key(c) for c in content.split("|")]
                elif content[0].isdigit():
                    if pipe_keys is not None:
                        cells = _pipe_cells(content, pipe_keys)
                    elif columns:
                        cells = _aligned_cells(line.text, columns)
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


def _column_key(label: str) -> str:
    label = label.strip()
    return COLUMNS.get(label.upper(), label.lower())


def _pipe_cells(content: str, keys: list[str]) -> Cells | None:
    values = [v.strip() for v in content.split("|")]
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


def _aligned_cells(line: str, columns: list[tuple[str, float]]) -> Cells:
    # A piece is a run of text without two spaces in a row. A cell made of more
    # than one piece is cut from the source so its inner spacing is kept.
    spans = [m.span() for m in re.finditer(r"\S+(?: \S+)*", line)]
    parts = _split_columns([(float(s), line[s:e]) for s, e in spans], columns)
    cells: Cells = dict.fromkeys(CELL_KEYS)
    for key, idx in parts.items():
        cells[key] = line[spans[idx[0]][0] : spans[idx[-1]][1]]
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


def _pdf_page_lines(page: pymupdf.Page, page_no: int) -> list[_Line]:
    pieces: list[_Piece] = []
    for block in page.get_text("dict")["blocks"]:  # type: ignore[no-untyped-call]
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"])
            if text.strip():
                x0, y0, _, y1 = line["bbox"]
                pieces.append((x0, y0, y1, text))

    header = next(
        (p for p in pieces if p[3].strip().upper().startswith(MEDS_HEADING)), None
    )
    table: list[_Line] = []
    if header is not None:
        table, used = _pdf_table(pieces, header, page_no)
        pieces = [p for p in pieces if id(p) not in used]

    rows = _group_rows(pieces)
    lines = [_Line(0, _join([p[3] for p in sorted(r)]).rstrip(), page_no) for r in rows]
    if header is None:
        return lines
    # table lines replace the header's printed line at its position
    before = [ln for ln, r in zip(lines, rows, strict=True) if r[0][1] < header[1]]
    after = [ln for ln, r in zip(lines, rows, strict=True) if r[0][1] >= header[1]]
    return before + table + after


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
