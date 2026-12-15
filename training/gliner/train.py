"""Chunk 36: fine-tune GLiNER on generated examples, dev summaries and the
hand-written letters. Runs with the GLiNER trial environment's python:

    python training/gliner/train.py GENERATED.jsonl DEV.jsonl OUT_DIR [STEPS] [BATCH] [START_MODEL]

The hand-written letters are few, so each is repeated (LETTER_REPEAT) to be
seen as often as the generated styles.
"""

import json
import random
import re
import sys
from pathlib import Path

from generate import (
    AVOID,
    CONDITION,
    DOSE,
    DURATION,
    FREQUENCY,
    HELD,
    HOSPITAL,
    IF_NEEDED,
    LABELS,
    STOPPED,
    TAKE,
    TIMING,
    to_gliner,
)

BASE = "urchade/gliner_medium-v2.1"
LETTERS = Path(__file__).with_name("letters.md")
LETTER_REPEAT = 40
# Longer examples are cut: a batch of long ones runs the 4 GB laptop GPU out
# of memory.
MAX_WORDS = 128
CODES = {"T": TAKE, "N": IF_NEEDED, "S": STOPPED, "H": HELD, "I": HOSPITAL, "A": AVOID,
         "D": DOSE, "F": FREQUENCY, "W": TIMING, "U": DURATION, "C": CONDITION}  # fmt: skip
MARK = re.compile(r"\[\[(.+?)\|([A-Z])\]\]", re.DOTALL)


def letters() -> list[dict[str, object]]:
    text = LETTERS.read_text(encoding="utf-8").split("\n---\n", 1)[1]
    out = []
    for letter in text.split("\n---\n"):
        if not letter.strip():
            continue
        parts: list[tuple[str, str | None]] = []
        at = 0
        for m in MARK.finditer(letter):
            parts += [(letter[at : m.start()], None), (m.group(1), CODES[m.group(2)])]
            at = m.end()
        parts.append((letter[at:], None))
        ex = to_gliner(parts)
        if ex is None:
            raise ValueError(f"a label cuts a word in two in: {letter[:60]!r}")
        out.append(ex)
    return out


def cut(ex: dict[str, object]) -> list[dict[str, object]]:
    """Pieces of at most MAX_WORDS words; a label is kept in the piece it fits."""
    words, ner = ex["tokenized_text"], ex["ner"]
    assert isinstance(words, list) and isinstance(ner, list)
    pieces, start = [], 0
    while start < len(words):
        end = min(start + MAX_WORDS, len(words))
        # Never cut through a label.
        for s, e, _ in ner:
            if s < end <= e:
                end = s
        if end <= start:
            end = min(start + MAX_WORDS, len(words))
        part = [
            [s - start, e - start, lab] for s, e, lab in ner if start <= s and e < end
        ]
        pieces.append({**ex, "tokenized_text": words[start:end], "ner": part})
        start = end
    return pieces


def read(path: str) -> list[dict[str, object]]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def main() -> None:
    from gliner import GLiNER

    generated, dev, out = read(sys.argv[1]), read(sys.argv[2]), sys.argv[3]
    steps = int(sys.argv[4]) if len(sys.argv) > 4 else 6000
    batch = int(sys.argv[5]) if len(sys.argv) > 5 else 8
    hand = letters()
    print(
        f"{len(generated)} generated, {len(dev)} dev, {len(hand)} letters x {LETTER_REPEAT}"
    )
    rng = random.Random(36)
    rng.shuffle(generated)
    eval_set, generated = generated[:500], generated[500:]
    train = [p for ex in generated + dev + hand * LETTER_REPEAT for p in cut(ex)]
    print(f"{len(train)} pieces of at most {MAX_WORDS} words")
    rng.shuffle(train)
    # An optional 6th argument: a model to keep training (e.g. run 1's final).
    model = GLiNER.from_pretrained(sys.argv[6] if len(sys.argv) > 6 else BASE)
    model.train_model(
        train_dataset=train,
        eval_dataset=eval_set,
        output_dir=out,
        learning_rate=5e-6,
        others_lr=1e-5,
        weight_decay=0.01,
        per_device_train_batch_size=batch,
        max_steps=steps,
        save_steps=500,
        save_total_limit=2,
        logging_steps=100,
        warmup_ratio=0.1,
        lr_scheduler_type="cosine",
        focal_loss_alpha=0.75,
        focal_loss_gamma=2,
        bf16=True,
        dataloader_num_workers=0,
    )
    model.save_pretrained(Path(out) / "final")
    print(f"saved {Path(out) / 'final'}; labels: {LABELS}")


if __name__ == "__main__":
    main()
