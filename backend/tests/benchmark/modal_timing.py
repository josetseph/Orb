"""Larry's timing questions on one Modal L4: retrieval alone (Orb against ripgrep), and the index build split by stage.

    modal volume create orb-timing                               # once
    modal secret create claude-oauth CLAUDE_CODE_OAUTH_TOKEN=...  # once, by the user (`claude setup-token`)
    modal deploy tests/benchmark/modal_timing.py                 # from backend/
    python tests/benchmark/modal_timing.py retrieval             # about 30 min
    python tests/benchmark/modal_timing.py index                 # one fresh HotpotQA build, a few hours

Retrieval: Orb's search-and-expand alone on each question (experiment.py --evaluator retrieval, the paper's
retrieval settings, no call cache), with its process tree's memory sampled every second; then the grep agent's own
searches replayed with ripgrep over the same notes on the same machine (rg_replay.py). Index: HotpotQA's 492 notes
built from empty, no call cache, Haiku 5.5 extracting as in the paper's index, each note's seconds per stage in the
server log ([Timing] stages, stage_clock.py), memory sampled. The answering and extraction models run through
`claude -p` on the user's subscription; the GPU embeds and reranks. Everything lands on the orb-timing volume under
Results/timing/; a rerun of a finished part is skipped.
"""

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import modal

HERE = Path(__file__).parent if modal.is_local() else Path("/root/orb/backend/tests/benchmark")
sys.path.insert(0, str(HERE))
import kaggle_v1 as kv  # noqa: E402  pylint: disable=wrong-import-position
from modal_memory import image  # noqa: E402  pylint: disable=wrong-import-position

TRANSCRIPTS = Path("/root/transcripts")  # the grep arm's transcripts (Results/ is not in the image)
VOL = Path("/vol")
OUT = Path("Results/timing")
MODELS = ["--provider", "anthropic", "--chat-model", "claude-opus-5-5", "--ingestion-model", "claude-haiku-5-5"]
RETRIEVAL = {  # dataset: (snapshot, offset, questions, the grep arm's transcripts on the same questions)
    "hotpotqa": ("idx-hotpotqa-f6803d70", 20, 50, ["hotpotqa/transcripts/grep", "hotpotqa/r2/transcripts/grep",
                                                   "hotpotqa/r3/transcripts/grep"]),
    "musique": ("idx-musique-482d75c1", 0, 50, [f"musique/eq{i}/transcripts/grep" for i in (1, 2, 3)]),
}
if modal.is_local():  # the shared image leaves the *_notes folders out; the fresh build needs HotpotQA's
    image = image.add_local_dir(str(HERE / "hotpotqa_notes"), "/root/hotpotqa_notes")  # not inside the backend mount
    for _t in (t for _, _, _, ts in RETRIEVAL.values() for t in ts):
        image = image.add_local_dir(str(HERE.parents[2] / "Results/agentic-search" / _t), str(TRANSCRIPTS / _t))
volume = modal.Volume.from_name("orb-timing")
app = modal.App("orb-timing", image=image)  # after the folders are added


def prepare() -> dict:
    if not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        sys.exit("the Modal secret claude-oauth has no CLAUDE_CODE_OAUTH_TOKEN")
    (VOL / "Results").mkdir(exist_ok=True)
    (kv.ROOT / "snapshots").mkdir(parents=True, exist_ok=True)
    if not (kv.ROOT / "Results").exists():
        (kv.ROOT / "Results").symlink_to(VOL / "Results")
    (kv.ROOT / OUT).mkdir(parents=True, exist_ok=True)
    kv.VENV = Path(sys.prefix)
    if not shutil.which("rg"):
        subprocess.run("apt-get update -qq && apt-get install -y -qq ripgrep >/dev/null", shell=True, check=True)
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY")}
    env.update(ORB_PATHS_FILE=str(kv.ROOT / "paths.json"), PYTHONUNBUFFERED="1")
    return env


def sampled(label: str, cmd: list, env: dict, csv: Path) -> int:
    """Run an experiment with its whole process tree's resident memory sampled once a second (memsample.py)."""
    kv.log(f"{label}: {' '.join(cmd)}")
    proc = subprocess.Popen(cmd, cwd=kv.ROOT / "backend", env=env, start_new_session=True)
    sampler = subprocess.Popen([sys.executable, str(HERE / "memsample.py"), str(proc.pid), str(csv)],
                               stdout=open(csv.with_suffix(".peak.txt"), "w"))  # noqa: SIM115
    code = proc.wait()
    sampler.wait(timeout=60)
    kv.log(f"{label}: exit {code}")
    return code


def commit_every(stop: threading.Event) -> None:
    while not stop.wait(300):
        volume.commit()


@app.function(gpu="L4", cpu=4.0, memory=16384, volumes={"/vol": volume}, timeout=8 * 3600,
              secrets=[modal.Secret.from_name("claude-oauth")])
def run(part: str) -> str:
    env = prepare()
    stop = threading.Event()
    threading.Thread(target=commit_every, args=(stop,), daemon=True).start()
    done = []
    try:
        if part == "retrieval":
            for ds, (snap, offset, n, transcripts) in RETRIEVAL.items():
                out = kv.ROOT / OUT / f"retrieval-{ds}"
                if not (out / "retrieval.json").is_file():
                    kv.fetch_snapshot(snap)
                    sampled(f"orb retrieval {ds}", [sys.executable, "tests/benchmark/experiment.py",
                            f"timing/retrieval-{ds}", "--dataset", ds, "--restore", snap, "--offset", str(offset),
                            "--questions", str(n), "--evaluator", "retrieval", "--download", "--no-cache", *MODELS,
                            *(f"--set={k}={v}" for k, v in kv.SETTINGS.items())], env, kv.ROOT / OUT / f"memory-retrieval-{ds}.csv")
                rg = kv.ROOT / OUT / f"rg-{ds}.json"
                if not rg.is_file():
                    kv.fetch_snapshot(snap)
                    subprocess.run([sys.executable, str(HERE / "rg_replay.py"), "--vault",
                                    str(kv.ROOT / "snapshots" / snap / "vaults" / "default"), "--out", str(rg),
                                    "--transcripts", *(str(TRANSCRIPTS / t / "*.jsonl")
                                                       for t in transcripts)], check=True)
                done.append(ds)
        elif part == "index":
            notes = HERE / "hotpotqa_notes"
            if not notes.exists():
                shutil.copytree("/root/hotpotqa_notes", notes)
            sampled("hotpotqa index", [sys.executable, "tests/benchmark/experiment.py", "timing/index-hotpotqa",
                    "--dataset", "hotpotqa", "--fresh", "--ingest", "--no-eval", "--questions", "50", "--download",
                    "--no-cache", *MODELS, *(f"--set={k}={v}" for k, v in kv.SETTINGS.items())],
                    env, kv.ROOT / OUT / "memory-index-hotpotqa.csv")
            done.append("index")
    finally:
        stop.set()
        volume.commit()
    return f"{part}: {', '.join(done) or 'nothing finished'}"


if __name__ == "__main__":
    if sys.argv[1:2] not in (["retrieval"], ["index"]):
        sys.exit(__doc__)
    print(modal.Function.from_name("orb-timing", "run").spawn(sys.argv[1]).object_id)
