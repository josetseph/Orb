#!/usr/bin/env python3
"""LoCoMo and LongMemEval as Orb benchmark datasets: one knowledge base per memory (a LoCoMo conversation, a
LongMemEval question's chat history), one note per chat session, dated with the session's own date.

    python tests/benchmark/memory_data.py locomo <datasets-raw>/locomo/locomo10.json
    python tests/benchmark/memory_data.py longmemeval <datasets-raw>/longmemeval/longmemeval_s_cleaned.json

Writes <name>_manifest.json and <name>_notes/<kb>/<file>.md beside this script. Note titles and file names are
"Session NNN - <date>" in time order: the datasets' session ids name the evidence sessions ("answer_..."), so none
appears anywhere an arm can see. Questions are a fixed seeded sample, the same for every arm:
- LoCoMo: 50 from each of categories 1-4 (multi-hop, temporal, open-domain, single-hop). Category 5 (adversarial)
  is left out, as in the Mem0 and Zep evaluations.
- LongMemEval S: 10 from each of the six question types (abstention questions included where drawn).

The 2026-12-04 run split LongMemEval's 60 memories into three manifests built in parallel, in this script's order:
longmemeval (1-20), longmemeval_c (21-40), longmemeval_b (41-60). Rerunning `longmemeval` here writes all 60 into one
manifest again. LongMemEval's notes (34 MB) are not committed: this script rebuilds them from the dataset.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = 0


def write(name: str, kbs: dict[str, list[tuple[datetime, str]]], cases: list[dict], meta: dict) -> None:
    notes_dir = HERE / f"{name}_notes"
    shutil.rmtree(notes_dir, ignore_errors=True)
    manifest_kbs = {}
    for kb, sessions in kbs.items():
        (notes_dir / kb).mkdir(parents=True)
        entries = []
        for i, (when, body) in enumerate(sorted(sessions, key=lambda s: s[0]), 1):
            title = f"Session {i:03d} - {when:%Y-%m-%d %H.%M}"
            (notes_dir / kb / f"{title}.md").write_text(body, encoding="utf-8")
            entries.append({"file": f"{kb}/{title}.md", "title": title, "created_at": when.isoformat()})
        manifest_kbs[kb] = entries
    manifest = {**meta, "notes_dir": f"tests/benchmark/{name}_notes", "num_examples": len(cases),
                "kbs": manifest_kbs, "test_cases": cases}
    (HERE / f"{name}_manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{name}: {len(kbs)} memories, {sum(map(len, kbs.values()))} sessions, {len(cases)} questions")


def locomo(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    kbs, pool = {}, []
    for conv in data:
        kb, c = conv["sample_id"], conv["conversation"]
        sessions = []
        for key, turns in c.items():
            if not key.startswith("session_") or key.endswith("_date_time") or not isinstance(turns, list):
                continue
            stamp = c[f"{key}_date_time"]
            when = datetime.strptime(stamp, "%I:%M %p on %d %B, %Y")
            lines = [f"Conversation between {c['speaker_a']} and {c['speaker_b']}, {stamp}.", ""]
            for t in turns:
                photo = f" [shares a photo: {t['blip_caption']}]" if t.get("blip_caption") else ""
                lines.append(f"{t['speaker']}: {t['text']}{photo}")
            sessions.append((when, "\n".join(lines)))
        kbs[kb] = sessions
        for n, qa in enumerate(conv["qa"]):
            if qa["category"] in (1, 2, 3, 4):
                pool.append({"id": f"{kb}-q{n:03d}", "kb": kb, "question": qa["question"], "answer": str(qa["answer"]),
                             "category": qa["category"], "question_date": None, "hop_count": None})
    rng = random.Random(SEED)
    cases = [c for cat in (1, 2, 3, 4) for c in rng.sample([p for p in pool if p["category"] == cat], 50)]
    write("locomo", kbs, cases, {
        "dataset": "LoCoMo (locomo10.json), 50 questions from each of categories 1-4",
        "preamble": "The record holds past conversations between two people, one session at a time, each dated.",
        "judge": "locomo"})


def longmemeval(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    rng = random.Random(SEED)
    picked = [q for qt in sorted({q["question_type"] for q in data})
              for q in rng.sample([q for q in data if q["question_type"] == qt], 10)]
    kbs, cases = {}, []
    for q in picked:
        kb = f"lme-{q['question_id'].lower()}"
        sessions = []
        for stamp, turns in zip(q["haystack_dates"], q["haystack_sessions"]):
            when = datetime.strptime(stamp, "%Y/%m/%d (%a) %H:%M")
            lines = [f"Chat between the user and an AI assistant, {stamp}.", ""]
            lines += [f"{'User' if t['role'] == 'user' else 'Assistant'}: {t['content']}" for t in turns]
            sessions.append((when, "\n\n".join(lines)))
        kbs[kb] = sessions
        asked = datetime.strptime(q["question_date"], "%Y/%m/%d (%a) %H:%M")
        cases.append({"id": q["question_id"], "kb": kb, "question": q["question"], "answer": str(q["answer"]),
                      "question_type": q["question_type"], "abstention": q["question_id"].endswith("_abs"),
                      "question_date": q["question_date"], "today": asked.date().isoformat(), "hop_count": None})
    write("longmemeval", kbs, cases, {
        "dataset": "LongMemEval S (longmemeval_s_cleaned.json), 10 questions of each type",
        "preamble": "The record holds your past chats with the user, one session at a time, each dated. "
                    "\"I\" and \"my\" in the question mean the user.",
        "judge": "longmemeval"})


def ingest(dataset: str, base: str, concurrency: int, pin: dict) -> None:
    """Every memory into its own knowledge base, its sessions in time order, `concurrency` notes in flight. Resumes:
    each note's id is written to the progress file (ORB_BENCH_PROGRESS) the moment it exists, a finished note is never
    sent again, and an unfinished or failed one is re-ingested in place (never created twice)."""
    import httpx

    data_dir = Path(os.environ["ORB_DATA_DIR"])
    progress_file = Path(os.environ["ORB_BENCH_PROGRESS"])
    manifest = json.loads((HERE / f"{dataset}_manifest.json").read_text(encoding="utf-8"))
    notes_dir = HERE / Path(manifest["notes_dir"]).name
    progress = json.loads(progress_file.read_text()) if progress_file.is_file() else {}
    state: dict[str, str] = progress.setdefault(dataset, {})
    client = httpx.Client(base_url=base, timeout=120, limits=httpx.Limits(max_keepalive_connections=0))

    def save() -> None:
        tmp = progress_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(progress, indent=1))
        os.replace(tmp, progress_file)

    def call(method: str, path: str, **kw) -> dict:
        r = client.request(method, path, **kw)
        r.raise_for_status()
        return r.json() if r.content else {}

    existing = {k["name"]: k["id"] for k in call("GET", "/api/v1/kb")["knowledge_bases"]}
    for n, (kb, entries) in enumerate(manifest["kbs"].items(), 1):
        if kb not in existing:
            existing[kb] = call("POST", "/api/v1/kb", json={"name": kb, "vault_path": str(data_dir / "vaults" / kb)})["id"]
        call("PATCH", f"/api/v1/kb/{existing[kb]}/llm", json=pin)
        q = {"kb": kb}
        todo = [e for e in entries if not state.get(e["file"], "").startswith("done:")]
        print(f"[{n}/{len(manifest['kbs'])}] {kb}: {len(entries) - len(todo)} of {len(entries)} sessions already in", flush=True)
        in_flight: list[tuple[dict, str]] = []

        def settle(limit: int) -> None:
            while len(in_flight) > limit:
                time.sleep(3)
                for item in list(in_flight):
                    e, note_id = item
                    s = call("GET", f"/api/v1/notes/{note_id}/status", params=q)
                    if s.get("processed") or s.get("failed"):
                        state[e["file"]] = ("done:" if s.get("processed") else "failed:") + note_id
                        in_flight.remove(item)
                        save()
                        if s.get("failed"):
                            print(f"   failed: {e['file']}", flush=True)

        for e in todo:
            prior = state.get(e["file"], "")
            if prior:  # created before: pending (interrupted) or failed — re-ingest the same note
                note_id = prior.split(":", 1)[1]
                if prior.startswith("pending:") and call("GET", f"/api/v1/notes/{note_id}/status", params=q).get("processed"):
                    state[e["file"]] = f"done:{note_id}"  # it finished before the interruption
                    save()
                    continue
            else:
                body = (notes_dir / e["file"]).read_text(encoding="utf-8")
                note_id = call("POST", "/api/v1/notes", params=q,
                               json={"content": body, "title": e["title"], "created_at": e["created_at"]})["id"]
                state[e["file"]] = f"pending:{note_id}"
                save()
            call("POST", f"/api/v1/notes/{note_id}/ingest", params=q)
            in_flight.append((e, note_id))
            settle(concurrency - 1)
        settle(0)
        while not call("GET", "/api/v1/benchmark/idle", params=q)["idle"]:
            time.sleep(5)
    values = list(state.values())
    print(f"ingested {sum(v.startswith('done:') for v in values)}, failed {sum(v.startswith('failed:') for v in values)}, "
          f"of {sum(map(len, manifest['kbs'].values()))} sessions", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["ingest"]:  # ingest <dataset> <base-url> <concurrency> <pin-json>  (from experiment.py)
        ingest(sys.argv[2], sys.argv[3], int(sys.argv[4]), json.loads(sys.argv[5]))
    elif len(sys.argv) == 3 and sys.argv[1] in ("locomo", "longmemeval"):
        {"locomo": locomo, "longmemeval": longmemeval}[sys.argv[1]](Path(sys.argv[2]))
    else:
        sys.exit(__doc__)
