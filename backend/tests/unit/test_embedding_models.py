"""Embedder benchmark switches: EmbeddingGemma's task prompts, Matryoshka truncation, served embeddings."""

from app.core.config import settings
from app.services import embedding
from app.services.extraction_server import ExtractionServer


class _Echo:
    """Records what it was asked to embed; returns 768-dim vectors."""

    def __init__(self):
        self.seen = []

    def embed_query(self, text):
        self.seen.append(text)
        return [1.0] * 768

    def embed_documents(self, texts):
        self.seen.extend(texts)
        return [[1.0] * 768 for _ in texts]


def _service(monkeypatch, model):
    monkeypatch.setattr(settings, "EMBEDDING_MODEL", model)
    monkeypatch.setattr(settings, "LLM_CALL_CACHE_DIR", None)
    svc = embedding.EmbeddingService()
    svc.embeddings = _Echo()
    return svc


def test_gemma_gets_its_task_prompts(monkeypatch):
    svc = _service(monkeypatch, "embeddinggemma-2-q8")
    svc.embed_query("who wrote it?")
    svc.embed_documents(["a note"])
    assert svc.embeddings.seen == ["task: search result | query: who wrote it?", "title: none | text: a note"]


def test_qwen_keeps_its_instruction_and_bare_documents(monkeypatch):
    svc = _service(monkeypatch, "qwen3-embed-0.6b-q8")
    svc.embed_query("q")
    svc.embed_documents(["d"])
    assert svc.embeddings.seen[0].startswith("Instruct: ") and svc.embeddings.seen[1] == "d"


def test_truncation(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_TRUNCATE", 256)
    svc = _service(monkeypatch, "embeddinggemma-2-q8")
    assert len(svc.embed_query("q")) == 256
    assert [len(v) for v in svc.embed_documents(["a", "b"])] == [256, 256]


def test_server_switch_picks_the_served_embedder(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_SERVER", True)
    assert isinstance(embedding.EmbeddingService().embeddings, embedding._ServerEmbeddings)


def test_embedding_server_has_its_own_pid_file():
    assert ExtractionServer(embedding=True)._pid_file.name == "llama-server-embed.pid"
    assert ExtractionServer()._pid_file.name == "llama-server.pid"
