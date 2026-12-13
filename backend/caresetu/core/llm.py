"""The Gemini client and the on-disk cache for LLM replies.

Each reply is cached by sha256(model id + full prompt). The prompt holds the
source blocks and the prompt rules (versioned by extract.PROMPT_VERSION), so a
change to either misses the cache; a rerun on the same input makes no call.
"""

import hashlib
import os
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

from caresetu.core.extract import LLM, PROMPT_VERSION


def gemini_from_env() -> tuple[LLM, str]:
    """A Gemini caller and its model id, from GEMINI_API_KEY and GEMINI_MODEL in .env."""
    load_dotenv()
    key, model = os.environ.get("GEMINI_API_KEY"), os.environ.get("GEMINI_MODEL")
    if not key or not model:
        raise RuntimeError(
            "Set GEMINI_API_KEY and GEMINI_MODEL in .env (see .env.example)"
        )
    client = genai.Client(api_key=key)
    config = types.GenerateContentConfig(
        response_mime_type="application/json", temperature=0
    )

    def call(prompt: str) -> str:
        reply = client.models.generate_content(
            model=model, contents=prompt, config=config
        )
        return reply.text or ""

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
