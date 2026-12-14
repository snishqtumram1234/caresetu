"""An EMR export in JSON (test set 2, Chunk 30), written out as a plain-text
summary so the same code reads it.

Each key becomes a heading line, a list one line per item, an object one
"key: value" line per field, and warning signs their action line then one line
per sign. Medicines given as objects become a pipe table. Medicines marked for
the baby ("For baby: ..." or "for": "baby") go under their own baby heading.
Values are copied as written; nothing is added. An unknown key keeps its own
name as a heading, which the reader flags.
"""

from typing import Any

# JSON key (lower case, no "_") -> the heading written for it.
KEYS = {
    "patient": "Patient details",
    "patientdetails": "Patient details",
    "demographics": "Patient details",
    "diagnosis": "Final diagnosis",
    "finaldiagnosis": "Final diagnosis",
    "dx": "Final diagnosis",
    "hospitalcourse": "Hospital course",
    "clinicalsummary": "Hospital course",
    "course": "Hospital course",
    "dischargemedications": "Discharge medications",
    "rxondischarge": "Discharge medications",
    "medications": "Discharge medications",
    "warningsigns": "Warning signs",
    "redflags": "Warning signs",
    "returnif": "Warning signs",
    "lifestyle": "Advice on discharge",
    "advice": "Advice on discharge",
    "dietactivity": "Advice on discharge",
    "followup": "Follow up",
    "nextvisit": "Follow up",
    "review": "Follow up",
}
MEDICINES = "Discharge medications"
BABY_MEDICINES = "Baby's medicines"  # ingest.BABY_MEDS_HEADING
# Medicine object fields -> the table's column labels.
LABELS = {
    "name": "Medicine",
    "dose": "Dose",
    "frequency": "Frequency",
    "timing": "Timing",
    "duration": "Duration",
    "remarks": "Remarks",
    "status": "Status",
}
BABY_PREFIX = "for baby:"


def _key(name: str) -> str:
    return name.lower().replace("_", "")


def _title(name: str) -> str:
    """ "implant_card" / "implantCard" -> "Implant card"."""
    words = "".join(f" {c}" if c.isupper() else c for c in name).replace("_", " ")
    return " ".join(words.split()).capitalize()


def _for_baby(item: object) -> bool:
    if isinstance(item, dict):
        return str(item.get("for", "")).strip().lower() == "baby"
    return isinstance(item, str) and item.lower().startswith(BABY_PREFIX)


def _medicines(items: list[Any]) -> list[str]:
    objects = [i for i in items if isinstance(i, dict)]
    lines = [f"- {i[len(BABY_PREFIX):].strip()}" if _for_baby(i) else f"- {i}"
             for i in items if not isinstance(i, dict)]  # fmt: skip
    if objects:
        fields = [f for f in LABELS if any(f in o for o in objects)]
        lines += [
            "| " + " | ".join(LABELS[f] for f in fields) + " |",
            "|" + "---|" * len(fields),
            *(
                "| " + " | ".join(str(o.get(f, "-")) for f in fields) + " |"
                for o in objects
            ),
        ]
    return lines


def _section(heading: str, value: Any) -> list[str]:
    lines = [f"{heading}:"]
    if isinstance(value, dict) and "signs" in value:
        action = value.get("action")
        lines += [f"{action} if any of the following:"] if action else []
        lines += [f"- {sign}" for sign in value["signs"]]
    elif isinstance(value, dict):
        lines += [f"{_title(k)}: {v}" for k, v in value.items()]
    elif isinstance(value, list) and heading == MEDICINES:
        lines += _medicines([i for i in value if not _for_baby(i)])
    elif isinstance(value, list):
        lines += [f"- {item}" for item in value]
    else:
        lines.append(str(value))
    return lines


def json_to_text(data: dict[str, Any]) -> str:
    if not isinstance(data, dict):
        raise TypeError("not a discharge summary: expected a JSON object")
    lines: list[str] = []
    if "facility" in data:
        lines += [str(data["facility"]), ""]
    babies: list[Any] = []
    for name, value in data.items():
        if _key(name) in ("documenttype", "facility"):
            continue
        heading = KEYS.get(_key(name), _title(name))
        if heading == MEDICINES and isinstance(value, list):
            babies += [i for i in value if _for_baby(i)]
        lines += [*_section(heading, value), ""]
    if babies:
        lines += [f"{BABY_MEDICINES}:", *_medicines(babies), ""]
    return "\n".join(lines)
