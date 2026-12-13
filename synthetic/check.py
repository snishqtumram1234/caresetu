"""Check Gemini's FAKE batches: does each answer key agree with its summary text?

Usage: python synthetic/check.py synthetic/batch_001.json

It only checks consistency. It cannot tell whether a drug or dose makes medical sense.
"""

import json
import re
import sys

MARKER = "FAKE - SYNTHETIC TEST DATA - NOT A REAL PATIENT"
HEADINGS = [
    "FINAL DIAGNOSIS",
    "CHIEF COMPLAINTS",
    "HISTORY :",
    "LOCAL EXAMINATION",
    "HOSPITAL COURSE",
    "CONDITION AT DISCHARGE",
    "ADVISE ON DISCHARGE",
    "FOLLOW UP DETAIL",
    "WHEN AND HOW TO OBTAIN EMERGENCY CARE",
    "INVESTIGATION :",
    "ADVICE ON DISCHARGE MEDICINE",
]
COLUMNS = ["no", "name", "dose", "freq", "morning", "noon", "evening", "night", "days"]
# Ticks expected per day. Frequencies not listed here are reported for a human to read.
TIMES_A_DAY = {r"OD|ONCE A DAY|HS": 1, r"BD|BID|TWICE A DAY": 2, r"TDS|TID|THRICE A DAY": 3, r"QID": 4}


def norm(text: str) -> str:
    """Upper-case, single spaces, no trailing full stop."""
    return " ".join(str(text).upper().split()).rstrip(".")


def dose_norm(text: str) -> str:
    return re.sub(r"\b(TAB|CAP)(LET|SULE)?S?\b\.?", r"\1", norm(text))


def table_rows(text: str) -> list[dict[str, str]]:
    table = text.split("ADVICE ON DISCHARGE MEDICINE")[-1]
    rows = []
    for line in table.splitlines():
        cells = [c.strip() for c in line.split("|")]
        if len(cells) == len(COLUMNS) and cells[0] != "S.NO":
            rows.append(dict(zip(COLUMNS, cells)))
        elif "|" in line and cells[0] != "S.NO":
            rows.append({"bad": line})
    return rows


def bullets(text: str, start: str, end: str) -> list[str]:
    section = text.split(start)[-1].split(end)[0]
    return [norm(line.lstrip(" -")) for line in section.splitlines() if line.lstrip().startswith("-")]


def check_summary(item: dict) -> list[str]:
    errors: list[str] = []
    text, key = item["summary_text"], item["answer_key"]
    body = norm(text)

    if text.splitlines()[0].strip() != MARKER:
        errors.append("first line is not the FAKE marker")
    positions = [text.find(h) for h in HEADINGS]
    if -1 in positions or positions != sorted(positions):
        errors.append("a section heading is missing or out of order")

    def in_text(value: str, label: str) -> None:
        if norm(value) not in body:
            errors.append(f"{label} is in the key but not in the text: {value!r}")

    rows = table_rows(text)
    errors += [f"broken table row: {r['bad']!r}" for r in rows if "bad" in r]
    by_name = {norm(r["name"]): r for r in rows if "bad" not in r}
    meds = key["discharge_medicines"]
    key_names = {norm(m["name_as_written"]) for m in meds}
    errors += [f"table medicine missing from key: {n}" for n in by_name if n not in key_names]

    for med in meds:
        name = norm(med["name_as_written"])
        in_text(med["name_as_written"], "medicine")
        if med["timing"]:
            in_text(med["timing"], f"{name}: timing")
        row = by_name.get(name)
        if row is None:
            if med["action"] not in ("STOP", "HOLD"):
                errors.append(f"{name}: action {med['action']} but no table row")
            continue
        if med["taper_phases"]:
            errors.append(f"{name}: taper, read this row by hand")
            continue
        for field, cell in (("dose_quantity", "dose"), ("frequency_as_written", "freq"), ("duration_days", "days")):
            want, got = med[field], row[cell]
            if want is None:
                # "ONCE A DAY (AT NIGHT)" style cells are never null
                if got:
                    errors.append(f"{name}: key says {field} is null, table says {got!r}")
            elif field == "dose_quantity":
                if dose_norm(want) != dose_norm(got):
                    errors.append(f"{name}: dose {want!r} in key, {got!r} in table")
            elif field == "frequency_as_written":
                if norm(want) not in norm(got):
                    errors.append(f"{name}: frequency {want!r} in key, {got!r} in table")
            elif str(want) != got:
                errors.append(f"{name}: duration {want} in key, {got!r} in table")

        ticks = [row[c].upper() for c in ("morning", "noon", "evening", "night")]
        freq = norm(re.sub(r"\(.*?\)", "", row["freq"]))
        if not freq or "SOS" in freq or med["action"] == "PRN_SOS":
            continue
        times = next((n for pattern, n in TIMES_A_DAY.items() if re.fullmatch(pattern, freq)), None)
        if times is None:
            errors.append(f"{name}: unknown frequency {row['freq']!r}, check its ticks by hand")
        elif ticks.count("YES") != times:
            errors.append(f"{name}: {row['freq']!r} but {ticks.count('YES')} YES ticks")

    for value in key["in_hospital_only_medicines"]:
        in_text(value, "in-hospital medicine")
        if norm(value) in by_name:
            errors.append(f"in-hospital medicine is also in the take-home table: {value!r}")
    for value in key["warning_signs"]:
        in_text(value, "warning sign")
    for entry in key["diet_activity"]:
        in_text(entry["instruction"], "diet/activity")
    for entry in key["follow_ups"]:
        in_text(entry["when"], "follow-up time")
        in_text(entry["where_or_test"], "follow-up place")

    warnings = {norm(v) for v in key["warning_signs"]}
    advice = {norm(e["instruction"]) for e in key["diet_activity"]}
    for line in bullets(text, "WHEN AND HOW TO OBTAIN EMERGENCY CARE", "INVESTIGATION :"):
        if line not in warnings:
            errors.append(f"warning sign in text but not in key: {line!r}")
    for line in bullets(text, "ADVISE ON DISCHARGE", "FOLLOW UP DETAIL"):
        if line not in advice:
            errors.append(f"advice in text but not in key: {line!r}")
    return errors


def check_batch(batch: list[dict]) -> dict[str, list[str]]:
    report = {item["id"]: check_summary(item) for item in batch}
    ids = [item["id"] for item in batch]
    batch_errors = []
    if len(batch) != 10:
        batch_errors.append(f"expected 10 summaries, got {len(batch)}")
    if len(set(ids)) != len(ids) or not all(re.fullmatch(r"FAKE\d+", i) for i in ids):
        batch_errors.append("ids must be unique and look like FAKE0001")
    if len({item["domain"] for item in batch}) != 1:
        batch_errors.append("more than one domain in the batch")
    report["batch"] = batch_errors
    return report


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8-sig") as handle:
        results = check_batch(json.load(handle))
    for name, errors in results.items():
        for error in errors:
            print(f"{name}: {error}")
    total = sum(len(e) for e in results.values())
    print(f"{total} problem(s) found in {len(results) - 1} summaries")
    sys.exit(1 if total else 0)
