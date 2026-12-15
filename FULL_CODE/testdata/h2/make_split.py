"""Split the 200 official dev summaries into 150 to tune on and 50 held out.

Stratified by condition_group, fixed seed. The 50 gold examples are always in
the tune part (we read their wording), so the held-out 50 stay unseen.
Run from the project top: python FULL_CODE/testdata/h2/make_split.py
"""

import json
import random
from pathlib import Path

PACK = Path(__file__).resolve().parents[3] / "data" / "H2" / "data"
OUT = Path(__file__).with_name("dev_split.json")


def main() -> None:
    keys = [
        json.loads(line)
        for line in (PACK / "dev_fact_key.jsonl").open(encoding="utf-8")
    ]
    gold = {
        json.loads(line)["summary_id"]
        for line in (PACK / "gold_examples" / "gold_examples.jsonl").open(
            encoding="utf-8"
        )
    }
    rng = random.Random(2026)
    holdout: list[str] = []
    groups = sorted({k["condition_group"] for k in keys})
    for group in groups:
        free = sorted(
            k["summary_id"]
            for k in keys
            if k["condition_group"] == group and k["summary_id"] not in gold
        )
        n = round(50 * sum(k["condition_group"] == group for k in keys) / len(keys))
        holdout += rng.sample(free, n)
    holdout = sorted(holdout)
    tune = sorted(k["summary_id"] for k in keys if k["summary_id"] not in holdout)
    OUT.write_text(
        json.dumps({"tune": tune, "holdout": holdout}, indent=1) + "\n",
        encoding="utf-8",
    )
    print(f"tune {len(tune)}, holdout {len(holdout)}")


if __name__ == "__main__":
    main()
