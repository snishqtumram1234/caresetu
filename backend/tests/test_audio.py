"""Chunk 17: spoken audio. The script is built only from the checked lines (the
Hindi tts lines, checked simplified text, or the source as written); English
letters inside Hindi are said by the English voice; ElevenLabs first, Piper if
it fails. No engine runs here: fakes record what they are asked to say.
"""

import dataclasses
import re
from typing import cast

import pytest

from caresetu.core.audio import AudioUnavailable, eleven_from_env, script, speak, spoken
from caresetu.core.fridge import LABELS
from caresetu.core.repair import Result, finish
from caresetu.core.schema import MedAction
from caresetu.demo import DO_NOT_STOP, SIMPLE, SWEETS, fake01

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LATIN = re.compile(r"[A-Za-z]")


def result() -> Result:
    case = fake01()
    res = finish(case.doc, case.plan, [], None)
    return dataclasses.replace(res, simple=dict(SIMPLE))


def hi_meds(res: Result) -> list[dict[str, dict[str, str]]]:
    return cast(list[dict[str, dict[str, str]]], res.hindi["medicines"])


def said(segments: list[tuple[str, str]], voice: str | None = None) -> str:
    return " ".join(t for v, t in segments if voice in (None, v))


def norm(text: str) -> str:
    return " ".join(text.lower().split())


def test_hindi_medicines_come_from_the_tts_lines_only() -> None:
    res = result()
    hindi = said(script(res, "hi"), "hi")
    for m in hi_meds(res):
        for field in ("action", "how_much", "when", "how_long"):
            for word in re.findall(r"[ऀ-ॿ0-9]+", m["tts"][field]):
                assert word in hindi, (field, word)
    assert "(एक)" not in hindi and "(दो)" not in hindi  # numbers said once
    assert not re.search(r"\b(MG|TAB|ML)\b", hindi)


def test_english_letters_in_hindi_are_said_by_the_english_voice() -> None:
    segments = script(result(), "hi")
    for voice, text in segments:
        if voice == "hi":
            assert not LATIN.search(text), text
        else:
            assert not DEVANAGARI.search(text), text
    assert "Clopidogrel" in said(segments, "en")


def test_every_hindi_word_said_is_in_an_approved_line() -> None:
    res = result()
    approved = " ".join(
        [
            *(v for m in hi_meds(res) for v in m["tts"].values()),
            *cast(list[str], res.hindi["follow_ups"]),
            *(hi for _, hi in res.simple.values()),
            *LABELS["hi"].values(),
        ]
    )
    for word in re.findall(r"[ऀ-ॣ०-ॿ]+", said(script(res, "hi"), "hi")):
        assert word in approved, word


def test_negation_is_kept_in_both_languages() -> None:
    res = result()
    assert "Do not stop Clopidogrel" in said(script(res, "en"))
    assert "बंद न करें" in said(script(res, "hi"))
    assert SIMPLE[SWEETS][0] in said(script(res, "en"))


def test_unsimplified_text_is_said_as_written_by_the_english_voice() -> None:
    res = dataclasses.replace(result(), simple={})
    hindi_audio = script(res, "hi")
    assert norm(DO_NOT_STOP) in norm(said(hindi_audio, "en"))
    assert norm(DO_NOT_STOP) in norm(said(script(res, "en")))


def test_in_hospital_only_medicine_is_not_said() -> None:
    res = result()
    m = next(m for m in res.plan.medicines if "RAMIPRIL" in m.drug_name_source)
    m.med_action = MedAction.IN_HOSPITAL_ONLY
    res = dataclasses.replace(
        finish(fake01().doc, res.plan, [], None), simple=dict(SIMPLE)
    )
    assert "Ramipril" not in said(script(res, "en"))
    assert "Ramipril" not in said(script(res, "hi"))


def test_capital_names_are_said_as_words_not_letters() -> None:
    assert spoken("TAB. AUGMENTIN 625 DUO") == "Tab. Augmentin 625 Duo"
    assert spoken("ECOSPRIN AV 75/20") == "Ecosprin AV 75/20"


def test_elevenlabs_first_then_piper() -> None:
    calls: list[str] = []

    def eleven(segments: list[tuple[str, str]], lang: str) -> bytes:
        calls.append("eleven")
        return b"mp3"

    def piper(segments: list[tuple[str, str]], lang: str) -> bytes:
        calls.append("piper")
        return b"wav"

    segs = [("hi", "नमस्ते।")]
    assert speak(segs, "hi", eleven, piper) == (b"mp3", "audio/mpeg")
    assert calls == ["eleven"]

    def broken(segments: list[tuple[str, str]], lang: str) -> bytes:
        calls.append("eleven")
        raise RuntimeError("401")

    calls.clear()
    assert speak(segs, "hi", broken, piper) == (b"wav", "audio/wav")
    assert calls == ["eleven", "piper"]
    calls.clear()
    assert speak(segs, "hi", None, piper) == (b"wav", "audio/wav")  # no key
    assert calls == ["piper"]


def test_no_engine_at_all_is_unavailable() -> None:
    def gone(segments: list[tuple[str, str]], lang: str) -> bytes:
        raise FileNotFoundError("no voice")

    with pytest.raises(AudioUnavailable):
        speak([("en", "Hello.")], "en", None, gone)


def test_empty_key_in_the_environment_means_piper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ELEVEN_LABS_API", "")
    assert eleven_from_env() is None
    monkeypatch.setenv("ELEVEN_LABS_API", "sk_test_not_real")
    assert eleven_from_env() is not None  # nothing is sent until it is called
