# Phase 0 — the official H2 pack (2026-12-16)

Facts read from the pack and `evaluate.py` itself (not assumptions). The pack
sits unchanged at `data/H2/` in the project top folder (gitignored).

- **Input:** 2,000 plain-text summaries (`data/H2/data/summaries.jsonl`), one
  fictional hospital, 5 fixed templates. Medicine headings: `DISCHARGE
  MEDICATIONS:` (box table), `Rx on discharge:` (terse, `1) T. Pan 40 OD`),
  `Medications at Discharge:` (slots `1-0-1`), `ADV ON DISCHARGE -` (bullets),
  `TREATMENT ADVISED ON DISCHARGE:` (narrative). Clean data, no corruption.
  The zip also held 16 duplicate `… (2).txt` files: go by `splits.csv`.
- **Splits:** test 300 (keys hidden), dev 200 (`dev_fact_key.jsonl`),
  unlabelled 1,500. Ours: `testdata/h2/dev_split.json` = 150 tune + 50
  held out (stratified, seed 2026, the 50 gold examples all in tune).
- **Submission:** `submission/H2_predictions.jsonl`, one JSON line per test id:
  `care_plan` (`medicines[*]`: name, dose, frequency, timing, duration,
  how_to_take_plain; `stop_medicines`, `warning_signs`, `diet`, `activity`,
  `follow_ups[*]`: date YYYY-MM-DD, with_whom, purpose), `plain_text_en`,
  `translation` {language_code, text}, `readability` {metric, score}.
  Short fields max 300 characters.
- **Score per summary:** 0.8 × max(0, structured − penalties) + 0.2 × text.
  Structured: recall 0.30, dose 0.20, frequency 0.15, duration 0.10,
  follow-up dates 0.15, stops 0.10. Each dropped / changed-dose / invented
  medicine, wrong stop or invented follow-up date is −1: one zeroes the 80%.
- **Dose:** numbers + unit as in the source, nothing else of that unit; `1 g` =
  `1000 mg`; "2 tablets" for a 500 mg prescription is a doubled dose; half
  tablets need the strength + "½"/"half"; tapers every step; split insulin
  every slot. Names match generic, brand, alias (drug_reference.csv) or a
  difflib ratio ≥ 0.88; a name that also names a non-source drug is invented.
- **Text:** each medicine name with its dose numbers within 200 characters, and
  each follow-up date. More than 50% copied from the source in 4-word runs → 0.
  Translation: ≥ 50% native letters, ≤ 35% Latin words (drug names, units and
  codes excepted), top word ≤ 15%, length 0.4–3× English, ≥ 3 common words.
  Drug names, doses, numbers and dates stay Latin with Western digits.
  −0.25 per drug name that is nowhere in the source.
- **Readability:** reported, not scored. **Official baseline on dev: 0.5198.**
- Gold examples: 50 (all dev), English and Hindi files line up line by line.

---

# Phase 0 audit — CareSetu (HC-02)

Status: PARTIAL. Based only on the 10 organiser samples in
`data/Discharge Summary Sample/` (PA01–PA10). evaluate.py, the abbreviation
glossary, the drug reference table, the 50 gold examples and the 2,000 summaries
have not been released. Nothing below is a rule from evaluate.py. Chunk 0 stays
open until they arrive.

## 1. Input format (what the samples prove)
- Digital, text-based PDFs, 2–4 pages each. No embedded images on any page, so no
  OCR is needed for these 10. Fonts: Tahoma, Tahoma Bold, Arial (embedded).
- Producers: "Powered By Crystal" / Crystal Reports (PA02, PA04–PA07) and PDFium
  (PA01, PA03, PA08–PA10). Same visual template in all 10.
- Text is ALL CAPS, with many extra spaces (justified text) and many typos.
- Patient identity is replaced by the file id (Patient Name: PA01…). Address,
  IPD No., Mob No., Ward, Room, Doctor are blank (PA07 has a UHID "3991/24").
- Header fields present: Age / Sex, Admission Date + time, Discharge Date + time
  (dd/mm/yyyy hh:mm), Department.
- These look like real de-identified hospital records, not the "synthetic"
  summaries the problem statement describes. Unknown whether the 2,000 share
  this format (open question Q1).

## 2. Section structure
One fixed template; headings appear in this order when present (order never varied):

| # | Heading (verbatim) | Spec section tag (proposal, not built) |
|---|---|---|
| 1 | ICD CODE : | (meta) |
| 2 | FINAL DIAGNOSIS : | DIAGNOSIS |
| 3 | CHIEF COMPLAINTS & REASON FOR ADMISIION : (template typo) | — |
| 4 | HISTORY : | — |
| 5 | LOCAL EXAMINATION : | — |
| 6 | HOSPITAL COURSE & TREATMENT GIVEN : | HOSPITAL_COURSE |
| 7 | SURGERY DETAILS : | HOSPITAL_COURSE |
| 8 | CONDITION AT DISCHARGE : | — |
| 9 | ADVISE ON DISCHARGE : | DIET_ACTIVITY (mixed content, see §4) |
| 10 | FOLLOW UP DETAIL : | FOLLOW_UP |
| 11 | WHEN AND HOW TO OBTAIN EMERGENCY CARE : | WARNING_SIGNS |
| 12 | INVESTIGATION : (lab dump, dated "( yyyy-mm-dd )") | — |
| 13 | ADVICE ON DISCHARGE MEDICINE (table, always on the last page) | DISCHARGE_MEDS |

Missing sections: ICD CODE absent in PA05; SURGERY DETAILS absent in PA03, PA05, PA09;
FOLLOW UP DETAIL absent in PA03, PA05; INVESTIGATION absent in PA07; medicine table
absent in PA08. Sections can be present but empty ("." / "NA" / "NAD").
Every page repeats the title line ("Discharge Summary", or "Reff Summary" in PA08)
and later pages carry a stray "Doctor Incharge" line. PA10 has footers
"Page 1 of 4 … Page 3 of 4" but the file has only 3 pages.

Medicine table columns: Sr no. | drug name (form prefix inside the name) | Dose |
Frequency | Morning | Noon | Evening | Night (Yes/No) | Days. No ruling lines.

## 3. Domain per file
"Closest" is a filing guess for test coverage only, not a clinical judgement.

| File | Department | Final diagnosis (verbatim) | Domain |
|---|---|---|---|
| PA01 | General Surgery | RIGHT GLUTEAL ABSCESS (I&D under spinal; patient 10 y) | post-op |
| PA02 | Internal Medicine | DENGUE FEVER | unclear |
| PA03 | Internal Medicine | ACCELERATED HYPERTENSION (+ knee pain, ortho/ophthal consults) | unclear (closest: cardiac) |
| PA04 | Urology | BPH /UTI | unclear |
| PA05 | General Medicine | DENGUE IGG WEAKLY + (discharged on request) | unclear |
| PA06 | Gynaecology & Obstetrics | G3P2 L2 … SPONTANEOUS LABOR (NVD + episiotomy) | maternity |
| PA07 | Gynaecology & Obstetrics | … PREV. LSCS / RH NEGATIVE, elective LSCS | maternity (also post-op) |
| PA08 | Internal Medicine | RIGHT MCA INFARCT WITH LEFT HEMIPARESIS (referral, not discharge) | unclear |
| PA09 | Pulmonary Medicine | RIGHT PNEUMOTHORAX (ICD tube) | respiratory |
| PA10 | Internal Medicine | ACUTE ON CKD / UROSEPSIS (K/C/O HTN/T2DM/CKD) | unclear (has T2DM) |

Clear: post-op 1, maternity 2, respiratory 1. No clear diabetes or cardiac case.
5 of 10 are unclear, so the samples do not cover the 5 domains.

## 4. Edge cases found (file + section as evidence)

### 4.1 Medicine table
- **Wrapped cell shifts later rows (see §5):** PA01 row 2 frequency "ONCE A DAY
  BEFORE / B"; PA10 row 3 "TWICE A DAY WITH / MEA". Both cells are cut off
  ("B", "MEA"). Do not complete them.
- **Empty dose:** PA02 rows 1–4, 6, 7; PA04 rows 2–5; PA06 rows 2–4.
- **Dose "0":** PA02 r5 TAB CHYMORAL FORTE; PA04 r1 TAB PANTOP, r6 FERONEM; PA06 r1 AUGMENTIN DUO.
- **Empty frequency:** PA02 r1 PCM, r2 TAB BOOSTBOON, r7 Q CHAMP LC; PA04 r1–r5.
- **Rows with no dose, no frequency, all slots No, Days 0:** PA02 r1 PCM, r2 TAB
  BOOSTBOON; PA04 r2 SYP ALKACIP, r3 PCM, r4 TAB SILDOSIN, r5 TAB. URISPAS (r1 has
  dose "0"). Meaning unknown (stopped? not given? continue?) → open question Q8.
- **Row with only slot + days:** PA02 r7 Q CHAMP LC (Morning Yes, 7 days, no dose/frequency).
- **SOS / PRN:** PA02 r3 TAB DOLO "SOS"; PA05 r2 TAB DOLO "IF NEEDED"; PA03 r6
  ABROXOL "AS PER NEED" (Days 10); PA07 r5 SYP. DUPHALAC "IF CONSTIPATION"
  (Night Yes), r6 TAB DOLO "IF REQUIRE"; PA09 r3 EMESET, r4 TAB ULTRACET "AS PER
  NEED" (Days 5); PA10 "AT NIGHT {SOS}" (row 5 or 6 depending on §5).
- **PRN with Days 0 vs Days > 0:** both occur (PA05 r2 = 0, PA09 r3 = 5).
- **Frequency spellings:** "ONCE A DAY", "ONCE  A DAY", "ONCE A DAILY", "TWICE A
  DAY", "TWICE A DAILY", "TWICE ADAY", "THRICE A DAY", "AT NIGHT", "BEFORE
  BREAKFAST" (timing as frequency, PA03 r8). No OD/BD/TDS codes in the table.
- **Dose without unit / ambiguous:** PA03 r5 CEFUROXIME "40/5"; PA09 r1 CEFODEM XT
  "200/125"; PA03 r4 CIPLOX D EAR DROPS "L/A"; PA07 r5 "2 TSF"; "HALF TAB"
  (PA01); "2 TABS" (PA05).
- **Form mismatch:** PA03 r8 "TAB. SUPRADYN" with dose "1 CAP".
- **Non-oral forms:** ear drops (PA03 r4), syrups (PA04 r2, PA07 r5, PA10 r5 15ML).
  No inhaler, insulin or eye drops in the samples.
- **Brand names dominate** (AUGMENTIN, LANZOL JUNIOR, ZERODOL SP, DOLO, PANTOP,
  CEFTUM, CARIPILL, ALLEGRA…); few generics (PCM, TAMSULOSIN, LINAGLIPTIN,
  CEFUROXIME, N ACETYL CYSTEINE). The drug table is needed to map them.
- **Form prefix varies:** "TAB.", "TAB", "CAP.", "SYP.", "SYP", "SYRUP", none, "Q".
- **Frequency-like tokens inside brand names:** "TAB. LIVGEN OD" (PA10) contains
  "OD"; also SP, XP, XT, DSR, DUO, FORTE, D, DP. A regex for "OD" must not fire here.
- **Possible misspellings, not to be corrected by us:** "ABROXOL" (PA03),
  "LEVOCETRIZINE" (PA02).
- **Slots vs frequency text:** after the §5 correction every row with both filled
  agrees on count (e.g. THRICE A DAY = M+E+N in PA03 r4, M+Noon+E in PA06 r2).
  PA02 r6 FOLVITE and PA03 r2 SHELCAL JOINTS are "ONCE A DAY" at Noon.

### 4.2 Medicines outside the table (in-hospital only — must not enter the plan)
- PA01 hospital course: "I\V FLUIDS WITH I\V ANTIBIOTICS ,PPI,ANALGESICS".
- PA03 hospital course: "NTG INFUSION WAS STARTED AND TAPPERED" (in-hospital taper).
- PA07 hospital course: "INJ ANTI D 300MG I/M GIVEN POST OPERATIVELY"; surgery
  details: "T.MISOPROST 600MG P/R INSERTED".
- PA08 hospital course: INJ. MANNITOL, INJ. CITICOLIN, TAB. AVAS, TAB. ECOSPRIN,
  INJ./INF. CARDARONE, "PT. WAS PUT ON TAB. CARDARONE 200MG (TWICE A DAY)", INJ.
  EPTOIN, INFUSION KCL, INF. ATRACIL. PA08 has no discharge medicine table.
- PA10 hospital course: INJ. MEROPENAM 1GM, INJ. FERIINZECT.
- PA02, PA04, PA05, PA06, PA09: generic "I/V FLUIDS / I/V ANTIBIOTICS / PPI…".

### 4.3 Not found in the samples
No explicit STOP / HOLD / DISCONTINUE of a medicine; no discharge taper; no
insulin; no inhaler/nebuliser; no baby medicines. The spec's med_action values
STOP / HOLD and taper_phases are untested by real data so far.

### 4.4 Mother + baby
- PA06: baby time of birth, sex, weight in hospital course; APGAR in surgery details.
- PA07: mother B NEGATIVE / baby B POSITIVE; baby sex, date, time, weight;
  advice "EXCLUSIVE BREAST FEEDING FOR 6 MONTHS" (concerns mother and baby).
No separate baby section or baby instructions beyond that.

### 4.5 Advice / warning signs / follow-up
- Unclear abbreviation as advice: PA01 "ASD DAILY" → Q10.
- Non-drug instructions with frequency: PA03 "ICE PACK TWICE A DAY", "CREPE
  BANDAGE 6 INCH ON LEFT KNEE".
- Vague references: PA06 "SITZ BATH AS ADVISED".
- Duration notation: PA07 "ABSTINENCE/CONTRACEPTION X6 WEEKS".
- Negated lists: PA07 "AVOID COUGH,CONSTIPATION,LIFTING HEAVY WEIGHT"; PA06
  "AVOID SQUATTING POSITION"; PA05 "AVOID EXERTION".
- Not an instruction: PA09 advice "PLEURAL FLUID REPORTS PENDING".
- Open-ended warning lists: PA06 "… POST OP FEVER ETC....", PA07 "… ETC.....".
- Abbreviations in warnings: PA02 "SOB".
- Follow-up relative: PA01 "AFTER 5 DAYS TO GENERAL SURGERY OPD", PA04, PA06
  "AFTER 1 WEEK IN OPD", PA09 "AFTER 7 DAYS … WITH PENDING REPORTS"; with tests:
  PA10 "WITH CBC/RFT/URINE R/E".
- Follow-up absolute: PA02 "MONDAY 06/10/25"; PA07 "ON 15/1/24" — earlier than
  the admission date 08/11/2024. Copy as written; flag, never "fix".
- Empty advice / follow-up / warnings: PA08 (all "."); follow-up missing in PA03, PA05.

### 4.6 Document-level oddities
- PA08 is a referral to a higher centre (title "Reff Summary"), patient intubated.
- PA05 discharged on request against advice ("PATIENT REQUIRE FURTHER STAY").
- PA06 date conflict: hospital course "NVD DONE ON 01/10/25", surgery details
  "DONE ON 07/10/25", admission 06/10/2025.
- PA10 footer says 4 pages, file has 3.
- Date formats: dd/mm/yyyy, dd/mm/yy, d/m/yy, d/m/yyyy, yyyy-mm-dd, "7TH MAY, 2024".
- Backslash used as slash in PA01 (C\O, H\O, N\H\O, I\V, B\L A\E, 100\60MMHG).
- Hindi word in Latin script: PA03 "GHABRAHAT".
- Typos (sample): ADMISIION, PERSISTANT, EXAMINTAION, FOLOW UP, CONSERVATEVILY,
  MICTURATION, PROTATOMEGALY, HEMATUIRIA, TAPPERED, TSERILE, RESPOMDED, HOUS,
  TACHEPONEA, REFFUSAL, PFANNESTIAL, SEPERATED, ACHEIVED, "BL.UR VISION", CHESTPAIN.

## 5. Table extraction finding (implication for Chunk 3)
1. **pypdf `extract_text`** returns the table column by column (all names, then
   Days, then each Yes/No column, then frequencies, then doses) because that is the
   content-stream order. Empty cells are simply missing, so rows cannot be rebuilt
   when any cell is blank (PA02: 7 rows, 4 frequency strings). Unusable alone.
2. **PyMuPDF `find_tables`**: strategy "lines" finds no columns (the table has no
   ruling lines) and returns the whole table as one cell; strategy "text" splits
   words into nonsense cells. Unusable.
3. **PyMuPDF line bboxes (`get_text("dict")`)** give exact x/y per cell line.
   Columns sit at fixed x (name 84.5, Dose 250.5, Frequency 294.5, Morning 385.2,
   Noon 430.2, Evening 467.8, Night 517.0, Days 558.2) and rows at a ~10.8 pt pitch
   anchored by the Sr-no. column. This keeps empty cells in the right row.
4. **But the PDF's own layout is shifted.** When a Frequency cell wraps to a second
   line, the report generator does not grow the row: every later frequency is drawn
   one row too low and one extra line appears below the last row.
   - PA01: drawn at row 3 is "B"; row 4 TAMSULOSIN shows "TWICE A DAY" with only
     Morning = Yes; row 5 DROTIN shows "ONCE A DAY" with Morning + Night = Yes;
     an orphan "TWICE A DAY" sits below row 5.
   - PA10: row 4 TAB. PAN shows "MEA"; row 6 LINAGLIPTIN shows "AT NIGHT {SOS}"
     with Morning = Yes; orphan "ONCE A DAY" below row 6.
   Reading the wrapped line as a continuation and moving later frequencies up one
   row makes frequency agree with the Yes/No slot count in every row of both
   tables (PA01 5/5, PA10 4/4 for rows 3–6). The drawn positions disagree in 2
   PA01 rows (TAMSULOSIN, DROTIN) and 1 PA10 row (LINAGLIPTIN), and leave 1 row
   in each with only a fragment ("B", "MEA"). In both cases the wrapped line
   ends with a trailing space ("BEFORE ", "WITH ").
   This means a purely geometric extractor (find_tables, pdfplumber, or sorted
   text) reproduces the visual error. pdfplumber was not tested but works from the
   same positions, so it is expected to behave the same.
5. **Implication for Chunk 3 (proposal, to decide in Chunk 3):** read cells from
   PyMuPDF line bboxes, assign by Sr-no. rows; detect overflow (more Frequency
   lines than rows, or a line below the last row); when overflow happens, record
   both readings and mark every row from the wrapped one down as layout-uncertain
   for review; cross-check frequency text against the Yes/No slots as a separate
   safety signal. Never complete a cut-off cell ("B", "MEA"). Test fixtures: PA01
   and PA10 (overflow), PA02 and PA04 (empty cells), PA08 (no table).

## 6. Open questions / blocked
Blocked on evaluate.py (not released):
- Q2 Frequency string matching: "once daily" vs "OD" vs "once daily (OD)"; and how
  source forms like "ONCE A DAILY", "TWICE ADAY", "AT NIGHT", "BEFORE BREAKFAST" are scored.
- Q3 Drug-name matching EN and HI: brand vs generic; Latin script vs Devanagari vs
  bilingual "एस्पिरिन (Aspirin)".
- Q4 Unstated dose: `null` vs "1 tablet". Also how blank and "0" dose cells count.
- Q5 Is readability scored inside evaluate.py or reported separately?
- Q6 Input/output file format and field names evaluate.py expects; does it read
  the PDF itself or our extracted text?
- Q7 Are in-hospital medicines (hospital course) expected to be excluded? Are
  table rows with Days 0 / all slots No expected in the output?
Blocked on other missing files:
- Q1 Are the 2,000 summaries in this same PDF template (or txt/json, scans)?
  These samples look real, the PS says synthetic.
- Glossary: format unknown, not released. Drug table: format unknown, not released.
- Gold examples (50): not released → no dev/holdout split; `data/gold_split.json`
  NOT created.
Clinical meaning we must not guess (ask organisers / glossary):
- Q8 Meaning of table rows with no dose, no frequency, all No, Days 0 (PA02, PA04).
- Q9 Meaning of dose "0" (PA02, PA04, PA06).
- Q10 "ASD DAILY" (PA01 advice); "L/A" (PA03 ear-drop dose); "TSF" (PA07);
  "40/5" (PA03), "200/125" (PA09) units; "Q" prefix (PA02 "Q CHAMP LC").
- Q11 Cut-off cells "ONCE A DAY BEFORE B" (PA01) and "TWICE A DAY WITH MEA"
  (PA10): is the source text really truncated in the 2,000 too?
- Q12 PA08 (referral, no medicine table): what output does evaluate.py expect?
- Q13 PA07 follow-up date 15/1/24 before admission; PA06 delivery date conflict:
  copy as written + flag?
For the organisers:
- Q14 Are pre-built, data-agnostic assets (Hindi phrase bank, fridge-sheet
  layout, mutation tests) allowed before the hackathon starts?
