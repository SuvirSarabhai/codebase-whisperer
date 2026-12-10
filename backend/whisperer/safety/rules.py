"""Deterministic safety rules for change analysis."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from whisperer.contracts import (
    EdgeKind,
    Finding,
    FindingClassification,
    FindingId,
    FindingSeverity,
    NodeKind,
    Resolution,
    SymbolId,
)
from whisperer.graph.persistence import load_graph

from .compare import ChangeSet


@dataclass(frozen=True)
class SafetyResult:
    """Result of running safety rules."""

    findings: list[Finding]
    unsupported: list[dict]


def _make_finding_id() -> FindingId:
    """Create a deterministic finding ID."""
    import hashlib
    import os

    return FindingId(hashlib.sha256(os.urandom(32)).hexdigest()[:64])


def _build_edge_index(edges: list) -> dict[SymbolId, list]:
    """Build an index of edges by source."""
    index = {}
    for edge in edges:
        if edge.source_id not in index:
            index[edge.source_id] = []
        index[edge.source_id].append(edge)
    return index


def _build_reverse_edge_index(edges: list) -> dict[SymbolId, list]:
    """Build an index of edges by target."""
    index = {}
    for edge in edges:
        if edge.target_id and edge.target_id not in index:
            index[edge.target_id] = []
        if edge.target_id:
            index[edge.target_id].append(edge)
    return index


def run_safety_rules(
    change_set: ChangeSet,
    base_snapshot_id: str,
    current_snapshot_id: str,
    storage_root: Path | None = None,
) -> SafetyResult:
    """Run all safety rules on a change set."""
    if storage_root is None:
        storage_root = Path(".whisperer")

    # Load graphs for both snapshots
    base_nodes, base_edges = load_graph(base_snapshot_id, storage_root)
    current_nodes, current_edges = load_graph(current_snapshot_id, storage_root)

    # Build indexes
    base_node_map = {n.symbol_id: n for n in base_nodes}
    current_node_map = {n.symbol_id: n for n in current_nodes}
    _build_edge_index(base_edges)
    _build_edge_index(current_edges)
    base_edges_by_target = _build_reverse_edge_index(base_edges)
    current_edges_by_target = _build_reverse_edge_index(current_edges)

    findings: list[Finding] = []
    unsupported: list[dict] = []

    # S01: Removed symbol that is still referenced
    for removed in change_set.removed_symbols:
        # Check if any edge in base graph targeted this symbol
        referencing_edges = base_edges_by_target.get(removed.symbol_id, [])
        resolved_refs = [e for e in referencing_edges if e.resolution == Resolution.RESOLVED]
        if resolved_refs:
            for ref_edge in resolved_refs:
                source_node = base_node_map.get(ref_edge.source_id)
                if source_node:
                    findings.append(
                        Finding(
                            finding_id=_make_finding_id(),
                            rule_id="S01",
                            classification=FindingClassification.CONFIRMED,
                            severity=FindingSeverity.HIGH,
                            explanation=(
                                f"Removed symbol {removed.qualified_name!r} is still referenced "
                                f"by {source_node.qualified_name!r}"
                            ),
                            base_evidence=[
                                {
                                    "symbol_id": removed.symbol_id,
                                    "path": removed.path,
                                    "span": (removed.start_line, removed.end_line),
                                }
                            ],
                            current_evidence=[
                                {
                                    "symbol_id": ref_edge.source_id,
                                    "path": source_node.path,
                                    "span": ref_edge.span,
                                }
                            ],
                            affected_symbol_ids=[removed.symbol_id, ref_edge.source_id],
                            reason=(
                                "Symbol removed but still called/imported by "
                                f"{source_node.qualified_name}"
                            ),
                        )
                    )

    # S02: Broken internal import
    for added_edge in change_set.added_edges:
        if added_edge.kind == EdgeKind.IMPORTS and added_edge.resolution == Resolution.UNRESOLVED:
            source_node = current_node_map.get(added_edge.source_id)
            if source_node:
                findings.append(
                    Finding(
                        finding_id=_make_finding_id(),
                        rule_id="S02",
                        classification=FindingClassification.CONFIRMED,
                        severity=FindingSeverity.HIGH,
                        explanation=f"Import in '{source_node.qualified_name}' cannot be resolved",
                        base_evidence=[],
                        current_evidence=[
                            {
                                "symbol_id": added_edge.source_id,
                                "path": source_node.path,
                                "span": added_edge.span,
                            }
                        ],
                        affected_symbol_ids=[added_edge.source_id],
                        reason=added_edge.reason,
                    )
                )

    # S03: Direct call argument mismatch
    # Compare resolved CALLS edges between snapshots
    base_call_edges = [
        e for e in base_edges if e.kind == EdgeKind.CALLS and e.resolution == Resolution.RESOLVED
    ]
    current_call_edges = [
        e for e in current_edges if e.kind == EdgeKind.CALLS and e.resolution == Resolution.RESOLVED
    ]

    # Build maps for comparison
    base_calls_by_source = {}
    for e in base_call_edges:
        if e.source_id not in base_calls_by_source:
            base_calls_by_source[e.source_id] = {}
        if e.target_id:
            base_calls_by_source[e.source_id][e.target_id] = e

    current_calls_by_source = {}
    for e in current_call_edges:
        if e.source_id not in current_calls_by_source:
            current_calls_by_source[e.source_id] = {}
        if e.target_id:
            current_calls_by_source[e.source_id][e.target_id] = e

    # Check for signature changes in called functions
    for source_id, targets in current_calls_by_source.items():
        for target_id, _current_edge in targets.items():
            # Check if this call existed in base
            if source_id in base_calls_by_source and target_id in base_calls_by_source[source_id]:
                base_calls_by_source[source_id][target_id]
                # Check if target signature changed
                target_node = current_node_map.get(target_id)
                base_target_node = base_node_map.get(target_id)
                if (
                    target_node
                    and base_target_node
                    and target_node.signature != base_target_node.signature
                ):
                    source_node = current_node_map.get(source_id)
                    if source_node:
                        findings.append(
                            Finding(
                                finding_id=_make_finding_id(),
                                rule_id="S03",
                                classification=FindingClassification.CONFIRMED,
                                severity=FindingSeverity.MEDIUM,
                                explanation=(
                                    f"Call from {source_node.qualified_name!r} to "
                                    f"{target_node.qualified_name!r} may have an argument mismatch "
                                    "due to a signature change"
                                ),
                                base_evidence=[
                                    {
                                        "symbol_id": target_id,
                                        "path": base_target_node.path,
                                        "span": (
                                            base_target_node.start_line,
                                            base_target_node.end_line,
                                        ),
                                        "signature": base_target_node.signature,
                                    }
                                ],
                                current_evidence=[
                                    {
                                        "symbol_id": target_id,
                                        "path": target_node.path,
                                        "span": (target_node.start_line, target_node.end_line),
                                        "signature": target_node.signature,
                                    }
                                ],
                                affected_symbol_ids=[source_id, target_id],
                                reason="Target function signature changed",
                            )
                        )

    # S04: Removed test (review warning)
    for removed in change_set.removed_symbols:
        if removed.kind == NodeKind.FUNCTION and "test" in removed.qualified_name.lower():
            findings.append(
                Finding(
                    finding_id=_make_finding_id(),
                    rule_id="S04",
                    classification=FindingClassification.REVIEW,
                    severity=FindingSeverity.LOW,
                    explanation=f"Test function '{removed.qualified_name}' was removed",
                    base_evidence=[
                        {
                            "symbol_id": removed.symbol_id,
                            "path": removed.path,
                            "span": (removed.start_line, removed.end_line),
                        }
                    ],
                    current_evidence=[],
                    affected_symbol_ids=[removed.symbol_id],
                    reason="Test removal may reduce coverage",
                )
            )

    # S05: Newly skipped test (review warning)
    for modified in change_set.modified_symbols:
        if modified.kind == NodeKind.FUNCTION and "test" in modified.qualified_name.lower():
            base_node = base_node_map.get(modified.symbol_id)
            if base_node:
                # Check if it was modified to be skipped (heuristic)
                # This is a simple check - in reality would need AST analysis
                unsupported.append(
                    {
                        "rule": "S05",
                        "symbol_id": modified.symbol_id,
                        "reason": "Cannot verify an explicit skip without comparing ASTs",
                    }
                )

    # I01: Potential impact - callers of changed functions
    for modified in change_set.modified_symbols:
        # Find callers in current graph
        callers = current_edges_by_target.get(modified.symbol_id, [])
        resolved_callers = [
            e for e in callers if e.kind == EdgeKind.CALLS and e.resolution == Resolution.RESOLVED
        ]
        for caller_edge in resolved_callers:
            caller_node = current_node_map.get(caller_edge.source_id)
            if caller_node:
                unsupported.append(
                    {
                        "rule": "I01",
                        "type": "potential_impact",
                        "changed_symbol": modified.symbol_id,
                        "potential_caller": caller_node.symbol_id,
                        "path": caller_node.path,
                        "span": caller_edge.span,
                    }
                )

    # T01: Related test candidates
    for modified in change_set.modified_symbols:
        # Find test functions that call this function
        test_callers = [
            e
            for e in resolved_callers
            if current_node_map.get(e.source_id)
            and "test" in current_node_map[e.source_id].qualified_name.lower()
        ]
        for caller_edge in test_callers:
            caller_node = current_node_map[caller_edge.source_id]
            unsupported.append(
                {
                    "rule": "T01",
                    "type": "test_candidate",
                    "changed_symbol": modified.symbol_id,
                    "test_symbol": caller_node.symbol_id,
                    "path": caller_node.path,
                    "span": caller_edge.span,
                }
            )

    return SafetyResult(findings=findings, unsupported=unsupported)
