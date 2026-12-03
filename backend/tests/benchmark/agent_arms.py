#!/usr/bin/env python3
"""Opus as an agent over plain files, with and without Orb (Docs/plan-orb-vs-agentic-search.md, arms 0, 1 and 3).

One `claude -p` per question, on the user's subscription (no API key in the environment). The agent works in a fresh
temp copy of the notes Orb's index was built from (the snapshot's vault), so it sees the same corpus, never the repo,
whose manifests hold the answers, and never the dataset's file names, which carry question numbers. Each finished
question is one line in Results/agentic-search/<dataset>/<arm>.jsonl, and its full stream-json transcript (every tool
call and result) is saved beside it under transcripts/<arm>/<id>.jsonl; a rerun skips finished questions (successes only).

    python tests/benchmark/agent_arms.py --dataset musique --snapshot idx-musique-482d75c1 --arm grep --questions 5
    python tests/benchmark/agent_arms.py --dataset hotpotqa --snapshot idx-hotpotqa-f6803d70 --offset 20 --arm closed --questions 5
    python tests/benchmark/agent_arms.py ... --arm grep+orb --orb-url http://127.0.0.1:8701   # Orb running with that index
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))
from evaluate import score_answer  # noqa: E402

MODEL = "claude-opus-5-5"
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"], "additionalProperties": False}
TOOLS = {"closed": [], "grep": ["Grep", "Glob", "Read"], "grep+orb": ["Grep", "Glob", "Read", "Bash"]}
SHORT = "Answer with the shortest span that answers it, as a short-answer benchmark expects (a name, date, number, or yes/no)."
SUMMARY = "Answer in full, from what the notes say."  # set B: no gold span; the owner grades the answer 0-2


def prompt_for(arm: str, question: str, tool: str, summary: bool = False) -> str:
    style = SUMMARY if summary else SHORT
    if arm == "closed":
        return f"{question}\n\n{style}"
    lines = [f"Answer this question from the notes in this folder: {question}", "", style]
    if arm == "grep+orb":
        lines += ["", "You can also query Orb, a knowledge graph built over these same notes:",
                  f'- `python3 {tool} search "QUERY"` prints the notes Orb finds for the query, in full.',
                  f'- `python3 {tool} ask "QUESTION"` prints Orb\'s own answer and the notes it cited.']
    return "\n".join(lines)


def run_one(args, tc: dict, vault: Path, transcripts: Path) -> dict:
    tool = f"{HERE / 'orb_tool.py'} --base-url {args.orb_url}"
    cmd = ["claude", "-p", "--model", MODEL, "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
           "--no-session-persistence", "--output-format", "stream-json", "--verbose", "--json-schema", json.dumps(SCHEMA),
           "--max-turns", str(args.max_turns), "--tools", ",".join(TOOLS[args.arm])]
    if args.arm != "closed":
        allowed = TOOLS[args.arm][:3] + ([f"Bash(python3 {HERE / 'orb_tool.py'}:*)"] if args.arm == "grep+orb" else [])
        cmd += ["--allowedTools", ",".join(allowed)]
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY")}
    # Claude Code's Bash tool gives up after 2 minutes and backgrounds the command; one Orb `ask` takes about 5.
    env["BASH_DEFAULT_TIMEOUT_MS"] = env["BASH_MAX_TIMEOUT_MS"] = str(30 * 60 * 1000)
    with tempfile.TemporaryDirectory(prefix="orb-arm-") as tmp:
        work = Path(tmp).resolve()
        if args.arm != "closed":
            shutil.copytree(vault, work, dirs_exist_ok=True,
                            ignore=lambda _d, names: [n for n in names if n in args.skip])
        start = time.perf_counter()
        proc = subprocess.run(cmd, input=prompt_for(args.arm, tc["question"], tool, bool(tc.get("summary_question"))), capture_output=True, text=True, cwd=work,
                              env=env, timeout=3600, check=False)
        seconds = round(time.perf_counter() - start, 1)
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    transcripts.mkdir(parents=True, exist_ok=True)
    (transcripts / f"{tc['id']}.jsonl").write_text(proc.stdout, encoding="utf-8")  # also kept for failed tries
    result = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if result is None or (result.get("is_error") and result.get("subtype") != "error_max_turns"):
        raise RuntimeError(f"no result: {(result or {}).get('result') or proc.stderr[-300:]}")  # not saved: retried on resume
    uses = [b for e in events if e.get("type") == "assistant" for b in e["message"].get("content", []) if b.get("type") == "tool_use"]
    paths = [str(u["input"].get(k)) for u in uses for k in ("file_path", "path") if u["input"].get(k)]
    commands = [u["input"].get("command", "") for u in uses if u["name"] == "Bash"]
    out = result.get("structured_output")
    answer = out["answer"] if isinstance(out, dict) and set(out) == {"answer"} and isinstance(out["answer"], str) else None
    usage = result.get("usage") or {}
    return {
        "id": tc["id"], "question": tc["question"], "expected": tc["answer"], "hop_count": tc.get("hop_count"),
        "answer": answer or "", "malformed": answer is None, "turn_limit": result.get("subtype") == "error_max_turns",
        **{k: v for k, v in score_answer(tc["answer"], answer or "").items() if k in ("answer_f1", "exact_match")},
        "turns": result.get("num_turns"), "seconds": seconds, "cost_usd": result.get("total_cost_usd"),
        "input_tokens": sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")),
        "output_tokens": usage.get("output_tokens"), "tool_calls": len(uses),
        "orb_search": sum("orb_tool.py" in c and " search " in c for c in commands),
        "orb_ask": sum("orb_tool.py" in c and " ask " in c for c in commands),
        # Claude Code's own output file for a backgrounded command is not the agent leaving its folder; count it apart.
        "outside_paths": [p for p in paths if p.startswith("/") and not p.startswith((str(work), "/private" + str(work)))
                          and "/tasks/" not in p],
        "harness_paths": [p for p in paths if "/tasks/" in p and not p.startswith((str(work), "/private" + str(work)))],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--snapshot", required=True, help="index whose vault is the agent's notes folder")
    ap.add_argument("--arm", choices=sorted(TOOLS), required=True)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--questions", type=int, default=50)
    ap.add_argument("--max-turns", type=int, default=30)
    ap.add_argument("--orb-url", default="http://127.0.0.1:8701")
    ap.add_argument("--indexed-only", action="store_true", help="leave out notes the snapshot's index failed to ingest")
    args = ap.parse_args()
    manifest = json.loads((HERE / f"{args.dataset}_manifest.json").read_text(encoding="utf-8"))
    cases = manifest["test_cases"][args.offset: args.offset + args.questions]
    vault = REPO / "snapshots" / args.snapshot / "vaults" / "default"
    args.skip = set()
    if args.indexed_only:  # set B: every arm sees exactly the notes Orb indexed (failed notes are left out of all)
        with sqlite3.connect(f"file:{REPO / 'snapshots' / args.snapshot / 'orb.db'}?mode=ro", uri=True) as db:
            args.skip = {Path(p).name for (p,) in db.execute("SELECT rel_path FROM notes WHERE failed = 1")}
        print(f"--indexed-only: {len(args.skip)} notes Orb failed to index are left out", flush=True)
    path = REPO / "Results" / "agentic-search" / args.dataset / f"{args.arm}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    done = {json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines()} if path.is_file() else set()
    if args.arm == "grep+orb":  # the tool must work, or "the agent never used Orb" could hide a broken tool
        check = subprocess.run([sys.executable, str(HERE / "orb_tool.py"), "--base-url", args.orb_url, "search", cases[0]["question"]],
                               capture_output=True, text=True, timeout=600, check=False)
        if check.returncode or not check.stdout.startswith("=== [1]"):
            sys.exit(f"orb_tool.py search failed: {(check.stderr or check.stdout)[-300:]}")
        print(f"orb_tool.py search works: {check.stdout.count('=== [')} notes for the first question", flush=True)
    errors = 0
    for n, tc in enumerate(cases, 1):
        if tc["id"] in done:
            continue
        try:
            row = run_one(args, tc, vault, path.parent / "transcripts" / args.arm)
        except Exception as e:  # pylint: disable=broad-exception-caught
            errors += 1
            print(f"{args.arm} {n}/{len(cases)} error (retried on resume): {str(e)[:200]}", flush=True)
            continue
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"{args.arm} {n}/{len(cases)} f1={row['answer_f1']:.2f} turns={row['turns']} {row['seconds']}s "
              f"${row['cost_usd'] or 0:.3f}{' OUTSIDE' if row['outside_paths'] else ''}", flush=True)
    print(f"{args.arm}: finished, {errors} errors")


if __name__ == "__main__":
    main()
