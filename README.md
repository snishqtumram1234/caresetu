# CareSetu — discharge summary to a care plan (H2)

TEAM BHEEM, Zenith 2K26, Healthcare track, problem H2.

CareSetu turns a hospital discharge summary into a plain-language care plan
that a patient and family can follow, in English and Hindi, without adding,
dropping or changing any medical instruction. It also gives a readability
score, a one-page fridge sheet (PDF), a 7-day medicine timetable and a spoken
Hindi version.

CareSetu **assists clinicians; it does not replace them.** Every plan goes
through code safety checks (dropped medicine, changed dose or frequency,
invented instruction, flipped "do not", Hindi not matching English). Anything
the checks cannot confirm is flagged for a nurse or doctor to review before the
sheet is printed.

## Folder layout

```
README.md                    this file
submission/
  H2_predictions.jsonl       one care plan per test summary (scored by evaluate.py)
FULL_CODE/                   all our code
  backend/caresetu/          pipeline (core/), command line (cli.py), API (api.py)
  backend/tests/             pytest tests
  frontend/                  website (Next.js): upload & review, patient sheet, scores
  supabase/migrations/       database schema (Postgres, row level security)
  docs/                      scores, deploy notes, demo notes
  synthetic/, testdata/      our own synthetic test summaries (used by tests)
  extras/                    not needed for the H2 task (see "Extras")
```

## Setup

Needs Python 3.11+ and Node.js 24. Commands are run from this top folder.

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e "FULL_CODE[dev]"     # Mac/Linux: .venv/bin/python
cd FULL_CODE/frontend && npm install
```

Copy `FULL_CODE/.env.example` to `FULL_CODE/.env` and fill in only what you
need. The care plan and the submission need **no keys**: without an AI model
CareSetu runs on its rules only. Keys are never committed.

## Where to put the data

The hackathon pack is not in this repository (`data/` is in `.gitignore`).
Unzip `H2_Discharge_Summary_to_Care_Plan.zip` and put its folder, unchanged, at:

```
data/H2/                     evaluate.py, baseline/, data/summaries/, data/dev_fact_key.jsonl, ...
```

`evaluate.py` and the baseline need pandas and numpy.

## Models (optional)

- **None are needed for the submission.**
- Medicine finder (GLiNER, for letter-style summaries): off unless
  `GLINER_MODEL` points at a trained model. Install CPU torch from
  <https://download.pytorch.org/whl/cpu>, then `pip install -e "FULL_CODE[gliner]"`.
  Training scripts: `FULL_CODE/extras/training/gliner/`.
- Scanned PDFs: Tesseract 5 (English) for OCR.
- Offline Hindi audio: Piper voices in `FULL_CODE/.cache/voices`.

## Run

```bash
cd FULL_CODE
pytest                       # tests (those that need data/ are skipped without it)
ruff check . && mypy backend/
python -m caresetu.cli run --input <folder of summaries> --out <folder> --no-llm
python -m uvicorn caresetu.api:app --port 8000          # API
cd frontend && npm run dev                              # website on :3000
```

Make the submission and score it (from the top folder; rules only, no AI or
key needed, about 1 minute for all 300):

```bash
python -m caresetu.cli h2 --split test               # -> submission/H2_predictions.jsonl
python -m caresetu.cli h2 --split dev --out dev.jsonl
cd data/H2
python evaluate.py --submission ../../dev.jsonl --truth data/dev_fact_key.jsonl
```

`evaluate.py` needs pandas and numpy. **Dev score: 1.0000** with 0 hard
penalties (`FULL_CODE/docs/scores.md`). Each line also has `needs_review`: what
the code could not read or explain, for a person to check (empty on all 2,000
official summaries).

## Extras

Built before the official data was released, kept, and not needed for H2:
the GLiNER medicine finder and its safety net, OCR for scanned PDFs, JSON EHR
input, the AI model chain (Groq, Gemini, Ollama), QR share links, and the
synthetic test set scorer. All are off by default or unused by the submission.
`FULL_CODE/extras/` holds the GLiNER training scripts and the Render deploy
file (`render.yaml`).

## Data and safety notes

All data is synthetic (provided by the organisers, plus our own synthetic test
summaries). No real patient data is used. The drug reference and glossary are
simplified for the hackathon and are not a clinical reference.
