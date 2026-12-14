"""A rewrite must keep the words that limit an instruction: "take only if pain"
is not "take it". Dropping IF / UNLESS / ONLY / IMMEDIATELY / WITHIN / UNTIL
(English or Hindi) is MISSING; adding one (other than IF) is INVENTED."""

import pytest

from caresetu.core.verify import INVENTED, MISSING, free_text_issues


def kinds(source: str, en: str, hi: str | None = None) -> set[str]:
    return {i.kind for i in free_text_issues("CL001", source, en, hi)}


@pytest.mark.parametrize(
    "source, en",
    [
        ("TAKE PARACETAMOL ONLY IF FEVER", "Take paracetamol for fever."),
        ("COME TO HOSPITAL IMMEDIATELY IF CHEST PAIN", "Come to hospital if chest pain."),
        ("AVOID TEA WITHIN 1 HOUR OF IRON TABLET", "Avoid tea 1 hour of iron tablet."),
        ("AVOID LIFTING TILL STITCHES ARE REMOVED", "Avoid lifting, stitches are removed."),
        ("DO NOT DRIVE UNLESS DOCTOR ALLOWS", "Do not drive, doctor allows."),
        ("IN CASE OF FEVER CALL DOCTOR", "Call doctor for fever."),
    ],
)  # fmt: skip
def test_english_dropping_a_condition_is_missing(source: str, en: str) -> None:
    assert MISSING in kinds(source, en)


@pytest.mark.parametrize(
    "source, en",
    [
        ("WALK 30 MINUTES DAILY", "Walk 30 minutes daily only."),
        ("CHEST PAIN", "Chest pain: go to hospital immediately."),
        ("REST AT HOME", "Rest at home until you feel better."),
    ],
)
def test_english_adding_a_condition_is_invented(source: str, en: str) -> None:
    assert INVENTED in kinds(source, en)


@pytest.mark.parametrize(
    "source, en",
    [
        # a warning sign written as "if ...": the natural way to say it
        ("WORSENING BREATHLESSNESS", "If your breathing gets worse."),
        ("TAKE PARACETAMOL ONLY IF FEVER", "Take paracetamol only if fever."),
        ("IN CASE OF FEVER CALL DOCTOR", "If fever, call the doctor."),
        ("COME IMMEDIATELY IF BLEEDING", "Come immediately if bleeding."),
        ("AVOID LIFTING TILL 6 WEEKS", "Avoid lifting until 6 weeks."),
    ],
)  # fmt: skip
def test_kept_or_reworded_conditions_raise_nothing(source: str, en: str) -> None:
    assert kinds(source, en) == set()


@pytest.mark.parametrize(
    "source, en, hi",
    [
        ("TAKE PARACETAMOL ONLY IF FEVER", "Take paracetamol only if fever.",
         "बुखार हो तो पैरासिटामोल लें"),  # "only" lost
        ("COME IMMEDIATELY IF BLEEDING", "Come immediately if bleeding.",
         "खून आए तो अस्पताल आएं"),  # "immediately" lost
        ("AVOID TEA WITHIN 1 HOUR OF IRON TABLET", "Avoid tea within 1 hour of iron tablet.",
         "आयरन टैबलेट के 1 घंटे बाद चाय से बचें"),  # "within" lost
    ],
)  # fmt: skip
def test_hindi_dropping_a_condition_is_missing(source: str, en: str, hi: str) -> None:
    assert MISSING in kinds(source, en, hi)


@pytest.mark.parametrize(
    "source, en, hi",
    [
        ("TAKE PARACETAMOL ONLY IF FEVER", "Take paracetamol only if fever.",
         "केवल बुखार होने पर पैरासिटामोल लें"),
        ("COME IMMEDIATELY IF BLEEDING", "Come immediately if bleeding.",
         "खून आए तो तुरंत अस्पताल आएं"),
        ("AVOID TEA WITHIN 1 HOUR OF IRON TABLET", "Avoid tea within 1 hour of iron tablet.",
         "आयरन टैबलेट के 1 घंटे के भीतर चाय से बचें"),
        # the model sometimes leaves the English word in the Hindi line
        ("MOTHER: IF FEVER > 100.4 F", "Mother: if fever > 100.4 F.", "माँ: IF FEVER > 100.4 F"),
        # तक in a duration is not a new "until": Hindi is checked for drops only
        ("WALK 30 MINUTES DAILY", "Walk 30 minutes daily.", "रोज़ 30 मिनट तक चलें"),
    ],
)  # fmt: skip
def test_hindi_keeping_a_condition_raises_nothing(
    source: str, en: str, hi: str
) -> None:
    assert MISSING not in kinds(source, en, hi)
