# Scores

Our own scorer (`backend/caresetu/score.py`) against the synthetic answer keys.
**Not** the official score: `evaluate.py` is not released.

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
