"""The Groq client and the on-disk cache for LLM replies.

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
import os
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq, RateLimitError

from caresetu.core.extract import LLM, PROMPT_VERSION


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


def with_fallback(primary: LLM, fallback: LLM) -> LLM:
    """Use `fallback` only when `primary` is rate-limited (e.g. the daily token
    limit). Any other error from `primary` is raised, never hidden by a switch."""

    def call(prompt: str) -> str:
        try:
            return primary(prompt)
        except RateLimitError:
            return fallback(prompt)

    return call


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


def groq_cached_from_env(cache_dir: Path) -> LLM:
    """The main Groq model with the disk cache, and GROQ_FALLBACK_MODEL (if set)
    for when the main model is rate-limited. Each model is cached under its own
    id, so a switch never returns another model's reply."""
    primary, model = groq_from_env()
    llm = cached(primary, model, cache_dir)
    key, fallback_model = (
        os.environ.get("GROQ_API_KEY"),
        os.environ.get("GROQ_FALLBACK_MODEL"),
    )
    if key and fallback_model and fallback_model != model:
        fallback = cached(_caller(key, fallback_model), fallback_model, cache_dir)
        llm = with_fallback(llm, fallback)
    return llm
