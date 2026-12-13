"""Split the synthetic summaries into dev / holdout, per domain, once.

Usage: python synthetic/make_split.py

Dev ids may be used for prompt work. Holdout ids are only for the final score:
never read them while building prompts. Fixed seed, so the split never changes.
"""

import json
import random
from pathlib import Path

HERE = Path(__file__).parent
SEED = 20261213
HOLDOUT_PER_DOMAIN = 3


def main() -> None:
    by_domain: dict[str, list[str]] = {}
    for path in sorted(HERE.glob("batch_*.json")):
        for item in json.loads(path.read_text(encoding="utf-8")):
            by_domain.setdefault(item["domain"], []).append(item["id"])
    rng = random.Random(SEED)
    split: dict[str, list[str]] = {"dev": [], "holdout": []}
    for domain in sorted(by_domain):
        ids = sorted(by_domain[domain])
        holdout = set(rng.sample(ids, HOLDOUT_PER_DOMAIN))
        split["holdout"] += [i for i in ids if i in holdout]
        split["dev"] += [i for i in ids if i not in holdout]
    (HERE / "split.json").write_text(
        json.dumps(split, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
