"""Chunk 36: summaries for GLiNER training and scoring, from test set 2.

Runs with the project's python (it reads summaries with our own ingest):
    python training/gliner/dev_labels.py .cache/gliner

Writes, for the dev and holdout summaries:
- texts/<id>.txt: the text as our ingest reads it (PDF and scans included);
- gold/<id>.json: the medicines of the answer key (name and action) and the
  medicines given only in hospital;
- dev.jsonl: training examples from dev summaries only. A medicine is
  labelled on the line its answer key quotes; only medicine labels are asked
  for (doses there are not labelled, so they are not taught as "nothing").
Holdout summaries are never turned into training examples.
"""

import difflib
import json
import re
import sys
from pathlib import Path

from generate import ACTION, FORM_WORD, HOSPITAL, MEDICINE_LABELS, WORDS

from caresetu.core.ingest import ingest_file

ROOT = Path("testdata/synthetic")
WINDOW = 12  # lines per training example


def hospital_name(entry: str) -> str:
    """ "Inj. Ceftriaxone 1 g IV BD" -> "Ceftriaxone": the words before the dose."""
    words = []
    for word in FORM_WORD.sub("", entry).split():
        if re.search(r"\d", word) or word.upper() in {
            "IV",
            "IM",
            "SC",
            "STAT",
            "INFUSION",
        }:
            break
        words.append(word)
    return " ".join(words)


def _find(name: str, line: str) -> list[tuple[int, int]]:
    pattern = rf"(?<!\w){re.escape(name)}(?!\w)"
    return [m.span() for m in re.finditer(pattern, line, re.IGNORECASE)]


def examples(
    text: str, gold: dict[str, list[dict[str, str]]]
) -> list[dict[str, object]]:
    lines = text.splitlines()
    spans: dict[int, list[tuple[int, int, str]]] = {}
    known = [m["name"] for m in gold["medicines"]] + gold["hospital"]
    for med in gold["medicines"]:
        # The line most like the one the answer key quotes.
        scored = [
            (difflib.SequenceMatcher(None, ln.lower(), med["line"].lower()).ratio(), i)
            for i, ln in enumerate(lines)
            if _find(med["name"], ln)
        ]
        if scored and max(scored)[0] > 0.5:
            i = max(scored)[1]
            spans.setdefault(i, []).extend(
                (*s, ACTION[med["action"]]) for s in _find(med["name"], lines[i])
            )
    for name in gold["hospital"]:
        for i, ln in enumerate(lines):
            if name and _find(name, ln) and i not in spans:
                spans[i] = [(*s, HOSPITAL) for s in _find(name, ln)]
    out = []
    for first in range(0, len(lines), WINDOW):
        part = list(range(first, min(first + WINDOW, len(lines))))
        text_part, ner_chars, ok = "", [], True
        for i in part:
            for s, e, label in spans.get(i, []):
                ner_chars.append((len(text_part) + s, len(text_part) + e, label))
            labelled = {lines[i][s:e].lower() for s, e, _ in spans.get(i, [])}
            # A known medicine left unlabelled would be taught as "not a medicine".
            if any(
                _find(k, lines[i]) and k.lower() not in labelled for k in known if k
            ):
                ok = False
            text_part += lines[i] + "\n"
        if not ok or not ner_chars:
            continue
        words = list(WORDS.finditer(text_part))
        starts = {m.start(): n for n, m in enumerate(words)}
        ends = {m.end(): n for n, m in enumerate(words)}
        ner = [
            [starts[s], ends[e], lab]
            for s, e, lab in ner_chars
            if s in starts and e in ends
        ]
        out.append(
            {
                "tokenized_text": [m.group() for m in words],
                "ner": ner,
                "ner_labels": MEDICINE_LABELS,
            }
        )
    return out


def main() -> None:
    out = Path(sys.argv[1])
    (out / "texts").mkdir(parents=True, exist_ok=True)
    (out / "gold").mkdir(exist_ok=True)
    split = json.loads((ROOT / "split.json").read_text(encoding="utf-8"))
    train = []
    for part in ("dev", "holdout"):
        for doc_id in split[part]:
            key = json.loads(
                (ROOT / "answer_keys" / f"{doc_id}.json").read_text(encoding="utf-8")
            )
            text = ingest_file(ROOT / "summaries" / key["file"]).text
            gold = {
                "medicines": [
                    {
                        "name": m["drug_name_source"],
                        "action": m["med_action"],
                        "line": m.get("source_line") or "",
                    }
                    for m in key["medicines"]
                ],
                "hospital": [
                    hospital_name(h) for h in key["must_not_appear_as_take_home"]
                ],
            }
            (out / "texts" / f"{doc_id}.txt").write_text(text, encoding="utf-8")
            (out / "gold" / f"{doc_id}.json").write_text(
                json.dumps(gold, indent=1), encoding="utf-8"
            )
            if part == "dev":
                train += examples(text, gold)
    with open(out / "dev.jsonl", "w", encoding="utf-8") as f:
        f.writelines(json.dumps(ex, ensure_ascii=False) + "\n" for ex in train)
    print(f"{len(train)} dev examples, {sum(len(e['ner']) for e in train)} labels")


if __name__ == "__main__":
    main()
