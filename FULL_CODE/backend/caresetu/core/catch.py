"""Chunk 38: look again at every line that may hold a missed medicine.

After the rules, the finder and the model have built the plan, each line the
net (`net.py`) still finds is read again: GLiNER on the line alone, then on
the line with its neighbours (never a lower threshold: that invents names),
then one AI call for all lines still missed. A name the AI gives is used only
if it is written in that line. Every medicine found here goes through the same
field reader and checks as any other, and is named for a person. A line no
look reads is named for a person.
"""

import json
from collections import Counter
from collections.abc import Callable

from caresetu.core.extract import LLM
from caresetu.core.finder import TAKE, Finder, Mark
from caresetu.core.ingest import NOT_READ, Block, Document
from caresetu.core.net import MISSED, missed_blocks
from caresetu.core.pieces import finder_medicines
from caresetu.core.schema import CarePlan

AI_PROMPT = """Each line below is from a hospital discharge summary. Our code
thinks it may name a medicine but could not read one. For each line, copy every
medicine name exactly as it is written in that line, with its strength if it is
written right after the name. Copy only: never add, correct or guess a name. A
line with no medicine name gets an empty list.
Reply with JSON only: {"lines": [{"clause_id": "CL001", "names": ["..."]}]}

LINES:
"""

Span = Callable[[Document, Block], tuple[int, int]]


def _alone(doc: Document, block: Block) -> tuple[int, int]:
    return block.start, block.end


def _with_neighbours(doc: Document, block: Block) -> tuple[int, int]:
    at = doc.blocks.index(block)
    before = doc.blocks[max(0, at - 1)]
    after = doc.blocks[min(len(doc.blocks) - 1, at + 1)]
    return before.start, after.end


def _missed(doc: Document, plan: CarePlan) -> list[Block]:
    return missed_blocks(doc, Counter(m.clause_id for m in plan.medicines))


def _look(
    doc: Document, plan: CarePlan, finder: Finder, span: Span, name: str
) -> list[str]:
    marks = []
    for block in _missed(doc, plan):
        start, end = span(doc, block)
        for m in finder(doc.text[start:end]):
            mark = Mark(start + m.start, start + m.end, m.label)
            if mark.start < block.end and mark.end > block.start:
                marks.append(mark)
    found, notes = finder_medicines(doc, marks, plan.medicines)
    plan.medicines += found
    return notes + [
        f"{m.clause_id} {m.drug_name_source}: found only on a {name}, check it"
        for m in found
    ]


def _ask_ai(doc: Document, plan: CarePlan, llm: LLM) -> list[str]:
    blocks = {b.clause_id: b for b in _missed(doc, plan)}
    if not blocks:
        return []
    lines = "\n".join(f"{c} {' '.join(b.raw_text.split())}" for c, b in blocks.items())
    try:
        reply = json.loads(llm(AI_PROMPT + lines + "\n").strip())
        entries = [(e["clause_id"], list(e["names"])) for e in reply["lines"]]
    except Exception as err:  # noqa: BLE001 - quota or bad reply: the lines stay named
        return [f"{MISSED}: the AI look failed [{type(err).__name__}]"]
    marks, notes = [], []
    for clause, names in entries:
        block = blocks.get(clause)
        if block is None:
            continue
        line = doc.text[block.start : block.end].upper()
        for name in names:
            at = line.find(" ".join(str(name).split()).upper())
            if at < 0 or not str(name).strip():
                notes.append(
                    f"{clause} the AI named {name!r}, which is not written in the "
                    "line; not used"
                )
                continue
            start = block.start + at
            marks.append(Mark(start, start + len(" ".join(str(name).split())), TAKE))
    found, more = finder_medicines(doc, marks, plan.medicines)
    plan.medicines += found
    return [
        *notes,
        *more,
        *(
            f"{m.clause_id} {m.drug_name_source}: found by the AI on a line our "
            "readers missed, check it"
            for m in found
        ),
    ]


def catch_missed(
    doc: Document, plan: CarePlan, finder: Finder | None, llm: LLM | None
) -> list[str]:
    """Adds the medicines found on a second, third and AI look to the plan;
    returns the notes, one per line still not read."""
    notes: list[str] = []
    if finder is not None:
        notes += _look(doc, plan, finder, _alone, "second look")
        notes += _look(doc, plan, finder, _with_neighbours, "third look")
    if llm is not None:
        notes += _ask_ai(doc, plan, llm)
    notes += [
        f"{b.clause_id} {MISSED}: no reader found a medicine on this line, check "
        f"it: {b.raw_text}"
        for b in _missed(doc, plan)
        if NOT_READ not in b.flags  # already named as not read
    ]
    return notes
