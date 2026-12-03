"""Set B's index build (kaggle_arm2.py MODE="ingest") on a Modal GPU, resuming from a saved partial.

    modal volume put orb-bench <bundle>/backend.tar /ics/backend.tar        # the code the partial was built with
    modal volume put orb-bench <bundle>/ics_manifest.json /ics/ics_manifest.json
    modal volume put orb-bench <bundle>/ics_notes.tar /ics/ics_notes.tar
    modal volume put orb-bench <partial>/ics-partial.tar /ics/ics-partial.tar
    modal deploy tests/benchmark/modal_ics.py && python tests/benchmark/modal_ics.py [hours]   # from backend/
    modal volume get orb-bench /ics/idx-ics-gemma.tar .                      # when finished

Each session starts from /ics/ics-partial-modal.tar if an earlier Modal session left one, else /ics/ics-partial.tar.
Unfinished at the deadline: data/ and llm-cache/ are saved as /ics/ics-partial-modal.tar for the next session.
"""

from __future__ import annotations

import glob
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
NAME = "agentic-search/setb/ingest"  # the partial's data/.experiment: any other name and --fresh wipes it
ROOT = Path("/root/orb")
ICS = Path("/vol/ics")
HERE = Path(__file__).resolve().parent
OVERLAY = ["tests/benchmark/agent_arms.py", "tests/benchmark/experiment.py", "tests/benchmark/evaluate.py",
           "app/services/retrieval.py"]  # paths under backend/
OVERRIDES = {  # kaggle_arm2.py's set B Gemma overrides, unchanged
    "MAX_LOOP_ITERATIONS": "5", "EMBEDDING_SERVER": "True", "EMBED_MODEL_ID": "embeddinggemma-2-q8",
    "RERANK_MODEL_ID": "qwen3-rerank-4b-q4", "EXTRACTION_SLOTS": "4", "VECTOR_PRE_RERANK_THRESHOLD": "0.69",
    "EMBEDDING_DIMENSIONS": "768",
}
REQUIREMENTS = [line.strip() for line in (Path(__file__).resolve().parents[2] / "requirements.txt").read_text().splitlines()
                if line.strip() and not line.startswith("#") and not line.startswith("llama-cpp-python")
                ] if modal.is_local() else []
STUB_LINK = "-DCMAKE_SHARED_LINKER_FLAGS=-L/usr/local/cuda/lib64/stubs"

image = (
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
    # Newer than the backend.tar the index was built with (only these files differ): the set B arm runners and
    # retrieval scoring an entity one context at a time (its joined contexts overflowed the reranker).
)
for _rel in OVERLAY if modal.is_local() else []:  # in the container this file sits at /root, the files already in
    image = image.add_local_file(str(HERE.parents[1] / _rel), f"/opt/overlay/{_rel}")
volume = modal.Volume.from_name("orb-bench")
app = modal.App("orb-ics", image=image)


def log(msg: str) -> None:
    line = f"[modal-ics {time.strftime('%F %T')}] {msg}"
    print(line, flush=True)
    with open(ICS / "ingest.log", "a") as out:
        out.write(line + "\n")


def archive(dest: Path, base: Path, names: list[str]) -> None:
    """Write a tar and read it back: every file must be there. GNU tar here once wrote an end-of-archive block
    mid-file (2026-12-03), so readers saw only the Qdrant files and a restore would have lost orb.db unnoticed."""
    tmp = dest.with_suffix(".tar.tmp")
    with tarfile.open(tmp, "w") as tf:
        for name in names:
            tf.add(base / name, arcname=name)
    expected = sum(1 for name in names for _ in (base / name).rglob("*")) + len(names)
    with tarfile.open(tmp) as tf:
        found = len(tf.getmembers())
    if found != expected:
        sys.exit(f"{tmp.name}: {found} entries readable, {expected} written")
    os.replace(tmp, dest)


def require_gpu(env: dict) -> None:
    """llama-server with no CUDA device would run on the CPU (Kaggle session 1: 0.5 tok/s): stop instead."""
    while not (exe := next((p for p in glob.glob(f"{ROOT}/data/bin/**/llama-server", recursive=True)
                            if ".partial/" not in p), None)):
        time.sleep(10)
    out = subprocess.run([exe, "--list-devices"], env=env, capture_output=True, text=True, timeout=120, check=False)
    log(f"llama-server devices: {(out.stdout + out.stderr).strip()[-400:]}")
    if "CUDA" not in out.stdout + out.stderr:
        log("llama-server sees no CUDA device: stopping")
        subprocess.run(["pkill", "-KILL", "-f", "experiment.py|llama-server|uvicorn"], check=False)


@app.function(gpu="L40S", cpu=8.0, memory=49152, volumes={"/vol": volume}, timeout=8 * 3600)
def ingest(hours: float) -> str:
    deadline = time.time() + hours * 3600
    ROOT.mkdir(parents=True, exist_ok=True)
    for tar, dest in (("backend.tar", ROOT), ("ics_notes.tar", ROOT / "backend/tests/benchmark")):
        with tarfile.open(ICS / tar) as tf:
            tf.extractall(dest, filter="tar")
    shutil.copyfile(ICS / "ics_manifest.json", ROOT / "backend/tests/benchmark/ics_manifest.json")
    partial = next(p for p in (ICS / "ics-partial-modal.tar", ICS / "ics-partial.tar") if p.is_file())
    with tarfile.open(partial) as tf:
        tf.extractall(ROOT, filter="tar")
    shutil.rmtree(ROOT / "data/bin", ignore_errors=True)  # Kaggle's download; Orb fetches its own again
    marker = ROOT / "data/.experiment"
    if not (marker.is_file() and marker.read_text().strip() == NAME):
        sys.exit(f"{partial} is not a partial of {NAME}: stopping before --fresh wipes anything")
    log(f"resume from {partial.name}; deadline in {hours} h")

    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY")}
    env.update(ORB_PATHS_FILE=str(ROOT / "paths.json"), PYTHONUNBUFFERED="1")
    stop = threading.Event()

    def commit_log() -> None:  # the log only: the live data dir is saved once, at the end
        while not stop.wait(600):
            shutil.copyfile(ROOT / "data/prepare_progress.json", ICS / "prepare_progress.json")
            volume.commit()

    threading.Thread(target=commit_log, daemon=True).start()
    threading.Thread(target=require_gpu, args=(env,), daemon=True).start()
    cmd = ["python", "tests/benchmark/experiment.py", NAME, "--dataset", "ics", "--fresh", "--ingest", "--no-eval",
           "--download", "--snapshot", "idx-ics-gemma", "--provider", "local", "--ingestion-model", "gemma4-12b-q4",
           "--chat-model", "qwen35-9b-q4", *(f"--set={k}={v}" for k, v in OVERRIDES.items())]
    with open(ICS / "experiment.log", "a") as out:
        proc = subprocess.Popen(cmd, cwd=ROOT / "backend", env=env, stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True)
        try:
            proc.wait(timeout=max(60, deadline - time.time()))
        except subprocess.TimeoutExpired:
            log("deadline: SIGINT")
            os.killpg(proc.pid, signal.SIGINT)
            try:
                proc.wait(timeout=600)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
    stop.set()
    snap = ROOT / "snapshots/idx-ics-gemma"
    if proc.returncode == 0 and snap.is_dir():
        archive(ICS / "idx-ics-gemma.tar", ROOT / "snapshots", [snap.name])
        result = "finished: /ics/idx-ics-gemma.tar"
    else:
        archive(ICS / "ics-partial-modal.tar", ROOT, ["data", "llm-cache"])
        result = f"not finished (exit {proc.returncode}): saved /ics/ics-partial-modal.tar"
    shutil.copyfile(ROOT / "data/prepare_progress.json", ICS / "prepare_progress.json")
    log(result)
    volume.commit()
    return result


SNAP = "idx-ics-gemma"
ARM_SETTINGS = {  # set A's arm 2 settings (kaggle_arm2.OVERRIDES), and Orb's normal answers: no short-answer mode
    "MAX_LOOP_ITERATIONS": "5", "EMBEDDING_SERVER": "True", "EMBED_MODEL_ID": "embeddinggemma-2-q8",
    "RERANK_MODEL_ID": "qwen3-rerank-4b-q4", "EXTRACTION_SLOTS": "8", "VECTOR_PRE_RERANK_THRESHOLD": "0.69",
    "ANTHROPIC_VIA_CLAUDE_CODE": "True", "EMBEDDING_DIMENSIONS": "768", "BENCHMARK_MODE": "False",
}


@app.function(gpu="L40S", cpu=8.0, memory=49152, volumes={"/vol": volume}, timeout=8 * 3600,
              secrets=[modal.Secret.from_name("claude-oauth")])
def setb_arms(questions: int, arms: list[str]) -> str:
    """Set B's arms over idx-ics-gemma, every one answering with Opus 5.5: closed and grep (agent_arms.py), grep+orb
    (the agent with Orb running here on the GPU) and orb (Orb answers). Rows land in /vol/setb/Results on the volume
    and each runner skips the questions it already finished, so a rerun resumes."""
    ROOT.mkdir(parents=True, exist_ok=True)
    with tarfile.open(ICS / "backend.tar") as tf:
        tf.extractall(ROOT, filter="tar")
    bench = ROOT / "backend/tests/benchmark"
    for rel in OVERLAY:
        shutil.copyfile(Path("/opt/overlay") / rel, ROOT / "backend" / rel)
    shutil.copyfile(ICS / "ics_manifest.json", bench / "ics_manifest.json")
    if not (ROOT / "snapshots" / SNAP / "orb.db").is_file():
        with tarfile.open(ICS / f"{SNAP}.tar", ignore_zeros=True) as tf:  # the archive with the stray end block
            tf.extractall(ROOT / "snapshots", filter="tar")
    results = Path("/vol/setb/Results")
    results.mkdir(parents=True, exist_ok=True)
    (ROOT / "Results").symlink_to(results)
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY")}
    env.update(ORB_PATHS_FILE=str(ROOT / "paths.json"), PYTHONUNBUFFERED="1")
    if not env.get("CLAUDE_CODE_OAUTH_TOKEN"):
        sys.exit("the Modal secret claude-oauth has no CLAUDE_CODE_OAUTH_TOKEN")
    stop = threading.Event()

    def commit_every_5_minutes() -> None:
        while not stop.wait(300):
            volume.commit()

    threading.Thread(target=commit_every_5_minutes, daemon=True).start()
    log_path = results / "setb-arms.log"
    q = ["--questions", str(questions)]
    server_args = ["--dataset", "ics", "--restore", SNAP, "--download", "--provider", "anthropic", "--chat-model",
                   "claude-opus-5-5", "--ingestion-model", "claude-opus-5-5", "--no-cache",
                   *(f"--set={k}={v}" for k, v in ARM_SETTINGS.items()), *q]
    commands = {
        "closed": ["tests/benchmark/agent_arms.py", "--dataset", "ics", "--snapshot", SNAP, "--arm", "closed", *q],
        "grep": ["tests/benchmark/agent_arms.py", "--dataset", "ics", "--snapshot", SNAP, "--arm", "grep",
                 "--indexed-only", *q],
        "grep+orb": ["tests/benchmark/experiment.py", "agentic-search/setb/grep+orb-server", "--evaluator", "agent",
                     "--indexed-only", *server_args],
        "orb": ["tests/benchmark/experiment.py", "agentic-search/setb/orb", *server_args],
    }
    try:
        with open(log_path, "a") as out:
            for arm in arms:
                out.write(f"[setb {time.strftime('%F %T')}] start {arm}\n")
                out.flush()
                rc = subprocess.run(["python", *commands[arm]], cwd=ROOT / "backend", env=env, stdout=out,
                                    stderr=subprocess.STDOUT, check=False).returncode
                out.write(f"[setb {time.strftime('%F %T')}] end {arm} (exit {rc})\n")
                out.flush()
                print(f"{arm}: exit {rc}", flush=True)
    finally:
        stop.set()
        volume.commit()
    return log_path.read_text()[-3000:]


if __name__ == "__main__":
    if sys.argv[1:2] == ["arms"]:  # python modal_ics.py arms <questions> closed,grep,grep+orb,orb
        call = modal.Function.from_name("orb-ics", "setb_arms").spawn(int(sys.argv[2]), sys.argv[3].split(","))
    else:
        call = modal.Function.from_name("orb-ics", "ingest").spawn(float(sys.argv[1]) if len(sys.argv) > 1 else 4.0)
    print(f"spawned {call.object_id}")
