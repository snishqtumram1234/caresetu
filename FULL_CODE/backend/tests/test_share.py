"""Chunk 18: the QR share link. A bare GET shows no patient data; the PIN is
stored only as a hash; wrong PINs lock the link (429) and 20 disable it."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from caresetu.api import app, get_now
from caresetu.share import check_pin, hash_pin
from caresetu.store import MemoryStore
from tests.test_api import api, processed, publish_plan, store  # noqa: F401

T0 = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock(api: TestClient) -> Iterator[Clock]:  # noqa: F811
    c = Clock()
    app.dependency_overrides[get_now] = lambda: c()
    yield c


def shared(api: TestClient, pin: bool = True) -> dict[str, Any]:  # noqa: F811
    plan = processed(api)
    publish_plan(api, plan)
    r = api.post(f"/api/care-plans/{plan['id']}/share", json={"pin": pin})
    assert r.status_code == 200, r.text
    return {**r.json(), "plan_id": plan["id"]}


def unlock(api: TestClient, token: str, pin: str | None) -> Any:  # noqa: F811
    return api.post(f"/api/share/{token}/unlock", json={"pin": pin})


def wrong(pin: str) -> str:
    return "0000" if pin != "0000" else "1111"


def test_no_share_link_for_a_draft(api: TestClient) -> None:  # noqa: F811
    plan = processed(api)
    r = api.post(f"/api/care-plans/{plan['id']}/share", json={"pin": True})
    assert r.status_code == 409


def test_token_is_long_and_random_and_pin_is_4_digits(
    api: TestClient,  # noqa: F811
    store: MemoryStore,  # noqa: F811
) -> None:
    s = shared(api)
    assert len(s["token"]) >= 40 and s["url"].endswith(f"/s/{s['token']}")
    assert len(s["pin"]) == 4 and s["pin"].isdigit()
    row = store.select("care_plans", id=s["plan_id"])[0]
    assert row["share_token"] == s["token"]
    assert row["share_pin_hash"].startswith("pbkdf2_sha256$")  # only a hash
    assert all(v != s["pin"] for v in row.values())
    assert check_pin(s["pin"], row["share_pin_hash"])


def test_bare_get_has_no_patient_data(api: TestClient) -> None:  # noqa: F811
    s = shared(api)
    r = api.get(f"/api/share/{s['token']}")
    assert r.status_code == 200
    assert r.json() == {"pin_required": True}
    assert "noindex" in r.headers["x-robots-tag"]
    assert r.headers["cache-control"] == "no-store"
    for word in ("CLOPIDOGREL", "Clopidogrel", "ECOSPRIN", s["plan_id"], "FAKE01"):
        assert word not in r.text


def test_unknown_token_is_404(api: TestClient) -> None:  # noqa: F811
    assert api.get("/api/share/nope").status_code == 404
    assert unlock(api, "nope", "1234").status_code == 404


def test_right_pin_unlocks_the_sheet(api: TestClient) -> None:  # noqa: F811
    s = shared(api)
    r = unlock(api, s["token"], s["pin"])
    assert r.status_code == 200
    body = r.json()
    assert body["plan_id"] == s["plan_id"]
    assert "CLOPIDOGREL" in body["sheets"]["en"].upper()
    assert "CLOPIDOGREL" in body["sheets"]["hi"].upper()  # names as printed
    assert r.headers["cache-control"] == "no-store"


def test_wrong_pin_is_401(api: TestClient, clock: Clock) -> None:  # noqa: F811
    s = shared(api)
    r = unlock(api, s["token"], wrong(s["pin"]))
    assert r.status_code == 401 and "CLOPIDOGREL" not in r.text.upper()
    assert unlock(api, s["token"], None).status_code == 401


def test_five_wrong_pins_lock_the_link_for_15_minutes(
    api: TestClient,  # noqa: F811
    clock: Clock,
) -> None:
    s = shared(api)
    codes = [unlock(api, s["token"], wrong(s["pin"])).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 401, 429]
    locked = unlock(api, s["token"], s["pin"])  # even the right PIN waits
    assert locked.status_code == 429
    assert 0 < int(locked.headers["retry-after"]) <= 15 * 60
    clock.now = T0 + timedelta(minutes=15, seconds=1)
    assert unlock(api, s["token"], s["pin"]).status_code == 200


def test_twenty_wrong_pins_disable_the_link(
    api: TestClient,  # noqa: F811
    clock: Clock,
) -> None:
    s = shared(api)
    for _ in range(4):
        for _ in range(5):
            unlock(api, s["token"], wrong(s["pin"]))
        clock.now += timedelta(minutes=16)
    r = unlock(api, s["token"], s["pin"])
    assert r.status_code == 429 and "retry-after" not in r.headers
    clock.now += timedelta(days=30)
    assert unlock(api, s["token"], s["pin"]).status_code == 429


def test_a_new_link_disables_the_old_one(api: TestClient) -> None:  # noqa: F811
    s = shared(api)
    again = api.post(f"/api/care-plans/{s['plan_id']}/share", json={"pin": True})
    assert again.status_code == 200
    assert api.get(f"/api/share/{s['token']}").status_code == 404
    new = again.json()
    assert unlock(api, new["token"], new["pin"]).status_code == 200


def test_link_without_a_pin(api: TestClient) -> None:  # noqa: F811
    s = shared(api, pin=False)
    assert s["pin"] is None
    assert api.get(f"/api/share/{s['token']}").json() == {"pin_required": False}
    assert unlock(api, s["token"], None).status_code == 200


def test_pin_hash_is_salted() -> None:
    a, b = hash_pin("1234"), hash_pin("1234")
    assert a != b and check_pin("1234", a) and check_pin("1234", b)
    assert not check_pin("1235", a) and not check_pin("", a)


@pytest.mark.supabase
def test_share_on_the_real_project() -> None:
    """Link, gate, lock and unlock with rows in the hosted project (rules only:
    no Groq tokens). Run with `pytest -m supabase`."""
    from caresetu.api import get_llm, get_store
    from caresetu.store import SupabaseStore

    try:
        real = SupabaseStore.from_env()
    except RuntimeError:
        pytest.skip("SUPABASE_URL / SUPABASE_SECRET_KEY not set")
    c = Clock()
    app.dependency_overrides[get_store] = lambda: real
    app.dependency_overrides[get_llm] = lambda: None
    app.dependency_overrides[get_now] = lambda: c()
    try:
        client = TestClient(app)
        s = shared(client)
        assert client.get(f"/api/share/{s['token']}").json() == {"pin_required": True}
        codes = [
            unlock(client, s["token"], wrong(s["pin"])).status_code for _ in range(5)
        ]
        assert codes == [401, 401, 401, 401, 429]
        assert unlock(client, s["token"], s["pin"]).status_code == 429
        row = real.select("care_plans", id=s["plan_id"])[0]
        assert row["share_failed"] == 5 and row["share_locked_until"]
        assert row["share_pin_hash"].startswith("pbkdf2_sha256$")
        assert all(v != s["pin"] for v in row.values())
        c.now = T0 + timedelta(minutes=16)
        assert unlock(client, s["token"], s["pin"]).status_code == 200
        assert real.select("care_plans", id=s["plan_id"])[0]["share_failed"] == 0
    finally:
        app.dependency_overrides.clear()


# --- QR on the fridge sheet --------------------------------------------------


def test_sheet_has_a_qr_only_with_a_share_link() -> None:
    from caresetu.core.fridge import LABELS, sheet_html
    from caresetu.core.repair import finish
    from caresetu.demo import fake01

    case = fake01()
    res = finish(case.doc, case.plan, [], None)
    for lang in ("en", "hi"):
        plain = sheet_html(res, lang)
        assert 'class="qr"' not in plain and LABELS[lang]["scan"] not in plain
        with_qr = sheet_html(res, lang, share_url="http://localhost:3000/s/abc")
        assert 'class="qr"' in with_qr and "data:image/svg+xml" in with_qr
        assert LABELS[lang]["scan"] in with_qr


def test_published_sheet_pdf_shows_the_qr_after_sharing(
    api: TestClient,  # noqa: F811
) -> None:
    from caresetu.core.fridge import LABELS
    from tests.test_api import pdf_text

    plan = processed(api)
    publish_plan(api, plan)
    url = f"/api/care-plans/{plan['id']}/fridge-sheet.pdf"
    scan = " ".join(LABELS["en"]["scan"].split())
    assert scan not in pdf_text(api.get(url, params={"lang": "en"}).content)
    api.post(f"/api/care-plans/{plan['id']}/share", json={"pin": True})
    assert scan in pdf_text(api.get(url, params={"lang": "en"}).content)
