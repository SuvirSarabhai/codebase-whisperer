"""Test candidate discovery."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from whisperer.contracts import (
    EdgeKind,
    Resolution,
    SymbolId,
)
from whisperer.graph.persistence import load_graph


@dataclass(frozen=True)
class TestCandidateResult:
    """Result of test candidate discovery."""

    candidates: list[dict]


def find_test_candidates(
    changed_symbol_ids: list[SymbolId],
    snapshot_id: str,
    storage_root: Path | None = None,
) -> TestCandidateResult:
    """Find test candidates related to changed symbols."""
    if storage_root is None:
        storage_root = Path(".whisperer")

    nodes, edges = load_graph(snapshot_id, storage_root)

    # Build node map
    node_map = {n.symbol_id: n for n in nodes}

    # Find test functions (functions with 'test' in name)
    test_nodes = [
        n for n in nodes if n.kind.value == "function" and "test" in n.qualified_name.lower()
    ]

    candidates = []

    for changed_id in changed_symbol_ids:
        changed_node = node_map.get(changed_id)
        if not changed_node:
            continue

        # Find direct callers that are tests
        for edge in edges:
            if (
                edge.kind == EdgeKind.CALLS
                and edge.resolution == Resolution.RESOLVED
                and edge.target_id == changed_id
            ):
                caller = node_map.get(edge.source_id)
                if (
                    caller
                    and caller.kind.value == "function"
                    and "test" in caller.qualified_name.lower()
                ):
                    candidates.append(
                        {
                            "changed_symbol": changed_id,
                            "changed_symbol_name": changed_node.qualified_name,
                            "test_symbol": caller.symbol_id,
                            "test_name": caller.qualified_name,
                            "test_path": caller.path,
                            "test_span": (caller.start_line, caller.end_line),
                            "call_span": edge.span,
                            "relationship": "direct_caller",
                        }
                    )

        # Find tests in same module
        for test_node in test_nodes:
            if test_node.path == changed_node.path and test_node.symbol_id != changed_id:
                candidates.append(
                    {
                        "changed_symbol": changed_id,
                        "changed_symbol_name": changed_node.qualified_name,
                        "test_symbol": test_node.symbol_id,
                        "test_name": test_node.qualified_name,
                        "test_path": test_node.path,
                        "test_span": (test_node.start_line, test_node.end_line),
                        "relationship": "same_module",
                    }
                )

        # Find tests that call dependencies of the changed symbol (one hop)
        # Get callers of things the changed symbol calls
        for edge in edges:
            if (
                edge.kind == EdgeKind.CALLS
                and edge.resolution == Resolution.RESOLVED
                and edge.source_id == changed_id
                and edge.target_id
            ):
                # This is something the changed symbol calls
                # Find tests that call it
                for edge2 in edges:
                    if (
                        edge2.kind == EdgeKind.CALLS
                        and edge2.resolution == Resolution.RESOLVED
                        and edge2.target_id == edge.target_id
                    ):
                        caller = node_map.get(edge2.source_id)
                        if (
                            caller
                            and caller.kind.value == "function"
                            and "test" in caller.qualified_name.lower()
                        ):
                            candidates.append(
                                {
                                    "changed_symbol": changed_id,
                                    "changed_symbol_name": changed_node.qualified_name,
                                    "test_symbol": caller.symbol_id,
                                    "test_name": caller.qualified_name,
                                    "test_path": caller.path,
                                    "test_span": (caller.start_line, caller.end_line),
                                    "call_span": edge2.span,
                                    "relationship": "shared_dependency",
                                    "shared_symbol": edge.target_id,
                                }
                            )

    # Deduplicate by test_symbol
    seen = set()
    unique_candidates = []
    for c in candidates:
        key = (c["changed_symbol"], c["test_symbol"])
        if key not in seen:
            seen.add(key)
            unique_candidates.append(c)

    return TestCandidateResult(candidates=unique_candidates)
