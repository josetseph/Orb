"""The reranker is mandatory and its failure surfaces; expansion notes stay citable; runtime errors surface."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from app.core.config import settings
from app.services.retrieval import RetrievalService


def _cand(name: str, notes=None) -> dict:
    return {
        "text": name, "_rerank_text": name, "type": "entity_match",
        "original_obj": {"name": name}, "linked_notes": notes or [],
    }


@pytest.fixture()
def svc() -> RetrievalService:
    return RetrievalService.__new__(RetrievalService)


def _rank(svc, cands, rerank_result):
    with patch("app.services.reranker.reranker_service.rerank", AsyncMock(return_value=rerank_result)):
        return asyncio.run(svc._apply_reranker_logging("q", cands, top_n=2, score_threshold=0.05))


class TestRerankerMandatory:
    def test_no_scores_raises(self, svc):
        with pytest.raises(RuntimeError, match="no scores"):
            _rank(svc, [_cand("a"), _cand("b")], [])

    def test_missing_gguf_raises_through_service(self, svc, monkeypatch):
        from app.services import local_models

        monkeypatch.setattr(local_models, "reranker_gguf_path", lambda: None)
        with pytest.raises(RuntimeError, match="No reranker GGUF"):
            asyncio.run(svc._apply_reranker_logging("q", [_cand("a")], top_n=1))

    def test_model_scores_rank_and_threshold(self, svc):
        scores = [{"index": 0, "relevance_score": 0.01}, {"index": 1, "relevance_score": 0.9}, {"index": 2, "relevance_score": 0.5}]
        got = _rank(svc, [_cand("a"), _cand("b"), _cand("c")], scores)
        assert [c["text"] for c in got] == ["b", "c"]


class TestEntityScoredPerContext:
    """An entity's joined contexts have no length bound; each context is reranked on its own (2026-12-03)."""

    def test_each_context_is_one_reranker_input(self, svc):
        entity = {**_cand("privacy"), "_contexts": ["risk A.", "rule B.", "aside C."],
                  "original_obj": {"name": "privacy", "entity_type": "concept"}}
        rerank = AsyncMock(return_value=[{"index": i, "relevance_score": s} for i, s in enumerate([0.3, 0.9, 0.01, 0.5])])
        with patch("app.services.reranker.reranker_service.rerank", rerank):
            got = asyncio.run(svc._apply_reranker_logging("q", [entity, _cand("other")], top_n=2, score_threshold=0.05))
        assert rerank.call_args.args[1] == ["privacy is a concept. risk A.", "privacy is a concept. rule B.",
                                            "privacy is a concept. aside C.", "other"]
        top = got[0]
        assert top["rerank_score"] == 0.9 and top["text"] == "privacy is a concept. rule B. risk A."
        assert top["original_obj"]["summary"] == "rule B. risk A." and "_contexts" not in top

    def test_no_context_passing_keeps_the_best(self, svc):
        entity = {**_cand("x"), "_contexts": ["one.", "two."], "original_obj": {"name": "x"}}
        rerank = AsyncMock(return_value=[{"index": 0, "relevance_score": 0.01}, {"index": 1, "relevance_score": 0.02}])
        with patch("app.services.reranker.reranker_service.rerank", rerank):
            got = asyncio.run(svc._apply_reranker_logging("q", [entity], top_n=2, score_threshold=None))
        assert got[0]["rerank_score"] == 0.02 and got[0]["original_obj"]["summary"] == "two. one."


class TestNeighbourScoredPerContext:
    def test_each_neighbour_context_is_one_reranker_input(self, svc):
        svc._graph = type("G", (), {
            "get_related_nodes": lambda self, **kw: [{"name": "gdpr", "node_id": "n2", "entity_type": "law",
                                                      "relationship_path": ["governs"]}],
            "get_linked_evidence": lambda self, names, limit_per_node: [],
        })()
        svc._qdrant = type("Q", (), {
            "get_relationships_for_node_ids": lambda self, ids: [],
            "get_nodes_content_by_ids": lambda self, ids: {"n2": {"description": "long. joined.", "type": "law",
                                                                  "isolated_contexts": ["fines.", "consent."]}},
        })()
        root = {**_cand("privacy"), "original_obj": {"name": "privacy", "node_id": "n1", "entity_type": "concept",
                                                     "summary": "rule B."}}
        rerank = AsyncMock(return_value=[{"index": 0, "relevance_score": 0.01}, {"index": 1, "relevance_score": 0.7}])
        with patch("app.services.reranker.reranker_service.rerank", rerank):
            docs = asyncio.run(svc._expand_relevant_neighbors([root], "q", {"privacy"}))
        assert rerank.call_args.args[1] == ["privacy is a concept.\nprivacy governs gdpr.\ngdpr is a law. fines.",
                                            "privacy is a concept.\nprivacy governs gdpr.\ngdpr is a law. consent."]
        assert docs[0]["text"] == "privacy is a concept. rule B.\nprivacy governs gdpr.\ngdpr is a law. consent."
        # Reranked again as its one-context pairs, never as the whole doc.
        assert docs[0]["_units"] == ["privacy is a concept.\nprivacy governs gdpr.\ngdpr is a law. consent."]
        again = AsyncMock(return_value=[{"index": 0, "relevance_score": 0.4}])
        with patch("app.services.reranker.reranker_service.rerank", again):
            ranked = asyncio.run(svc._apply_reranker_logging("q", docs, top_n=2, score_threshold=0.05))
        assert again.call_args.args[1] == ["privacy is a concept.\nprivacy governs gdpr.\ngdpr is a law. consent."]
        assert ranked[0]["rerank_score"] == 0.4 and "_units" not in ranked[0]


def _run_loop(svc, expansion, step):
    llm = type("L", (), {})()
    llm.analyze_query = lambda q: {}
    llm.get_chat_model = lambda: "qwen35-9b-q4"
    llm.iterative_step = AsyncMock(side_effect=step)
    svc._llm_override = llm
    with patch.object(svc, "hybrid_search", AsyncMock(return_value=[_cand("origin", [{"id": "n1", "title": "T1"}])])), \
         patch.object(svc, "_expand_relevant_neighbors", AsyncMock(return_value=expansion)), \
         patch.object(svc, "_apply_reranker_logging", AsyncMock(side_effect=lambda q, c, **kw: c)), \
         patch.object(settings, "MAX_LOOP_ITERATIONS", 2):
        return asyncio.run(svc.retrieve_with_iterative_loop("q?"))


class TestIterativeLoop:
    def test_expansion_notes_fold_into_origin_doc(self, svc):
        expansion = [{**_cand("origin", [{"id": "n2", "title": "T2"}, {"id": "n1", "title": "T1"}]), "type": "graph_expansion"}]
        steps = [
            {"can_answer": False, "final_answer": None, "next_query": "sub", "reasoning": "", "full_answer": ""},
            {"can_answer": True, "final_answer": "42", "next_query": None, "reasoning": "r", "full_answer": "f", "thinking": None},
        ]
        answer, docs, _, answered = _run_loop(svc, expansion, steps)
        assert answer == "42" and answered and len(docs) == 1
        assert [n["id"] for n in docs[0]["linked_notes"]] == ["n1", "n2"]

    def test_running_out_returns_the_finding_as_unanswered(self, svc):
        steps = [
            {"can_answer": False, "final_answer": None, "next_query": "sub", "reasoning": "", "full_answer": "Emma Bull is a writer"},
            {"can_answer": False, "final_answer": None, "next_query": "sub2", "reasoning": "", "full_answer": ""},
        ]
        answer, _, _, answered = _run_loop(svc, [], steps)
        assert answer == "Emma Bull is a writer" and not answered

    def test_runtime_error_propagates(self, svc):
        with pytest.raises(RuntimeError, match="context window"):
            _run_loop(svc, [], RuntimeError("Prompt is ~9k tokens; context window is 8k"))



def test_vector_evidence_survives_a_keyword_hit_on_the_same_node():
    from app.services.retrieval import fold_vector_hits

    keyword_hit = {"name": "Handbook.docx"}  # a keyword hit carries no text
    found = {"handbook.docx"}
    fresh = fold_vector_hits(
        [keyword_hit],
        [{"name": "handbook.docx", "summary": "re-applied every 14 months"}, {"name": "tema harbour", "summary": "a port"}],
        found,
    )
    assert keyword_hit["summary"] == "re-applied every 14 months"
    assert [n["name"] for n in fresh] == ["tema harbour"] and fresh[0]["_source"] == "vector"
    assert found == {"handbook.docx", "tema harbour"}
