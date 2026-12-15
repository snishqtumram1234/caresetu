"""Chunk 38: no medicine is silently dropped.

A line shaped like a medicine that no reader turned into one is looked at again
(GLiNER on the line alone, then with its neighbours, then the AI), and if still
nothing is read it is named for a person. Lines given in hospital are listed
as excluded, with the reason, never flagged and never dropped unseen.
"""

import json

import pytest

from caresetu.core.finder import HELD, IF_NEEDED, TAKE, Finder, Mark
from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import ingest_text
from caresetu.core.net import MISSED, excluded_lines, medicine_shaped
from caresetu.core.report import read_report
from caresetu.core.schema import MedAction


@pytest.mark.parametrize(
    "line",
    [
        "Sodamint 500 mg - 1 tab three times a day after food",
        "c) Tab. Cilacar 10 (cilnidipine) - one tablet every morning",
        "WEEK 1 (16/12 - 22/12) 30 MG = 3 TABS ONCE DAILY AFTER BREAKFAST",
        "2042 TIOTROPIUM 18 MCG INH 1 CAP OD (AM) LONG TERM",
        "Uprise-D3 60K sachet - one sachet in a glass of milk every Sunday",
        "4) T. ROSUFIT 10 - 0-0-1",
        "H-02  ON HOLD       ATENOLOL 25 / ATEN 25    NOT IN COPD FLARE;",
    ],
)
def test_lines_shaped_like_a_medicine(line: str) -> None:
    assert medicine_shaped(line)


@pytest.mark.parametrize(
    "line",
    [
        "Calcium 9.2 mg/dl, Potassium 5.4 mmol/L",
        "AGE/SEX: 58Y/M WT: 51 KG",
        "Review after 1 week with FBS and PPBS reports",
        "Fever above 101 F for more than 2 days - come to casualty",
        "Now: SpO2 90-91% on O2 1 L/min, 86% RA at rest, walks 40 m.",
        "Drink 2 litres of water a day and walk 10 minutes twice a day",
        "Continue walking 30 minutes daily; stop smoking",
    ],
)
def test_lines_not_shaped_like_a_medicine(line: str) -> None:
    assert not medicine_shaped(line)


def missed_notes(review: list[str]) -> list[str]:
    return [n for n in review if MISSED in n]


LETTER = (
    "Dear Doctor,\n"
    "She is better and goes home today.\n"
    "Please give Sodamint 500 mg 1 tab three times a day after food.\n"
    "Kindly review her in two weeks.\n"
)


def test_a_medicine_no_reader_found_is_named_for_a_person() -> None:
    plan, review = hybrid(ingest_text(LETTER), None)
    assert plan.medicines == []
    assert any("Sodamint" in n for n in missed_notes(review))


def test_a_read_medicine_is_not_named_again() -> None:
    plan, review = hybrid(
        ingest_text("Discharge medicines:\n1. Tab. Ecosprin 75 1 tab OD after food\n"),
        None,
    )
    assert [m.drug_name_source for m in plan.medicines] == ["Tab. Ecosprin 75"]
    assert missed_notes(review) == []


HOSPITAL = (
    "Hospital course:\n"
    "He received Inj. Lasix 40 mg IV BD and Inj. Pantoprazole 40 mg IV OD.\n"
    "Discharge medicines:\n"
    "1. Tab. Dytor 10 1 tab OD\n"
)


def test_a_medicine_given_in_hospital_is_excluded_with_its_reason() -> None:
    doc = ingest_text(HOSPITAL)
    _, review = hybrid(doc, None)
    assert missed_notes(review) == []
    excluded = excluded_lines(doc)
    assert [e["text"] for e in excluded] == [
        "He received Inj. Lasix 40 mg IV BD and Inj. Pantoprazole 40 mg IV OD."
    ]
    assert excluded[0]["reason"]


def test_the_read_report_lists_excluded_lines() -> None:
    doc = ingest_text(HOSPITAL)
    plan, _ = hybrid(doc, None)
    assert read_report(doc, plan)["excluded"] == excluded_lines(doc)


WARD_SENTENCE = (
    "CLINICAL NOTE: 58/M with COPD. Rx in ward: IV Methylpred 40 BD, Azithro\n"
    "500 OD x 5d, nebs Levolin Q4H, Inh. Budecort 0.5 mg BD. Now better.\n"
)


def test_a_line_continuing_a_ward_sentence_is_excluded() -> None:
    doc = ingest_text(WARD_SENTENCE)
    _, review = hybrid(doc, None)
    assert missed_notes(review) == []
    # the first line has no form or counted dose; the second continues its sentence
    assert [e["clause_id"] for e in excluded_lines(doc)] == ["CL002"]


def test_a_discharge_line_in_the_hospital_course_is_not_excluded() -> None:
    text = "Hospital course:\nUneventful. Discharged on Tab. Dytor 10 1 tab OD.\n"
    doc = ingest_text(text)
    _, review = hybrid(doc, None)
    assert excluded_lines(doc) == []
    assert any("Dytor" in n for n in missed_notes(review))


def finder_seeing(name: str, lines: int | None) -> Finder:
    """A finder that marks `name` only when its text has `lines` lines (None:
    never), so each look can be tested on its own."""

    def find(text: str) -> list[Mark]:
        if lines is None or len(text.strip().splitlines()) != lines:
            return []
        at = text.find(name)
        return [] if at < 0 else [Mark(at, at + len(name), TAKE)]

    return find


def test_the_second_look_reads_the_missed_line_alone() -> None:
    plan, review = hybrid(
        ingest_text(LETTER), None, finder_seeing("Sodamint 500 mg", 1)
    )
    assert [m.drug_name_source for m in plan.medicines] == ["Sodamint 500 mg"]
    assert plan.medicines[0].frequency_code is not None
    assert any("Sodamint" in n and "second look" in n for n in review)
    assert missed_notes(review) == []


def test_the_third_look_reads_the_line_with_its_neighbours() -> None:
    plan, review = hybrid(
        ingest_text(LETTER), None, finder_seeing("Sodamint 500 mg", 3)
    )
    assert [m.drug_name_source for m in plan.medicines] == ["Sodamint 500 mg"]
    assert any("Sodamint" in n and "third look" in n for n in review)


def test_a_line_no_look_reads_stays_named() -> None:
    taper = "Taper:\nWEEK 1 (16/12 - 22/12) 30 MG = 3 TABS ONCE DAILY AFTER BREAKFAST\n"
    plan, review = hybrid(ingest_text(taper), None, finder_seeing("x", None))
    assert plan.medicines == []
    assert any("WEEK 1" in n for n in missed_notes(review))


def fake_llm(names: list[str]) -> object:
    """Empty leftovers for the summary; `names` for the flagged lines."""
    calls: list[str] = []

    def llm(prompt: str) -> str:
        calls.append(prompt)
        if "SUMMARY BLOCKS" in prompt:
            empty: list[str] = []
            return json.dumps(
                {
                    "row_notes": empty,
                    "other_medicines": empty,
                    "warning_signs": empty,
                    "diet_activity": empty,
                    "follow_ups": empty,
                }
            )
        clause = next(
            line.split()[0] for line in prompt.splitlines() if "Sodamint" in line
        )
        return json.dumps({"lines": [{"clause_id": clause, "names": names}]})

    llm.calls = calls  # type: ignore[attr-defined]
    return llm


def test_the_ai_names_a_medicine_on_a_line_still_missed() -> None:
    llm = fake_llm(["Sodamint 500 mg"])
    plan, review = hybrid(ingest_text(LETTER), llm, finder_seeing("x", None))  # type: ignore[arg-type]
    assert [m.drug_name_source for m in plan.medicines] == ["Sodamint 500 mg"]
    assert any("Sodamint" in n and "AI" in n for n in review)
    assert missed_notes(review) == []
    assert len(llm.calls) == 2  # type: ignore[attr-defined]


def test_a_name_the_ai_did_not_copy_from_the_line_is_not_used() -> None:
    llm = fake_llm(["Sodium bicarbonate 500 mg"])
    plan, review = hybrid(ingest_text(LETTER), llm)  # type: ignore[arg-type]
    assert plan.medicines == []
    assert any("Sodamint" in n for n in missed_notes(review))


def test_no_ai_call_when_nothing_is_missed() -> None:
    llm = fake_llm([])
    hybrid(ingest_text("Discharge medicines:\n1. Tab. Ecosprin 75 1 tab OD\n"), llm)  # type: ignore[arg-type]
    assert len(llm.calls) == 1  # type: ignore[attr-defined]


def test_the_line_decides_only_if_needed() -> None:
    text = (
        "Please give Sodamint 500 mg 1 tab three times a day (for kidney acid).\n"
        "Syp. Cremaffin 15 ml at bedtime ONLY if there is no motion.\n"
    )
    doc = ingest_text(text)

    def find(t: str) -> list[Mark]:
        return [
            Mark(t.find(n), t.find(n) + len(n), IF_NEEDED)
            for n in ("Sodamint 500 mg", "Syp. Cremaffin")
            if n in t
        ]

    plan, review = hybrid(doc, None, find)
    action = {m.drug_name_source: m.med_action for m in plan.medicines}
    assert action["Sodamint 500 mg"] != MedAction.PRN_SOS
    assert action["Syp. Cremaffin"] == MedAction.PRN_SOS
    assert any("Sodamint" in n and "only if needed" in n for n in review)


def test_a_route_word_is_never_a_medicine() -> None:
    text = "2042 TIOTROPIUM 18 MCG INH 1 CAP OD\n"

    def find(t: str) -> list[Mark]:
        return [Mark(t.find("INH"), t.find("INH") + 3, TAKE)]

    plan, _ = hybrid(ingest_text(text), None, find)
    assert "INH" not in [m.drug_name_source for m in plan.medicines]


def test_a_medicine_list_under_a_diagnosis_line_is_never_excluded() -> None:
    text = (
        "Dx: Closed fracture both bones right forearm, ORIF done 03/12\n"
        "Rx on discharge\n"
        "i)   Tab. Hifenac-P  1-0-1  x 5 days  after food\n"
    )
    doc = ingest_text(text)
    assert excluded_lines(doc) == []

    def find(t: str) -> list[Mark]:
        at = t.find("Tab. Hifenac-P")
        return [] if at < 0 else [Mark(at, at + len("Tab. Hifenac-P"), TAKE)]

    plan, _ = hybrid(doc, None, find)
    assert [m.drug_name_source for m in plan.medicines] == ["Tab. Hifenac-P"]


def test_a_roman_list_number_is_not_iv() -> None:
    doc = ingest_text(
        "Dx: Closed fracture forearm\niv)  Tab. Ultracet Semi  1 tab only if pain is severe\n"
    )
    assert excluded_lines(doc) == []


def test_an_order_number_is_not_a_medicine_and_its_line_stays_named() -> None:
    text = "H-02  ON HOLD       ATENOLOL 25 / ATEN 25    NOT IN COPD FLARE;\n"

    def find(t: str) -> list[Mark]:
        return [Mark(t.find("H-02"), t.find("H-02") + 4, HELD)] if "H-02" in t else []

    plan, review = hybrid(ingest_text(text), None, find)
    assert plan.medicines == []
    assert any("ATENOLOL" in n for n in missed_notes(review))


@pytest.mark.parametrize(
    "text",
    [
        "Discharge medicines:\n1. Tab. Met XL 25 ½ tab once daily till further advice\n",
        (
            "Discharge medicines:\n| Medicine | Dose | Frequency | Timing |\n|---|---|---|---|\n"
            "| Inj. Human Actrapid (Regular insulin) | 8 U | t.i.d. | before food |\n"
        ),
        "Discharge medicines:\n1. TAB ECOSPRIN 75 1 tab T.I.D. AFTER FOOD\n",
    ],
)
def test_a_dose_or_schedule_is_not_a_second_medicine(text: str) -> None:
    plan, review = hybrid(ingest_text(text), None)
    assert len(plan.medicines) == 1
    assert missed_notes(review) == []


def test_healthy_at_discharge_does_not_bring_back_a_ward_line() -> None:
    text = (
        "Hospital course:\nInj. Ceftriaxone 1 g IV BD. Wound is healthy at discharge.\n"
    )
    doc = ingest_text(text)
    _, review = hybrid(doc, None)
    assert missed_notes(review) == []
    assert len(excluded_lines(doc)) == 1


def test_scan_junk_with_a_one_letter_word_is_not_a_medicine() -> None:
    assert not medicine_shaped("oe a er a oe i FA, ohn tee Cap a es igs")
