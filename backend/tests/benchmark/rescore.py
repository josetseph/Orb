"""Re-score every saved QA answer with today's scorer (evaluate.score_answer), so runs from Feb 2026 on compare.

    python tests/benchmark/rescore.py <Results dir>... --out rescored.csv      # from backend/

Reads each result file's per-question (expected, answer) pairs in any of the harness's past formats. A question
with an error or no answer scores 0 and stays in n. Writes one row per file: n, EM, F1 with a 95% bootstrap
interval, and the F1 the file itself recorded (so a scorer change shows up as a difference).
"""

from __future__ import annotations

import csv
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import score_answer  # noqa: E402  pylint: disable=wrong-import-position

PAIRS = (("expected_answer", "actual_answer"), ("expected", "final_answer"), ("expected", "answer"))


def rows_of(path: Path) -> list[dict]:
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in path.open() if line.strip()]
    data = json.loads(path.read_text())
    rows = data.get("results") if isinstance(data, dict) else None
    return rows if isinstance(rows, list) else []


def qa_pairs(rows: list[dict]) -> list[tuple[str, str, float | None]] | None:
    if not rows or not isinstance(rows[0], dict):
        return None
    keys = next((k for k in PAIRS if k[0] in rows[0] and k[1] in rows[0]), None)
    if keys is None:
        return None
    stored = next((k for k in ("answer_f1", "f1") if k in rows[0]), None)
    return [(str(r.get(keys[0]) or ""), str(r.get(keys[1]) or "") if not r.get("error") else "",
             r.get(stored) if stored else None) for r in rows]


def bootstrap(values: list[float], draws: int = 2000) -> tuple[float, float]:
    rng = random.Random(0)
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(draws))
    return means[int(0.025 * draws)], means[int(0.975 * draws)]


def rescore(path: Path) -> dict | None:
    try:
        pairs = qa_pairs(rows_of(path))
    except (OSError, ValueError, AttributeError):
        return None
    if not pairs:
        return None
    scores = [score_answer(e, a) if a else {"exact_match": False, "answer_f1": 0.0} for e, a, _ in pairs]
    f1 = [s["answer_f1"] for s in scores]
    low, high = bootstrap(f1)
    stored = [s for _, _, s in pairs if isinstance(s, (int, float))]
    return {"n": len(pairs), "answered": sum(1 for _, a, _ in pairs if a.strip()),
            "em": round(sum(s["exact_match"] for s in scores) / len(scores), 3),
            "f1": round(sum(f1) / len(f1), 3), "f1_low": round(low, 3), "f1_high": round(high, 3),
            "stored_f1": round(sum(stored) / len(stored), 3) if len(stored) == len(pairs) else ""}


def main() -> None:
    args = sys.argv[1:]
    out = Path(args[args.index("--out") + 1]) if "--out" in args else Path("rescored.csv")
    roots = [Path(a) for a in args if a != "--out" and Path(a) != out]
    rows = []
    for root in roots:
        for path in sorted(p for p in root.rglob("*") if p.suffix in (".json", ".jsonl") and "transcripts" not in p.parts):
            if (result := rescore(path)) is not None:
                rows.append({"file": str(path), **result})
    with out.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["file", "n", "answered", "em", "f1", "f1_low", "f1_high", "stored_f1"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} result files -> {out}")


if __name__ == "__main__":
    main()
