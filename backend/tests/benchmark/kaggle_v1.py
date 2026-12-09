"""V1 repeat runs of the Orb arms (Orb alone, grep + Orb) on a free Kaggle T4, with today's Orb code.

This file is the Kaggle kernel itself (`kaggle kernels push`). Inputs:
- `orb-v1-code`: backend.tar, today's Orb-testing-2 backend (code, harness, manifests).
- optional: a CUDA llama-cpp-python wheel for the T4 (any attached input); built here (about 30 min) when absent.
- the index snapshots, downloaded from the public Hugging Face datasets josetseph/orb-graphrag-study (S1) and
  josetseph/orb-agent-memory (S3, S4).
- optional `resume/`: an earlier session's output; its finished questions are not asked again.
The Opus sign-in is the Kaggle Secret CLAUDE_CODE_OAUTH_TOKEN. Kaggle gives secrets only to versions saved in the
editor, so the runs start with Save & Run All; command-line pushes use MODE="setup" to test everything else.

MODE: "setup" (install, restore S1 MuSiQue, boot Orb on the GPU, no secret), "smoke" (2 MuSiQue questions per Orb
arm, run c0), "orb" (every job below, until the session's deadline). Rows land in /kaggle/working/Results/
agentic-search/<dataset>/<run>/<arm>.jsonl, run = c1..c3 ("current code"), and are saved as each question finishes.
"""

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

MODE = "setup"
START = time.time()
SESSION_HOURS = 11.3  # Kaggle ends a session at 12 h; lower it when less weekly GPU quota is left than that
DEADLINE = START + SESSION_HOURS * 3600
ROOT = Path("/root/orb")  # experiment.py's REPO; / has terabytes, /kaggle/working only 20 GB
OUT = Path("/kaggle/working")
VENV = Path("/root/venv")
LLAMA_CPP_PYTHON = "0.3.35"
RUNS = ["c1", "c2", "c3"]
SETTINGS = {  # the paper's retrieval settings (Results/agentic-search/orb/musique-pilot/config.json)
    "MAX_LOOP_ITERATIONS": "5", "EMBEDDING_SERVER": "True", "EMBED_MODEL_ID": "embeddinggemma-2-q8",
    "RERANK_MODEL_ID": "qwen3-rerank-4b-q4", "EXTRACTION_SLOTS": "8", "VECTOR_PRE_RERANK_THRESHOLD": "0.69",
    "ANTHROPIC_VIA_CLAUDE_CODE": "True", "EMBEDDING_DIMENSIONS": "768",
}
# dataset: (snapshot, offset, questions, extra flags). S1 answers in Orb's short-answer mode (BENCHMARK_MODE, the
# default), S3-S4 in its normal mode, as in the paper. MuSiQue uses the equal vault (C1).
JOBS = {
    "longmemeval": ("idx-longmemeval", 0, 20, ["--indexed-only", "--set=BENCHMARK_MODE=False"]),
    "longmemeval_b": ("idx-longmemeval_b", 0, 20, ["--indexed-only", "--set=BENCHMARK_MODE=False"]),
    "musique": ("idx-musique-482d75c1", 0, 50, ["--indexed-only"]),
    "hotpotqa": ("idx-hotpotqa-f6803d70", 20, 50, []),
    "locomo": ("idx-locomo", 0, 200, ["--indexed-only", "--set=BENCHMARK_MODE=False", "--workers", "4"]),
}
HF_SNAPSHOTS = {"idx-musique-482d75c1": "josetseph/orb-graphrag-study", "idx-hotpotqa-f6803d70": "josetseph/orb-graphrag-study",
                "idx-locomo": "josetseph/orb-agent-memory", "idx-longmemeval": "josetseph/orb-agent-memory",
                "idx-longmemeval_b": "josetseph/orb-agent-memory"}


def log(msg: str) -> None:
    print(f"[kaggle-v1 {time.strftime('%H:%M:%S')} +{(time.time() - START) / 60:.0f}m] {msg}", flush=True)


def sh(cmd: str, **kw) -> None:
    log(f"$ {cmd}")
    subprocess.run(cmd, shell=True, check=True, **kw)


def find_input(name: str) -> Path:
    hits = [Path(p) for p in glob.glob(f"/kaggle/input/**/{name}", recursive=True)]
    if not hits:
        sys.exit(f"input {name} not found under /kaggle/input: {os.listdir('/kaggle/input')}")
    return min(hits, key=lambda p: len(str(p)))


def unpack(src: Path, name: str, dest: Path) -> None:
    """Kaggle may or may not have extracted an uploaded tar; take it either way."""
    if (src / name / name).is_dir():  # what Kaggle does: name.tar becomes name/name/
        shutil.copytree(src / name / name, dest / name, symlinks=True)
    elif (src / name).is_dir():
        shutil.copytree(src / name, dest / name, symlinks=True)
    else:
        with tarfile.open(src / f"{name}.tar") as tf:
            tf.extractall(dest, filter="tar")


def secret() -> str | None:
    try:
        from kaggle_secrets import UserSecretsClient  # pylint: disable=import-outside-toplevel
        return UserSecretsClient().get_secret("CLAUDE_CODE_OAUTH_TOKEN") or None
    except Exception as exc:  # pylint: disable=broad-exception-caught
        log(f"secret not readable: {type(exc).__name__}")  # the type only: the message could echo a value
        return None


def setup() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    code = find_input("backend.tar").parent
    unpack(code, "backend", ROOT)
    (ROOT / "snapshots").mkdir(exist_ok=True)
    (OUT / "Results").mkdir(exist_ok=True)
    (ROOT / "Results").symlink_to(OUT / "Results")
    for resume in glob.glob("/kaggle/input/**/resume", recursive=True):  # earlier sessions' rows
        if Path(resume).is_dir():
            shutil.copytree(resume, OUT / "Results", dirs_exist_ok=True)
            log(f"resume: rows copied in from {resume}")
    sh(f"python3 -m pip install -q uv && uv venv -q --seed --python 3.13 {VENV} && {VENV}/bin/pip install -q -U pip wheel")
    pip = f"{VENV}/bin/pip install -q"
    wheel = next(iter(glob.glob(f"/kaggle/input/**/llama_cpp_python-{LLAMA_CPP_PYTHON}-*.whl", recursive=True)), None)
    if not wheel:  # T4 is sm_75; built once (about 30 min) and kept in the output: attach it next time
        libcuda = next(iter(sorted(glob.glob("/usr/local/cuda/**/stubs/libcuda.so", recursive=True))
                            + sorted(glob.glob("/usr/lib/x86_64-linux-gnu/libcuda.so*"))
                            + sorted(glob.glob("/usr/local/nvidia/lib64/libcuda.so*"))), None)
        log(f"no wheel attached: building llama-cpp-python {LLAMA_CPP_PYTHON} for CUDA (libcuda: {libcuda})")
        sh(f'CMAKE_ARGS="-DGGML_CUDA=on -DCMAKE_CUDA_ARCHITECTURES=75 -DCUDA_cuda_driver_LIBRARY={libcuda}" '
           f'CUDACXX=/usr/local/cuda/bin/nvcc CMAKE_BUILD_PARALLEL_LEVEL=$(nproc) {VENV}/bin/pip wheel --no-deps '
           f'-w {OUT}/wheels "llama-cpp-python=={LLAMA_CPP_PYTHON}" > {OUT}/wheel-build.log 2>&1 '
           f'|| {{ grep -i -E -B2 -A8 "error|fatal" {OUT}/wheel-build.log | tail -80; exit 1; }}')
        wheel = next(iter(glob.glob(f"{OUT}/wheels/llama_cpp_python-*.whl")))
    sh(f"{pip} {wheel}")
    sh(f'{VENV}/bin/python -c "import llama_cpp, sys; sys.exit(0 if llama_cpp.llama_supports_gpu_offload() else 1)"')
    sh(f"grep -v '^llama-cpp-python' {ROOT}/backend/requirements.txt > /root/req.txt && {pip} -r /root/req.txt httpx tqdm huggingface_hub")
    if not shutil.which("claude"):
        sh("curl -fsSL https://claude.ai/install.sh | bash >/dev/null && ln -sf /root/.local/bin/claude /usr/local/bin/claude")
    sh("claude --version")


def fetch_snapshot(snap: str) -> None:
    """Index snapshots come from the public Hugging Face datasets, downloaded once per session."""
    if (ROOT / "snapshots" / snap / "orb.db").is_file():
        return
    from huggingface_hub import hf_hub_download  # pylint: disable=import-outside-toplevel
    log(f"{snap}: downloading from {HF_SNAPSHOTS[snap]}")
    path = hf_hub_download(HF_SNAPSHOTS[snap], f"snapshots/{snap}.tar.gz", repo_type="dataset", local_dir="/root/hf")
    with tarfile.open(path) as tf:
        tf.extractall(ROOT / "snapshots", filter="tar")
    Path(path).unlink()


def run_until_deadline(label: str, cmd: list, env: dict) -> int:
    """Run an experiment; at the deadline interrupt its whole process group (the server and the arm runner)."""
    left = int(DEADLINE - time.time())
    if left < 900:
        log(f"{label}: skipped, {left}s left in this session (resumes in the next)")
        return -1
    log(f"{label}: {' '.join(cmd)} (stops by SIGINT in {left}s)")
    proc = subprocess.Popen(cmd, cwd=ROOT / "backend", env=env, start_new_session=True)
    try:
        proc.wait(timeout=left)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGINT)
        try:
            proc.wait(timeout=600)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
    log(f"{label}: exit {proc.returncode}")
    return proc.returncode


def require_gpu(env: dict) -> None:
    """Once Orb has downloaded llama-server, ask it for its devices; none with CUDA means it would run on the CPU,
    so the session is ended instead of spent at CPU speed."""
    while not (exe := next((p for p in glob.glob(f"{ROOT}/data/bin/**/llama-server", recursive=True)
                            if ".partial/" not in p), None)):
        time.sleep(10)
    out = subprocess.run([exe, "--list-devices"], env=env, capture_output=True, text=True, timeout=120)
    log(f"llama-server devices: {(out.stdout + out.stderr).strip()[-600:]}")
    if "CUDA" not in out.stdout + out.stderr:
        log("llama-server sees no CUDA device: stopping")
        subprocess.run(["pkill", "-KILL", "-f", "experiment.py|llama-server|uvicorn"], check=False)
        os._exit(1)


def job(dataset: str, arm: str, run: str, env: dict, questions: int | None = None) -> int:
    snap, offset, n, extra = JOBS[dataset]
    fetch_snapshot(snap)
    cmd = [str(VENV / "bin/python"), "tests/benchmark/experiment.py", f"v1/{dataset}/{arm}-{run}",
           "--dataset", dataset, "--restore", snap, "--offset", str(offset), "--questions", str(questions or n),
           "--evaluator", "agent", "--agent-arm", arm, "--run", run, "--download", "--no-cache",
           "--provider", "anthropic", "--chat-model", "claude-opus-5-5", "--ingestion-model", "claude-opus-5-5",
           *extra, *(f"--set={k}={v}" for k, v in SETTINGS.items())]
    return run_until_deadline(f"{dataset} {arm} {run}", cmd, env)


def main() -> None:
    log(f"MODE={MODE}")
    sh("nvidia-smi --query-gpu=name,memory.total --format=csv,noheader; df -h / /kaggle/working | tail -2")
    token = secret()
    log(f"secret CLAUDE_CODE_OAUTH_TOKEN attached: {token is not None}")
    if MODE != "setup" and token is None:
        sys.exit("attach the Kaggle Secret CLAUDE_CODE_OAUTH_TOKEN (Add-ons -> Secrets), then Save & Run All")
    setup()
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY")}
    env.update(ORB_PATHS_FILE=str(ROOT / "paths.json"), PATH=f"{VENV}/bin:{env['PATH']}")
    # libcuda lives in /usr/local/nvidia/lib64, off the loader path: without it llama-server cannot load
    # libggml-cuda.so and silently runs on the CPU.
    env["LD_LIBRARY_PATH"] = ":".join(p for p in ("/usr/local/nvidia/lib64", env.get("LD_LIBRARY_PATH")) if p)
    if token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    threading.Thread(target=require_gpu, args=(env,), daemon=True).start()
    if MODE == "setup":  # Orb up on the restored MuSiQue index with its models, nothing asked
        snap = JOBS["musique"][0]
        fetch_snapshot(snap)
        run_until_deadline("setup", [str(VENV / "bin/python"), "tests/benchmark/experiment.py", "v1/setup",
                                     "--dataset", "musique", "--restore", snap, "--questions", "1", "--no-eval",
                                     "--download", *(f"--set={k}={v}" for k, v in SETTINGS.items())], env)
    elif MODE == "smoke":
        for arm in ("orb", "grep+orb"):
            job("musique", arm, "c0", env, questions=2)
    else:
        for run in RUNS:
            for dataset in JOBS:
                for arm in ("orb", "grep+orb"):
                    job(dataset, arm, run, env)
    log("done")


if __name__ == "__main__":
    main()
