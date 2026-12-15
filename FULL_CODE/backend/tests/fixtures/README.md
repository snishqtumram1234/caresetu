# FAKE test fixtures

**These files are FAKE.** The team wrote them by hand for tests. They are not
hackathon data, not gold examples and not clinical advice. Every `.txt` file starts
with a `FAKE` marker line, and every patient name is `FAKE01`, `FAKE02` and so on.
`test_fixtures.py` checks both.

- **Layout** copies the organisers' sample PDFs (`data/Discharge Summary Sample/PA01–PA10`)
  as text extraction shows them: header block, ALL CAPS sections, `C\O` / `I/V`
  shorthand, and the `ADVICE ON DISCHARGE MEDICINE` table (Dose / Frequency /
  Morning / Noon / Evening / Night / Days) at the end.
- **Edge cases** come from the samples and from `docs/spec.pdf` (§3, §5). The
  STOP, HOLD, taper and inhaler cases come only from the spec, because the 10 samples
  have none of them.
- **Drugs and doses** are common and plausible, but no clinician has reviewed them.
- **No expected outputs.** The care-plan format depends on `evaluate.py`, which hasn't
  been released yet. Add expected outputs only after Chunk 0.
- Never copy these into `data/`.
- `simplified_pairs.json` (Chunk 8): 20 advice lines from the synthetic dev
  summaries, each with a hand-written good English + Hindi simplification and
  one bad version the safety checker must catch. Test data only; the Hindi has
  not been checked by a native speaker.

| Edge case | FAKE01 cardiac + diabetes | FAKE02 maternity (LSCS) | FAKE03 respiratory (COPD) |
|---|---|---|---|
| Multi-row discharge table | 7 rows | 6 rows | 6 rows |
| In-hospital-only drugs (hospital course only) | INJ. HEPARIN, NTG INFUSION, INJ. ACTRAPID | INJ ANTI D, I/V ANTIBIOTICS | NEB. DUOLIN, INJ. HYDROCORT, O2 |
| Stopped drug | TAB. GLIMEPIRIDE | | |
| Held drug | | | TAB. DOXOFYLLINE |
| Tapering dose | | | TAB. PREDNISOLONE 40→20→10 MG |
| SOS / PRN | TAB. SORBITRATE | SYP. DUPHALAC (IF CONSTIPATION), TAB DOLO | INH. LEVOLIN |
| Missing frequency | TAB. RAMIPRIL | | |
| Missing duration (Days blank) | | TAB. OROFER XT | |
| Missing dose | | | TAB. MONTELUKAST |
| Inhaler (puffs, not tablets) | | | INH. FORACORT, INH. LEVOLIN |
| Combination strength | TAB. ECOSPRIN AV 75/20 MG | | |
| Comparison text (`>`, `<`) | RBS > 200 / < 70 MG/DL | FEVER > 100 F | SPO2 < 90% |
| Negation that must not flip | DO NOT STOP CLOPIDOGREL…, DO NOT RESTART… | DO NOT APPLY ANYTHING ON WOUND | DO NOT STOP INHALERS… |
| Mother + newborn instructions | | BABY - VITAMIN D3 DROPS, BABY follow-up and warning signs | |
| Follow-up | Fixed date + tests | Fixed date (suture removal) + relative (baby) | Relative ("AFTER 7 DAYS") + test |
