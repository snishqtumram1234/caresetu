"""Command line: run the pipeline over many summaries, then score the results.

    python -m caresetu.cli run --input <dir|file|batch.json> ... --out <dir> [--ids dev] [--no-llm] [--pdf]
    python -m caresetu.cli score --pred <dir> [--ids dev] [--keys file.json ...] [--verbose]
    python -m caresetu.cli score-cs --pred <dir> [--ids dev] [--verbose]
    python -m caresetu.cli h2 --split dev|test|tune|holdout|all [--pack data/H2] [--out file.jsonl]

run writes <id>.json (a CarePlan) per document, <id>.out.json (the checked
English and Hindi lines, simplified free text, problems found, readability) and
<id>.review.json listing what a human must check, and <id>.report.json: the
sections found, where each medicine was read from and the medicine-section
lines the code did not read. A document that fails gets
<id>.error.json and the batch keeps going. --no-llm uses the rules alone (no
key, no limits; free text is shown as written). score compares <id>.json files
with the synthetic answer keys (our scorer, not evaluate.py). --pdf also writes
the A4 fridge sheets <id>.en.pdf and <id>.hi.pdf. score-cs scores against
test set 2 (testdata/synthetic, its own answer keys and split). h2 reads the
official H2 summaries (rules only) and writes one evaluate.py line per summary;
for --split test the default --out is submission/H2_predictions.jsonl.
"""

import argparse
import io
import json
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from caresetu.core.extract import LLM
from caresetu.core.finder import finder_from_env
from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import Document, ingest_file, ingest_text
from caresetu.core.readability import EN_TARGET
from caresetu.core.repair import SHORT_WORDS, Result, finish
from caresetu.core.report import read_report
from caresetu.core.schema import CarePlan
from caresetu.core.simplify import free_texts
from caresetu.score import score_doc, summarize
from caresetu.score_cs import score as score_cs

ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC = ROOT / "synthetic"
CACHE = ROOT / ".cache" / "llm"
H2_SPLIT = ROOT / "testdata" / "h2" / "dev_split.json"


def load_inputs(path: Path) -> list[tuple[str, Document]]:
    """A folder of .pdf/.txt/.md/.json files, one such file, or a synthetic
    batch .json (a list; a single summary .json is an object)."""
    if path.is_dir():
        files = sorted(
            p
            for p in path.iterdir()
            if p.suffix.lower() in (".pdf", ".txt", ".md", ".json")
        )
        return [(p.stem, ingest_file(p)) for p in files]
    if path.suffix.lower() == ".json":
        batch = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(batch, list):
            return [(item["id"], ingest_text(item["summary_text"])) for item in batch]
    return [(path.stem, ingest_file(path))]


def split_ids(name: str) -> set[str]:
    split = json.loads((SYNTHETIC / "split.json").read_text(encoding="utf-8"))
    return set(split[name])


def lines_json(result: Result) -> str:
    free_text = []
    for text in free_texts(result.plan):
        en, hi = result.simple.get(text, (text, None))
        free_text.append({"source": text, "en": en, "hi": hi})
    return json.dumps(
        {
            "needs_human_review": result.needs_human_review,
            "review": result.review,
            "notes": result.notes,
            "issues": [asdict(i) for i in result.issues],
            "english": result.english,
            "hindi": result.hindi,
            # hi None: not simplified, the source text is shown as written
            "free_text": free_text,
            "readability": result.readability,
            "repair": dict(result.stats),
        },
        ensure_ascii=False,
        indent=2,
    )


def run(
    inputs: list[Path], out: Path, ids: str | None, llm: LLM | None, pdf: bool = False
) -> int:
    docs = [d for p in inputs for d in load_inputs(p)]
    if ids is not None:
        keep = split_ids(ids)
        docs = [d for d in docs if d[0] in keep]
    out.mkdir(parents=True, exist_ok=True)
    failed = reviews = 0
    stats: Counter[str] = Counter()
    grades: list[float] = []
    short = 0
    for n, (doc_id, doc) in enumerate(docs, start=1):
        for old in (
            "json",
            "out.json",
            "review.json",
            "report.json",
            "error.json",
            "en.pdf",
            "hi.pdf",
        ):
            (out / f"{doc_id}.{old}").unlink(missing_ok=True)
        try:
            plan, plan_review = hybrid(doc, llm, finder_from_env())
            result = finish(doc, plan, plan_review, llm)
        except Exception as err:  # noqa: BLE001 - one bad document must not stop 2,000
            failed += 1
            error = {"error": f"{type(err).__name__}: {err}"}
            (out / f"{doc_id}.error.json").write_text(
                json.dumps(error, indent=2), encoding="utf-8"
            )
            print(
                f"[{n}/{len(docs)}] {doc_id}: FAILED {error['error'][:200]}", flush=True
            )
            continue
        (out / f"{doc_id}.json").write_text(
            plan.model_dump_json(indent=2), encoding="utf-8"
        )
        (out / f"{doc_id}.out.json").write_text(lines_json(result), encoding="utf-8")
        (out / f"{doc_id}.report.json").write_text(
            json.dumps(read_report(doc, plan), indent=2), encoding="utf-8"
        )
        if pdf:
            from caresetu.core.fridge import sheet_pdf  # needs WeasyPrint's libraries

            for lang in ("en", "hi"):
                (out / f"{doc_id}.{lang}.pdf").write_bytes(sheet_pdf(result, lang))
        stats += result.stats
        grades += [
            float(r["en_grade"])  # type: ignore[arg-type]
            for r in result.readability
            if not r["too_short_to_grade"]
        ]
        short += sum(bool(r["too_short_to_grade"]) for r in result.readability)
        review = result.review
        if review:
            reviews += 1
            (out / f"{doc_id}.review.json").write_text(
                json.dumps(review, indent=2), encoding="utf-8"
            )
        status = f"needs review ({review[-1][:120]})" if review else "ok"
        print(f"[{n}/{len(docs)}] {doc_id}: {status}", flush=True)
    print(
        f"{len(docs) - failed}/{len(docs)} documents written to {out}, {reviews} need review"
    )
    print("repair:", ", ".join(f"{k} {v}" for k, v in sorted(stats.items())) or "none")
    if grades:
        easy = sum(g <= EN_TARGET for g in grades)
        print(
            f"readability: {easy}/{len(grades)} simplified lines at Class 8 or below"
            f" ({short} lines of {SHORT_WORDS} words or fewer not graded)"
        )
    return 1 if failed else 0


def score(
    pred: Path, ids: str | None, verbose: bool, key_files: list[Path] | None = None
) -> int:
    keys = {}
    for path in key_files or sorted(SYNTHETIC.glob("batch_*.json")):
        for item in json.loads(path.read_text(encoding="utf-8")):
            keys[item["id"]] = item["answer_key"]
    wanted = sorted(split_ids(ids) if ids is not None else keys)
    scores = []
    for doc_id in wanted:
        path = pred / f"{doc_id}.json"
        plan = (
            CarePlan.model_validate_json(path.read_text(encoding="utf-8"))
            if path.exists()
            else None
        )
        notes = pred / f"{doc_id}.review.json"
        review = json.loads(notes.read_text(encoding="utf-8")) if notes.exists() else []
        scores.append(score_doc(doc_id, keys[doc_id], plan, review))
    print(summarize(scores))
    if verbose:
        for s in scores:
            for detail in s.details:
                print(f"{s.doc_id}  {detail}")
    return 0


def h2(pack: Path, split: str, out: Path | None) -> int:
    """Official H2 summaries -> evaluate.py JSON lines (rules only, no AI)."""
    from caresetu.core.h2 import load_drugs, read_h2
    from caresetu.core.h2_text import official

    data = pack / "data"
    texts = {}
    with (data / "summaries.jsonl").open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            texts[row["summary_id"]] = row["text"]
    if split in ("tune", "holdout"):
        ids = json.loads(H2_SPLIT.read_text(encoding="utf-8"))[split]
    elif split == "all":
        ids = list(texts)
    else:
        ids = (data / f"{split}_ids.csv").read_text(encoding="utf-8").split()[1:]
    if out is None:
        out = (
            Path("submission/H2_predictions.jsonl")
            if split == "test"
            else Path(f"h2_{split}.jsonl")
        )
    drugs = load_drugs(data / "drug_reference.csv")
    review = 0
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        for sid in ids:
            rec = official(sid, read_h2(texts[sid], drugs))
            review += len(rec["needs_review"])
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"{len(ids)} summaries -> {out}; review notes: {review}")
    return 0


def main(argv: Sequence[str] | None = None, llm: LLM | None = None) -> int:
    # Progress lines can quote Hindi; a Windows console defaults to cp1252.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m caresetu.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    run_cmd = commands.add_parser("run", help="extract a care plan per summary")
    run_cmd.add_argument("--input", type=Path, nargs="+", required=True)
    run_cmd.add_argument("--out", type=Path, required=True)
    run_cmd.add_argument("--ids", choices=["dev", "holdout"])
    run_cmd.add_argument("--no-llm", action="store_true", help="rules only")
    run_cmd.add_argument("--pdf", action="store_true", help="write fridge sheets")
    score_cmd = commands.add_parser(
        "score", help="score plans against the synthetic keys"
    )
    score_cmd.add_argument("--pred", type=Path, required=True)
    score_cmd.add_argument("--ids", choices=["dev", "holdout"])
    score_cmd.add_argument("--verbose", action="store_true")
    score_cmd.add_argument(
        "--keys", type=Path, nargs="+", help="answer keys (default: synthetic batches)"
    )
    cs_cmd = commands.add_parser("score-cs", help="score plans against test set 2")
    cs_cmd.add_argument("--pred", type=Path, required=True)
    cs_cmd.add_argument("--ids", choices=["dev", "holdout"])
    cs_cmd.add_argument("--verbose", action="store_true")
    h2_cmd = commands.add_parser(
        "h2", help="official H2 summaries -> evaluate.py lines"
    )
    h2_cmd.add_argument(
        "--split", choices=["dev", "test", "tune", "holdout", "all"], required=True
    )
    h2_cmd.add_argument("--pack", type=Path, default=Path("data/H2"))
    h2_cmd.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    if args.command == "h2":
        return h2(args.pack, args.split, args.out)

    if args.command == "score-cs":
        print(score_cs(args.pred, args.ids, args.verbose))
        return 0
    if args.command == "score":
        return score(args.pred, args.ids, args.verbose, args.keys)
    if args.no_llm:
        llm = None
    elif llm is None:
        from caresetu.core.llm import llm_from_env

        llm = llm_from_env(CACHE)
    return run(args.input, args.out, args.ids, llm, args.pdf)


if __name__ == "__main__":
    sys.exit(main())
