"""EXTRACTION_WHOLE_DOCUMENT: every pass reads the whole document, the document comes first, nothing is split."""

import asyncio
import importlib

import pytest

from tests.unit.test_task_split_extraction import FakeLLM

ia = importlib.import_module("app.workflows.agents.ingestion_agent")

ENTITIES = [{"name": f"E{i}", "type": "Thing"} for i in range(90)]
RELS = [{"source_name": "E0", "target_name": "E1", "relationship_type": "related_to", "natural_language": "x"},
        {"source_name": "E0", "target_name": "Nobody", "relationship_type": "related_to", "natural_language": "y"}]


def _run(llm, content):
    return asyncio.run(ia._extract_whole_document(llm, content, llm.ingestion_count_tokens, []))


def test_every_pass_starts_with_the_whole_document():
    doc = "Paragraph about E0 and E1.\n\n" * 400
    llm = FakeLLM(ENTITIES, RELS, {"E0": "zero"})
    result, calls = _run(llm, doc)
    # 1 entity call + ceil(90 / 40) relationship calls + ceil(90 / 100) context call
    assert calls == 1 + 3 + 1 == len(llm.prompts)
    assert all(p.startswith(f"DOCUMENT:\n{doc}") for p in llm.prompts)
    assert len(result.nodes) == 90 and result.title == "T"


def test_relationships_are_asked_per_batch_and_unknown_endpoints_dropped():
    llm = FakeLLM(ENTITIES, RELS, {})
    result, _ = _run(llm, "E0 and E1.")
    rel_prompts = [p for p in llm.prompts if "relationship extraction engine" in p]
    assert len(rel_prompts) == 3
    assert "- E0\n" in rel_prompts[0].split("source_name is one of:\n", 1)[1]
    assert "- E40\n" in rel_prompts[1].split("source_name is one of:\n", 1)[1]
    # The fake answers every batch the same; each batch keeps E0->E1, and E0->Nobody is dropped every time.
    assert all((r.source_name, r.target_name) == ("E0", "E1") for r in result.relationships)
    assert len(result.relationships) == 3


def test_a_document_that_does_not_fit_fails_instead_of_splitting(monkeypatch):
    monkeypatch.setattr(ia.settings, "EXTRACTION_CTX", None)
    llm = FakeLLM(ENTITIES, RELS, {}, context_tokens=2000)
    with pytest.raises(RuntimeError, match="does not fit|needs"):
        _run(llm, "word " * 8000)
    assert llm.prompts == []


def test_extraction_ctx_overrides_the_model_context(monkeypatch):
    monkeypatch.setattr(ia.settings, "EXTRACTION_CTX", 200_000)
    llm = FakeLLM(ENTITIES, RELS, {}, context_tokens=2000)
    _, calls = _run(llm, "word " * 8000)
    assert calls == 5


def test_no_entities_is_a_failure():
    llm = FakeLLM([], RELS, {})
    with pytest.raises(RuntimeError, match="no entities"):
        _run(llm, "text")
