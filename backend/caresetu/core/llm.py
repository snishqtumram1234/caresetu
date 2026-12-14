"""The LLM chain (Chunk 34) and the on-disk cache for LLM replies.

Groq main model -> Groq backups (GROQ_FALLBACK_MODEL, comma-separated) ->
Gemini -> Ollama on this computer, which has no quota. A model that is out of
quota, down, slow or whose reply was rejected is skipped; when every model is,
the caller keeps the code-only plan, marked for review.

Each reply is cached by sha256(model id + full prompt). The prompt holds the
source blocks and the prompt rules (versioned by extract.PROMPT_VERSION), so a
change to either misses the cache; a rerun on the same input makes no call.

The free tier allows ~200,000 tokens a day per model, and one summary uses about
6,500, so ~30 a day. GROQ_FALLBACK_MODEL (a second free model, e.g.
openai/gpt-oss-20b) has its own daily budget: when the main model is rate-limited
we use it, which roughly doubles the summaries we can read in a day. This is one
account within Groq's limits, not many keys.
"""

import hashlib
import logging
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv
from groq import (
    APIConnectionError,
    BadRequestError,
    Groq,
    InternalServerError,
    RateLimitError,
)

from caresetu.core.extract import LLM, PROMPT_VERSION

log = logging.getLogger(__name__)
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
MISTRAL_URL = "https://api.mistral.ai/v1"
OLLAMA_URL = "http://localhost:11434"
# A summary prompt is about 6,500 tokens and the reply up to a few thousand.
OLLAMA_CONTEXT = 16384
# A small model on a laptop is slow: a summary can take minutes.
OLLAMA_TIMEOUT = 600
ENV_KEYS = [
    "GROQ_API_KEY",
    "GROQ_MODEL",
    "GROQ_FALLBACK_MODEL",
    "MISTRAL_API_KEY",
    "MISTRAL_MODEL",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "OLLAMA_URL",
    "OLLAMA_MODEL",
]


class NoModelAvailable(RuntimeError):
    """Every model in the chain was out of quota, down or rejected the reply."""


def _caller(key: str, model: str) -> LLM:
    # The SDK waits and retries on a per-minute rate limit (429) and server
    # errors; a per-day limit it cannot wait out, so it raises RateLimitError.
    client = Groq(api_key=key, max_retries=5)

    def call(prompt: str) -> str:
        reply = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            # Free tier allows 8,000 tokens a minute: keep the hidden reasoning short.
            reasoning_effort="low",
            response_format={"type": "json_object"},
        )
        return reply.choices[0].message.content or ""

    return call


def groq_from_env() -> tuple[LLM, str]:
    """A Groq caller and its model id, from GROQ_API_KEY and GROQ_MODEL in .env."""
    load_dotenv()
    key, model = os.environ.get("GROQ_API_KEY"), os.environ.get("GROQ_MODEL")
    if not key or not model:
        raise RuntimeError("Set GROQ_API_KEY and GROQ_MODEL in .env (see .env.example)")
    return _caller(key, model), model


def cached(llm: LLM, model_id: str, cache_dir: Path) -> LLM:
    def call(prompt: str) -> str:
        key = f"{PROMPT_VERSION}\n{model_id}\n{prompt}".encode()
        path = cache_dir / f"{hashlib.sha256(key).hexdigest()}.txt"
        if path.exists():
            return path.read_text(encoding="utf-8")
        reply = llm(prompt)
        cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(reply, encoding="utf-8")
        return reply

    return call


def chain(models: list[tuple[str, LLM]]) -> LLM:
    """The first model that answers. One that is out of quota, down, slow or
    whose reply was rejected is skipped; any other error (a wrong key, a bug)
    is raised, never hidden behind a quiet switch."""

    def call(prompt: str) -> str:
        skipped = []
        for name, llm in models:
            try:
                reply = llm(prompt)
            except Exception as err:
                if not _unavailable(err):
                    raise
                # The error type only: a provider's message can quote the key.
                skipped.append(f"{name}: {type(err).__name__}")
                log.warning(
                    "LLM %s unavailable (%s), trying the next", name, skipped[-1]
                )
                continue
            log.info("LLM reply from %s", name)
            return reply
        raise NoModelAvailable("; ".join(skipped) or "no model set in .env")

    return call


def _unavailable(err: Exception) -> bool:
    if isinstance(
        err,
        RateLimitError | BadRequestError | APIConnectionError | InternalServerError,
    ):
        return True  # APITimeoutError is an APIConnectionError
    if isinstance(err, httpx.TransportError):  # not running, timed out
        return True
    if isinstance(err, httpx.HTTPStatusError):
        status = err.response.status_code
        return status in (400, 429) or status >= 500
    return False


def _openai_caller(
    base_url: str, key: str, model: str, client: httpx.Client | None = None
) -> LLM:
    """Any OpenAI-style chat API (Gemini offers one), through httpx."""
    http = client or httpx.Client(timeout=120)

    def call(prompt: str) -> str:
        reply = http.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
                "response_format": {"type": "json_object"},
            },
        )
        reply.raise_for_status()
        return str(reply.json()["choices"][0]["message"]["content"] or "")

    return call


def _ollama_caller(url: str, model: str, client: httpx.Client | None = None) -> LLM:
    """A model on this computer: no quota. Its default context is a few
    thousand tokens, which would silently cut a summary, so it is set here."""
    http = client or httpx.Client(timeout=OLLAMA_TIMEOUT)

    def call(prompt: str) -> str:
        reply = http.post(
            f"{url}/api/chat",
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "format": "json",
                "options": {"temperature": 0, "num_ctx": OLLAMA_CONTEXT},
            },
        )
        reply.raise_for_status()
        return str(reply.json()["message"]["content"] or "")

    return call


def models_from_env() -> list[tuple[str, LLM]]:
    """The chain from .env, in order; a model whose settings are empty is left out."""
    load_dotenv()
    env = {k: (os.environ.get(k) or "").strip() for k in ENV_KEYS}
    models: list[tuple[str, LLM]] = []
    if env["GROQ_API_KEY"]:
        names = [env["GROQ_MODEL"], *env["GROQ_FALLBACK_MODEL"].split(",")]
        for model in dict.fromkeys(m.strip() for m in names if m.strip()):
            models.append((f"groq/{model}", _caller(env["GROQ_API_KEY"], model)))
    if env["MISTRAL_API_KEY"] and env["MISTRAL_MODEL"]:
        mistral = _openai_caller(
            MISTRAL_URL, env["MISTRAL_API_KEY"], env["MISTRAL_MODEL"]
        )
        models.append((f"mistral/{env['MISTRAL_MODEL']}", mistral))
    if env["GEMINI_API_KEY"] and env["GEMINI_MODEL"]:
        gemini = _openai_caller(GEMINI_URL, env["GEMINI_API_KEY"], env["GEMINI_MODEL"])
        models.append((f"gemini/{env['GEMINI_MODEL']}", gemini))
    if env["OLLAMA_MODEL"]:
        url = env["OLLAMA_URL"] or OLLAMA_URL
        models.append(
            (f"ollama/{env['OLLAMA_MODEL']}", _ollama_caller(url, env["OLLAMA_MODEL"]))
        )
    return models


def llm_from_env(cache_dir: Path) -> LLM:
    """Every model in .env, in order, each through the disk cache under its own
    id (a switch never serves one model's reply as another's)."""
    # Groq replies keep their bare model id, so replies cached before the chain
    # still count.
    models = [
        (name, cached(llm, name.removeprefix("groq/"), cache_dir))
        for name, llm in models_from_env()
    ]
    if not models:
        raise RuntimeError("Set a model in .env (see .env.example)")
    return chain(models)
