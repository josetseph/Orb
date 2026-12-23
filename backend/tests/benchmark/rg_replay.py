#!/usr/bin/env python3
"""Replay the grep agent's own searches with ripgrep, timed: grep's retrieval step alone, for Larry's comparison
with Orb's retrieval step (retrieval_eval.py's per-query seconds), on the same machine.

Each Grep call in the grep arm's transcripts becomes one `rg` command over the same notes, with the same pattern and
flags (Claude Code's Grep tool runs ripgrep). The answering model is not involved. For each call: wall seconds and
the peak resident memory of the rg process (getrusage). A failed rg (exit 2) is recorded as failed, not retried.

    python tests/benchmark/rg_replay.py --vault snapshots/idx-hotpotqa-f6803d70/vaults/default \\
        --transcripts 'Results/agentic-search/hotpotqa/transcripts/grep/*.jsonl' --out Results/timing/rg-hotpotqa.json
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path

MODES = {"files_with_matches": ["-l"], "count": ["-c"], "content": ["-n"]}


def rg_args(call: dict) -> list[str]:
    """Claude Code's Grep input as ripgrep arguments (head_limit/offset only trim what is shown: rg scans the same)."""
    args = ["rg", "--no-config", "--color=never", *MODES[call.get("output_mode") or "files_with_matches"]]
    for flag in ("-i", "-o"):
        if call.get(flag):
            args.append(flag)
    for flag in ("-A", "-B", "-C"):
        if call.get(flag) is not None:
            args += [flag, str(call[flag])]
    if call.get("multiline"):
        args += ["-U", "--multiline-dotall"]
    if call.get("glob"):
        args += ["--glob", call["glob"]]
    if call.get("type"):
        args += ["--type", call["type"]]
    return [*args, "-e", call["pattern"], vault_path(call.get("path"))]


def vault_path(path: str | None) -> str:
    """The agent's path, relative to the notes: it worked in a temporary copy (``.../orb-arm-XXXX/``)."""
    if not path or "/orb-arm-" not in path:
        return path or "."
    return path.split("/orb-arm-", 1)[1].partition("/")[2] or "."


def run(args: list[str], cwd: Path) -> dict:
    start = time.perf_counter()
    proc = subprocess.Popen(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = proc.stdout.read(), proc.stderr.read()  # not communicate(): wait4 must reap it for its usage
    _, status, usage = os.wait4(proc.pid, 0)
    seconds = time.perf_counter() - start
    proc.returncode = os.waitstatus_to_exitcode(status)
    kb = usage.ru_maxrss // 1024 if platform.system() == "Darwin" else usage.ru_maxrss  # bytes on macOS, KB on Linux
    return {"seconds": round(seconds, 4), "max_rss_kb": kb, "exit": proc.returncode, "lines": out.count(b"\n"),
            **({"error": err.decode(errors="replace")[-300:]} if proc.returncode not in (0, 1) else {})}


def grep_calls(path: str) -> list[dict]:
    calls = []
    for line in open(path, encoding="utf-8"):
        event = json.loads(line) if line.startswith("{") else {}
        if event.get("type") == "assistant":
            calls += [b["input"] for b in event["message"].get("content", [])
                      if b.get("type") == "tool_use" and b.get("name") == "Grep"]
    return calls


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vault", required=True, type=Path)
    ap.add_argument("--transcripts", nargs="+", required=True, help="globs of the grep arm's transcript files")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    version = subprocess.run(["rg", "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    files = sorted(p for g in args.transcripts for p in glob.glob(g))
    if not files:
        sys.exit(f"no transcripts match {args.transcripts}")
    rows = []
    for path in files:
        for n, call in enumerate(grep_calls(path)):
            rows.append({"transcript": path, "question": Path(path).stem, "call": n, "input": call,
                         **run(rg_args(call), args.vault)})
    per_question: dict[tuple, float] = {}
    for r in rows:
        key = (str(Path(r["transcript"]).parent), r["question"])
        per_question[key] = per_question.get(key, 0.0) + r["seconds"]
    ok = [r for r in rows if r["exit"] in (0, 1)]  # 1 = no match
    if not ok:
        sys.exit(f"all {len(rows)} rg calls failed, e.g. {rows[0].get('error') if rows else 'no Grep calls found'}")
    q = sorted(per_question.values())
    summary = {"ripgrep": version, "machine": platform.platform(), "calls": len(rows), "failed": len(rows) - len(ok),
               "questions": len(q), "call_seconds_median": statistics.median(r["seconds"] for r in ok),
               "question_seconds_median": statistics.median(q), "question_seconds_max": q[-1],
               "peak_rss_mb": round(max(r["max_rss_kb"] for r in ok) / 1024, 1)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summary, "calls": rows}, indent=1))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
