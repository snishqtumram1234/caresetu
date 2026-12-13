"""Chunk 11: the 5 tables and 3 buckets are locked to the backend.

Runs against the hosted Supabase project in .env (no Docker, no local stack):
the secret key from .env, the browser (publishable) key from
frontend/.env.local. Deselected by default; run with `pytest -m supabase`.
Every run adds test rows (filename "test.pdf"); audit rows cannot be deleted.
"""

import uuid
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.supabase

ROOT = Path(__file__).resolve().parents[2]
TABLES = [
    "documents",
    "jobs",
    "care_plans",
    "verification_runs",
    "review_audit_logs",
]
BUCKETS = ["uploads", "pdfs", "audio"]


def read_env(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    lines = path.read_text(encoding="utf-8").splitlines()
    pairs = (l.split("=", 1) for l in lines if "=" in l and not l.startswith("#"))
    return {k.strip(): v.strip().strip('"') for k, v in pairs}


@pytest.fixture(scope="module")
def keys() -> dict[str, str]:
    env = read_env(ROOT / ".env") | read_env(ROOT / "frontend" / ".env.local")
    url = env.get("SUPABASE_URL", "").split("/rest/v1")[0]  # base URL only
    secret = env.get("SUPABASE_SECRET_KEY", "")
    browser = env.get("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "")
    if not (url and secret and browser):
        pytest.skip("Supabase URL / secret / publishable key not in .env files")
    return {"url": url, "service": secret, "anon": browser}


def client(keys: dict[str, str], role: str) -> httpx.Client:
    # sb_publishable_ / sb_secret_ keys go in the apikey header only.
    return httpx.Client(
        base_url=keys["url"], headers={"apikey": keys[role]}, timeout=30
    )


def new_document(backend: httpx.Client) -> str:
    row = {
        "content_sha256": uuid.uuid4().hex,
        "filename": "test.pdf",
        "raw_text": "RBS > 200",
    }
    r = backend.post(
        "/rest/v1/documents", json=row, headers={"Prefer": "return=representation"}
    )
    assert r.status_code == 201, r.text
    return str(r.json()[0]["id"])


def new_care_plan(backend: httpx.Client) -> str:
    row = {"document_id": new_document(backend), "version": 1, "status": "draft"}
    r = backend.post(
        "/rest/v1/care_plans", json=row, headers={"Prefer": "return=representation"}
    )
    assert r.status_code == 201, r.text
    return str(r.json()[0]["id"])


@pytest.mark.parametrize("table", TABLES)
def test_backend_can_read_every_table(keys: dict[str, str], table: str) -> None:
    r = client(keys, "service").get(f"/rest/v1/{table}?limit=1")
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("table", TABLES)
def test_browser_key_cannot_read(keys: dict[str, str], table: str) -> None:
    backend = client(keys, "service")
    assert backend.get(f"/rest/v1/{table}?limit=1").status_code == 200  # exists
    new_care_plan(backend)  # so a leak would show rows
    r = client(keys, "anon").get(f"/rest/v1/{table}")
    assert r.status_code in (401, 403) or r.json() == [], r.text


@pytest.mark.parametrize("table", TABLES)
def test_browser_key_cannot_write(keys: dict[str, str], table: str) -> None:
    assert client(keys, "service").get(f"/rest/v1/{table}?limit=1").status_code == 200
    r = client(keys, "anon").post(f"/rest/v1/{table}", json={})
    assert r.status_code in (401, 403), r.text


def test_backend_writes_and_reads_a_care_plan(keys: dict[str, str]) -> None:
    backend = client(keys, "service")
    plan_id = new_care_plan(backend)
    r = backend.get(f"/rest/v1/care_plans?id=eq.{plan_id}")
    assert r.status_code == 200 and r.json()[0]["status"] == "draft"


def test_care_plan_status_is_checked(keys: dict[str, str]) -> None:
    backend = client(keys, "service")
    row = {"document_id": new_document(backend), "version": 1, "status": "maybe"}
    assert backend.post("/rest/v1/care_plans", json=row).status_code == 400


def test_job_progress_is_0_to_100(keys: dict[str, str]) -> None:
    backend = client(keys, "service")
    row = {"document_id": new_document(backend), "stage": "queued", "progress_pct": 101}
    assert backend.post("/rest/v1/jobs", json=row).status_code == 400


def test_audit_log_can_be_added_to_but_never_changed(keys: dict[str, str]) -> None:
    backend = client(keys, "service")
    row = {
        "care_plan_id": new_care_plan(backend),
        "reviewer_name": "Dr Test",
        "action": "edit",
        "clause_id": "CL001",
        "before_text": "1 TAB",
        "after_text": "2 TAB",
        "reason": "test",
    }
    r = backend.post(
        "/rest/v1/review_audit_logs",
        json=row,
        headers={"Prefer": "return=representation"},
    )
    assert r.status_code == 201, r.text
    log_id = r.json()[0]["id"]
    where = f"/rest/v1/review_audit_logs?id=eq.{log_id}"
    assert backend.patch(where, json={"after_text": "3 TAB"}).status_code in (401, 403)
    assert backend.delete(where).status_code in (401, 403)
    assert backend.get(where).json()[0]["after_text"] == "2 TAB"


@pytest.mark.parametrize("bucket", BUCKETS)
def test_buckets_are_private(keys: dict[str, str], bucket: str) -> None:
    backend = client(keys, "service")
    r = backend.get(f"/storage/v1/bucket/{bucket}")
    assert r.status_code == 200, r.text
    assert r.json()["public"] is False
    name = f"test/{uuid.uuid4().hex}.txt"
    r = backend.post(
        f"/storage/v1/object/{bucket}/{name}",
        content=b"patient data",
        headers={"Content-Type": "text/plain"},
    )
    assert r.status_code == 200, r.text
    anon = client(keys, "anon")
    assert anon.get(f"/storage/v1/object/{bucket}/{name}").status_code >= 400
    assert anon.get(f"/storage/v1/object/public/{bucket}/{name}").status_code >= 400
    listed = anon.post(f"/storage/v1/object/list/{bucket}", json={"prefix": "test"})
    assert listed.status_code >= 400 or listed.json() == []
    upload = anon.post(
        f"/storage/v1/object/{bucket}/test/anon.txt",
        content=b"x",
        headers={"Content-Type": "text/plain"},
    )
    assert upload.status_code >= 400
