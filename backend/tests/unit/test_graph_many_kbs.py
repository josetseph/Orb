"""Many knowledge bases in one process: each opens its own Kuzu database (the default reservation stopped at 15)."""

from app.services.graph import GraphService


def test_forty_graphs_open_at_once(tmp_path):
    graphs = [GraphService(str(tmp_path / f"kb{i}" / "kuzu_graph"), qdrant=object()) for i in range(40)]
    assert len(graphs) == 40
