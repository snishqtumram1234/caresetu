# Demo script (5 minutes)

Made-up inputs only: `docs/demo/FAKE97_hard_table.txt` (a hard medicine
table) and `docs/demo/FAKE98_hard_summary.txt` (hard prose). Neither is a real
patient.

## Before you start (10 minutes before)

1. Open `https://caresetu-api.onrender.com/health`. The free Render service
   sleeps: the first call can take about a minute. Wait for `{"status":"ok"}`.
2. Open the website (Vercel address) in one tab per page: `/` (Upload &
   Review), `/score` (Score & demo).
3. Run FAKE97 once, so its LLM answer is cached and the live run is fast.
   Groq allows about 30 summaries a day: do not rehearse more than that.
4. Have a phone ready to scan the QR code.

## 0:00 – 0:30 · The problem

Show FAKE97 as a raw text file. Point at the table: `1-0-1`, `BD PC`,
`OD X 3 DAYS THEN 30MG`, `18U-0-12U`, `ONCE WEEKLY`, `X 5/7`, `SOS S/L`.
"A patient going home cannot read this. A wrong reading is dangerous."

## 0:30 – 1:30 · Upload and read (page 1)

1. Upload `FAKE97_hard_table.txt` and press the button.
2. While it runs: "Code copies the table, so the model can never change a
   dose. The model reads only the sentences: STOP and HOLD, diet, activity."
3. Show the cards: twice daily (morning, night), once a week, every other day,
   18 units in the morning and 12 units at night, keep taking.
4. Show METFORMIN (stop) and RAMIPRIL (hold): found in the hospital-course
   paragraph, not the table.

## 1:30 – 1:50 · The 20-second human review

Open one card flagged for review, fix or confirm it, write the reviewer's name,
and press Publish. "Nothing reaches a patient without a doctor's check."

## 1:50 – 3:00 · Catch a mistake live (page 3, `/score`)

Press "Alter dose (75 mg → 150 mg)", then "Flip Hindi negation". Each shows the
checker's catch. "If the model changes a dose or turns 'do not' into 'do' in
Hindi, the line is retried, then sent to a person. It never reaches the
patient as is."

## 3:00 – 4:15 · The patient sheet

1. "Open patient sheet": the fridge sheet in English, then Hindi.
   Point at the weekly row: words, no daily tick.
2. Switch to "7-day timetable": tick boxes, with the taper changing dose on
   day 4.
3. Press play on the audio (Hindi).
4. Create a share link with a PIN, scan the QR code on the sheet with the
   phone, and enter the PIN.

## 4:15 – 5:00 · Scores

On `/score`: our scorer, built before the official data and `evaluate.py`
were released (assumption: the official scoring will differ).

- Rules only, dev (35 made-up summaries): 151/163 key medicines fully correct.
- Blind holdout (15 never looked at): 69/71 (97.2%), rules only and with Groq.

Close: "Faithful first: nothing added, nothing dropped, the same check in
Hindi."

## If something breaks

- Website says the server is waking up: wait a minute and retry.
- Groq quota used up: the plan still comes out, from the rules only, marked
  for review. Say so; it is the designed fallback.
