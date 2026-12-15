"""Chunk 41: official H2 summaries through the website API (upload -> review
page -> fridge sheet -> timetable -> audio), read by core/h2.py with the
official drug list. Other summaries keep the hybrid reader."""

import io
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from caresetu.api import app, get_llm, get_speaker, get_store
from caresetu.core.h2_plan import is_h2
from caresetu.store import MemoryStore

from .test_api import FIXTURE, PUBLISH, FakeSpeaker, pdf_text
from .test_h2 import CSV, PACK, TABLE, needs_pack

# One dev summary per domain (tune split): a cardiac table with a stop and an
# SOS under-the-tongue tablet, split meal-time insulin, an inhaler with a
# steroid taper, post-op SOS with a dose limit, maternity with a stop.
DOMAINS = {
    "cardiac": "H2S-H5RNUC4F",
    "diabetes": "H2S-63MRVSJX",
    "respiratory": "H2S-9U1YB63F",
    "postop": "H2S-0SOQYA40",
    "maternity": "H2S-00WCDYNM",
}
HOSPITAL = "Chandrapuri District Hospital"


@pytest.fixture
def store() -> Iterator[MemoryStore]:
    memory = MemoryStore()
    app.dependency_overrides[get_store] = lambda: memory
    app.dependency_overrides[get_llm] = lambda: None
    yield memory
    app.dependency_overrides.clear()


@pytest.fixture
def speaker(store: MemoryStore) -> FakeSpeaker:
    fake = FakeSpeaker()
    app.dependency_overrides[get_speaker] = lambda: fake
    return fake


@pytest.fixture
def small_reference(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "drug_reference.csv"
    path.write_text(CSV, encoding="utf-8")
    monkeypatch.setenv("H2_DRUG_REFERENCE", str(path))


def run(text: str) -> tuple[TestClient, dict[str, Any]]:
    api = TestClient(app)
    r = api.post(
        "/api/documents/process", files={"file": ("h2.txt", text.encode("utf-8"))}
    )
    assert r.status_code == 202, r.text
    job = api.get(f"/api/jobs/{r.json()['job_id']}").json()
    assert job["stage"] == "ready", job
    plan = api.get(f"/api/care-plans/{job['care_plan_id']}").json()
    return api, plan


def medicines(plan: dict[str, Any]) -> list[dict[str, Any]]:
    return [ln for ln in plan["lines"] if ln["kind"] == "medicine"]


def pdf(api: TestClient, url: str, lang: str) -> str:
    r = api.get(url, params={"lang": lang})
    assert r.status_code == 200 and r.content.startswith(b"%PDF"), r.text[:200]
    return pdf_text(r.content)


# --- which reader -------------------------------------------------------------


def test_detector_takes_only_h2_summaries() -> None:
    assert is_h2(TABLE)
    assert not is_h2(FIXTURE.read_text(encoding="utf-8"))
    assert not is_h2(TABLE.replace("Chandrapuri", "Other"))  # another hospital
    assert not is_h2(f"{HOSPITAL}\nDischarge summary only, no medicine list.")


def test_h2_summary_is_read_by_the_h2_reader(
    store: MemoryStore, small_reference: None
) -> None:
    _, plan = run(TABLE)
    meds = medicines(plan)
    assert [m["en"]["what"] for m in meds] == [
        "Aspirin",
        "Cardivas",
        "Wysolone",
        "Mystery",
        "Diltiazem 30 mg",
    ]
    cardivas, wysolone, diltiazem = meds[1], meds[2], meds[4]
    assert cardivas["en"]["how_much"] == "Take ½ tablet of 6.25 mg"
    assert "6.25 mg की आधी (½) गोली" in cardivas["hi"]["how_much"]
    assert (
        "40 mg" in wysolone["en"]["how_much"]
        and "then 30 mg" in wysolone["en"]["how_much"]
    )
    assert diltiazem["en"]["action"] == "Stop taking this medicine"
    assert diltiazem["hi"]["action"] == "यह दवाई बंद कर दें"
    # Never silent: the hospital-only drug, the unknown drug and the unexplained
    # advice are review notes, and the plan cannot be published unchecked.
    assert plan["needs_human_review"]
    notes = " ".join(plan["review"])
    assert "Ceftriaxone" in notes and "hospital-only" in notes
    assert "Mystery" in notes and "Something nobody wrote" in notes
    assert all("Ceftriaxone" not in m["en"]["what"] for m in meds)
    follow_ups = [ln["en"]["text"] for ln in plan["lines"] if ln["kind"] == "follow_up"]
    assert follow_ups[0].startswith("2026-04-28") and "ECG" in follow_ups[0]
    continued = [
        ln for ln in plan["lines"] if ln.get("source_text", "").startswith("Continue")
    ]
    assert "Keep taking your other old medicines" in continued[0]["en"]["text"]
    assert all(ln["source"] for ln in plan["lines"])  # each line shows its source


def test_without_the_drug_reference_the_hybrid_reader_is_used(
    store: MemoryStore, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("H2_DRUG_REFERENCE", str(tmp_path / "missing.csv"))
    _, plan = run(TABLE)
    assert plan["lines"]  # still a plan to review, not a failed job


# --- five official summaries, end to end ----------------------------------------


@needs_pack
@pytest.mark.parametrize("domain", DOMAINS)
def test_official_summary_end_to_end(
    domain: str, store: MemoryStore, speaker: FakeSpeaker
) -> None:
    sid = DOMAINS[domain]
    text = next(
        row["text"]
        for row in map(json.loads, (PACK / "summaries.jsonl").open(encoding="utf-8"))
        if row["summary_id"] == sid
    )
    key = next(
        row
        for row in map(json.loads, (PACK / "dev_fact_key.jsonl").open(encoding="utf-8"))
        if row["summary_id"] == sid
    )
    api, plan = run(text)
    assert plan["review"] == [] and not plan["needs_human_review"]
    meds = medicines(plan)
    taking = [m for m in meds if m["en"]["action"] != "Stop taking this medicine"]
    stopping = [m for m in meds if m["en"]["action"] == "Stop taking this medicine"]
    assert len(taking) == len(key["medicines"])
    assert len(stopping) == len(key["stopped_medicines"])
    for m in meds:  # every line in both languages, Hindi in Devanagari
        assert m["en"]["what"] == m["hi"]["what"]
        assert re.search("[ऀ-ॿ]", m["hi"]["action"])
    dates = [ln["en"]["text"][:10] for ln in plan["lines"] if ln["kind"] == "follow_up"]
    assert dates == [f["date"] for f in key["follow_ups"]]
    row = store.select("care_plans", id=plan["id"])[0]
    assert 0 < row["readability_json"][0]["en_grade"] <= 8

    base = f"/api/care-plans/{plan['id']}"
    sheet_en, sheet_hi = (
        pdf(api, f"{base}/fridge-sheet.pdf", "en"),
        pdf(api, f"{base}/fridge-sheet.pdf", "hi"),
    )
    for m in taking:
        assert m["en"]["what"].split()[0] in sheet_en
    for m in stopping:  # in the stop box, never as a medicine to take
        assert m["en"]["what"].split()[0] in sheet_en
    assert re.search("[ऀ-ॿ]", sheet_hi)
    for lang in ("en", "hi"):
        r = api.get(f"{base}/timetable.pdf", params={"lang": lang})
        assert r.status_code == 200 and r.content.startswith(b"%PDF")
        page = PdfReader(io.BytesIO(r.content)).pages[0]
        assert page.mediabox.width > page.mediabox.height  # landscape

    assert api.post(f"{base}/publish", json=PUBLISH).status_code == 200
    r = api.get(f"{base}/audio", params={"lang": "hi"})
    assert r.status_code == 200 and r.content == b"ID3-fake-mp3"
    said_hi = " ".join(speaker.calls[0][0])
    actions = [m["hi"]["action"] for m in taking]
    assert sum(said_hi.count(a) for a in set(actions)) == len(actions)
    assert api.get(f"{base}/audio", params={"lang": "en"}).status_code == 200
    said_en = " ".join(speaker.calls[1][0])
    for m in taking:  # Hindi says known names in Devanagari: check them in English
        assert m["en"]["what"].split()[0] in said_en
