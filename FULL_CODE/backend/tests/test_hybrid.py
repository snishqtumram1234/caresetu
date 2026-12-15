import json
from pathlib import Path

import pytest

from caresetu.core.hybrid import build_leftover_prompt, hybrid
from caresetu.core.ingest import ingest_file, ingest_text
from caresetu.core.rules import parse_frequency, table_medicines
from caresetu.core.schema import Frequency, MedAction, Subject

# The 10 sample PDFs live in the top-level data/ folder, which is gitignored
# (hackathon files stay out of the zip): these tests skip without it.
SAMPLES = Path(__file__).resolve().parents[3] / "data" / "Discharge Summary Sample"
needs_samples = pytest.mark.skipif(not SAMPLES.exists(), reason="data/ not present")

SUMMARY = """HOSPITAL COURSE & TREATMENT GIVEN :
TAB. GLIMEPIRIDE 1MG WAS STOPPED DUE TO LOW SUGAR.

ADVISE ON DISCHARGE :
- DO NOT SMOKE.

FOLLOW UP DETAIL :
REVIEW AFTER 7 DAYS IN CARDIOLOGY OPD.

WHEN AND HOW TO OBTAIN EMERGENCY CARE :
PLEASE LOOK FOR FOLLOWING SIGNS & SYMPTOMS LIKE
- CHEST PAIN
- RBS < 70 MG/DL

INVESTIGATION :
TROP I POSITIVE

ADVICE ON DISCHARGE MEDICINE :
S.NO | MEDICINE | DOSE | FREQUENCY | MORNING | NOON | EVENING | NIGHT | DAYS
1 | TAB. DOLO 650 | 1 TAB | SOS (IF FEVER > 100 F) | NO | NO | NO | NO | 0
2 | TAB. PAN 40 | 1 TAB | OD (BEFORE BREAKFAST) | YES | NO | NO | NO | 15
"""


def block_id(text: str, needle: str) -> str:
    return next(b.clause_id for b in ingest_text(text).blocks if needle in b.raw_text)


def reply(**parts: object) -> str:
    empty: dict[str, object] = {
        "row_notes": [],
        "other_medicines": [],
        "warning_signs": [],
        "diet_activity": [],
        "follow_ups": [],
    }
    return json.dumps(empty | parts)


@pytest.mark.parametrize(
    ("text", "code", "timing", "prn"),
    [
        ("OD", Frequency.OD, None, False),
        ("ONCE A DAILY", Frequency.OD, None, False),
        ("TWICE ADAY", Frequency.BD, None, False),
        ("THRICE A DAY", Frequency.TDS, None, False),
        ("AT NIGHT", Frequency.HS, None, False),
        ("QID", Frequency.QID, None, False),
        ("BD (AFTER FOOD)", Frequency.BD, "AFTER FOOD", False),
        ("TWICE A DAY AFTER MEAL", Frequency.BD, "AFTER MEAL", False),
        ("BEFORE BREAKFAST", None, "BEFORE BREAKFAST", False),
        ("SOS (IF PAIN)", Frequency.SOS, None, True),
        ("AS PER NEED", Frequency.SOS, None, True),
        ("IF REQUIRE", Frequency.SOS, None, True),
        ("IF CONSTIPATION", Frequency.SOS, None, True),
        ("AT NIGHT {SOS}", Frequency.SOS, None, True),
        # Chunk 37: letter and Hinglish wordings
        ("4 TIMES A DAY", Frequency.QID, None, False),
        ("3 TIMES A DAY", Frequency.TDS, None, False),
        ("2 TIMES A DAY", Frequency.BD, None, False),
        ("MORNING AND NIGHT", Frequency.BD, "Morning, Night", False),
        ("RAAT KO", Frequency.HS, None, False),
        ("SUBAH", Frequency.OD, "Morning", False),
        ("EVERY 2 HOURS", None, None, False),  # an interval: shown as written
        ("EVERY MORNING", Frequency.OD, "Morning", False),
        ("MORNING AND NIGHT AFTER FOOD", Frequency.BD, "Morning, Night, AFTER FOOD", False),
        ("1-0-1 BEFORE FOOD", Frequency.BD, "Morning, Night, BEFORE FOOD", False),
        # cut off or unknown: never guessed
        ("TWICE A DAY WITH MEA", None, None, False),
        ("MEA", None, None, False),
        ("B", None, None, False),
        (None, None, None, False),
    ],
)
def test_parse_frequency(
    text: str | None, code: Frequency | None, timing: str | None, prn: bool
) -> None:
    parsed = parse_frequency(text)
    assert (parsed.code, parsed.timing, parsed.prn) == (code, timing, prn)


def test_table_rows_are_copied_from_cells() -> None:
    meds, review = table_medicines(ingest_text(SUMMARY))
    dolo, pan = meds
    assert dolo.med_action == MedAction.PRN_SOS
    assert dolo.conditional_note == "IF FEVER > 100 F"
    assert (dolo.duration_days, dolo.duration_text) == (None, "0")
    assert (pan.drug_name_source, pan.dose_quantity) == ("TAB. PAN 40", "1 TAB")
    assert (pan.frequency_code, pan.duration_days) == (Frequency.OD, 15)
    assert pan.timing == "BEFORE BREAKFAST, Morning"
    assert pan.dose_form == "tablet"
    assert pan.med_action == MedAction.START
    assert review == []


@needs_samples
def test_empty_and_zero_cells_stay_null() -> None:
    meds, _ = table_medicines(ingest_file(SAMPLES / "PA02.pdf"))
    pcm = meds[0]
    assert (pcm.dose_quantity, pcm.frequency_code, pcm.duration_days) == (
        None,
        None,
        None,
    )
    assert meds[4].dose_quantity is None  # printed as "0"


@needs_samples
def test_shifted_rows_keep_only_what_both_readings_agree_on() -> None:
    meds, review = table_medicines(ingest_file(SAMPLES / "PA01.pdf"))
    assert [m.frequency_code for m in meds] == [Frequency.BD, None, None, None, None]
    assert [m.dose_quantity for m in meds][1:3] == ["1 TAB.", "HALF TAB"]
    assert any("TAB. TAMSULOSIN" in r for r in review)


def test_no_llm_keeps_the_rules_and_asks_for_review() -> None:
    plan, review = hybrid(ingest_text(SUMMARY), None)
    assert [m.drug_name_source for m in plan.medicines] == [
        "TAB. DOLO 650",
        "TAB. PAN 40",
    ]
    assert [w.trigger_condition for w in plan.warning_signs] == [
        "CHEST PAIN",
        "RBS < 70 MG/DL",
    ]
    assert plan.follow_ups[0].when_text == "AFTER 7 DAYS"
    assert plan.diet_activity == []
    assert any("STOP" in r for r in review)


def test_llm_adds_the_leftovers() -> None:
    stop = block_id(SUMMARY, "WAS STOPPED")
    smoke = block_id(SUMMARY, "SMOKE")
    text = reply(
        other_medicines=[
            {
                "clause_id": stop,
                "raw_quote": "TAB. GLIMEPIRIDE 1MG WAS STOPPED",
                "name": "TAB. GLIMEPIRIDE 1MG",
                "med_action": "STOP",
                "patient_subject": "PATIENT",
            }
        ],
        diet_activity=[
            {
                "clause_id": smoke,
                "raw_quote": "DO NOT SMOKE",
                "category": "OTHER",
                "polarity": "AVOID",
                "instruction": "Do not smoke",
            }
        ],
    )
    plan, review = hybrid(ingest_text(SUMMARY), lambda _: text)
    assert [(m.drug_name_source, m.med_action) for m in plan.medicines][-1] == (
        "TAB. GLIMEPIRIDE 1MG",
        MedAction.STOP,
    )
    assert plan.diet_activity[0].instruction == "Do not smoke"
    assert review == []


def test_llm_cannot_change_dose_or_drop_the_sos_label() -> None:
    row = block_id(SUMMARY, "TAB. DOLO")
    note = {"clause_id": row, "med_action": "START", "patient_subject": "MOTHER"}
    plan, _ = hybrid(ingest_text(SUMMARY), lambda _: reply(row_notes=[note]))
    dolo = plan.medicines[0]
    assert dolo.med_action == MedAction.PRN_SOS
    assert dolo.dose_quantity == "1 TAB"
    assert dolo.patient_subject == Subject.MOTHER


def test_stop_in_text_beats_the_table_and_is_flagged() -> None:
    row = block_id(SUMMARY, "TAB. PAN 40")
    note = {"clause_id": row, "med_action": "STOP", "patient_subject": "PATIENT"}
    plan, review = hybrid(ingest_text(SUMMARY), lambda _: reply(row_notes=[note]))
    assert plan.medicines[1].med_action == MedAction.STOP
    assert any("TAB. PAN 40" in r for r in review)


def test_bad_reply_twice_falls_back_to_rules() -> None:
    calls: list[str] = []

    def bad(prompt: str) -> str:
        calls.append(prompt)
        return "not json"

    plan, review = hybrid(ingest_text(SUMMARY), bad)
    assert len(calls) == 2
    assert len(plan.medicines) == 2
    assert review


def test_leftover_prompt_is_small_and_skips_lab_results() -> None:
    prompt = build_leftover_prompt(ingest_text(SUMMARY))
    assert "WAS STOPPED" in prompt
    assert "TROP I POSITIVE" not in prompt
    assert "name: TAB. PAN 40" in prompt


def test_stop_note_on_a_text_block_says_a_medicine_may_be_missing() -> None:
    """FAKE0001: the LLM put a STOP medicine from the text in row_notes, so it
    was dropped with a vague note. It must stay loud for the reviewer."""
    text = block_id(SUMMARY, "WAS STOPPED")
    note = {"clause_id": text, "med_action": "STOP", "patient_subject": "PATIENT"}
    plan, review = hybrid(ingest_text(SUMMARY), lambda _: reply(row_notes=[note]))
    assert len(plan.medicines) == 2
    assert any("medicine may be missing" in r and text in r for r in review)


def test_prompt_says_text_medicines_never_go_in_row_notes() -> None:
    prompt = build_leftover_prompt(ingest_text(SUMMARY))
    assert "never in row_notes" in prompt


def test_clause_id_without_its_cl_prefix_is_matched() -> None:
    """FAKE0001: the model wrote "017" for CL017, and the whole reply was lost."""
    stop = block_id(SUMMARY, "WAS STOPPED")
    med = {
        "clause_id": stop.removeprefix("CL"),
        "raw_quote": "TAB. GLIMEPIRIDE 1MG WAS STOPPED",
        "name": "TAB. GLIMEPIRIDE 1MG",
        "med_action": "STOP",
        "patient_subject": "PATIENT",
    }
    plan, review = hybrid(ingest_text(SUMMARY), lambda _: reply(other_medicines=[med]))
    stopped = plan.medicines[-1]
    assert (stopped.drug_name_source, stopped.clause_id) == (
        "TAB. GLIMEPIRIDE 1MG",
        stop,
    )
    assert review == []


def test_an_unknown_clause_id_is_still_refused() -> None:
    med = {
        "clause_id": "999",
        "raw_quote": "X",
        "name": "TAB. X",
        "med_action": "STOP",
        "patient_subject": "PATIENT",
    }
    plan, review = hybrid(ingest_text(SUMMARY), lambda _: reply(other_medicines=[med]))
    assert len(plan.medicines) == 2 and review


ADVICE = """ADVISE ON DISCHARGE :
- DO NOT TAKE ASPIRIN OR BRUFEN PAINKILLERS
- STOP TAB. ECOSPRIN AND AVOID OILY FOOD
"""


def _stop(clause: str, quote: str, name: str) -> dict[str, str]:
    return {
        "clause_id": clause,
        "raw_quote": quote,
        "name": name,
        "med_action": "STOP",
        "patient_subject": "PATIENT",
    }


def _avoid(clause: str, quote: str) -> dict[str, str]:
    return {
        "clause_id": clause,
        "raw_quote": quote,
        "category": "OTHER",
        "polarity": "AVOID",
        "instruction": quote,
    }


def test_do_not_take_advice_stays_advice_not_a_stopped_medicine() -> None:
    """FAKE0033: the model gave "DO NOT TAKE ASPIRIN OR BRUFEN PAINKILLERS" as
    an AVOID advice line AND as two STOP medicines. The advice line carries the
    instruction; the duplicate medicines are dropped."""
    cl = block_id(ADVICE, "ASPIRIN")
    quote = "DO NOT TAKE ASPIRIN OR BRUFEN PAINKILLERS"
    text = reply(
        other_medicines=[
            _stop(cl, quote, "ASPIRIN"),
            _stop(cl, quote, "BRUFEN PAINKILLERS"),
        ],
        diet_activity=[_avoid(cl, quote)],
    )
    plan, _ = hybrid(ingest_text(ADVICE), lambda _: text)
    assert plan.medicines == []
    assert [d.raw_quote for d in plan.diet_activity] == [quote]


def test_a_real_stop_next_to_advice_is_kept() -> None:
    cl = block_id(ADVICE, "ECOSPRIN")
    text = reply(
        other_medicines=[
            _stop(cl, "STOP TAB. ECOSPRIN", "TAB. ECOSPRIN"),
        ],
        diet_activity=[_avoid(cl, "STOP TAB. ECOSPRIN AND AVOID OILY FOOD")],
    )
    plan, _ = hybrid(ingest_text(ADVICE), lambda _: text)
    assert [(m.drug_name_source, m.med_action) for m in plan.medicines] == [
        ("TAB. ECOSPRIN", MedAction.STOP)
    ]


def test_do_not_take_without_an_advice_line_is_kept_as_a_stop() -> None:
    """Without the advice line the medicine entry is the only place the
    instruction lives: never drop it."""
    cl = block_id(ADVICE, "ASPIRIN")
    quote = "DO NOT TAKE ASPIRIN OR BRUFEN PAINKILLERS"
    text = reply(other_medicines=[_stop(cl, quote, "ASPIRIN")])
    plan, _ = hybrid(ingest_text(ADVICE), lambda _: text)
    assert [m.drug_name_source for m in plan.medicines] == ["ASPIRIN"]


# A layout our reader does not know (headings between dashed lines, a table
# aligned with spaces): no table rows are found.
# Medicines in a sentence: no shape the code reads (Chunk 22 reads tables and
# lists, not prose).
NO_TABLE = """DISCHARGE MEDICATIONS
------------------------------------------
Take Levofloxacin 750 mg once daily for 2 more days and keep Lisinopril 10 mg
on hold until review.
"""


def test_no_medicine_table_is_said_loudly() -> None:
    """Zero table medicines must never pass quietly: the plan may have none."""
    for llm in (None, lambda _: reply()):
        plan, review = hybrid(ingest_text(NO_TABLE), llm)
        assert plan.medicines == []
        assert [r for r in review if r.startswith("no medicine table found")]


def test_a_found_table_raises_no_such_note() -> None:
    _, review = hybrid(ingest_text(SUMMARY), None)
    assert not [r for r in review if r.startswith("no medicine table found")]
