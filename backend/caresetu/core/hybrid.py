"""Feature 1, hybrid: rules copy the structured parts, the LLM reads the rest.

The LLM only says what the rules cannot: STOP / HOLD / CONTINUE, medicines
written outside the table, mother or baby, tapers, and diet / activity advice.
It can never change a table row's name, dose, frequency or duration. Without a
usable reply the rules' plan is returned and the gaps are listed for review.
"""

import json
import re

from pydantic import BaseModel, ConfigDict

from caresetu.core.catch import catch_missed
from caresetu.core.drug_names import table_names, unplanned_drugs
from caresetu.core.extract import LLM
from caresetu.core.finder import Finder
from caresetu.core.ingest import (
    NOT_READ,
    OCR,
    UNKNOWN_HEADING,
    Document,
    SectionTag,
    match_heading,
)
from caresetu.core.pieces import finder_medicines, name_key
from caresetu.core.rules import follow_ups, table_medicines, warning_signs
from caresetu.core.schema import (
    CarePlan,
    DietActivity,
    FollowUp,
    MedAction,
    Medicine,
    Polarity,
    Subject,
    TaperPhase,
    WarningSign,
)

# Lab results and examination findings hold no instructions.
SKIPPED_HEADINGS = {"INVESTIGATION", "LOCAL EXAMINATION"}


class RowNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause_id: str
    med_action: MedAction
    patient_subject: Subject
    conditional_note: str | None = None
    taper_phases: list[TaperPhase] = []


class OtherMedicine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause_id: str
    raw_quote: str
    name: str
    med_action: MedAction
    patient_subject: Subject
    dose_quantity: str | None = None
    frequency_text: str | None = None
    conditional_note: str | None = None


class Leftovers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row_notes: list[RowNote]
    other_medicines: list[OtherMedicine]
    warning_signs: list[WarningSign]
    diet_activity: list[DietActivity]
    follow_ups: list[FollowUp]


RULES = """You read a hospital discharge summary given as numbered blocks.
The medicine table, the emergency-care warning signs and the follow-up section
are already copied by code. Report only what is left, as JSON with all five keys
(use [] when there is nothing).

1. Never guess. Copy text as written. Unstated -> null.
2. row_notes: one entry for a table row ONLY when the text shows it is something
   other than a new medicine for the patient: CONTINUE (already took it before
   admission), STOP, HOLD, PRN_SOS (only if needed), a tapering dose, or meant
   for the MOTHER or BABY. Its clause_id is the table row's own block (the one
   with "name:").
3. other_medicines: medicines NOT in the table that the summary says to stop,
   hold or take after discharge. Never list medicines given only in hospital.
   A medicine named only in the text goes here, never in row_notes, even when
   it is stopped.
4. diet_activity: every diet, activity and care instruction. category DIET,
   ACTIVITY or OTHER; polarity DO or AVOID; a "do not" instruction is AVOID.
   Notes that are not instructions (e.g. a pending report) are left out.
5. warning_signs and follow_ups: only those written outside their own sections.

Every entry has the clause_id of its block and raw_quote copied from it.
Reply with JSON only, matching this JSON schema:
"""


_STOP_VERB = re.compile(r"\b(?:STOP\w*|HOLD|HELD|WITHH\w*|DISCONTINU\w*)\b")


def _said_as_advice(other: OtherMedicine, advice: list[DietActivity]) -> bool:
    """A general "DO NOT TAKE ASPIRIN" that the model also gave as an AVOID
    advice line (FAKE0033): the advice line carries it, so it is not listed
    again as a stopped medicine. Never when the line says STOP or HOLD."""
    name = other.name.upper().split()[0]
    return any(
        a.clause_id == other.clause_id
        and a.polarity == Polarity.AVOID
        and re.search(rf"\b{re.escape(name)}\b", a.raw_quote.upper())
        and not _STOP_VERB.search(a.raw_quote.upper())
        for a in advice
    )


def build_leftover_prompt(doc: Document) -> str:
    lines = []
    for b in doc.blocks:
        if b.heading in SKIPPED_HEADINGS:
            continue
        if b.row_cells and b.row_cells.get("name"):
            cells = b.row_cells
            text = f"name: {cells['name']} | frequency: {cells.get('frequency') or '(empty)'}"
        else:
            text = b.raw_text
        lines.append(f"{b.clause_id} [{b.section_tag}] {text}")
    schema = json.dumps(Leftovers.model_json_schema(), separators=(",", ":"))
    return f"{RULES}{schema}\n\nSUMMARY BLOCKS:\n" + "\n".join(lines) + "\n"


def _parse(reply: str, doc: Document) -> Leftovers:
    found = Leftovers.model_validate_json(reply.strip())
    known = {b.clause_id for b in doc.blocks}
    items: list[RowNote | OtherMedicine | WarningSign | DietActivity | FollowUp] = [
        *found.row_notes,
        *found.other_medicines,
        *found.warning_signs,
        *found.diet_activity,
        *found.follow_ups,
    ]
    for item in items:  # "017" for CL017: one real id, so not a guess
        if item.clause_id not in known and f"CL{item.clause_id}" in known:
            item.clause_id = f"CL{item.clause_id}"
    unknown = sorted({i.clause_id for i in items} - known)
    if unknown:
        raise ValueError(f"clause_id not in the summary: {', '.join(unknown)}")
    return found


def _ask(doc: Document, llm: LLM) -> Leftovers:
    prompt = build_leftover_prompt(doc)
    reply = llm(prompt)
    try:
        return _parse(reply, doc)
    except ValueError as err:
        # the previous reply is not sent back: it would double the request size
        return _parse(
            llm(f"{prompt}\nA reply was rejected: {err}\nReturn correct JSON."), doc
        )


# Starts the review note when the model did not read the sentences.
UNREAD = "not read (no LLM)"
# Starts the review note when the code found no medicine table: the model is
# told the table is copied by code, so the plan may have no medicines at all.
NO_TABLE = "no medicine table found"
# Starts the note for a gap in a medicine list's numbers ("2)" with no "1)"):
# OCR, or a cut page, can lose a whole line (Chunk 33).
NUMBER_GAP = "medicine list skips number"
SCANNED = "read from a scanned page"
_ITEM_NUMBER = re.compile(r"(\d{1,2})[.)]\s")


def hybrid(
    doc: Document, llm: LLM | None, finder: Finder | None = None
) -> tuple[CarePlan, list[str]]:
    medicines, review = table_medicines(doc)
    if finder is not None:  # medicines outside tables and lists (Chunk 37)
        extra, notes = finder_medicines(doc, finder(doc.text), medicines)
        medicines += extra
        review += notes
    review += [
        f"{b.clause_id} heading not recognised, its lines are read as the "
        f"section above: {b.raw_text}"
        for b in doc.blocks
        if UNKNOWN_HEADING in b.flags
    ]
    review += [
        f"{b.clause_id} medicine section line not read by code, check it: {b.raw_text}"
        for b in doc.blocks
        if NOT_READ in b.flags
    ]
    review += _number_gaps(doc)
    if any(OCR in b.flags for b in doc.blocks):
        review.append(
            f"{SCANNED}: OCR can lose or misread a line; compare the whole "
            "medicine list with the scan"
        )
    if not medicines:
        review.append(
            f"{NO_TABLE}: the medicines were not read; this plan may be missing "
            "every medicine, check the summary"
        )
    plan = CarePlan(
        medicines=medicines,
        warning_signs=warning_signs(doc),
        diet_activity=[],
        follow_ups=follow_ups(doc),
    )
    unread = f"{UNREAD}: STOP/HOLD medicines in text, tapers, diet and activity advice"
    if llm is None:
        missed = catch_missed(doc, plan, finder, None)
        return plan, [*review, *missed, *_unplanned(doc, plan), unread]
    try:
        found = _ask(doc, llm)
    except Exception as err:  # noqa: BLE001 - quota or bad reply: keep the rules' plan
        # Error type only: a provider's message can quote the request or key.
        unread = f"{unread} [{type(err).__name__}]"
        missed = catch_missed(doc, plan, finder, None)  # no quota left for a look
        return plan, [*review, *missed, *_unplanned(doc, plan), unread]
    _merge(plan, found, review)
    missed = catch_missed(doc, plan, finder, llm)
    return plan, [*review, *missed, *_unplanned(doc, plan)]


def _number_gaps(doc: Document) -> list[str]:
    """Under each medicine heading, numbered lines must run 1, 2, 3 ..."""
    groups: list[tuple[str, list[int]]] = []
    for block in doc.blocks:
        if block.section_tag != SectionTag.DISCHARGE_MEDS:
            continue
        if match_heading(block.raw_text) is not None:
            groups.append((block.raw_text, []))
        elif groups:
            sr_no = (block.row_cells or {}).get("sr_no") or ""
            if m := _ITEM_NUMBER.match(block.raw_text):
                groups[-1][1].append(int(m[1]))
            elif sr_no.isdigit():
                groups[-1][1].append(int(sr_no))
    notes = []
    for heading, numbers in groups:
        missing = [n for n in range(1, max(numbers, default=0)) if n not in numbers]
        if missing:
            notes.append(
                f"{NUMBER_GAP} {', '.join(map(str, missing))} under {heading!r}: "
                "a medicine may be missing, check the summary"
            )
    return notes


def _unplanned(doc: Document, plan: CarePlan) -> list[str]:
    """Drugs named in the summary but missing from the final plan (Chunk 31)."""
    planned = [m.drug_name_source for m in plan.medicines]
    return unplanned_drugs(doc, planned, table_names())


def _merge(plan: CarePlan, found: Leftovers, review: list[str]) -> None:
    rows = {m.clause_id: m for m in plan.medicines}
    for note in found.row_notes:
        med = rows.get(note.clause_id)
        if med is None:
            if note.med_action in (MedAction.STOP, MedAction.HOLD):
                review.append(
                    f"{note.clause_id}: LLM says {note.med_action} for a medicine "
                    "outside the table but gave no name: a medicine may be missing, "
                    "read this block"
                )
            else:
                review.append(
                    f"{note.clause_id}: LLM note for a row that is not in the table"
                )
            continue
        med.patient_subject = note.patient_subject
        med.taper_phases = note.taper_phases
        med.conditional_note = med.conditional_note or note.conditional_note
        if note.med_action == med.med_action:
            pass
        elif note.med_action in (MedAction.STOP, MedAction.HOLD):
            med.med_action = note.med_action
            review.append(
                f"{med.clause_id} {med.drug_name_source}: in the table but the text says "
                f"{note.med_action}, check"
            )
        elif med.med_action in (MedAction.STOP, MedAction.HOLD):
            # The table's own status column: never undone by the model.
            review.append(
                f"{med.clause_id} {med.drug_name_source}: the table says "
                f"{med.med_action} but the text says {note.med_action}, check"
            )
        elif med.med_action != MedAction.PRN_SOS:  # the table's SOS stays
            med.med_action = note.med_action
    names = {name_key(m.drug_name_source) for m in plan.medicines}
    for other in found.other_medicines:
        if (
            other.med_action == MedAction.IN_HOSPITAL_ONLY
            or name_key(other.name) in names
            or _said_as_advice(other, found.diet_activity)
        ):
            continue
        plan.medicines.append(
            Medicine(
                clause_id=other.clause_id,
                raw_quote=other.raw_quote,
                drug_name_source=other.name,
                med_action=other.med_action,
                patient_subject=other.patient_subject,
                dose_quantity=other.dose_quantity,
                frequency_text=other.frequency_text,
                conditional_note=other.conditional_note,
            )
        )
    plan.diet_activity = found.diet_activity
    seen_warnings = {w.clause_id for w in plan.warning_signs}
    plan.warning_signs += [
        w for w in found.warning_signs if w.clause_id not in seen_warnings
    ]
    seen_follow_ups = {f.clause_id for f in plan.follow_ups}
    plan.follow_ups += [
        f for f in found.follow_ups if f.clause_id not in seen_follow_ups
    ]
