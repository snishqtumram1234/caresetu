"""Chunk 35: the AI lists every medicine in a summary of any format, and Python
checks each value against the summary.

The AI copies, for each medicine: its name, how much, when, whether to take,
stop or hold it, and the summary text it came from (the quote). Python keeps a
value only if it is written in that quote, and a medicine only if its quote is
written in the summary (spaces, line breaks and table borders ignored). What
fails is never shown; it is named in a note for the doctor.
"""

import json
import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, ValidationError

from caresetu.core.extract import LLM

NOT_IN_SOURCE = "is not written in the summary"
ADDENDUM_NOTE = (
    "the summary has an addendum or correction: it may change a medicine above; "
    "check every medicine against it"
)
_ADDENDUM = re.compile(
    r"\b(?:ADDENDUM|CORRIGENDUM|CORRECTION|AMENDMENT)\b", re.IGNORECASE
)
# A quote may skip what a wrapped table cell puts between its words: its words
# must be in the summary in order, within this many extra words.
WRAP_SLACK = 12

PROMPT = """You read a hospital discharge summary. It can be in any format: a
table, a list, a letter, sentences.

List EVERY medicine the patient (or the baby) must take, stop or hold after
going home. Leave out medicines given only in hospital.

For each medicine give, copied EXACTLY as written in the summary (never
reworded, never converted, never guessed):
- name: the medicine name as written
- how_much: the amount for one dose as written (e.g. "one tablet", "12 units",
  "15 ml"). NOT the strength in the name ("Dytor 10", "500 mg" is not a dose).
  If the dose depends on a scale (e.g. by blood sugar), copy the whole scale.
  null if not written
- when: when and how often to take it, as written; null if not written
- status: TAKE, STOP or HOLD
- quote: the exact text of the summary that this medicine comes from

If a later note (an addendum or correction) changes a medicine, give the
changed instruction as written in that note, and quote that note.

Reply with JSON only: {"medicines": [{"name": ..., "how_much": ...,
"when": ..., "status": ..., "quote": ...}]}

SUMMARY:
"""


class Status(StrEnum):
    TAKE = "TAKE"
    STOP = "STOP"
    HOLD = "HOLD"


class AiMedicine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    how_much: str | None
    when: str | None
    status: Status
    quote: str


class _Reply(BaseModel):
    medicines: list[AiMedicine]


def _plain(text: str) -> str:
    """Compared without case, spacing, line breaks or table borders."""
    text = re.sub(r"[│|┃║┆]", " ", text)
    return " ".join(text.split()).casefold()


def _in_order(quote: str, source: list[str]) -> bool:
    """The quote's words appear in the summary in order, close together."""
    words = quote.split()
    for start, word in enumerate(source):
        if word != words[0]:
            continue
        at, end = 1, start + len(words) + WRAP_SLACK
        for i in range(start + 1, min(end, len(source))):
            if at < len(words) and source[i] == words[at]:
                at += 1
        if at == len(words):
            return True
    return False


def _parse(reply: str) -> list[AiMedicine]:
    text = reply.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
    return _Reply.model_validate(json.loads(text)).medicines


def read_medicines(summary: str, llm: LLM) -> tuple[list[AiMedicine], list[str]]:
    """The checked medicines, and a note for every value that was dropped."""
    prompt = PROMPT + summary
    try:
        found = _parse(llm(prompt))
    except (ValueError, ValidationError) as err:
        retry = f"{prompt}\n\nYour reply was rejected: {err}\nReturn correct JSON only."
        try:
            found = _parse(llm(retry))
        except (ValueError, ValidationError) as err2:
            raise ValueError(
                f"no valid medicine list after one retry: {err2}"
            ) from err2
    source = _plain(summary)
    source_words = source.split()
    meds: list[AiMedicine] = []
    notes: list[str] = []
    for med in found:
        quote = _plain(med.quote)
        if not quote or not (quote in source or _in_order(quote, source_words)):
            notes.append(f"{med.name}: the medicine {NOT_IN_SOURCE}, not shown")
            continue
        for field, label in (("how_much", "how much"), ("when", "when")):
            value = getattr(med, field)
            if value and _plain(value) not in quote:
                notes.append(f"{med.name}: {label} {NOT_IN_SOURCE}: {value!r}")
                med = med.model_copy(update={field: None})
        strength = med.how_much and _plain(med.how_much) in _plain(med.name)
        if strength:
            notes.append(
                f"{med.name}: how much {med.how_much!r} is the strength in the "
                "name, not a dose; not shown"
            )
            med = med.model_copy(update={"how_much": None})
        meds.append(med)
    if _ADDENDUM.search(summary):
        notes.append(ADDENDUM_NOTE)
    return meds, notes
