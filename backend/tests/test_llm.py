"""Chunk 34: one chain of models so a quota limit never stops a summary.

Groq main -> Groq backups -> Gemini -> local Ollama (no quota). A model that is
out of quota, down, slow or whose reply was rejected is skipped; a wrong key
is raised, never hidden. Each model is cached under its own id. No test calls
a real API: every model here is a fake.
"""

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from groq import AuthenticationError, BadRequestError, RateLimitError

from caresetu.core.llm import (
    NoModelAvailable,
    _ollama_caller,
    _openai_caller,
    cached,
    chain,
    models_from_env,
)


def _groq_error(cls: type[Exception], status: int) -> Exception:
    request = httpx.Request("POST", "https://api.groq.com")
    response = httpx.Response(status, request=request)
    return cls("error", response=response, body=None)  # type: ignore[call-arg]


def _failing(err: Exception, calls: list[str], name: str) -> Callable[[str], str]:
    def call(_: str) -> str:
        calls.append(name)
        raise err

    return call


def test_the_first_working_model_answers() -> None:
    calls: list[str] = []
    llm = chain(
        [
            ("first", lambda _: "from first"),
            ("second", _failing(AssertionError("unused"), calls, "second")),
        ]
    )
    assert llm("x") == "from first"
    assert calls == []


@pytest.mark.parametrize(
    "err",
    [
        _groq_error(RateLimitError, 429),  # daily quota
        _groq_error(BadRequestError, 400),  # reply rejected (bad JSON)
        httpx.ConnectError("Ollama not running"),
        httpx.ReadTimeout("slow"),
        httpx.HTTPStatusError(
            "busy",
            request=httpx.Request("POST", "https://x"),
            response=httpx.Response(503),
        ),
    ],
)
def test_an_unavailable_model_is_skipped(err: Exception) -> None:
    calls: list[str] = []
    llm = chain([("groq", _failing(err, calls, "groq")), ("next", lambda _: "ok")])
    assert llm("x") == "ok"
    assert calls == ["groq"]


def test_a_wrong_key_is_raised_not_skipped() -> None:
    calls: list[str] = []
    llm = chain(
        [
            ("groq", _failing(_groq_error(AuthenticationError, 401), calls, "groq")),
            ("next", _failing(AssertionError("must not run"), calls, "next")),
        ]
    )
    with pytest.raises(AuthenticationError):
        llm("x")
    assert calls == ["groq"]


def test_when_every_model_is_unavailable_the_error_names_them() -> None:
    calls: list[str] = []
    llm = chain(
        [
            ("groq", _failing(_groq_error(RateLimitError, 429), calls, "groq")),
            ("ollama", _failing(httpx.ConnectError("off"), calls, "ollama")),
        ]
    )
    with pytest.raises(NoModelAvailable, match="groq: RateLimitError; ollama"):
        llm("x")


def test_a_cached_reply_makes_no_call(tmp_path: Path) -> None:
    calls: list[str] = []

    def groq(_: str) -> str:
        calls.append("groq")
        raise _groq_error(RateLimitError, 429)

    def ollama(_: str) -> str:
        calls.append("ollama")
        return "from ollama"

    llm = chain(
        [
            ("groq", cached(groq, "groq-120b", tmp_path)),
            ("ollama", cached(ollama, "ollama-qwen", tmp_path)),
        ]
    )
    assert llm("prompt") == "from ollama"
    assert llm("prompt") == "from ollama"
    # Groq has no cached reply, so it is tried again (its quota may be back);
    # Ollama's reply comes from its own cache file.
    assert calls == ["groq", "ollama", "groq"]


def test_models_from_env_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in {
        "GROQ_API_KEY": "k",
        "GROQ_MODEL": "openai/gpt-oss-120b",
        "GROQ_FALLBACK_MODEL": "openai/gpt-oss-20b, llama-3.3-70b-versatile",
        "MISTRAL_API_KEY": "m",
        "MISTRAL_MODEL": "mistral-large-latest",
        "GEMINI_API_KEY": "g",
        "GEMINI_MODEL": "gemini-x",
        "OLLAMA_MODEL": "qwen2.5:7b",
    }.items():
        monkeypatch.setenv(key, value)
    names = [name for name, _ in models_from_env()]
    assert names == [
        "groq/openai/gpt-oss-120b",
        "groq/openai/gpt-oss-20b",
        "groq/llama-3.3-70b-versatile",
        "mistral/mistral-large-latest",
        "gemini/gemini-x",
        "ollama/qwen2.5:7b",
    ]


def test_models_from_env_skips_what_is_not_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in ["GROQ_API_KEY", "GROQ_MODEL", "GROQ_FALLBACK_MODEL", "MISTRAL_API_KEY",
                "MISTRAL_MODEL", "GEMINI_API_KEY", "GEMINI_MODEL"]:  # fmt: skip
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:7b")
    assert [name for name, _ in models_from_env()] == ["ollama/qwen2.5:7b"]


def test_ollama_gets_a_context_long_enough_for_a_summary() -> None:
    """Ollama's default context (a few thousand tokens) would silently cut a
    6,500-token summary."""
    sent: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": '{"a": 1}'}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    reply = _ollama_caller("http://localhost:11434", "qwen2.5:7b", client)("prompt")
    assert reply == '{"a": 1}'
    assert sent["format"] == "json"
    assert sent["stream"] is False
    assert sent["options"] == {"temperature": 0, "num_ctx": 16384}


def test_openai_style_caller_asks_for_json() -> None:
    sent: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        sent["auth"] = request.headers["authorization"]
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert _openai_caller("https://x/v1", "key", "gemini-x", client)("p") == "{}"
    assert sent["response_format"] == {"type": "json_object"}
    assert (sent["model"], sent["temperature"], sent["auth"]) == (
        "gemini-x",
        0,
        "Bearer key",
    )
