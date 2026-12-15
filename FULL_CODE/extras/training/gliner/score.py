"""Chunk 36: score a GLiNER model on summaries it never trained on.

    python training/gliner/score.py MODEL TEXTS_DIR GOLD_DIR LETTER.txt

Holdout summaries (split.json) and the CS-X001 letter. For each summary:
- found: answer-key medicines that the model marks as any kind of medicine;
- status right: found medicines with the right label (take, if needed,
  stopped, held);
- hospital as take-home: in-hospital medicines marked take or if needed;
- false medicines: take / if-needed marks that match no medicine at all.
A mark matches a medicine when they share the medicine's first name word.
"""

import json
import re
import sys
import time
from pathlib import Path

from generate import ACTION, FORM_WORD, IF_NEEDED, LABELS, MEDICINE_LABELS, TAKE

ROOT = Path("testdata/synthetic")
CHUNK_WORDS = 250  # under GLiNER's 384-word limit
THRESHOLD = 0.5

# CS-X001, read by hand from the letter.
LETTER_GOLD = {
    "medicines": [
        {"name": n, "action": a}
        for n, a in [
            ("Lasix", "STOP"),
            ("Glycomet", "HOLD"),
            ("Amlodac", "STOP"),
            ("Ecosprin", "CONTINUE"),
            ("Dytor", "START"),
            ("Cilacar", "START"),
            ("Basalog", "START"),
            ("NovoRapid", "START"),
            ("Tiova", "START"),
            ("Sodamint", "START"),
            ("Ketosteril", "START"),
            ("Uprise-D3", "START"),
            ("Cremaffin", "PRN_SOS"),
        ]
    ],
    "hospital": ["Augmentin", "Budecort", "Duolin"],
    "avoid": ["Septran", "Bactrim", "Brufen", "Combiflam", "Voveran"],
}


def key_word(name: str) -> str:
    words = re.findall(r"[\w-]+", FORM_WORD.sub("", name).casefold())
    return words[0] if words else ""


def predict(model, text: str) -> list[dict[str, object]]:
    marks, lines, chunk = [], text.splitlines(), []
    for line in [*lines, None]:
        if (
            line is not None
            and sum(len(c.split()) for c in chunk) + len(line.split()) < CHUNK_WORDS
        ):
            chunk.append(line)
            continue
        if chunk:
            marks += model.predict_entities(
                "\n".join(chunk), LABELS, threshold=THRESHOLD
            )
        chunk = [line] if line is not None else []
    return marks


def score(marks: list[dict[str, object]], gold: dict[str, list]) -> dict[str, int]:
    meds = [m for m in marks if m["label"] in MEDICINE_LABELS]
    words = {key_word(str(m["text"])): m["label"] for m in meds}
    by_word: dict[str, set[str]] = {}
    for m in meds:
        by_word.setdefault(key_word(str(m["text"])), set()).add(str(m["label"]))
    names = {key_word(m["name"]) for m in gold["medicines"]}
    hospital = {key_word(h) for h in gold["hospital"]}
    avoid = {key_word(a) for a in gold.get("avoid", [])}
    found = [m for m in gold["medicines"] if key_word(m["name"]) in by_word]
    right = [m for m in found if ACTION[m["action"]] in by_word[key_word(m["name"])]]
    take = {TAKE, IF_NEEDED}
    return {
        "medicines": len(gold["medicines"]),
        "found": len(found),
        "status right": len(right),
        "hospital as take-home": sum(
            1 for h in hospital - names if h and by_word.get(h, set()) & take
        ),
        "avoid as take-home": sum(1 for a in avoid if by_word.get(a, set()) & take),
        "false medicines": sum(
            1
            for w, label in words.items()
            if label in take and w not in names | hospital | avoid
        ),
    }


def main() -> None:
    from gliner import GLiNER

    model = GLiNER.from_pretrained(sys.argv[1])
    texts, golds = Path(sys.argv[2]), Path(sys.argv[3])
    split = json.loads((ROOT / "split.json").read_text(encoding="utf-8"))
    total: dict[str, int] = {}
    t = time.time()
    for doc_id in split["holdout"]:
        gold = json.loads((golds / f"{doc_id}.json").read_text(encoding="utf-8"))
        result = score(
            predict(model, (texts / f"{doc_id}.txt").read_text(encoding="utf-8")), gold
        )
        for k, v in result.items():
            total[k] = total.get(k, 0) + v
    print(
        f"HOLDOUT ({len(split['holdout'])} summaries, {time.time() - t:.0f} s):", total
    )
    letter = Path(sys.argv[4]).read_text(encoding="utf-8")
    marks = predict(model, letter)
    print("LETTER CS-X001:", score(marks, LETTER_GOLD))
    for m in marks:
        if m["label"] in MEDICINE_LABELS:
            print(f"   {m['label']:32} {m['text']}")


if __name__ == "__main__":
    main()
