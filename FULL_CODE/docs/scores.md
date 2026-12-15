# Scores

## Official evaluate.py on H2 dev (Chunk 40, 2026-12-16)

Rules only, no AI. `python -m caresetu.cli h2 --split dev --out dev.jsonl`, then
`evaluate.py` from `data/H2/`. Tune/holdout = `testdata/h2/dev_split.json`
(mean of evaluate.py's per-summary scores).

| | dev (200) | tune (150) | holdout (50) | official baseline |
|---|---|---|---|---|
| PRIMARY SCORE | **1.0000** | 1.0000 | 1.0000 | 0.5198 |
| structured before / after penalties | 1.0000 / 1.0000 | 1.0000 / 1.0000 | 1.0000 / 1.0000 | 0.9464 / 0.5937 |
| text score (EN coverage / HI coverage) | 1.0000 (1.0000 / 1.0000) | 1.0000 | 1.0000 | 0.2243 |
| dropped / altered dose / invented / wrong stop / invented date | 0 / 0 / 0 / 0 / 0 | 0 | 0 | 1 / 126 / 1 / 0 / 0 |
| translations failing the script check | 0 | 0 | 0 | 200 |
| readability (FK grade, reported) | 5.38 | | | |

Margins: English copied from the source 0.155 mean, 0.292 max (limit 0.5).
Hindi: native letters ≥ 0.878 (≥ 0.5), Latin words ≤ 0.015 (≤ 0.35), top
word ≤ 0.056 (≤ 0.15), length 0.90–1.02× English, 17–23 common words (≥ 3).
All 2,000 summaries (no keys for test/unlabelled): format valid, every Hindi
text passes, copy ≤ 0.337, no drug name that is not in the source, 0 review notes.

**Honest caveats:** all 12 summaries whose errors were inspected and fixed are
in tune; no holdout summary was opened, but holdout was scored with the rest
of dev during the work, so it is not fully blind. The formats (headings, line
shapes, phrases) were learned from the text of all 2,000 summaries, test
included (no answers). The test set has no key. Gold-example wording is reused
for 185 of 225 advice lines.

---

## Synthetic data (before the official data)

Our own scorer (`backend/caresetu/score.py`) against the synthetic answer keys.
**Not** the official score.

Reproduce: `python -m caresetu.cli run --input synthetic/batch_00*.json --ids dev --out <dir>`,
then `python -m caresetu.cli score --pred <dir> --ids dev --verbose`.

## Baseline (2026-12-13)

- Code: `c285cee` · model: `openai/gpt-oss-120b` on Groq (free tier,
  `reasoning_effort="low"`) · prompt: `extract-v2`
- Split: dev, 35 synthetic summaries (holdout untouched)
- **132/163 key medicines fully correct (81.0%)**

| Error | Count |
|---|---|
| missing_medicine | 14 |
| wrong_action | 14 |
| missing_advice | 8 |
| missing_warning | 6 |
| wrong_frequency | 3 |
| invented_medicine | 2 |
| missing_follow_up | 2 |
| wrong_dose | 2 |
| wrong_duration | 0 |

What is behind the numbers:

- **2 documents got no plan** (FAKE0003, FAKE0015), so everything in them counts
  as missing (10 of the 14 missing medicines). The first reply left out
  required lists, and the retry was larger than Groq's 8,000 tokens a minute
  (HTTP 413).
- **wrong_action:** almost all are SOS / if-needed medicines marked `START`
  instead of `PRN_SOS`.
- Timing is not scored.

A partial run on `gemini-3.8-flash` (15 of 35, daily quota hit) gave 71/76; it
is not comparable and not a baseline.

## Python rules (2026-12-13)

- Code: `a9b0220`, same 35 dev summaries, `run --no-llm` (no model, no key)
- **151/163 key medicines fully correct (92.6%)**

| Error | Baseline | Rules only |
|---|---|---|
| missing_medicine | 14 | 11 |
| wrong_action | 14 | 0 |
| wrong_frequency | 3 | 0 |
| wrong_dose | 2 | 1 |
| invented_medicine | 2 | 0 |
| missing_warning | 6 | 0 |
| missing_follow_up | 2 | 0 |
| missing_advice | 8 | 142 (all advice: needs the model) |

- The missing medicines are ones written only in sentences (e.g. STOP), which
  need the model. Every rules-only plan is marked for review.
- The rules' frequency words were chosen after reading the dev tables, and these
  synthetic tables are far cleaner than the real PDFs. Holdout untouched.

### Hybrid: not measured yet

Groq's daily limit allowed the model on only 4 of 35 (FAKE0001–0004), giving
151/163 again with 126 missing advice. Rerun
`python -m caresetu.cli run ... --ids dev` when the quota is back.
Seen in those 4: on FAKE0001 the model reported the STOP medicine as a table
note instead of `other_medicines`, so it was missed (the plan was marked for
review). The prompt needs fixing before the next run.

## Chunk 9: auto-repair + readability (2026-12-13)

- Code: branch `chunk-09-auto-repair` (`28d44c6`), dev 35.
- **Rules only (`--no-llm`):** 151/163 (92.6%), unchanged; the checker finds 0
  problems on all 35 (no false alarms). Every plan is marked for review: the
  leftovers are unread and conditions like "IF PAIN" stay in English in Hindi.
- **With Groq: cut off by the daily quota again.** Only FAKE0001–0004 got the
  model; the other 31 hit RateLimitError and fell back safely (source text,
  marked for review). Medicine score 153/163 (93.9%), but this is not a fair
  hybrid measurement.
- Repair on the 4 that got the model (29 free-text items): 17 passed first try,
  5 repaired by a retry, 3 still failing after 2 retries (kept as written, sent
  to a human), 3 too-hard rewrites rolled back. Readability: 21/24 simplified
  lines at Class 8 or below (whole run).
- The checker caught one plan-level problem the repair loop cannot fix:
  FAKE0002 advice lost "2.5 TO 3 LITRES" in the step-1 reply (NUMBER_CHANGED),
  so that plan is marked for review.
- To do when the quota is back: rerun the 35 and re-review the Chunk 8 live
  findings list (the prompts changed in chunk-08b).

## Chunk 19: blind holdout (2026-12-14)

- Code: `main` at `ea6f711` (before the follow-up, sheet-layout and
  plain-words branches; none of them changes how medicines are read).
- First and only run on the 15 holdout summaries (`synthetic/split.json`).
  Our own scorer, not `evaluate.py` (not released): an assumption, not the
  official score.

| | Rules only | With Groq |
|---|---|---|
| Key medicines fully correct | **69/71 (97.2%)** | **69/71 (97.2%)** |
| missing_medicine | 2 | 0 |
| wrong_dose | 0 | 2 |
| missing_advice | 63 | 44 |
| Plans marked for review | 15/15 | 14/15 |

- Rules only: the 2 misses are medicines stopped or held in a sentence
  (FAKE0008 `STOP TAB. VOGLIBOSE 0.3 MG`, FAKE0010 `HOLD TAB.
  HYDROCHLOROTHIAZIDE 12.5 MG`), which only the model reads.
- With Groq: the model found both, but wrote the strength ("0.3 MG", "12.5
  MG") as the dose, where the key has no dose for a stopped medicine. Not a
  changed instruction, but it counts as wrong_dose. To decide: should a STOP or
  HOLD line keep the strength in the dose field?
- Groq's limit cut off 4 of 15 (FAKE0026, 0030, 0041, 0042: RateLimitError);
  they fell back to the rules, marked for review.
- Repair: 25 first try, 13 repaired, 39 flagged for a human, 7 too-hard
  rewrites rolled back. Readability: 31/38 simplified lines at Class 8 or below.
- Most review flags are condition words copied into Hindi ("IF PAIN",
  "15 MINS BEFORE FOOD"), not errors.
- Dev (rules only) for comparison: 151/163 (92.6%). The holdout is not worse,
  so the rules were not fitted to the dev set.

## Chunk 9: dev run with Groq, second try (2026-12-14)

- Code: `main` at `ee46a53`, dev 35, our scorer (not `evaluate.py`).
- **Groq's limits again: the model read only 9 of 35** (its extraction reply is
  cached for FAKE0001–0007, 0011, 0012). The other 26 fell back to the rules,
  marked for review. The daily budget (200,000 tokens) was nearly used before
  the run, and 35 summaries need about 230,000, so a full run takes two days;
  the cache keeps what is done.
- Whole run: 153/163 key medicines (93.9%); rules only: 151/163.
- On the 9 the model read:

| | Rules only | With Groq |
|---|---|---|
| Key medicines fully correct | 37/41 | 39/41 |
| Advice items found | 0/34 | 25/34 |

- Bug found and fixed (branch `chunk-09-dev-run`): on FAKE0001 the model wrote
  clause ids as "017" instead of "CL017", so the whole reply was refused and the
  STOP medicine (GLIBENCLAMIDE) and all advice were lost. An id that matches
  exactly one real id once "CL" is added is now accepted; anything else is still
  refused. With the fix, FAKE0001 gets the STOP line and 5 advice items from the
  cached reply (not counted in the table above).
- Repair (whole run): 46 first try, 16 repaired, 96 flagged for a human,
  14 rolled back. Readability: 48/62 simplified lines at Class 8 or below.
- Still to do: rerun the dev 35 when the budget is back (the 9 above come from
  the cache at no cost), then record the full "after" score.

## Chunk 9: full dev run with Groq (2026-12-14) — the "after" score

- Code: `main` at `6fb585b` (clause-id fix, 120B → 20B fallback) plus the CLI
  UTF-8 fix on `chunk-09-full-run`. Dev 35, our scorer (not `evaluate.py`).
- **The model read all 35** (no rate limit, no "not read"). An earlier attempt
  crashed at summary 30: the CLI printed a Hindi review note to a Windows cp1252
  console. Fixed: the CLI now prints UTF-8.

| | Rules only | With Groq |
|---|---|---|
| Key medicines fully correct | 151/163 (92.6%) | **157/163 (96.3%)** |
| missing_medicine | 11 | 5 |
| Advice items found | 0/142 | **133/142** |
| invented_medicine | 0 | 2 |
| Plans with nothing to review | 0/35 | 10/35 |

- The 5 missing medicines are all STOP/HOLD written in a sentence that the model
  missed (FAKE0015, 0018, 0022, 0037, 0044). In 4 the word STOP or HOLD is next
  to the name, so a code scan could catch them without the model: next fix.
- The 2 "invented" medicines (FAKE0033) are the advice line "DO NOT TAKE ASPIRIN
  OR BRUFEN PAINKILLERS" read as two STOP medicines. The meaning (do not take)
  is kept, but it belongs in advice: needs a prompt fix.
- wrong_dose FAKE0002: "14 units morning, 10 units night" for "14 UNITS - 0 -
  10 UNITS": the same dose in words; our scorer compares text.
- Repair: 173 first try, 50 repaired, 47 flagged for a human, 38 rolled back,
  4 made simpler. Readability: 185/223 simplified lines (83%) at Class 8 or
  below. Many above are 2-5 word warning signs, where Flesch-Kincaid is not
  meaningful (e.g. "PERSISTENT VOMITING" = grade 20.6).

## Full dev run after the safety and readability fixes (2026-12-14)

Code: `main` at `8c84520` (stop/hold scan, condition words, short lines +
8 glossary words, FAKE0033 advice fix). Dev 35, our scorer (not
`evaluate.py`). Model reading was cached; simplifying ran fresh (prompt changed).

| | Previous full run | This run |
|---|---|---|
| Key medicines fully correct | 157/163 | **157/163** |
| invented_medicine | 2 | **0** (FAKE0033 fixed) |
| Missed STOP/HOLD medicines named for the doctor | 0/5 | **5/5** |
| Lines flagged for a human (excl. rate limit) | 47 | **34** |
| "Make it simpler" calls (made simpler + rolled back) | 42 | **18** |
| Graded lines at Class 8 or below | 185/223 (all lines) | **108/123** (88%), 78 short lines not graded |

- Both Groq models hit the daily token limit near the end: 5 summaries
  (FAKE0043, 0046-0049) kept their 34 free-text lines as written, flagged for
  a human. That is the designed fallback, but these 5 were not simplified, so
  the readability and flag numbers cover 30 summaries' free text.
- Flags by cause, previous -> this run: invented words 36 -> 26, Hindi
  mismatch 16 -> 10, negation 13 -> 9.
- The 5 missed medicines are unchanged (STOP/HOLD written in a sentence that
  the model missed), but every one is now named in the review by the
  code-only scan, e.g. "TRANEXAMIC ACID: a sentence says STOP, but the plan
  does not have it".
- Most remaining "invented word" flags are harmless plain words the checker
  does not know yet ("drink" for LIQUIDS, "blood pressure" for BP).

## Chunk 20: format test set — baseline (2026-12-14)

The 50 synthetic summaries rewritten by code (`python -m caresetu.layouts`)
into 6 layouts with the same content, so the same answer keys apply. The
layouts are our guesses at common styles, not real hospital formats. Plus one
outside sample (`synthetic/outside/riverbend.json`, a team member's fictional
summary, key written by hand from its table). Rules only (no model, no
tokens), dev 35, our scorer. "Silent" = a key medicine missing from the plan
and not named in any review note (and the plan not blocked as "no medicine
table found").

| Layout | Key medicines correct | Warning signs | Follow-ups | Silent |
|---|---|---|---|---|
| template (ours) | 151/163 | 113/113 | 35/35 | 0 |
| dashed headings + space table (wrapped cells) | 0/163 | 0/113 | 0/35 | 0 |
| numbered list | 0/163 | 0/113 | 0/35 | 0 |
| markdown | 0/163 | 0/113 | 0/35 | 0 |
| prose (no table) | 0/163 | 0/113 | 0/35 | 0 |
| sentence case + timing words | 0/163 | 0/113 | 0/35 | 0 |
| outside sample (1 summary) | 0/6 | 0/5 | 0/4 | 0 |

- Outside our template the code reads nothing: no heading is recognised, so
  no medicine table, warning sign or follow-up is found. Advice is never read
  by rules (the model reads it), so it is not in this table.
- 0 silent failures everywhere: every one of these plans is blocked by the
  "no medicine table found" gate (PR for the no-table guard). Safe, but a
  doctor would have to write every plan by hand.
- Targets for Chunks 21-23: medicines, warning signs and follow-ups read in
  every layout except prose; still 0 silent; template unchanged at 151/163.

## Chunk 21: headings by shape (2026-12-14)

Headings are now found by their shape ("## Name", "**Name**", "Name:",
"Name: text", "3. Name:", a boxed line, or a line that is only a known name)
and their name is looked up whole in a synonym table (`SYNONYMS` in
`core/ingest.py`). An unknown heading is flagged on its line for the doctor
and does not change the section. Same run as the Chunk 20 baseline (rules
only, dev 35, our scorer):

| Layout | Key medicines correct | Warning signs | Follow-ups | Silent |
|---|---|---|---|---|
| template (ours) | 151/163 | 113/113 | 35/35 | 0 |
| dashed headings + space table | 0/163 | 113/113 | 35/35 | 0 |
| numbered list | 0/163 | 113/113 | 35/35 | 0 |
| markdown | 0/163 | 113/113 | 35/35 | 0 |
| prose (no table) | 0/163 | 113/113 | 35/35 | 0 |
| sentence case + timing words | 0/163 | 113/113 | 35/35 | 0 |
| outside sample (1 summary) | 0/6 | 5/5 | 4/4 | 0 |

- The template, the 10 sample PDFs and the 3 fixtures give the same blocks
  as before (section, heading and flags compared block by block), and no
  unknown heading is flagged in any of them.
- The synonym table includes the outside sample's headings, so that sample
  is no longer a blind test of headings.
- Medicines are still 0 outside the template: the sections are found, but
  only our table shapes are read (Chunk 22). Every such plan is still blocked
  by "no medicine table found", so 0 silent.

## Chunk 22: medicines by code (2026-12-14)

The code now reads medicines in markdown tables, space tables with their own
label line (wrapped cells joined to their row; a cell running one space into
an empty next column is cut there), and one-per-line lists ("1. NAME - DOSE -
FREQUENCY - DAYS", or one field read from the right). Written-out timing
("once daily", "three times a day", BID, TID, "at bedtime", "as needed") and
status words (NEW, CONTINUED, STOPPED, ON HOLD) are understood. "Every 8
hours", q8h and "daily" get no code: shown as written and flagged. Anything
unclear is flagged, never guessed: a row whose cell runs across an empty
column, wrapped lines above the first row, a list field not understood, two
doses in one line. Same run as before (rules only, dev 35, our scorer):

| Layout | Key medicines correct | Warning signs | Follow-ups | Silent |
|---|---|---|---|---|
| template (ours) | 151/163 | 113/113 | 35/35 | 0 |
| dashed headings + space table | 151/163 | 113/113 | 35/35 | 0 |
| numbered list | 151/163 | 113/113 | 35/35 | 0 |
| markdown | 151/163 | 113/113 | 35/35 | 0 |
| prose (no table) | 0/163 | 113/113 | 35/35 | 0 |
| sentence case + timing words | 151/163 | 113/113 | 35/35 | 0 |
| outside sample (1 summary) | 6/6 | 5/5 | 4/4 | 0 |

- The template, the 10 sample PDFs and the 3 fixtures give the same blocks,
  cells, medicines, review notes and frequency readings as before.
- The 12 not fully correct are the same in every layout: 11 medicines stopped
  or held in a sentence (named by the STOP/HOLD scan) and FAKE0002's dose in
  words. All 50 summaries (dev and holdout) read the same in every layout or
  name the difference for the doctor (test).
- Prose is not read (out of scope): those plans stay blocked by "no medicine
  table found".
- The outside sample's Hindi copies "at bedtime", "Ongoing", "As needed" and
  two notes as written (not in the phrase bank), each flagged.

## Chunk 23: read report + safety gate (2026-12-14)

Each run now writes `<id>.report.json`: the sections found, where each
medicine was read from (pipe table, space table, list, PDF table, or text read
by the model) and the medicine-section lines the code did not read. Each such
line is flagged `NOT_READ` and named in a review note on its own clause
("CLxxx medicine section line not read by code, check it: ..."), so the plan
needs a doctor's review before it can be published. Lines counted as read: the
heading (alone or with column labels), rules, label lines, "|---|" lines, rows
and wrapped lines joined to a row. A "|" line without a name label is now a
note, not new labels. Same run as before (rules only, dev 35, our scorer):

| Layout | Key medicines correct | Read from | Lines not read | Named for the doctor | Silent |
|---|---|---|---|---|---|
| template (ours) | 151/163 | pipe table | 0 | 0 | 0 |
| dashed headings + space table | 151/163 | space table | 0 | 0 | 0 |
| numbered list | 151/163 | list | 0 | 0 | 0 |
| markdown | 151/163 | pipe table | 0 | 0 | 0 |
| prose (no table) | 0/163 | none | 35 | 35 | 0 |
| sentence case + timing words | 151/163 | list | 0 | 0 | 0 |
| outside sample (1 summary) | 6/6 | space table | 0 | 0 | 0 |

- Template, the 10 sample PDFs and the 3 fixtures: no line flagged, and their
  medicines, cells and review notes are the same as before.
- Prose: each summary's medicine sentence is now named on its own line, as
  well as the "no medicine table found" note.
- Medicine scores and warning/follow-up counts are unchanged from Chunk 22.

## Test set 2 baseline (Chunk 25, 2026-12-14)

200 outside summaries in `testdata/synthetic/` (10 layouts, own answer keys),
split by layout into dev 103 / holdout 97. Rules only:
`python -m caresetu.cli run --input testdata/synthetic/summaries --no-llm --out .cache/runs/cs`
then `python -m caresetu.cli score-cs --pred .cache/runs/cs --ids dev`.

| Half | Medicines found | Fully correct | Hard penalties | Stop/hold shown as take | Silent | No output (JSON) |
|---|---|---|---|---|---|---|
| dev | 23/611 | 3/611 | 640 | 4 | 2 | 16 |
| holdout | 41/589 | 7/589 | 619 | 8 | 3 | 15 |

Only the "plain" and "caps_classic" text layouts are read at all; every other
layout is blocked as having no medicine table. Lines from the warning, advice
and follow-up sections are read as medicines (invented: 48 dev, 49 holdout)
because those headings are not known.

### Chunk 26: stop and hold lines (2026-12-14)

"Do not take Tab. X anymore", "STOP Tab. X", "Tab. X - discontinued",
"Tab. X: stopped" and "Hold Tab. X until ..." are read as STOP/HOLD with the
name alone (the hold's condition kept as its note). Any other medicine line
with a stop word outside brackets is not shown as one to take, and is named
for the doctor. Template, PDFs and fixtures unchanged.

| Half | Found | Fully correct | Hard | Stop/hold shown as take | Silent |
|---|---|---|---|---|---|
| dev | 25/611 | 5/611 | 634 | 0 (was 4) | 0 |
| holdout | 43/589 | 12/589 | 610 | 0 (was 8) | 0 |

### Chunk 27: heading names and section ends (2026-12-14)

Test set 2's heading wordings (about 50, e.g. "Take-home medicines", "Rx:",
"[Discharge Rx]", "RED FLAGS", "Revisit", "Lifestyle advice") are known, and
"[Section]" is a heading shape. Under "Stop the following" / "Discontinued
medications" every medicine is STOP; under "Baby's medicines" / "Newborn
advice" every one is the baby's. A one-word heading alone on its line must be
in capitals and never in brackets ("review)" wrapped from a cell is text). A
list line with no form (Tab., Inj. ...) and no dose in a medicine unit is not
read as a medicine ("Sitz bath twice daily"), it is flagged. A taper ending
"then stop" is not a stop. Template, PDFs and fixtures unchanged.

| Half | Found | Fully correct | Hard | Invented | Stop/hold shown as take | Silent |
|---|---|---|---|---|---|---|
| dev | 153/611 (was 25) | 65/611 | 484 | 1 | 0 | 0 |
| holdout | 152/589 (was 43) | 63/589 | 479 | 1 | 0 | 0 |

Plain, caps and short ("loose") text layouts now find 48–55 of each layout's
medicines; dose, frequency and duration errors on them are Chunk 28.

### Chunk 28: list lines and frequency extras (2026-12-14)

One-line medicines: "Rx 1:" items, dotted codes (q.d., b.i.d., p.r.n.),
"10 U", "½ tab", "2 puffs", "1 respule", "x 7D", "x 1 year", "till further
advice", "long term", "(on) empty stomach", a route word before the
frequency ("sublingual"), and a remark after " - " or in brackets after the
days kept as the note. Two doses on one line ("16 units before breakfast and
8 units before dinner") give no dose and are flagged. Template, PDFs and
fixtures unchanged.

| Half | Found | Fully correct | Hard | Dose wrong | Stop/hold shown as take | Silent |
|---|---|---|---|---|---|---|
| dev | 199/611 | 177/611 (was 65) | 414 | 1 | 0 | 0 |
| holdout | 193/589 | 166/589 (was 63) | 398 | 1 | 0 | 0 |

Text list layouts (plain, caps, loose, keyvalue): 178/187 dev and 174/185
holdout found. Still 0: markdown, ASCII and PDF tables (Chunk 29), JSON
(Chunk 30), narrative and scanned (not planned).

### Chunk 29: markdown, ASCII and PDF tables (2026-12-14)

Pipe tables without a number column (rows numbered by the code), ASCII
"+---+" borders, Timing and Remarks columns (also "Qty / When / Food / For /
Notes"), and PDF tables whose labels are a printed row of their own, wrapped
cells joined to their row. A Remarks cell "STOPPED" / "HOLD until ..." is the
medicine's status, "FOR BABY" makes it the baby's; a remark that only
mentions stopping ("stop only on doctor's advice") keeps the medicine, is
shown as written and is flagged. Template, PDFs and fixtures unchanged.

| Half | Found | Fully correct | Hard | Dose wrong | Stop/hold shown as take | Silent |
|---|---|---|---|---|---|---|
| dev | 423/611 | 400/611 (was 177) | 190 | 1 | 0 | 0 |
| holdout | 402/589 | 371/589 (was 166) | 192 | 4 | 0 | 0 |

Markdown, ASCII and PDF tables: 237/237 dev and 217/217 holdout found. Left:
JSON (Chunk 30), narrative and scanned PDFs (not planned).

### Chunk 30: JSON input (2026-12-14)

An EMR export in JSON (`core/emr_json.py`, the set's 3 key schemas) is
written out as a text summary with known headings, then read by the same
code: medicine strings as list lines, medicine objects as a pipe table,
"For baby:" items and `"for": "baby"` objects under the baby heading,
warning signs as the action line and one line per sign. Values are copied as
written; an unknown key keeps its name as a heading, which is flagged.
`cli run` reads `.json` files in a folder (a batch file is still a list).
Also: a dose cell with two doses is shown as written and flagged (this adds
one review note on the template, FAKE0002's "14 UNITS - 0 - 10 UNITS"; its
reading is unchanged); "½-0-0" no longer blocks the dose; a bare "g" no
longer marks a line as a medicine. Our Chunk 20 layouts score as before.

| Half | Found | Fully correct | Hard | Dose wrong | Invented | Stop/hold shown as take | Silent |
|---|---|---|---|---|---|---|---|
| dev | 516/611 | 485/611 | 96 | 1 | 0 | 0 | 0 |
| holdout | 496/589 | 456/589 | 98 | 4 | 1 | 0 | 0 |

## Test set 2: where Phase F ends (2026-12-14)

| | Found | Fully correct | Hard penalties |
|---|---|---|---|
| Baseline (Chunk 25), dev | 23/611 | 3/611 | 640 |
| After Chunk 30, dev | 516/611 | 485/611 | 96 |
| Baseline (Chunk 25), holdout | 41/589 | 7/589 | 619 |
| After Chunk 30, holdout | 496/589 | 456/589 | 98 |

Every layout the code reads finds every medicine (text lists, markdown,
ASCII, PDF tables, JSON). The 188 still missing are the narrative layout (medicines in sentences,
92 of 93) and scanned PDFs (images, 96 of 96): both blocked as "no medicine
table found", never silent. The
holdout half was never read while tuning; it tracks dev within a few points.

### Chunk 31: drug-name safety net (2026-12-14)

`core/drug_names.py`: every line outside the hospital course and diagnosis,
and not given in hospital (IV, IM, stat, infusion, received, given) or an
allergy, is searched for the drug table's brand and generic names. A name not
in the final plan (by itself, its brand or its generic) is named in a review
note with its line. Nothing is added to the plan. The drug table is the test
set's (`testdata/synthetic/reference/drug_table.csv`) until the official one
is released: an assumption, not the official format.

Scores are unchanged (the check only adds review notes). What it adds:

| Half | Medicines dropped | Named drug by drug by the check | False alarms |
|---|---|---|---|
| dev | 95 | 45 (every narrative one) | 0 |
| holdout | 93 | 47 (every narrative one) | 0 |

The rest are scanned PDFs (no text to search). Template, sample PDFs and
fixtures: unchanged, no new notes.

### Chunk 32: medicines written as sentences (2026-12-14)

A medicine-section line that starts like a medicine sentence ("Take Tab. ...",
"Advised D-Vion Drops ...", "Tab. ...", "STOP Tab. ...") is split at each
full stop before a capital (not after "Tab.", "Dr." ...) into one line per
sentence, offsets as printed, and each is read like a list line. A sentence
needs a form in its first words, so "Take Levofloxacin 750 mg ... and keep
Lisinopril 10 mg" (two drugs) stays NOT_READ. Also, for list lines and
sentences: a taper with a second dose ("4 tablets OD x 5 days, then 3
tablets ...") no longer shows its first dose as the dose; none is shown and
the line is flagged. Template, sample PDFs, fixtures and the Chunk 20
layouts: unchanged.

| Half | Found | Fully correct | Hard | Dose wrong | Stop/hold shown as take | Silent |
|---|---|---|---|---|---|---|
| dev | 561/611 (was 516) | 524/611 (was 485) | 51 | 1 | 0 | 0 |
| holdout | 543/589 (was 496) | 495/589 (was 456) | 51 | 4 | 0 | 0 |

Narrative: 45/45 dev, 48/48 holdout found. Frequency left empty (flagged,
not guessed) rose by 6 on dev, all in narrative medicines now read
("1-0-1 after food", tapers). What is still missing: scanned PDFs only.

### Chunk 33: scanned PDFs (OCR) (2026-12-14)

A PDF page with no text and an image is rendered at 300 dpi and read by
Tesseract 5.4 (`--psm 6`, TSV with word confidence); its lines are read like a
text file's. Every medicine read from a scan gets a "check against the scan"
note (naming when a word scored under 85); the document gets one "read from a
scanned page" note; a gap in a medicine list's numbers ("2)" with no "1)") is
named for every layout. `--psm 4` silently lost a line on a tilted scan
(CS-0158); `--psm 6` reads it. Template, sample PDFs and fixtures: unchanged
(no OCR on a page with text, no gap notes).

| Half | Found | Fully correct | Hard | Dose wrong | Invented | Stop/hold shown as take | Silent |
|---|---|---|---|---|---|---|---|
| dev | 608/611 (was 561) | 565/611 (was 524) | 8 | 4 | 1 | 0 | 0 |
| holdout | 587/589 (was 543) | 533/589 (was 495) | 12 | 7 | 3 | 0 | 2 |

Scanned: dev 47/50, holdout 44/46 found. What OCR gets wrong (dev): "ml"
read as "mI"/"mi" (dose left empty, flagged), "INJ" as "IN)" (the medicine is
shown with that name and flagged, so the scorer counts it as dropped plus
invented), a wrapped taper line unread (flagged). Holdout: 2 medicines missed
with no drug-by-drug note (the document's scan note still applies); holdout
details were not read, so they are not tuned for.

### Chunk 36: GLiNER trained as a medicine reader (2026-12-15)

`training/gliner/`: GLiNER medium v2.1 fine-tuned on 20,000 generated examples,
the dev summaries and 13 hand-written letters (`letters.md`), on the RTX 3050
(4 GB: examples cut to 128 words). Labels: take, only if needed, stopped,
held, hospital only, avoid. Scorer: `score.py` (a medicine counts as found
when the first word of its name matches). The rules engine is the extractor
from caresetu_rules_engine.zip (not in the repo), run with no LLM.

Holdout (97 summaries, 589 medicines):

| Reader | Found | Status right | Hospital as take-home | False |
|---|---|---|---|---|
| Med7 (en_core_med7_lg) | 172 | 125 | 181 | 293 |
| GLiNER run 1 (2,500 steps) | 553 | 521 | 16 | 111 |
| GLiNER run 2 (+5,000 steps) | 550 | 531 | 11 | 171 |
| Rules engine (zip)* | 587 | 587 | 0 | 2 |

\* built on these same summaries, so not a fair test.

Fair test: 12 new letters (`test_letters.md`, written after all three were
built; never train on them), 58 medicines, 29 names never in GLiNER's
training text:

| Reader | Found | Status right | Hospital as take-home | False | New names found |
|---|---|---|---|---|---|
| GLiNER run 1 | 58 | 53 | 0 | 1 | 29/29 |
| GLiNER run 2 | 57 | 54 | 0 | 2 | 29/29 |
| Rules engine (zip) | 16 | 12 | 1 | 0 | 8/29 |
| Our pipeline, no AI (Chunk 33) | 0 | 0 | 0 | 0 | 0/29 |

Run 2's extra false marks on holdout are mostly the generic in brackets
marked again ("Sorbitrate 5 (Isosorbide dinitrate)") and OCR junk words on
scanned pages. The test letters share one author with `letters.md`, so the
writing style is not fully new.

### Chunk 37: GLiNER finds, our rules read (2026-12-15)

Code: branch `chunk-37-gliner-reader`, `run --no-llm` on all 200 of test set
2, scored with `score-cs`; finder = GLiNER run 1 (`GLINER_MODEL`).

| Set | Reader | Found | Fully correct | Hard | Invented | Stop/hold as take | Silent |
|---|---|---|---|---|---|---|---|
| holdout | Chunk 33 rules | 587/589 | 533 | 12 | 3 | 0 | 2 |
| holdout | Chunk 37 rules only | 587/589 | 555 | 12 | 3 | 0 | 2 |
| holdout | Chunk 37 + finder, first try | 587/589 | 555 | 72 | 63 | 0 | 2 |
| holdout | Chunk 37 + finder, final | 587/589 | 555 | 14 | 5 | 0 | 2 |
| dev | Chunk 37 rules only | 608/611 | 579 | 8 | 1 | 0 | 0 |
| dev | Chunk 37 + finder, first try | 610/611 | 579 | 52 | 46 | 0 | 0 |
| dev | Chunk 37 + finder, final | 610/611 | 579 | 7 | 1 | 0 | 0 |

Fully correct rose without the finder because of the new frequency wordings
("3 times a day", "morning and night", "1-0-1 after food"). The first finder
run marked patient names, ward injections and OCR junk; fixed on dev only.
Holdout still has 2 more invented than rules only (not looked at).

Letters (12, 58 medicines; used for debugging in this chunk, so no longer a
clean test): 56 found, 53 right status, 0 false (rules only: 0). CS-X001:
13/13 found, 11 right status, 1 false. CS-0201: 5/5, the taper flagged.
CS-X002 (EMR order set, wrapped rows): read badly, see ROADMAP Chunk 37.

### Chunk 38: no medicine silently dropped (2026-12-15)

Code: branch `chunk-38-never-silent`, `run --no-llm` (so no AI look), all 200
of test set 2, `score-cs`; finder = GLiNER run 1.

| Set | Reader | Found | Fully correct | Hard | Invented | Stop/hold as take | Silent |
|---|---|---|---|---|---|---|---|
| holdout | rules only | 587/589 | 555 | 12 | 3 | 0 | 2 |
| holdout | + finder | 587/589 | 555 | 14 | 5 | 0 | 2 |
| dev | rules only | 608/611 | 579 | 8 | 1 | 0 | 0 |
| dev | + finder | 610/611 | 579 | 7 | 1 | 0 | 0 |

Identical to Chunk 37: nothing got worse. New "possible medicine not read"
notes: 2 (rules only) and 1 (finder) in all 200 summaries, after four false
alarms were fixed on dev ("½ tab" and "t.i.d." counted as a second medicine,
"healthy at discharge", OCR junk). The 2 holdout silent are OCR misspellings
("Taxim-0", "DVion"): the medicine is in the plan under a wrong name.

Letters (12) + CS-X001 + CS-X002 + CS-0201, 88 medicines (letters used for
debugging: not a clean test):

| Reader | In the plan | Flagged only | Silent |
|---|---|---|---|
| Chunk 37 + finder | 79 | 4 | 5 |
| Chunk 38 + finder | 83 | 5 | **0** |
| Chunk 38 rules only | 5 | 68 | 15 |

Without GLiNER, 15 letter-style medicines stay silent ("Sevcar 800 two with
each main meal", "Homide — stop", Hinglish): no form word, no digit dose.
Chunk 37's last fix skipped every line tagged diagnosis, so a letter whose
medicine list sat under "Dx:" lost 4 medicines silently; fixed here (a list
line is never excluded by its section).
