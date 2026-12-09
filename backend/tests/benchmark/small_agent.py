#!/usr/bin/env python3
"""W1: the grep and grep + Orb arms with a small open model answering, through a minimal agent loop.

Claude Code cannot drive a local model, so this loop stands in for it: the same prompts as agent_arms.py, the same
note folder, tools that mirror Claude Code's Grep / Glob / Read (plus Orb's search and ask in grep + Orb), and the
same row format, so judge.py and paired_ci.py read the results unchanged. The model is served by llama-server
(OpenAI-compatible, `--jinja` for tool calls).

    python tests/benchmark/small_agent.py --dataset musique --snapshot idx-musique-482d75c1 --arm grep \
        --llm-url http://127.0.0.1:8090 --model-name gemma4-e4b --run w1-gemma4e4b --indexed-only

Rules as elsewhere in this harness: a reply that is not a valid tool call, or a tool call whose arguments do not
parse, is a counted failure (malformed) and is never repaired. The answer must come through the `answer` tool.
Tool output is never cut silently: a long result says how much was left out and how to ask for the rest.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))
from agent_arms import memory_prompt, prompt_for  # noqa: E402
from evaluate import score_answer  # noqa: E402

MAX_MATCHES, MAX_LINES = 50, 400
SYSTEM = ("You answer questions by searching a folder of Markdown notes with the tools provided. Search, read what "
          "you need, then give your final answer by calling the `answer` tool. Do not answer in plain text.")


def tool_defs(arm: str) -> list[dict]:
    def fn(name, desc, props, req):
        return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
            "type": "object", "properties": props, "required": req}}}
    tools = [
        fn("grep", "Search every note for a regular expression; returns matching lines as file:line: text.",
           {"pattern": {"type": "string"}, "ignore_case": {"type": "boolean"}}, ["pattern"]),
        fn("glob", "List note files whose names match a glob pattern such as *Paris*.md.",
           {"pattern": {"type": "string"}}, ["pattern"]),
        fn("read", f"Read a note, {MAX_LINES} lines at a time from `offset` (line number, default 1).",
           {"file": {"type": "string"}, "offset": {"type": "integer"}}, ["file"]),
        fn("answer", "Give your final answer.", {"answer": {"type": "string"}}, ["answer"]),
    ]
    if arm == "grep+orb":
        tools += [fn("orb_search", "Query Orb, a memory built over these same notes: prints the notes it finds, in full.",
                     {"query": {"type": "string"}}, ["query"]),
                  fn("orb_ask", "Ask Orb a question: prints Orb's own answer and the notes it cited.",
                     {"question": {"type": "string"}}, ["question"])]
    return tools


class Vault:
    def __init__(self, folder: Path, skip: set[str]):
        self.files = {p.name: p for p in sorted(folder.glob("*.md")) if p.name not in skip}

    def grep(self, pattern: str, ignore_case: bool = False) -> str:
        try:
            rx = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
        except re.error as e:
            return f"invalid regular expression: {e}"
        hits = [f"{name}:{n}: {line}" for name, p in self.files.items()
                for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if rx.search(line)]
        more = f"\n[{len(hits) - MAX_MATCHES} more matches not shown: narrow the pattern]" if len(hits) > MAX_MATCHES else ""
        return ("\n".join(hits[:MAX_MATCHES]) + more) if hits else "No matches."

    def glob(self, pattern: str) -> str:
        names = [n for n in self.files if Path(n).match(pattern)]
        return "\n".join(names) if names else "No files match."

    def read(self, file: str, offset: int = 1) -> str:
        p = self.files.get(Path(file).name)
        if p is None:
            return f"No such note: {file}"
        lines = p.read_text(encoding="utf-8").splitlines()
        start = max(1, int(offset or 1))
        part = lines[start - 1: start - 1 + MAX_LINES]
        end = start - 1 + len(part)
        more = f"\n[lines {end + 1}-{len(lines)} not shown: read again with offset={end + 1}]" if end < len(lines) else ""
        return "\n".join(f"{start + i}\t{line}" for i, line in enumerate(part)) + more


def chat(url: str, model: str, messages: list, tools: list) -> dict:
    body = json.dumps({"model": model, "messages": messages, "tools": tools, "tool_choice": "required",
                       "temperature": 0.0}).encode()
    req = urllib.request.Request(f"{url}/v1/chat/completions", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:  # noqa: S310 — loopback
        return json.load(r)["choices"][0]["message"]


def run_one(args, tc: dict, vault: Vault, tool_cmd: list) -> dict:
    prompt = (memory_prompt(args.arm, tc, args.preamble, "orb", Path("."), set()) if tc.get("kb")
              else prompt_for(args.arm, tc["question"], "orb"))
    # agent_arms.py's prompts name the shell command; here the same two capabilities are tools of the same names.
    prompt = prompt.replace('`python3 orb search "QUERY"`', "`orb_search`").replace('`python3 orb ask "QUESTION"`', "`orb_ask`")
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]
    tools = tool_defs(args.arm)
    start, counts, answer, malformed, turns = time.perf_counter(), {"orb_search": 0, "orb_ask": 0, "tool_calls": 0}, None, False, 0
    for turns in range(1, args.max_turns + 1):
        msg = chat(args.llm_url, args.model_name, messages, tools)
        calls = msg.get("tool_calls") or []
        if not calls:
            malformed = True  # plain text instead of a tool call: a counted failure, not read for an answer
            break
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for call in calls:
            name = call["function"]["name"]
            try:
                a = json.loads(call["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                malformed = True
                break
            counts["tool_calls"] += 1
            if name == "answer" and isinstance(a.get("answer"), str):
                answer = a["answer"]
                break
            if name in ("orb_search", "orb_ask") and args.arm == "grep+orb":
                counts[name] += 1
                sub = "search" if name == "orb_search" else "ask"
                text = a.get("query") or a.get("question") or ""
                out = subprocess.run([*tool_cmd, sub, text], capture_output=True, text=True, timeout=3600, check=False)
                result = out.stdout if out.returncode == 0 else f"orb error: {out.stderr[-500:]}"
            elif name == "grep":
                result = vault.grep(str(a.get("pattern", "")), bool(a.get("ignore_case")))
            elif name == "glob":
                result = vault.glob(str(a.get("pattern", "")))
            elif name == "read":
                result = vault.read(str(a.get("file", "")), a.get("offset") or 1)
            else:
                result = f"unknown tool {name}"
            messages.append({"role": "tool", "tool_call_id": call.get("id", name), "content": result})
        if answer is not None or malformed:
            break
    turn_limit = answer is None and not malformed
    return {"id": tc["id"], "question": tc["question"], "expected": tc["answer"], "hop_count": tc.get("hop_count"),
            "answer": answer or "", "malformed": malformed, "turn_limit": turn_limit,
            **{k: v for k, v in score_answer(tc["answer"], answer or "").items() if k in ("answer_f1", "exact_match")},
            "turns": turns, "seconds": round(time.perf_counter() - start, 1), "cost_usd": None,
            "tool_calls": counts["tool_calls"], "orb_search": counts["orb_search"], "orb_ask": counts["orb_ask"],
            "model": args.model_name}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--arm", choices=["grep", "grep+orb"], required=True)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--questions", type=int, default=50)
    ap.add_argument("--max-turns", type=int, default=30)
    ap.add_argument("--llm-url", required=True)
    ap.add_argument("--model-name", required=True)
    ap.add_argument("--orb-url", default="http://127.0.0.1:8000")
    ap.add_argument("--indexed-only", action="store_true")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--run", required=True)
    args = ap.parse_args()
    manifest = json.loads((HERE / f"{args.dataset}_manifest.json").read_text(encoding="utf-8"))
    cases = manifest["test_cases"][args.offset: args.offset + args.questions]
    args.preamble = manifest.get("preamble", "")
    snap = REPO / "snapshots" / args.snapshot
    skip_by_kb: dict[str, set[str]] = {}
    if args.indexed_only:
        with sqlite3.connect(f"file:{snap / 'orb.db'}?mode=ro", uri=True) as db:
            for kb, rel in db.execute("SELECT k.name, n.rel_path FROM notes n JOIN knowledge_bases k ON k.id = n.kb_id "
                                      "WHERE n.failed = 1"):
                skip_by_kb.setdefault(kb, set()).add(Path(rel).name)
    path = REPO / "Results" / "agentic-search" / args.dataset / args.run / f"{args.arm}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    done = {json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines()} if path.is_file() else set()
    lock = threading.Lock()

    def one(n: int, tc: dict) -> None:
        kb = tc.get("kb") or "default"
        skip = skip_by_kb.get(kb, set()) | (skip_by_kb.get("Default", set()) if kb == "default" else set())
        vault = Vault(snap / "vaults" / kb, skip)
        tool_cmd = [sys.executable, str(HERE / "orb_tool.py"), "--base-url", args.orb_url, *(["--kb", tc["kb"]] if tc.get("kb") else [])]
        try:
            row = run_one(args, tc, vault, tool_cmd)
        except Exception as e:  # pylint: disable=broad-exception-caught
            print(f"{args.arm} {n}/{len(cases)} error (retried on resume): {str(e)[:200]}", flush=True)
            return
        row.update({k: tc[k] for k in ("kb", "category", "question_type", "abstention") if k in tc})
        with lock, open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"{args.arm} {n}/{len(cases)} f1={row['answer_f1']:.2f} turns={row['turns']} {row['seconds']}s"
              f"{' MALFORMED' if row['malformed'] else ''}{' TURN-LIMIT' if row['turn_limit'] else ''}", flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for n, tc in enumerate(cases, 1):
            if tc["id"] not in done:
                pool.submit(one, n, tc)
    print(f"{args.arm}: finished")


if __name__ == "__main__":
    main()
