"""The Groq client and the on-disk cache for LLM replies.

Each reply is cached by sha256(model id + full prompt). The prompt holds the
source blocks and the prompt rules (versioned by extract.PROMPT_VERSION), so a
change to either misses the cache; a rerun on the same input makes no call.
"""

import hashlib
import os
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq

from caresetu.core.extract import LLM, PROMPT_VERSION


def groq_from_env() -> tuple[LLM, str]:
    """A Groq caller and its model id, from GROQ_API_KEY and GROQ_MODEL in .env."""
    load_dotenv()
    key, model = os.environ.get("GROQ_API_KEY"), os.environ.get("GROQ_MODEL")
    if not key or not model:
        raise RuntimeError("Set GROQ_API_KEY and GROQ_MODEL in .env (see .env.example)")
    # The SDK waits and retries on "rate limit" (429) and server errors.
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

    return call, model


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
