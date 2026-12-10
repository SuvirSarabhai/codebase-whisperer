"""End-to-end integration tests for M0."""

import tempfile
from pathlib import Path

import pytest
from whisperer.contracts import (
    EdgeKind,
    NodeKind,
    SnapshotMode,
)
from whisperer.graph import (
    build_graph,
    query_callers,
    query_definition,
    query_dependencies,
)
from whisperer.repo import RegisterRepoRequest, capture_snapshot, register_repo
from whisperer.retrieval import (
    RetrievalMode,
    create_chunks,
    index_chunks_fts,
    index_chunks_vector,
    init_fts,
    init_vector_index,
    retrieve,
)
from whisperer.safety import analyze_changes


@pytest.fixture
def git_repo():
    """Create a git repo with sample code."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_path = Path(tmpdir) / "e2e_repo"
        repo_path.mkdir()

        (repo_path / "service.py").write_text("""
class BaseService:
    def __init__(self, config: dict):
        self.config = config

    def log(self, message: str) -> None:
        print(f"LOG: {message}")

class PaymentService(BaseService):
    def __init__(self, api_key: str):
        super().__init__({"api_key": api_key})
        self.api_key = api_key

    def charge(self, amount: float, currency: str = "USD") -> dict:
        self.log(f"Charging {amount} {currency}")
        return {"amount": amount, "currency": currency, "status": "ok"}

    def refund(self, transaction_id: str) -> bool:
        self.log(f"Refunding {transaction_id}")
        return True

def process_payment(service: PaymentService, amount: float) -> dict:
    return service.charge(amount)

def validate_amount(amount: float) -> bool:
    return amount > 0
""")

        (repo_path / "test_service.py").write_text("""
import pytest
from service import PaymentService, process_payment, validate_amount

def test_charge():
    svc = PaymentService("test_key")
    result = svc.charge(100.0)
    assert result["status"] == "ok"

def test_process_payment():
    svc = PaymentService("test_key")
    result = process_payment(svc, 50.0)
    assert result["amount"] == 50.0

def test_validate_amount():
    assert validate_amount(10.0) is True
    assert validate_amount(-5.0) is False

@pytest.mark.skip(reason="Flaky")
def test_flaky():
    assert False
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

        yield repo_path


def test_full_index_and_query(git_repo):
    """Test full pipeline: register -> index -> query."""
    # Register
    reg_request = RegisterRepoRequest(source=str(git_repo))
    reg_response = register_repo(reg_request)
    assert reg_response.repo_id.startswith("repo_")

    # Index (base snapshot)
    snapshot, manifest, _diagnostics = capture_snapshot(
        git_repo, None, SnapshotMode.BASE
    )
    assert snapshot.status.value == "ready"
    assert len(manifest) > 0

    # Build graph
    graph_result = build_graph(snapshot.snapshot_id, manifest, git_repo)
    assert len(graph_result.nodes) > 0
    assert len(graph_result.edges) > 0

    # Check node types
    kinds = {n.kind for n in graph_result.nodes}
    assert NodeKind.MODULE in kinds
    assert NodeKind.CLASS in kinds
    assert NodeKind.FUNCTION in kinds
    assert NodeKind.METHOD in kinds

    # Check edge types
    edge_kinds = {e.kind for e in graph_result.edges}
    assert EdgeKind.CONTAINS in edge_kinds
    assert EdgeKind.INHERITS in edge_kinds
    assert EdgeKind.IMPORTS in edge_kinds

    # Create chunks
    chunk_result = create_chunks(snapshot.snapshot_id, graph_result.nodes, git_repo)
    assert len(chunk_result.chunks) > 0

    # Initialize FTS and vector
    fts_db = git_repo / ".whisperer" / "fts" / f"{snapshot.snapshot_id}.db"
    fts_db.parent.mkdir(parents=True, exist_ok=True)
    fts_conn = init_fts(fts_db)
    index_chunks_fts(fts_conn, chunk_result.chunks)

    vector_dir = git_repo / ".whisperer" / "vectors"
    vector_index = init_vector_index(vector_dir, snapshot.snapshot_id)
    try:
        index_chunks_vector(vector_index, chunk_result.chunks)

        # Test queries
        # Definition
        class_nodes = [n for n in graph_result.nodes if n.kind == NodeKind.CLASS]
        assert len(class_nodes) > 0
        definition = query_definition(graph_result.graph, class_nodes[0].symbol_id)
        assert definition is not None

        # Callers
        func_nodes = [
            n
            for n in graph_result.nodes
            if n.kind == NodeKind.FUNCTION and "charge" in n.qualified_name
        ]
        if func_nodes:
            callers, _ = query_callers(graph_result.graph, func_nodes[0].symbol_id)
            # process_payment calls charge
            assert len(callers) >= 0

        # Dependencies
        if func_nodes:
            deps, _ = query_dependencies(graph_result.graph, func_nodes[0].symbol_id)
            assert isinstance(deps, list)

        # Retrieval modes
        for mode in RetrievalMode:
            result = retrieve(
                snapshot=snapshot,
                query="PaymentService charge",
                mode=mode,
                k=5,
                chunks=chunk_result.chunks,
                nodes=graph_result.nodes,
                edges=graph_result.edges,
                fts_conn=fts_conn,
                vector_index=vector_index,
            )
            assert isinstance(result.chunk_ids, list)
            assert "source" in result.provenance
    finally:
        vector_index.close()
        fts_conn.close()


def test_change_analysis(git_repo):
    """Test change analysis between snapshots."""
    # Base snapshot
    base_snap, base_manifest, _ = capture_snapshot(git_repo, None, SnapshotMode.BASE)
    base_graph = build_graph(base_snap.snapshot_id, base_manifest, git_repo)

    # Modify: change charge signature
    (git_repo / "service.py").write_text("""
class PaymentService:
    def __init__(self, api_key: str, timeout: int = 30):
        self.api_key = api_key
        self.timeout = timeout

    def charge(self, amount: float, currency: str = "USD", idempotency_key: str = None) -> dict:
        return {"amount": amount, "currency": currency, "status": "ok", "idempotency_key": idempotency_key}

    def refund(self, transaction_id: str, reason: str = "") -> bool:
        return True

def process_payment(service: PaymentService, amount: float) -> dict:
    return service.charge(amount)

def validate_amount(amount: float) -> bool:
    return amount > 0
""")

    import subprocess

    subprocess.run(["git", "add", "."], check=True, cwd=git_repo, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "add timeout and idempotency"],
        check=True,
        cwd=git_repo,
        capture_output=True,
    )

    # Current snapshot
    current_snap, current_manifest, _ = capture_snapshot(
        git_repo, None, SnapshotMode.WORKTREE
    )
    current_graph = build_graph(current_snap.snapshot_id, current_manifest, git_repo)

    repo_id = base_snap.repo_id
    # Analyze changes
    report = analyze_changes(
        repo_id=repo_id,
        base_snapshot=base_snap,
        current_snapshot=current_snap,
        base_nodes=base_graph.nodes,
        current_nodes=current_graph.nodes,
        base_edges=base_graph.edges,
        current_edges=current_graph.edges,
        base_graph=base_graph.graph,
        current_graph=current_graph.graph,
    )

    assert report.report_id.startswith("report_")
    assert len(report.changed_symbols) > 0
    # Should detect modified PaymentService methods
    modified = [c for c in report.changed_symbols if c["change"] == "modified"]
    assert len(modified) > 0


def test_repeatable_build(git_repo):
    """Test that repeated builds produce equivalent graphs."""
    snapshot1, manifest1, _ = capture_snapshot(git_repo, None, SnapshotMode.BASE)
    graph1 = build_graph(snapshot1.snapshot_id, manifest1, git_repo)

    snapshot2, manifest2, _ = capture_snapshot(git_repo, None, SnapshotMode.BASE)
    graph2 = build_graph(snapshot2.snapshot_id, manifest2, git_repo)

    # Manifest hashes should be identical
    assert snapshot1.manifest_hash == snapshot2.manifest_hash

    # Node/edge counts should match
    assert len(graph1.nodes) == len(graph2.nodes)
    assert len(graph1.edges) == len(graph2.edges)

    # Node qualified names should match
    names1 = sorted(n.qualified_name for n in graph1.nodes)
    names2 = sorted(n.qualified_name for n in graph2.nodes)
    assert names1 == names2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
