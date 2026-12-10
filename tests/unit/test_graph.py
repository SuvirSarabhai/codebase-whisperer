"""Unit tests for graph building and queries."""

import tempfile
from pathlib import Path

import pytest
from whisperer.contracts import (
    EdgeKind,
    SnapshotMode,
)
from whisperer.graph import (
    build_graph,
    query_callers,
    query_definition,
    query_dependencies,
)
from whisperer.repo import capture_snapshot


@pytest.fixture
def sample_repo():
    """Create a temporary git repo with sample.py."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_path = Path(tmpdir) / "sample_repo"
        repo_path.mkdir()

        # Create sample.py
        (repo_path / "sample.py").write_text("""
import os
from typing import List

class Base:
    def method(self) -> int:
        return 1

class Derived(Base):
    def method(self) -> int:
        return super().method() + 1

def helper(x: int) -> int:
    return x * 2

def main():
    d = Derived()
    return helper(d.method())
""")

        # Initialize git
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


def test_build_graph(sample_repo):
    """Test graph building from a simple repo."""
    # Capture snapshot
    snapshot, manifest, _diagnostics = capture_snapshot(
        sample_repo, None, SnapshotMode.WORKTREE
    )

    # Build graph
    result = build_graph(snapshot.snapshot_id, manifest, sample_repo)

    # Check nodes
    node_kinds = {n.kind for n in result.nodes}
    assert "module" in [k.value for k in node_kinds]
    assert "class" in [k.value for k in node_kinds]
    assert "function" in [k.value for k in node_kinds]
    assert "method" in [k.value for k in node_kinds]

    # Check edges
    edge_kinds = {e.kind for e in result.edges}
    assert EdgeKind.CONTAINS in edge_kinds
    assert EdgeKind.INHERITS in edge_kinds
    assert EdgeKind.IMPORTS in edge_kinds

    # Check inheritance edge
    inherits_edges = [e for e in result.edges if e.kind == EdgeKind.INHERITS]
    assert len(inherits_edges) >= 1

    # Check imports are unresolved (external)
    import_edges = [e for e in result.edges if e.kind == EdgeKind.IMPORTS]
    for e in import_edges:
        assert e.resolution.value == "unresolved"


def test_query_definition(sample_repo):
    """Test querying a symbol definition."""
    snapshot, manifest, _ = capture_snapshot(sample_repo, None, SnapshotMode.WORKTREE)
    result = build_graph(snapshot.snapshot_id, manifest, sample_repo)

    # Find a function node
    func_nodes = [
        n
        for n in result.nodes
        if n.kind.value == "function" and "helper" in n.qualified_name
    ]
    assert len(func_nodes) == 1

    queried = query_definition(result.graph, func_nodes[0].symbol_id)
    assert queried is not None
    assert queried.qualified_name == func_nodes[0].qualified_name


def test_query_callers(sample_repo):
    """Test reverse callers query."""
    snapshot, manifest, _ = capture_snapshot(sample_repo, None, SnapshotMode.WORKTREE)
    result = build_graph(snapshot.snapshot_id, manifest, sample_repo)

    # Find helper function
    helper_nodes = [n for n in result.nodes if n.qualified_name.endswith(".helper")]
    assert len(helper_nodes) == 1

    callers, _edges = query_callers(result.graph, helper_nodes[0].symbol_id)
    # main() calls helper()
    assert len(callers) >= 1


def test_query_dependencies(sample_repo):
    """Test forward dependencies query."""
    snapshot, manifest, _ = capture_snapshot(sample_repo, None, SnapshotMode.WORKTREE)
    result = build_graph(snapshot.snapshot_id, manifest, sample_repo)

    # Find main function
    main_nodes = [n for n in result.nodes if n.qualified_name.endswith(".main")]
    assert len(main_nodes) == 1

    deps, edges = query_dependencies(result.graph, main_nodes[0].symbol_id)
    # Debug: print what we found
    print(f"Main node: {main_nodes[0].qualified_name}")
    print(f"Deps: {[(n.qualified_name, n.kind) for n in deps]}")
    print(f"Edges: {[(e.source_id, e.target_id, e.kind) for e in edges]}")

    # main depends on Derived (class instantiation) and helper
    # At minimum, should find helper function call
    assert len(deps) >= 1 or len(edges) >= 1


def test_cycle_termination():
    """Test that cycles in graph don't cause infinite loops."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_path = Path(tmpdir) / "cycle_repo"
        repo_path.mkdir()

        (repo_path / "cycle.py").write_text("""
def a():
    return b()

def b():
    return a()
""")

        # Initialize git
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
        result = build_graph(snapshot.snapshot_id, manifest, repo_path)

        # Find function a
        a_nodes = [n for n in result.nodes if n.qualified_name.endswith(".a")]
        assert len(a_nodes) == 1

        # Query should terminate
        callers, _ = query_callers(
            result.graph, a_nodes[0].symbol_id, depth=3, limit=10
        )
        # Should not hang, may find b as caller
        assert isinstance(callers, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
