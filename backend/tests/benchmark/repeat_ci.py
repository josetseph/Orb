#!/usr/bin/env python3
"""Repeat runs (V1): each arm's score per run, mean and standard deviation across runs, and the paired bootstrap
interval of each arm minus grep, resampling questions with each question's score averaged over that arm's runs.
No model calls.

    python tests/benchmark/repeat_ci.py [Results/agentic-search]

Runs: "." is the first run (the paper's), r2/r3 repeat it with the same code; c1-c3 are the Orb arms rerun with the
current Orb code; eq1-eq3 are grep on MuSiQue's equal vault (the 9 notes that failed extraction removed).
A question an arm has no row for (a safety-filter refusal, never saved) scores 0, as in the paper.
Writes <results>/repeat_ci.json.
"""

from __future__ import annotations

import json
import random
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import score_answer  # noqa: E402

HERE = Path(__file__).resolve().parent
B, SEED = 10_000, 0
ORB_RUNS = ["c1", "c2", "c3"]
AWK_RUNS = ["a1", "a2", "a3"]  # the awk arm (agent_arms.py --arm awk): grep's search tool swapped for awk
PLAN = {  # dataset: (parts pooled, {arm: runs})
    "musique": (["musique"], {"closed": [".", "r2", "r3"], "grep": ["eq1", "eq2", "eq3"], "grep (unequal vault)": ["."],
                              "grep+orb": ORB_RUNS, "orb": ORB_RUNS, "awk": AWK_RUNS}),
    "hotpotqa": (["hotpotqa"], {"closed": [".", "r2", "r3"], "grep": [".", "r2", "r3"], "grep+orb": ORB_RUNS,
                                "orb": ORB_RUNS, "awk": AWK_RUNS}),
    "locomo": (["locomo"], {"full": [".", "r2", "r3"], "grep": [".", "r2", "r3"], "grep+orb": ORB_RUNS,
                            "orb": ORB_RUNS, "awk": AWK_RUNS}),
    "longmemeval": (["longmemeval", "longmemeval_b"], {"full": [".", "r2", "r3"], "grep": [".", "r2", "r3"],
                                                       "grep+orb": ORB_RUNS, "orb": ORB_RUNS, "awk": AWK_RUNS}),
}


def ci(values: list[float]) -> tuple[float, float]:
    rng = random.Random(SEED)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return means[int(0.025 * B)], means[int(0.975 * B)]


def scores(root: Path, part: str, run: str, arm: str, judged: bool) -> dict[str, float] | None:
    base = root / part / run
    name = "grep" if arm.startswith("grep (") else arm
    path = base / f"{name}.judged.jsonl" if judged else base / f"{name}.jsonl"
    if not path.is_file():
        return None
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if judged:
        return {r["id"]: float(r["correct"] is True) for r in rows}
    return {r["id"]: score_answer(r["expected"], r["answer"] or "")["answer_f1"] for r in rows}


def main(root: Path) -> dict:
    out = {}
    for ds, (parts, arms) in PLAN.items():
        judged = ds in ("locomo", "longmemeval")
        per_arm: dict[str, list[dict[str, float]]] = {}
        for arm, runs in arms.items():
            got = []
            for run in runs:
                merged: dict[str, float] = {}
                for part in parts:
                    s = scores(root, part, run, arm, judged)
                    if s is not None:
                        merged.update(s)
                if merged:
                    got.append(merged)
            per_arm[arm] = got
        # the question set: every question any grep run answered (grep has no refusals)
        ids = sorted(set().union(*per_arm["grep"]))
        report = {}
        for arm, runs in per_arm.items():
            if not runs:
                continue
            q_ids =sorted(set().union(*runs)) if arm == "full" else ids  # full history ran on 20 of S4's 40
            totals = [sum(r.get(i, 0.0) for i in q_ids) / len(q_ids) for r in runs]
            entry = {"n": len(q_ids), "runs": len(runs), "per_run": totals, "mean": statistics.mean(totals),
                     "sd": statistics.stdev(totals) if len(totals) > 1 else None,
                     "missing_rows": [len(set(q_ids) - set(r)) for r in runs]}
            if arm != "grep":
                both = sorted(set(q_ids) & set(ids))
                avg = {i: sum(r.get(i, 0.0) for r in runs) / len(runs) for i in both}
                gavg = {i: sum(r.get(i, 0.0) for r in per_arm["grep"]) / len(per_arm["grep"]) for i in both}
                diffs = [avg[i] - gavg[i] for i in both]
                entry.update(paired_n=len(both), minus_grep=sum(diffs) / len(diffs), minus_grep_ci95=ci(diffs))
            report[arm] = entry
        out[ds] = report
    (root / "repeat_ci.json").write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    res = main(Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parents[2] / "Results/agentic-search"))
    for ds, rep in res.items():
        for arm, r in rep.items():
            runs = " ".join(f"{t:.3f}" for t in r["per_run"])
            sd = f"{r['sd']:.3f}" if r["sd"] is not None else "-"
            d = (f"  minus grep {r['minus_grep']:+.3f} [{r['minus_grep_ci95'][0]:+.3f}, {r['minus_grep_ci95'][1]:+.3f}]"
                 f" (n={r['paired_n']})") if "minus_grep" in r else ""
            print(f"{ds:11s} {arm:20s} n={r['n']:3d} runs [{runs}] mean {r['mean']:.3f} sd {sd}"
                  f" missing {r['missing_rows']}{d}")
