"""Chunk 28: one-line medicines in test set 2's wordings."""

import pytest

from caresetu.core.ingest import ingest_text
from caresetu.core.rules import table_medicines
from caresetu.core.schema import Frequency, MedAction, Medicine


def one(line: str) -> tuple[Medicine, list[str]]:
    found, review = table_medicines(ingest_text("Rx:\n" + line + "\n"))
    [m] = found
    return m, review


@pytest.mark.parametrize(
    ("line", "name", "dose", "code", "timing", "days"),
    [
        ("1. TAB TAXIM-O 200 (CEFIXIME) 1 tab BD AFTER FOOD x 7D",
         "TAB TAXIM-O 200 (CEFIXIME)", "1 tab", Frequency.BD, "AFTER FOOD", "x 7D"),
        ("2. INJ LANTUS (INSULIN GLARGINE) 10 U HS till further advice",
         "INJ LANTUS (INSULIN GLARGINE)", "10 U", Frequency.HS, None,
         "till further advice"),
        ("- Tab. Taxim-O 200 1 tab b.i.d. PC for 5 days",
         "Tab. Taxim-O 200", "1 tab", Frequency.BD, "AFTER MEAL", "for 5 days"),
        ("- Tab. Orofer XT 1 tab q.d. PC for 3 months",
         "Tab. Orofer XT", "1 tab", Frequency.OD, "AFTER MEAL", "for 3 months"),
        ("- D-Vion Drops 1 ml q.d. for 12 months",
         "D-Vion Drops", "1 ml", Frequency.OD, None, "for 12 months"),
        ("3. TAB MET XL 25 (METOPROLOL SUCCINATE) ½ tab OD long term",
         "TAB MET XL 25 (METOPROLOL SUCCINATE)", "½ tab", Frequency.OD, None,
         "long term"),
        ("7. TAB PAN 40 (PANTOPRAZOLE) 1 tab OD EMPTY STOMACH x 3 months",
         "TAB PAN 40 (PANTOPRAZOLE)", "1 tab", Frequency.OD, "EMPTY STOMACH",
         "x 3 months"),
        ("5. TAB BRILINTA 90 (TICAGRELOR) 1 tab BID x 1 year",
         "TAB BRILINTA 90 (TICAGRELOR)", "1 tab", Frequency.BD, None, "x 1 year"),
        ("Rx 1: Tab. Pan 40 1 tab OD on empty stomach for 2 weeks",
         "Tab. Pan 40", "1 tab", Frequency.OD, "EMPTY STOMACH", "for 2 weeks"),
        ("Rx 3: Inh. Foracort 200 2 puffs BD till further advice",
         "Inh. Foracort 200", "2 puffs", Frequency.BD, None, "till further advice"),
        ("Rx 4: Neb. Duolin Respules 1 respule TDS x 5D (via nebuliser)",
         "Neb. Duolin Respules", "1 respule", Frequency.TDS, None, "x 5D"),
        ("1. Tab. Glycomet 500 mg 1 tab BID after food to continue",
         "Tab. Glycomet 500 mg", "1 tab", Frequency.BD, "AFTER FOOD", "to continue"),
    ],
)  # fmt: skip
def test_one_line_medicines(
    line: str,
    name: str,
    dose: str,
    code: Frequency,
    timing: str | None,
    days: str,
) -> None:
    m, review = one(line)
    assert (m.drug_name_source, m.dose_quantity) == (name, dose)
    assert (m.frequency_code, m.timing, m.duration_text) == (code, timing, days)
    assert not [n for n in review if "could not read" in n or "unknown" in n]


def test_a_remark_after_a_dash_is_the_note() -> None:
    m, _ = one(
        "2. TAB LASIX 40 (FUROSEMIDE) 1 tab OD x 7 days - MORNING DOSE; "
        "SKIP IF FEELING DIZZY"
    )
    assert (m.drug_name_source, m.dose_quantity) == (
        "TAB LASIX 40 (FUROSEMIDE)",
        "1 tab",
    )
    assert (m.frequency_code, m.duration_text) == (Frequency.OD, "x 7 days")
    assert m.conditional_note == "MORNING DOSE; SKIP IF FEELING DIZZY"


def test_as_needed_with_route_and_remark() -> None:
    m, _ = one(
        "4. TAB SORBITRATE 5 (ISOSORBIDE DINITRATE) 1 tab sublingual PRN - FOR "
        "CHEST PAIN; KEEP UNDER THE TONGUE"
    )
    assert (m.drug_name_source, m.dose_quantity) == (
        "TAB SORBITRATE 5 (ISOSORBIDE DINITRATE)",
        "1 tab",
    )
    assert (m.med_action, m.route) == (MedAction.PRN_SOS, "S/L")
    assert m.conditional_note == "FOR CHEST PAIN; KEEP UNDER THE TONGUE"


def test_prn_with_its_condition_in_brackets() -> None:
    m, _ = one("- Tab. Meftal Spas 1 tab p.r.n. (for abdominal pain; max 3 tablets)")
    assert (m.drug_name_source, m.dose_quantity) == ("Tab. Meftal Spas", "1 tab")
    assert m.med_action == MedAction.PRN_SOS
    assert m.conditional_note == "for abdominal pain; max 3 tablets"


def test_a_split_dose_is_never_one_dose() -> None:
    """Two doses on one line: no single dose is shown, and it is flagged."""
    m, review = one(
        "2. Inj. Human Mixtard 30/70 16 units before breakfast and 8 units before "
        "dinner BID ½ hr before food till further advice"
    )
    assert m.drug_name_source == "Inj. Human Mixtard 30/70"
    assert m.dose_quantity is None
    assert any("Mixtard" in n for n in review)
