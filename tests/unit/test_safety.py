"""Unit tests for safety rules."""

import hashlib
import tempfile
from pathlib import Path
from typing import Any

import pytest
from whisperer.contracts import (
    Edge,
    EdgeKind,
    FindingClassification,
    Node,
    NodeKind,
    RepoId,
    Resolution,
    SnapshotId,
    SnapshotMode,
    SymbolId,
)
from whisperer.graph import build_graph
from whisperer.repo import capture_snapshot
from whisperer.safety import (
    analyze_changes,
    check_s01_removed_symbol,
    check_s02_broken_import,
    check_s03_arg_mismatch,
    check_s04_test_removed,
    diff_symbols,
)


def _make_symbol_id(qualified_name: str, kind: NodeKind, path: str) -> SymbolId:
    """Create deterministic symbol ID matching the contract pattern."""
    content = f"{kind.value}:{qualified_name}:{path}"
    return f"sym_{hashlib.sha256(content.encode()).hexdigest()[:16]}"


def _make_snapshot_id() -> SnapshotId:
    return f"snap_{hashlib.sha256(b'test').hexdigest()[:16]}"


def _make_repo_id() -> RepoId:
    return f"repo_{hashlib.sha256(b'test').hexdigest()[:16]}"


def _make_node(
    qualified_name: str,
    kind: NodeKind = NodeKind.FUNCTION,
    path: str = "module.py",
    start: int = 1,
    end: int = 10,
    signature: dict[str, Any] | None = None,
    symbol_id: SymbolId | None = None,
    snapshot_id: SnapshotId | None = None,
) -> Node:
    if symbol_id is None:
        symbol_id = _make_symbol_id(qualified_name, kind, path)
    if snapshot_id is None:
        snapshot_id = _make_snapshot_id()
    return Node(
        snapshot_id=snapshot_id,
        symbol_id=symbol_id,
        kind=kind,
        qualified_name=qualified_name,
        path=path,
        start_line=start,
        end_line=end,
        signature=signature or {},
    )


def _make_edge(
    source_id: SymbolId,
    target_id: SymbolId | None,
    kind: EdgeKind,
    resolution: Resolution = Resolution.RESOLVED,
    path: str = "module.py",
    span: tuple[int, int] = (1, 1),
    reference: str | None = None,
    call_arguments: tuple[int, tuple[str, ...]] | None = None,
    snapshot_id: SnapshotId | None = None,
) -> Edge:
    import hashlib

    target_str = target_id or "unresolved"
    content = f"{source_id}:{target_str}:{kind.value}:{path}:{span[0]}:{span[1]}"
    edge_id = f"edge_{hashlib.sha256(content.encode()).hexdigest()[:16]}"
    if snapshot_id is None:
        snapshot_id = _make_snapshot_id()
    return Edge(
        edge_id=edge_id,
        snapshot_id=snapshot_id,
        source_id=source_id,
        target_id=target_id,
        kind=kind,
        resolution=resolution,
        path=path,
        span=span,
        reference=reference,
        call_arguments=call_arguments,
        reason="internal symbol missing"
        if resolution == Resolution.UNRESOLVED
        else None,
    )


class TestSymbolDiff:
    def test_added_removed(self):
        old = [_make_node("func_a")]
        new = [_make_node("func_b")]

        diff = diff_symbols(old, new)

        assert len(diff.added) == 1
        assert diff.added[0].qualified_name == "func_b"
        assert len(diff.removed) == 1
        assert diff.removed[0].qualified_name == "func_a"
        assert len(diff.modified) == 0
        assert len(diff.unchanged) == 0

    def test_unchanged(self):
        node = _make_node("func_a")
        old = [node]
        new = [node]

        diff = diff_symbols(old, new)

        assert len(diff.added) == 0
        assert len(diff.removed) == 0
        assert len(diff.modified) == 0
        assert len(diff.unchanged) == 1

    def test_modified(self):
        old_node = _make_node("func_a", signature={"args": []})
        new_node = _make_node("func_a", signature={"args": ["x"]})

        diff = diff_symbols([old_node], [new_node])

        assert len(diff.added) == 0
        assert len(diff.removed) == 0
        assert len(diff.modified) == 1
        assert diff.modified[0][0].qualified_name == "func_a"


class TestS01RemovedSymbol:
    def test_removed_with_surviving_reference(self):
        old_sym = _make_node("OldClass.old_method", kind=NodeKind.METHOD)
        new_sym = _make_node("OldClass.new_method", kind=NodeKind.METHOD)

        base_edges = [
            _make_edge(
                old_sym.symbol_id,
                old_sym.symbol_id,
                EdgeKind.CALLS,
                reference=old_sym.qualified_name,
            ),
        ]
        current_edges = [
            _make_edge(
                old_sym.symbol_id,
                None,
                EdgeKind.CALLS,
                Resolution.UNRESOLVED,
                reference=old_sym.qualified_name,
            ),
        ]

        findings = check_s01_removed_symbol(
            removed=[old_sym],
            base_edges=base_edges,
            current_edges=current_edges,
            base_nodes={old_sym.symbol_id: old_sym},
            current_nodes={new_sym.symbol_id: new_sym},
        )

        assert len(findings) == 1
        assert findings[0].rule_id == "S01"
        assert findings[0].classification == FindingClassification.CONFIRMED

    def test_removed_with_valid_replacement(self):
        old_sym = _make_node("OldClass.old_method", kind=NodeKind.METHOD)
        new_sym = _make_node("OldClass.new_method", kind=NodeKind.METHOD)

        base_edges = [
            _make_edge(
                old_sym.symbol_id,
                old_sym.symbol_id,
                EdgeKind.CALLS,
                reference=old_sym.qualified_name,
            ),
        ]
        current_edges = [
            _make_edge(new_sym.symbol_id, new_sym.symbol_id, EdgeKind.CALLS),
        ]

        findings = check_s01_removed_symbol(
            removed=[old_sym],
            base_edges=base_edges,
            current_edges=current_edges,
            base_nodes={old_sym.symbol_id: old_sym},
            current_nodes={new_sym.symbol_id: new_sym},
        )

        assert len(findings) == 0


class TestS02BrokenImport:
    def test_broken_import(self):
        old_sym = _make_node("module.ImportedClass", kind=NodeKind.CLASS)
        importer_sym = _make_node("module.importer", kind=NodeKind.FUNCTION)

        base_edges = [
            _make_edge(
                importer_sym.symbol_id,
                old_sym.symbol_id,
                EdgeKind.IMPORTS,
                reference=old_sym.qualified_name,
            ),
        ]
        current_edges = [
            _make_edge(
                importer_sym.symbol_id,
                None,
                EdgeKind.IMPORTS,
                resolution=Resolution.UNRESOLVED,
                reference=old_sym.qualified_name,
            ),
        ]

        findings = check_s02_broken_import(
            removed=[old_sym],
            base_edges=base_edges,
            current_edges=current_edges,
            current_nodes={},
        )

        assert len(findings) == 1
        assert findings[0].rule_id == "S02"
        assert findings[0].classification == FindingClassification.CONFIRMED


class TestS03ArgMismatch:
    def test_increased_required_args(self):
        # Create old node with old signature
        old_node = _make_node(
            "func", signature={"args": ["a", "b"], "defaults": [None]}
        )
        # Create new node with SAME qualified_name but new signature (will have same symbol_id)
        new_node = _make_node(
            "func", signature={"args": ["a", "b", "c"], "defaults": [None]}
        )

        caller_sym = _make_node("caller", kind=NodeKind.FUNCTION)
        base_edges = [
            _make_edge(
                caller_sym.symbol_id,
                old_node.symbol_id,
                EdgeKind.CALLS,
                reference="func",
                call_arguments=(1, ()),
            )
        ]
        current_edges = [
            _make_edge(
                caller_sym.symbol_id,
                old_node.symbol_id,
                EdgeKind.CALLS,
                reference="func",
                call_arguments=(1, ()),
            )
        ]  # Same target (same symbol_id)

        findings = check_s03_arg_mismatch(
            modified=[(old_node, new_node)],
            base_edges=base_edges,
            current_edges=current_edges,
            base_nodes={old_node.symbol_id: old_node},
            current_nodes={new_node.symbol_id: new_node},
        )

        assert len(findings) == 1
        assert findings[0].rule_id == "S03"


class TestS04TestRemoved:
    def test_test_function_removed(self):
        test_node = _make_node(
            "test_module.test_something", kind=NodeKind.FUNCTION, path="test_module.py"
        )
        caller_sym = _make_node(
            "test_module.other_test", kind=NodeKind.FUNCTION, path="test_module.py"
        )

        base_edges = [
            _make_edge(caller_sym.symbol_id, test_node.symbol_id, EdgeKind.CALLS)
        ]

        findings = check_s04_test_removed(removed=[test_node], base_edges=base_edges)

        assert len(findings) == 1
        assert findings[0].rule_id == "S04"
        assert findings[0].classification == FindingClassification.REVIEW

    def test_non_test_function_not_flagged(self):
        regular_node = _make_node(
            "module.regular_func", kind=NodeKind.FUNCTION, path="module.py"
        )

        findings = check_s04_test_removed(removed=[regular_node], base_edges=[])

        assert len(findings) == 0


class TestIntegration:
    def test_full_analysis_pipeline(self):
        """Test full analyze_changes with a real repo."""
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir) / "test_repo"
            repo_path.mkdir()

            # Base version
            (repo_path / "module.py").write_text("""
def calculate(x: int, y: int) -> int:
    return x + y

def process(data: list) -> list:
    return [calculate(x, 1) for x in data]
""")

            # Initialize git
            import subprocess

            subprocess.run(
                ["git", "init"], check=True, cwd=repo_path, capture_output=True
            )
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
                ["git", "commit", "-m", "base"],
                check=True,
                cwd=repo_path,
                capture_output=True,
            )

            # Capture base snapshot
            base_snap, base_manifest, _ = capture_snapshot(
                repo_path, None, SnapshotMode.BASE
            )
            base_graph_result = build_graph(
                base_snap.snapshot_id, base_manifest, repo_path
            )

            # Modify: change calculate signature
            (repo_path / "module.py").write_text("""
def calculate(x: int, y: int, z: int = 0) -> int:
    return x + y + z

def process(data: list) -> list:
    return [calculate(x, 1) for x in data]
""")

            # Capture current snapshot
            current_snap, current_manifest, _ = capture_snapshot(
                repo_path, None, SnapshotMode.WORKTREE
            )
            current_graph_result = build_graph(
                current_snap.snapshot_id, current_manifest, repo_path
            )

            # Analyze
            report = analyze_changes(
                repo_id=base_snap.repo_id,
                base_snapshot=base_snap,
                current_snapshot=current_snap,
                base_nodes=base_graph_result.nodes,
                current_nodes=current_graph_result.nodes,
                base_edges=base_graph_result.edges,
                current_edges=current_graph_result.edges,
                base_graph=base_graph_result.graph,
                current_graph=current_graph_result.graph,
            )

            assert report.report_id.startswith("report_")
            assert len(report.changed_symbols) > 0
            # Should detect modified calculate method
            modified = [c for c in report.changed_symbols if c["change"] == "modified"]
            assert len(modified) > 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
