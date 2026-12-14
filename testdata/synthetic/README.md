# CareSetu synthetic discharge summaries (test set)

200 **fictional** discharge summaries for testing the CareSetu pipeline before the
real hackathon data is released. Every patient, hospital, doctor and number is
made up. This is software-test data, not medical guidance.

Each summary has an **answer key** that lists exactly what a faithful extractor
must find, so you can score your model automatically.

## What's inside

```
caresetu_synthetic/
├── summaries/          200 files: .txt, .md, .json, .pdf
├── answer_keys/        one gold JSON per summary (CS-0001.json …)
├── reference/
│   ├── abbreviations.csv   abbreviation glossary (OD, BD, 1-0-1, SOS, AC/PC …)
│   └── drug_table.csv      brand → generic, strength, dose form, route
├── manifest.csv        one row per summary: domain, format, layout, edge-case flags
├── generate.py + catalog.py   the generator (make more any time)
└── check_extraction.py        scorer: your model's output vs the answer keys
```

## How varied it is

- **5 domains, 40 each:** diabetes, cardiac, respiratory, post-op, maternity.
- **Formats and layouts:**

| Format | Layout | Count | What it looks like |
|---|---|---|---|
| .txt | caps_classic | 16 | ALL-CAPS headings with ===== underlines, numbered meds |
| .txt | plain | 16 | Normal headings with colons, numbered meds |
| .txt | narrative | 16 | Medicines written as sentences inside a paragraph |
| .txt | loose | 15 | Almost no headings ("Rx:", "Adv:", "Baby:"), one-line patient header |
| .txt | keyvalue | 15 | `[Section]` blocks, "Rx 1: …", "Diet: …" |
| .txt | ascii_table | 15 | Medicines in a +---+ pipe table |
| .md | markdown | 31 | Markdown headings and a markdown medicine table |
| .json | json | 31 | EMR export: 3 different key schemas, meds as objects OR strings |
| .pdf | pdf_table | 30 | Digital PDF with a real table (2 column-header styles) |
| .pdf | scanned | 15 | Image-only PDF: tilted, noisy, blurred (needs OCR) |

- **Every summary differs:** unique patient names, 16 hospitals, 7 heading
  wordings per section, 6 date formats, random section order inside blocks.
- **5 ways to write frequency:** `OD/BD/TDS`, `BID/TID/PRN`, `q.d./b.i.d.`,
  `once daily`, and `1-0-1` (only this one states morning/night).
- Doses written as `1 tab` / `1 tablet` / `½ tab`, `8 U`, `2 puffs`, `10 ml`, etc.

## Edge cases planted (from the spec's Phase 0 list)

| Edge case | Summaries |
|---|---|
| Tapering steroid dose (by tablets or by mg) | 49 |
| STOP an old medicine | 57 |
| HOLD a medicine until review | 24 |
| SOS / PRN with a condition ("max 3 tablets in 24 hours") | 160 |
| Newborn medicine (mother + baby in one summary) | 40 |
| Insulin (units) | 56 |
| Split insulin dose (different morning and night units) | 12 |
| Dose quantity NOT stated (must stay null, e.g. "30 mg OD" with tablet count unknown) | 72 |
| Time slots stated via 1-0-1 notation | 40 |
| In-hospital IV drugs in the hospital course (must NOT appear in the take-home plan) | 200 |

## Answer key fields (per medicine)

`drug_name_source`, `ingredients`, `dose_form`, `route`, `dose_quantity`
(null if not written), `slot_doses`, `frequency_code`, `frequency_expanded`,
`time_slots_stated` (null unless the text says morning/night), `timing`
(AC / PC / EMPTY_STOMACH / null), `duration` ({value, unit} | "CONTINUE" | null),
`med_action` (START / STOP / HOLD / PRN_SOS), `taper_phases`, `conditional_note`,
`hold_condition`, `patient_subject` (PATIENT / NEWBORN), `source_line` (the exact
text it came from).

Plus per summary: `must_not_appear_as_take_home` (the in-hospital drugs),
`warning_signs`, `diet_activity`, `follow_ups` (relative "after 7 days" stays
relative; `calendar_date` only when a date is written).

`med_action` START is used for every take-home medicine; the scorer treats START
and CONTINUE as the same, because these summaries don't say which drugs are old.

## Scoring your model

Write one JSON per summary into a folder (`my_outputs/CS-0001.json` …) with a
`medicines` list using the field names above, then:

```bash
python check_extraction.py --gold answer_keys --pred my_outputs --verbose
```

It reports medicine recall, **hard penalties** (dropped medicine, changed dose,
invented medicine, in-hospital drug leaked into the plan), and frequency,
duration, action and patient/baby errors. Feeding the answer keys themselves
scores 100%. That is how the scorer was tested.

## Making more

```bash
python generate.py --n 1000 --out more_synthetic --seed 7
```

Change `--seed` to get a completely different set.

## Important

The real hackathon files (and `evaluate.py`) may use a different format and
different field names. Use this set to build and test the pipeline early, then
re-check everything in Chunk 0 when the real data arrives. Keep it in
`testdata/synthetic/` in the repo, not in `data/`, which is reserved for the
real hackathon files.

## In this repo (CareSetu, Chunk 25)

Only the data is kept: `summaries/`, `answer_keys/`, `reference/`,
`manifest.csv`. The set's own scripts (`generate.py`, `catalog.py`,
`check_extraction.py`) are not copied and not run; our scorer
`python -m caresetu.cli score-cs` uses the same rules. `split.json` halves
each layout into dev (tune on it) and holdout (scored, never read).
