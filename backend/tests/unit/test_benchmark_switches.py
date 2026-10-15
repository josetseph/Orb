"""Benchmark switches default to the app's behaviour and take effect when set."""

import asyncio

from app.core.config import settings
from app.services.llm import LLMService


def _prompt_for_one_step() -> str:
    svc = LLMService.__new__(LLMService)
    sent = []

    def step(prompt, *, json_mode=False):
        sent.append(prompt)
        return '{"reasoning": "", "finding": "x", "answer": "Paris", "next_query": null}', None

    svc._reason_step = step
    svc.get_chat_model = lambda: "m"
    asyncio.run(svc.iterative_step("Q?", [], "Q?", [{"text": "Paris is a city."}]))
    return sent[0]


def test_benchmark_mode_swaps_the_answer_rules(monkeypatch):
    assert settings.BENCHMARK_MODE is False and settings.BENCHMARK_TODAY is None and settings.LLM_CALL_CACHE_DIR is None
    general = _prompt_for_one_step()
    assert "complete, natural-language answer" in general and "EXACT EXTRACTION" not in general
    monkeypatch.setattr(settings, "BENCHMARK_MODE", True)
    bench = _prompt_for_one_step()
    assert "the specific fact the ORIGINAL QUESTION asks for" in bench and "EXACT EXTRACTION" in bench


def test_benchmark_today_is_the_date_query_analysis_sees(monkeypatch):
    svc = LLMService.__new__(LLMService)
    seen = []
    svc._analyze_query_cached = lambda query, today: seen.append(today) or {}
    monkeypatch.setattr(settings, "BENCHMARK_TODAY", "2026-10-01")
    svc.analyze_query("q")
    assert seen == ["2026-10-01"]
