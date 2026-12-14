"""Chunk 19: errors go to Sentry without any patient text. Only the error type
and code locations leave the server; messages, request data (URLs hold share
tokens), breadcrumbs and variables are dropped."""

import json
from typing import Any, cast

import pytest
import sentry_sdk
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport
from sentry_sdk.types import Event

from caresetu.monitoring import init_sentry, scrub

SOURCE = "TAB. CLOPIDOGREL 75 MG MORNING"
TOKEN = "share-token-SECRET-abc"


def test_scrub_keeps_only_the_error_type_and_code_locations() -> None:
    event: dict[str, Any] = {
        "event_id": "e1",
        "level": "error",
        "platform": "python",
        "timestamp": "2026-12-14T10:00:00Z",
        "message": SOURCE,
        "logentry": {"message": SOURCE},
        "request": {
            "url": f"https://api/api/share/{TOKEN}/unlock",
            "data": {"pin": "1234"},
        },
        "breadcrumbs": {"values": [{"message": SOURCE}]},
        "extra": {"text": SOURCE},
        "user": {"ip_address": "1.2.3.4"},
        "transaction": f"/api/share/{TOKEN}/unlock",
        "exception": {
            "values": [
                {
                    "type": "ValueError",
                    "value": f"could not parse {SOURCE}",
                    "module": "builtins",
                    "stacktrace": {
                        "frames": [
                            {
                                "filename": "caresetu/core/hybrid.py",
                                "module": "caresetu.core.hybrid",
                                "function": "hybrid",
                                "lineno": 42,
                                "in_app": True,
                                "vars": {"text": SOURCE},
                                "context_line": f"x = '{SOURCE}'",
                            }
                        ]
                    },
                }
            ]
        },
    }
    out = scrub(cast(Event, event), {})
    assert out is not None
    text = json.dumps(out)
    for secret in (SOURCE, "CLOPIDOGREL", TOKEN, "1234", "1.2.3.4"):
        assert secret not in text, secret
    exc = out["exception"]["values"][0]
    assert exc["type"] == "ValueError"
    assert exc["stacktrace"]["frames"][0] == {
        "filename": "caresetu/core/hybrid.py",
        "module": "caresetu.core.hybrid",
        "function": "hybrid",
        "lineno": 42,
        "in_app": True,
    }


class Capture(Transport):
    def __init__(self) -> None:
        self.sent: list[str] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.sent.append(envelope.serialize().decode("utf-8", "replace"))


def test_real_sdk_sends_no_patient_text(monkeypatch: pytest.MonkeyPatch) -> None:
    capture = Capture()
    monkeypatch.setenv("SENTRY_DSN", "https://public@example.invalid/1")
    assert init_sentry(transport=capture)
    try:

        def parse(text: str) -> None:
            raise ValueError(f"could not parse {text}")

        try:
            parse(SOURCE)
        except ValueError as err:
            with sentry_sdk.new_scope() as scope:
                scope.set_extra("text", SOURCE)
                sentry_sdk.add_breadcrumb(message=SOURCE)
                sentry_sdk.capture_exception(err)
        sentry_sdk.flush()
        sent = "\n".join(capture.sent)
        assert "ValueError" in sent
        assert "CLOPIDOGREL" not in sent
    finally:
        sentry_sdk.init()  # no DSN: off again for the other tests


def test_no_dsn_means_no_sentry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SENTRY_DSN", "")
    assert init_sentry() is False


def test_server_start_turns_sentry_on(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from caresetu import api

    calls: list[bool] = []
    monkeypatch.setattr(api, "init_sentry", lambda: calls.append(True))
    with TestClient(api.app):  # runs the start-up, as uvicorn does
        pass
    assert calls == [True]
