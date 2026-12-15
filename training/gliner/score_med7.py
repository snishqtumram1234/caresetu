"""Chunk 36: Med7 on the same holdout and letter, scored like GLiNER.

    python training/gliner/score_med7.py TEXTS_DIR GOLD_DIR LETTER.txt

Runs with a spaCy 3.4 environment holding en_core_med7_lg. Med7 has no label
for stopped, held, hospital-only or avoid, so every DRUG it finds is scored as
"medicine to take".
"""

import json
import sys
import time
from pathlib import Path

from generate import TAKE
from score import LETTER_GOLD, ROOT, score


def predict(nlp, text: str) -> list[dict[str, object]]:
    return [
        {"text": e.text, "label": TAKE} for e in nlp(text).ents if e.label_ == "DRUG"
    ]


def main() -> None:
    import spacy

    nlp = spacy.load("en_core_med7_lg")
    texts, golds = Path(sys.argv[1]), Path(sys.argv[2])
    split = json.loads((ROOT / "split.json").read_text(encoding="utf-8"))
    total: dict[str, int] = {}
    t = time.time()
    for doc_id in split["holdout"]:
        gold = json.loads((golds / f"{doc_id}.json").read_text(encoding="utf-8"))
        text = (texts / f"{doc_id}.txt").read_text(encoding="utf-8")
        for k, v in score(predict(nlp, text), gold).items():
            total[k] = total.get(k, 0) + v
    print(
        f"HOLDOUT ({len(split['holdout'])} summaries, {time.time() - t:.0f} s):", total
    )
    marks = predict(nlp, Path(sys.argv[3]).read_text(encoding="utf-8"))
    print("LETTER CS-X001:", score(marks, LETTER_GOLD))
    print("   found:", ", ".join(str(m["text"]) for m in marks))


if __name__ == "__main__":
    main()
