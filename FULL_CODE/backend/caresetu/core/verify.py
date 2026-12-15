"""Feature 3a: safety checks, code only (no LLM).

check() compares a care plan and its English and Hindi lines with the source
summary and lists every problem it finds; it fixes nothing (repair is Chunk 9).

What it can and cannot see:
- Grounding: every plan item points at a real block and quotes it.
- Medicine table rows, warning signs and follow-ups are copied by code, so the
  plan must hold exactly what the rules copy from the summary.
- Medicine and follow-up lines are built by templates, so each line must equal
  the line rebuilt from the plan.
- Free text (advice, warning signs, conditions) rewritten by the LLM is checked
  for numbers, < > signs, negation, timing / meal words and new English words.
  Code cannot fully tell a fair simplification from new advice: an English word
  that is not in the source (and not a known plain-language swap) is flagged,
  so a false alarm only means the source text is shown as written. The Hindi is
  checked against the source and the English for numbers, negation and timing,
  not word by word.
"""

import re
import unicodedata
from dataclasses import dataclass

from caresetu.core.english import follow_up_line, medicine_lines
from caresetu.core.hindi import follow_up_line_hi, medicine_lines_hi, tts
from caresetu.core.ingest import Document
from caresetu.core.plain_words import GLOSSARY
from caresetu.core.rules import (
    follow_ups,
    parse_frequency,
    sentence_stops,
    table_medicines,
    warning_signs,
)
from caresetu.core.schema import (
    CarePlan,
    DietActivity,
    FollowUp,
    MedAction,
    Medicine,
    WarningSign,
)
from caresetu.core.simplify import NUMBER, as_read

# ASSUMPTION: evaluate.py is not released; these names are ours.
NOT_GROUNDED = "NOT_GROUNDED"
MISSING = "MISSING"
DOSE_CHANGED = "DOSE_CHANGED"
FREQUENCY_CHANGED = "FREQUENCY_CHANGED"
DURATION_CHANGED = "DURATION_CHANGED"
NUMBER_CHANGED = "NUMBER_CHANGED"
LINE_CHANGED = "LINE_CHANGED"
INVENTED = "INVENTED"
NEGATION_EN = "NEGATION_EN"
NEGATION_HI = "NEGATION_HI"
HINDI_MISMATCH = "HINDI_MISMATCH"


@dataclass(frozen=True)
class Issue:
    kind: str
    clause_id: str
    detail: str


def _norm(text: str) -> str:
    return " ".join(text.upper().split())


def _grounding(doc: Document, plan: CarePlan) -> list[Issue]:
    blocks = {b.clause_id: b for b in doc.blocks}
    out = []
    items: list[Medicine | WarningSign | DietActivity | FollowUp] = [
        *plan.medicines,
        *plan.warning_signs,
        *plan.diet_activity,
        *plan.follow_ups,
    ]
    for item in items:
        block = blocks.get(item.clause_id)
        if block is None:
            out.append(
                Issue(NOT_GROUNDED, item.clause_id, "clause_id not in the summary")
            )
        elif _norm(item.raw_quote) not in _norm(block.raw_text):
            out.append(
                Issue(
                    NOT_GROUNDED,
                    item.clause_id,
                    f"quote not in its block: {item.raw_quote}",
                )
            )
    text = _norm(doc.text)
    # A note the code copied from a table row is grounded by its cells (a
    # wrapped cell is not one piece of the text).
    copied = {m.clause_id: m.conditional_note for m in table_medicines(doc)[0]}
    for m in plan.medicines:
        if (
            m.conditional_note
            and m.conditional_note != copied.get(m.clause_id)
            and _norm(m.conditional_note) not in text
        ):
            out.append(
                Issue(
                    NOT_GROUNDED,
                    m.clause_id,
                    f"note not in the summary: {m.conditional_note}",
                )
            )
    return out


def _count(out: list[Issue], what: str, have: int, want: int) -> None:
    if have < want:
        out.append(Issue(MISSING, "", f"{what}: {have} lines for {want} in the plan"))
    elif have > want:
        out.append(Issue(INVENTED, "", f"{what}: {have} lines for {want} in the plan"))


def _omission(
    doc: Document,
    plan: CarePlan,
    en_medicines: list[dict[str, str]],
    en_follow_ups: list[str],
    hi_medicines: list[dict[str, dict[str, str]]],
    hi_follow_ups: list[str],
) -> list[Issue]:
    out = []
    planned = {m.clause_id: m for m in plan.medicines}
    for row in table_medicines(doc)[0]:
        m = planned.get(row.clause_id)
        if m is None:
            out.append(
                Issue(
                    MISSING, row.clause_id, f"{row.drug_name_source}: not in the plan"
                )
            )
        elif m.med_action == MedAction.IN_HOSPITAL_ONLY:
            out.append(
                Issue(
                    MISSING,
                    row.clause_id,
                    f"{row.drug_name_source}: discharge row marked in-hospital only",
                )
            )
    for w in warning_signs(doc):
        if not any(
            p.clause_id == w.clause_id and p.trigger_condition == w.trigger_condition
            for p in plan.warning_signs
        ):
            out.append(
                Issue(
                    MISSING,
                    w.clause_id,
                    f"warning sign missing or changed: {w.raw_quote}",
                )
            )
    held = (MedAction.STOP, MedAction.HOLD, MedAction.IN_HOSPITAL_ONLY)
    for clause_id, action, name in sentence_stops(doc):
        key = name.split()[0]  # TRANEXAMIC for TRANEXAMIC ACID
        same = [m for m in plan.medicines if key in m.drug_name_source.upper()]
        if not any(m.med_action in held for m in same):
            where = "says to take it" if same else "does not have it"
            out.append(
                Issue(
                    MISSING,
                    clause_id,
                    f"{name}: a sentence says {action}, but the plan {where}",
                )
            )
    for f in follow_ups(doc):
        if f not in plan.follow_ups:
            out.append(
                Issue(
                    MISSING, f.clause_id, f"follow-up missing or changed: {f.raw_quote}"
                )
            )
    home = [m for m in plan.medicines if m.med_action != MedAction.IN_HOSPITAL_ONLY]
    _count(out, "English medicines", len(en_medicines), len(home))
    _count(out, "Hindi medicines", len(hi_medicines), len(home))
    _count(out, "English follow-ups", len(en_follow_ups), len(plan.follow_ups))
    _count(out, "Hindi follow-ups", len(hi_follow_ups), len(plan.follow_ups))
    return out


def _written_in(value: str, text: str) -> bool:
    """value appears in text as whole words (case and spacing ignored)."""
    pattern = r"(?<![A-Z0-9])" + re.escape(_norm(value)) + r"(?![A-Z0-9])"
    return re.search(pattern, _norm(text)) is not None


# Fields the rules copy from a table row, and the issue when one differs.
TABLE_FIELDS = (
    ("drug_name_source", MISSING),
    ("dose_quantity", DOSE_CHANGED),
    ("frequency_code", FREQUENCY_CHANGED),
    ("frequency_text", FREQUENCY_CHANGED),
    ("timing", INVENTED),
    ("duration_days", DURATION_CHANGED),
    ("duration_text", DURATION_CHANGED),
)


def _medicine_facts(doc: Document, plan: CarePlan) -> list[Issue]:
    """Dose, frequency and duration: a table row must hold what the rules copy
    from it; any other medicine's values must be written in its block."""
    rows = {m.clause_id: m for m in table_medicines(doc)[0]}
    blocks = {b.clause_id: b.raw_text for b in doc.blocks}
    out = []
    for m in plan.medicines:
        cid, row = m.clause_id, rows.get(m.clause_id)
        if row is not None:
            for field, kind in TABLE_FIELDS:
                have, want = getattr(m, field), getattr(row, field)
                if have != want:
                    out.append(
                        Issue(kind, cid, f"{field} {have!r}, table says {want!r}")
                    )
        else:
            block = blocks.get(cid, "")
            for value, kind in (
                (m.drug_name_source, NOT_GROUNDED),
                (m.dose_quantity, DOSE_CHANGED),
                (m.frequency_text, FREQUENCY_CHANGED),
                (m.duration_text, DURATION_CHANGED),
                (m.timing, INVENTED),
            ):
                if value and not _written_in(value, block):
                    out.append(Issue(kind, cid, f"{value!r} not written in its block"))
            if (
                m.frequency_code
                and m.frequency_code != parse_frequency(m.frequency_text).code
            ):
                out.append(
                    Issue(
                        FREQUENCY_CHANGED,
                        cid,
                        f"code {m.frequency_code} for {m.frequency_text!r}",
                    )
                )
        for t in m.taper_phases:
            if not _written_in(t.dose, doc.text):
                out.append(
                    Issue(
                        DOSE_CHANGED, cid, f"taper dose {t.dose!r} not in the summary"
                    )
                )
            for n in NUMBER.findall(t.days):
                if not _written_in(n, doc.text):
                    out.append(
                        Issue(
                            DURATION_CHANGED,
                            cid,
                            f"taper days {t.days!r} not in the summary",
                        )
                    )
    return out


# A line field that differs from the rebuilt line, by what that field says.
FIELD_KIND = {
    "how_much": DOSE_CHANGED,
    "when": FREQUENCY_CHANGED,
    "how_long": DURATION_CHANGED,
}


def _compare(
    out: list[Issue], cid: str, lang: str, want: dict[str, str], got: dict[str, str]
) -> None:
    for key in sorted(want.keys() | got.keys()):
        w, g = want.get(key), got.get(key)
        if w == g:
            continue
        kind = FIELD_KIND.get(key, LINE_CHANGED)
        if w is None or (g is not None and w in g):  # text added to the line
            kind = INVENTED
        out.append(Issue(kind, cid, f"{lang} {key} is {g!r}, the plan gives {w!r}"))


def _lines(
    plan: CarePlan,
    simple: dict[str, tuple[str, str]],
    en_medicines: list[dict[str, str]],
    en_follow_ups: list[str],
    hi_medicines: list[dict[str, dict[str, str]]],
    hi_follow_ups: list[str],
) -> list[Issue]:
    """Code-built lines must equal the lines rebuilt from the plan. Lines are
    compared only when their counts match (a count mismatch is reported apart)."""
    out: list[Issue] = []
    simple_hi = {source: pair[1] for source, pair in simple.items()}
    home: list[Medicine] = [
        m for m in plan.medicines if m.med_action != MedAction.IN_HOSPITAL_ONLY
    ]
    if len(en_medicines) == len(home):
        for m, en in zip(home, en_medicines, strict=True):
            _compare(out, m.clause_id, "English", medicine_lines(m), en)
    if len(hi_medicines) == len(home):
        for m, hi in zip(home, hi_medicines, strict=True):
            display = medicine_lines_hi(m, simple_hi, [])
            _compare(out, m.clause_id, "Hindi", display, hi.get("display", {}))
            spoken = {k: tts(v) for k, v in display.items()}
            _compare(out, m.clause_id, "Hindi audio", spoken, hi.get("tts", {}))
    if len(en_follow_ups) == len(plan.follow_ups):
        for f, line in zip(plan.follow_ups, en_follow_ups, strict=True):
            _compare(
                out,
                f.clause_id,
                "English",
                {"follow_up": follow_up_line(f)},
                {"follow_up": line},
            )
    if len(hi_follow_ups) == len(plan.follow_ups):
        for f, line in zip(plan.follow_ups, hi_follow_ups, strict=True):
            _compare(
                out,
                f.clause_id,
                "Hindi",
                {"follow_up": follow_up_line_hi(f, [])},
                {"follow_up": line},
            )
    return out


# Timing and meal words: an instruction the source must already give.
EN_CONCEPTS = {
    "MORNING": r"\bMORNING",
    "NOON": r"\b(?:AFTER)?NOON\b|\bLUNCH",
    "EVENING": r"\bEVENING",
    "NIGHT": r"\bNIGHT|\bBEDTIME|\bDINNER",
    "BREAKFAST": r"\bBREAKFAST",
    "FOOD": r"\bFOODS?\b|\bMEALS?\b|\bLUNCH|\bDINNER",
    "EMPTY STOMACH": r"\bEMPTY STOMACH",
    "BEFORE": r"\bBEFORE\b",
    "AFTER": r"\bAFTER\b",
    "ONCE": r"\bONCE\b",
    "TWICE": r"\bTWICE\b",
    "THRICE": r"\bTHRICE\b|\bTHREE TIMES\b",
}
# Devanagari has no \b that Python's re handles well: plain substrings.
HI_CONCEPTS = {
    "MORNING": "सुबह",
    "NOON": "दोपहर",
    "EVENING": "शाम",
    "NIGHT": "रात",
    "BREAKFAST": "नाश्त",
    "FOOD": "खाना|खाने|भोजन",
    "EMPTY STOMACH": "खाली पेट",
    "BEFORE": "पहले",
    "AFTER": "बाद",
    "ONCE": "एक बार",
    "TWICE": "दो बार",
    "THRICE": "तीन बार",
}
# Words that limit an instruction ("take only if pain" is not "take it").
# A rewrite that drops one changes the instruction; one that adds one (other
# than IF: a warning sign is naturally said as "if ...") invents a limit.
CONDITIONS_EN = {
    "IF": r"\bIF\b|\bIN ?CASE\b|\bWHEN(?:EVER)?\b",
    "UNLESS": r"\bUNLESS\b",
    "ONLY": r"\bONLY\b",
    "IMMEDIATELY": r"\bIMMEDIATE(?:LY)?\b|\bURGENT(?:LY)?\b",
    "WITHIN": r"\bWITHIN\b",
    "UNTIL": r"\bTILL\b|\bUNTIL\b",
}
_HI_WORD = "(?<![\u0900-\u097f]){}(?![\u0900-\u097f])"
# Hindi, or the English word the model sometimes leaves in the Hindi line.
# Checked for drops only: तक is also in every "30 दिन तक".
CONDITIONS_HI = {
    "IF": "अगर|यदि|होने पर|हो तो|हों तो|" + _HI_WORD.format("तो"),
    "UNLESS": "जब तक|सिवाय",
    "ONLY": "केवल|सिर्फ़?|" + _HI_WORD.format("ही"),
    "IMMEDIATELY": "तुरंत|तुरन्त|फ़?ौरन|फौरन|इमरजेंसी|आपात",
    "WITHIN": "भीतर|अंदर|अन्दर",
    "UNTIL": "जब तक|" + _HI_WORD.format("तक"),
}


def _conditions(
    out: list[Issue], cid: str, source: str, en: str, hi: str | None
) -> None:
    src = _concepts(source, CONDITIONS_EN)
    got = _concepts(en, CONDITIONS_EN)
    if src - got:
        out.append(
            Issue(
                MISSING,
                cid,
                f"English drops the condition {', '.join(sorted(src - got))}",
            )
        )
    if got - src - {"IF"}:
        out.append(
            Issue(
                INVENTED,
                cid,
                f"English adds the condition {', '.join(sorted(got - src - {'IF'}))}",
            )
        )
    if hi is not None:
        kept = _concepts(hi, CONDITIONS_HI) | _concepts(hi.upper(), CONDITIONS_EN)
        if src - kept:
            out.append(
                Issue(
                    MISSING,
                    cid,
                    f"Hindi drops the condition {', '.join(sorted(src - kept))}",
                )
            )


# Negation, plus words that stop or limit; counted in the English text.
NEGATION_EN_WORDS = re.compile(
    r"\b(?:NOT|NO|NEVER|AVOID\w*|DON'?T|CANNOT|CAN'?T|STOP\w*|QUIT\w*|CESSATION"
    r"|WITHOUT|INABILITY|UNABLE|RESTRICT\w*|LIMIT\w*)\b"
)
# The same in Hindi: न and मत only as whole words (मत is also in मतलब).
NEGATION_HI_WORDS = re.compile(
    "नहीं|बच(?:ें|े|ना)|परहेज|बिना|बंद|सीमित|(?<![\u0900-\u097f])(?:न|मत)(?![\u0900-\u097f])"
)
STOPWORDS = frozenset(
    "A AN THE AND OR TO OF IN ON AT FOR WITH BY FROM AS SO IF THEN THAN YOU YOUR "  # noqa: SIM905
    "IT ITS IS ARE BE BEEN WAS WERE THIS THAT THESE THOSE ANY ALL EVERY EACH DO "
    "DOES DON CAN T S PLEASE VERY ALSO THING THINGS".split()
)
# Plain-language words allowed when the source has one of the listed words.
_PLAIN = {
    "MEDICINE": "MEDICATION MED DRUG TAB TABLET",
    "TABLET": "TAB",
    "FAST": "BRISK",
    "DAY": "DAILY",
    "BLOOD": "GRBS RBS FBS PPBS GLUCOSE BP",
    "SUGAR": "GRBS RBS FBS PPBS GLUCOSE",
    "CHECK": "MONITOR INSPECT RECORD",
    "LIMIT": "RESTRICT RESTRICTION",
    "WAIT": "GAP",
    "MINUTE": "MIN MINS",
    "UNTIL": "TILL",
    "HOUR": "HR HRS",
    "HARD": "STRENUOUS HEAVY",
    "PUT": "APPLY",
    "STITCH": "SUTURE",
    "SIT": "SITZ",
    "THREE": "THRICE",
    "TWO": "TWICE",
    "ONE": "ONCE",
    "TIME": "ONCE TWICE THRICE",
    "BREATH": "SOB DYSPNOEA BREATHLESSNESS",
    "BREATHLESS": "SOB DYSPNOEA BREATHLESSNESS",
    "SHORTNESS": "SOB DYSPNOEA BREATHLESSNESS",
    "DOCTOR": "CONSULT CONSULTING PHYSICIAN OPD CARDIOLOGIST",
    "HEART": "CARDIOLOGIST CARDIAC CARDIOLOGY",
    "ASK": "CONSULT CONSULTING",
    "EAT": "DIET FOOD MEAL",
    "HOSPITAL": "OPD EMERGENCY CASUALTY",
    "CHANGE": "DRESSING",
    "MORE": "INCREASED",
    "FOLLOW": "DIET",
    "SHOE": "FOOTWEAR",
    "WEAR": "FOOTWEAR",
    "WORSE": "WORSENING WORSEN",
    "GET": "WORSENING ADEQUATE",
    # Everyday words the model used in the full dev runs (2026-12-14).
    "DRINK": "FLUID FLUIDS LIQUID LIQUIDS",
    "PRESSURE": "BP",
    "LOT": "PLENTY",
    "ENOUGH": "ADEQUATE",
    "DIZZY": "DIZZINESS",
    "LIGHTHEADED": "LIGHTHEADEDNESS",
    "SLEEPY": "DROWSINESS",
    "HAND": "EXTREMITIES",
    "FEET": "EXTREMITIES",
    "RED": "REDNESS REDDISH",
    "SWOLLEN": "SWELLING",
    "LEAKING": "OOZING",
    "PUS": "PURULENT",
    "COUGH": "SPUTUM",
    "MUCUS": "SPUTUM",
    "HEAVY": "PROFUSE",
    "RETURN": "RECURRENCE RECURRENT",
    "AGAIN": "RECURRENCE",
    "INSIDE": "INDOORS",
    "OUTSIDE": "OUTDOORS",
    "FLY": "AIR",
    "WRITE": "RECORD",
    "DOWN": "RECORD",
    "MANAGE": "MANAGEMENT",
    "BECAUSE": "DUE",
    "PER": "DAY DAILY",
    "DIARRHOEA": "DIARRHEA",
    "EATING": "FEEDS FEEDING",
    "BREAST": "BREASTFEEDING",
    "MILK": "BREASTFEEDING",
    "FEEL": "DIZZINESS LIGHTHEADEDNESS SENSATION HEAVINESS",
    "TAKE": "DOSE DOSES CAPSULE CAPSULES TABLET TABLETS BATH",
}


def _stem(word: str) -> str:
    """Rough English stem, used on both sides: WALKING/WALK, MINUTES/MINUTE."""
    for suffix in ("ING", "ED", "LY", "S"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    if len(word) > 3 and word[-1] == word[-2]:
        word = word[:-1]
    return word.rstrip("E") or word


PLAIN = {_stem(k): {_stem(v) for v in vs.split()} for k, vs in _PLAIN.items()}
for _term, (_en, _) in GLOSSARY.items():  # the team's plain words for a term
    for _word in re.findall("[A-Z]+", _en.upper()):
        for _part in _term.split():  # ORAL FLUIDS: either word in the source
            PLAIN.setdefault(_stem(_word), set()).add(_stem(_part))


def _hindi(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _facts(text: str) -> tuple[list[str], int, int]:
    return sorted(NUMBER.findall(text)), text.count("<"), text.count(">")


def _concepts(text: str, table: dict[str, str]) -> set[str]:
    return {name for name, pattern in table.items() if re.search(pattern, text)}


def _new_words(text: str, source: str) -> list[str]:
    known = {_stem(w) for w in re.findall("[A-Z]+", source)}
    new = []
    for word in re.findall("[A-Z]+", text):
        if word in STOPWORDS or NEGATION_EN_WORDS.fullmatch(word):
            continue
        stem = _stem(word)
        if stem not in known and not PLAIN.get(stem, set()) & known:
            new.append(word.lower())
    return list(dict.fromkeys(new))


def _concept_diff(
    out: list[Issue], cid: str, lang: str, got: set[str], source: set[str]
) -> None:
    if got - source:
        out.append(
            Issue(INVENTED, cid, f"{lang} adds {', '.join(sorted(got - source))}")
        )
    if source - got:
        out.append(
            Issue(MISSING, cid, f"{lang} drops {', '.join(sorted(source - got))}")
        )


def _negation(out: list[Issue], cid: str, kind: str, got: int, source: int) -> None:
    """Fewer negatives than the source (a "not" lost), or any where it has none."""
    if got < source or (source == 0 and got > 0):
        out.append(Issue(kind, cid, f"{got} negative words, the source has {source}"))


def free_text_issues(
    clause_id: str, source: str, en: str, hi: str | None
) -> list[Issue]:
    """A rewrite of one source text (English, and Hindi when given)."""
    out: list[Issue] = []
    src, en_up = _norm(source), _norm(en)
    if _facts(en_up) != _facts(src):
        out.append(
            Issue(NUMBER_CHANGED, clause_id, f"English numbers or < > differ: {en}")
        )
    src_concepts = _concepts(src, EN_CONCEPTS)
    _concept_diff(
        out, clause_id, "English", _concepts(en_up, EN_CONCEPTS), src_concepts
    )
    new = _new_words(en_up, src)
    if new:
        out.append(
            Issue(
                INVENTED,
                clause_id,
                f"English words not in the source: {', '.join(new)}",
            )
        )
    src_negatives = len(NEGATION_EN_WORDS.findall(src))
    en_negatives = len(NEGATION_EN_WORDS.findall(en_up))
    _negation(out, clause_id, NEGATION_EN, en_negatives, src_negatives)
    _conditions(out, clause_id, src, en_up, None if hi is None else _hindi(hi))
    if hi is not None:
        hi = _hindi(hi)
        _concept_diff(out, clause_id, "Hindi", _concepts(hi, HI_CONCEPTS), src_concepts)
        hi_negatives = len(NEGATION_HI_WORDS.findall(hi))
        _negation(out, clause_id, NEGATION_HI, hi_negatives, src_negatives)
        if (
            _facts(hi) != _facts(en_up)
            or _concepts(hi, HI_CONCEPTS) != _concepts(en_up, EN_CONCEPTS)
            or (hi_negatives > 0) != (en_negatives > 0)
        ):
            out.append(
                Issue(HINDI_MISMATCH, clause_id, f"Hindi does not match English: {hi}")
            )
    return out


def _parity(
    en_medicines: list[dict[str, str]],
    en_follow_ups: list[str],
    hi_medicines: list[dict[str, dict[str, str]]],
    hi_follow_ups: list[str],
) -> list[Issue]:
    """Hindi lines hold the same numbers as the English lines, field by field."""
    out = []
    if len(hi_medicines) != len(en_medicines) or len(hi_follow_ups) != len(
        en_follow_ups
    ):
        out.append(
            Issue(
                HINDI_MISMATCH, "", "Hindi and English have a different number of lines"
            )
        )
        return out
    for en, hi in zip(en_medicines, hi_medicines, strict=True):
        display = hi.get("display", {})
        for key, text in en.items():
            if _facts(text) != _facts(display.get(key, "")):
                out.append(
                    Issue(
                        HINDI_MISMATCH,
                        "",
                        f"{en.get('what')} {key}: {text!r} vs {display.get(key)!r}",
                    )
                )
    for en_line, hi_line in zip(en_follow_ups, hi_follow_ups, strict=True):
        if _facts(en_line) != _facts(hi_line):
            out.append(
                Issue(HINDI_MISMATCH, "", f"follow-up: {en_line!r} vs {hi_line!r}")
            )
    return out


def _free_text(plan: CarePlan, simple: dict[str, tuple[str, str]]) -> list[Issue]:
    """The plan's own free text against its quotes (items from one block are
    joined, so a split instruction is compared whole), then each simplified
    text against the plan text it rewrites, read with its polarity."""
    out: list[Issue] = []
    texts: dict[str, list[str]] = {}
    quotes: dict[str, list[str]] = {}
    # text sent to the simplifier -> (clause id, the text as the patient must read it)
    sources: dict[str, tuple[str, str]] = {}
    items = [
        (d.clause_id, d.raw_quote, {as_read(d): as_read(d)}) for d in plan.diet_activity
    ]
    for w in plan.warning_signs:
        said = [w.trigger_condition, *([w.action] if w.action else [])]
        items.append((w.clause_id, w.raw_quote, {t: t for t in said}))
    for cid, quote, parts in items:
        texts.setdefault(cid, []).extend(parts.values())
        quotes.setdefault(cid, []).append(quote)
        sources.update({sent: (cid, read) for sent, read in parts.items()})
    for cid, joined in texts.items():
        quote = " ".join(dict.fromkeys(quotes[cid]))
        out += free_text_issues(cid, quote, " ".join(joined), None)
    for m in plan.medicines:
        if m.conditional_note:
            sources.setdefault(m.conditional_note, (m.clause_id, m.conditional_note))
    for sent, (en, hi) in simple.items():
        if sent not in sources:
            out.append(
                Issue(
                    INVENTED, "", f"simplified text has no source in the plan: {sent}"
                )
            )
        else:
            where, read = sources[sent]
            out += free_text_issues(where, read, en, hi)
    return out


def check(
    doc: Document,
    plan: CarePlan,
    simple: dict[str, tuple[str, str]],
    en_medicines: list[dict[str, str]],
    en_follow_ups: list[str],
    hi_medicines: list[dict[str, dict[str, str]]],
    hi_follow_ups: list[str],
) -> list[Issue]:
    """Every problem found; [] means the plan and its lines passed."""
    return [
        *_grounding(doc, plan),
        *_omission(doc, plan, en_medicines, en_follow_ups, hi_medicines, hi_follow_ups),
        *_medicine_facts(doc, plan),
        *_lines(plan, simple, en_medicines, en_follow_ups, hi_medicines, hi_follow_ups),
        *_free_text(plan, simple),
        *_parity(en_medicines, en_follow_ups, hi_medicines, hi_follow_ups),
    ]
