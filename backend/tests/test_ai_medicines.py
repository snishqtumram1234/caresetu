"""Chunk 35: the AI lists every medicine in any summary (name, how much, when,
take / stop / hold), copied as written; Python checks each value is really in
the summary. Every model here is a fake."""

import json
from collections.abc import Mapping

import pytest

from caresetu.core.ai_medicines import (
    ADDENDUM_NOTE,
    NOT_IN_SOURCE,
    STOPPED_NOTE,
    read_medicines,
)

SUMMARY = """Her medicines from today:

  a) Tab. Dytor 10 (torsemide) — one tablet at 8 o'clock in the morning,
     every day, until the Nephrology visit.*
  b) Tab. Ecosprin 75 — one at night after dinner, continue as before.
  - ALLERGY: sulfa drugs (rash in 2019). Do not give Septran / Bactrim.
"""
STOPPED_LINE = "  │ Amlodac 5 (amlodipine)│ STOPPED                  │ leg swelling │\n"


def _reply(*meds: Mapping[str, str | None]) -> str:
    return json.dumps({"medicines": list(meds)})


DYTOR: dict[str, str | None] = {
    "name": "Tab. Dytor 10 (torsemide)",
    "how_much": "one tablet",
    "when": "at 8 o'clock in the morning, every day, until the Nephrology visit",
    "status": "TAKE",
    "quote": "a) Tab. Dytor 10 (torsemide) — one tablet at 8 o'clock in the morning,"
    " every day, until the Nephrology visit.",
}
AMLODAC: dict[str, str | None] = {
    "name": "Amlodac 5 (amlodipine)",
    "how_much": None,
    "when": None,
    "status": "STOP",
    "quote": "Amlodac 5 (amlodipine)│ STOPPED",
}


def test_values_copied_from_the_summary_are_kept() -> None:
    meds, notes = read_medicines(
        SUMMARY + STOPPED_LINE, lambda _: _reply(DYTOR, AMLODAC)
    )
    assert [(m.name, m.how_much, m.status) for m in meds] == [
        ("Tab. Dytor 10 (torsemide)", "one tablet", "TAKE"),
        ("Amlodac 5 (amlodipine)", None, "STOP"),
    ]
    # A quote that runs over two printed lines still counts as copied.
    assert meds[0].when == DYTOR["when"]
    assert notes == []


def test_a_value_not_in_the_summary_is_never_shown() -> None:
    made_up = {**DYTOR, "how_much": "10 mg", "when": "once daily"}
    [m], notes = read_medicines(SUMMARY, lambda _: _reply(made_up))
    assert (m.how_much, m.when) == (None, None)
    assert notes == [
        f"Tab. Dytor 10 (torsemide): how much {NOT_IN_SOURCE}: '10 mg'",
        f"Tab. Dytor 10 (torsemide): when {NOT_IN_SOURCE}: 'once daily'",
    ]


def test_a_medicine_whose_quote_is_not_in_the_summary_is_named_not_shown() -> None:
    invented = {**DYTOR, "name": "Tab. Lasix 40", "quote": "Tab. Lasix 40 one daily"}
    meds, notes = read_medicines(SUMMARY, lambda _: _reply(invented))
    assert meds == []
    assert notes == [f"Tab. Lasix 40: the medicine {NOT_IN_SOURCE}, not shown"]


def test_a_bad_reply_is_asked_again_once() -> None:
    replies = iter(["not json", _reply(DYTOR)])
    meds, _ = read_medicines(SUMMARY, lambda _: next(replies))
    assert [m.name for m in meds] == ["Tab. Dytor 10 (torsemide)"]


def test_two_bad_replies_raise() -> None:
    with pytest.raises(ValueError, match="no valid medicine list"):
        read_medicines(SUMMARY, lambda _: "not json")


def test_the_strength_in_the_name_is_never_shown_as_how_much() -> None:
    strength = {**DYTOR, "how_much": "10"}
    [m], notes = read_medicines(SUMMARY, lambda _: _reply(strength))
    assert m.how_much is None
    note = "Tab. Dytor 10 (torsemide): how much '10' is the strength in the name, "
    assert notes == [note + "not a dose; not shown"]


def test_a_quote_from_a_wrapped_table_cell_counts() -> None:
    table = (
        "│ Lasix 40 mg, morning  │ STOPPED - replaced by    │ better effect     │\n"
        "│                       │ Dytor (see list)         │                   │\n"
    )
    lasix = {
        "name": "Lasix 40 mg",
        "how_much": None,
        "when": None,
        "status": "STOP",
        "quote": "Lasix 40 mg, morning │ STOPPED - replaced by Dytor (see list)",
    }
    [m], notes = read_medicines(table, lambda _: _reply(lasix))
    assert (m.name, m.status, notes) == ("Lasix 40 mg", "STOP", [])


def test_an_addendum_is_named_for_the_doctor() -> None:
    text = (
        SUMMARY + "\nADDENDUM 14/12/26\nDytor changed: give 10 mg on ALTERNATE DAYS.\n"
    )
    _, notes = read_medicines(text, lambda _: _reply(DYTOR))
    assert notes == [ADDENDUM_NOTE]


def test_a_stopped_line_the_ai_left_out_is_named_for_the_doctor() -> None:
    """The backup model skipped every stopped and held medicine of a letter;
    checking values cannot catch a medicine that is not there at all."""
    _, notes = read_medicines(SUMMARY + STOPPED_LINE, lambda _: _reply(DYTOR))
    assert notes == [f"{STOPPED_NOTE}: {STOPPED_LINE.strip()}"]
