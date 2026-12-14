"""Stretch goal 2: the care plan read aloud (English or Hindi).

The script is built only from what was checked: the Hindi tts lines (units in
Hindi words, numbers said once), the English template lines, the checked
simplified text, or the source text as written where nothing passed. Headings
are the fridge sheet's checked labels. The script is whole sentences with
their punctuation. Capital words are said as words ("AUGMENTIN" ->
"Augmentin", "IF" -> "if"); only the letter case changes, never a spelling.

Engines: ElevenLabs (API key ELEVEN_LABS_API, free tier, non-commercial) reads
whole sentences, English names inside Hindi included. If it is missing or
fails, Piper offline (male voices in .cache/voices) reads each run of English
letters inside Hindi with its English voice: names are never guessed into
Devanagari. The ElevenLabs free tier may use the text for training unless that
setting is off: send only demo data.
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
from caresetu.core.spoken_names_hi import SPOKEN_HI

Segment = tuple[str, str]  # (voice "en" | "hi", text): Piper's pieces
Engine = Callable[[list[str], str], bytes]  # (sentences, language) -> audio

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[3]
VOICES = ROOT / ".cache" / "voices"
PIPER = {"en": "en_US-norman-medium", "hi": "hi_IN-rohan-medium"}
ELEVEN_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice}"
# v3 chosen by ear on 2026-12-14 (Flash's Hindi sounded bad). 1 credit a
# character (free tier: about 10,000 a month); at most 5,000 characters a request.
ELEVEN_MODEL = "eleven_v3"
ELEVEN_LIMIT = 5000
ELEVEN_VOICE = "nPczCjzI2devNBz1zQrb"  # "Brian", a built-in male voice

LATIN = re.compile(r"[A-Za-z][A-Za-z0-9 .,+\-/%']*[A-Za-z0-9%]|[A-Za-z]")
SPOKEN = re.compile(r"[ऀ-ॿ0-9]")
END = ".।?!:"
# Said before each medicine after the first, so the patient hears a new one
# begin. Audio only; Hindi from the team's own wording (2026-12-14).
NEXT = {"en": "Next medicine.", "hi": "अब अगली दवाई।"}
# Short capital words said as words; other short ones (AV, SR, XL) stay letters.
WORDS = {"IF", "OR", "TO", "AT", "IN", "ON", "OF", "NO", "BY", "AS", "IS", "DO", "UP"}


class AudioUnavailable(RuntimeError):
    pass


def spoken(text: str) -> str:
    """Capital words are said as words; short ones that are not words stay
    letters. Only the case changes."""

    def word(w: re.Match[str]) -> str:
        t = w[0]
        if not t.isupper():
            return t
        if len(t) >= 3 and re.search(r"[AEIOUY]", t):
            return t.capitalize()
        return t.lower() if t in WORDS else t

    return re.sub(r"[A-Za-z]+", word, text)


NAME_WORD = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)*")


def _devanagari(run: str) -> str:
    """A drug name in Devanagari if every word of it is in the checked list,
    else unchanged: never half converted, never guessed."""
    if not all(w.upper() in SPOKEN_HI for w in NAME_WORD.findall(run)):
        return run
    said = NAME_WORD.sub(lambda w: SPOKEN_HI[w[0].upper()], run)
    return re.sub(r"(?<=[\u0900-\u097F])\.", "", said)  # "Syp." -> "सिरप"


def _say(out: list[str], text: str, lang: str, names: bool = False) -> None:
    """One whole sentence, punctuation kept, ended with . (English) or ।
    (Hindi). `names`: the text is a drug name line, said in Devanagari in Hindi
    where the list allows."""
    text = text.strip()
    if not text:
        return
    if names and lang == "hi":
        text = LATIN.sub(lambda r: _devanagari(r[0]), text)
    if text[-1] not in END:
        text += "." if lang == "en" else "।"
    out.append(spoken(text))


def voices(sentence: str, lang: str) -> list[Segment]:
    """For Piper: in Hindi, each run of English letters goes to the English
    voice and the rest to the Hindi voice."""
    if lang == "en":
        return [("en", sentence)]
    out: list[Segment] = []
    pos = 0
    for run in LATIN.finditer(sentence):
        _hindi(out, sentence[pos : run.start()])
        out.append(("en", run[0]))
        pos = run.end()
    _hindi(out, sentence[pos:])
    return out


def _hindi(out: list[Segment], text: str) -> None:
    text = text.strip(" .,()")
    if SPOKEN.search(text):
        out.append(("hi", text))


def script(result: Result, lang: str) -> list[str]:
    t = LABELS[lang]

    def free(text: str) -> str:  # checked rewrite, else the source as written
        en, hi = result.simple.get(text, (text, None))
        return en if lang == "en" else hi or text

    out: list[str] = []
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

    taking = [line for m, line in pairs if m.med_action not in stopping]
    _say(out, t["medicines"], lang)
    for i, line in enumerate(taking):
        if i:
            out.append(NEXT[lang])
        for f in fields:
            _say(out, line[f], lang, names=f == "what")
    stops = [line for m, line in pairs if m.med_action in stopping]
    if stops:
        _say(out, t["stop"], lang)
        for i, line in enumerate(stops):
            if i:
                out.append(NEXT[lang])
            for f in ("action", "what", "note"):
                _say(out, line[f], lang, names=f == "what")
    if plan.diet_activity:
        _say(out, t["diet"], lang)
        for d in plan.diet_activity:
            _say(out, free(as_read(d)), lang)
    _say(out, t["follow_up"], lang)
    for f in follow_ups or [t["none"]]:
        _say(out, f, lang)
    return out


def chunks(sentences: list[str], limit: int) -> list[str]:
    """The script as few texts as possible, each at most `limit` characters,
    split only between sentences (one sentence is far below the limit)."""
    parts: list[str] = []
    for text in sentences:
        if parts and len(parts[-1]) + 1 + len(text) <= limit:
            parts[-1] += " " + text
        else:
            parts.append(text)
    return parts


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

    def eleven(sentences: list[str], lang: str) -> bytes:
        audio = b""
        for text in chunks(sentences, ELEVEN_LIMIT):  # MP3 parts join end to end
            r = httpx.post(
                ELEVEN_URL.format(voice=ELEVEN_VOICE),
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": key},
                json={"text": text, "model_id": ELEVEN_MODEL, "language_code": lang},
                timeout=180,
            )
            if r.status_code != 200:  # the reply never echoes the key
                raise RuntimeError(f"ElevenLabs {r.status_code}: {r.text[:200]}")
            audio += r.content
        return audio

    return eleven


def piper(sentences: list[str], lang: str) -> bytes:
    from piper_tts import PiperVoice  # loads onnxruntime: only when needed

    segments = [seg for s in sentences for seg in voices(s, lang)]
    loaded = {
        v: PiperVoice.load(VOICES / f"{PIPER[v]}.onnx")
        for v in {v for v, _ in segments}
    }
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)  # both voices are 22,050 Hz
        for voice, text in segments:
            for chunk in loaded[voice].synthesize(text):
                w.writeframes(chunk.audio_int16_bytes)
    return buf.getvalue()


def speak(
    sentences: list[str], lang: str, eleven: Engine | None, offline: Engine
) -> tuple[bytes, str]:
    """ElevenLabs if there is a key and it answers, else Piper."""
    if eleven is not None:
        try:
            return eleven(sentences, lang), "audio/mpeg"
        except Exception as err:  # noqa: BLE001 - any failure falls back to Piper
            LOG.warning("ElevenLabs failed (%s), using Piper", type(err).__name__)
    try:
        return offline(sentences, lang), "audio/wav"
    except Exception as err:
        raise AudioUnavailable(type(err).__name__) from err
