"""Benchmark-only routes: what configuration is live, and answer from frozen evidence."""

from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import get_kb
from app.core.config import settings
from app.services import stage_clock, trace
from app.services.ai_gate import require_ai
from app.services.kb_registry import KBContext
from app.services.llm import extraction_server_fingerprint
from app.services.local_models import load_manifest

router = APIRouter()

# The knobs an experiment is likely to vary; recorded with every result file.
KNOBS = (
    "BENCHMARK_MODE",
    "BENCHMARK_TODAY",
    "MAX_LOOP_ITERATIONS",
    "EXTRACTION_MODEL",
    "EXTRACTION_CHUNK_TOKENS",
    "LARGE_ATTACHMENT_TOKENS",
    "LLAMA_FLASH_ATTN",
    "LLAMA_N_CTX",
    "LLAMA_SWA_FULL",
    "LLAMA_REPEAT_PENALTY",
    "LLAMA_N_THREADS",
    "MODEL_IDLE_SECONDS",
    "RERANKER_TOP_K",
    "RERANKER_SCORE_THRESHOLD",
    "VECTOR_PRE_RERANK_THRESHOLD",
    "GRAPH_EXPAND_TOP_NEIGHBORS",
    "GRAPH_EXPAND_SCORE_THRESHOLD",
    "LLM_PROVIDER",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_EFFORT",
    "LLM_BASE_URL",
    "EMBEDDING_PROVIDER",
    "EMBEDDING_MODEL",
    "MODEL_RERANKER_LOCAL",
    "EMBED_MODEL_ID",
    "RERANK_MODEL_ID",
    "EMBEDDING_SERVER",
    "EMBEDDING_TRUNCATE",
)


@router.get("/api/v1/benchmark/config")
async def benchmark_config(kb: KBContext = Depends(get_kb)):
    """The models and retrieval knobs this server is running with."""
    llm = kb.llm
    return {
        "chat_model": llm.get_chat_model(),
        "ingestion_model": llm.get_ingestion_model(),
        # embed / rerank ids decide whether a snapshot's vectors are still valid
        "selection": load_manifest().get("selection") or {},
        "knobs": {k: getattr(settings, k, None) for k in KNOBS},
        "extraction_server": extraction_server_fingerprint(),
    }


class TodayInput(BaseModel):
    today: str | None = None  # "YYYY-MM-DD"; None = the real date


@router.post("/api/v1/benchmark/today")
async def set_benchmark_today(body: TodayInput):
    """The date the next question is asked on: query analysis resolves "last week" against it. LongMemEval asks
    each question on its own date; the runner sets it before each one and asks one question at a time."""
    settings.BENCHMARK_TODAY = body.today
    return {"today": settings.BENCHMARK_TODAY}


@router.get("/api/v1/benchmark/idle")
async def benchmark_idle(kb: KBContext = Depends(get_kb)):
    """True once ingestion and any requested graph rebuild have drained: safe to evaluate or snapshot."""
    status = kb.get_ingestion_workflow().get_maintenance_status()
    busy = (
        status["ingestion"]["active"]
        or status["community_detection"]["running"]
        or status["temporal_digests"]["running"]
        or status["passages"]["running"]
    )
    return {"idle": not busy, "status": status}


class RetrieveInput(BaseModel):
    query: str = Field(min_length=1)


@router.post("/api/v1/benchmark/retrieve")
async def retrieve(body: RetrieveInput, kb: KBContext = Depends(get_kb)):
    """One search-and-expand for one query, exactly as the research loop runs it, with no answering model.

    Returns the trace (every reranked candidate with its score, before any cut) and ``context_notes``:
    the notes linked to the docs the research loop would hand the model for this query, after the cut.
    Retrieval levers can be judged against the gold notes in the time one full question takes.
    """
    require_ai(kb)
    kb.get_chat_workflow()  # builds the KB's lazily created services
    events = trace.start()
    clock = stage_clock.start()  # seconds in query analysis (llm), embedding and reranking
    started = time.perf_counter()
    analysis = await asyncio.to_thread(kb.llm.analyze_query, body.query)
    selected, expanded = await kb.retrieval_service.search_with_expansion(
        body.query, analysis.get("question_attribute") or None, set()
    )
    context_notes = list(dict.fromkeys(
        n if isinstance(n, str) else n.get("id") for d in selected + expanded for n in d.get("linked_notes", [])
    ))
    return {"trace": events, "context_notes": context_notes, "seconds": round(time.perf_counter() - started, 2),
            "stages": {k: round(v, 3) for k, v in clock.items()}}


class SynthesizeInput(BaseModel):
    question: str = Field(min_length=1)
    # Context docs exactly as a chat response returned them (``text`` is what the model reads).
    docs: list[dict]


@router.post("/api/v1/benchmark/synthesize")
async def synthesize(body: SynthesizeInput, kb: KBContext = Depends(get_kb)):
    """One reasoning step over fixed evidence: isolates the answering model from retrieval."""
    require_ai(kb)
    started = time.perf_counter()
    result = await kb.llm.iterative_step(
        original_question=body.question,
        accumulated_steps=[],
        search_query=body.question,
        docs=body.docs,
    )
    return {
        "answer": result.get("final_answer") or result.get("full_answer") or "",
        "can_answer": bool(result.get("can_answer")),
        "seconds": round(time.perf_counter() - started, 2),
    }
