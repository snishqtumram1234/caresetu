"""Chunk 20: the same synthetic summaries rewritten into other layouts. A layout
changes only how the summary looks, never what it says, so the answer keys
stay valid and a score per layout measures how well the engine reads it."""

import json
import re
from typing import Any

import pytest

from caresetu.layouts import LAYOUTS, OUTSIDE, load_items, parse, render


def flat(text: str) -> str:
    return " ".join(text.upper().split())


def tokens(text: str) -> list[str]:
    return re.findall(r"[A-Z0-9]+", text.upper())


ITEMS = load_items()


def test_there_are_fifty_items_and_six_layouts() -> None:
    assert len(ITEMS) == 50
    assert LAYOUTS == ("template", "dashed", "numbered", "markdown", "prose", "words")


def test_template_is_the_original_text() -> None:
    for item in ITEMS:
        assert render(item["summary_text"], "template") == item["summary_text"]


def test_parse_finds_every_section_and_table_row() -> None:
    for item in ITEMS:
        parsed = parse(item["summary_text"])
        names = [heading for heading, _ in parsed.sections]
        assert "ADVICE ON DISCHARGE MEDICINE" in names
        assert all(len(row) == 9 for row in parsed.rows)
        assert len(parsed.rows) >= len(item["answer_key"]["discharge_medicines"]) - 3


@pytest.mark.parametrize("layout", LAYOUTS[1:])
def test_a_layout_keeps_every_table_cell(layout: str) -> None:
    """Every word and number of every row's name, dose, frequency and days is
    still in the text (the "words" layout spells the timing code out)."""
    for item in ITEMS:
        text = set(tokens(render(item["summary_text"], layout)))
        for row in parse(item["summary_text"]).rows:
            name, dose, freq, days = row[1], row[2], row[3], row[8]
            wanted = tokens(name) + re.findall("[0-9]+", dose + " " + days)
            if layout != "words":
                wanted += tokens(freq)
            missing = [t for t in wanted if t not in text]
            assert not missing, (item["id"], layout, row, missing)


@pytest.mark.parametrize("layout", LAYOUTS[1:])
def test_a_layout_keeps_warnings_advice_follow_ups_and_sentences(layout: str) -> None:
    for item in ITEMS:
        text = flat(render(item["summary_text"], layout))
        key = item["answer_key"]
        for wanted in (
            key["warning_signs"]
            + [d["instruction"] for d in key["diet_activity"]]
            + [f["when"] for f in key["follow_ups"] if f["when"]]
        ):
            assert flat(wanted).rstrip(".") in text, (item["id"], layout, wanted)
        course = dict(parse(item["summary_text"]).sections)[
            "HOSPITAL COURSE & TREATMENT GIVEN"
        ]
        assert flat(" ".join(course)) in text  # STOP/HOLD sentences live here


@pytest.mark.parametrize("layout", LAYOUTS[1:])
def test_a_layout_really_looks_different(layout: str) -> None:
    text = render(ITEMS[0]["summary_text"], layout)
    assert "ADVICE ON DISCHARGE MEDICINE :" not in text
    assert "FAKE - SYNTHETIC TEST DATA - NOT A REAL PATIENT" in text
    if layout != "markdown":
        assert "|" not in text


def test_dashed_layout_wraps_long_names_like_real_tables() -> None:
    wrapped = 0
    for item in ITEMS:
        lines = render(item["summary_text"], "dashed").splitlines()
        wrapped += sum(1 for line in lines if re.match(r" {3,}\S", line))
    assert wrapped > 20


def test_words_layout_spells_out_the_timing_codes() -> None:
    text = render(ITEMS[2]["summary_text"], "words")  # FAKE0003: TDS, BD, HS, SOS, OD
    for words in ("three times a day", "twice daily", "at bedtime", "as needed"):
        assert words in text
    meds = text.split("Discharge medications:")[1]
    assert not re.search(r"\b(OD|BD|TDS|HS|SOS)\b", meds)


def test_prose_layout_has_one_sentence_per_medicine() -> None:
    item = ITEMS[2]
    text = render(item["summary_text"], "prose")
    assert text.count("Take TAB.") + text.count("Take CAP.") >= 5


# --- the outside sample: a layout we did not write -----------------------------


def outside() -> dict[str, Any]:
    [item] = json.loads(OUTSIDE.read_text(encoding="utf-8"))
    return dict(item)


def test_outside_sample_key_matches_its_text() -> None:
    item = outside()
    text = flat(item["summary_text"])
    key = item["answer_key"]
    assert [m["name_as_written"] for m in key["discharge_medicines"]] == [
        "Levofloxacin",
        "Insulin glargine",
        "Paracetamol",
        "Metformin",
        "Amlodipine",
        "Lisinopril",
    ]
    for m in key["discharge_medicines"]:
        assert flat(m["name_as_written"]) in text
        assert flat(m["dose_quantity"]) in text
    for wanted in key["warning_signs"] + [
        d["instruction"] for d in key["diet_activity"]
    ]:
        assert flat(wanted) in text, wanted
    assert [m["action"] for m in key["discharge_medicines"]][-1] == "HOLD"
