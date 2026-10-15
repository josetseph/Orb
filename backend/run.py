"""Run the pipeline bare for the benchmark harness: Qdrant + Meilisearch, then the API.

    cd backend && python run.py            # API on :8000, Qdrant :6333, Meilisearch :7700

The desktop runtime (app.desktop_runtime) fetches and starts the search engines; this
launcher reuses it but starts them before the API and waits until both answer, then
serves the API in the foreground. Firefly and multimodal prep are not started.
Ports: ORB_API_PORT, QDRANT_PORT, QDRANT_GRPC_PORT, MEILI_PORT. Binaries land in
DATA_DIR/bin/<platform> (DATA_DIR = ORB_DATA_DIR or ../data). No Docker.
"""

from __future__ import annotations

import os
import shutil
import signal
import sys
from pathlib import Path

API_PORT = int(os.environ.get("ORB_API_PORT", "8000"))
QDRANT_PORT = int(os.environ.get("QDRANT_PORT", "6333"))
MEILI_PORT = int(os.environ.get("MEILI_PORT", "7700"))
QDRANT_GRPC_PORT = int(os.environ.get("QDRANT_GRPC_PORT", "6334"))  # bound even though the app speaks HTTP


def log(msg: str) -> None:
    print(f"[run] {msg}", flush=True)


def load_dotenv(path: Path) -> None:
    """Settings do not read .env themselves; KEY=VALUE lines here seed the environment."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #", 1)[0].strip().strip("'\"")
        os.environ.setdefault(key.strip(), value)


def main() -> int:  # pylint: disable=too-many-locals
    stop = lambda: None  # noqa: E731 — replaced once the runtime is imported

    # Installed before anything slow: a backgrounded process inherits SIGINT=ignore,
    # and uvicorn re-raises the signal after shutdown, which would skip `finally`.
    def on_signal(signum, _frame):
        stop()
        # Hard exit: a model download in a worker thread would otherwise keep the process alive.
        os._exit(128 + signum)

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, on_signal)

    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    load_dotenv(here / ".env")
    from app.core import paths as orb_paths

    # The desktop app's paths.json points DATA_DIR and the default vault at real
    # user data. Benchmarks must never see it: borrow its models dir (read-only
    # GGUF reuse), then pin everything else to this repo.
    desktop = orb_paths.load_paths_file()
    if "ORB_MODELS_DIR" not in os.environ:
        # Own models dir, shared weights: MODELS_DIR/manifest.json holds the model
        # selection, and the desktop app reads the same file. Link its gguf/ folder
        # (downloads are reused both ways) and start from a copy of its manifest.
        models = here.parent / "models"
        models.mkdir(exist_ok=True)
        shared = Path(desktop["models_dir"]).expanduser() if desktop.get("models_dir") else None
        if shared and (shared / "gguf").is_dir() and not (models / "gguf").exists():
            (models / "gguf").symlink_to(shared / "gguf", target_is_directory=True)
        if shared and (shared / "manifest.json").is_file() and not (models / "manifest.json").exists():
            shutil.copyfile(shared / "manifest.json", models / "manifest.json")
        os.environ["ORB_MODELS_DIR"] = str(models)
    os.environ.setdefault("ORB_DATA_DIR", str(here.parent / "data"))
    data_dir = Path(os.environ["ORB_DATA_DIR"]).expanduser().resolve()
    os.environ["ORB_PATHS_FILE"] = str(data_dir / "paths.json")
    orb_paths._PATHS_CACHE = None  # pylint: disable=protected-access  # re-read from the pinned file
    data_dir = orb_paths.ensure_data_layout(orb_paths.resolve_data_dir())

    # The desktop runtime reads its ports at import; Qdrant reads QDRANT__* from the environment it inherits.
    os.environ.update(ORB_API_PORT=str(API_PORT), ORB_QDRANT_PORT=str(QDRANT_PORT), ORB_MEILI_PORT=str(MEILI_PORT),
                      QDRANT__SERVICE__GRPC_PORT=str(QDRANT_GRPC_PORT), QDRANT__SERVICE__HOST="127.0.0.1")
    from app import desktop_runtime as rt

    stop = rt.stop_sidecars
    master_key = rt.resolve_meili_master_key(data_dir)
    # settings are read once at import: fix the sidecar addresses before app.core.config loads
    os.environ.update(QDRANT_HOST="127.0.0.1", QDRANT_PORT=str(QDRANT_PORT), MEILI_HOST="127.0.0.1",
                      MEILI_PORT=str(MEILI_PORT), MEILI_MASTER_KEY=master_key)
    os.environ.setdefault("LLM_PROVIDER", "local")
    os.environ.setdefault("EMBEDDING_PROVIDER", "local")
    log(f"DATA_DIR={data_dir}")
    # Cloud keys live in the OS keychain (no env fallback in the app): seed the
    # store from OPENAI_API_KEY / GEMINI_API_KEY / ANTHROPIC_API_KEY / HUGGINGFACE_API_KEY.
    from app.services.credentials import CLOUD_PROVIDERS, credentials

    for name in CLOUD_PROVIDERS:
        key = os.environ.get(f"{name.upper()}_API_KEY")
        if key and credentials.get(name) != key:
            credentials.set(name, key)
            log(f"Stored {name} API key from the environment")
    from app.services.kb_registry import kb_registry

    for meta in kb_registry.list_kbs():
        vault = Path(meta.get("vault_path") or "").expanduser().resolve()
        if data_dir != vault and data_dir not in vault.parents:
            log(f"REFUSING TO START: KB '{meta.get('name')}' uses vault {vault}, outside {data_dir}.")
            return 2
    try:
        rt.start_search_engines(data_dir, master_key)
        # start_search_engines only warns on a slow start; the harness needs both answering.
        rt.wait_http(f"http://127.0.0.1:{QDRANT_PORT}/", 60)
        rt.wait_http(f"http://127.0.0.1:{MEILI_PORT}/health", 60)
        import uvicorn

        log(f"Starting API on http://127.0.0.1:{API_PORT}")
        # uvicorn owns the signals while it serves and waits for in-flight requests before returning. A model
        # generation can run for minutes; without a bound the caller gives up, kills this process, and the
        # sidecars below are never stopped.
        uvicorn.run("app.main:app", host="127.0.0.1", port=API_PORT, timeout_graceful_shutdown=10)
        return 0
    finally:
        stop()


if __name__ == "__main__":
    sys.exit(main())
