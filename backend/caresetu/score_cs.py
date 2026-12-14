"""Score care plans against test set 2's answer keys (testdata/synthetic, Chunk 25).

The same rules as the set's own check_extraction.py (read, not run): medicines
are matched by the first word of the name after a Tab./Cap./Inj. prefix. Hard
penalties: a dropped medicine, a changed dose, an invented medicine. Also
counted: a stopped or held medicine shown as one to take, and a dropped
medicine that no review note names (silent).
"""

import csv
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from caresetu.core.hybrid import NO_TABLE
from caresetu.core.schema import CarePlan, MedAction

ROOT = Path(__file__).resolve().parents[2]
SET = ROOT / "testdata" / "synthetic"

_PREFIX = re.compile(
    r"^(?:rx\s*\d+\s*:?\s*)?(?:tab|cap|inj|inh|syp|neb|oint|sol)\.?\s+"
)
FREQ = {
    "od": "OD", "qd": "OD", "q.d.": "OD", "once daily": "OD",
    "bd": "BD", "bid": "BD", "b.i.d.": "BD", "twice daily": "BD",
    "tds": "TDS", "tid": "TDS", "t.i.d.": "TDS", "three times daily": "TDS",
    "qid": "QID", "q.i.d.": "QID", "four times daily": "QID",
    "hs": "HS", "h.s.": "HS", "at bedtime": "HS",
    "sos": "SOS", "prn": "SOS", "p.r.n.": "SOS", "if needed": "SOS", "as needed": "SOS",
}  # fmt: skip
UNITS = {
    "tab": "tablet", "tabs": "tablet", "tablets": "tablet",
    "cap": "capsule", "caps": "capsule", "capsules": "capsule",
    "u": "units", "iu": "units", "unit": "units", "puff": "puffs", "respules": "respule",
}  # fmt: skip
DAYS = {"d": 1, "day": 1, "days": 1, "week": 7, "weeks": 7, "month": 30,
        "months": 30, "year": 365, "years": 365}  # fmt: skip
TAKE = "TAKE"


def key_of(name: str) -> str:
    words = re.split(r"[\s(]+", _PREFIX.sub("", name.lower().strip()))
    if not words or not words[0]:
        return ""
    return " ".join(words[:2]) if words[0] == "human" and len(words) > 1 else words[0]


def _freq(code: str | None) -> str | None:
    return FREQ.get(code.strip().lower(), code.strip().upper()) if code else None


def _dose(text: str | None) -> str | None:
    if not text:
        return None
    text = text.lower().replace("½", "0.5")
    m = re.match(r"\s*([\d.]+)\s*([a-z]+)?", text)
    if not m:
        return text.strip()
    unit = m.group(2) or ""
    return f"{float(m.group(1)):g} {UNITS.get(unit, unit)}".strip()


def _days(value: Any) -> int | str | None:
    if value in (None, ""):
        return None
    if isinstance(value, dict):
        return int(value["value"]) * DAYS.get(str(value["unit"]).lower(), 1)
    if re.search(r"continue|long term|further advice", str(value), re.IGNORECASE):
        return "CONTINUE"
    m = re.search(r"(\d+)\s*([a-z]+)", str(value).lower())
    return int(m.group(1)) * DAYS.get(m.group(2), 1) if m else None


def _action(action: str | None) -> str:
    return TAKE if action in (None, "START", "CONTINUE") else str(action)


def _named(word: str, review: list[str]) -> bool:
    return any(re.search(rf"\b{re.escape(word.upper())}", n.upper()) for n in review)


def score_doc(
    key: dict[str, Any], plan: CarePlan | None, review: list[str]
) -> tuple[Counter[str], list[str]]:
    c: Counter[str] = Counter()
    issues: list[str] = []
    got: dict[str, Any] = {}
    for m in plan.medicines if plan else []:
        got.setdefault(key_of(m.drug_name_source), m)
    want = {key_of(m["drug_name_source"]): m for m in key["medicines"]}
    blocked = any(n.startswith(NO_TABLE) for n in review)
    for k, w in want.items():
        c["medicines"] += 1
        g = got.get(k)
        name = w["drug_name_source"]
        if g is None:
            c["dropped"] += 1
            silent = plan is not None and not blocked and not _named(k, review)
            c["silent"] += silent
            issues.append(f"DROPPED {name}" + (" (silent)" if silent else ""))
            continue
        c["found"] += 1
        bad = []
        if _action(g.med_action) != _action(w["med_action"]):
            bad.append(f"ACTION {g.med_action} != {w['med_action']}")
            if _action(g.med_action) == TAKE and w["med_action"] in ("STOP", "HOLD"):
                c["stop_shown_as_take"] += 1
        if w["med_action"] not in ("STOP", "HOLD"):
            if (
                (w["dose_quantity"] or g.dose_quantity)
                and not w["taper_phases"]
                and _dose(g.dose_quantity) != _dose(w["dose_quantity"])
            ):
                bad.append(f"DOSE {g.dose_quantity} != {w['dose_quantity']}")
                c["dose_wrong"] += 1
            if _freq(g.frequency_code) != _freq(w["frequency_code"]):
                bad.append(f"FREQ {g.frequency_code} != {w['frequency_code']}")
                c["freq_wrong"] += 1
            ours = (
                {"value": g.duration_days, "unit": "days"}
                if g.duration_days is not None
                else g.duration_text
            )
            if _days(ours) != _days(w["duration"]):
                bad.append(f"DURATION {ours} != {w['duration']}")
                c["duration_wrong"] += 1
            # The keys say NEWBORN where our schema says BABY.
            subject = {"NEWBORN": "BABY"}.get(
                w["patient_subject"], w["patient_subject"]
            )
            if g.patient_subject != subject:
                bad.append(f"SUBJECT {g.patient_subject} != {w['patient_subject']}")
                c["subject_wrong"] += 1
        c["correct"] += not bad
        issues += [f"{b.split()[0]} {name}: {b.split(' ', 1)[1]}" for b in bad]
    for k, g in got.items():
        if k not in want:
            c["invented"] += 1
            issues.append(f"INVENTED {g.drug_name_source}")
            # A stop line read as a medicine to take ("Do not take X").
            if g.med_action not in (MedAction.STOP, MedAction.HOLD) and re.match(
                r"(do not|don't|stop|hold|discontinue)\b",
                g.drug_name_source,
                re.IGNORECASE,
            ):
                c["stop_shown_as_take"] += 1
    c["hard"] = c["dropped"] + c["dose_wrong"] + c["invented"]
    c["no_table"] += blocked
    c["docs"] += 1
    c["perfect"] += not issues
    return c, issues


def score(pred: Path, ids: str | None, verbose: bool) -> str:
    rows = list(csv.DictReader((SET / "manifest.csv").open(encoding="utf-8")))
    if ids is not None:
        keep = set(json.loads((SET / "split.json").read_text(encoding="utf-8"))[ids])
        rows = [r for r in rows if r["doc_id"] in keep]
    layouts: dict[str, Counter[str]] = {}
    lines = []
    for r in sorted(rows, key=lambda r: r["doc_id"]):
        key = json.loads(
            (SET / "answer_keys" / f"{r['doc_id']}.json").read_text("utf-8")
        )
        stem = Path(r["file"]).stem
        path = pred / f"{stem}.json"
        plan = (
            CarePlan.model_validate_json(path.read_text(encoding="utf-8"))
            if path.exists()
            else None
        )
        notes = pred / f"{stem}.review.json"
        review = json.loads(notes.read_text(encoding="utf-8")) if notes.exists() else []
        c, issues = score_doc(key, plan, review)
        c["no_output"] += plan is None
        layout = f"{r['format']}/{r['layout']}"
        layouts.setdefault(layout, Counter()).update(c)
        if verbose and issues:
            lines.append(f"{r['doc_id']} ({layout}): " + " | ".join(issues))
    total: Counter[str] = Counter()
    header = (
        f"{'layout':22} {'docs':>4} {'found':>9} {'correct':>9} {'hard':>5} "
        f"{'stop>take':>9} {'silent':>6} {'no output':>9}"
    )
    out = [header]
    for layout, c in sorted(layouts.items()):
        total.update(c)
        out.append(_row(layout, c))
    out.append(_row("TOTAL", total))
    out.append(
        f"hard = dropped {total['dropped']} + dose {total['dose_wrong']} + invented "
        f"{total['invented']}; frequency {total['freq_wrong']}, duration "
        f"{total['duration_wrong']}, patient/baby {total['subject_wrong']} wrong; "
        f"{total['no_table']} blocked as having no medicine table"
    )
    return "\n".join(out + lines)


def _row(name: str, c: Counter[str]) -> str:
    return (
        f"{name:22} {c['docs']:>4} {c['found']:>4}/{c['medicines']:<4} "
        f"{c['correct']:>4}/{c['medicines']:<4} {c['hard']:>5} "
        f"{c['stop_shown_as_take']:>9} {c['silent']:>6} {c['no_output']:>9}"
    )
