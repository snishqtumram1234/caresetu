"""Chunk 12: the API pages 1-2 need, offline: an in-memory store and the
rules-only pipeline (no Groq, no Supabase). TestClient runs background tasks
before it returns, so a processed job is finished when the POST returns.
"""

import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from caresetu.api import MAX_UPLOAD, app, get_llm, get_store
from caresetu.core.hindi import tts
from caresetu.store import MemoryStore

FIXTURE = Path(__file__).parent / "fixtures" / "FAKE01_cardiac_diabetes.txt"
SECRETS = {
    "SUPABASE_SECRET_KEY": "sb_secret_TEST_SENTINEL_1234",
    "GROQ_API_KEY": "gsk_TEST_SENTINEL_5678",
}
EDIT = {"reviewer_name": "Dr Test", "reason": "checked with the ward"}
# Rules only in these tests, so the paragraphs are never read by the model.
PUBLISH = {"reviewer_name": "Dr Test", "acknowledge_flags": True, "read_text": True}


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[MemoryStore]:
    for key, value in SECRETS.items():
        monkeypatch.setenv(key, value)
    memory = MemoryStore()
    app.dependency_overrides[get_store] = lambda: memory
    app.dependency_overrides[get_llm] = lambda: None
    yield memory
    app.dependency_overrides.clear()


@pytest.fixture
def api(store: MemoryStore) -> TestClient:
    return TestClient(app)


def upload(api: TestClient, name: str = "FAKE01.txt", data: bytes | None = None) -> Any:
    body = FIXTURE.read_bytes() if data is None else data
    return api.post("/api/documents/process", files={"file": (name, body)})


def processed(api: TestClient) -> dict[str, Any]:
    r = upload(api)
    assert r.status_code == 202, r.text
    job = api.get(f"/api/jobs/{r.json()['job_id']}").json()
    assert job["stage"] == "ready", job
    plan = api.get(f"/api/care-plans/{job['care_plan_id']}")
    assert plan.status_code == 200, plan.text
    return dict(plan.json())


def first(plan: dict[str, Any], kind: str) -> dict[str, Any]:
    return next(line for line in plan["lines"] if line["kind"] == kind)


def no_secret(*responses: Any) -> None:
    for r in responses:
        body = r.content.decode("utf-8", "replace")
        for value in SECRETS.values():
            assert value not in body


# --- process + job ------------------------------------------------------------


def test_process_returns_a_job_that_finishes(api: TestClient) -> None:
    r = upload(api)
    assert r.status_code == 202
    assert set(r.json()) == {"job_id", "document_id"}
    job = api.get(f"/api/jobs/{r.json()['job_id']}")
    assert job.status_code == 200
    body = job.json()
    assert body["stage"] == "ready" and body["progress_pct"] == 100
    assert body["error_msg"] is None and body["care_plan_id"]
    no_secret(r, job)


def test_upload_is_kept_in_the_uploads_bucket(
    api: TestClient, store: MemoryStore
) -> None:
    upload(api)
    assert [b for b, _ in store.files] == ["uploads"]


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("notes.docx", b"some text"),
        ("empty.txt", b""),
        ("big.txt", b"x" * (MAX_UPLOAD + 1)),
        ("broken.pdf", b"not a pdf"),
    ],
)
def test_bad_uploads_are_422(api: TestClient, name: str, data: bytes) -> None:
    assert upload(api, name, data).status_code == 422


def test_missing_file_is_422(api: TestClient) -> None:
    assert api.post("/api/documents/process").status_code == 422


def test_same_file_twice_is_one_document_two_versions(api: TestClient) -> None:
    a, b = upload(api).json(), upload(api).json()
    assert a["document_id"] == b["document_id"]
    plan_a = api.get(f"/api/jobs/{a['job_id']}").json()["care_plan_id"]
    plan_b = api.get(f"/api/jobs/{b['job_id']}").json()["care_plan_id"]
    versions = [
        api.get(f"/api/care-plans/{p}").json()["version"] for p in (plan_a, plan_b)
    ]
    assert versions == [1, 2]


def test_failing_llm_falls_back_without_leaking_the_key(store: MemoryStore) -> None:
    def broken(prompt: str) -> str:
        raise RuntimeError(f"Groq said no to key {SECRETS['GROQ_API_KEY']}")

    app.dependency_overrides[get_llm] = lambda: broken
    api = TestClient(app)
    r = upload(api)
    job = api.get(f"/api/jobs/{r.json()['job_id']}")
    assert job.json()["stage"] == "ready"  # rules-only plan, flagged
    plan = api.get(f"/api/care-plans/{job.json()['care_plan_id']}")
    assert plan.json()["needs_human_review"]
    no_secret(r, job, plan)


def test_crashed_job_says_so_without_details(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def crash(*args: object) -> None:
        raise RuntimeError(f"boom with key {SECRETS['SUPABASE_SECRET_KEY']}")

    monkeypatch.setattr("caresetu.api.hybrid", crash)
    r = upload(api)
    job = api.get(f"/api/jobs/{r.json()['job_id']}")
    assert job.json()["stage"] == "failed"
    assert job.json()["error_msg"] == "Processing failed. Try again or check the file."
    assert job.json()["care_plan_id"] is None
    no_secret(r, job)


# --- read the plan ------------------------------------------------------------


def test_plan_has_every_line_with_its_source(api: TestClient) -> None:
    plan = processed(api)
    text = plan["document"]["text"]
    kinds = {line["kind"] for line in plan["lines"]}
    assert kinds == {"medicine", "follow_up", "free_text"}
    assert len({line["line_id"] for line in plan["lines"]}) == len(plan["lines"])
    for line in plan["lines"]:
        start, end = line["source"]["start"], line["source"]["end"]
        assert 0 <= start < end <= len(text), line
        assert set(line) >= {"line_id", "clause_id", "kind", "en", "hi", "source"}
    medicine = first(plan, "medicine")
    assert set(medicine["en"]) == {
        "action",
        "what",
        "how_much",
        "when",
        "how_long",
        "note",
    }
    assert set(medicine["hi"]) == set(medicine["en"])


def test_rules_only_plan_is_flagged_for_review(api: TestClient) -> None:
    plan = processed(api)
    assert plan["status"] == "needs_review"
    assert plan["needs_human_review"] and plan["review"]


@pytest.mark.parametrize(
    "path",
    [
        "/api/jobs/00000000-0000-0000-0000-000000000000",
        "/api/care-plans/00000000-0000-0000-0000-000000000000",
        "/api/care-plans/00000000-0000-0000-0000-000000000000/fridge-sheet.pdf?lang=en",
    ],
)
def test_unknown_ids_are_404(api: TestClient, path: str) -> None:
    assert api.get(path).status_code == 404


def test_flags_are_attached_to_their_lines(api: TestClient, store: MemoryStore) -> None:
    plan = processed(api)
    medicine, free = first(plan, "medicine"), first(plan, "free_text")
    [run] = store.select("verification_runs", care_plan_id=plan["id"])
    results = run["layer_results_json"]
    results["issues"] = [
        {
            "kind": "DOSE_CHANGED",
            "clause_id": medicine["clause_id"],
            "detail": "75 vs 150",
        }
    ]
    results["review"] = [
        f"not simplified (number changed), kept as written: {free['source_text']}",
        "not read (no LLM): STOP/HOLD medicines in text",
    ]
    again = api.get(f"/api/care-plans/{plan['id']}").json()
    by_id = {ln["line_id"]: ln for ln in again["lines"]}
    assert by_id[medicine["line_id"]]["flags"] == ["DOSE_CHANGED: 75 vs 150"]
    # the card shows its text: the flag gives only the reason
    assert by_id[free["line_id"]]["flags"] == [
        "not simplified (number changed), kept as written"
    ]
    assert again["general_flags"] == [results["review"][1]]
    assert all("flags" in ln for ln in again["lines"])


def test_note_naming_a_clause_flags_that_line(
    api: TestClient, store: MemoryStore
) -> None:
    plan = processed(api)
    medicine = first(plan, "medicine")
    [run] = store.select("verification_runs", care_plan_id=plan["id"])
    note = f"{medicine['clause_id']} X: unknown frequency 'BEFORE BKF'"
    run["layer_results_json"]["review"] = [note]
    again = api.get(f"/api/care-plans/{plan['id']}").json()
    flagged = [ln["line_id"] for ln in again["lines"] if note in ln["flags"]]
    assert flagged == [medicine["line_id"]] and note not in again["general_flags"]


# --- edit a line --------------------------------------------------------------


def test_edit_changes_the_line_and_is_audited(
    api: TestClient, store: MemoryStore
) -> None:
    plan = processed(api)
    line = first(plan, "medicine")
    before = line["en"]["how_much"]
    r = api.patch(
        f"/api/care-plans/{plan['id']}/clause/{line['line_id']}",
        json={"lang": "en", "field": "how_much", "text": "Take 2 tablets", **EDIT},
    )
    assert r.status_code == 200, r.text
    assert r.json()["en"]["how_much"] == "Take 2 tablets"
    again = api.get(f"/api/care-plans/{plan['id']}").json()
    assert first(again, "medicine")["en"]["how_much"] == "Take 2 tablets"
    [log] = store.select("review_audit_logs", care_plan_id=plan["id"])
    assert log["action"] == "edit" and log["reviewer_name"] == "Dr Test"
    assert log["clause_id"] == line["clause_id"]
    assert (log["before_text"], log["after_text"]) == (before, "Take 2 tablets")
    assert log["reason"] == EDIT["reason"]


def test_hindi_edit_rebuilds_its_spoken_text(
    api: TestClient, store: MemoryStore
) -> None:
    plan = processed(api)
    line = first(plan, "medicine")
    text = "2 (दो) गोली खाएं"
    r = api.patch(
        f"/api/care-plans/{plan['id']}/clause/{line['line_id']}",
        json={"lang": "hi", "field": "how_much", "text": text, **EDIT},
    )
    assert r.status_code == 200, r.text
    [row] = store.select("care_plans", id=plan["id"])
    index = [ln["line_id"] for ln in plan["lines"] if ln["kind"] == "medicine"].index(
        line["line_id"]
    )
    stored = row["hi_output_json"]["medicines"][index]
    assert stored["display"]["how_much"] == text
    assert stored["tts"]["how_much"] == tts(text) == "2 गोली खाएं"


def test_free_text_and_follow_up_edits(api: TestClient) -> None:
    plan = processed(api)
    for kind in ("free_text", "follow_up"):
        line = first(plan, kind)
        r = api.patch(
            f"/api/care-plans/{plan['id']}/clause/{line['line_id']}",
            json={"lang": "hi", "field": "text", "text": "डॉक्टर को दिखाएं", **EDIT},
        )
        assert r.status_code == 200, r.text
        assert r.json()["hi"]["text"] == "डॉक्टर को दिखाएं"


@pytest.mark.parametrize(
    "change",
    [
        {"lang": "fr"},
        {"field": "dose"},
        {"text": "  "},
        {"reviewer_name": ""},
    ],
)
def test_bad_edits_are_422(api: TestClient, change: dict[str, str]) -> None:
    plan = processed(api)
    line = first(plan, "medicine")
    body = {
        "lang": "en",
        "field": "how_much",
        "text": "Take 2 tablets",
        **EDIT,
    } | change
    r = api.patch(f"/api/care-plans/{plan['id']}/clause/{line['line_id']}", json=body)
    assert r.status_code == 422


def test_edit_of_unknown_line_or_plan_is_404(api: TestClient) -> None:
    plan = processed(api)
    body = {"lang": "en", "field": "how_much", "text": "x", **EDIT}
    assert (
        api.patch(f"/api/care-plans/{plan['id']}/clause/NOPE", json=body).status_code
        == 404
    )
    missing = "/api/care-plans/00000000-0000-0000-0000-000000000000/clause/CL001"
    assert api.patch(missing, json=body).status_code == 404


# --- publish ------------------------------------------------------------------


def test_unread_paragraphs_are_shown_and_need_their_own_tick(api: TestClient) -> None:
    """With no model reply, stop/hold lines in sentences are not on the plan:
    the reviewer must confirm reading the paragraphs, not just the flags."""
    plan = processed(api)
    assert plan["unread_text"] is True
    url = f"/api/care-plans/{plan['id']}/publish"
    r = api.post(url, json=PUBLISH | {"read_text": False})
    assert r.status_code == 422 and "paragraphs" in r.json()["detail"]
    assert api.post(url, json=PUBLISH).status_code == 200


def test_flagged_plan_needs_flags_acknowledged(
    api: TestClient, store: MemoryStore
) -> None:
    plan = processed(api)
    url = f"/api/care-plans/{plan['id']}/publish"
    assert api.post(url, json={"reviewer_name": "Dr Test"}).status_code == 422
    r = api.post(url, json=PUBLISH)
    assert r.status_code == 200 and r.json()["status"] == "published"
    [log] = store.select("review_audit_logs", care_plan_id=plan["id"])
    assert log["action"] == "publish"
    assert api.post(url, json=PUBLISH).status_code == 409


def test_published_plan_cannot_be_edited(api: TestClient) -> None:
    plan = processed(api)
    api.post(
        f"/api/care-plans/{plan['id']}/publish",
        json=PUBLISH,
    )
    line = first(plan, "medicine")
    r = api.patch(
        f"/api/care-plans/{plan['id']}/clause/{line['line_id']}",
        json={"lang": "en", "field": "how_much", "text": "Take 2 tablets", **EDIT},
    )
    assert r.status_code == 409


def test_publish_needs_a_reviewer_name(api: TestClient) -> None:
    plan = processed(api)
    url = f"/api/care-plans/{plan['id']}/publish"
    assert api.post(url, json=PUBLISH | {"reviewer_name": " "}).status_code == 422


# --- fridge sheet -------------------------------------------------------------


def pdf_text(content: bytes) -> str:
    reader = PdfReader(io.BytesIO(content))
    return " ".join(" ".join(p.extract_text() for p in reader.pages).split())


def test_fridge_sheet_shows_edits_and_draft_until_published(api: TestClient) -> None:
    plan = processed(api)
    line = first(plan, "medicine")
    api.patch(
        f"/api/care-plans/{plan['id']}/clause/{line['line_id']}",
        json={"lang": "en", "field": "how_much", "text": "Take 2 tablets", **EDIT},
    )
    url = f"/api/care-plans/{plan['id']}/fridge-sheet.pdf"
    r = api.get(url, params={"lang": "en"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    text = pdf_text(r.content)
    assert "Take 2 tablets" in text and "a doctor must check" in text
    api.post(
        f"/api/care-plans/{plan['id']}/publish",
        json=PUBLISH,
    )
    published = pdf_text(api.get(url, params={"lang": "en"}).content)
    assert "a doctor must check" not in published
    assert api.get(url, params={"lang": "hi"}).status_code == 200


def test_fridge_sheet_lang_is_checked(api: TestClient) -> None:
    plan = processed(api)
    url = f"/api/care-plans/{plan['id']}/fridge-sheet.pdf"
    assert api.get(url, params={"lang": "fr"}).status_code == 422


# --- secrets and browser access ----------------------------------------------


def test_no_response_contains_a_secret(api: TestClient) -> None:
    r = upload(api)
    job = api.get(f"/api/jobs/{r.json()['job_id']}")
    pid = job.json()["care_plan_id"]
    plan = api.get(f"/api/care-plans/{pid}")
    sheet = api.get(f"/api/care-plans/{pid}/fridge-sheet.pdf", params={"lang": "en"})
    missing = api.get("/api/care-plans/nope")
    no_secret(r, job, plan, sheet, missing)


def test_only_the_local_website_may_call_the_api(api: TestClient) -> None:
    def preflight(origin: str) -> Any:
        return api.options(
            "/api/jobs/x",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )

    ok = preflight("http://localhost:3000")
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert (
        "access-control-allow-origin" not in preflight("https://evil.example").headers
    )


@pytest.mark.supabase
def test_round_trip_on_the_real_project() -> None:
    """Upload -> plan -> edit -> publish -> sheet, stored in the hosted project
    (rules only: no Groq tokens). Run with `pytest -m supabase`."""
    from caresetu.store import SupabaseStore

    try:
        real = SupabaseStore.from_env()
    except RuntimeError:
        pytest.skip("SUPABASE_URL / SUPABASE_SECRET_KEY not set")
    app.dependency_overrides[get_store] = lambda: real
    app.dependency_overrides[get_llm] = lambda: None
    try:
        api = TestClient(app)
        plan = processed(api)
        line = first(plan, "medicine")
        r = api.patch(
            f"/api/care-plans/{plan['id']}/clause/{line['line_id']}",
            json={"lang": "en", "field": "how_much", "text": "Take 2 tablets", **EDIT},
        )
        assert r.status_code == 200, r.text
        assert [
            log["action"]
            for log in real.select("review_audit_logs", care_plan_id=plan["id"])
        ] == ["edit"]
        r = api.post(
            f"/api/care-plans/{plan['id']}/publish",
            json=PUBLISH,
        )
        assert r.status_code == 200, r.text
        sheet = api.get(
            f"/api/care-plans/{plan['id']}/fridge-sheet.pdf", params={"lang": "en"}
        )
        assert "Take 2 tablets" in pdf_text(sheet.content)
        # Audio is stored in the private bucket and read back, not made twice.
        from caresetu.api import get_speaker

        fake = FakeSpeaker()
        app.dependency_overrides[get_speaker] = lambda: fake
        url = f"/api/care-plans/{plan['id']}/audio"
        for _ in range(2):
            r = api.get(url, params={"lang": "en"})
            assert r.status_code == 200 and r.content == b"ID3-fake-mp3"
            assert r.headers["content-type"] == "audio/mpeg"
        assert len(fake.calls) == 1
        assert real.download("audio", f"{plan['id']}/missing") is None
    finally:
        app.dependency_overrides.clear()


def test_no_llm_switch_gives_rules_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CARESETU_NO_LLM", "1")
    get_llm.cache_clear()
    try:
        assert get_llm() is None
    finally:
        get_llm.cache_clear()


def test_fridge_sheet_downloads_with_a_file_name(api: TestClient) -> None:
    plan = processed(api)
    url = f"/api/care-plans/{plan['id']}/fridge-sheet.pdf"
    shown = api.get(url, params={"lang": "hi"})
    assert shown.headers["content-disposition"] == "inline"
    saved = api.get(url, params={"lang": "hi", "download": 1})
    assert saved.status_code == 200
    assert saved.headers["content-disposition"] == (
        f'attachment; filename="caresetu-{plan["id"]}-hi.pdf"'
    )


def test_timetable_pdf_is_served_and_downloads(api: TestClient) -> None:
    plan = processed(api)
    url = f"/api/care-plans/{plan['id']}/timetable.pdf"
    shown = api.get(url, params={"lang": "en"})
    assert shown.status_code == 200
    assert shown.headers["content-type"] == "application/pdf"
    assert shown.headers["content-disposition"] == "inline"
    page = PdfReader(io.BytesIO(shown.content)).pages[0]
    assert page.mediabox.width > page.mediabox.height  # landscape
    saved = api.get(url, params={"lang": "hi", "download": 1})
    assert saved.headers["content-disposition"] == (
        f'attachment; filename="caresetu-{plan["id"]}-timetable-hi.pdf"'
    )
    assert api.get("/api/care-plans/nope/timetable.pdf?lang=en").status_code == 404


# --- audio (Chunk 17) ----------------------------------------------------------


class FakeSpeaker:
    """Records what it is asked to say; no engine runs."""

    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[list[str], str]] = []
        self.fail = fail

    def __call__(self, sentences: list[str], lang: str) -> tuple[bytes, str]:
        from caresetu.core.audio import AudioUnavailable

        self.calls.append((sentences, lang))
        if self.fail:
            raise AudioUnavailable("no engine")
        return b"ID3-fake-mp3", "audio/mpeg"


@pytest.fixture
def speaker() -> Iterator[FakeSpeaker]:
    from caresetu.api import get_speaker

    fake = FakeSpeaker()
    app.dependency_overrides[get_speaker] = lambda: fake
    yield fake


def publish_plan(api: TestClient, plan: dict[str, Any]) -> None:
    r = api.post(
        f"/api/care-plans/{plan['id']}/publish",
        json=PUBLISH,
    )
    assert r.status_code == 200, r.text


def test_no_audio_until_published(api: TestClient, speaker: FakeSpeaker) -> None:
    plan = processed(api)
    r = api.get(f"/api/care-plans/{plan['id']}/audio", params={"lang": "hi"})
    assert r.status_code == 409
    assert speaker.calls == []


def test_audio_is_made_once_and_stored(
    api: TestClient, store: MemoryStore, speaker: FakeSpeaker
) -> None:
    plan = processed(api)
    publish_plan(api, plan)
    url = f"/api/care-plans/{plan['id']}/audio"
    for _ in range(2):
        r = api.get(url, params={"lang": "hi"})
        assert r.status_code == 200
        assert r.headers["content-type"] == "audio/mpeg"
        assert r.content == b"ID3-fake-mp3"
    assert len(speaker.calls) == 1 and speaker.calls[0][1] == "hi"
    assert [b for b, p in store.files if p.startswith(plan["id"])] == ["audio"]


def test_audio_says_the_edited_line(api: TestClient, speaker: FakeSpeaker) -> None:
    plan = processed(api)
    line = first(plan, "medicine")
    api.patch(
        f"/api/care-plans/{plan['id']}/clause/{line['line_id']}",
        json={"lang": "en", "field": "how_much", "text": "Take 2 tablets", **EDIT},
    )
    publish_plan(api, plan)
    api.get(f"/api/care-plans/{plan['id']}/audio", params={"lang": "en"})
    said = " ".join(speaker.calls[0][0])
    assert "Take 2 tablets." in said


def test_changed_plan_gets_new_audio(
    api: TestClient, store: MemoryStore, speaker: FakeSpeaker
) -> None:
    plan = processed(api)
    publish_plan(api, plan)
    url = f"/api/care-plans/{plan['id']}/audio"
    api.get(url, params={"lang": "en"})
    row = store.select("care_plans", id=plan["id"])[0]
    en = row["en_output_json"]
    en["medicines"][0]["how_much"] = "Take 3 tablets"
    store.update("care_plans", {"en_output_json": en}, id=plan["id"])
    api.get(url, params={"lang": "en"})
    assert len(speaker.calls) == 2
    assert "Take 3 tablets." in " ".join(speaker.calls[1][0])
    paths = [p for b, p in store.files if b == "audio"]
    assert len(set(paths)) == 2


def test_audio_unavailable_is_503(api: TestClient) -> None:
    from caresetu.api import get_speaker

    app.dependency_overrides[get_speaker] = lambda: FakeSpeaker(fail=True)
    plan = processed(api)
    publish_plan(api, plan)
    r = api.get(f"/api/care-plans/{plan['id']}/audio", params={"lang": "en"})
    assert r.status_code == 503


def test_cors_allows_only_the_website_address(monkeypatch: pytest.MonkeyPatch) -> None:
    from caresetu.api import public_url

    monkeypatch.setenv("PUBLIC_URL", "https://caresetu.example.app/")
    assert public_url() == "https://caresetu.example.app"
    monkeypatch.delenv("PUBLIC_URL")
    monkeypatch.setattr("caresetu.api.load_dotenv", lambda: None)
    assert public_url() == "http://localhost:3000"


NO_TABLE_TEXT = b"""DISCHARGE MEDICATIONS
------------------------------------------
#  Medication         Dose        Route  Frequency
1  Levofloxacin       750 mg      Oral   Once daily
"""


def test_no_medicine_table_blocks_publish_until_confirmed(api: TestClient) -> None:
    r = upload(api, "other_layout.txt", NO_TABLE_TEXT)
    assert r.status_code == 202, r.text
    job = api.get(f"/api/jobs/{r.json()['job_id']}").json()
    plan = api.get(f"/api/care-plans/{job['care_plan_id']}").json()
    assert plan["no_table"] is True
    url = f"/api/care-plans/{plan['id']}/publish"
    r = api.post(url, json=PUBLISH)
    assert r.status_code == 422 and "medicine table" in r.json()["detail"]
    assert api.post(url, json=PUBLISH | {"no_medicines": True}).status_code == 200


def test_a_plan_with_its_table_has_no_table_warning(api: TestClient) -> None:
    assert processed(api)["no_table"] is False


def test_a_flag_on_its_own_line_does_not_repeat_the_line() -> None:
    from caresetu.api import _flag

    text = "Very little urine passed in a day"
    lines: list[dict[str, Any]] = [
        {"clause_id": "CL140", "source_text": text, "kind": "free_text"}
    ]
    why = "kept as written, needs a human (not simplified (RateLimitError))"
    general = _flag(lines, {"review": [f"{why}: {text}"]})
    assert general == [] and lines[0]["flags"] == [why]
