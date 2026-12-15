"""Track B: the LLM simplifies free text only (advice, warning signs, conditions).

Medicine names, doses, frequencies and dates are never sent. Every reply item
must keep the source's numbers and < / > signs exactly in English and Hindi,
and the Hindi must be in Devanagari with 0-9 digits; otherwise that item is
thrown away, the source text is kept, and it is listed for review.
"""

import re

from pydantic import BaseModel, ConfigDict, ValidationError

from caresetu.core.extract import LLM
from caresetu.core.plain_words import GLOSSARY, terms_in
from caresetu.core.schema import CarePlan, DietActivity, Polarity

PROMPT_RULES = """You simplify hospital discharge instructions for a patient who reads at Class 8 level.
For each item give:
- "en": short, plain English (Class 8 reading level).
- "hi": the same meaning in everyday spoken Hindi, Devanagari script.
Rules:
- Keep the meaning exactly. Do not add, drop or soften any instruction.
- Keep every number exactly as written, with digits 0-9 (never Hindi digits).
- Keep every < and > sign exactly as written.
- Keep "do not" / "avoid" meaning; never turn a prohibition into advice or back.
- Medical terms you cannot simplify safely: keep them as written.
- Give exactly one item per input, with the same id. Never merge or split items.
- Keep every limit and amount (litres, kg, minutes, hours, days, times a day).
  Never replace one with "as instructed" or "as advised".
- A warning sign stays a sign: never add an action (e.g. "call the doctor",
  "go to hospital") that the item does not say.
- never add a condition (e.g. "without doctor approval", "unless told") that the
  item does not say. A condition such as "IF PAIN" stays that condition.
Reply with JSON only: {"items": [{"id": "T1", "en": "...", "hi": "..."}, ...]}

ITEMS:
"""

NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")
DEVANAGARI = re.compile("[ऀ-ॿ]")
# A plain prohibition (not just "stop" or "without").
PROHIBITION = re.compile(r"\b(?:NOT|NO|NEVER|AVOID\w*|DON'?T|CANNOT|CAN'?T)\b")


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    en: str
    hi: str


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[Item]


def as_read(d: DietActivity) -> str:
    """The instruction as the patient must follow it. The plan keeps "avoid" in
    polarity, and the instruction text may have lost it ("AVOID X" -> "X")."""
    plain = " ".join(d.instruction.upper().split())
    if d.polarity == Polarity.AVOID and not PROHIBITION.search(plain):
        return "AVOID " + d.instruction
    return d.instruction


def free_texts(plan: CarePlan) -> list[str]:
    """Advice (read with its polarity), warning signs and medicine conditions,
    each once, in plan order."""
    texts = [as_read(d) for d in plan.diet_activity]
    for w in plan.warning_signs:
        texts += [w.trigger_condition, *([w.action] if w.action else [])]
    texts += [m.conditional_note for m in plan.medicines if m.conditional_note]
    return list(dict.fromkeys(texts))


def build_prompt(texts: list[str]) -> str:
    terms = terms_in(" ".join(texts))
    plain = ""
    if terms:
        plain = (
            "Use exactly these plain words for these medical terms (term = English = Hindi):\n"
            + "\n".join(f"{t} = {GLOSSARY[t][0]} = {GLOSSARY[t][1]}" for t in terms)
            + "\n\n"
        )
    items = "\n".join(f"T{i}: {t}" for i, t in enumerate(texts, 1))
    return PROMPT_RULES.replace("ITEMS:\n", plain + "ITEMS:\n") + items


def _facts(text: str) -> tuple[list[str], int, int]:
    return sorted(NUMBER.findall(text)), text.count("<"), text.count(">")


def _problem(source: str, en: str, hi: str) -> str | None:
    if _facts(en) != _facts(source) or _facts(hi) != _facts(source):
        return "numbers or < > signs changed"
    if not DEVANAGARI.search(hi) or re.search("[०-९]", hi):
        return "Hindi not in Devanagari with 0-9 digits"
    return None


def _ask(texts: list[str], llm: LLM) -> Reply:
    prompt = build_prompt(texts)
    try:
        return Reply.model_validate_json(llm(prompt).strip())
    except ValidationError as err:
        retry = f"{prompt}\n\nA reply was rejected: {err.errors()[0]['msg']}. Return correct JSON."
        return Reply.model_validate_json(llm(retry).strip())


def simplify(
    texts: list[str], llm: LLM | None
) -> tuple[dict[str, tuple[str, str]], list[str]]:
    """{source text: (English, Hindi)} for items that passed, and review notes."""
    if not texts:
        return {}, []
    if llm is None:
        return {}, [
            f"not simplified (no LLM): {len(texts)} free-text items kept as written"
        ]
    try:
        reply = _ask(texts, llm)
    except Exception as err:  # noqa: BLE001 - any failure keeps the source text
        return {}, [
            f"not simplified ({type(err).__name__}): all free text kept as written"
        ]
    by_id = {item.id: item for item in reply.items}
    done: dict[str, tuple[str, str]] = {}
    review: list[str] = []
    for i, source in enumerate(texts, 1):
        item = by_id.get(f"T{i}")
        why = "missing in reply" if item is None else _problem(source, item.en, item.hi)
        if item is None or why:
            review.append(f"not simplified ({why}), kept as written: {source}")
        else:
            done[source] = (item.en, item.hi)
    return done, review
