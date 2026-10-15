#!/usr/bin/env python3
"""Pack MuSiQue passages into long documents, so long-note extraction can be scored against gold answers.

Each target length becomes its own dataset (``musique_long32k``: manifest + notes folder beside this file). Passages
of several questions are shuffled together, as a lecture or a transcript covers several topics, and packed in
order until a document reaches the target. Every question keeps its gold answer; its gold groups now point at the
documents holding its supporting passages, and ``gold_positions`` records where in its document each supporting
passage sits (0 = start, 1 = end), for scoring by position.

    python tests/benchmark/pack_long_notes.py --questions 25 --tokens 16000 32000 64000

Token counts are estimated at 4 characters a token; the manifest records each document's estimate.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHARS_PER_TOKEN = 4


def tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN


def pack(passages: list[tuple[str, str]], target: int) -> list[list[tuple[str, str]]]:
    """Consecutive passages into documents of about ``target`` tokens; a short last document joins the one before."""
    docs: list[list[tuple[str, str]]] = [[]]
    for name, text in passages:
        if docs[-1] and sum(tokens(t) for _, t in docs[-1]) + tokens(text) > target:
            docs.append([])
        docs[-1].append((name, text))
    if len(docs) > 1 and sum(tokens(t) for _, t in docs[-1]) < target // 2:
        docs[-2].extend(docs.pop())
    return docs


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", default="musique")
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--questions", type=int, default=25)
    ap.add_argument("--tokens", type=int, nargs="+", default=[16000, 32000, 64000])
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    manifest = json.loads((HERE / f"{args.source}_manifest.json").read_text())
    cases = manifest["test_cases"][args.offset : args.offset + args.questions]
    notes_dir = HERE / f"{args.source}_notes"
    names = list(dict.fromkeys(n for tc in cases for n in tc["notes"]))
    passages = [(n, (notes_dir / n).read_text(encoding="utf-8").strip()) for n in names]
    random.Random(args.seed).shuffle(passages)

    for target in args.tokens:
        name = f"{args.source}_long{target // 1000}k"
        out_dir = HERE / f"{name}_notes"
        out_dir.mkdir(exist_ok=True)
        where: dict[str, tuple[str, float]] = {}  # passage -> (document file, relative position of its middle)
        docs_meta = []
        for i, doc in enumerate(pack(passages, target), 1):
            fname = f"{name}_doc{i:03d}.md"
            # A passage's own "# title" line becomes a section heading inside the document.
            sections = [("## " + text[2:]) if text.startswith("# ") else text for _, text in doc]
            body = f"# Document {i}\n\n" + "\n\n".join(sections)
            (out_dir / fname).write_text(body, encoding="utf-8")
            offset = len(f"# Document {i}\n\n")
            for (pname, _), section in zip(doc, sections):
                where[pname] = (fname, round((offset + len(section) / 2) / len(body), 3))
                offset += len(section) + 2
            docs_meta.append({"file": fname, "passages": len(doc), "tokens_est": tokens(body)})
        test_cases = []
        for tc in cases:
            gold = [[where[n][0] for n in group if n in where] for group in tc.get("supporting_notes", [])]
            test_cases.append({
                "id": tc["id"], "question": tc["question"], "answer": tc["answer"],
                "notes": sorted({where[n][0] for n in tc["notes"]}),
                "supporting_notes": [g for g in gold if g],
                "gold_positions": [{"passage": n, "document": where[n][0], "position": where[n][1]}
                                   for group in tc.get("supporting_notes", []) for n in group if n in where],
            })
        out = {"dataset": name, "notes_dir": f"{name}_notes", "source": args.source, "seed": args.seed,
               "target_tokens": target, "chars_per_token": CHARS_PER_TOKEN, "documents": docs_meta,
               "test_cases": test_cases}
        (HERE / f"{name}_manifest.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
        sizes = [d["tokens_est"] for d in docs_meta]
        print(f"{name}: {len(sizes)} documents, ~{min(sizes)}-{max(sizes)} tokens each, {len(test_cases)} questions")


if __name__ == "__main__":
    main()
