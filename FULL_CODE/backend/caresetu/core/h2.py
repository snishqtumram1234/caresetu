"""Reader for the official H2 discharge summaries (plain text, 5 fixed templates).

Rules only, no AI. Every medicine line is either read into a Med, or kept in
`unread` so a human sees it: nothing is dropped silently. Drug names come from
the official drug_reference.csv. A value that is not written stays empty.
"""

import csv
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

# --- the official drug reference ------------------------------------------------


@dataclass
class Drug:
    generic: str
    names: set[str]  # lower case: generic, its parts, brands, aliases
    strengths: list[tuple[str, str]]  # ("40", "mg")
    purpose: str
    hospital_only: bool


def load_drugs(path: Path) -> list[Drug]:
    drugs = []
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            g = row["generic_name"].strip().lower()
            names = {g} | {p.strip() for p in g.split(" + ")}
            names |= {
                b.strip().lower() for b in row["common_brands"].split(";") if b.strip()
            }
            names |= {
                a.strip().lower() for a in row["also_known_as"].split(";") if a.strip()
            }
            strengths = re.findall(
                r"(\d+(?:\.\d+)?)\s*(mg|mcg|g|IU|ml)\b", row["typical_strengths"]
            )
            drugs.append(
                Drug(
                    g,
                    names,
                    strengths,
                    row["plain_language_purpose"].strip(),
                    row["used_at_discharge"].startswith("no"),
                )
            )
    return drugs


def find_drug(name: str, drugs: list[Drug]) -> Drug | None:
    """The drug whose longest known name is written in `name`."""
    low = name.lower()
    best, best_len = None, 0
    for d in drugs:
        for n in d.names:
            if len(n) > best_len and re.search(
                r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])", low
            ):
                best, best_len = d, len(n)
    return best


# --- what we read ---------------------------------------------------------------


@dataclass
class Med:
    line: str  # the source line (or table row), as written
    name: str  # as written, without "Tab." etc.
    form: str  # tablet, capsule, injection, ...
    generic: str | None
    dose: str  # as written; a bare brand number gets its unit from the reference
    freq_code: str | None  # OD BD TDS QID HS SOS WEEKLY
    slots: str | None  # "1-0-1"
    route: str | None  # PO SC SL Eye ...
    timing: str
    duration: str  # "5 days", "lifelong", "till next review", "" = not written
    sos_for: str
    extras: list[str] = field(default_factory=list)
    taper: list[tuple[str, str, str]] = field(
        default_factory=list
    )  # (dose, freq code, duration)
    flags: list[str] = field(default_factory=list)
    freq_written: str = (
        ""  # the frequency words as written ("OD", "1-0-1", "twice daily")
    )


@dataclass
class FollowUp:
    date: str  # YYYY-MM-DD
    line: str
    with_whom: str
    purpose: str


@dataclass
class H2Plan:
    medicines: list[Med] = field(default_factory=list)
    stops: list[tuple[str, str]] = field(
        default_factory=list
    )  # (name with strength, reason)
    continue_previous: list[str] = field(default_factory=list)
    warning_signs: list[str] = field(default_factory=list)
    diet: list[str] = field(default_factory=list)
    activity: list[str] = field(default_factory=list)
    wound_care: list[str] = field(default_factory=list)
    other_advice: list[str] = field(default_factory=list)
    follow_ups: list[FollowUp] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)  # lines a human must check


# --- sections -------------------------------------------------------------------

MED_HEADS = {
    "DISCHARGE MEDICATIONS:",
    "Rx on discharge:",
    "Medications at Discharge:",
    "ADV ON DISCHARGE -",
    "TREATMENT ADVISED ON DISCHARGE:",
}
STOP_HEADS = {"MEDICINES TO BE STOPPED:", "PLEASE STOP:"}
ADVICE_HEADS = {
    "Adv:",
    "ADVICE:",
    "Advice on Discharge:",
    "Instructions -",
    "GENERAL ADVICE:",
}
WARN_HEADS = {
    "RETURN TO EMERGENCY IMMEDIATELY IF:",
    "Review SOS if:",
    "Danger signs - report to Casualty immediately:",
    "Report immediately to Casualty in case of -",
    "COME BACK TO THE HOSPITAL IMMEDIATELY IF:",
}
FU_HEADS = {"FOLLOW-UP:", "F/U:", "Follow-up:", "Follow up -", "REVIEW:"}
SUB_HEADS = {
    "Diet:": "diet",
    "Activity:": "activity",
    "Physical activity:": "activity",
    "Wound:": "wound_care",
    "Wound care:": "wound_care",
    "Care of the wound:": "wound_care",
    "Other:": "other_advice",
    "Others:": "other_advice",
    "Other instructions:": "other_advice",
    "General:": "other_advice",
}
_HEADING = re.compile(r"^[A-Z][A-Za-z/&()' -]{1,60}(?::| -)$")
_END = re.compile(r"^(For any emergency|In case of emergency|Dr\. )")
_BULLET = re.compile(r"^\s*(?:[-•*·]|\d{1,2}[.)])\s+")


def sections(text: str) -> list[tuple[str, str, str]]:
    """-> (section, sub-section, line) for every non-empty line of the sections we read."""
    out = []
    sec, sub = "", ""
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        if _END.match(s):
            sec = ""
            continue
        if s in MED_HEADS:
            sec, sub = "med", ""
        elif s in STOP_HEADS:
            sec, sub = "stop", ""
        elif s in ADVICE_HEADS:
            sec, sub = "advice", ""
        elif s in WARN_HEADS:
            sec, sub = "warn", ""
        elif s in FU_HEADS:
            sec, sub = "fu", ""
        elif sec == "advice" and s in SUB_HEADS:
            sub = SUB_HEADS[s]
        elif _HEADING.match(s) and not _BULLET.match(raw):
            sec = ""
        elif sec:
            out.append((sec, sub, raw.rstrip()))
    return out


# --- medicine lines -------------------------------------------------------------

_FORMS = [
    (r"Tab(?:let)?s?\.?|T\.", "tablet"),
    (r"Cap(?:sule)?s?\.?|C\.", "capsule"),
    (r"Inj(?:ection)?\.?", "injection"),
    (r"Syp\.?|Syrup", "syrup"),
    (r"Inh(?:aler)?\.?|MDI", "inhaler"),
    (r"Rotacap", "rotacap"),
    (r"E/D|Eye drops?", "eye drops"),
    (r"Oint(?:ment)?\.?", "ointment"),
    (r"Sachet", "sachet"),
]
_PREFIX = re.compile(r"^(" + "|".join(p for p, _ in _FORMS) + r")\s+(.*)$")
_STOP_LINE = re.compile(r"^stop\s+", re.IGNORECASE)
_CONTINUE = re.compile(r"\bcontinue\b.*\bprevious\b", re.IGNORECASE)

UNIT = r"(?:mg|mcg|g|ml|mL|IU|U|units?|puffs?|tabs?|tablets?|caps?|capsules?|drops?|sachets?|rotacaps?)"
COUNT_UNIT = r"(?:puffs?|tabs?|tablets?|caps?|capsules?|drops?|sachets?|rotacaps?)"
NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?|½)"
_TOKEN = re.compile(r"\((?:[^()]|\([^()]*\))*\)|\S+")
_SLOTS = r"[\d½]+(?:\.\d+)?-[\d½]+(?:\.\d+)?-[\d½]+(?:\.\d+)?(?:-[\d½]+(?:\.\d+)?)?"

FREQ_WORDS = [
    (r"\bonly if needed \(SOS\)|\bSOS\b", "SOS"),
    (r"\bonce weekly\b|\b1/week\b|\bonce a week\b|\bweekly\b", "WEEKLY"),
    (r"\bQID\b|\bfour times daily\b", "QID"),
    (r"\bTDS\b|\bTID\b|\bthree times daily\b", "TDS"),
    (r"\bBD\b|\btwice daily\b", "BD"),
    (r"\bHS\b", "HS"),
    (r"\bOD\b|\bonce daily\b", "OD"),
]
_ROUTE = re.compile(r"\b(PO|SC|SL|IV|IM)\b")
_DURATIONS = [
    (re.compile(r"\bx\s*(\d+)\s*/\s*(7|52|12)\b"), None),
    (
        re.compile(
            r"\b(?:x|for)\s*(\d+)\s*(days?|d|wks?|weeks?|months?|yrs?|years?)\b"
        ),
        None,
    ),
    (
        re.compile(
            r"\b(?:to continue )?(?:long term \()?life ?long\)?|\blong term\b",
            re.IGNORECASE,
        ),
        "lifelong",
    ),
    (
        re.compile(
            r"\b(?:till|until)\s+(?:the\s+)?(?:next\s+)?(?:review|visit|follow-up)\b",
            re.IGNORECASE,
        ),
        "till next review",
    ),
]
_DUR_UNIT = {"7": "days", "52": "weeks", "12": "months"}


def _duration(m: re.Match[str], fixed: str | None) -> str:
    if fixed:
        return fixed
    n, u = m.group(1), m.group(2)
    if u in _DUR_UNIT:
        unit = _DUR_UNIT[u]
    else:
        unit = {"d": "days", "w": "weeks", "m": "months", "y": "years"}[u[0]]
    return f"{n} {unit[:-1] if n == '1' else unit}"


def _take(rx: str | re.Pattern[str], s: str) -> tuple[re.Match[str] | None, str]:
    m = re.search(rx, s)
    if not m:
        return None, s
    return m, (s[: m.start()] + " " + s[m.end() :]).strip()


def _clean(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip(" ,;-")
    return re.sub(r"\(\s*\)", "", s).strip(" ,;-")


def _split_name(rest: str) -> tuple[str, str]:
    """'Pantoprazole (Pantocid) 40 mg OD ...' -> ('Pantoprazole (Pantocid)', '40 mg OD ...')."""
    toks = _TOKEN.findall(rest)
    i = 0
    while i < len(toks):
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        nxt2 = toks[i + 2] if i + 2 < len(toks) else ""
        mixtard_30 = t == "30" and i > 0 and toks[i - 1].lower() == "mixtard"
        if (
            t.startswith("(")
            or t == "+"
            or t.endswith("%")
            or t == "30/70"
            or mixtard_30
        ):
            i += 1
        elif (
            re.fullmatch(r"\d+", t)
            and re.fullmatch(NUM, nxt)
            and re.fullmatch(COUNT_UNIT, nxt2, re.IGNORECASE)
        ):
            i += 1  # 'Budamate 200 2 puffs': 200 is the strength label
        elif re.search(r"[A-Za-z]", t) and not _is_dose_or_freq(t):
            i += 1
        else:
            break
    return " ".join(toks[:i]), " ".join(toks[i:])


def _is_dose_or_freq(t: str) -> bool:
    if re.fullmatch(UNIT, t, re.IGNORECASE) or _ROUTE.fullmatch(t):
        return True
    if re.fullmatch(r"OD|BD|TDS|TID|QID|HS|SOS|PC|AC", t):
        return True
    return t.lower() in {
        "once",
        "twice",
        "three",
        "four",
        "only",
        "x",
        "for",
        "at",
        "in",
        "after",
        "before",
    }


def _unit_for(number: str, drug: Drug | None) -> str | None:
    if drug is None:
        return None
    units = {
        u
        for n, u in drug.strengths
        if float(n.replace(",", "")) == float(number.replace(",", ""))
    }
    return units.pop() if len(units) == 1 else None


def parse_line(line: str, drugs: list[Drug]) -> Med | None:
    """One medicine line (not a table row). None if it is not a medicine line."""
    s = _BULLET.sub("", line).strip()
    m = _PREFIX.match(s)
    if not m:
        return None
    form = next(f for p, f in _FORMS if re.fullmatch(p, m.group(1)))
    name, rest = _split_name(m.group(2))
    drug = find_drug(name, drugs)
    med = Med(
        line.strip(),
        name,
        form,
        drug.generic if drug else None,
        "",
        None,
        None,
        None,
        "",
        "",
        "",
    )
    if drug is None:
        med.flags.append("drug not in the reference")
    if re.search(r",?\s+then\s+", rest):
        _taper(med, rest)
        return med
    _fill(med, rest, drug)
    return med


def _fill(med: Med, rest: str, drug: Drug | None) -> None:
    s = rest
    # split insulin: '10 U before breakfast, 4 U before dinner'
    m, s = _take(
        rf"^{NUM}\s*(?:U|units|IU)\s+before\s+\w+(?:,\s*{NUM}\s*(?:U|units|IU)\s+before\s+\w+)+",
        s,
    )
    if m:
        med.dose = m.group(0)
        med.freq_code = {2: "BD", 3: "TDS", 4: "QID"}.get(m.group(0).count(",") + 1)
    else:
        m, s = _take(rf"^{_SLOTS}\s*(?:U|units|IU)\b", s)  # '12-0-6 U'
        if m:
            med.dose = m.group(0)
            med.slots = re.match(_SLOTS, m.group(0)).group(0)  # type: ignore[union-attr]
        else:
            m, s = _take(
                rf"^{NUM}\s*{UNIT}?(?:\s*\({NUM}\s*{UNIT}\))?(?:\s+{NUM}\s*{COUNT_UNIT})?(?![\w/-])",
                s,
            )
            if m:
                med.dose = m.group(0)
                hm, s = _take(
                    r"^(?:half|½)\s+tab(?:let)?s?\b", s
                )  # '6.25 mg half tablet'
                if hm:
                    med.dose = f"½ tablet of {med.dose}"
    for rx, code in FREQ_WORDS:
        fm, s2 = _take(rx, s)
        if fm:
            med.freq_code = med.freq_code or code
            med.freq_written = fm.group(0)
            s = s2
            break
    sm, s = _take(rf"(?<![\w/]){_SLOTS}(?![\w/])(?:\s*\(HS\))?", s)
    if sm:
        med.freq_written = med.freq_written or sm.group(0)
        med.slots = med.slots or re.match(_SLOTS, sm.group(0)).group(0)  # type: ignore[union-attr]
    for drx, fixed in _DURATIONS:
        dm, s2 = _take(drx, s)
        if dm:
            med.duration = _duration(dm, fixed)
            s = s2
            break
    rm, s = _take(_ROUTE, s)
    if rm:
        med.route = rm.group(1)
    # brackets left over are extra instructions
    for br in re.findall(r"\((?:[^()]|\([^()]*\))*\)", s):
        med.extras.append(br[1:-1].strip())
        s = s.replace(br, " ")
    s = _clean(s)
    if med.freq_code == "SOS":
        fm2 = re.search(r"\bfor\b.*$", s)
        if fm2:
            med.sos_for = _clean(fm2.group(0))
            s = _clean(s[: fm2.start()])
    med.timing = s
    if med.slots and not med.freq_code:
        n = sum(1 for x in med.slots.split("-") if x not in ("0", ""))
        med.freq_code = {1: "OD", 2: "BD", 3: "TDS", 4: "QID"}.get(n)
    _finish_dose(med, drug)


def _finish_dose(med: Med, drug: Drug | None) -> None:
    d = med.dose.strip()
    if re.fullmatch(NUM, d) and d != "½":
        unit = _unit_for(d, drug)
        if unit:
            med.dose = f"{d} {unit}"
        else:
            med.flags.append("dose has no unit")
    hm = re.fullmatch(rf"({NUM}\s*(?:mg|mcg))\s+(?:½|half)\s*tab(?:let)?s?", med.dose)
    if hm:  # '25 mg ½ tab'
        med.dose = f"½ tablet of {hm.group(1)}"
    if med.slots and "½" in med.slots and "½" not in med.dose:
        m = re.search(rf"{NUM}\s*(?:mg|mcg)\b", med.name)
        strength = med.dose or (m.group(0) if m else "")
        if strength:
            med.dose = f"½ tablet of {strength}"
    if not med.dose:
        med.flags.append("no dose written")


def _taper(med: Med, rest: str) -> None:
    """'40 mg OD x 5 days, then 30 mg OD x 3 days, then stop (after breakfast)'."""
    trail = re.search(r"\(([^()]*)\)\s*$", rest)
    body = rest[: trail.start()] if trail else rest
    if trail:
        med.timing = trail.group(1).strip()
    for part in re.split(r",?\s+then\s+", body):
        if re.fullmatch(r"stop\.?", part.strip(), re.IGNORECASE):
            continue
        step = Med(
            "", med.name, med.form, med.generic, "", None, None, None, "", "", ""
        )
        _fill(step, part, None)
        if step.timing and not med.timing:
            med.timing = step.timing
        med.taper.append((step.dose, step.freq_code or "", step.duration))
    med.dose = ", then ".join(d for d, _, _ in med.taper)
    codes = {c for _, c, _ in med.taper}
    med.freq_code = codes.pop() if len(codes) == 1 else None
    med.duration = ", then ".join(du for _, _, du in med.taper)


# --- table rows -----------------------------------------------------------------


def parse_table(rows: list[str], drugs: list[Drug]) -> list[Med]:
    meds: list[Med] = []
    for row in rows:
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) < 7 or cells[0] == "No":
            continue
        no, medicine, dose, route, freq, dur, instr = cells[:7]
        if not no and medicine.lower().startswith("then") and meds:
            prev = meds[-1]
            if not prev.taper:
                prev.taper.append((prev.dose, prev.freq_code or "", prev.duration))
            step = Med(
                row,
                prev.name,
                prev.form,
                prev.generic,
                dose,
                None,
                None,
                None,
                "",
                "",
                "",
            )
            _fill_freq(step, freq)
            step.duration = _table_duration(dur)
            prev.taper.append((step.dose, step.freq_code or "", step.duration))
            prev.dose = ", then ".join(d for d, _, _ in prev.taper)
            prev.duration = ", then ".join(d for _, _, d in prev.taper)
            prev.line += "\n" + row.strip()
            codes = {c for _, c, _ in prev.taper}
            prev.freq_code = codes.pop() if len(codes) == 1 else None
            continue
        if not no:
            meds[-1].flags.append("table row continues: check") if meds else None
            continue
        m = _PREFIX.match(medicine)
        form = next(f for p, f in _FORMS if re.fullmatch(p, m.group(1))) if m else ""
        name = m.group(2) if m else medicine
        drug = find_drug(name, drugs)
        med = Med(
            row.strip(),
            name,
            form,
            drug.generic if drug else None,
            dose,
            None,
            None,
            route or None,
            "",
            "",
            "",
        )
        if drug is None:
            med.flags.append("drug not in the reference")
        _fill_freq(med, freq)
        med.duration = _table_duration(dur)
        if instr:
            parts = [p.strip() for p in instr.split(";") if p.strip()]
            if med.freq_code == "SOS" and parts and parts[0].lower().startswith("for "):
                med.sos_for = parts.pop(0)
            if parts:
                med.timing = parts.pop(0)
            med.extras += parts
        # half tablet: name 'Cardivas 6.25 mg', dose '½ tab'
        sm = re.search(rf"\s+({NUM}\s*(?:mg|mcg))$", med.name)
        if "½" in med.dose and sm:
            med.dose = f"½ tablet of {sm.group(1)}"
            med.name = med.name[: sm.start()]
        _finish_dose(med, drug)
        meds.append(med)
    return meds


def _fill_freq(med: Med, cell: str) -> None:
    med.freq_written = cell
    for rx, code in FREQ_WORDS:
        if re.search(rx, cell):
            med.freq_code = code
            break
    sm = re.search(_SLOTS, cell)
    if sm:
        med.slots = sm.group(0)
    if med.slots and not med.freq_code:
        n = sum(1 for x in med.slots.split("-") if x not in ("0", ""))
        med.freq_code = {1: "OD", 2: "BD", 3: "TDS", 4: "QID"}.get(n)


def _table_duration(cell: str) -> str:
    c = cell.strip()
    if c in ("", "-"):
        return ""
    for rx, fixed in _DURATIONS:
        m = rx.search(c)
        if m:
            return _duration(m, fixed)
    m = re.fullmatch(r"(\d+)\s*(days?|weeks?|months?)", c, re.IGNORECASE)
    if m:
        return f"{m.group(1)} {m.group(2).lower()}"
    if re.fullmatch(r"till (next )?review", c, re.IGNORECASE):
        return "till next review"
    return c


# --- follow-ups -----------------------------------------------------------------

_MONTHS = [
    "jan",
    "feb",
    "mar",
    "apr",
    "may",
    "jun",
    "jul",
    "aug",
    "sep",
    "oct",
    "nov",
    "dec",
]
_DATE_NUM = re.compile(
    r"(?<![\d/.-])(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})(?![\d/.-])"
)
_DATE_WORD = re.compile(
    r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?[\s-]+("
    + "|".join(_MONTHS)
    + r")[a-z]*\.?[\s,-]+(\d{4}|\d{2})(?!\d)",
    re.IGNORECASE,
)


def dates_in(s: str) -> list[tuple[re.Match[str], str]]:
    out = []
    for m in _DATE_NUM.finditer(s):
        out.append((m, _iso(m.group(1), m.group(2), m.group(3))))
    for m in _DATE_WORD.finditer(s):
        out.append(
            (
                m,
                _iso(
                    m.group(1),
                    str(_MONTHS.index(m.group(2).lower()[:3]) + 1),
                    m.group(3),
                ),
            )
        )
    return [(m, d) for m, d in sorted(out, key=lambda x: x[0].start()) if d]


def _iso(d: str, mth: str, y: str) -> str:
    year = int(y) + 2000 if len(y) == 2 else int(y)
    try:
        return date(year, int(mth), int(d)).isoformat()
    except ValueError:
        return ""


def parse_follow_up(line: str) -> list[FollowUp]:
    s = _BULLET.sub("", line).strip()
    found = dates_in(s)
    out = []
    for m, iso in found:
        before = _clean(re.sub(r"\b(on|in|at)\s*$", "", s[: m.start()].strip()))
        after = _clean(re.sub(r"^\s*\([A-Za-z]{3}\)", "", s[m.end() :]))
        out.append(FollowUp(iso, s, before, after.lstrip(".;:- ")))
    return out


# --- the whole summary ----------------------------------------------------------


def read_h2(text: str, drugs: list[Drug]) -> H2Plan:
    plan = H2Plan()
    table: list[str] = []
    for sec, sub, raw in sections(text):
        s = _BULLET.sub("", raw).strip()
        if sec == "med":
            if s.startswith("+"):
                continue
            if s.startswith("|"):
                table.append(s)
                continue
            if _CONTINUE.search(s):
                plan.continue_previous.append(s)
            elif _STOP_LINE.match(s):
                plan.stops.append(_stop(_STOP_LINE.sub("", s)))
            else:
                med = parse_line(raw, drugs)
                if med is None:
                    plan.unread.append(s)
                else:
                    plan.medicines.append(med)
        elif sec == "stop":
            plan.stops.append(_stop(s))
        elif sec == "warn":
            plan.warning_signs.append(s)
        elif sec == "fu":
            fus = parse_follow_up(raw)
            if fus:
                plan.follow_ups += fus
            else:
                plan.unread.append(s + "  [follow-up without a date]")
        elif sec == "advice":
            if _CONTINUE.search(s):
                plan.continue_previous.append(s)
            getattr(plan, sub or "other_advice").append(s)
    if table:
        plan.medicines = parse_table(table, drugs) + plan.medicines
    hospital = {d.generic for d in drugs if d.hospital_only}
    for med in [m for m in plan.medicines if m.generic in hospital]:
        plan.medicines.remove(med)
        plan.unread.append(
            _BULLET.sub("", med.line).strip()
            + "  [hospital-only drug in the discharge list]"
        )
    return plan


def _last_group(s: str) -> int | None:
    """Index of the '(' that opens the bracket group ending s, nested groups allowed."""
    if not s.endswith(")"):
        return None
    depth = 0
    for i in range(len(s) - 1, -1, -1):
        depth += {")": 1, "(": -1}.get(s[i], 0)
        if depth == 0:
            return i
    return None


def _stop(s: str) -> tuple[str, str]:
    """'Tab. Diltiazem 30 mg (not suitable in weak heart (low EF))' -> ('Diltiazem 30 mg', 'not suitable ...')."""
    s = s.rstrip()
    start = _last_group(s)
    reason = s[start + 1 : -1].strip() if start is not None else ""
    name = s[:start] if start is not None else s
    pm = _PREFIX.match(name.strip())
    return _clean(pm.group(2) if pm else name), reason
