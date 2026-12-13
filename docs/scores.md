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
