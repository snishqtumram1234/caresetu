"""Our stand-in scorer: predicted CarePlans vs the synthetic answer keys.

NOT the official score. evaluate.py is not released; this counts the errors
ROADMAP names (missing medicine, wrong dose / frequency / duration, invented
medicine) plus wrong action (a stopped drug shown as "take"), and missing
warning signs, advice and follow-ups. Timing is not scored yet: the prompt
copies the Morning/Night ticks into timing, the keys hold only written words.

ASSUMPTION: matching rules below are ours. Swap in evaluate.py on hackathon day.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from caresetu.core.hybrid import NO_TABLE
from caresetu.core.schema import CarePlan, MedAction, Medicine

# The one place that maps a written frequency to a code.
FREQUENCY_CODES = {
    "OD": "OD",
    "ONCE A DAY": "OD",
    "ONCE DAILY": "OD",
    "BD": "BD",
    "TWICE A DAY": "BD",
    "TWICE DAILY": "BD",
    "TDS": "TDS",
    "THRICE A DAY": "TDS",
    "QID": "QID",
    "HS": "HS",
    "SOS": "SOS",
}

# START and CONTINUE both mean "take it"; telling them apart is not scored.
_TAKE = {MedAction.START, MedAction.CONTINUE}


@dataclass
class DocScore:
    doc_id: str
    key_medicines: int = 0
    correct_medicines: int = 0
    errors: Counter[str] = field(default_factory=Counter)
    details: list[str] = field(default_factory=list)
    # Missing key medicines no review note names (None: review not given).
    silent: int | None = None

    def add(self, kind: str, detail: str) -> None:
        self.errors[kind] += 1
        self.details.append(f"{kind}: {detail}")


def norm(text: str | None) -> str:
    """Upper case, single spaces, no trailing full stop."""
    return " ".join(str(text or "").upper().split()).rstrip(".")


def dose_norm(text: str | None) -> str:
    """'1 tablet' == '1 TAB' == '1 TAB.'; '75 MG' == '75MG'."""
    out = re.sub(r"\b(TAB|CAP)(LET|SULE)?S?\b\.?", r"\1", norm(text))
    return re.sub(r"(\d)\s+(?=[A-Z])", r"\1", out)


def _same_name(a: str, b: str) -> bool:
    """Equal, or one is the other with whole words added (e.g. a strength)."""
    a, b = f" {norm(a)} ", f" {norm(b)} "
    return a in b or b in a


def _quoted(wanted: str, quotes: list[str]) -> bool:
    w = norm(wanted)
    return any(w in q or (q and q in w) for q in map(norm, quotes))


def _key_word(name: str) -> str:
    """The word a review note would name: TAB. ECOSPRIN 75 MG -> ECOSPRIN."""
    rest = re.sub(r"^(TAB|CAP|INJ|SYP|SYRUP|INH|NEB|DROPS?)\.?\s+", "", norm(name))
    return rest.split()[0] if rest else ""


def _silent(missing: list[str], review: list[str]) -> int:
    """Missing medicines the doctor is not told about: no note names them and
    the plan is not blocked as having no medicine table."""
    if any(note.startswith(NO_TABLE) for note in review):
        return 0
    notes = [note.upper() for note in review]
    return sum(
        not any(re.search(rf"\b{re.escape(_key_word(n))}\b", note) for note in notes)
        for n in missing
    )


def score_doc(
    doc_id: str,
    key: dict[str, Any],
    plan: CarePlan | None,
    review: list[str] | None = None,
) -> DocScore:
    result = DocScore(doc_id)
    home = (
        []
        if plan is None
        else [m for m in plan.medicines if m.med_action != MedAction.IN_HOSPITAL_ONLY]
    )
    unmatched = list(home)
    missing: list[str] = []
    for want in key["discharge_medicines"]:
        result.key_medicines += 1
        name = want["name_as_written"]
        got = next(
            (m for m in unmatched if norm(m.drug_name_source) == norm(name)), None
        )
        got = got or next(
            (m for m in unmatched if _same_name(m.drug_name_source, name)), None
        )
        if got is None:
            result.add("missing_medicine", name)
            missing.append(name)
            continue
        unmatched.remove(got)
        if _check_medicine(result, want, got):
            result.correct_medicines += 1
    for m in unmatched:
        result.add("invented_medicine", m.drug_name_source)
    if review is not None and plan is not None:
        result.silent = _silent(missing, review)

    quotes = {
        "warning": [] if plan is None else [w.raw_quote for w in plan.warning_signs],
        "advice": [] if plan is None else [d.raw_quote for d in plan.diet_activity],
        "follow_up": [] if plan is None else [f.raw_quote for f in plan.follow_ups],
    }
    for text in key["warning_signs"]:
        if not _quoted(text, quotes["warning"]):
            result.add("missing_warning", text)
    for entry in key["diet_activity"]:
        if not _quoted(entry["instruction"], quotes["advice"]):
            result.add("missing_advice", entry["instruction"])
    for entry in key["follow_ups"]:
        if not _quoted(entry["when"], quotes["follow_up"]):
            result.add("missing_follow_up", entry["when"])
    return result


def _check_medicine(result: DocScore, want: dict[str, Any], got: Medicine) -> bool:
    name = want["name_as_written"]
    before = sum(result.errors.values())
    action = MedAction(want["action"])
    if action != got.med_action and not {action, got.med_action} <= _TAKE:
        result.add("wrong_action", f"{name}: {action} in key, {got.med_action} in plan")
    if not want["taper_phases"]:
        if dose_norm(want["dose_quantity"]) != dose_norm(got.dose_quantity):
            result.add(
                "wrong_dose",
                f"{name}: {want['dose_quantity']!r} vs {got.dose_quantity!r}",
            )
        code = FREQUENCY_CODES.get(norm(want["frequency_as_written"]))
        if want["frequency_as_written"] is not None and code is None:
            result.add(
                "wrong_frequency",
                f"{name}: key frequency {want['frequency_as_written']!r} has no code",
            )
        elif code != got.frequency_code:
            result.add("wrong_frequency", f"{name}: {code} vs {got.frequency_code}")
        if want["duration_days"] != got.duration_days:
            result.add(
                "wrong_duration",
                f"{name}: {want['duration_days']} vs {got.duration_days}",
            )
    return sum(result.errors.values()) == before


def summarize(scores: list[DocScore]) -> str:
    total = sum(s.key_medicines for s in scores)
    correct = sum(s.correct_medicines for s in scores)
    errors: Counter[str] = Counter()
    for s in scores:
        errors.update(s.errors)
    share = 100 * correct / total if total else 0.0
    lines = [
        f"{len(scores)} documents, {correct}/{total} key medicines fully correct ({share:.1f}%)"
    ]
    lines += [f"  {kind}: {count}" for kind, count in sorted(errors.items())]
    checked = [s.silent for s in scores if s.silent is not None]
    if checked:
        lines.append(f"  silent (missing, not named for the doctor): {sum(checked)}")
    return "\n".join(lines)
