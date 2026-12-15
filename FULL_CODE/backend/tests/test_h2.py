"""Chunk 40: the official H2 reader (core/h2.py) and its English/Hindi writer (core/h2_text.py)."""

import json
import re
from pathlib import Path

import pytest

from caresetu.core.h2 import Drug, load_drugs, parse_line, read_h2
from caresetu.core.h2_text import build, official

PACK = Path(__file__).resolve().parents[3] / "data" / "H2" / "data"
needs_pack = pytest.mark.skipif(not PACK.exists(), reason="data/H2 not present")

# A few rows in the shape of the official drug_reference.csv.
CSV = """generic_name,common_brands,dose_forms,typical_strengths,drug_class,plain_language_purpose,also_known_as,used_at_discharge
aspirin,Ecosprin,tablet,75 mg;150 mg,Antiplatelet,thins the blood to prevent clots,acetylsalicylic acid;asa,yes
budesonide + formoterol,Foracort;Budamate,inhaler (MDI),6/200 mcg per puff,Inhaler,keeps the airways open,budesonide;formoterol,yes
carvedilol,Cardivas,tablet,3.125 mg;6.25 mg,Beta-blocker,slows the heart rate and helps a weak heart,,yes
ceftriaxone,Monocef,injection,1 g,Antibiotic,antibiotic,,no (hospital use only)
clopidogrel,Clopilet;Clopitab,tablet,75 mg,Antiplatelet,thins the blood,,yes
diltiazem,Dilzem,tablet,30 mg;60 mg,Calcium-channel blocker,controls heart rate,,yes
insulin glargine,Lantus;Basalog;Glaritus,injection,100 units/ml,Insulin,long-acting insulin,glargine;basal insulin,yes
insulin premix 30/70,Human Mixtard 30;Huminsulin 30/70,injection,40 units/ml,Insulin,premixed insulin,premix insulin;mixtard,yes
insulin regular,Actrapid;Huminsulin R,injection,40 units/ml,Insulin,short-acting insulin,regular insulin;human regular insulin,yes
pantoprazole,Pan;Pantocid,tablet,40 mg,PPI,reduces stomach acid,,yes
paracetamol,Dolo;Crocin;Calpol,tablet,500 mg;650 mg,Analgesic,relieves pain and fever,acetaminophen;pcm,yes
prednisolone,Wysolone;Omnacortil,tablet,5 mg;10 mg;20 mg;30 mg;40 mg,Steroid,steroid that reduces swelling,,yes
salbutamol,Asthalin,inhaler (MDI),100 mcg/puff,Inhaler,reliever inhaler,albuterol,yes
spironolactone,Aldactone,tablet,25 mg,Diuretic,helps a weak heart,,yes
ticagrelor,Brilinta;Axcer,tablet,90 mg,Antiplatelet,thins the blood,,yes
"""


@pytest.fixture(scope="module")
def drugs(tmp_path_factory: pytest.TempPathFactory) -> list[Drug]:
    path = tmp_path_factory.mktemp("ref") / "drug_reference.csv"
    path.write_text(CSV, encoding="utf-8")
    return load_drugs(path)


def med(line: str, drugs: list[Drug]):  # type: ignore[no-untyped-def]
    m = parse_line(line, drugs)
    assert m is not None
    return m


# --- reading medicine lines -------------------------------------------------------


def test_brand_number_gets_its_unit_from_the_reference(drugs: list[Drug]) -> None:
    m = med("4) T. Pan 40 OD 30 min before breakfast x 5/7", drugs)
    assert (m.name, m.generic, m.dose, m.freq_code, m.duration) == (
        "Pan",
        "pantoprazole",
        "40 mg",
        "OD",
        "5 days",
    )
    assert m.timing == "30 min before breakfast"


def test_a_bare_number_that_is_no_known_strength_is_flagged_not_guessed(
    drugs: list[Drug],
) -> None:
    m = med("1) T. Pan 45 OD x 5/7", drugs)
    assert m.dose == "45" and "dose has no unit" in m.flags


def test_strength_label_before_a_puff_count_stays_in_the_name(
    drugs: list[Drug],
) -> None:
    m = med(
        "• MDI Foracort 200 2 puffs BD life long (via spacer; rinse mouth after use)",
        drugs,
    )
    assert (m.name, m.dose, m.freq_code, m.duration) == (
        "Foracort 200",
        "2 puffs",
        "BD",
        "lifelong",
    )
    assert m.extras == ["via spacer; rinse mouth after use"]


def test_sos_reason_and_maximum(drugs: list[Drug]) -> None:
    m = med("3) T. Crocin 650 mg SOS for fever or pain (max 4 doses/day)", drugs)
    assert (m.dose, m.freq_code, m.sos_for, m.extras, m.duration) == (
        "650 mg",
        "SOS",
        "for fever or pain",
        ["max 4 doses/day"],
        "",
    )


def test_split_insulin_keeps_every_dose(drugs: list[Drug]) -> None:
    m = med(
        "1. Injection Human Premix Insulin 30/70 10 U before breakfast, 4 U before dinner SC ½ hr before breakfast & dinner until the next visit",
        drugs,
    )
    assert m.dose == "10 U before breakfast, 4 U before dinner"
    assert (m.freq_code, m.duration, m.generic) == (
        "BD",
        "till next review",
        "insulin premix 30/70",
    )


def test_slot_insulin_dose(drugs: list[Drug]) -> None:
    m = med(
        "- Inj. Human Premix Insulin 30/70 12-0-6 U SC ½ hr before breakfast & dinner till next review",
        drugs,
    )
    assert (m.dose, m.slots, m.freq_code) == ("12-0-6 U", "12-0-6", "BD")


@pytest.mark.parametrize(
    "line",
    [
        "• Tab. Prednisolone (Wysolone) 40 mg OD x 5 days, then 30 mg OD x 3 days, then 20 mg OD x 3 days, then stop (after breakfast)",
        "• T. Omnacortil 40 mg OD x 5/7 then 30 mg OD x 3 days then 20 mg OD x 3 days then stop (after breakfast)",
    ],
)
def test_taper_keeps_every_step_in_order(drugs: list[Drug], line: str) -> None:
    m = med(line, drugs)
    assert m.taper == [
        ("40 mg", "OD", "5 days"),
        ("30 mg", "OD", "3 days"),
        ("20 mg", "OD", "3 days"),
    ]
    assert m.dose == "40 mg, then 30 mg, then 20 mg"
    assert m.timing == "after breakfast"


@pytest.mark.parametrize(
    "line",
    [
        "2. Tablet Carvedilol 6.25 mg half tablet twice daily to continue lifelong",
        "- Tab. Carvedilol 6.25 mg ½ tab ½-0-½ long term (lifelong)",
        "- Tab. Carvedilol 6.25 mg ½-0-½ lifelong",
    ],
)
def test_half_tablet_keeps_the_strength_and_the_half(
    drugs: list[Drug], line: str
) -> None:
    m = med(line, drugs)
    assert m.dose == "½ tablet of 6.25 mg"
    assert (m.freq_code, m.duration) == ("BD", "lifelong")


@pytest.mark.parametrize(
    ("written", "duration"),
    [("x 1 yr", "1 year"), ("x 2/52", "2 weeks"), ("x 6/12", "6 months")],
)
def test_durations(drugs: list[Drug], written: str, duration: str) -> None:
    assert med(f"1) T. Clopilet 75 OD {written}", drugs).duration == duration


# --- the whole summary ------------------------------------------------------------

TABLE = """DISCHARGE MEDICATIONS:
+----+----------------------+-------+-------+------------+----------+-------------+
| No | Medicine             | Dose  | Route | Frequency  | Duration | Instructions |
+----+----------------------+-------+-------+------------+----------+-------------+
| 1  | Tab. Aspirin         | 75 mg | PO    | OD (0-1-0) | Lifelong | after lunch |
| 2  | Tab. Cardivas 6.25 mg | ½ tab | PO    | BD (½-0-½) | Lifelong |             |
| 3  | Tab. Wysolone        | 40 mg | PO    | OD         | 5 days   | after breakfast |
|    |   then               | 30 mg |       | OD         | 3 days   |             |
| 4  | Inj. Ceftriaxone     | 1 g   | IV    | BD         | 2 days   |             |
| 5  | Syp. Mystery         | 10 ml | PO    | TDS        | 5 days   |             |
+----+----------------------+-------+-------+------------+----------+-------------+
      Continue previous medications for HTN and hypothyroidism as before.

MEDICINES TO BE STOPPED:
  - Tab. Diltiazem 30 mg (not suitable in weak heart (low EF))

ADVICE:
  Diet:
    - Low salt diet - less than 5 g salt per day; avoid pickles, papad, namkeen
  Other:
    - Something nobody wrote a plain version of

RETURN TO EMERGENCY IMMEDIATELY IF:
  - Breathlessness or difficulty in breathing

FOLLOW-UP:
  - Review with reports - Cardiology OPD on 28 Apr 2026 (Tue); bring reports: ECG, S. Creatinine
  - Fasting lipid profile on 23rd June 2026 at Hospital laboratory

For any emergency report to the Casualty / ER of Chandrapuri District Hospital (open 24 hours).
"""


def test_table_summary(drugs: list[Drug]) -> None:
    plan = read_h2(TABLE, drugs)
    names = [m.name for m in plan.medicines]
    assert names == ["Aspirin", "Cardivas", "Wysolone", "Mystery"]
    cardivas, wysolone, mystery = (
        plan.medicines[1],
        plan.medicines[2],
        plan.medicines[3],
    )
    assert cardivas.dose == "½ tablet of 6.25 mg"
    assert wysolone.taper == [("40 mg", "OD", "5 days"), ("30 mg", "OD", "3 days")]
    assert mystery.generic is None and "drug not in the reference" in mystery.flags
    assert any(
        "Ceftriaxone" in u and "hospital-only" in u for u in plan.unread
    )  # never silent
    assert plan.stops == [("Diltiazem 30 mg", "not suitable in weak heart (low EF)")]
    assert [f.date for f in plan.follow_ups] == ["2026-04-28", "2026-06-23"]


def test_terse_summary_with_stop_line_and_unknown_line(drugs: list[Drug]) -> None:
    text = """Rx on discharge:
1) T. Brilinta 90 BD x 1 yr
2) Stop T. Clopilet 75 mg (switched to Ticagrelor)
3) Something that is not a medicine line
Adv:
  Diet:
  - Normal diet
F/U:
- Cardiology OPD on 05/06/2026 - Review with reports with ECG
"""
    plan = read_h2(text, drugs)
    assert [(m.name, m.dose, m.duration) for m in plan.medicines] == [
        ("Brilinta", "90 mg", "1 year")
    ]
    assert plan.stops == [("Clopilet 75 mg", "switched to Ticagrelor")]
    assert plan.unread == ["Something that is not a medicine line"]
    assert plan.follow_ups[0].date == "2026-06-05"


# --- English + Hindi ----------------------------------------------------------------


def test_sheet_keeps_names_doses_dates_and_flags_what_it_cannot_explain(
    drugs: list[Drug],
) -> None:
    sheet = build(read_h2(TABLE, drugs))
    for text in (sheet.en, sheet.hi):
        assert "Aspirin 75 mg" in text and "2026-04-28" in text and "2026-06-23" in text
        assert "40 mg" in text and "30 mg" in text
        assert (
            "Ceftriaxone" not in text
        )  # a hospital drug is never on the take-home sheet
    assert "आधी (½) गोली" in sheet.hi and "½ tablet of 6.25 mg" in sheet.en
    assert (
        "high blood pressure and thyroid" in sheet.en
    )  # continue previous: no drug names
    assert any("no plain wording yet" in r for r in sheet.review)
    assert any("Ceftriaxone" in r for r in sheet.review)
    assert any("Mystery" in r for r in sheet.review)
    hindi_letters = len(re.findall(r"[ऀ-ॿ]", sheet.hi))
    assert hindi_letters > len(re.findall(r"[A-Za-z]", sheet.hi))


def test_official_line_has_the_evaluate_format(drugs: list[Drug]) -> None:
    rec = official("H2S-TEST", read_h2(TABLE, drugs))
    cp = rec["care_plan"]
    for key in (
        "medicines",
        "stop_medicines",
        "warning_signs",
        "diet",
        "activity",
        "follow_ups",
    ):
        assert isinstance(cp[key], list)
    for m in cp["medicines"]:
        assert set(m) == {
            "name",
            "dose",
            "frequency",
            "timing",
            "duration",
            "how_to_take_plain",
        }
        assert all(len(v) <= 300 for k, v in m.items() if k != "how_to_take_plain")
    assert cp["stop_medicines"] == ["Diltiazem 30 mg"]
    assert cp["follow_ups"][0] == {
        "date": "2026-04-28",
        "with_whom": "Cardiology OPD",
        "purpose": "Check-up with your test reports",
    }
    assert rec["translation"]["language_code"] == "hi"
    assert rec["readability"]["metric"] == "flesch_kincaid_grade"
    assert isinstance(rec["readability"]["score"], float)
    json.dumps(rec, ensure_ascii=False)


# --- the real pack (skipped without data/) ------------------------------------------


@needs_pack
def test_every_dev_medicine_and_date_matches_the_fact_key() -> None:
    drugs = load_drugs(PACK / "drug_reference.csv")
    texts = {
        json.loads(x)["summary_id"]: json.loads(x)["text"]
        for x in (PACK / "summaries.jsonl").open(encoding="utf-8")
    }
    for line in (PACK / "dev_fact_key.jsonl").open(encoding="utf-8"):
        key = json.loads(line)
        plan = read_h2(texts[key["summary_id"]], drugs)
        assert not plan.unread, key["summary_id"]
        assert [m.generic for m in plan.medicines] == [
            m["generic_name"] for m in key["medicines"]
        ], key["summary_id"]
        assert sorted(f.date for f in plan.follow_ups) == sorted(
            f["date"] for f in key["follow_ups"]
        )
        assert len(plan.stops) == len(key["stopped_medicines"])


@needs_pack
def test_every_summary_is_read_without_review_notes() -> None:
    drugs = load_drugs(PACK / "drug_reference.csv")
    for line in (PACK / "summaries.jsonl").open(encoding="utf-8"):
        row = json.loads(line)
        rec = official(row["summary_id"], read_h2(row["text"], drugs))
        assert rec["needs_review"] == [], row["summary_id"]
        assert rec["care_plan"]["medicines"], row["summary_id"]
