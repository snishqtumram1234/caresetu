"""What the code read in one summary (Chunk 23): the sections it found, where
each medicine came from, and the medicine-section lines it did not read."""

from typing import Any

from caresetu.core.ingest import (
    _LIST_ITEM,
    NOT_READ,
    PAGE_FURNITURE,
    UNKNOWN_HEADING,
    Block,
    Document,
)
from caresetu.core.net import excluded_lines
from caresetu.core.schema import CarePlan


def _shape(block: Block | None) -> str:
    if block is None or block.row_cells is None:
        return "text, read by the model"
    if block.page is not None:
        return "PDF table"
    if "|" in block.raw_text:
        return "pipe table"
    return "list" if _LIST_ITEM.fullmatch(block.raw_text) else "space table"


def read_report(doc: Document, plan: CarePlan) -> dict[str, Any]:
    blocks = {b.clause_id: b for b in doc.blocks}
    sections, last = [], None
    for b in doc.blocks:
        if b.heading and b.heading != last and not PAGE_FURNITURE.fullmatch(b.raw_text):
            sections.append({"clause_id": b.clause_id, "heading": b.heading})
            last = b.heading
    return {
        "sections": sections,
        # Medicine-shaped lines left out as given in hospital (Chunk 38).
        "excluded": excluded_lines(doc),
        "unknown_headings": [
            {"clause_id": b.clause_id, "text": b.raw_text}
            for b in doc.blocks
            if UNKNOWN_HEADING in b.flags
        ],
        "medicines": [
            {
                "clause_id": m.clause_id,
                "name": m.drug_name_source,
                "read_from": _shape(blocks.get(m.clause_id)),
            }
            for m in plan.medicines
        ],
        "not_read": [
            {"clause_id": b.clause_id, "text": b.raw_text}
            for b in doc.blocks
            if NOT_READ in b.flags
        ],
    }
