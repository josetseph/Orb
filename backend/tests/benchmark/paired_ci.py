#!/usr/bin/env python3
"""Re-score set A (MuSiQue, HotpotQA) from the saved answers with today's ``evaluate.score_answer``. No model calls.

    python tests/benchmark/paired_ci.py [Results/agentic-search]

For each dataset and arm: mean EM and F1 with a bootstrap 95% CI, and the paired bootstrap CI of each arm's F1
minus grep's on the same questions. Rows whose saved score differs from today's are counted and listed.
Writes <results>/paired_ci.json.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import score_answer  # noqa: E402

ARMS = ("closed", "grep", "grep+orb", "orb")
B, SEED = 10_000, 0


def ci(values: list[float]) -> tuple[float, float]:
    rng = random.Random(SEED)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return means[int(0.025 * B)], means[int(0.975 * B)]


def main(root: Path) -> dict:
    out = {}
    for ds in ("musique", "hotpotqa"):
        f1s, report = {}, {}
        for arm in ARMS:
            rows = [json.loads(line) for line in (root / ds / f"{arm}.jsonl").read_text().splitlines() if line.strip()]
            changed = []
            em, f1 = {}, {}
            for r in rows:
                s = score_answer(r["expected"], r["answer"] or "")
                em[r["id"]], f1[r["id"]] = float(s["exact_match"]), s["answer_f1"]
                if bool(s["exact_match"]) != bool(r.get("exact_match")) or abs(s["answer_f1"] - (r.get("answer_f1") or 0)) > 1e-9:
                    changed.append(r["id"])
            f1s[arm] = f1
            report[arm] = {"n": len(rows), "em": sum(em.values()) / len(em), "f1": sum(f1.values()) / len(f1),
                           "f1_ci95": ci(list(f1.values())), "rows_rescored_differently": changed}
        for arm in ARMS:
            if arm != "grep":
                ids = sorted(set(f1s[arm]) & set(f1s["grep"]))
                diffs = [f1s[arm][i] - f1s["grep"][i] for i in ids]
                report[arm]["f1_minus_grep"] = sum(diffs) / len(diffs)
                report[arm]["f1_minus_grep_ci95"] = ci(diffs)
        out[ds] = report
    # LoCoMo and LongMemEval: judge verdicts (judge.py), LongMemEval's two parts pooled. Accuracy, bootstrap CI,
    # and the paired CI of each arm minus grep over the questions both arms answered.
    for ds, parts in (("locomo", ["locomo"]), ("longmemeval", ["longmemeval", "longmemeval_b"])):
        acc, report = {}, {}
        for arm in ("full", "grep", "grep+orb", "orb"):
            v = {}
            for part in parts:
                p = root / part / f"{arm}.judged.jsonl"
                if p.is_file():
                    v.update({(r := json.loads(line))["id"]: float(r["correct"]) for line in p.read_text().splitlines() if line.strip()})
            if v:
                acc[arm] = v
                report[arm] = {"n": len(v), "correct": int(sum(v.values())), "acc": sum(v.values()) / len(v),
                               "acc_ci95": ci(list(v.values()))}
        for arm in acc:
            if arm != "grep":
                ids = sorted(set(acc[arm]) & set(acc["grep"]))
                diffs = [acc[arm][i] - acc["grep"][i] for i in ids]
                report[arm].update(paired_n=len(ids), acc_minus_grep=sum(diffs) / len(diffs), acc_minus_grep_ci95=ci(diffs))
        out[ds] = report
    (root / "paired_ci.json").write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    res = main(Path(sys.argv[1] if len(sys.argv) > 1 else "Results/agentic-search"))
    for ds, rep in res.items():
        for arm, r in rep.items():
            if "acc" in r:
                d = (f"  vs grep {r['acc_minus_grep']:+.3f} [{r['acc_minus_grep_ci95'][0]:+.3f}, "
                     f"{r['acc_minus_grep_ci95'][1]:+.3f}] (paired n={r['paired_n']})") if "acc_minus_grep" in r else ""
                print(f"{ds:11s} {arm:9s} {r['correct']}/{r['n']} = {r['acc']:.3f} "
                      f"[{r['acc_ci95'][0]:.3f}, {r['acc_ci95'][1]:.3f}]{d}")
                continue
            d = f"  vs grep {r['f1_minus_grep']:+.3f} [{r['f1_minus_grep_ci95'][0]:+.3f}, {r['f1_minus_grep_ci95'][1]:+.3f}]" if "f1_minus_grep" in r else ""
            print(f"{ds:9s} {arm:9s} n={r['n']} EM {r['em']:.2f} F1 {r['f1']:.3f} "
                  f"[{r['f1_ci95'][0]:.3f}, {r['f1_ci95'][1]:.3f}]{d}  changed {len(r['rows_rescored_differently'])}")
