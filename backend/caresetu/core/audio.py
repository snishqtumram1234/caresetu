"""Stretch goal 2: the care plan read aloud (English or Hindi).

The script is built only from what was checked: the Hindi tts lines (units in
Hindi words, numbers said once), the English template lines, the checked
simplified text, or the source text as written where nothing passed. Headings
are the fridge sheet's checked labels. Inside Hindi, every run of English
letters (drug names, text kept as written) is said by the English voice, never
guessed into Devanagari. Capital words are said as words ("AUGMENTIN" ->
"Augmentin"); only the letter case changes.

Engines: ElevenLabs (API key ELEVEN_LABS_API, free tier, non-commercial) and,
if that is missing or fails, Piper offline (male voices in .cache/voices).
The ElevenLabs free tier may use the text for training unless that setting is
off: send only demo data.
"""

import io
import logging
import os
import re
import wave
from collections.abc import Callable
from pathlib import Path
from typing import cast

import httpx
from dotenv import dotenv_values

from caresetu.core.fridge import LABELS
from caresetu.core.hindi import tts
from caresetu.core.repair import Result
from caresetu.core.schema import MedAction
from caresetu.core.simplify import as_read

Segment = tuple[str, str]  # (voice "en" | "hi", text)
Engine = Callable[[list[Segment], str], bytes]

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[3]
VOICES = ROOT / ".cache" / "voices"
PIPER = {"en": "en_US-norman-medium", "hi": "hi_IN-rohan-medium"}
ELEVEN_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice}"
ELEVEN_MODEL = "eleven_flash_v2_5"  # half the credits of multilingual v2; has Hindi
ELEVEN_VOICE = "nPczCjzI2devNBz1zQrb"  # "Brian", a built-in male voice

LATIN = re.compile(r"[A-Za-z][A-Za-z0-9 .,+\-/%']*[A-Za-z0-9%]|[A-Za-z]")
SPOKEN = re.compile(r"[ऀ-ॿ0-9]")
END = ".।?!:"


class AudioUnavailable(RuntimeError):
    pass


def spoken(text: str) -> str:
    """Capital words of 3+ letters with a vowel are said as words; short ones
    (AV, SR, XL) stay letters. Nothing else changes."""

    def word(w: re.Match[str]) -> str:
        t = w[0]
        if t.isupper() and len(t) >= 3 and re.search(r"[AEIOUY]", t):
            return t.capitalize()
        return t

    return re.sub(r"[A-Za-z]+", word, text)


def _say(out: list[Segment], text: str, lang: str) -> None:
    text = text.strip()
    if not text:
        return
    if text[-1] not in END:
        text += "." if lang == "en" or LATIN.search(text[-1]) else "।"
    if lang == "en":
        out.append(("en", spoken(text)))
        return
    pos = 0
    for run in LATIN.finditer(text):
        _hindi(out, text[pos : run.start()])
        out.append(("en", spoken(run[0])))
        pos = run.end()
    _hindi(out, text[pos:])


def _hindi(out: list[Segment], text: str) -> None:
    text = text.strip(" .,()")
    if SPOKEN.search(text):
        out.append(("hi", text))


def script(result: Result, lang: str) -> list[Segment]:
    t = LABELS[lang]

    def free(text: str) -> str:  # checked rewrite, else the source as written
        en, hi = result.simple.get(text, (text, None))
        return en if lang == "en" else hi or text

    out: list[Segment] = []
    plan = result.plan
    _say(out, t["warnings"], lang)
    for w in plan.warning_signs:
        _say(
            out, " — ".join(free(x) for x in (w.trigger_condition, w.action) if x), lang
        )

    if lang == "en":
        lines = cast(list[dict[str, str]], result.english["medicines"])
        follow_ups = cast(list[str], result.english["follow_ups"])
    else:
        hindi = cast(list[dict[str, dict[str, str]]], result.hindi["medicines"])
        lines = [m["tts"] for m in hindi]
        follow_ups = [tts(f) for f in cast(list[str], result.hindi["follow_ups"])]
    home = [m for m in plan.medicines if m.med_action != MedAction.IN_HOSPITAL_ONLY]
    pairs = list(zip(home, lines, strict=True))
    stopping = (MedAction.STOP, MedAction.HOLD)
    fields = ("action", "what", "how_much", "when", "how_long", "note")

    _say(out, t["medicines"], lang)
    for m, line in pairs:
        if m.med_action not in stopping:
            for f in fields:
                _say(out, line[f], lang)
    if any(m.med_action in stopping for m, _ in pairs):
        _say(out, t["stop"], lang)
        for m, line in pairs:
            if m.med_action in stopping:
                for f in ("action", "what", "note"):
                    _say(out, line[f], lang)
    if plan.diet_activity:
        _say(out, t["diet"], lang)
        for d in plan.diet_activity:
            _say(out, free(as_read(d)), lang)
    _say(out, t["follow_up"], lang)
    for f in follow_ups or [t["none"]]:
        _say(out, f, lang)
    return out


def eleven_from_env() -> Engine | None:
    """The ElevenLabs engine, or None without a key. A value in the process
    environment wins over .env, even empty (the browser tests use Piper)."""
    name = "ELEVEN_LABS_API"
    key = (
        os.environ[name]
        if name in os.environ
        else dotenv_values(ROOT / ".env").get(name)
    )
    key = (key or "").strip()
    if not key:
        return None

    def eleven(segments: list[Segment], lang: str) -> bytes:
        r = httpx.post(
            ELEVEN_URL.format(voice=ELEVEN_VOICE),
            params={"output_format": "mp3_44100_128"},
            headers={"xi-api-key": key},
            json={
                "text": " ".join(text for _, text in segments),
                "model_id": ELEVEN_MODEL,
                "language_code": lang,
            },
            timeout=120,
        )
        if r.status_code != 200:  # the reply never echoes the key
            raise RuntimeError(f"ElevenLabs {r.status_code}: {r.text[:200]}")
        return r.content

    return eleven


def piper(segments: list[Segment], lang: str) -> bytes:
    from piper_tts import PiperVoice  # loads onnxruntime: only when needed

    voices = {
        v: PiperVoice.load(VOICES / f"{PIPER[v]}.onnx")
        for v in {v for v, _ in segments}
    }
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)  # both voices are 22,050 Hz
        for voice, text in segments:
            for chunk in voices[voice].synthesize(text):
                w.writeframes(chunk.audio_int16_bytes)
    return buf.getvalue()


def speak(
    segments: list[Segment], lang: str, eleven: Engine | None, offline: Engine
) -> tuple[bytes, str]:
    """ElevenLabs if there is a key and it answers, else Piper."""
    if eleven is not None:
        try:
            return eleven(segments, lang), "audio/mpeg"
        except Exception as err:  # noqa: BLE001 - any failure falls back to Piper
            LOG.warning("ElevenLabs failed (%s), using Piper", type(err).__name__)
    try:
        return offline(segments, lang), "audio/wav"
    except Exception as err:
        raise AudioUnavailable(type(err).__name__) from err
