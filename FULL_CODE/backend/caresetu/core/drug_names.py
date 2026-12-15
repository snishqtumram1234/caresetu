"""Safety net (Chunk 31): a drug named in the summary but missing from the plan
is named in a review note, whatever the layout.

Every line is searched for the brand and generic names of a drug table.
Hospital-only lines are skipped: the hospital course, and lines given in
hospital (IV, IM, stat, infusion, received, given) or naming an allergy. A
name counts as in the plan when a planned medicine names it, or names its
brand or generic. Nothing is added to the plan; a doctor checks the line.

Assumption: the official drug table is not released; until it is, the test
set's table (columns brand, generic) is used.
"""

import csv
import re
from functools import cache
from pathlib import Path

from caresetu.core.ingest import Document, SectionTag

TABLE = (
    Path(__file__).resolve().parents[3]
    / "testdata"
    / "synthetic"
    / "reference"
    / "drug_table.csv"
)
DRUG_NOTE = "drug named here is not in the plan"
SKIPPED = {SectionTag.HOSPITAL_COURSE, SectionTag.DIAGNOSIS}
IN_HOSPITAL = re.compile(
    r"\b(IV|IM|STAT|INFUSION|RECEIVED|GIVEN|ALLERG\w*)\b", re.IGNORECASE
)


def _brand(name: str) -> str:
    """ "Janumet 50/500" -> "JANUMET": the strength is not part of the name."""
    words = name.upper().split()
    while len(words) > 1 and words[-1][0].isdigit():
        words.pop()
    return " ".join(words)


class Names(dict[str, set[str]]):
    """Each name (upper case) -> itself and the names for the same medicine."""

    brands: set[str]


def load_names(path: Path) -> Names:
    groups: dict[str, set[str]] = {}
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            brand = _brand(row["brand"])
            groups.setdefault(brand, {brand}).add(row["generic"].strip().upper())
    names = Names()
    names.brands = set(groups)
    for group in groups.values():
        for name in group:
            names.setdefault(name, set()).update(group)
    return names


@cache
def table_names() -> Names:
    return load_names(TABLE)


def _found(text: str, names: Names) -> list[str]:
    """The names in a line, as written, in reading order. A brand counts only
    with a capital first letter ("pan" is a word, "Pan" a brand); a generic
    printed after its brand ("Ecosprin AV (Aspirin)") is that brand's, and a
    name inside a longer one ("Glycomet" in "Glycomet-GP") is not counted."""
    hits: list[tuple[int, int, str, str]] = []
    for name in names:
        for m in re.finditer(rf"\b{re.escape(name)}\b", text, re.IGNORECASE):
            if name in names.brands and m[0][0].islower():
                continue
            hits.append((m.start(), m.end(), name, m[0]))
    out: list[str] = []
    seen: set[str] = set()
    for start, end, name, written in sorted(hits):
        if any(s <= start and end <= e and e - s > end - start for s, e, *_ in hits):
            continue
        of_a_seen_brand = any(name in names[b] for b in seen & names.brands)
        if name in seen or (name not in names.brands and of_a_seen_brand):
            continue
        seen.add(name)
        out.append(written)
    return out


def unplanned_drugs(doc: Document, planned: list[str], names: Names) -> list[str]:
    plan_text = " ".join(planned).upper()

    def in_plan(name: str) -> bool:
        return any(
            re.search(rf"\b{re.escape(n)}\b", plan_text) for n in names[name.upper()]
        )

    notes = []
    for block in doc.blocks:
        if block.section_tag in SKIPPED or IN_HOSPITAL.search(block.raw_text):
            continue
        missing = [n for n in _found(block.raw_text, names) if not in_plan(n)]
        if missing:
            notes.append(
                f"{block.clause_id} {DRUG_NOTE}: {', '.join(missing)}; "
                f"check the line: {block.raw_text}"
            )
    return notes
