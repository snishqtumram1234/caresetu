"""The main-model → fallback-model switch (e.g. gpt-oss-120b → gpt-oss-20b).

The second model is used ONLY when the first is rate-limited (its separate
daily token budget buys more room). Each model is cached under its own id, so a
switch never serves one model's reply as another's, and any error that is not a
rate limit is raised, never hidden behind a quiet model change.
"""

from pathlib import Path

import httpx
import pytest
from groq import RateLimitError

from caresetu.core.llm import cached, with_fallback


def rate_limited() -> RateLimitError:
    request = httpx.Request("POST", "https://api.groq.com")
    return RateLimitError(
        "daily limit", response=httpx.Response(429, request=request), body=None
    )


def test_primary_is_used_when_it_works() -> None:
    def fallback(_: str) -> str:
        raise AssertionError("the fallback must not run when the main model works")

    assert with_fallback(lambda _: "primary", fallback)("x") == "primary"


def test_fallback_is_used_on_a_rate_limit() -> None:
    def primary(_: str) -> str:
        raise rate_limited()

    assert with_fallback(primary, lambda _: "fallback")("x") == "fallback"


def test_other_errors_are_not_hidden_by_a_switch() -> None:
    def primary(_: str) -> str:
        raise ValueError("bad reply")  # a parse failure must still surface

    with pytest.raises(ValueError):
        with_fallback(primary, lambda _: "fallback")("x")


def test_each_model_is_cached_under_its_own_id(tmp_path: Path) -> None:
    calls = {"primary": 0, "fallback": 0}

    def primary(_: str) -> str:
        calls["primary"] += 1
        raise rate_limited()

    def fallback(_: str) -> str:
        calls["fallback"] += 1
        return "from the fallback model"

    llm = with_fallback(
        cached(primary, "main-120b", tmp_path),
        cached(fallback, "fallback-20b", tmp_path),
    )
    assert llm("prompt") == "from the fallback model"
    # Second time: the fallback's reply is served from its own cache file, so the
    # fallback model is not asked again. The main model has no cache entry (it
    # never produced a reply), so it is retried in case its budget is back.
    assert llm("prompt") == "from the fallback model"
    assert calls == {"primary": 2, "fallback": 1}
