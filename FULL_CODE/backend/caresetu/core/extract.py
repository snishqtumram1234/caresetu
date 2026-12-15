"""Feature 1: numbered blocks -> CarePlan, through one LLM call per document.

The LLM sees every block as "CLxxx [TAG] text" and returns CarePlan JSON. A
reply that is not valid JSON, breaks the schema or cites a clause_id that does
not exist is sent back once with the error; a second failure raises.

ASSUMPTION: evaluate.py and the gold examples are not released. The prompt is
zero-shot (no examples) and the rules below are ours, not confirmed against
the official format. Few-shot from the gold-dev split comes on hackathon day.
"""

import json
from collections.abc import Callable

from caresetu.core.ingest import CELL_KEYS, LAYOUT_UNCERTAIN, Cells, Document
from caresetu.core.schema import CarePlan, DietActivity, FollowUp, Medicine, WarningSign

# Change this whenever the prompt text changes: it is part of the cache key.
PROMPT_VERSION = "extract-v2"

LLM = Callable[[str], str]


class ExtractionError(Exception):
    pass


RULES = """You turn a hospital discharge summary into a care plan as JSON.

The summary is given as numbered blocks: "CLxxx [SECTION] text". Medicine-table
rows also list their cells.

Rules:
1. Never guess. If the summary does not state a value, use null (or [] for
   lists). Do not fill doses, timings, durations, routes or ingredients from
   general knowledge.
2. Every item has clause_id (the block it comes from) and raw_quote (text copied
   exactly from that block).
3. medicines: one item per medicine in the discharge medicine table, plus any
   medicine the summary says to stop, hold or take after discharge, plus each
   medicine named as given only in hospital (med_action IN_HOSPITAL_ONLY).
   - med_action: START (new, take at home), CONTINUE (the summary says the
     patient already took it and should go on), STOP, HOLD, PRN_SOS (only if
     needed, e.g. SOS / IF NEEDED / AS PER NEED), IN_HOSPITAL_ONLY (given only in
     hospital, e.g. in the hospital course; never part of the home plan).
   - drug_name_source: the name as written.
   - ingredients: only generics and strengths written in the summary itself
     (e.g. "(GLIMEPIRIDE 2MG + METFORMIN 500MG)"). Never infer them from a brand.
   - dose_quantity: the dose cell copied character for character, with every
     number, unit and form word (e.g. "1 TAB" stays "1 TAB", "1 CAP" stays
     "1 CAP", "HALF TAB" stays "HALF TAB"). Never shorten, convert or correct
     it. An empty dose cell or a dose of "0" -> null.
   - dose_form: from the written form only (TAB -> tablet, CAP -> capsule,
     SYP -> syrup, INJ -> injection, INH -> inhaler, DROPS -> drops); else null.
   - frequency_text: the frequency exactly as written; null if none.
   - frequency_code: only when the written frequency means exactly one code:
     OD = once a day, BD = twice a day, TDS = three times a day, QID = four
     times a day, HS = at night / at bedtime, SOS = only if needed. Else null.
   - timing: when-to-take words that are written (e.g. BEFORE BREAKFAST, AFTER
     MEAL), and the Morning / Noon / Evening / Night cells marked Yes. Else null.
   - duration_days: the number of days when written and greater than 0, else
     null. duration_text: the duration as written (including "0"), else null.
   - conditional_note: the condition for an only-if-needed medicine, as written.
   - patient_subject: MOTHER or BABY only when the summary says so; else PATIENT.
4. A row marked LAYOUT_UNCERTAIN has two readings because the PDF table may be
   shifted. Fill a field only where both readings agree; if the readings differ
   for a field, that field is null. Never complete cut-off text.
5. warning_signs: from the emergency-care section. trigger_condition as written;
   action only if written.
6. diet_activity: diet, activity and other care advice. category DIET,
   ACTIVITY or OTHER; polarity DO or AVOID; instruction close to the source
   wording; numeric_limit only if written.
7. follow_ups: when_text and calendar_date exactly as written (never correct a
   date); department_or_test as written.

Reply with JSON only, matching this JSON schema:
"""


def build_prompt(doc: Document) -> str:
    lines = []
    for b in doc.blocks:
        head = f"{b.clause_id} [{b.section_tag}]"
        if LAYOUT_UNCERTAIN in b.flags:
            lines.append(f"{head} {LAYOUT_UNCERTAIN}: {b.raw_text}")
            lines.append(f"  reading A (as printed): {_cells(b.row_cells)}")
            lines.append(
                f"  reading B (wrapped cell joined): {_cells(b.row_cells_shifted)}"
            )
        elif b.row_cells is not None:
            lines.append(f"{head} {_cells(b.row_cells)}")
        else:
            lines.append(f"{head} {b.raw_text}")
    schema = json.dumps(CarePlan.model_json_schema())
    return f"{RULES}{schema}\n\nSUMMARY BLOCKS:\n" + "\n".join(lines) + "\n"


def _cells(cells: Cells | None) -> str:
    if cells is None:
        return "(no reading)"
    return " | ".join(f"{k}: {cells.get(k) or '(empty)'}" for k in CELL_KEYS)


def parse_plan(reply: str, doc: Document) -> CarePlan:
    """Raise ValueError (pydantic's ValidationError is one) with a message the LLM can act on."""
    text = reply.strip()
    if text.startswith("```"):
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```")
    plan = CarePlan.model_validate_json(text)
    known = {b.clause_id for b in doc.blocks}
    items: list[Medicine | WarningSign | DietActivity | FollowUp] = [
        *plan.medicines,
        *plan.warning_signs,
        *plan.diet_activity,
        *plan.follow_ups,
    ]
    unknown = sorted({i.clause_id for i in items} - known)
    if unknown:
        raise ValueError(f"clause_id not in the summary: {', '.join(unknown)}")
    return plan


def extract(doc: Document, llm: LLM) -> CarePlan:
    prompt = build_prompt(doc)
    reply = llm(prompt)
    try:
        return parse_plan(reply, doc)
    except ValueError as err:
        retry = (
            f"{prompt}\nYour previous reply was rejected: {err}\n"
            f"Previous reply:\n{reply}\n\nReturn the corrected JSON only."
        )
        reply = llm(retry)
    try:
        return parse_plan(reply, doc)
    except ValueError as err:
        raise ExtractionError(f"no valid care plan after one retry: {err}") from err
