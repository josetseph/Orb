"""Application configuration loaded from environment variables via pydantic-settings."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent


def _default_data_dir() -> str:
    try:
        from app.core.paths import resolve_data_dir

        return str(resolve_data_dir())
    except Exception:  # pylint: disable=broad-exception-caught
        return str(REPO_ROOT / "data")


def _default_models_dir() -> str:
    try:
        from app.core.paths import resolve_models_dir

        return str(resolve_models_dir())
    except Exception:  # pylint: disable=broad-exception-caught
        return str(BACKEND_DIR / "models")


class Settings(BaseSettings):
    """Pydantic settings loaded from environment variables (the desktop runtime sets them)."""

    model_config = SettingsConfigDict(extra="ignore")

    # Vite build to serve at "/" (desktop: the packaged UI). Unset -> ../frontend/dist if built.
    FRONTEND_DIR: str | None = None
    # Include 127.0.0.1 — Electron desktop loads that origin (≠ localhost for CORS)
    CORS_ORIGINS: str = (
        "http://localhost:3700,http://localhost:3701,"
        "http://127.0.0.1:3700,http://127.0.0.1:3701,"
        "http://localhost:17400,http://127.0.0.1:17400"
    )
    CORS_ALLOW_ORIGIN_REGEX: str | None = None

    # ── Desktop / path layout ─────────────────────────────────────────────────
    DATA_DIR: str = _default_data_dir()
    MODELS_DIR: str = _default_models_dir()

    @property
    def KUZU_DB_PATH(self) -> str:  # pylint: disable=invalid-name
        """Default KB's Kuzu file — always under DATA_DIR, never configured."""
        return str(Path(self.DATA_DIR) / "kuzu" / "kuzu_graph")

    # ── LLM Provider (local = in-process GGUF via llama-cpp-python)
    LLM_PROVIDER: str = "local"
    # OpenAI-compat HTTP fields — unused for in-process local; used by cloud HTTP
    LLM_BASE_URL: str = "http://127.0.0.1:8080"
    LLM_API_KEY: str = "local"
    LLM_MODEL: str = "local-chat"
    CHAT_MODEL: str | None = None
    # The model ingestion extracts with, run by llama-server (extraction_server): "" picks Gemma 4 12B
    # when it fits and is downloaded, "chat" uses the chat model, anything else is a model ref.
    EXTRACTION_MODEL: str = ""

    EMBEDDING_PROVIDER: str = "local"
    EMBEDDING_MODEL: str = "local-embed"
    EMBEDDING_DIMENSIONS: int = 1024

    VECTOR_PRE_RERANK_THRESHOLD: float = 0.45
    TEMPORAL_DIGEST_PERIOD: str = "month"
    RERANKER_TOP_K: int = 10
    RERANKER_SCORE_THRESHOLD: float = 0.05
    GRAPH_EXPAND_TOP_NEIGHBORS: int = 10
    GRAPH_EXPAND_SCORE_THRESHOLD: float = 0
    # 3 is enough for most personal-KB questions; multi-hop rarely benefits past ~3.
    MAX_LOOP_ITERATIONS: int = 3
    CHAT_HISTORY_MAX_MESSAGES: int = 24

    # ── Benchmark harness (tests/benchmark); every one off by default ────────
    # Short extracted answers + the HotPotQA/MuSiQue reasoning rules.
    BENCHMARK_MODE: bool = False
    # The date query analysis treats as today. Its prompt carries the date, so without this a
    # rerun on another day misses the call cache and regenerates. None = the real date.
    BENCHMARK_TODAY: str | None = None
    # Experiment cache: every model call keyed by provider, model, exact messages and generation
    # parameters; an unchanged call is replayed from disk. Unset = off, which is the app's behaviour.
    LLM_CALL_CACHE_DIR: str | None = None

    # Local runtime (llama.cpp). Edited in Settings → Local runtime and saved to
    # DATA_DIR/runtime_config.json; applied on the next model load.
    LLAMA_N_CTX: int = 16384
    LLAMA_MAX_TOKENS: int | None = None  # None = whatever context is left
    LLAMA_SWA_FULL: bool = True  # full-size cache on sliding-window layers
    LLAMA_FLASH_ATTN: bool = False
    LLAMA_BACKEND: str = "auto"  # auto | metal | cuda | vulkan | cpu
    LLAMA_N_GPU_LAYERS: int | None = None  # None = backend default (-1 = all)
    LLAMA_N_THREADS: int | None = None
    LLAMA_REPEAT_PENALTY: float = 1.12
    LLAMA_PROMPT_RESERVE: int = 4096
    EMBED_N_CTX: int = 8192
    RERANK_N_CTX: int = 8192
    MODEL_IDLE_SECONDS: float = 300  # 0 = keep models loaded
    EXTRACTION_CHUNK_TOKENS: int | None = None  # None = learned per model
    # Long-document test switches (orb-testing-2), all off by default:
    # every extraction pass reads the whole document, outputs batched, document-first prompts (no chunking)
    EXTRACTION_WHOLE_DOCUMENT: bool = False
    # plain chunk-and-merge for every note over the chunk budget (no task split)
    EXTRACTION_CHUNKS_ONLY: bool = False
    # extraction server: per-slot context and slot count (None = LLAMA_N_CTX, slots by RAM)
    EXTRACTION_CTX: int | None = None
    EXTRACTION_SLOTS: int | None = None
    # extraction server: --swa-full, so later passes reuse the cached document (large memory on Gemma)
    EXTRACTION_SWA_FULL: bool = False
    # notes longer than this many tokens are summarized and only the summary is graphed (the attachment route)
    EXTRACTION_SUMMARY_OVER: int | None = None
    # Benchmark: pin the embedder / reranker (catalogue ids) instead of the RAM tier; serve embeddings from
    # llama-server (needed for EmbeddingGemma 2, whose architecture llama-cpp-python does not know);
    # keep only the first N dimensions of each vector (Matryoshka models).
    EMBED_MODEL_ID: str | None = None
    RERANK_MODEL_ID: str | None = None
    EMBEDDING_SERVER: bool = False
    EMBEDDING_TRUNCATE: int | None = None
    # An attachment whose extracted text is larger than this is parked until
    # the user picks: graph it, summarise it, or index it for search only.
    LARGE_ATTACHMENT_TOKENS: int = 20000

    QDRANT_HOST: str = "127.0.0.1"
    QDRANT_PORT: int = 6333
    QDRANT_API_KEY: str | None = None
    QDRANT_COLLECTION_NODE_CORES: str = "node_cores"
    QDRANT_COLLECTION_NODE_RELATIONSHIPS: str = "node_relationships"
    QDRANT_COLLECTION_NODE_ISOLATED_CONTEXTS: str = "node_isolated_contexts"

    # Meilisearch (keyword / BM25)
    MEILI_HOST: str = "127.0.0.1"
    MEILI_PORT: int = 7700
    MEILI_MASTER_KEY: str = "orb-dev-key"
    MEILI_INDEX_NAME: str = "orb_nodes"

    # Transcription is Phonon-2 (English only; see asr_engine for the
    # comparison with Qwen3-ASR it replaced). Its model and engine are fixed:
    # MLX on Apple Silicon, fermion's CPU engine elsewhere.
    # Speaker labels ("Speaker 1: …") on transcripts, via pyannote community-1
    # (on mps/cuda when there is one, else the CPU) over Phonon's word timings. Measured in the sibling local-transcription-service
    # project: on the CPU the default 1.0 s segmentation step runs at 1.8x
    # realtime and 2.0 s at 3.4x, while agreeing on 95.7% of speech; 3.0 s
    # merges two speakers into one, so stop at 2.0. On mps a 10-minute slice
    # took 40 s against 284 s on the CPU, with identical turns.
    ASR_SPEAKERS: bool = True
    ASR_DIARIZE_STEP: float = 2.0
    # None lets clustering decide; set when the speaker count is known.
    ASR_MAX_SPEAKERS: int | None = None
    MODEL_MARLIN_HF: str = "lunahr/Marlin-2B-ungated"
    MODEL_MARLIN_LOCAL: str = "marlin-2b"
    # Multimodal — loaded in-process (optional until first multimedia ingest).
    # Images are downscaled to this before any model (local or cloud) sees them.
    IMAGE_DESCRIBE_MAX_PIXELS: int = 1500000
    MODEL_RERANKER_LOCAL: str = "qwen3-reranker-0.6b"

    FIREFLY_BASE_URL: str | None = None
    FIREFLY_RUNTIME_FILE: str | None = None
    FIREFLY_API_TOKEN: str | None = None

    MODELS_PATH: str = "models"
    PDF_VISUAL_EXTRACTION_MAX_PAGES: int = 0
    PDF_VISUAL_RENDER_DPI: int = 144
    PDF_VISUAL_TEXT_THRESHOLD: int = 80

    OPENAI_MODEL: str | None = None
    GEMINI_MODEL: str | None = None
    ANTHROPIC_MODEL: str | None = None
    ANTHROPIC_EFFORT: str | None = None  # low | medium | high | xhigh | max; unset = the model's default
    ANTHROPIC_VIA_CLAUDE_CODE: bool = False  # Claude calls through `claude -p` on the signed-in subscription, not the API
    HUGGINGFACE_MODEL: str | None = None

    # Contributor Postgres only — leave unset for Orb desktop (SQLite).

    LOG_LEVEL: str = "INFO"
    MULTIMEDIA_CONCURRENCY: int = 1



settings = Settings()
settings.MODELS_PATH = settings.MODELS_DIR
