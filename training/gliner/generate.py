"""Chunk 36: training examples for GLiNER, with exact labels.

Every example is a small piece of a discharge summary built from parts, so the
generator knows where each medicine, dose, timing and so on sits. Formats,
spellings and casing are mixed on purpose; half the medicine names are made up,
so the model learns to find a medicine from the words around it, not from a
list. Things that look like medicines or doses but are not (doctors, IDs, lab
values, departments, devices, diet amounts) are left unlabelled: that teaches
the model to skip them.

Nothing here is clinical advice: doses and drugs are random and need not make
sense together. Only the labels must be right.

Run with the GLiNER trial environment's python:
    python training/gliner/generate.py OUT.jsonl [COUNT] [SEED]
"""

import json
import random
import re
import sys

TAKE = "medicine to take"
IF_NEEDED = "medicine only if needed"
STOPPED = "stopped medicine"
HELD = "held medicine"
HOSPITAL = "medicine given only in hospital"
AVOID = "medicine to avoid"
DOSE = "dose"
FREQUENCY = "frequency"
TIMING = "timing"
DURATION = "duration"
CONDITION = "condition"
MEDICINE_LABELS = [TAKE, IF_NEEDED, STOPPED, HELD, HOSPITAL, AVOID]
LABELS = [*MEDICINE_LABELS, DOSE, FREQUENCY, TIMING, DURATION, CONDITION]
# Answer-key actions (test set 2) as labels.
ACTION = {
    "START": TAKE,
    "CONTINUE": TAKE,
    "PRN_SOS": IF_NEEDED,
    "STOP": STOPPED,
    "HOLD": HELD,
}
FORM_WORD = re.compile(
    r"^(?:inj|tab|cap|syp|syr|susp|inh|neb|oint|sol|t|c)\.?\s+", re.IGNORECASE
)

# GLiNER's own word splitter: labels must cover whole words of it.
WORDS = re.compile(r"\w+(?:[-_]\w+)*|\S")

BRANDS = [
    "Dytor",
    "Lasix",
    "Glycomet",
    "Glycomet-GP",
    "Ecosprin",
    "Ecosprin-AV",
    "Cilacar",
    "Basalog",
    "NovoRapid",
    "Tiova",
    "Sodamint",
    "Ketosteril",
    "Uprise-D3",
    "Cremaffin",
    "Telma",
    "Telma-H",
    "Telma-AM",
    "Amlodac",
    "Amlong",
    "Stamlo",
    "Cardace",
    "Losar",
    "Repace",
    "Olmezest",
    "Nebicard",
    "Concor",
    "Met-XL",
    "Revelol",
    "Aten",
    "Arkamin",
    "Lanoxin",
    "Aldactone",
    "Eplerenone",
    "Entresto",
    "Vymada",
    "Ivabrad",
    "Ranolaz",
    "Isolazine",
    "Nikoran",
    "Sorbitrate",
    "Monotrate",
    "Clopilet",
    "Deplatt",
    "Plavix",
    "Brilinta",
    "Ticagrel",
    "Prasita",
    "Xarelto",
    "Eliquis",
    "Pradaxa",
    "Acitrom",
    "Warf",
    "Rosuvas",
    "Rozat",
    "Crestor",
    "Atorva",
    "Storvas",
    "Lipicure",
    "Tonact",
    "Zetia",
    "Fenolip",
    "Janumet",
    "Jalra",
    "Galvus",
    "Galvus-Met",
    "Trajenta",
    "Tenepride",
    "Zita",
    "Zita-Met",
    "Istavel",
    "Forxiga",
    "Jardiance",
    "Gluconorm",
    "Amaryl",
    "Glimisave",
    "Gemer",
    "Diamicron",
    "Glizid",
    "Pioz",
    "Volibo",
    "Voglibose",
    "Huminsulin",
    "Mixtard",
    "Lantus",
    "Tresiba",
    "Ryzodeg",
    "Humalog",
    "Apidra",
    "Insugen",
    "Wosulin",
    "Pan",
    "Pan-D",
    "Pantocid",
    "Razo",
    "Rablet",
    "Omez",
    "Nexpro",
    "Sompraz",
    "Zinetac",
    "Aciloc",
    "Gelusil",
    "Digene",
    "Mucaine",
    "Sucral",
    "Emeset",
    "Ondem",
    "Vomikind",
    "Domstal",
    "Perinorm",
    "Ganaton",
    "Itopride",
    "Dulcolax",
    "Duphalac",
    "Looz",
    "Softovac",
    "Isabgol",
    "Lactihep",
    "Rifagut",
    "Udiliv",
    "Liv-52",
    "Hepamerz",
    "Taxim-O",
    "Zifi",
    "Augmentin",
    "Moxikind-CV",
    "Clavam",
    "Azee",
    "Azithral",
    "Azax",
    "Levoflox",
    "Levomac",
    "Ciplox",
    "Cifran",
    "Norflox",
    "Oflox",
    "Doxy-1",
    "Linospan",
    "Metrogyl",
    "Flagyl",
    "Fasigyn",
    "Monocef",
    "Cefakind",
    "Zocef",
    "Ceftum",
    "Mikacin",
    "Vanlid",
    "Fluconazole",
    "Forcan",
    "Itraconazole",
    "Candid",
    "Valtrex",
    "Acivir",
    "Oseltamivir",
    "Fabiflu",
    "Albendazole",
    "Zentel",
    "Combiflam",
    "Brufen",
    "Voveran",
    "Dolo",
    "Calpol",
    "Crocin",
    "Pacimol",
    "Zerodol",
    "Ultracet",
    "Tramazac",
    "Ketorol",
    "Hifenac",
    "Nucoxia",
    "Etoshine",
    "Pregabalin",
    "Pregalin",
    "Gabapin",
    "Lyrica",
    "Nervz",
    "Nurokind",
    "Neurobion",
    "Becosules",
    "Shelcal",
    "Calcimax",
    "CCM",
    "Calcirol",
    "D-Rise",
    "Arachitol",
    "Uprise",
    "Ostocalcium",
    "Gemcal",
    "Livogen",
    "Orofer",
    "Autrin",
    "Ferium",
    "Dexorange",
    "Folvite",
    "Feronia",
    "Thyronorm",
    "Eltroxin",
    "Thyrox",
    "Neomercazole",
    "Wysolone",
    "Omnacortil",
    "Medrol",
    "Dexona",
    "Deriphyllin",
    "Doxofylline",
    "Montair",
    "Montek",
    "Montair-LC",
    "Levocet",
    "Allegra",
    "Avil",
    "Atarax",
    "Cetzine",
    "Seroflo",
    "Foracort",
    "Budecort",
    "Duolin",
    "Asthalin",
    "Levolin",
    "Ipravent",
    "Tiotropium",
    "Spiriva",
    "Ventorlin",
    "Tusq",
    "Ascoril",
    "Benadryl",
    "Grilinctus",
    "Alex",
    "Zyrtec",
    "Febuxostat",
    "Zyloric",
    "Uricoliv",
    "Colchicine",
    "Hcqs",
    "Saaz",
    "Folitrax",
    "Methotrexate",
    "Shelcal-HD",
    "Restyl",
    "Alprax",
    "Clonotril",
    "Rivotril",
    "Lonazep",
    "Nexito",
    "Stalopam",
    "Sertima",
    "Flunil",
    "Oleanz",
    "Sizodon",
    "Valparin",
    "Eptoin",
    "Levipil",
    "Levera",
    "Gardenal",
    "Tegretol",
    "Oxetol",
    "Lamitor",
    "Encorate",
    "Syndopa",
    "Pacitane",
    "Donep",
    "Admenta",
    "Urimax",
    "Urimax-D",
    "Veltam",
    "Silodal",
    "Alfoo",
    "Flavospas",
    "Cystone",
    "Alkasol",
    "Potklor",
    "K-Bind",
    "Sevelamer",
    "Renvela",
    "Cinacal",
    "Mircera",
    "Eprex",
    "Dosetil",
    "Nepro",
    "Folinext",
    "Duvadilan",
    "Isoxsuprine",
    "Susten",
    "Duphaston",
    "Progynova",
    "Primolut",
    "Cabgolin",
    "Dostinex",
    "Ovral",
    "Meprate",
    "Fefol",
    "Fesovit",
    "Calcium-Sandoz",
    "Iberet",
    "Vitcofol",
    "Pyrigesic",
    "Calpol-Drops",
    "Ondem-MD",
    "Zinconia",
    "Ors",
    "Electral",
    "Vitamin-A",
    "Colicaid",
    "Simyl",
    "Neopeptine",
    "Infacol",
    "Lactogen",
]

GENERICS = [
    g.strip()
    for g in [
        "torsemide",
        " furosemide",
        " metformin",
        " aspirin",
        "\r\ncilnidipine",
        " amlodipine",
        " telmisartan",
        " losartan",
        " ramipril",
        " metoprolol",
        " bisoprolol",
        "\r\ncarvedilol",
        " spironolactone",
        " digoxin",
        " clopidogrel",
        " ticagrelor",
        " apixaban",
        "\r\nrivaroxaban",
        " warfarin",
        " atorvastatin",
        " rosuvastatin",
        " glimepiride",
        " gliclazide",
        "\r\nsitagliptin",
        " vildagliptin",
        " linagliptin",
        " dapagliflozin",
        " empagliflozin",
        "\r\npioglitazone",
        " insulin glargine",
        " insulin aspart",
        " pantoprazole",
        " rabeprazole",
        "\r\nomeprazole",
        " ondansetron",
        " domperidone",
        " lactulose",
        " cefixime",
        " cefuroxime",
        "\r\namoxicillin",
        " azithromycin",
        " levofloxacin",
        " ciprofloxacin",
        " doxycycline",
        " linezolid",
        "\r\nmetronidazole",
        " fluconazole",
        " paracetamol",
        " ibuprofen",
        " diclofenac",
        " tramadol",
        "\r\npregabalin",
        " gabapentin",
        " methylcobalamin",
        " calcium carbonate",
        " cholecalciferol",
        "\r\nferrous sulphate",
        " folic acid",
        " levothyroxine",
        " prednisolone",
        " methylprednisolone",
        "\r\nmontelukast",
        " levocetirizine",
        " budesonide",
        " formoterol",
        " salbutamol",
        "\r\nlevosalbutamol",
        " ipratropium",
        " tiotropium",
        " febuxostat",
        " allopurinol",
        "\r\nhydroxychloroquine",
        " tamsulosin",
        " sodium bicarbonate",
        " potassium chloride",
        "\r\nsevelamer",
        " progesterone",
        " dydrogesterone",
        " isoxsuprine",
    ]
]

SYLLABLES = [
    "ka",
    "ro",
    "mi",
    "lo",
    "zen",
    "tra",
    "vi",
    "do",
    "ne",
    "fa",
    "pri",
    "xo",
    "lu",
    "ce",
    "sta",
    "mo",
    "da",
    "ri",
    "ven",
    "bi",
    "tel",
    "cor",
]
SUFFIXES = [
    "",
    "",
    "",
    "-D",
    "-M",
    "-XL",
    "-SR",
    "-CV",
    "-AM",
    " Forte",
    " Plus",
    "-OD",
]

FORMS = {
    "tab": ["Tab.", "TAB", "Tab", "T.", "Tablet"],
    "cap": ["Cap.", "CAP", "Cap", "Capsule"],
    "syp": ["Syp.", "SYP", "Syrup", "Susp."],
    "inj": ["Inj.", "INJ", "Inj"],
    "inh": ["Inh.", "INH", "Inhaler", "MDI", "Rotacap", "Neb.", "Respules"],
    "oint": ["Oint.", "OINT", "Ointment", "Cream", "Gel"],
    "sol": ["Sol.", "SOL", "Solution", "Lotion"],
    "drop": ["Drops", "Eye drops", "Nasal drops"],
    "sachet": ["Sachet", "Powder"],
    "none": [""],
}
STRENGTHS = ["5", "10", "20", "25", "40", "50", "75", "100", "150", "200", "250",
             "500", "1000", "2.5 mg", "5 mg", "10 mg", "40 mg", "500 mg", "1 g",
             "60K", "0.5 mg", "625", "650", "18 mcg", "100 IU/ml", ""]  # fmt: skip

DOSES = {
    "tab": ["1 tab", "one tablet", "1 TAB", "½ tab", "half tablet", "1/2 tab",
            "2 tabs", "two tablets", "1 tablet", "1 goli", "3 tablets"],
    "cap": ["1 cap", "one capsule", "1 CAP", "2 caps", "1 capsule"],
    "syp": ["5 ml", "10 ml", "15 ml", "2 tsp", "1 tsp", "10ml", "7.5 ml"],
    "inj": ["12 units", "8 U", "10 units", "1 vial", "20 IU", "6 units", "1 amp"],
    "inh": ["2 puffs", "1 puff", "ONE capsule", "1 respule", "2 PUFFS"],
    "drop": ["1 drop", "2 drops", "1 drop each eye"],
    "sachet": ["1 sachet", "one sachet", "1 scoop"],
    "oint": ["apply a thin layer", "apply on the wound", "local application"],
    "sol": ["10 ml in warm water", "apply locally", "add to sitz bath"],
    "none": ["1 tab", "one tablet", "10 ml", "1 cap"],
}  # fmt: skip
FREQUENCIES = ["OD", "BD", "TDS", "QID", "HS", "once daily", "twice a day",
               "three times a day", "thrice daily", "1-0-1", "1-1-1", "0-0-1",
               "1-0-0", "every 8 hours", "q8h", "6 hourly", "once a week",
               "every Sunday", "on alternate days", "daily", "every day",
               "once in the morning", "twice daily", "4 times a day", "1-1-0",
               "weekly once", "Mon / Wed / Fri", "din mein do baar", "roz"]  # fmt: skip
TIMINGS = ["after food", "before food", "AC", "PC", "after breakfast",
           "before breakfast", "after lunch", "after dinner", "empty stomach",
           "at bedtime", "at night", "in the morning", "at 8 AM", "at 10 PM",
           "30 min before breakfast", "with meals", "with milk",
           "after meals", "before sleep", "khane ke baad", "subah", "raat ko",
           "morning", "night", "with each main meal"]  # fmt: skip
DURATIONS = ["x 5 days", "for 7 days", "for 2 weeks", "for 1 month", "x 10D",
             "till next review", "until follow-up", "long term", "lifelong",
             "for 3 months", "5D", "for 8 weeks", "for 8 Sundays", "x 3 days",
             "for 6 months", "until the Nephrology visit", "30 din",
             "till further advice", "for 14 days"]  # fmt: skip
CONDITIONS = ["SOS", "if fever > 100 F", "if pain", "when needed", "if needed",
              "only if no motion for 2 days", "if BP above 160/100",
              "if sugar below 70 mg/dl", "if vomiting", "for breathlessness",
              "if headache", "bukhar ho to", "as required", "PRN"]  # fmt: skip

REASONS = ["(for constipation)", "(for acidity)", "for BP", "(for sugar)",
           "FOR BABY", "(vitamin D)", "for the heart", "(antibiotic)",
           "for the wound", "(for cough)"]  # fmt: skip
LABS = ["NT-proBNP 2400 pg/ml", "eGFR 18", "TSH 6.2", "Troponin I negative",
        "Urine R/M: pus cells 4-6", "INR 2.4", "10 mg", "SpO2 94% on room air",
        "CRP 48 mg/L", "Sr. Na 132"]  # fmt: skip
DOCTORS = ["Dr. Prakash Hegde", "Dr. A. K. Saxena", "Dr. Meera Iyer", "Dr. S. Rao",
           "Dr. Annapurna Desai", "Dr. R. N. Gupta", "Dr. Fatima Khan"]  # fmt: skip
PATIENTS = ["Smt. Kamla Devi", "Mr. Suresh Tiwari", "Baby of Rekha", "Mrs. Lata Joshi",
            "Shri Ramesh Patil", "Ms. Anjali Verma"]  # fmt: skip
DISTRACTORS = [
    "UHID: REG{n}", "IP No. 26-{n}", "Bed M-{s}", "Ward 4B, Bed {s}",
    "RBS {n3} mg/dl", "HbA1c 8.{s} %", "Creatinine 2.{s} mg/dl",
    "Potassium 5.{s} mmol/L", "Hb 9.{s} g/dl", "BP 130/{s}0 mmHg",
    "Review in Cardiology OPD after 1 month", "Nephrology OPD on Tuesday, Room 112",
    "Diet: salt less than 3 g a day", "Fluids not more than 1.5 litre a day",
    "Walk 30 minutes daily", "Check sugar with glucometer before meals",
    "Use the Rotahaler as shown", "Bring KFT and CBC reports",
    "Ward phone (24 hrs): 0831-24XXXXX", "EF 35% on echo", "Weight 61.5 kg",
    "Discharged in stable condition", "Diagnosis: Type 2 DM with CKD stage 4",
    "Follow up with {doc} on 22-12-2026", "Signed: {doc}", "Patient: {pat}",
    *LABS,
]  # fmt: skip


def _name(rng: random.Random) -> tuple[str, str]:
    """A medicine name (with its strength) and its form kind."""
    kind = rng.choice(
        ["tab"] * 6
        + ["cap"] * 2
        + ["syp", "inj", "inh", "inh", "drop", "sachet", "oint", "sol", "none"]
    )
    if rng.random() < 0.5:
        brand = rng.choice(BRANDS)
    else:
        brand = "".join(rng.choice(SYLLABLES) for _ in range(rng.randint(2, 3))).title()
        brand += rng.choice(SUFFIXES)
    strength = rng.choice(STRENGTHS)
    name = f"{brand} {strength}".strip()
    if rng.random() < 0.3:
        name += f" ({rng.choice(GENERICS).strip()})"
    form = rng.choice(FORMS[kind])
    return (f"{form} {name}".strip() if form and rng.random() < 0.75 else name), kind


Part = tuple[str, str | None]


def _med_parts(rng: random.Random, label: str, style: str) -> list[Part]:
    """One medicine written in one style, as labelled parts."""
    name, kind = _name(rng)
    dose = (rng.choice(DOSES[kind]), DOSE) if rng.random() < 0.85 else None
    freq = (rng.choice(FREQUENCIES), FREQUENCY) if rng.random() < 0.8 else None
    when = (rng.choice(TIMINGS), TIMING) if rng.random() < 0.6 else None
    days = (rng.choice(DURATIONS), DURATION) if rng.random() < 0.5 else None
    cond = (rng.choice(CONDITIONS), CONDITION) if label == IF_NEEDED else None
    why = (rng.choice(REASONS), None) if label == TAKE and rng.random() < 0.3 else None
    if label in (STOPPED, HELD, HOSPITAL, AVOID):
        return _status_parts(rng, name, label, kind)
    bits = [b for b in (dose, freq, when, days, cond, why) if b]
    if style == "json":
        keys = {DOSE: "dose", FREQUENCY: "frequency", TIMING: "timing",
                DURATION: "duration", CONDITION: "notes", None: "notes"}  # fmt: skip
        parts: list[Part] = [('{"name": "', None), (name, label), ('"', None)]
        for text, lab in bits:
            parts += [(f', "{keys[lab]}": "', None), (text, lab), ('"', None)]
        return [*parts, ("},", None)]
    if style == "pipe":
        parts = [(f"{rng.randint(1, 9)} | ", None), (name, label)]
        for b in bits:
            parts += [(" | ", None), b]
        return parts
    if style == "box":
        parts = [("│ ", None), (name, label)]
        for b in bits:
            parts += [(" │ ", None), b]
        return [*parts, (" │", None)]
    if style == "list":
        mark = rng.choice(["a) ", "- ", "• ", "1. ", "(ii) ", "* ", ""])
        parts = [
            (mark, None),
            (name, label),
            (rng.choice([" — ", " - ", ": ", " "]), None),
        ]
        for i, b in enumerate(bits):
            parts += [
                b,
                (rng.choice([" ", ", ", " "]) if i < len(bits) - 1 else ".", None),
            ]
        return parts
    if style == "compact":
        parts = [(name, label)]
        for b in bits:
            parts += [(" ", None), b]
        return parts
    # A sentence.
    lead = rng.choice(
        [
            "Take ",
            "She should take ",
            "Continue ",
            "Give ",
            "Start ",
            "He will take ",
            "",
        ]
    )
    if label == IF_NEEDED:
        lead = rng.choice(["Take ", "Give ", "Use ", ""])
    parts = [(lead, None), (name, label), (" ", None)]
    for i, b in enumerate(bits):
        parts += [b, (" " if i < len(bits) - 1 else ".", None)]
    return parts


def _status_parts(rng: random.Random, name: str, label: str, kind: str) -> list[Part]:
    """A medicine whose words say it is stopped, held, hospital-only or to avoid."""
    n: Part = (name, label)
    if label == STOPPED:
        forms = [
            [("STOP ", None), n, (".", None)],
            [
                n,
                (" — STOPPED", None),
                (rng.choice(["", " due to leg swelling", " (replaced)"]), None),
            ],
            [("Discontinue ", None), n, (".", None)],
            [n, (" discontinued", None)],
            [
                ("│ ", None),
                n,
                (" │ STOPPED │ ", None),
                (rng.choice(["cough", "low BP", "-"]), None),
                (" │", None),
            ],
            [("Please stop ", None), n, (" from today.", None)],
            [n, (": band karein", None)],
            [
                ("Do not take ", None),
                n,
                (" anymore", None),
                (rng.choice([".", ""]), None),
            ],
            [n, (" | - | - | - | - | STOPPED", None)],
            [n, (" (given IV in the ward) - stopped at discharge.", None)],
        ]
    elif label == HELD:
        forms = [
            [("HOLD ", None), n, (" until review.", None)],
            [n, (" ON HOLD", None)],
            [("Do not restart ", None), n, (" until we see her.", None)],
            [("│ ", None), n, (" │ ON HOLD │ creatinine high │", None)],
            [n, (" — withheld till potassium is normal", None)],
            [("Withhold ", None), n, (" for now.", None)],
        ]
    elif label == HOSPITAL:
        dose = rng.choice(DOSES[kind])
        forms = [
            [
                ("In the ward she received ", None),
                n,
                (f" {dose} IV twice a day.", None),
            ],
            [("He was given ", None), n, (" in hospital.", None)],
            [("Treated with ", None), n, (" infusion and IV fluids.", None)],
            [n, (" IV stat given in casualty.", None)],
            [("Received ", None), n, (" during the stay.", None)],
        ]
    else:
        other = (_name(rng)[0], AVOID)
        forms = [
            [("Do not take ", None), n, (".", None)],
            [("Avoid ", None), n, (".", None)],
            [("No painkillers like ", None), n, (" or ", None), other, (".", None)],
            [("ALLERGY: ", None), n, (" (rash). Do not give.", None)],
            [("Allergic to ", None), n, (".", None)],
            [n, (" mat lein.", None)],
        ]
    return rng.choice(forms)


HEADINGS = ["DISCHARGE MEDICATIONS:", "Medicines from today:", "Rx", "TREATMENT ADVISED",
            "Her medicines from today:", "Medicines on discharge", "Dawaiyan:",
            "MEDICATION | DOSE | FREQUENCY | DURATION", "What we changed, and why"]  # fmt: skip


def example(rng: random.Random) -> list[Part]:
    """One piece of a summary: a heading, some medicines, some distractors."""
    style = rng.choice(
        ["pipe", "box", "list", "list", "compact", "sentence", "sentence", "json"]
    )
    upper = rng.random() < 0.25
    lines: list[list[Part]] = []
    if rng.random() < 0.6:
        lines.append([(rng.choice(HEADINGS), None)])
    weights = [10, 3, 2, 2, 2, 2]
    for _ in range(rng.randint(1, 6)):
        label = rng.choices(MEDICINE_LABELS, weights)[0]
        lines.append(_med_parts(rng, label, style))
        if style in ("pipe", "box", "list") and rng.random() < 0.1:
            # A wrapped line: the rest of the instruction goes on the next line.
            last = lines[-1]
            cut = rng.randint(1, max(1, len(last) - 1))
            lines[-1], extra = last[:cut], last[cut:]
            lines.append([("     ", None), *extra])
    for _ in range(rng.randint(0, 3)):
        d = rng.choice(DISTRACTORS).format(
            n=rng.randint(10000, 99999), s=rng.randint(1, 9), n3=rng.randint(90, 400),
            doc=rng.choice(DOCTORS), pat=rng.choice(PATIENTS),
        )  # fmt: skip
        lines.insert(rng.randint(0, len(lines)), [(d, None)])
    parts: list[Part] = []
    for line in lines:
        parts += [*line, ("\n", None)]
    if upper:
        parts = [(t.upper(), lab) for t, lab in parts]
    return parts


def to_gliner(
    parts: list[Part], labels: list[str] = LABELS
) -> dict[str, object] | None:
    """GLiNER's training form: the words, and [first word, last word, label]."""
    text, spans, at = "", [], 0
    for chunk, label in parts:
        if label:
            spans.append((at, at + len(chunk), label))
        text += chunk
        at += len(chunk)
    words = list(WORDS.finditer(text))
    starts = {m.start(): i for i, m in enumerate(words)}
    ends = {m.end(): i for i, m in enumerate(words)}
    ner = []
    for start, end, label in spans:
        if start not in starts or end not in ends:
            return None  # A label that cuts a word in two: skip the example.
        ner.append([starts[start], ends[end], label])
    return {
        "tokenized_text": [m.group() for m in words],
        "ner": ner,
        "ner_labels": labels,
    }


def main() -> None:
    out, count = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 20000
    rng = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 36)
    made = 0
    with open(out, "w", encoding="utf-8") as f:
        while made < count:
            ex = to_gliner(example(rng))
            if ex:
                f.write(json.dumps(ex, ensure_ascii=False) + "\n")
                made += 1
    print(f"{made} examples -> {out}")


if __name__ == "__main__":
    main()
