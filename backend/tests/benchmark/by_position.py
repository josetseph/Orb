#!/usr/bin/env python3
"""Answer F1 by where a question's gold passages sat in their long documents (packed datasets only).

A question counts as "middle" when any of its gold passages sits in the middle third of its document, else
"edges". If extraction loses what sits mid-document, middle questions score lower than edge questions.

    python tests/benchmark/by_position.py ../Results/long-64k/base/r25/musique_long64k.json ../Results/long-64k/<variant>/r25/...
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def bucket(positions: list[float]) -> str:
    return "middle" if any(1 / 3 <= p < 2 / 3 for p in positions) else "edges"


def main() -> None:
    for arg in sys.argv[1:]:
        run = json.loads(Path(arg).read_text())
        manifest = json.loads((HERE / f"{run['dataset']}_manifest.json").read_text())
        where = {tc["id"]: [g["position"] for g in tc["gold_positions"]] for tc in manifest["test_cases"]}
        scores: dict[str, list[float]] = {"edges": [], "middle": []}
        for row in run["results"]:
            if row["test_id"] in where:
                scores[bucket(where[row["test_id"]])].append(float(row.get("answer_f1") or 0))
        line = " | ".join(f"{k} n={len(v)} F1 {sum(v) / len(v):.3f}" for k, v in scores.items() if v)
        print(f"{arg}: {line}")


if __name__ == "__main__":
    main()
