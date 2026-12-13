"""Readability of the simplified free text (target: about Class 8).

English: Flesch-Kincaid grade, syllables counted by pyphen's hyphenation (an
approximation). Capitalised words inside a sentence are names (drug names such
as "Clopidogrel"), which simplifying cannot change, so they are not counted. Hindi: no standard formula
exists, so this is only a PROXY, average words per sentence; it is reported,
never used to accept or reject a line.
"""

import re

import pyphen

EN_TARGET = 8.0
_DIC = pyphen.Pyphen(lang="en_US")


def _syllables(word: str) -> int:
    return len(_DIC.positions(word)) + 1


def en_grade(text: str) -> float:
    parts = [s for s in re.split(r"[.!?]+", text) if re.search("[A-Za-z]", s)]
    words = []
    for part in parts:
        found = re.findall(r"[A-Za-z]+", part)
        words += found[:1] + [w for w in found[1:] if not w[0].isupper()]
    if not words:
        return 0.0
    sentences = len(parts)
    syllables = sum(_syllables(w) for w in words)
    grade = 0.39 * len(words) / sentences + 11.8 * syllables / len(words) - 15.59
    return round(grade, 1)


def hi_words_per_sentence(text: str) -> float:
    sentences = [s for s in re.split(r"[।.!?]+", text) if s.strip()]
    if not sentences:
        return 0.0
    return sum(len(s.split()) for s in sentences) / len(sentences)
