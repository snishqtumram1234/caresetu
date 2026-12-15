# ROADMAP.md — CareSetu

Same 20 chunks, written the CLAUDE.md way: every chunk has a goal, things to
confirm before coding, what NOT to touch, a plan where every step has a check,
and a "Done when" you can run. Tick the box only when the PR is merged.

## How to run any chunk
1. **Think** — read CLAUDE.md + this chunk. Confirm the "Before coding" items.
   If anything is unclear, stop and ask. Plan mode → wait for approval.
2. **Simple** — build only this chunk. Respect its "Not in this chunk" list.
3. **Surgical** — touch only the files this chunk needs.
4. **Verify** — run every check in "Done when". Report what you ran + results.
5. Review `git diff` → branch `chunk-NN-name` → commit → PR → merge → tick box.
6. New fact learned? Add it to "Learned facts" in CLAUDE.md. Fresh session next.

## Building before the official data (team decision, 2026-12-13)
The organisers release the dataset and `evaluate.py` on hackathon day. We build
all chunks now on our own synthetic data and swap in the official files then.

**Data we build on**
- `synthetic/batch_*.json`: Gemini-generated FAKE summaries with answer keys,
  10 per domain (diabetes, post-op, cardiac, respiratory, maternity). Every
  batch must pass `python synthetic/check.py <file>`.
- `backend/tests/fixtures/`: hand-written FAKE fixtures.
- The 10 real samples in `data/`: the reality check for PDF reading. Synthetic
  text is much cleaner than they are.

**Wherever a chunk below says...**
- "`evaluate.py`" → our own scorer, built in Chunk 5: missing medicine, wrong
  dose, wrong frequency, wrong duration, invented instruction.
- "gold-dev" / "holdout" → a dev/holdout split of the synthetic summaries, made
  in Chunk 4 before any prompt work and saved as `synthetic/split.json`.
- "format/wording learned in Chunk 0" → our own assumption. Keep the input
  format, output format, frequency wording, drug table and glossary each in one
  place, so only that place changes on hackathon day.

A score from our scorer is NOT the official score. Unclear clinical meaning is
still `null` / "Not specified" / FLAG.

**Order:** 2–5, then 6–10, then 12–15. Chunks 16–18 only if time is left.

**Still open:** ask the organisers whether pre-built code is allowed.

**On hackathon day:** finish Chunk 0 on the official files, swap the formats,
drug table and glossary, run `evaluate.py`, then fix what it reports.

Already done: Chunk 10 prep and Chunk 11 prep. Note from Chunk 10 prep: Hindi
text *extracted* from a WeasyPrint PDF is garbled ("बंद"→"बिंद"), so Chunk 10
must not test Hindi PDF content by extraction.

Standard checks (referred to below as **all checks**):
- Backend: `pytest` · `ruff check .` · `mypy backend/`
- Frontend: `npm run lint` · `npm run typecheck` · `npm test`

---

## Phase A — Foundation

### [ ] Chunk 0 — Phase 0 audit (no code)
**Goal:** know exactly what we're graded on before writing anything.
**Before coding:** nothing — this chunk IS the "think before coding" step.
**Not in this chunk:** any pipeline code, schemas, or folder scaffolding.
**Plan:**
1. Read `data/evaluate.py` line by line → verify: can explain input, output
   fields, string matching, hard penalties, whether readability is scored.
2. Read 4–5 summaries per domain (diabetes, post-op, cardiac, respiratory,
   maternity) → verify: list of real edge cases found (tables, stopped/held meds,
   in-hospital-only meds, tapers, mother + baby).
3. Inspect glossary, drug table, gold examples → verify: formats written down.
4. Split gold into dev / blind holdout → verify: `data/gold_split.json` exists,
   no id in both.
**Done when:** `docs/phase0.md` written, "Learned facts" in CLAUDE.md filled,
open questions listed for the team (not guessed).

### [x] Chunk 1 — Repo skeleton
**Goal:** an empty project where all checks run and CI is green.
**Before coding:** confirm Python + Node versions, package managers (pip/uv, npm/pnpm).
**Not in this chunk:** any feature code, Supabase, Docker, extra tooling.
**Plan:**
1. `backend/` with FastAPI, pytest, ruff, mypy → verify: one dummy test passes.
2. `frontend/` Next.js + TS + ESLint → verify: lint + typecheck pass.
3. `.env.example`, `.gitignore` (includes `.env`) → verify: `git status` shows no secrets.
4. GitHub Actions running all checks → verify: CI green on the PR.
**Done when:** all checks pass locally and in CI.

### [x] Chunk 2 — Care plan schema
**Goal:** one Pydantic schema that every later chunk uses.
**Before coding:** field names/values must match what Chunk 0 learned about evaluate.py.
**Not in this chunk:** LLM calls, parsing, rendering.
**Plan:**
1. Write tests first: valid plan passes, wrong types rejected, missing optional
   fields → `null`, unknown med_action rejected → verify: tests fail.
2. Models: Medicine, WarningSign, DietActivity, FollowUp, CarePlan; enums for
   med_action and frequency → verify: tests pass.
**Done when:** all checks pass. No helper classes beyond the models.

### [x] Chunk 3 — Ingestion + numbered lines
**Goal:** any summary → numbered blocks (CL001…) with section tag + exact offsets.
**Before coding:** input formats from Chunk 0. Only build OCR if scans actually exist.
**Not in this chunk:** LLM, schema filling.
**Plan:**
1. Tests on 3 real sample files first → verify: fail.
2. Readers for the formats that exist → verify: concatenated blocks == source text
   (nothing lost).
3. Section tagger → verify: untagged text → `UNCLASSIFIED`; table rows stay aligned.
**Done when:** all checks pass on samples from all 5 domains.

## Phase B — Core engine (CLI only, no website)

*Team decision 2026-12-13: Feature 1 is now hybrid (`core/rules.py` +
`core/hybrid.py`), added after Chunk 5 to fit free LLM quotas and to copy doses
by code. Scores in `docs/scores.md`.*

### [x] Chunk 4 — Feature 1: LLM extraction
**Goal:** blocks → valid CarePlan JSON, nothing invented.
**Before coding:** confirm LLM provider/model and that the key is in `.env`.
**Not in this chunk:** templates, Hindi, verification.
**Plan:**
1. Tests with a fake LLM: good JSON parsed, broken JSON retried once, unstated
   fields stay `null` → verify: fail, then pass.
2. Prompt with gold-dev few-shot examples (never holdout) → verify: holdout ids
   not referenced anywhere.
   *Team decision 2026-12-13: zero-shot for now. The synthetic answer keys lack
   clause ids, category and frequency code, so few-shot waits for the real gold
   examples on hackathon day. `synthetic/split.json` exists (35 dev / 15 holdout).*
3. Disk cache → verify: second run makes zero API calls.
4. One real-API test marked `live`, skipped by default.
**Done when:** all checks pass; live test passes on 3 real summaries.

### [x] Chunk 5 — CLI + baseline score
**Goal:** a real number to beat.
**Before coding:** output format exactly as evaluate.py expects (Chunk 0).
**Not in this chunk:** any quality improvements.
**Plan:**
1. `python -m caresetu.cli run --input --out` → verify: runs on 5 docs end-to-end.
2. Run evaluate.py on the full set (or agreed subset) → verify: score produced.
**Done when:** baseline recorded in `docs/scores.md` with date + commit hash.

### [x] Chunk 6 — Feature 2a: English templates
**Goal:** JSON → plain English medicine/follow-up lines, deterministic.
**Before coding:** wording rules from evaluate.py ("once daily" vs "OD").
**Not in this chunk:** Hindi, LLM, narrative text.
**Plan:**
1. Table-driven tests first: every frequency code, `null` timing → "Not
   specified", inhaler → puffs, STOP → "Stop taking" → verify: fail.
2. Template functions → verify: pass.
**Done when:** all checks pass. Plain functions + a dict, no template engine classes.

### [x] Chunk 7 — Feature 2b: Hindi + LLM simplification
**Goal:** Hindi output with identical facts; LLM touches only free-text advice.
**Before coding:** confirm Hindi script rule for drug names (Chunk 0). Phrase
bank must be checked by a native speaker on the team.
**Not in this chunk:** verification layers, audio.
**Plan:**
1. Tests first: every phrase key has Hindi, every number/unit identical EN↔HI,
   correct verb per dose form → verify: fail.
2. Phrase bank + Hindi templates, display_text and tts_text → verify: pass.
3. LLM simplifier for diet/activity/warnings only → verify: medicine lines never
   sent to LLM (assert in test).
**Done when:** all checks pass; a team member has reviewed the Hindi.

### [x] Chunk 8 — Feature 3a: safety checks (tests first)
**Goal:** catch every faithfulness error before the patient sees it.
**Before coding:** none beyond Chunks 2–7.
**Not in this chunk:** auto-repair, readability.
**Plan:**
1. Write the 6 mutation tests: drop a medicine, 75mg→150mg, 1 tab BD→2 tabs OD,
   inject "morning with food", flip English negation, flip Hindi negation →
   verify: show all 6 FAILING.
2. Build checks one at a time (grounding, omission, dose/frequency/negation/
   invented, Hindi parity) → verify: one more test passes each step.
3. Run on all gold-dev → verify: zero false alarms.
**Done when:** 6/6 caught, 0 false alarms on gold-dev, all checks pass.

### [x] Chunk 9 — Feature 3b: auto-repair + readability
**Goal:** fix bad lines automatically; never ship a broken one.
**Before coding:** none.
**Not in this chunk:** UI, database.
**Plan:**
1. Tests with fake LLM: fixes on try 2 → PASS; never fixes → safe fallback with
   `needs_human_review`; OCR-uncertain → no retry, straight to FLAG → verify: fail, then pass.
2. Readability: English FK grade + Hindi proxy; a rewrite that breaks a check is
   rolled back → verify: test.
3. Re-run evaluate.py → verify: compare with baseline.
**Done when:** all checks pass; "after" score in `docs/scores.md`.
**MILESTONE: core is submittable.**

## Phase C — Website

### [x] Chunk 10 — Fridge sheet PDF
**Goal:** one printable A4 page per language, nothing dropped.
**Before coding:** confirm WeasyPrint + a Devanagari font install cleanly.
**Not in this chunk:** QR, timetable, audio.
**Plan:**
1. Tests: PDF text contains every medicine name; "RBS > 200" escaped; long plan →
   page 2, font never < 11pt → verify: fail, then pass.
2. Jinja2 template (autoescape) → WeasyPrint → verify: open the PDF and look at it.
**Done when:** all checks pass; EN + HI PDFs checked by eye.

### [x] Chunk 11 — Supabase
**Goal:** the 5 tables, locked down.
**Before coding:** Supabase project created; CLI linked; keys in `.env` only.
**Not in this chunk:** API code.
**Plan:**
1. Migration for jobs, documents, care_plans, verification_runs,
   review_audit_logs → verify: `supabase db reset` clean.
2. RLS on every table + storage buckets → verify: test that the anon key cannot
   read care_plans.
**Done when:** migrations apply from scratch; RLS test passes.

### [x] Chunk 12 — FastAPI endpoints
**Goal:** the website can run the pipeline and read results.
**Before coding:** list exact endpoints for approval — only what pages 1–2 need.
**Not in this chunk:** share/QR, audio, mutation endpoints.
**Plan:**
1. Integration tests first incl. 404/422 → verify: fail.
2. process (background job), job status, get plan, PATCH clause (audit logged),
   publish, fridge-sheet.pdf → verify: pass.
**Done when:** all checks pass; no secret ever returned in a response.

### [x] Chunk 13 — Page 1: Upload & Review
**Goal:** upload → see progress → review flagged lines → publish.
**Before coding:** confirm layout with the team (sketch is enough).
**Not in this chunk:** pages 2–3, styling polish.
**Plan:**
1. Upload + Realtime progress → verify: manual run.
2. Flagged first, click line → source highlight, inline edit → verify: component tests.
3. Publish → verify: Playwright e2e upload → publish.
**Done when:** all checks + e2e test pass.

### [x] Chunk 14 — Page 2: Patient Sheet
**Goal:** EN/HI toggle, PDF preview + download.
**Not in this chunk:** timetable, audio, QR.
**Done when:** all checks pass; download works in the browser.

### [x] Chunk 15 — Page 3: Score & Demo Lab
**Goal:** show baseline vs after, and let judges break things live.
**Before coding:** add the mutate endpoint (reuses Chunk 8 mutations, no new logic).
**Done when:** all checks pass; each of the 6 buttons shows the right catch.

## Phase D — Stretch + ship

### [x] Chunk 16 — 7-day timetable
**Done when:** tests pass for BD → 2 boxes/day, 5-day course greyed from day 6,
taper shown per day, no invented clock times.

### [x] Chunk 17 — Audio
**Done when:** tests prove audio is built only from approved `tts_text` and is
regenerated after any edit.

### [x] Chunk 18 — QR share
**Done when:** tests prove a bare GET shows no patient data and too many wrong
PINs is blocked (429).

### [x] Chunk 19 — Harden + deploy
**Plan:** Sentry → friendly error messages → deploy (Vercel + backend host) →
run blind holdout → rehearse 5-minute demo.
**Done when:** deployed URL works end-to-end; holdout score in `docs/scores.md`.

## Phase E — Any summary layout

The engine reads one hospital template; real summaries come in many layouts.
Goal: common layouts read by code (no API, no quota), anything else flagged for
a human, never silently wrong. Decided 2026-12-14: code + flags, no model
fallback for medicines; a small line classifier only if the numbers show a need.

### [x] Chunk 20 — Format test set (measure first)
**Goal:** the 50 synthetic summaries rewritten by code into 6 layouts (template,
dashed headings + space table, numbered list, markdown, prose, Title Case +
timing words) + one outside sample with a hand-written key. Per layout: key
medicines correct and silent failures (missing and not named for the doctor).
**Done when:** rules-only baseline per layout in `docs/scores.md`; the template
layout still scores 151/163.

### [x] Chunk 21 — Headings by shape
**Goal:** a heading is found by its shape (short line ending ":", capitals on
its own, between ---/=== rules, "#") and its name mapped through a synonym
table; unknown headings are listed for the doctor.
**Done when:** Chunk 20 layouts find their sections; template score unchanged.

### [x] Chunk 22 — Medicines by code
**Goal:** tables (pipe, markdown, space-aligned, wrapped cells), one-per-line
lists, timing words (once daily, BID, q8h, at bedtime, as needed) and status
words (NEW, CONTINUED, STOPPED, ON HOLD). Unclear → both readings + flag.
**Done when:** Chunk 20 medicine scores rise, 0 silent failures; template unchanged.

### [x] Chunk 23 — Read report + safety gate
**Goal:** per summary: sections found, where medicines came from, lines in the
medicine section not understood (each flagged on its line).
**Done when:** tests + Chunk 20 re-run show every unread medicine line flagged.

### [ ] Chunk 24 — Line classifier (only if needed)
**Goal:** a small scikit-learn classifier (heading / medicine / warning /
advice / follow-up / other) as a second opinion for lines the rules could not
place; it never writes text, a disagreement is flagged.
**Build only if** the Chunk 20 re-run after 21–23 still shows unplaced lines.
**Skipped (2026-12-14):** the re-run after Chunk 23 (`docs/scores.md`) shows no
unread medicine line except prose, which is out of scope. Every such line is
already named for the doctor.

## Phase F — An outside test set (2026-12-14)

A 200-summary set from outside our own generator (`testdata/synthetic/`, 10
layouts, its own answer keys) scored 64/1,200 medicines rules-only, and 5
stopped or held medicines in 4 summaries came out as medicines to take. Our
layouts in Phase E had been made from our own template, so they overstated
how well the code reads unseen summaries. Each chunk below is tuned on the dev
half only; the holdout half is scored at the end of each chunk, never read.

### [ ] Chunk 25 — Test set 2 + scorer
**Goal:** the set in `testdata/synthetic/` (data only, its scripts not run), a
dev/holdout split by layout, `cli run` accepts .md, `cli score-cs` scores
against its keys (recall, hard penalties, silent misses).
**Done when:** baseline recorded in `docs/scores.md`.

### [x] Chunk 26 — Stop and hold lines are never shown as take
**Goal:** "Do not take X", "Stop X", "Hold X until ...", "Discontinued
medications:" lines read as STOP/HOLD with the name alone, or flagged.
**Done when:** 0 stopped or held medicines shown as take, on dev and holdout.

### [x] Chunk 27 — Heading names and section ends
**Goal:** the set's heading wordings ("Take-home medicines", "Discharge Rx",
"Rx:", "[Section]", "Danger signs", "Revisit", "Lifestyle advice" ...), so
the medicine section ends where the next section starts.
**Done when:** dev: no warning, advice or follow-up line read as a medicine.

### [x] Chunk 28 — List lines and frequency extras
**Goal:** "Rx 1: ...", "1 tab BID after food x 7D", "q.d./b.i.d.", "1-0-1",
"½ tab", "till further advice"; anything else flagged.

### [x] Chunk 29 — Markdown, ASCII and PDF tables
**Goal:** "+---+" tables, Timing/Remarks columns, PDF tables under any
medicine heading.

### [x] Chunk 30 — JSON input
**Goal:** the EMR export (3 key schemas, medicines as objects or strings) read
into the same plan.

### [x] Chunk 31 — Drug-name safety net
**Goal:** a drug named anywhere in the summary (outside the hospital course,
diagnosis and in-hospital lines) but missing from the final plan is named in a
review note, whatever the layout. Uses the drug table (the test set's until the
official one is released: assumption). Adds nothing to the plan.

### [x] Chunk 32 — Medicines written as sentences
**Goal:** a medicine-section line written as sentences ("Take Tab. X 1 tab OD.
Tab. Y ...") is split into one line per sentence, as printed, and each is read
like a list line. A sentence needs a form ("Tab.", "Drops") in its first words;
anything else stays NOT_READ. A taper's first dose is never shown as the dose.

### [x] Chunk 33 — Scanned PDFs (OCR)
**Goal:** a PDF page that is only an image is read by Tesseract (local, free,
no Docker) and its text read like a text file. Every medicine from a scan, a
line with a word OCR is unsure of, a gap in a medicine list's numbers and the
scanned document itself are named for a doctor to check against the scan.

### [x] Chunk 34 — One model chain, so a quota limit never stops a summary
**Goal:** Groq main -> Groq backups -> Gemini -> Ollama (local, no quota), each
through the disk cache; out of quota, down or a rejected reply moves to the
next; when every model fails the code-only plan is kept, marked for review.

### [x] Chunk 37 — GLiNER finds medicines outside tables, our rules read them
**Goal:** with `GLINER_MODEL` set, a trained GLiNER model (Chunk 36) marks
medicines the table rules did not plan (letters, sentences); our own rules read
each one's fields and status. A mark is never shown when it sits in the
hospital course or diagnosis, on an IV/IM/received/allergy line, on a name
label, or is unread OCR junk; a person or dose mark, a later repeat, a missing
dose and an if-needed/take disagreement are named for a person.
**Done when:** on test set 2 nothing found goes down and invented stays near
rules-only; on the letters medicines are found that were lost before.
**Not done:** CS-X002 (wrapped EMR order table): completed / do-not-give
orders, order numbers, "X + Y" combos, route before dose, "till X is stopped".

### [x] Chunk 38 — No medicine silently dropped
**Goal:** a line shaped like a medicine (form, counted dose, "1-0-1", strength
with a schedule, status with a strength) with fewer medicines read than it
holds is looked at again: GLiNER on the line alone, then with its neighbours
(never a lower threshold), then one AI call for all lines still missed (a name
is used only if it is written in the line). A line still not read is named for
a person. Lines given in hospital (hospital-course text, or a sentence that
says IV/IM/received/in ward, even from an earlier line) are listed as excluded
with the reason in the read report, never flagged and never dropped unseen.
**Done when:** test set 2 no worse; letters + CS files 0 silent with GLiNER.

## Phase G — The official H2 data (2026-12-15)

### [x] Chunk 39 — Official layout
**Goal:** top folder = `README.md`, `submission/`, `FULL_CODE/`, `.gitignore`;
the pack unchanged in `data/H2/` (gitignored). **Done when:** all checks pass
in a fresh clone.

### [x] Chunk 40 — H2 reader and evaluate.py writer
**Goal:** a rules-only reader for the 5 H2 templates (`core/h2.py`, official
`drug_reference.csv` only) and template English + Hindi (`core/h2_text.py`,
phrase bank `core/h2_phrases.json`); `cli h2 --split dev|test|tune|holdout|all`
writes evaluate.py lines. Lines it cannot read or explain go to `needs_review`.
**Done when:** dev ≥ 0.97 with 0 hard penalties on tune and holdout; the 300
test lines pass format validation. Result: 1.0000 (`docs/scores.md`).
**Not done:** the website still uses the old pipeline (Chunk 41: H2 summaries
through upload, review, fridge sheet, timetable, audio). Hindi written by us
(not from the gold examples) needs a native speaker's check.

### [x] Chunk 41 — The website on H2
**Goal:** an uploaded H2 summary (the pack's hospital + an H2 medicine heading)
is read by `core/h2.py` with the official drug list and written by
`core/h2_text.py`; `core/h2_plan.py` turns it into the CarePlan and lines the
review page, fridge sheet, timetable and audio already use. Stops go to the
stop box; every line keeps its source block. Other summaries keep the hybrid
reader. **Done when:** 5 dev summaries (cardiac, diabetes, respiratory,
post-op, maternity) pass upload -> review -> both PDFs -> publish -> audio in
`tests/test_h2_api.py`; evaluate.py on dev still 1.0000; the submission file
is unchanged. **Not done:** a long plan's fridge sheet is 2-3 pages, not 1.

---

**If short on time:** protect Chunks 0–10. Cut Phase D first, then simplify Page 3.
Simpler and working beats bigger and broken.
