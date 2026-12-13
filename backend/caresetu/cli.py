"""Command line: run the pipeline over many summaries, then score the results.

    python -m caresetu.cli run --input <dir|file|batch.json> ... --out <dir> [--ids dev] [--no-llm]
    python -m caresetu.cli score --pred <dir> [--ids dev] [--verbose]

run writes <id>.json (a CarePlan) per document, plus <id>.review.json listing
what a human must check. A document that fails gets <id>.error.json and the
batch keeps going. --no-llm uses the rules alone (no key, no limits). score compares <id>.json files with the
synthetic answer keys (our scorer, not evaluate.py).
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from caresetu.core.extract import LLM
from caresetu.core.hybrid import hybrid
from caresetu.core.ingest import Document, ingest_file, ingest_text
from caresetu.core.schema import CarePlan
from caresetu.score import score_doc, summarize

ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC = ROOT / "synthetic"
CACHE = ROOT / ".cache" / "llm"


def load_inputs(path: Path) -> list[tuple[str, Document]]:
    """A folder of .pdf/.txt files, one such file, or a synthetic batch .json."""
    if path.is_dir():
        files = sorted(
            p for p in path.iterdir() if p.suffix.lower() in (".pdf", ".txt")
        )
        return [(p.stem, ingest_file(p)) for p in files]
    if path.suffix.lower() == ".json":
        batch = json.loads(path.read_text(encoding="utf-8"))
        return [(item["id"], ingest_text(item["summary_text"])) for item in batch]
    return [(path.stem, ingest_file(path))]


def split_ids(name: str) -> set[str]:
    split = json.loads((SYNTHETIC / "split.json").read_text(encoding="utf-8"))
    return set(split[name])


def run(inputs: list[Path], out: Path, ids: str | None, llm: LLM | None) -> int:
    docs = [d for p in inputs for d in load_inputs(p)]
    if ids is not None:
        keep = split_ids(ids)
        docs = [d for d in docs if d[0] in keep]
    out.mkdir(parents=True, exist_ok=True)
    failed = reviews = 0
    for n, (doc_id, doc) in enumerate(docs, start=1):
        for old in ("json", "review.json", "error.json"):  # from an earlier run
            (out / f"{doc_id}.{old}").unlink(missing_ok=True)
        try:
            plan, review = hybrid(doc, llm)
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
    return 1 if failed else 0


def score(pred: Path, ids: str | None, verbose: bool) -> int:
    keys = {}
    for path in sorted(SYNTHETIC.glob("batch_*.json")):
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
        scores.append(score_doc(doc_id, keys[doc_id], plan))
    print(summarize(scores))
    if verbose:
        for s in scores:
            for detail in s.details:
                print(f"{s.doc_id}  {detail}")
    return 0


def main(argv: Sequence[str] | None = None, llm: LLM | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m caresetu.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    run_cmd = commands.add_parser("run", help="extract a care plan per summary")
    run_cmd.add_argument("--input", type=Path, nargs="+", required=True)
    run_cmd.add_argument("--out", type=Path, required=True)
    run_cmd.add_argument("--ids", choices=["dev", "holdout"])
    run_cmd.add_argument("--no-llm", action="store_true", help="rules only")
    score_cmd = commands.add_parser(
        "score", help="score plans against the synthetic keys"
    )
    score_cmd.add_argument("--pred", type=Path, required=True)
    score_cmd.add_argument("--ids", choices=["dev", "holdout"])
    score_cmd.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "score":
        return score(args.pred, args.ids, args.verbose)
    if args.no_llm:
        llm = None
    elif llm is None:
        from caresetu.core.llm import cached, groq_from_env

        groq, model_id = groq_from_env()
        llm = cached(groq, model_id, CACHE)
    return run(args.input, args.out, args.ids, llm)


if __name__ == "__main__":
    sys.exit(main())
