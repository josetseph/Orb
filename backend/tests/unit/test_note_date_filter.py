"""Orb's day / month filter against stored note timestamps (an exact match on a bare date never hit)."""

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from app.services.retrieval import note_date_filter


def _hits(flt) -> set[int]:
    client = QdrantClient(":memory:")
    client.create_collection("c", vectors_config=VectorParams(size=2, distance=Distance.COSINE))
    stamps = ["2023-05-20T02:21:00+00:00", "2023-05-20T23:59:00+00:00", "2023-05-21T00:00:00+00:00",
              "2023-04-30T12:00:00+00:00", "2023-12-31T10:00:00+00:00", "2024-01-01T00:00:00+00:00"]
    client.upsert("c", [PointStruct(id=i, vector=[1, 0], payload={"note_created_at": s}) for i, s in enumerate(stamps)])
    return {p.id for p in client.scroll("c", scroll_filter=flt, limit=100)[0]}


def test_day_matches_full_timestamps_of_that_day_only():
    assert _hits(note_date_filter("2023-05-20", None)) == {0, 1}


def test_month_matches_the_whole_month():
    assert _hits(note_date_filter(None, "2023-05")) == {0, 1, 2}


def test_december_rolls_into_the_next_year():
    assert _hits(note_date_filter(None, "2023-12")) == {4}
