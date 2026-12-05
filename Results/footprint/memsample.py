#!/usr/bin/env python3
"""Sample resident memory (RSS) of a process tree once a second until its root exits.

    memsample.py <root-pid> <out.csv>

Sums RSS over every descendant of <root-pid>, leaving out the answering model's client (any command containing
"claude"): it runs in the grep arms too and is not part of the memory layer. Writes a timeline CSV
(t, total_mb, then one column per component) and prints the peak total and each component's peak.
"""
import csv
import subprocess
import sys
import time
from collections import defaultdict


def snapshot():
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,rss=,command="], capture_output=True, text=True).stdout
    procs = {}
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4:
            procs[int(parts[0])] = (int(parts[1]), int(parts[2]), parts[3])
    return procs


def component(cmd):
    c = cmd.lower()
    for key in ("qdrant", "meilisearch", "llama-server", "php", "uvicorn", "app.main", "run.py", "experiment.py",
                "retrieval_eval"):
        if key in c:
            return key
    return c.split()[0].rsplit("/", 1)[-1][:24]


def main(root, path):
    peak_total, peak_comp, rows = 0, defaultdict(int), []
    start = time.time()
    while True:
        procs = snapshot()
        if root not in procs:
            break
        children = defaultdict(list)
        for pid, (ppid, _, _) in procs.items():
            children[ppid].append(pid)
        stack, tree = [root], []
        while stack:
            p = stack.pop()
            tree.append(p)
            stack.extend(children.get(p, []))
        comp = defaultdict(int)
        for p in tree:
            _, rss_kb, cmd = procs[p]
            if "claude" in cmd.lower():
                continue
            comp[component(cmd)] += rss_kb
        total = sum(comp.values())
        peak_total = max(peak_total, total)
        for k, v in comp.items():
            peak_comp[k] = max(peak_comp[k], v)
        rows.append({"t": round(time.time() - start, 1), "total_mb": round(total / 1024), **{k: round(v / 1024) for k, v in comp.items()}})
        time.sleep(1)
    keys = sorted({k for r in rows for k in r} - {"t", "total_mb"})
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["t", "total_mb", *keys])
        w.writeheader()
        w.writerows(rows)
    print(f"PEAK total {peak_total / 1024:.0f} MB over {len(rows)} samples")
    for k, v in sorted(peak_comp.items(), key=lambda x: -x[1]):
        print(f"  {k:20s} {v / 1024:7.0f} MB")


if __name__ == "__main__":
    main(int(sys.argv[1]), sys.argv[2])
