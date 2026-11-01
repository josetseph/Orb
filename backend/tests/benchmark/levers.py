"""Every lever a sweep may vary, declared once.

``stage`` is the earliest pipeline stage a lever affects. It decides what has to be rebuilt when
the lever changes: an ``extract`` or ``index`` lever needs its own index (with the model-call cache
an ``index`` lever reuses every extraction, so that rebuild takes minutes); a ``retrieve``, ``loop``
or ``answer`` lever runs against an index that already exists.

``how`` says how experiment.py applies it: ``set`` is a server setting (``--set NAME=value``),
``flag`` is one of its own options. ``default`` is the app's behaviour. ``values`` are suggestions.

Only settings this branch's app reads are levers; a lever naming a setting the app does not have would
silently change nothing.

Not levers yet: the prompts. They are the largest lever of all, but they live inline in
``llm.py`` and ``ingestion_agent.py``; varying them from a spec needs them in named files first.
"""

from __future__ import annotations

from dataclasses import dataclass

STAGES = ("extract", "index", "retrieve", "loop", "answer")
LOCAL_CHAT = ("gemma4-e2b-q4", "gemma4-e4b-q4", "gemma4-12b-q4", "gemma4-31b-q4", "qwen35-0.8b-q4", "qwen35-2b-q4",
              "qwen35-4b-q4", "qwen35-9b-q4", "qwen35-27b-q4", "qwen35-35b-a3b-q4", "qwen36-27b-q4", "qwen36-27b-q3",
              "qwen36-35b-a3b-q4", "qwen36-35b-a3b-q3")  # the app's model catalogue (model_catalog.CHAT_MODELS)


@dataclass(frozen=True)
class Lever:
    name: str
    stage: str
    how: str
    default: object
    values: tuple
    note: str


LEVERS = (
    Lever("ingestion_model", "extract", "flag", None, LOCAL_CHAT, "model that reads each note (on the extraction llama-server); the costliest stage"),
    Lever("EXTRACTION_MODEL", "extract", "set", "", ("", "chat"), "extraction model when no ingestion_model is pinned: \"\" = Gemma 4 12B when it fits, \"chat\" = the chat model"),
    Lever("LLAMA_FLASH_ATTN", "extract", "set", False, (False, True), "llama.cpp flash attention (extraction server and in-process)"),
    Lever("LLAMA_REPEAT_PENALTY", "extract", "set", 1.12, (1.0, 1.12), "llama.cpp repeat penalty (extraction server and in-process)"),
    Lever("LLAMA_SWA_FULL", "extract", "set", True, (True, False), "full-size cache on sliding-window layers (in-process runtime)"),
    Lever("LLAMA_N_THREADS", "extract", "set", None, (None, 4, 8), "llama.cpp CPU threads for the in-process runtime; None = its default"),
    Lever("EXTRACTION_CHUNK_TOKENS", "extract", "set", None, (1000, 2000, 4000), "note size above which extraction splits; unset = learned per model"),
    Lever("LARGE_ATTACHMENT_TOKENS", "extract", "set", 20000, (20000, 100000), "attachment text above which it is parked for the user to choose"),
    Lever("EXTRACTION_WHOLE_DOCUMENT", "extract", "set", False, (False, True), "every extraction pass reads the whole document; no chunking"),
    Lever("EXTRACTION_CHUNKS_ONLY", "extract", "set", False, (False, True), "chunk-and-merge every note over the chunk budget (no task split)"),
    Lever("EXTRACTION_CTX", "extract", "set", None, (32768, 81920), "extraction server context per slot; unset = LLAMA_N_CTX"),
    Lever("EXTRACTION_SLOTS", "extract", "set", None, (1, 2, 8), "extraction server slots; unset = by RAM"),
    Lever("EXTRACTION_SWA_FULL", "extract", "set", False, (False, True), "extraction server --swa-full: reuse a cached document across passes"),
    Lever("EXTRACTION_SUMMARY_OVER", "extract", "set", None, (20000,), "notes over this many tokens: graph a summary only (the attachment route)"),
    Lever("LLAMA_N_CTX", "extract", "set", 16384, (8192, 16384, 32768), "local context window (per extraction slot): memory against how much fits in one call"),
    Lever("EMBED_MODEL_ID", "index", "set", None, ("qwen3-embed-0.6b-q8", "qwen3-embed-4b-q4", "embeddinggemma-300m-q8", "embeddinggemma-2-q8"), "embedding model; changes vector dimensions"),
    Lever("EMBEDDING_SERVER", "index", "set", False, (False, True), "embeddings from llama-server instead of in-process (EmbeddingGemma 2 needs it)"),
    Lever("ANTHROPIC_VIA_CLAUDE_CODE", "index", "set", False, (False, True), "Claude calls through `claude -p` on the subscription; replies replay from the same cache as the API"),
    Lever("EMBED_N_CTX", "index", "set", 8192, (8192, 16384, 32768, 65536), "longest text the embedder takes in one piece (server context and batch)"),
    Lever("EMBEDDING_TRUNCATE", "index", "set", None, (256, 512), "keep the first N vector dimensions (Matryoshka embedders)"),
    Lever("RERANK_MODEL_ID", "retrieve", "set", None, ("qwen3-rerank-0.6b-q4", "qwen3-rerank-4b-q4", "qwen3-rerank-8b-q4"), "reranker model; unset = RAM tier"),
    Lever("communities", "index", "flag", False, (False, True), "build community summaries (one model call per cluster)"),
    Lever("RERANKER_TOP_K", "retrieve", "set", 10, (5, 10, 20), "candidates kept after reranking"),
    Lever("RERANKER_SCORE_THRESHOLD", "retrieve", "set", 0.05, (0.0, 0.05, 0.2), "rerank score below which a search result is dropped"),
    Lever("VECTOR_PRE_RERANK_THRESHOLD", "retrieve", "set", 0.45, (0.3, 0.45, 0.6), "vector similarity needed to become a candidate"),
    Lever("GRAPH_EXPAND_TOP_NEIGHBORS", "retrieve", "set", 10, (0, 5, 10, 20), "graph neighbours pulled in per result; 0 turns expansion off"),
    Lever("GRAPH_EXPAND_SCORE_THRESHOLD", "retrieve", "set", 0.0, (0.0, 0.1, 0.3), "score a result needs before its neighbours are expanded"),
    Lever("MAX_LOOP_ITERATIONS", "loop", "set", 3, (3, 5, 8), "model steps per question; searches = steps - 1"),
    Lever("chat_model", "loop", "flag", None, LOCAL_CHAT, "model that plans the searches and writes the answer"),
    Lever("provider", "loop", "flag", "local", ("local", "gemini", "openai", "anthropic", "openai_compat"), "where chat_model and ingestion_model run"),
)
BY_NAME = {lever.name: lever for lever in LEVERS}
