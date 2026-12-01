"""Turn Orb evaluate.py output into arm rows (<dataset>/orb.jsonl) and compare with arms 0/1/3."""
import json, sys, statistics as st
from pathlib import Path
src, R = Path(sys.argv[1]), Path(sys.argv[2])
for d in ["musique", "hotpotqa"]:
    res = json.load(open(src / d / f"{d}.json"))["results"]
    arms = {a: {json.loads(l)["id"]: json.loads(l) for l in open(R / d / f"{a}.jsonl")} for a in ["closed", "grep", "grep+orb"]}
    rows = []
    for x in res:
        ref = arms["grep"][x["test_id"]]
        rows.append({"id": x["test_id"], "question": x["question"], "expected": x["expected_answer"],
                     "hop_count": ref.get("hop_count"), "answer": x["actual_answer"], "error": x["error"],
                     "exact_match": x["exact_match"], "answer_f1": x["answer_f1"],
                     "seconds": round(x["total_time_ms"] / 1000, 1), "retrieval_recall": x["retrieval_recall"]})
    assert len(rows) == 50 and {r["id"] for r in rows} == set(arms["grep"])
    (R / d / "orb.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    ok = [r for r in rows if not r["error"]]
    f1 = lambda rs: st.mean(r["answer_f1"] for r in rs)
    em = lambda rs: st.mean(1 if r["exact_match"] else 0 for r in rs)
    t = sorted(r["seconds"] for r in ok)
    print(f"== {d}: orb F1 {f1(rows):.3f} EM {em(rows):.2f} | answered-only ({len(ok)}) F1 {f1(ok):.3f} EM {em(ok):.2f} | median {st.median(t)} s p95 {t[int(.95*len(t))-1]} s")
    for a, A in arms.items():
        print(f"   {a}: F1 {f1(A.values()):.3f}")
    g = arms["grep"]
    print("   orb right, grep wrong:", [(r["id"], r["answer"][:40], r["expected"]) for r in rows if r["answer_f1"] >= .5 and g[r["id"]]["answer_f1"] < .5])
    print("   grep right, orb wrong:", [(r["id"], (r["answer"] or r["error"] or "")[:60], r["expected"]) for r in rows if r["answer_f1"] < .5 and g[r["id"]]["answer_f1"] >= .5])
    if d == "musique":
        for h in (2, 3, 4):
            hs = [r for r in rows if r["hop_count"] == h]
            print(f"   {h}-hop n={len(hs)} F1 {f1(hs):.2f}")
