"""Feature 3b: repair what the LLM wrote, never ship a broken line.

Only the simplified free text (advice, warning signs, conditions) is written by
the LLM, so only that is repaired: a failing or missing item is re-sent alone
with the reason, at most MAX_RETRIES more times; if it still fails, the source
text is shown as written and the plan goes to a human. A line above Class 8 gets
one "simpler" try; if that rewrite breaks a check, the earlier one is kept.
Everything else (table rows, template lines, LAYOUT_UNCERTAIN rows) cannot be
fixed by the LLM, so any problem there goes straight to a human.
"""

from collections import Counter
from dataclasses import dataclass, field

from caresetu.core.english import english_plan
from caresetu.core.extract import LLM
from caresetu.core.hindi import hindi_plan
from caresetu.core.ingest import Document
from caresetu.core.plain_words import whole_term
from caresetu.core.readability import EN_TARGET, en_grade, hi_words_per_sentence
from caresetu.core.schema import CarePlan
from caresetu.core.simplify import free_texts, simplify
from caresetu.core.verify import Issue, check, free_text_issues

MAX_RETRIES = 2


@dataclass
class Simplified:
    simple: dict[str, tuple[str, str]] = field(default_factory=dict)
    flagged: list[str] = field(default_factory=list)  # for a human
    notes: list[str] = field(default_factory=list)  # for information only
    stats: Counter[str] = field(default_factory=Counter)


@dataclass
class Result:
    plan: CarePlan
    simple: dict[str, tuple[str, str]]
    english: dict[str, object]
    hindi: dict[str, object]
    issues: list[Issue]
    review: list[str]
    notes: list[str]
    stats: Counter[str]
    readability: list[dict[str, object]]

    @property
    def needs_human_review(self) -> bool:
        return bool(self.review)


def _told(llm: LLM, why: str) -> LLM:
    return lambda prompt: llm(f"{prompt}\n\nAn earlier answer was rejected: {why}")


def _why(text: str, pair: tuple[str, str] | None, notes: list[str]) -> str | None:
    """Why this rewrite cannot be used, or None if it passes every check."""
    if pair is None:
        return "; ".join(notes) or "missing in reply"
    issues = free_text_issues("", text, pair[0], pair[1])
    return "; ".join(f"{i.kind}: {i.detail}" for i in issues) or None


def _one(text: str, llm: LLM, why: str) -> tuple[tuple[str, str] | None, list[str]]:
    done, notes = simplify([text], _told(llm, why))
    return done.get(text), notes


# Flesch-Kincaid is not meaningful on a line this short ("Persistent vomiting"
# = grade 20.6): no extra LLM call to make it simpler, reported apart.
SHORT_WORDS = 6


def _too_short(text: str) -> bool:
    return len(text.split()) <= SHORT_WORDS


def simplify_checked(texts: list[str], llm: LLM | None) -> Simplified:
    out = Simplified()
    for text in texts:  # one medical word: the team's glossary, no LLM
        if pair := whole_term(text):
            out.simple[text] = pair
            out.stats["glossary"] += 1
    texts = [t for t in texts if t not in out.simple]
    if llm is None:
        if texts:
            out.notes.append(
                f"not simplified (no LLM): {len(texts)} free-text items kept as written"
            )
        return out
    first, first_notes = simplify(texts, llm)
    for text in texts:
        pair = first.get(text)
        why = _why(text, pair, [n for n in first_notes if text in n])
        tries = 0
        while why and tries < MAX_RETRIES:
            tries += 1
            pair, notes = _one(text, llm, why)
            why = _why(text, pair, notes)
        if why or pair is None:
            out.flagged.append(f"kept as written, needs a human ({why}): {text}")
            out.stats["flagged"] += 1
            continue
        out.stats["repaired" if tries else "first try"] += 1
        grade = en_grade(pair[0])
        if grade > EN_TARGET and _too_short(pair[0]):
            out.stats["too short to grade"] += 1
        elif grade > EN_TARGET:
            simpler, notes = _one(
                text,
                llm,
                f"the English reads at grade {grade:.1f}, above Class 8. Use short "
                "everyday words and short sentences; keep every fact.",
            )
            if (
                simpler
                and not _why(text, simpler, notes)
                and en_grade(simpler[0]) < grade
            ):
                pair = simpler
                out.stats["made simpler"] += 1
            else:
                out.stats["rolled back"] += 1
        out.simple[text] = pair
    return out


def finish(
    doc: Document, plan: CarePlan, plan_review: list[str], llm: LLM | None
) -> Result:
    """Simplify (with repair), build the English and Hindi lines, check it all."""
    done = simplify_checked(free_texts(plan), llm)
    english = english_plan(plan)
    hi_medicines, hi_follow_ups, hi_review = hindi_plan(
        plan, {text: pair[1] for text, pair in done.simple.items()}
    )
    issues = check(
        doc,
        plan,
        done.simple,
        english["medicines"],  # type: ignore[arg-type]
        english["follow_ups"],  # type: ignore[arg-type]
        hi_medicines,
        hi_follow_ups,
    )
    review = [
        *plan_review,
        *done.flagged,
        *hi_review,
        *(f"{i.kind} {i.clause_id}: {i.detail}" for i in issues),
    ]
    readability: list[dict[str, object]] = [
        {
            "source": text,
            "en_grade": en_grade(en),
            "too_short_to_grade": _too_short(en),
            "hi_words_per_sentence_proxy": round(hi_words_per_sentence(hi), 1),
        }
        for text, (en, hi) in done.simple.items()
    ]
    return Result(
        plan=plan,
        simple=done.simple,
        english=dict(english),
        hindi={"medicines": hi_medicines, "follow_ups": hi_follow_ups},
        issues=issues,
        review=review,
        notes=done.notes,
        stats=done.stats,
        readability=readability,
    )
