"""Chunk 37: the medicine finder, our fine-tuned GLiNER (training/gliner/).

It marks each medicine in a summary's text with what the text says about it:
to take, only if needed, stopped, held, given only in hospital, or to avoid.
It reads no dose: `pieces.py` hands each mark to our rules. The model runs on
the CPU, from the folder named by GLINER_MODEL; with none set there is no
finder and the pipeline works as before.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

# The labels the model was trained with (training/gliner/generate.py).
TAKE = "medicine to take"
IF_NEEDED = "medicine only if needed"
STOPPED = "stopped medicine"
HELD = "held medicine"
HOSPITAL = "medicine given only in hospital"
AVOID = "medicine to avoid"
MEDICINE_LABELS = [TAKE, IF_NEEDED, STOPPED, HELD, HOSPITAL, AVOID]
# Asked for too, as in training, so a dose is never marked as a medicine.
OTHER_LABELS = ["dose", "frequency", "timing", "duration", "condition"]

CHUNK_WORDS = 250  # under the model's 384-word limit
OVERLAP_LINES = 3  # a medicine cut at a chunk's end is read whole in the next
THRESHOLD = 0.5


@dataclass(frozen=True)
class Mark:
    start: int  # character offsets in the text the finder was given
    end: int
    label: str


Finder = Callable[[str], list[Mark]]


def _chunks(text: str) -> list[tuple[int, str]]:
    """(offset, piece) of at most CHUNK_WORDS words, cut at line ends, each
    starting OVERLAP_LINES lines before the last one ended."""
    lines, at = [], 0
    for line in text.split("\n"):
        lines.append((at, line))
        at += len(line) + 1
    out, i = [], 0
    while i < len(lines):
        j, words = i, 0
        while j < len(lines) and (
            j == i or words + len(lines[j][1].split()) < CHUNK_WORDS
        ):
            words += len(lines[j][1].split())
            j += 1
        start = lines[i][0]
        out.append((start, "\n".join(line for _, line in lines[i:j])))
        if j >= len(lines):
            break
        i = max(i + 1, j - OVERLAP_LINES)
    return out


def gliner_finder(model_path: str) -> Finder:
    from gliner import GLiNER  # type: ignore[import-not-found,import-untyped,unused-ignore]

    model = GLiNER.from_pretrained(model_path)

    def find(text: str) -> list[Mark]:
        best: dict[tuple[int, int], tuple[float, str]] = {}
        for offset, piece in _chunks(text):
            for e in model.predict_entities(
                piece, MEDICINE_LABELS + OTHER_LABELS, threshold=THRESHOLD
            ):
                if e["label"] not in MEDICINE_LABELS:
                    continue
                span = (offset + e["start"], offset + e["end"])
                if span not in best or e["score"] > best[span][0]:
                    best[span] = (e["score"], e["label"])
        # Two chunks may mark overlapping words: the surer mark is kept.
        kept: list[tuple[int, int, float, str]] = []
        for (start, end), (score, label) in sorted(best.items()):
            if kept and start < kept[-1][1]:
                if score > kept[-1][2]:
                    kept[-1] = (start, end, score, label)
                continue
            kept.append((start, end, score, label))
        return [Mark(start, end, label) for start, end, _, label in kept]

    return find


@lru_cache
def finder_from_env() -> Finder | None:
    path = os.environ.get("GLINER_MODEL")
    return gliner_finder(path) if path else None
