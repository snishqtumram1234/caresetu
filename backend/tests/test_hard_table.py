"""A hard medicine table: hospital shorthand must become plain words, and a
medicine that is not taken every day must never get daily ticks or boxes."""

from typing import cast

import pytest

from caresetu.core.fridge import sheet_html
from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import ingest_text
from caresetu.core.repair import Result, finish
from caresetu.core.rules import parse_frequency
from caresetu.core.schema import Frequency
from caresetu.core.timetable import grid

COLS = [0, 14, 62, 75, 101, 114, 125, 139, 151]
HEADER = [
    "",
    "ADVICE ON DISCHARGE MEDICINE",
    "Dose",
    "Frequency",
    "Morning",
    "Noon",
    "Evening",
    "Night",
    "Days",
]
ROWS = [
    ["1", "TAB. FUROSEMIDE", "40MG", "1-0-1", "", "", "", "", "10"],
    ["2", "TAB. CARDIVAS", "3.125MG", "BD PC", "Yes", "No", "No", "Yes", "1 MONTH"],
    ["3", "TAB. WYSOLONE", "40MG", "OD X 3 DAYS THEN 30MG", "Yes", "No", "No", "No", "6"],
    ["4", "CAP. UPRISE D3", "60000 IU", "ONCE WEEKLY", "Yes", "No", "No", "No", "8 WEEKS"],
    ["5", "TAB. THYRONORM", "50MCG", "OD AC (EMPTY STOMACH)", "Yes", "No", "No", "No", "TO CONTINUE"],
    ["6", "INJ. HUMAN MIXTARD 30/70", "18U-0-12U", "BEFORE MEALS S/C", "Yes", "No", "No", "Yes", "30"],
    ["7", "TAB. AUGMENTIN", "625MG", "TDS", "Yes", "Yes", "No", "Yes", "X 5/7"],
    ["8", "TAB. SPIRONOLACTONE", "1/2 TAB", "ALTERNATE DAY", "Yes", "No", "No", "No", "15"],
    ["9", "TAB. SORBITRATE", "5MG", "SOS S/L", "No", "No", "No", "No", "0"],
    ["10", "TAB. MYSTERY", "1 TAB", "Q72H", "Yes", "No", "No", "No", "5"],
]  # fmt: skip


def _row(cells: list[str]) -> str:
    out = ""
    for x, cell in zip(COLS, cells, strict=True):
        out = out.ljust(x) + cell
    return out


@pytest.fixture(scope="module")
def result() -> Result:
    doc = ingest_text("\n".join(_row(r) for r in [HEADER, *ROWS]) + "\n")
    plan, review = hybrid(doc, None)
    return finish(doc, plan, review, None)


def hi_meds(result: Result) -> list[dict[str, dict[str, str]]]:
    return cast(list[dict[str, dict[str, str]]], result.hindi["medicines"])


def line(result: Result, name: str, lang: str = "en") -> dict[str, str]:
    if lang == "en":
        lines = cast(list[dict[str, str]], result.english["medicines"])
    else:
        lines = [m["display"] for m in hi_meds(result)]
    return next(m for m in lines if name in m["what"])


@pytest.mark.parametrize(
    "text, code, timing",
    [
        ("1-0-1", Frequency.BD, "Morning, Night"),
        ("0-0-1", Frequency.OD, "Night"),
        ("1-1-1", Frequency.TDS, "Morning, Noon, Night"),
        ("BD PC", Frequency.BD, "AFTER MEAL"),
        ("OD AC (EMPTY STOMACH)", Frequency.OD, "BEFORE MEAL, EMPTY STOMACH"),
        ("2-0-1", None, None),  # unequal counts: not guessed
        ("Q72H", None, None),
    ],
)
def test_shorthand_is_read(
    text: str, code: Frequency | None, timing: str | None
) -> None:
    got = parse_frequency(text)
    assert (got.code, got.timing) == (code, timing)


@pytest.mark.parametrize(
    "name, field, want",
    [
        ("FUROSEMIDE", "when", "twice daily (morning, night)"),
        ("CARDIVAS", "when", "twice daily, after meal (morning, night)"),
        ("CARDIVAS", "how_long", "for 1 month"),
        ("WYSOLONE", "how_much", "Take 40 mg for 3 days, then 30 mg (number of tablets not written)"),
        ("WYSOLONE", "when", "once daily (morning)"),
        ("UPRISE", "when", "once a week (morning)"),
        ("UPRISE", "how_long", "for 8 weeks"),
        ("THYRONORM", "when", "once daily, before meal, empty stomach (morning)"),
        ("THYRONORM", "how_long", "keep taking (no end date written)"),
        ("MIXTARD", "how_much", "Inject 18 units in the morning and 12 units at night"),
        ("MIXTARD", "when", "before meals (morning, night)"),
        ("MIXTARD", "note", "inject under the skin"),
        ("AUGMENTIN", "how_long", "for 5 days"),
        ("SPIRONOLACTONE", "when", "every other day (morning)"),
        ("SORBITRATE", "note", "SOS; put under the tongue"),
        ("MYSTERY", "when", "Q72H (morning)"),
    ],
)  # fmt: skip
def test_english_is_plain(result: Result, name: str, field: str, want: str) -> None:
    assert line(result, name)[field] == want


def test_hindi_has_no_english_shorthand(result: Result) -> None:
    assert "हफ़्ते में एक बार" in line(result, "UPRISE", "hi")["when"]
    assert "एक दिन छोड़कर" in line(result, "SPIRONOLACTONE", "hi")["when"]
    assert "सुबह 18 यूनिट" in line(result, "MIXTARD", "hi")["how_much"]
    for m in hi_meds(result):
        if "MYSTERY" not in m["display"]["what"]:
            for field in ("when", "how_long"):
                for word in ("WEEK", "MONTH", "ALTERNATE", "CONTINUE", " PC", " AC"):
                    assert word not in m["display"][field], m["display"]


def test_only_real_doubts_are_flagged(result: Result) -> None:
    flagged = " ".join(r for r in result.review if "unknown frequency" in r)
    assert "MYSTERY" in flagged
    for name in ("FUROSEMIDE", "CARDIVAS", "UPRISE", "SPIRONOLACTONE"):
        assert name not in flagged


@pytest.mark.parametrize("name", ["UPRISE", "SPIRONOLACTONE", "MYSTERY"])
def test_not_daily_means_no_ticks_and_no_boxes(result: Result, name: str) -> None:
    for lang in ("en", "hi"):
        row = next(r for r in grid(result, lang)["rows"] if name in r["brand"])
        assert row["ticks"] == [False] * 4 and row["span"]
        assert all(not day["boxes"] for day in row["days"])
    assert "✓" not in _fridge_row(sheet_html(result, "en"), name)


def _fridge_row(html: str, name: str) -> str:
    return next(part for part in html.split("</tr>") if name in part)


def test_taper_changes_dose_on_day_four(result: Result) -> None:
    row = next(r for r in grid(result, "en")["rows"] if "WYSOLONE" in r["brand"])
    doses = [day["dose"] for day in row["days"]]
    assert doses[:3] == ["40 mg"] * 3 and doses[3:6] == ["30 mg"] * 3
    assert row["days"][6]["off"]  # 6 days in all
