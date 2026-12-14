"""Medical words get the team's plain words, in the prompt and in the check."""

import pytest

from caresetu.core.repair import simplify_checked
from caresetu.core.simplify import build_prompt
from caresetu.core.verify import INVENTED, free_text_issues


def test_prompt_gives_plain_words_only_for_terms_in_the_text() -> None:
    prompt = build_prompt(["WORSENING DYSPNOEA OR ORTHOPNOEA"])
    assert "DYSPNOEA = breathlessness = सांस फूलना" in prompt
    assert "HAEMOPTYSIS" not in prompt
    assert "Plain words" not in build_prompt(["WALK 30 MINUTES DAILY"])


@pytest.mark.parametrize(
    "source, en",
    [
        ("WORSENING DYSPNOEA OR ORTHOPNOEA", "Worsening breathlessness, or breathlessness when lying down"),
        ("HAEMOPTYSIS", "Coughing up blood"),
        ("WORSENING CHEST PAIN", "Chest pain gets worse"),
        ("ALTERED SENSORIUM OR EXCESSIVE SOMNOLENCE", "Confused or less alert, or very sleepy"),
        ("PEDAL OEDEMA", "Swelling of the feet"),
    ],
)  # fmt: skip
def test_plain_words_pass_the_check(source: str, en: str) -> None:
    assert not [
        i for i in free_text_issues("C1", source, en, None) if i.kind == INVENTED
    ]


def test_plain_words_need_the_medical_term_in_the_source() -> None:
    issues = free_text_issues("C1", "FEVER", "Fever or coughing up blood", None)
    assert any(i.kind == INVENTED for i in issues)


def test_a_line_that_is_one_term_needs_no_llm() -> None:
    def no_call(prompt: str) -> str:
        raise AssertionError("the LLM was asked")

    out = simplify_checked(["HAEMOPTYSIS", "Giddiness."], no_call)
    assert out.simple == {
        "HAEMOPTYSIS": ("Coughing up blood", "खांसी में खून आना"),
        "Giddiness.": ("Dizziness", "चक्कर आना"),
    }
    assert simplify_checked(["SYNCOPE"], None).simple["SYNCOPE"][0] == "Fainting"


@pytest.mark.parametrize(
    "source, en",
    [
        ("SEVERE ABDOMINAL PAIN OR DISTENSION", "Severe stomach pain or bloating"),
        ("PERSISTENT VOMITING", "Vomiting that keeps going"),
        ("RECURRENT CHEST PAIN OR BREATHLESSNESS", "Chest pain again and again, or breathlessness"),
        ("CHEST PAIN NOT RELIEVED AFTER 1 SUBLINGUAL SORBITRATE", "Chest pain not relieved after 1 SORBITRATE under the tongue"),
        ("YELLOWISH DISCOLORATION OF EYES OR URINE", "Yellowish colour change of eyes or urine"),
        ("INABILITY TO TOLERATE ORAL FLUIDS", "Inability to tolerate drinks"),
        ("AVOID STRAINING DURING DEFECATION", "Avoid straining during passing stools"),
    ],
)  # fmt: skip
def test_new_plain_words_pass_the_check(source: str, en: str) -> None:
    assert not [
        i for i in free_text_issues("C1", source, en, None) if i.kind == INVENTED
    ]


def test_a_two_word_term_is_found() -> None:
    prompt = build_prompt(["INABILITY TO TOLERATE ORAL FLUIDS"])
    assert "ORAL FLUIDS = drinks = पीने की चीज़ें" in prompt
    assert "ORAL FLUIDS" not in build_prompt(["TAKE ORAL MEDICINES"])
