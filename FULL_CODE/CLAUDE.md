# CLAUDE.md — CareSetu

Hackathon: Zenith 2K26, Healthcare track, problem HC-02. Team: TEAM BHEEM.

- Full spec: `docs/spec.pdf`
- Build plan + progress: `ROADMAP.md` — always check which chunk is next before starting.
- Hackathon pack (evaluate.py, summaries, glossary, drug table, gold examples):
  `data/H2/` in the project top folder, next to `FULL_CODE/` (gitignored, never
  edited). Facts about it: `docs/phase0.md` (top section). Paths in this file are
  relative to `FULL_CODE/`.

---

## Part 1 — How to behave (Karpathy guidelines, adapted to this project)

These bias toward caution over speed. This is a medical-faithfulness project, so
caution wins. For truly trivial tasks (a typo, a rename), use judgment.

### 1. Think before coding
**Don't assume. Don't hide confusion. Surface tradeoffs.**

- State your assumptions explicitly before writing code. If uncertain, ask.
- If a request has more than one reading, list them — don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.
- **Never guess about `evaluate.py` or the data format.** If a string rule
  ("once daily" vs "OD"), field name or file format isn't confirmed in
  `docs/phase0.md`, open the real file and check, or ask.
- **Never guess clinical meaning.** If an abbreviation, dose or instruction is
  ambiguous, the answer is `null` / "Not specified" / FLAG — never a plausible guess.

### 2. Simplicity first
**Minimum code that solves the problem. Nothing speculative.**

- No features beyond the current chunk.
- No abstractions for single-use code. No base classes, plugin systems,
  strategy patterns or config layers "for later".
- No flexibility or configurability nobody asked for (e.g. no "support any
  language" — we need English + Hindi only).
- No error handling for impossible scenarios.
- If you wrote 200 lines and it could be 50, rewrite it.
- Ask: "Would a senior engineer say this is overcomplicated?" If yes, simplify.
- **Exception — clinical safety is never "speculative".** Checks for dropped
  medicines, changed doses, invented instructions, flipped negation and EN↔HI
  mismatch are core requirements, not extras. Keep them, keep them simple.

### 3. Surgical changes
**Touch only what you must. Clean up only your own mess.**

- Don't "improve" adjacent code, comments or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- Noticed unrelated dead code or a bug? Mention it — don't change it.
- Remove imports/variables/functions that YOUR change made unused. Don't remove
  pre-existing dead code unless asked.
- Never edit `data/` (hackathon files are read-only), the Hindi phrase bank, or
  existing migrations unless the task is explicitly about them.
- The test: every changed line traces directly to the current chunk.

### 4. Goal-driven execution
**Define success criteria. Loop until verified.**

Turn every task into a check you can run:
- "Add the schema" → "Tests for valid/invalid care plans, then make them pass"
- "Fix the bug" → "A test that reproduces it, then make it pass"
- "Build the safety checker" → "6 mutation tests that fail first, then pass"
- "Refactor X" → "Tests pass before and after"

For every chunk, state a short plan first:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
```

Verification commands (run them; don't claim done without them):
- Backend: `pytest` · `ruff check .` · `mypy backend/`
- Frontend: `npm run lint` · `npm run typecheck` · `npm test`
- Pipeline quality: run `data/evaluate.py` and compare to `docs/scores.md`

If a check fails, fix it and re-run. Report what you ran and the result.

---

## Part 2 — Workflow (every chunk)

1. Plan mode: read relevant files, list files to change, tests to write, risks,
   steps. **Wait for approval.**
2. One chunk only. Don't start the next one.
3. Write tests with the code (chunk 8: tests FIRST, show them failing).
4. Run all verification commands. Fix failures.
5. Human reviews `git diff`.
6. Branch `chunk-NN-name`, one small descriptive commit per working slice, PR.
   Tick the chunk in ROADMAP.md.
7. New session for the next chunk. If you learned something future sessions
   need (e.g. an evaluate.py string rule), add it to "Learned facts" below.

---

## Part 3 — The project

### What we are building
Turn a hospital discharge summary into a plain-language care plan (English +
Hindi) a low-literacy patient can follow — WITHOUT adding, dropping or changing
any medical instruction. `evaluate.py` scores faithfulness above fluency: a
dropped medicine, altered dose or invented instruction is a hard penalty, and
the same check runs on the Hindi version.

Required: care plan (medicines: what / how much / when / how long; warning signs;
diet & activity; follow-ups), English + Hindi with equal faithfulness, a
readability score (~Class 8), a 1-page A4 fridge sheet PDF.
Stretch: audio, 7-day tick-box timetable, QR share link.

### The 3 core features
1. **Read & structure** — into a strict Pydantic schema. Hybrid (team decision
   2026-12-13): code copies table rows, warning signs and follow-ups; the LLM
   reads only the rest (STOP/HOLD in text, tapers, mother/baby, diet/activity)
   and can never change a table dose or frequency. No usable LLM reply → keep the
   code's plan and mark it for review. Unstated fields stay `null`. Never guess
   timings, doses or durations.
2. **Write in English + Hindi** — medicine/dose/frequency/date lines come from
   Python templates + a Hindi phrase bank (no LLM). The LLM only simplifies
   free-text advice (diet, activity, warning signs).
3. **Safety check** — code checks for missing items, changed dose/frequency,
   invented instructions, flipped negation, Hindi ≠ English. A failing line is
   re-sent to the LLM alone (max 2 retries), then flagged for a human.

### Stack
- Backend: Python 3.11+, FastAPI, Pydantic v2. Pipeline logic in `backend/core/`
  with no web imports, so the CLI and API share it.
- CLI: `python -m caresetu.cli` runs 1–2,000 summaries into `evaluate.py`.
- Frontend: Next.js + TypeScript. 3 pages: Upload & Review, Patient Sheet, Score/Demo.
- Database: Supabase — Postgres (jobs, documents, care_plans, verification_runs,
  review_audit_logs), Storage (uploads, PDFs, audio), Realtime (job progress).
  Schema changes ONLY via migrations in `supabase/migrations/`.
- PDF: HTML/CSS → WeasyPrint (Devanagari must render correctly).
- LLM results cached on local disk, keyed by sha256(source + prompt version + model).

### Non-negotiable rules
- Never invent clinical content. Not in source → `null` / "Not specified".
- Never put the Supabase `service_role` key or any LLM key in frontend code or git.
  Frontend gets only `NEXT_PUBLIC_SUPABASE_URL` + anon key. Secrets in `.env`
  (gitignored); keep `.env.example` updated.
- Row Level Security on every table. Backend writes with service_role.
- Escape every extracted string before HTML (Jinja2 `autoescape=True`) — source
  text contains things like "RBS > 200".
- QR link: random token, no patient data on a bare GET, PIN unlock rate-limited.
- Out of scope: logins/roles, patient sign-up, WhatsApp.

---

## Learned facts (fill in as we go)
- Input format of the summaries: 10 samples only (`data/Discharge Summary Sample/`
  PA01–PA10): digital text PDFs, 2–4 pages, no scans, one fixed ALL-CAPS template,
  medicine table on the last page. Plain-text extraction scrambles the table and
  the PDF layout itself shifts rows after a wrapped cell — see `docs/phase0.md` §5.
  Format of the full 2,000: pending, not released.
- Ingestion (Chunk 3, `core/ingest.py`): for PDFs, block offsets point into a
  text we build (one line per printed line, table rows joined with " | "), not
  into the PDF. PyMuPDF gives justified text word by word. A wrapped table cell
  → rows flagged `LAYOUT_UNCERTAIN` with both readings kept (PA01, PA10).
- LLM (Chunk 5): Groq `openai/gpt-oss-120b`, free tier 8,000 tokens a minute
  (one summary uses about 6,500, so a large retry fails with HTTP 413). Also 200,000 tokens a day (about 30 summaries). Gemini's
  free tier allows only 20 requests a day per model. Scores: `docs/scores.md`.
- Exact output format and scoring: `docs/phase0.md` (top). Readability is
  reported, not scored.
- Supabase (Chunk 11): no Docker, ever: no local stack. Migrations go straight to
  the hosted project with `npx supabase db push --remote` (the folder is linked;
  without `--remote` the CLI targets the local stack). New tables get NO rights for
  the API roles by default, so service_role needs explicit GRANTs. RLS tests:
  `pytest -m supabase` against the hosted project (keys from `.env` and
  `frontend/.env.local`). `SUPABASE_URL` in `.env` ends in `/rest/v1/`: strip it.
- Frontend (Chunk 13): Next.js 16 — read `frontend/node_modules/next/dist/docs/`
  first. Page 1 polls `GET /api/jobs/{id}` (no Realtime; the browser has no
  Supabase key). E2E: `cd frontend; npx playwright test` starts the API
  (`CARESETU_NO_LLM=1`, rules only) and `next dev`, and adds rows to the hosted
  Supabase project. Postgres jsonb reorders keys: never rely on JSON key order.
- LLM chain (Chunk 34, `core/llm.py` `llm_from_env`): Groq main -> Groq
  backups (`GROQ_FALLBACK_MODEL`, comma list) -> Gemini (OpenAI-style API,
  free tier ~20 requests a day) -> Ollama on this laptop (no quota; RTX 3050
  laptop GPU, 15 GB RAM: small models only; context set to 16k, the default
  would cut a summary). Out of quota / down / rejected reply -> next model; a
  wrong key is raised. No LiteLLM: its PyPI package was hijacked twice in 2026.
  Groq replies are cached under the bare model id.
- OCR (Chunk 33): Tesseract 5.4 (English) installed at
  `C:\Program Files\Tesseract-OCR`, not on PATH; `ingest.tesseract()` finds it.
  Without it a scanned page stays unread ("no medicine table found"). `--psm 6`
  (one block): `--psm 4` silently skipped a line on a tilted scan.
- GLiNER finder (Chunk 37, `core/finder.py`, `core/pieces.py`): off unless
  `GLINER_MODEL` points at a trained model (`.cache/gliner/run1/final`,
  gitignored). Install CPU torch from https://download.pytorch.org/whl/cpu
  first, then `pip install -e .[gliner]`. About 20 s to load on CPU.
  `cli run --ids` filters by the OLD synthetic split, not test set 2: run test
  set 2 without `--ids`, then `score-cs --ids dev|holdout`. The 12 letters in
  `training/gliner/test_letters.md` were used for debugging: not clean any more.
- No silent drops (Chunk 38, `core/net.py`, `core/catch.py`): the net runs
  after everything else. GLiNER looks again at missed lines (line alone, then
  with neighbours; never a lower threshold, it invents "30 MG", "INH"), then
  one AI call names medicines only if written in the line. Excluded ward lines
  are in `report.json` "excluded", not in review notes, so the scorer still
  counts a wrongly excluded medicine as silent. IV/IM count only in capitals
  ("iv)" is a list number). Without GLiNER, letter-style lines stay silent.
- Dev split (Chunk 40): `testdata/h2/dev_split.json`, 150 tune + 50 held out;
  tune on the 150 only. The submission runs rules only (no AI: the free tiers
  cannot do 300 summaries).
- H2 reader (Chunk 40): `core/h2.py` reads the 5 templates with the official
  `drug_reference.csv` (hospital-only drugs never on the sheet: review note);
  `core/h2_text.py` + `core/h2_phrases.json` write English and Hindi from
  tables. A phrase not in a table is kept as written and goes to `needs_review`.
  Run from the top folder: `python -m caresetu.cli h2 --split test`.
  evaluate.py needs system Python (pandas, numpy are not in `.venv`). Pass
  `--out` (outside `data/`): without it, it writes score.json into the pack.
- Website on H2 (Chunk 41, `core/h2_plan.py`): `api._read` sends a summary with
  the pack's hospital name and an H2 medicine heading to the H2 reader; it needs
  `drug_reference.csv` (`H2_DRUG_REFERENCE` in `.env`, else the pack). Without
  it, the hybrid reader runs. Deploys need the file set there.
