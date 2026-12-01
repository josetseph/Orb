#!/usr/bin/env python3
"""Throwaway command-line stand-in for the Phase 2 MCP server (Docs/plan-orb-vs-agentic-search.md, arm 3).

Not the MCP design and not ported to main. Plain text out, so the agent reads it inline.

    python orb_tool.py --base-url http://127.0.0.1:8701 search "QUERY"
    python orb_tool.py --base-url http://127.0.0.1:8701 ask "QUESTION"
"""

from __future__ import annotations

import argparse
import json
import urllib.request


def call(url: str, body: dict | None = None, timeout: float = 1800) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def note(base: str, kb: str, note_id: str) -> dict:
    return call(f"{base}/api/v1/notes/{note_id}?kb={kb}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--kb", default="default")
    ap.add_argument("command", choices=["search", "ask"])
    ap.add_argument("text")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")
    if args.command == "search":
        ids = call(f"{base}/api/v1/benchmark/retrieve?kb={args.kb}", {"query": args.text})["context_notes"]
        if not ids:
            print("No notes found.")
        for i, note_id in enumerate(ids, 1):
            n = note(base, args.kb, note_id)
            print(f"=== [{i}] {n.get('title') or note_id}\n{n.get('content') or ''}\n")
    else:
        r = call(f"{base}/api/v1/chat?kb={args.kb}", {"query": args.text})
        print(r.get("answer", ""))
        cited = [s.get("title") or s.get("id") if isinstance(s, dict) else s for s in r.get("sources") or []]
        if cited:
            print("\nCited notes: " + "; ".join(str(c) for c in cited))


if __name__ == "__main__":
    main()
