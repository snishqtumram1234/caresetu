"""Chunk 20: the synthetic summaries rewritten into other layouts.

Real hospitals do not use our template. Each layout here changes only how a
summary looks (headings, table shape, case, timing words), never what it says,
so the answer keys stay valid and a score per layout shows how well the engine
reads that layout. The layouts are our guesses at common styles, not real
hospital formats.

Usage: python -m caresetu.layouts   (writes .cache/layouts/<layout>.json)
"""

import json
import re
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC = ROOT / "synthetic"
# A summary in a layout we did not write (from a team member), with a key
# written by hand from its medicine table.
OUTSIDE = SYNTHETIC / "outside" / "riverbend.json"
OUT = ROOT / ".cache" / "layouts"

LAYOUTS = ("template", "dashed", "numbered", "markdown", "prose", "words")
MEDS = "ADVICE ON DISCHARGE MEDICINE"
# Other names hospitals use for the same sections.
RENAME = {
    "FINAL DIAGNOSIS": "Diagnosis",
    "CHIEF COMPLAINTS & REASON FOR ADMISSION": "Chief complaint",
    "HISTORY": "Past history",
    "LOCAL EXAMINATION": "Examination",
    "HOSPITAL COURSE & TREATMENT GIVEN": "Hospital course",
    "SURGERY DETAILS": "Procedure",
    "CONDITION AT DISCHARGE": "Condition at discharge",
    "ADVISE ON DISCHARGE": "Discharge instructions",
    "FOLLOW UP DETAIL": "Follow-up",
    "WHEN AND HOW TO OBTAIN EMERGENCY CARE": "Return to hospital immediately if",
    "INVESTIGATION": "Investigations",
    MEDS: "Discharge medications",
}
# The "words" layout writes the timing code out, as many hospitals do.
CODE_WORDS = {
    "OD": "once daily",
    "BD": "twice daily",
    "TDS": "three times a day",
    "QID": "four times a day",
    "HS": "at bedtime",
    "SOS": "as needed",
}
RULE = "-" * 74


@dataclass
class Parsed:
    header: list[str]  # the FAKE marker, then "KEY : VALUE" lines
    sections: list[tuple[str, list[str]]]  # (heading without " :", body lines)
    rows: list[list[str]]  # medicine table rows, 9 cells each


def load_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for path in sorted(SYNTHETIC.glob("batch_*.json")):
        items += json.loads(path.read_text(encoding="utf-8"))
    return items


def parse(text: str) -> Parsed:
    """Our template: blank-line sections, each starting "HEADING :"."""
    first, *chunks = text.strip("\n").split("\n\n")
    sections, rows = [], []
    for chunk in chunks:
        heading, *body = chunk.splitlines()
        heading = re.sub(r"\s*:\s*$", "", heading)
        if heading == MEDS:
            rows = [[c.strip() for c in line.split("|")] for line in body[1:]]
            assert all(len(r) == 9 for r in rows), heading
        sections.append((heading, body))
    return Parsed(first.splitlines(), sections, rows)


def _days(cell: str, words: str = "{} days") -> str:
    return words.format(cell) if cell.isdigit() else cell


def _fields(parsed: Parsed) -> list[tuple[str, str]]:
    return [
        (key.strip(), value.strip())
        for key, value in (line.split(" : ", 1) for line in parsed.header[1:])
    ]


def _wrap(text: str, width: int) -> list[str]:
    return textwrap.wrap(
        text, width, break_long_words=False, break_on_hyphens=False
    ) or [""]


def _dashed_table(rows: list[list[str]]) -> list[str]:
    """Space-aligned, long cells wrapped onto the next lines (as in real PDFs)."""
    widths = (3, 24, 10, 22, 10)
    labels = ("#", "Medication", "Dose", "Frequency", "Duration")
    lines = ["  ".join(c.ljust(w) for c, w in zip(labels, widths)).rstrip()]
    lines.append("  ".join("-" * w for w in widths))
    for row in rows:
        no, name, dose, freq, days = row[0], row[1], row[2], row[3], row[8]
        # Never at a hyphen: "ZERODOL-SP" must come back whole.
        name_lines = _wrap(name, 24)
        freq_lines = _wrap(freq, 22)
        for i in range(max(len(name_lines), len(freq_lines))):
            cells = (
                no if i == 0 else "",
                name_lines[i] if i < len(name_lines) else "",
                dose if i == 0 else "",
                freq_lines[i] if i < len(freq_lines) else "",
                (_days(days) or "-") if i == 0 else "",
            )
            lines.append("  ".join(c.ljust(w) for c, w in zip(cells, widths)).rstrip())
    return lines


def _dashed(parsed: Parsed) -> str:
    out = [
        "=" * 74,
        " " + parsed.header[0],
        "=" * 74,
        "",
        RULE,
        "PATIENT INFORMATION",
        RULE,
    ]
    out += [f"{key.title():<18}: {value}" for key, value in _fields(parsed)]
    others = [s for s in parsed.sections if s[0] != MEDS]
    meds = next(s for s in parsed.sections if s[0] == MEDS)
    at = next(i for i, s in enumerate(others) if s[0] == "CONDITION AT DISCHARGE") + 1
    for heading, body in [*others[:at], meds, *others[at:]]:
        out += ["", RULE, RENAME[heading].upper(), RULE]
        out += _dashed_table(parsed.rows) if heading == MEDS else body
    return "\n".join([*out, "", "=" * 74]) + "\n"


def _numbered(parsed: Parsed) -> str:
    out = [parsed.header[0], ""]
    out += [f"{key.capitalize()}: {value}" for key, value in _fields(parsed)]
    for heading, body in parsed.sections:
        out += ["", f"{RENAME[heading]}:"]
        if heading != MEDS:
            out += body
            continue
        for row in parsed.rows:
            parts = [row[1], row[2], row[3], _days(row[8])]
            out.append(f"{row[0]}. " + " - ".join(p for p in parts if p))
    return "\n".join(out) + "\n"


def _markdown(parsed: Parsed) -> str:
    out = ["# Discharge summary", "", parsed.header[0], ""]
    out += [f"- **{key.capitalize()}**: {value}" for key, value in _fields(parsed)]
    for heading, body in parsed.sections:
        out += ["", f"## {RENAME[heading]}", ""]
        if heading != MEDS:
            out += body
            continue
        out += ["| # | Medicine | Dose | Frequency | Days |", "|---|---|---|---|---|"]
        out += [f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[8]} |" for r in parsed.rows]
    return "\n".join(out) + "\n"


def _prose(parsed: Parsed) -> str:
    """No table and no bullets: everything in sentences."""
    out = [parsed.header[0], ""]
    out.append(
        " ".join(f"{key.capitalize()}: {value}." for key, value in _fields(parsed))
    )
    for heading, body in parsed.sections:
        if heading == MEDS:
            text = " ".join(
                "Take "
                + ", ".join(
                    p for p in (r[1], r[2], r[3], _days(r[8], "for {} days")) if p
                )
                + "."
                for r in parsed.rows
            )
        elif all(line.startswith("- ") for line in body):
            text = " ".join(
                line[2:] if line.endswith(".") else line[2:] + "." for line in body
            )
        else:
            text = " ".join(body)
        out += ["", f"{RENAME[heading]}: {text}"]
    return "\n".join(out) + "\n"


def _dose_words(dose: str) -> str:
    def form(found: re.Match[str]) -> str:
        word = {"TAB": "tablet", "CAP": "capsule"}[found[2]]
        return f"{found[1]} {word}" + ("" if found[1] == "1" else "s")

    return re.sub(r"\b([0-9]+) (TAB|CAP)S?\b\.?", form, dose).lower()


def _freq_words(freq: str) -> str:
    code = re.match(r"(OD|BD|TDS|QID|HS|SOS)\b", freq)
    if not code:
        return freq.lower()
    return CODE_WORDS[code[1]] + freq[code.end() :].lower()


def _words(parsed: Parsed) -> str:
    """Sentence case, timing codes written out ("twice daily"), list style."""
    out = [parsed.header[0], ""]
    out += [
        f"{key.capitalize()}: {value.capitalize()}" for key, value in _fields(parsed)
    ]
    for heading, body in parsed.sections:
        out += ["", f"{RENAME[heading]}:"]
        if heading != MEDS:
            out += [line.capitalize() for line in body]
            continue
        for r in parsed.rows:
            how = " ".join(p for p in (_dose_words(r[2]), _freq_words(r[3])) if p)
            days = _days(r[8], "for {} days").lower()
            out.append(
                f"{r[0]}. {r[1].title()} - " + " ".join(p for p in (how, days) if p)
            )
    return "\n".join(out) + "\n"


def render(text: str, layout: str) -> str:
    if layout == "template":
        return text
    build = {
        "dashed": _dashed,
        "numbered": _numbered,
        "markdown": _markdown,
        "prose": _prose,
        "words": _words,
    }[layout]
    return build(parse(text))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    items = load_items()
    for layout in LAYOUTS:
        out = [
            {**item, "summary_text": render(str(item["summary_text"]), layout)}
            for item in items
        ]
        path = OUT / f"{layout}.json"
        path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{len(out)} summaries -> {path}")


if __name__ == "__main__":
    main()
