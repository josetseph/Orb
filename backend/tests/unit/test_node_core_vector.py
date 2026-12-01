"""A node's whole-content vector is the mean of its context vectors: bounded however often it is mentioned."""

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams

from app.core.config import settings
from app.services.qdrant_service import QdrantService
from app.workflows.ingestion import _mean


def test_node_core_vector_is_mean_of_its_context_vectors(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_DIMENSIONS", 2)
    svc = QdrantService.__new__(QdrantService)
    svc._col_contexts = "ctx"
    svc._client, svc._retry_at = QdrantClient(":memory:"), 0.0
    svc._client.create_collection("ctx", vectors_config=VectorParams(size=2, distance=Distance.COSINE))
    monkeypatch.setattr(svc, "is_available", lambda: True)
    for i, vec in enumerate([[1.0, 0.0], [0.0, 1.0], [1.0, 0.0]] + [[0.6, 0.8]] * 300):  # > one scroll page
        assert svc.append_node_item(collection_name="ctx", node_id="hub", content=f"c{i}", vector=vec, note_id="n")
    svc.append_node_item(collection_name="ctx", node_id="other", content="x", vector=[0.0, 1.0], note_id="n")

    vectors = svc.context_vectors("hub")
    assert len(vectors) == 303
    mean = _mean(vectors)
    want = [(2 + 0.6 * 300) / 303, (1 + 0.8 * 300) / 303]
    assert all(abs(a - b) < 1e-4 for a, b in zip(mean, want))  # stored vectors are float32


def test_migration_rewrites_old_core_vectors_as_context_means(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_DIMENSIONS", 2)
    svc = QdrantService.__new__(QdrantService)
    svc._col_contexts, svc._col_cores = "ctx", "cores"
    svc._client, svc._retry_at = QdrantClient(":memory:"), 0.0
    for name in ("ctx", "cores"):
        svc._client.create_collection(name, vectors_config=VectorParams(size=2, distance=Distance.COSINE))
    monkeypatch.setattr(svc, "is_available", lambda: True)
    svc.upsert_node_core(node_id="a", name="A", node_type="thing", description_vector=[0.0, 1.0], description="old")
    svc.upsert_node_core(node_id="lonely", name="L", node_type="thing", description_vector=[0.0, 1.0])
    for vec in ([1.0, 0.0], [1.0, 0.0]):
        svc.append_node_item(collection_name="ctx", node_id="a", content=str(vec), vector=vec, note_id="n")

    assert svc.mean_core_vectors() == 1  # a node with no contexts keeps its name vector
    assert svc.mean_core_vectors() == 1  # safe to repeat
    cores = {p.payload["node_id"]: p.vector for p in svc._client.scroll("cores", with_vectors=True)[0]}
    assert [round(x, 4) for x in cores["a"]] == [1.0, 0.0]
    assert [round(x, 4) for x in cores["lonely"]] == [0.0, 1.0]
