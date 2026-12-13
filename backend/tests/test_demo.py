"""Chunk 15: page 3's demo buttons and scorecard. Each button breaks a clean
case one way; the real checker must catch it with that mutation's own kind."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from caresetu.api import SCORES, app
from caresetu.core.verify import (
    DOSE_CHANGED,
    FREQUENCY_CHANGED,
    INVENTED,
    MISSING,
    NEGATION_EN,
    NEGATION_HI,
)

api = TestClient(app)

CATCH = {
    "drop_medicine": MISSING,
    "alter_dose": DOSE_CHANGED,
    "shift_frequency": FREQUENCY_CHANGED,
    "inject_timing": INVENTED,
    "flip_english": NEGATION_EN,
    "flip_hindi": NEGATION_HI,
}


@pytest.mark.parametrize(("name", "kind"), CATCH.items())
def test_each_button_is_caught_with_its_own_kind(name: str, kind: str) -> None:
    r = api.post(f"/api/demo/mutate/{name}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["clean_issues"] == []
    assert kind in {i["kind"] for i in body["issues"]}
    assert body["before"] and body["after"] and body["before"] != body["after"]
    assert body["next_step"]


def test_the_six_buttons_are_listed() -> None:
    assert list(api.get("/api/demo/mutations").json()) == list(CATCH)


def test_unknown_mutation_is_404() -> None:
    assert api.post("/api/demo/mutate/delete_everything").status_code == 404


def test_scores_are_served_as_written_and_labelled() -> None:
    body = api.get("/api/scores").json()
    assert body == json.loads(Path(SCORES).read_text(encoding="utf-8"))
    assert "not" in body["note"].lower() and "evaluate.py" in body["note"]
    for run in body["runs"]:
        assert 0 <= run["correct"] <= run["total"]
