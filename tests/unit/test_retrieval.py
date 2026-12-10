"""Unit tests for retrieval (FTS, vector, fusion, graph expansion)."""

import tempfile
from pathlib import Path

import pytest
from whisperer.contracts import (
    RetrievalMode,
    SnapshotMode,
)
from whisperer.graph import build_graph
from whisperer.repo import capture_snapshot
from whisperer.retrieval import (
    create_chunks,
    graph_expand,
    index_chunks_fts,
    index_chunks_vector,
    init_fts,
    init_vector_index,
    retrieve,
    rrf_fuse,
    search_fts,
    search_vector,
)


@pytest.fixture
def sample_snapshot():
    """Create a snapshot with sample code."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_path = Path(tmpdir) / "sample_repo"
        repo_path.mkdir()

        (repo_path / "sample.py").write_text("""
import os

def calculate_total(base: int, tax: float = 0.1) -> float:
    '''Calculate total with tax.'''
    return base * (1 + tax)

def process_order(items: list) -> dict:
    '''Process an order.'''
    total = sum(items)
    return {'total': total, 'with_tax': calculate_total(total)}

class OrderService:
    def __init__(self):
        self.orders = []

    def add_order(self, items: list):
        result = process_order(items)
        self.orders.append(result)
        return result
""")

        import subprocess

        subprocess.run(["git", "init"], check=True, cwd=repo_path, capture_output=True)
        subprocess.run(
            ["git", "config", "user.email", "test@test.com"],
            check=True,
            cwd=repo_path,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Test"],
            check=True,
            cwd=repo_path,
            capture_output=True,
        )
        subprocess.run(
            ["git", "add", "."], check=True, cwd=repo_path, capture_output=True
        )
        subprocess.run(
            ["git", "commit", "-m", "initial"],
            check=True,
            cwd=repo_path,
            capture_output=True,
        )

        snapshot, manifest, _ = capture_snapshot(repo_path, None, SnapshotMode.WORKTREE)
        graph_result = build_graph(snapshot.snapshot_id, manifest, repo_path)
        chunk_result = create_chunks(
            snapshot.snapshot_id, graph_result.nodes, repo_path
        )

        # FTS
        fts_db = Path(tmpdir) / "fts.db"
        fts_conn = init_fts(fts_db)
        index_chunks_fts(fts_conn, chunk_result.chunks)

        # Vector
        vector_dir = Path(tmpdir) / "vectors"
        vector_index = init_vector_index(vector_dir, snapshot.snapshot_id)
        index_chunks_vector(vector_index, chunk_result.chunks)

        try:
            yield {
                "snapshot": snapshot,
                "nodes": graph_result.nodes,
                "edges": graph_result.edges,
                "chunks": chunk_result.chunks,
                "graph": graph_result.graph,
                "fts_conn": fts_conn,
                "vector_index": vector_index,
                "repo_path": repo_path,
            }
        finally:
            vector_index.close()
            fts_conn.close()


class TestChunking:
    def test_create_chunks(self, sample_snapshot):
        chunks = sample_snapshot["chunks"]
        assert len(chunks) > 0
        for chunk in chunks:
            assert chunk.chunk_id.startswith("chunk_")
            assert chunk.snapshot_id == sample_snapshot["snapshot"].snapshot_id
            assert chunk.path == "sample.py"
            assert chunk.start_line <= chunk.end_line


class TestFTSSearch:
    def test_keyword_search(self, sample_snapshot):
        results = search_fts(
            sample_snapshot["fts_conn"],
            sample_snapshot["snapshot"].snapshot_id,
            "calculate_total",
            k=5,
        )
        assert len(results) > 0
        for chunk_id, score in results:
            assert chunk_id.startswith("chunk_")
            # BM25 rank in FTS5: lower (more negative) is better
            assert score <= 0

    def test_no_results(self, sample_snapshot):
        results = search_fts(
            sample_snapshot["fts_conn"],
            sample_snapshot["snapshot"].snapshot_id,
            "nonexistent_function_xyz",
            k=5,
        )
        assert len(results) == 0


class TestVectorSearch:
    def test_semantic_search(self, sample_snapshot):
        results = search_vector(
            sample_snapshot["vector_index"],
            sample_snapshot["snapshot"].snapshot_id,
            "calculate tax",
            k=5,
        )
        assert len(results) > 0
        for chunk_id, score in results:
            assert chunk_id.startswith("chunk_")
            # Score is distance, lower is better
            assert score >= 0


class TestRRFusion:
    def test_fuse_both(self):
        kw = [("chunk_1", 1.0), ("chunk_2", 0.8), ("chunk_3", 0.6)]
        vec = [("chunk_2", 0.9), ("chunk_4", 0.7), ("chunk_5", 0.5)]

        fused = rrf_fuse(kw, vec)

        # chunk_2 appears in both, should rank higher
        assert fused[0][0] == "chunk_2"

    def test_fuse_one_empty(self):
        kw = [("chunk_1", 1.0)]
        vec = []

        fused = rrf_fuse(kw, vec)
        assert len(fused) == 1
        assert fused[0][0] == "chunk_1"


class TestGraphExpansion:
    def test_expand_from_seeds(self, sample_snapshot):
        chunks = sample_snapshot["chunks"]
        nodes = sample_snapshot["nodes"]
        edges = sample_snapshot["edges"]

        # Pick a seed chunk
        seed = chunks[0].chunk_id
        expanded = graph_expand([seed], chunks, nodes, edges)

        assert seed in expanded
        # Should expand to related chunks via edges
        # (depends on actual graph structure)


class TestUnifiedRetrieval:
    def test_keyword_mode(self, sample_snapshot):
        data = sample_snapshot
        result = retrieve(
            snapshot=data["snapshot"],
            query="calculate_total",
            mode=RetrievalMode.KEYWORD,
            k=5,
            chunks=data["chunks"],
            nodes=data["nodes"],
            edges=data["edges"],
            fts_conn=data["fts_conn"],
            vector_index=data["vector_index"],
        )
        assert len(result.chunk_ids) > 0
        assert result.provenance["source"] == "fts"

    def test_vector_mode(self, sample_snapshot):
        data = sample_snapshot
        result = retrieve(
            snapshot=data["snapshot"],
            query="tax calculation",
            mode=RetrievalMode.VECTOR,
            k=5,
            chunks=data["chunks"],
            nodes=data["nodes"],
            edges=data["edges"],
            fts_conn=data["fts_conn"],
            vector_index=data["vector_index"],
        )
        assert len(result.chunk_ids) > 0
        assert result.provenance["source"] == "vector"

    def test_hybrid_mode(self, sample_snapshot):
        data = sample_snapshot
        result = retrieve(
            snapshot=data["snapshot"],
            query="calculate_total",
            mode=RetrievalMode.HYBRID,
            k=5,
            chunks=data["chunks"],
            nodes=data["nodes"],
            edges=data["edges"],
            fts_conn=data["fts_conn"],
            vector_index=data["vector_index"],
        )
        assert len(result.chunk_ids) > 0
        assert result.provenance["source"] == "rrf"

    def test_graph_mode(self, sample_snapshot):
        data = sample_snapshot
        result = retrieve(
            snapshot=data["snapshot"],
            query="calculate_total",
            mode=RetrievalMode.GRAPH,
            k=5,
            chunks=data["chunks"],
            nodes=data["nodes"],
            edges=data["edges"],
            fts_conn=data["fts_conn"],
            vector_index=data["vector_index"],
        )
        assert len(result.chunk_ids) > 0
        assert result.provenance["source"] == "graph"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
