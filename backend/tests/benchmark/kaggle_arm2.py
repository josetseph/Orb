"""Arm 2 of Docs/plan-orb-vs-agentic-search.md on a free Kaggle T4: Orb's own pipeline answers, Opus through Claude Code.

This file is the Kaggle kernel itself (pushed with `kaggle kernels push`, see Results/agentic-search/orb/kaggle.md).
Inputs: the private dataset `orb-arm2-bundle` (backend code, the two index snapshots, and after the first session the
CUDA llama-cpp-python wheel). The Opus sign-in is the Kaggle Secret CLAUDE_CODE_OAUTH_TOKEN, attached to this kernel by
the user in the editor; it is read into the environment and never printed or written to /kaggle/working.

MODE is set per push: "ingest" (set B: build the Intelligent Computing Systems index with Gemma 4 12B, no
secret needed; kernel orb-ics-ingest, input orb-ics-bundle), "check" (GPU, nvcc, secret: seconds), "setup" (everything up to answering, no secret needed:
Kaggle hands secrets only to runs saved in the editor, so command-line pushes test the setup this way), "smoke"
(2 MuSiQue questions), "full" (50 + 50).
Every question is saved as it finishes (evaluate.py's .partial.jsonl), so a session cut short resumes when its
output is added back to the bundle as `resume/`.
"""

import glob
import signal
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

MODE = "check"
START = time.time()
ICS_EXTRACTOR = "gemma"  # set B's index builder: "gemma" (Orb's local default) or "opus" (as set A)
PARTIAL = "ics-partial" if ICS_EXTRACTOR == "gemma" else f"ics-partial-{ICS_EXTRACTOR}"  # one per builder
SESSION_HOURS = 11.3  # Kaggle ends a session at 12 h; lower it when less weekly GPU quota is left than that
RESUME_EXPECTED = False  # True when pushing to continue a saved partial: stops the run if none was restored
DEADLINE = START + SESSION_HOURS * 3600  # stop before the session (or the quota) ends, so the output is saved
ROOT = Path("/root/orb")  # experiment.py's REPO; / has terabytes, /kaggle/working only 20 GB
OUT = Path("/kaggle/working")
VENV = Path("/root/venv")
LLAMA_CPP_PYTHON = "0.3.35"
SNAPSHOTS = {"musique": ("idx-musique-482d75c1", 0), "hotpotqa": ("idx-hotpotqa-f6803d70", 20)}
OVERRIDES = {  # the pilot's settings (Results/agentic-search/orb/musique-pilot/config.json)
    "MAX_LOOP_ITERATIONS": "5", "EMBEDDING_SERVER": "True", "EMBED_MODEL_ID": "embeddinggemma-2-q8",
    "RERANK_MODEL_ID": "qwen3-rerank-4b-q4", "EXTRACTION_SLOTS": "8", "VECTOR_PRE_RERANK_THRESHOLD": "0.69",
    "ANTHROPIC_VIA_CLAUDE_CODE": "True",
    # The snapshot's vectors are EmbeddingGemma 2's 768. On the Mac the models manifest already said so before Qdrant
    # opened; a fresh Kaggle models dir starts at the 1024 default and Qdrant refuses the restored collections.
    "EMBEDDING_DIMENSIONS": "768",
}


def log(msg: str) -> None:
    print(f"[kaggle-arm2 {time.strftime('%H:%M:%S')} +{(time.time() - START) / 60:.0f}m] {msg}", flush=True)


def sh(cmd: str, **kw) -> None:
    log(f"$ {cmd}")
    subprocess.run(cmd, shell=True, check=True, **kw)


def bundle() -> Path:
    found = [p for p in glob.glob("/kaggle/input/**/orb-arm2-bundle*", recursive=True) if os.path.isdir(p)]
    found += [str(Path(p).parent) for p in glob.glob("/kaggle/input/**/backend.tar", recursive=True)]
    if not found:
        sys.exit(f"no orb-arm2-bundle input: {os.listdir('/kaggle/input')}")
    return Path(found[0])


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


def check() -> str | None:
    sh("nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader; df -h / /kaggle/working | tail -2")
    sh("ls /usr/local/cuda/bin/nvcc && /usr/local/cuda/bin/nvcc --version | tail -1")
    token = secret()
    log(f"secret CLAUDE_CODE_OAUTH_TOKEN attached: {token is not None}")
    return token


def setup(src: Path) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    unpack(src, "backend", ROOT)
    (ROOT / "snapshots").mkdir(exist_ok=True)
    for snap, _ in SNAPSHOTS.values():
        unpack(src, snap, ROOT / "snapshots")
    (OUT / "Results").mkdir(exist_ok=True)
    (ROOT / "Results").symlink_to(OUT / "Results")
    if (src / "resume").is_dir():  # an earlier session's output: its finished questions are not asked again
        shutil.copytree(src / "resume", OUT / "Results", dirs_exist_ok=True)
        log("resume: earlier results copied in")
    # Kaggle's Python has no ensurepip, so `python3 -m venv` fails; uv makes the venv (3.13, as on the Mac), with pip.
    sh(f"python3 -m pip install -q uv && uv venv -q --seed --python 3.13 {VENV} && {VENV}/bin/pip install -q -U pip wheel")
    pip = f"{VENV}/bin/pip install -q"
    wheel = next(iter(glob.glob(f"/kaggle/input/**/llama_cpp_python-{LLAMA_CPP_PYTHON}-*.whl", recursive=True)), None)
    if wheel:
        sh(f"{pip} {wheel}")
    else:  # T4 is sm_75; built once (about 30 min), kept in the output to add to the bundle
        sh("cmake --version | head -1; gcc --version | head -1; nproc")
        # CMake finds Kaggle's CUDA 13 toolkit but no libcuda (CUDA::cuda_driver); the driver's own copy is there.
        libcuda = next(iter(sorted(glob.glob("/usr/local/cuda/**/stubs/libcuda.so", recursive=True))
                            + sorted(glob.glob("/usr/lib/x86_64-linux-gnu/libcuda.so*"))
                            + sorted(glob.glob("/usr/local/nvidia/lib64/libcuda.so*"))), None)
        log(f"libcuda: {libcuda}")
        sh(f'CMAKE_ARGS="-DGGML_CUDA=on -DCMAKE_CUDA_ARCHITECTURES=75 -DCUDA_cuda_driver_LIBRARY={libcuda}" '
           f'CUDACXX=/usr/local/cuda/bin/nvcc '
           f'CMAKE_BUILD_PARALLEL_LEVEL=$(nproc) {VENV}/bin/pip wheel -v --no-deps -w {OUT}/wheels '
           f'"llama-cpp-python=={LLAMA_CPP_PYTHON}" > {OUT}/wheel-build.log 2>&1 '
           f'|| {{ grep -i -E -B2 -A8 "error|fatal" {OUT}/wheel-build.log | tail -80; exit 1; }}')
        sh(f"{pip} {OUT}/wheels/llama_cpp_python-*.whl")
    sh(f'{VENV}/bin/python -c "import llama_cpp, sys; sys.exit(0 if llama_cpp.llama_supports_gpu_offload() else 1)"')
    sh(f"grep -v '^llama-cpp-python' {ROOT}/backend/requirements.txt > /root/req.txt && {pip} -r /root/req.txt httpx tqdm")
    if not shutil.which("claude"):
        sh("curl -fsSL https://claude.ai/install.sh | bash >/dev/null && ln -sf /root/.local/bin/claude /usr/local/bin/claude")
    sh("claude --version")


def arm2(dataset: str, questions: int, env: dict, no_eval: bool = False) -> None:
    snap, offset = SNAPSHOTS[dataset]
    left = int(DEADLINE - time.time())
    if left < 600:
        log(f"{dataset}: skipped, {left}s left in this session (resume in the next)")
        return
    cmd = [str(VENV / "bin/python"), "tests/benchmark/experiment.py", f"agentic-search/orb/{dataset}",
           "--dataset", dataset, "--restore", snap, "--offset", str(offset), "--questions", str(questions),
           "--evaluator", "full", "--provider", "anthropic", "--chat-model", "claude-opus-5-5",
           "--ingestion-model", "claude-opus-5-5", "--no-cache", *(f"--set={k}={v}" for k, v in OVERRIDES.items()),
           *(["--no-eval"] if no_eval else [])]
    run_until_deadline(dataset, cmd, env)


def run_until_deadline(label: str, cmd: list, env: dict) -> int:
    """Run an experiment; at the deadline interrupt its whole process group (the server and any ingest child)."""
    left = int(DEADLINE - time.time())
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
    so the session is ended instead of spent at 0.5 tok/s."""
    while not (exe := next((p for p in glob.glob(f"{ROOT}/data/bin/**/llama-server", recursive=True)
                            if ".partial/" not in p), None)):  # the finished install, not the one still unpacking
        time.sleep(10)
    out = subprocess.run([exe, "--list-devices"], env=env, capture_output=True, text=True, timeout=120)
    log(f"llama-server devices: {(out.stdout + out.stderr).strip()[-600:]}")
    if "CUDA" not in out.stdout + out.stderr:
        d = Path(exe).parent
        diag = subprocess.run(  # why libggml-cuda.so did not load
            f"ldd {d}/libggml-cuda.so | grep -E 'not found|cuda|cublas'; ls -l /usr/local/nvidia/lib64 | head; "
            f"LD_DEBUG=libs {exe} --list-devices 2>&1 | grep -iE 'ggml-cuda|libcuda|cannot|error' | head -30",
            shell=True, env=env, capture_output=True, text=True, timeout=120, check=False)
        log(f"cuda load diagnosis:\n{diag.stdout[-3000:]}{diag.stderr[-500:]}")
        log("llama-server sees no CUDA device: stopping")
        subprocess.run(["pkill", "-KILL", "-f", "experiment.py|llama-server|uvicorn"], check=False)
        os._exit(1)


def ingest_ics(env: dict) -> None:  # pylint: disable=too-many-locals
    """Set B's index: the flattened vault ingested with Orb's defaults (Gemma 4 12B extracts). A session that runs
    out of time leaves the data dir and model-call cache as ics-partial.tar; added to orb-ics-bundle, the next
    session resumes from them (prepare_dataset --resume plus the per-note checkpoints). Finished: idx-ics-gemma.tar."""
    # the bundle's own copy, not the one inside its backend.tar (shortest path)
    ics = Path(min(glob.glob("/kaggle/input/**/ics_manifest.json", recursive=True), key=len))
    if any((ics.parent / n).exists() for n in ("backend", "backend.tar")):  # newer code than orb-arm2-bundle's
        shutil.rmtree(ROOT / "backend")
        unpack(ics.parent, "backend", ROOT)
        log("backend: from orb-ics-bundle")
    bench = ROOT / "backend/tests/benchmark"
    shutil.copyfile(ics, bench / "ics_manifest.json")
    unpack(ics.parent, "ics_notes", bench)
    partial = next(iter(glob.glob(f"/kaggle/input/**/{PARTIAL}.tar", recursive=True)), None)
    if partial:
        with tarfile.open(partial) as tf:
            tf.extractall(ROOT, filter="tar")
        log(f"resume: data dir and llm-cache restored from {partial}")
    else:  # Kaggle unpacks an uploaded tar: the dataset holds data/ and llm-cache/ themselves
        for marker in glob.glob(f"/kaggle/input/**/*{PARTIAL}*/data/.experiment", recursive=True):
            d = Path(marker).parent.parent
            for part in ("data", "llm-cache"):
                if (d / part).is_dir():
                    shutil.copytree(d / part, ROOT / part, dirs_exist_ok=True, symlinks=True)
            # Unpacking can drop symlinks and exec bits; Orb downloads its binaries again when absent.
            shutil.rmtree(ROOT / "data/bin", ignore_errors=True)
            counts = {part: sum(1 for f in (ROOT / part).rglob("*") if f.is_file()) for part in ("data", "llm-cache")}
            log(f"resume: restored from {d} (files: {counts}; data/bin dropped, re-downloaded)")
            break
    snap = ROOT / f"snapshots/idx-ics-{ICS_EXTRACTOR}"
    if ICS_EXTRACTOR == "opus":  # as set A's MuSiQue index: Opus 5.5 through `claude -p` (needs the secret)
        overrides, models = dict(OVERRIDES), ["--provider", "anthropic", "--ingestion-model", "claude-opus-5-5",
                                              "--chat-model", "claude-opus-5-5"]
    else:  # Orb's shipped local default
        overrides = {**OVERRIDES, "EXTRACTION_SLOTS": "4"}
        overrides.pop("ANTHROPIC_VIA_CLAUDE_CODE")
        models = ["--provider", "local", "--ingestion-model", "gemma4-12b-q4", "--chat-model", "qwen35-9b-q4"]
    # The run name must match the restored data dir's .experiment marker, or --fresh wipes it. The first Gemma
    # sessions (v1-v4) ran as "setb/ingest", so the Gemma run keeps that name.
    name = "agentic-search/setb/ingest" if ICS_EXTRACTOR == "gemma" else f"agentic-search/setb/ingest-{ICS_EXTRACTOR}"
    marker = ROOT / "data/.experiment"
    if RESUME_EXPECTED and not (marker.is_file() and marker.read_text().strip() == name):
        sys.exit(f"resume expected but no {PARTIAL} for {name} was restored: stopping before --fresh wipes anything")
    cmd = [str(VENV / "bin/python"), "tests/benchmark/experiment.py", name,
           "--dataset", "ics", "--fresh", "--ingest", "--no-eval", "--download", "--snapshot", snap.name, *models,
           *(f"--set={k}={v}" for k, v in overrides.items())]
    threading.Thread(target=require_gpu, args=(env,), daemon=True).start()
    code = run_until_deadline("ics ingest", cmd, env)
    if code == 0 and snap.is_dir():
        sh(f"tar -cf {OUT}/{snap.name}.tar -C {ROOT}/snapshots {snap.name}")
    else:
        sh(f"tar -cf {OUT}/{PARTIAL}.tar -C {ROOT} data llm-cache")
        log(f"not finished: add {PARTIAL}.tar to orb-ics-bundle and run again to resume")


def main() -> None:
    log(f"MODE={MODE}")
    token = check()
    if MODE == "check":
        return
    if token is None and (MODE == "full" or MODE == "smoke" or (MODE == "ingest" and ICS_EXTRACTOR == "opus")):
        sys.exit("attach the Kaggle Secret CLAUDE_CODE_OAUTH_TOKEN to this notebook (Add-ons -> Secrets), then rerun")
    setup(bundle())
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY")}
    env.update(ORB_PATHS_FILE=str(ROOT / "paths.json"), PATH=f"{VENV}/bin:{env['PATH']}")
    # libcuda lives in /usr/local/nvidia/lib64, off the loader path: without it llama-server cannot load
    # libggml-cuda.so and silently runs on the CPU (set B session 1: 0.5 tok/s, 5 notes in 11 h).
    env["LD_LIBRARY_PATH"] = ":".join(p for p in ("/usr/local/nvidia/lib64", env.get("LD_LIBRARY_PATH")) if p)
    if token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    if MODE == "ingest":
        ingest_ics(env)
    elif MODE == "setup":  # Orb up on the restored index with its models, then the reranker loaded on the GPU
        arm2("musique", 1, env, no_eval=True)
        reranker = next(iter(glob.glob("/root/**/Qwen3-Reranker-4B*.gguf", recursive=True)), None)
        log(f"reranker file: {reranker}")
        sh(f'{VENV}/bin/python -c "from llama_cpp import Llama; Llama(model_path=\'{reranker}\', n_gpu_layers=-1, '
           f'n_ctx=8192, verbose=True)" 2>&1 | grep -i -E "CUDA|offloaded|error" | head -20')
    elif MODE == "smoke":
        arm2("musique", 2, env)
    else:
        arm2("musique", 50, env)
        arm2("hotpotqa", 50, env)
    sh(f"nvidia-smi > {OUT}/Results/machine-{int(START)}.log; df -h >> {OUT}/Results/machine-{int(START)}.log")
    log("done")


main()
