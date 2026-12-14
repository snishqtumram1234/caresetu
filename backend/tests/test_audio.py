"""Chunk 17: spoken audio. The script is built only from the checked lines (the
Hindi tts lines, checked simplified text, or the source as written), as whole
sentences. ElevenLabs reads them whole; Piper gives English letters inside
Hindi to its English voice. ElevenLabs first, Piper if it fails. No engine
runs here: fakes record what they are asked to say.
"""

import dataclasses
import re
from typing import cast

import pytest

from caresetu.core.audio import (
    NEXT,
    AudioUnavailable,
    _say,
    chunks,
    eleven_from_env,
    script,
    speak,
    spoken,
    voices,
)
from caresetu.core.fridge import LABELS
from caresetu.core.repair import Result, finish
from caresetu.core.schema import MedAction
from caresetu.core.spoken_names_hi import SPOKEN_HI
from caresetu.demo import DO_NOT_STOP, SIMPLE, SWEETS, fake01

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LATIN = re.compile(r"[A-Za-z]")


def result() -> Result:
    case = fake01()
    res = finish(case.doc, case.plan, [], None)
    return dataclasses.replace(res, simple=dict(SIMPLE))


def hi_meds(res: Result) -> list[dict[str, dict[str, str]]]:
    return cast(list[dict[str, dict[str, str]]], res.hindi["medicines"])


def said(sentences: list[str], voice: str | None = None, lang: str = "hi") -> str:
    """All that is said, or only what Piper's `voice` says."""
    if voice is None:
        return " ".join(sentences)
    return " ".join(t for s in sentences for v, t in voices(s, lang) if v == voice)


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


def test_piper_says_english_letters_in_hindi_with_the_english_voice() -> None:
    segments = [seg for s in script(result(), "hi") for seg in voices(s, "hi")]
    for voice, text in segments:
        if voice == "hi":
            assert not LATIN.search(text), text
        else:
            assert not DEVANAGARI.search(text), text
    assert "Clopidogrel" in " ".join(t for v, t in segments if v == "en")


def test_every_hindi_word_said_is_in_an_approved_line() -> None:
    res = result()
    approved = " ".join(
        [
            *(v for m in hi_meds(res) for v in m["tts"].values()),
            *cast(list[str], res.hindi["follow_ups"]),
            *(hi for _, hi in res.simple.values()),
            *LABELS["hi"].values(),
            NEXT["hi"],
            *SPOKEN_HI.values(),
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
    assert norm(DO_NOT_STOP) in norm(said(hindi_audio))  # ElevenLabs: as written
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
    assert spoken("IF Fever > 100.4 F OR Pain") == "if Fever > 100.4 F or Pain"


def test_script_is_whole_sentences_with_their_end_mark() -> None:
    for lang in ("en", "hi"):
        for sentence in script(result(), lang):
            assert sentence[-1] in ".।?!:", sentence


def test_elevenlabs_first_then_piper() -> None:
    calls: list[str] = []

    def eleven(sentences: list[str], lang: str) -> bytes:
        calls.append("eleven")
        return b"mp3"

    def piper(sentences: list[str], lang: str) -> bytes:
        calls.append("piper")
        return b"wav"

    segs = ["नमस्ते।"]
    assert speak(segs, "hi", eleven, piper) == (b"mp3", "audio/mpeg")
    assert calls == ["eleven"]

    def broken(sentences: list[str], lang: str) -> bytes:
        calls.append("eleven")
        raise RuntimeError("401")

    calls.clear()
    assert speak(segs, "hi", broken, piper) == (b"wav", "audio/wav")
    assert calls == ["eleven", "piper"]
    calls.clear()
    assert speak(segs, "hi", None, piper) == (b"wav", "audio/wav")  # no key
    assert calls == ["piper"]


def test_no_engine_at_all_is_unavailable() -> None:
    def gone(sentences: list[str], lang: str) -> bytes:
        raise FileNotFoundError("no voice")

    with pytest.raises(AudioUnavailable):
        speak(["Hello."], "en", None, gone)


def test_empty_key_in_the_environment_means_piper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ELEVEN_LABS_API", "")
    assert eleven_from_env() is None
    monkeypatch.setenv("ELEVEN_LABS_API", "sk_test_not_real")
    assert eleven_from_env() is not None  # nothing is sent until it is called


def test_long_script_is_sent_in_parts_under_the_limit() -> None:
    sentences = [f"वाक्य {i} में कुछ शब्द हैं।" for i in range(800)]
    parts = chunks(sentences, 5000)
    assert len(parts) > 1
    assert all(len(p) <= 5000 for p in parts)
    assert " ".join(parts) == " ".join(sentences)  # nothing lost or cut


def test_short_script_is_one_request() -> None:
    assert chunks(["Take 1 tablet.", "For 5 days."], 5000) == [
        "Take 1 tablet. For 5 days."
    ]


def test_each_next_medicine_is_announced() -> None:
    res = result()
    home = [m for m in res.plan.medicines if m.med_action != MedAction.IN_HOSPITAL_ONLY]
    stopping = [m for m in home if m.med_action in (MedAction.STOP, MedAction.HOLD)]
    taking = len(home) - len(stopping)
    expected = max(taking - 1, 0) + max(len(stopping) - 1, 0)
    for lang in ("en", "hi"):
        said_ = script(res, lang)
        assert said_.count(NEXT[lang]) == expected, lang
        heading = LABELS[lang]["medicines"].strip(".।: ").lower()
        first = [x.strip(".।: ").lower() for x in said_].index(heading) + 1
        assert said_[first] != NEXT[lang]  # not before the first one


# --- drug names said in Devanagari (Hindi audio only) ------------------------


def test_hindi_audio_says_a_listed_drug_name_in_devanagari() -> None:
    out: list[str] = []
    _say(out, "गोली Augmentin 625 Duo", "hi", names=True)
    assert out == ["गोली ऑगमेंटिन 625 डुओ।"]
    out.clear()
    _say(out, "Syp. Cremaffin Plus", "hi", names=True)
    assert out == ["सिरप क्रेमाफिन प्लस।"]


def test_a_name_with_any_unlisted_word_stays_in_english_letters() -> None:
    out: list[str] = []
    _say(out, "गोली Augmentin Zzyzx 625", "hi", names=True)
    assert out == ["गोली Augmentin Zzyzx 625।"]  # whole name, never half converted


def test_only_drug_names_are_converted_not_other_english_text() -> None:
    out: list[str] = []
    _say(out, "Iron Plus", "hi")  # free text kept as written
    assert out == ["Iron Plus।"]


def test_english_audio_and_written_lines_are_unchanged() -> None:
    res = result()
    before = repr(res.hindi)
    assert "Clopidogrel" in said(script(res, "en"))
    hindi = said(script(res, "hi"))
    assert "क्लोपिडोग्रेल" in hindi and "Clopidogrel 75" not in hindi
    assert repr(res.hindi) == before  # the sheet's Hindi is not touched


def test_spoken_name_list_is_clean() -> None:
    for word, hindi in SPOKEN_HI.items():
        assert re.fullmatch(r"[A-Z]+(-[A-Z]+)*", word), word
        assert re.fullmatch(r"[ऀ-ॿ ]+", hindi), (word, hindi)
