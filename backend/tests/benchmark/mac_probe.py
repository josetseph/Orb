#!/usr/bin/env python3
"""Memory and speed of long-document extraction on this machine (the Mac part of the settings test).

For each configuration: ingest the same few long documents through the real app (experiment.py, isolated data
directory), sampling the physical memory footprint of llama-server and the backend every 2 s. Reports minutes
per document, peak memory, and notes ingested, failed or fallen back. Answers are scored in the cloud, not here.

    python tests/benchmark/mac_probe.py                       # 5 packed test documents, every configuration
    python tests/benchmark/mac_probe.py --own ~/notes/a.md ~/notes/b.md --configs main32 whole
Own documents are copied into tests/benchmark/mac_probe_notes/ (git-ignored) and never leave the machine.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent.parent
REPO = BACKEND.parent
WHOLE = {"EXTRACTION_WHOLE_DOCUMENT": "true", "EXTRACTION_CTX": "98304", "EXTRACTION_SLOTS": "1"}
CONFIGS = {
    "main32": {"LLAMA_N_CTX": "32768"},
    "main16": {"LLAMA_N_CTX": "16384"},
    "main32-noflash": {"LLAMA_N_CTX": "32768", "LLAMA_FLASH_ATTN": "false"},
    "main32-threads4": {"LLAMA_N_CTX": "32768", "LLAMA_N_THREADS": "4"},
    "whole": dict(WHOLE),
    "whole-swafull": dict(WHOLE, EXTRACTION_SWA_FULL="true"),
}
DEFAULT_DOCS = ["musique_long16k_notes/musique_long16k_doc001.md", "musique_long32k_notes/musique_long32k_doc001.md",
                "musique_long32k_notes/musique_long32k_doc002.md", "musique_long64k_notes/musique_long64k_doc001.md",
                "musique_long64k_notes/musique_long64k_doc002.md"]
_FOOTPRINT_RE = re.compile(r"phys_footprint:\s*([\d.]+)\s*([KMG])B")


def footprint_mb(pid: int) -> float:
    """Physical footprint (includes Metal buffers on Apple silicon) of one process, in MB; 0 if gone."""
    out = subprocess.run(["footprint", str(pid)], capture_output=True, text=True, check=False).stdout
    m = _FOOTPRINT_RE.search(out)
    if not m:
        return 0.0
    return float(m.group(1)) * {"K": 1 / 1024, "M": 1, "G": 1024}[m.group(2)]


def pids(pattern: str) -> list[int]:
    out = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True, check=False).stdout
    return [int(p) for p in out.split()]


def sample(stop: threading.Event, peak: dict) -> None:
    while not stop.wait(2):
        server = sum(footprint_mb(p) for p in pids("llama-server"))
        backend = sum(footprint_mb(p) for p in pids(f"{BACKEND}/run.py"))
        peak["llama_server_mb"] = max(peak.get("llama_server_mb", 0), server)
        peak["total_mb"] = max(peak.get("total_mb", 0), server + backend)


def build_dataset(docs: list[Path]) -> None:
    notes = HERE / "mac_probe_notes"
    shutil.rmtree(notes, ignore_errors=True)
    notes.mkdir()
    names = []
    for i, src in enumerate(docs, 1):
        name = f"probe{i:02d}_{src.stem[:40]}.md"
        shutil.copyfile(src, notes / name)
        names.append(name)
    manifest = {"dataset": "mac_probe", "notes_dir": "mac_probe_notes",
                "test_cases": [{"id": "probe", "question": "", "answer": "", "notes": names}]}
    (HERE / "mac_probe_manifest.json").write_text(json.dumps(manifest, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--own", nargs="*", default=[], help="the owner's own long notes (stay on this machine)")
    ap.add_argument("--configs", nargs="*", default=list(CONFIGS), choices=list(CONFIGS))
    args = ap.parse_args()
    build_dataset([HERE / d for d in DEFAULT_DOCS] + [Path(p).expanduser() for p in args.own])

    report = {}
    for name in args.configs:
        sets = [a for k, v in CONFIGS[name].items() for a in ("--set", f"{k}={v}")]
        run = f"mac-probe/{name}"
        stop, peak = threading.Event(), {}
        sampler = threading.Thread(target=sample, args=(stop, peak), daemon=True)
        sampler.start()
        t0 = time.monotonic()
        rc = subprocess.run([sys.executable, "tests/benchmark/experiment.py", run, "--dataset", "mac_probe", "--fresh",
                             "--ingest", "--no-eval", "--download", "--chat-model", "gemma4-e4b-q4",
                             "--ingestion-model", "gemma4-12b-q4", *sets], cwd=BACKEND, check=False).returncode
        stop.set()
        sampler.join()
        log = (REPO / "Results" / run / "server.log").read_text(errors="replace") if (REPO / "Results" / run / "server.log").is_file() else ""
        seconds = [float(s) for s in re.findall(r"\[Ingestion\] SUCCESS note_id=\S+ in ([\d.]+)s", log)]
        report[name] = {
            "exit": rc, "wall_minutes": round((time.monotonic() - t0) / 60, 1),
            "ingested": len(seconds), "failed": log.count("[Ingestion] FAILURE"),
            "minutes_per_document": [round(s / 60, 1) for s in seconds],
            "fallbacks": log.count("falling back to chunking"), "truncations": log.count("truncated"),
            "peak_llama_server_mb": round(peak.get("llama_server_mb", 0)), "peak_total_mb": round(peak.get("total_mb", 0)),
        }
        print(name, json.dumps(report[name]), flush=True)
        (REPO / "Results" / "mac-probe").mkdir(parents=True, exist_ok=True)
        (REPO / "Results" / "mac-probe" / "report.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
