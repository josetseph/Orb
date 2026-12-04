"""LoCoMo and LongMemEval on Modal (memory_data.py): build the memories, run the arms, judge them.

    modal deploy tests/benchmark/modal_memory.py                                     # from backend/
    python tests/benchmark/modal_memory.py ingest locomo|longmemeval <hours> [slots]
    python tests/benchmark/modal_memory.py arms locomo|longmemeval full,grep,grep+orb,orb <questions> <workers>
    python tests/benchmark/modal_memory.py judge locomo|longmemeval full,grep,grep+orb,orb

The code is this working tree, mounted at start (no rebuild per change). Everything lands under /mem on the
orb-bench volume: idx-<dataset>.tar (the memories), <dataset>-partial.tar (an unfinished build: the next ingest
resumes from it), Results/ (arm rows, transcripts, verdicts) and the logs. Haiku 5.5 extracts and Opus 5.5 answers,
both through `claude -p` on the user's subscription (secret claude-oauth); the GPU only embeds and reranks.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

import modal

LLAMA_CPP_PYTHON = "0.3.35"
ROOT = Path("/root/orb")
MEM = Path("/vol/mem")
BACKEND = Path(__file__).resolve().parents[2] if modal.is_local() else ROOT / "backend"  # the container has it at /root
SETTINGS = {  # set B's arm settings (modal_ics.ARM_SETTINGS), Haiku extracting 8 notes at once
    "MAX_LOOP_ITERATIONS": "5", "EMBEDDING_SERVER": "True", "EMBED_MODEL_ID": "embeddinggemma-2-q8",
    "RERANK_MODEL_ID": "qwen3-rerank-4b-q4", "EXTRACTION_SLOTS": "8", "VECTOR_PRE_RERANK_THRESHOLD": "0.69",
    "ANTHROPIC_VIA_CLAUDE_CODE": "True", "EMBEDDING_DIMENSIONS": "768",
}
MODELS = ["--provider", "anthropic", "--ingestion-model", "claude-haiku-5-5", "--chat-model", "claude-opus-5-5"]
REQUIREMENTS = [line.strip() for line in (BACKEND / "requirements.txt").read_text().splitlines()
                if line.strip() and not line.startswith("#") and not line.startswith("llama-cpp-python")
                ] if modal.is_local() else []
STUB_LINK = "-DCMAKE_SHARED_LINKER_FLAGS=-L/usr/local/cuda/lib64/stubs"
SKIP_DIRS = {".venv", "__pycache__", ".pytest_cache", "results", "pod", "sweeps"}


def _ignore(path: Path) -> bool:
    return any(p in SKIP_DIRS or (p.endswith("_notes") and p not in ("locomo_notes", "longmemeval_notes"))
               for p in Path(path).parts)


image = (  # modal_ics.py's image, plus this working tree
    modal.Image.from_registry("nvidia/cuda:12.6.3-devel-ubuntu24.04", add_python="3.13")
    .apt_install("git", "cmake", "build-essential", "curl")
    .env({"CC": "/usr/bin/gcc", "CXX": "/usr/bin/g++", "CUDACXX": "/usr/local/cuda/bin/nvcc"})
    .pip_install(*REQUIREMENTS, "httpx", "tqdm")
    .run_commands(
        "ln -sf /usr/local/cuda/lib64/stubs/libcuda.so /usr/local/cuda/lib64/stubs/libcuda.so.1",
        f'CMAKE_ARGS="-DGGML_CUDA=on -DCMAKE_CUDA_ARCHITECTURES=89 {STUB_LINK}" CMAKE_BUILD_PARALLEL_LEVEL=8 '
        f'pip install --no-cache-dir "llama-cpp-python=={LLAMA_CPP_PYTHON}"',
    )
    .run_commands("curl -fsSL https://claude.ai/install.sh | bash && ln -sf /root/.local/bin/claude /usr/local/bin/claude")
)
if modal.is_local():
    image = image.add_local_dir(str(BACKEND), str(ROOT / "backend"), ignore=_ignore)
volume = modal.Volume.from_name("orb-bench")
app = modal.App("orb-memory", image=image)
GPU = dict(gpu="L4", cpu=8.0, memory=32768, volumes={"/vol": volume}, timeout=8 * 3600,
           secrets=[modal.Secret.from_name("claude-oauth")])


def log(dataset: str, msg: str) -> None:
    line = f"[modal-memory {time.strftime('%F %T')}] {msg}"
    print(line, flush=True)
    with open(MEM / f"{dataset}.log", "a") as out:
        out.write(line + "\n")


def archive(dest: Path, base: Path, names: list[str]) -> None:
    """Write a tar and read it back (modal_ics.archive: GNU tar once wrote an end block mid-file). Gzipped, level 1:
    Qdrant pre-sizes every segment's files (about 1.5 GB per knowledge base, nearly all zeros), so a plain tar of
    LoCoMo's 10 memories was 30 GB. Readers need no change: tarfile.open detects the compression."""
    tmp = dest.with_suffix(".tar.tmp")
    with tarfile.open(tmp, "w:gz", compresslevel=1) as tf:
        for name in names:
            tf.add(base / name, arcname=name)
    expected = sum(1 for name in names for _ in (base / name).rglob("*")) + len(names)
    with tarfile.open(tmp) as tf:
        found = len(tf.getmembers())
    if found != expected:
        sys.exit(f"{tmp.name}: {found} entries readable, {expected} written")
    os.replace(tmp, dest)


def setup(dataset: str) -> dict:
    MEM.mkdir(parents=True, exist_ok=True)
    (MEM / "Results").mkdir(exist_ok=True)
    results = ROOT / "Results"
    if not results.exists():
        results.symlink_to(MEM / "Results")
    if not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        sys.exit("the Modal secret claude-oauth has no CLAUDE_CODE_OAUTH_TOKEN")
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY")}
    env.update(ORB_PATHS_FILE=str(ROOT / "paths.json"), PYTHONUNBUFFERED="1")
    # The embedder and reranker from the volume (the November runs fetched them): Hugging Face twice served
    # the reranker cut off at the same 6,048,858 bytes, which stops a run before its first question.
    gguf = ROOT / "models/gguf"  # run.py points ORB_MODELS_DIR at <repo>/models
    gguf.mkdir(parents=True, exist_ok=True)
    for name in ("Qwen3-Reranker-4B.Q4_K_M.gguf", "embeddinggemma-2-Q8_0.gguf"):
        src = Path("/vol/models/gguf") / name
        if src.is_file() and not (gguf / name).is_file():
            shutil.copyfile(src, gguf / name)
    import hashlib
    bench = ROOT / "backend/tests/benchmark"
    marks = {f: hashlib.md5((bench / f).read_bytes()).hexdigest()[:8] for f in ("agent_arms.py", "experiment.py", "memory_data.py", "judge.py")}
    log(dataset, f"code (working tree, mounted): {marks}")
    return env


def committer(stop: threading.Event, every: int = 300) -> None:
    while not stop.wait(every):
        volume.commit()


@app.function(**GPU)
def ingest(dataset: str, hours: float, slots: int = 8) -> str:
    """Build every memory of the dataset (one KB each), `slots` sessions extracting at once (how many requests the
    server keeps open to Haiku; it does not change what is extracted); resumes from /mem/<dataset>-partial.tar."""
    env = setup(dataset)
    name, snap_name, saved = f"memory/{dataset}/ingest", f"idx-{dataset}", MEM / f"{dataset}-partial.tar"
    deadline = time.time() + hours * 3600
    if saved.is_file():
        with tarfile.open(saved) as tf:
            tf.extractall(ROOT, filter="tar")
        shutil.rmtree(ROOT / "data/bin", ignore_errors=True)
        marker = ROOT / "data/.experiment"
        if not (marker.is_file() and marker.read_text().strip() == name):
            sys.exit(f"{saved} is not a partial of {name}: stopping before --fresh wipes anything")
    log(dataset, f"ingest: {'resume from ' + saved.name if saved.is_file() else 'fresh start'}; deadline in {hours} h; {slots} slots")
    stop = threading.Event()
    threading.Thread(target=committer, args=(stop,), daemon=True).start()
    cmd = ["python", "tests/benchmark/experiment.py", name, "--dataset", dataset, "--fresh", "--ingest", "--no-eval",
           "--download", "--snapshot", snap_name, *MODELS,
           *(f"--set={k}={v}" for k, v in {**SETTINGS, "EXTRACTION_SLOTS": str(slots)}.items())]
    with open(MEM / f"ingest-{dataset}.log", "a") as out:
        proc = subprocess.Popen(cmd, cwd=ROOT / "backend", env=env, stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True)
        try:
            proc.wait(timeout=max(60, deadline - time.time()))
        except subprocess.TimeoutExpired:
            log(dataset, "deadline: SIGINT")
            os.killpg(proc.pid, signal.SIGINT)
            try:
                proc.wait(timeout=600)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
    stop.set()
    if (ROOT / "data/prepare_progress.json").is_file():
        shutil.copyfile(ROOT / "data/prepare_progress.json", MEM / f"prepare_progress-{dataset}.json")
    snap = ROOT / "snapshots" / snap_name
    if proc.returncode == 0 and snap.is_dir():
        archive(MEM / f"{snap_name}.tar", ROOT / "snapshots", [snap.name])
        result = f"finished: /mem/{snap_name}.tar"
    else:
        archive(saved, ROOT, [p for p in ("data", "llm-cache") if (ROOT / p).exists()])
        result = f"not finished (exit {proc.returncode}): saved /mem/{saved.name}"
    log(dataset, result)
    volume.commit()
    return result


@app.function(**GPU)
def arms(dataset: str, arm_names: list[str], questions: int, workers: int) -> str:
    """The arms over the dataset's memories, each answering with Opus 5.5. Rows land in /mem/Results/agentic-search/
    <dataset>/<arm>.jsonl; each runner skips the questions it already finished, so a rerun resumes."""
    env = setup(dataset)
    snap = f"idx-{dataset}"
    if not (ROOT / "snapshots" / snap / "orb.db").is_file():
        with tarfile.open(MEM / f"{snap}.tar") as tf:
            tf.extractall(ROOT / "snapshots", filter="tar")
    q = ["--questions", str(questions)]
    server = ["--dataset", dataset, "--restore", snap, "--download", *MODELS, "--no-cache", "--indexed-only",
              "--evaluator", "agent", "--workers", str(workers), "--set=BENCHMARK_MODE=False",
              *(f"--set={k}={v}" for k, v in SETTINGS.items()), *q]
    commands = {
        arm: ["tests/benchmark/agent_arms.py", "--dataset", dataset, "--snapshot", snap, "--arm", arm, "--indexed-only",
              "--workers", str(workers), *q] for arm in ("full", "grep", "closed")}
    commands |= {arm: ["tests/benchmark/experiment.py", f"memory/{dataset}/{arm}-server", "--agent-arm", arm, *server]
                 for arm in ("grep+orb", "orb")}
    stop = threading.Event()
    threading.Thread(target=committer, args=(stop,), daemon=True).start()
    try:
        with open(MEM / f"arms-{dataset}.log", "a") as out:
            for arm in arm_names:
                log(dataset, f"start {arm}")
                rc = subprocess.run(["python", *commands[arm]], cwd=ROOT / "backend", env=env, stdout=out,
                                    stderr=subprocess.STDOUT, check=False).returncode
                log(dataset, f"end {arm} (exit {rc})")
    finally:
        stop.set()
        volume.commit()
    return (MEM / f"{dataset}.log").read_text()[-2000:]


@app.function(cpu=4.0, memory=8192, volumes={"/vol": volume}, timeout=8 * 3600,
              secrets=[modal.Secret.from_name("claude-oauth")])
def judge(dataset: str, arm_names: list[str]) -> str:
    """Opus judges each arm's answers (judge.py); no GPU."""
    env = setup(dataset)
    stop = threading.Event()
    threading.Thread(target=committer, args=(stop,), daemon=True).start()
    try:
        out = subprocess.run(["python", "tests/benchmark/judge.py", dataset, *arm_names, "--workers", "6"],
                             cwd=ROOT / "backend", env=env, capture_output=True, text=True, check=False)
        with open(MEM / f"judge-{dataset}.log", "a") as f:
            f.write(out.stdout + out.stderr)
    finally:
        stop.set()
        volume.commit()
    return (out.stdout + out.stderr)[-3000:]


if __name__ == "__main__":
    cmd, ds = sys.argv[1:3] if len(sys.argv) > 2 else (None, None)
    if cmd == "ingest":
        call = modal.Function.from_name("orb-memory", "ingest").spawn(ds, float(sys.argv[3]), *map(int, sys.argv[4:5]))
    elif cmd == "arms":
        call = modal.Function.from_name("orb-memory", "arms").spawn(ds, sys.argv[3].split(","), int(sys.argv[4]), int(sys.argv[5]))
    elif cmd == "judge":
        call = modal.Function.from_name("orb-memory", "judge").spawn(ds, sys.argv[3].split(","))
    else:
        sys.exit(__doc__)
    print(f"spawned {call.object_id}")
