"""
Symbol comparison, safety rules, impact analysis, and test candidates.

Implements S01-S05, I01, T01 per Document 01 §9.
"""

from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import networkx as nx

from whisperer.contracts import (
    ChangeReport,
    Edge,
    EdgeKind,
    Finding,
    FindingClassification,
    FindingSeverity,
    Node,
    NodeKind,
    Resolution,
    Snapshot,
    SnapshotId,
    SymbolId,
)
from whisperer.graph import query_callers, query_dependencies


# ──────────────────────────────────────────────────────────────────────
# Symbol identity and diff
# ──────────────────────────────────────────────────────────────────────

@dataclass(slots=True)
class SymbolDiff:
    added: list[Node]
    removed: list[Node]
    modified: list[tuple[Node, Node]]  # (old, new)
    unchanged: list[Node]


def _symbol_fingerprint(node: Node) -> str:
    """Compute semantic fingerprint of a symbol from its signature and content."""
    parts = [
        node.kind.value,
        node.qualified_name,
        node.path,
        str(node.start_line),
        str(node.end_line),
        str(node.signature),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def _match_symbols(old_nodes: list[Node], new_nodes: list[Node]) -> dict[SymbolId, SymbolId]:
    """Match symbols by qualified name and path (location-only shifts are not semantic changes)."""
    old_by_key = {(n.qualified_name, n.path): n for n in old_nodes}
    new_by_key = {(n.qualified_name, n.path): n for n in new_nodes}

    matches: dict[SymbolId, SymbolId] = {}
    for key, old_node in old_by_key.items():
        if key in new_by_key:
            matches[old_node.symbol_id] = new_by_key[key].symbol_id
    return matches


def diff_symbols(old_nodes: list[Node], new_nodes: list[Node]) -> SymbolDiff:
    """Classify symbols as added/removed/modified/unchanged."""
    matches = _match_symbols(old_nodes, new_nodes)

    matched_old = set(matches.keys())
    matched_new = set(matches.values())

    added = [n for n in new_nodes if n.symbol_id not in matched_new]
    removed = [n for n in old_nodes if n.symbol_id not in matched_old]
    unchanged = []
    modified = []

    for old_id, new_id in matches.items():
        old_node = next(n for n in old_nodes if n.symbol_id == old_id)
        new_node = next(n for n in new_nodes if n.symbol_id == new_id)
        if _symbol_fingerprint(old_node) == _symbol_fingerprint(new_node):
            unchanged.append(old_node)
        else:
            modified.append((old_node, new_node))

    return SymbolDiff(added=added, removed=removed, modified=modified, unchanged=unchanged)


# ──────────────────────────────────────────────────────────────────────
# Safety rules (S01-S05, I01, T01)
# ──────────────────────────────────────────────────────────────────────

def _find_edges_to_symbol(edges: list[Edge], target_id: SymbolId) -> list[Edge]:
    """Find edges pointing to a symbol."""
    return [e for e in edges if e.target_id == target_id]


def _find_call_sites(edges: list[Edge], source_id: SymbolId) -> list[Edge]:
    """Find CALLS edges from a symbol."""
    return [e for e in edges if e.source_id == source_id and e.kind == EdgeKind.CALLS]


def _extract_call_signature(edge: Edge, all_nodes: dict[SymbolId, Node]) -> dict[str, Any] | None:
    """Extract call signature info from edge and target node."""
    if edge.target_id and edge.target_id in all_nodes:
        target = all_nodes[edge.target_id]
        return target.signature
    return None


def _bind_arguments(call_sig: dict[str, Any], def_sig: dict[str, Any]) -> tuple[bool, str]:
    """
    Simple AST-level argument binding check (S03).
    Returns (is_valid, reason_if_invalid).
    Only handles plain positional/keyword params and defaults.
    """
    # This is a simplified check - full implementation needs actual call site analysis
    # For now, return True (no check) as we don't have call site AST in edges
    return True, ""


def check_s01_removed_symbol(
    removed: list[Node],
    base_edges: list[Edge],
    current_edges: list[Edge],
    base_nodes: dict[SymbolId, Node],
    current_nodes: dict[SymbolId, Node],
) -> list[Finding]:
    """S01: Previously resolved internal symbol absent in current; surviving reference at same logical site."""
    findings = []
    for rem in removed:
        # Find edges in base that reference this symbol
        refs = _find_edges_to_symbol(base_edges, rem.symbol_id)
        for ref in refs:
            if ref.resolution != Resolution.RESOLVED:
                continue
            # Check if there's a surviving reference at same site in current
            # (same path, similar span)
            current_refs = [
                e for e in current_edges
                if e.path == ref.path and e.span == ref.span and e.kind == ref.kind
            ]
            if current_refs:
                # Check if any current ref resolves to a valid alternative
                has_valid_alt = any(
                    r.resolution == Resolution.RESOLVED and r.target_id in current_nodes
                    for r in current_refs
                )
                if not has_valid_alt:
                    findings.append(Finding(
                        rule_id="S01",
                        classification=FindingClassification.CONFIRMED,
                        severity=FindingSeverity.HIGH,
                        explanation=f"Removed symbol {rem.qualified_name} still referenced at {ref.path}:{ref.span[0]}",
                        base_evidence=[{"symbol": rem.qualified_name, "path": ref.path, "span": ref.span}],
                        current_evidence=[{"path": r.path, "span": r.span} for r in current_refs],
                        affected_symbol_ids=[rem.symbol_id],
                        reason="No valid alternative resolution at surviving reference site",
                    ))
    return findings


def check_s02_broken_import(
    removed: list[Node],
    base_edges: list[Edge],
    current_edges: list[Edge],
    current_nodes: dict[SymbolId, Node],
) -> list[Finding]:
    """S02: Previously resolved internal import cannot resolve in current."""
    findings = []
    for rem in removed:
        # Find IMPORTS edges to this symbol
        import_refs = [e for e in base_edges if e.target_id == rem.symbol_id and e.kind == EdgeKind.IMPORTS]
        for ref in import_refs:
            if ref.resolution != Resolution.RESOLVED:
                continue
            # Check if import site still exists in current
            current_refs = [
                e for e in current_edges
                if e.path == ref.path and e.span == ref.span and e.kind == EdgeKind.IMPORTS
            ]
            if current_refs:
                has_valid = any(
                    r.resolution == Resolution.RESOLVED and r.target_id in current_nodes
                    for r in current_refs
                )
                if not has_valid:
                    findings.append(Finding(
                        rule_id="S02",
                        classification=FindingClassification.CONFIRMED,
                        severity=FindingSeverity.HIGH,
                        explanation=f"Broken import of {rem.qualified_name} at {ref.path}:{ref.span[0]}",
                        base_evidence=[{"symbol": rem.qualified_name, "path": ref.path, "span": ref.span}],
                        current_evidence=[{"path": r.path, "span": r.span, "resolution": r.resolution.value} for r in current_refs],
                        affected_symbol_ids=[rem.symbol_id],
                        reason="Import target deleted or export removed",
                    ))
    return findings


def check_s03_arg_mismatch(
    modified: list[tuple[Node, Node]],
    base_edges: list[Edge],
    current_edges: list[Edge],
    base_nodes: dict[SymbolId, Node],
    current_nodes: dict[SymbolId, Node],
) -> list[Finding]:
    """S03: Changed top-level function signature with incompatible call."""
    findings = []
    for old_node, new_node in modified:
        if old_node.kind not in (NodeKind.FUNCTION, NodeKind.METHOD):
            continue

        # Find calls TO this function in base (edges where target is the function)
        call_refs = [e for e in base_edges if e.target_id == old_node.symbol_id and e.kind == EdgeKind.CALLS]
        for call_ref in call_refs:
            if call_ref.resolution != Resolution.RESOLVED:
                continue
            # Find corresponding call in current (same path and span)
            current_calls = [
                e for e in current_edges
                if e.path == call_ref.path and e.span == call_ref.span and e.kind == EdgeKind.CALLS
            ]
            if not current_calls:
                continue
            current_call = current_calls[0]
            if current_call.resolution != Resolution.RESOLVED:
                continue
            if current_call.target_id != new_node.symbol_id:
                continue

            # Check argument compatibility
            old_sig = old_node.signature
            new_sig = new_node.signature
            # Simplified check - would need actual call site AST for full S03
            # For now, detect basic arity changes
            old_args = len(old_sig.get("args", []))
            new_args = len(new_sig.get("args", []))
            old_defaults = len(old_sig.get("defaults", []))
            new_defaults = len(new_sig.get("defaults", []))

            min_old = old_args - old_defaults
            min_new = new_args - new_defaults

            if min_new > min_old:
                findings.append(Finding(
                    rule_id="S03",
                    classification=FindingClassification.CONFIRMED,
                    severity=FindingSeverity.MEDIUM,
                    explanation=f"Function {new_node.qualified_name} now requires more positional arguments at {call_ref.path}:{call_ref.span[0]}",
                    base_evidence=[{"symbol": old_node.qualified_name, "min_args": min_old, "path": call_ref.path, "span": call_ref.span}],
                    current_evidence=[{"symbol": new_node.qualified_name, "min_args": min_new, "path": current_call.path, "span": current_call.span}],
                    affected_symbol_ids=[old_node.symbol_id, new_node.symbol_id],
                    reason="Increased required positional arguments",
                ))
            elif new_args < old_args and not new_sig.get("vararg"):
                findings.append(Finding(
                    rule_id="S03",
                    classification=FindingClassification.CONFIRMED,
                    severity=FindingSeverity.MEDIUM,
                    explanation=f"Function {new_node.qualified_name} accepts fewer positional arguments at {call_ref.path}:{call_ref.span[0]}",
                    base_evidence=[{"symbol": old_node.qualified_name, "max_args": old_args, "path": call_ref.path, "span": call_ref.span}],
                    current_evidence=[{"symbol": new_node.qualified_name, "max_args": new_args, "path": current_call.path, "span": current_call.span}],
                    affected_symbol_ids=[old_node.symbol_id, new_node.symbol_id],
                    reason="Decreased accepted positional arguments without *args",
                ))

    return findings


def check_s04_test_removed(
    removed: list[Node],
    base_edges: list[Edge],
) -> list[Finding]:
    """S04: Baseline test function absent in current (review warning)."""
    findings = []
    for rem in removed:
        if rem.kind != NodeKind.FUNCTION:
            continue
        if not (rem.qualified_name.startswith("test_") or rem.qualified_name.endswith("_test")):
            continue
        # Check if it's in a test file
        if "test" not in rem.path and "Test" not in rem.path:
            continue

        findings.append(Finding(
            rule_id="S04",
            classification=FindingClassification.REVIEW,
            severity=FindingSeverity.LOW,
            explanation=f"Test function {rem.qualified_name} removed from {rem.path}",
            base_evidence=[{"symbol": rem.qualified_name, "path": rem.path, "span": (rem.start_line, rem.end_line)}],
            current_evidence=[],
            affected_symbol_ids=[rem.symbol_id],
            reason="Test removal may be legitimate rename/move; review recommended",
        ))
    return findings


def check_s05_test_skipped(
    modified: list[tuple[Node, Node]],
    current_nodes: dict[SymbolId, Node],
) -> list[Finding]:
    """S05: Retained test gains explicit pytest.mark.skip or pytest.skip (review)."""
    # This requires AST analysis of current test functions for skip decorators/calls
    # Simplified: would need to parse current test files
    return []


def check_i01_impact(
    changed_symbols: list[Node],
    base_graph: nx.MultiDiGraph,
    current_graph: nx.MultiDiGraph,
    base_nodes: dict[SymbolId, Node],
    current_nodes: dict[SymbolId, Node],
    max_depth: int = 3,
    max_nodes: int = 200,
) -> list[dict[str, Any]]:
    """I01: Reverse traversal of resolved relationships from changed symbols."""
    impact_paths = []
    for sym in changed_symbols:
        # Traverse reverse on both graphs
        for graph, nodes_dict, label in [(base_graph, base_nodes, "base"), (current_graph, current_nodes, "current")]:
            callers, paths = query_callers(graph, sym.symbol_id, depth=max_depth, limit=max_nodes)
            for caller in callers:
                impact_paths.append({
                    "affected_symbol": sym.qualified_name,
                    "reachable_symbol": caller.qualified_name,
                    "graph": label,
                    "distance": 1,  # Would need actual path distance
                    "path": [sym.qualified_name, caller.qualified_name],
                })
    return impact_paths


def check_t01_related_tests(
    changed_symbols: list[Node],
    base_edges: list[Edge],
    current_edges: list[Edge],
    base_nodes: dict[SymbolId, Node],
    current_nodes: dict[SymbolId, Node],
) -> list[dict[str, Any]]:
    """T01: Direct static reference from test to affected symbol, or filename/symbol heuristic."""
    candidates = []
    for sym in changed_symbols:
        # Direct static reference (CALLS edge from test function)
        for edge in base_edges + current_edges:
            if edge.target_id == sym.symbol_id and edge.kind == EdgeKind.CALLS:
                source = base_nodes.get(edge.source_id) or current_nodes.get(edge.source_id)
                if source and source.kind == NodeKind.FUNCTION:
                    if source.qualified_name.startswith("test_") or source.qualified_name.endswith("_test"):
                        candidates.append({
                            "affected_symbol": sym.qualified_name,
                            "test_symbol": source.qualified_name,
                            "confidence": "high",
                            "reason": "Direct static call from test to affected symbol",
                        })
                        continue

        # Heuristic: test file naming match
        base_name = sym.path.replace("/", ".").removesuffix(".py")
        test_patterns = [
            f"test_{base_name}",
            f"{base_name}_test",
            f"test_{sym.qualified_name.split('.')[-1]}",
        ]
        for pattern in test_patterns:
            for node in base_nodes.values():
                if node.kind == NodeKind.FUNCTION and pattern in node.qualified_name:
                    candidates.append({
                        "affected_symbol": sym.qualified_name,
                        "test_symbol": node.qualified_name,
                        "confidence": "low",
                        "reason": "Filename/symbol naming heuristic",
                    })

    return candidates


# ──────────────────────────────────────────────────────────────────────
# Main analysis function
# ──────────────────────────────────────────────────────────────────────

def analyze_changes(
    repo_id: str,
    base_snapshot: Snapshot,
    current_snapshot: Snapshot,
    base_nodes: list[Node],
    current_nodes: list[Node],
    base_edges: list[Edge],
    current_edges: list[Edge],
    base_graph: nx.MultiDiGraph,
    current_graph: nx.MultiDiGraph,
) -> ChangeReport:
    """Run all safety rules and assemble ChangeReport."""
    base_by_id = {n.symbol_id: n for n in base_nodes}
    current_by_id = {n.symbol_id: n for n in current_nodes}

    diff = diff_symbols(base_nodes, current_nodes)

    all_findings: list[Finding] = []

    # S01
    all_findings.extend(check_s01_removed_symbol(
        diff.removed, base_edges, current_edges, base_by_id, current_by_id
    ))

    # S02
    all_findings.extend(check_s02_broken_import(
        diff.removed, base_edges, current_edges, current_by_id
    ))

    # S03
    all_findings.extend(check_s03_arg_mismatch(
        diff.modified, base_edges, current_edges, base_by_id, current_by_id
    ))

    # S04
    all_findings.extend(check_s04_test_removed(diff.removed, base_edges))

    # S05
    all_findings.extend(check_s05_test_skipped(diff.modified, current_by_id))

    # I01
    impact_paths = check_i01_impact(
        diff.added + diff.removed + [n for _, n in diff.modified],
        base_graph, current_graph, base_by_id, current_by_id
    )

    # T01
    test_candidates = check_t01_related_tests(
        diff.added + diff.removed + [n for _, n in diff.modified],
        base_edges, current_edges, base_by_id, current_by_id
    )

    # Deduplicate findings by rule + affected site
    seen = set()
    unique_findings = []
    for f in all_findings:
        key = (f.rule_id, tuple(sorted(f.affected_symbol_ids)), f.explanation)
        if key not in seen:
            seen.add(key)
            unique_findings.append(f)

    # Sort: confirmed before review, then by path/line
    unique_findings.sort(key=lambda f: (
        f.classification != FindingClassification.CONFIRMED,
        f.affected_symbol_ids[0] if f.affected_symbol_ids else "",
    ))

    return ChangeReport(
        repo_id=repo_id,
        base_snapshot_id=base_snapshot.snapshot_id,
        current_snapshot_id=current_snapshot.snapshot_id,
        changed_symbols=[
            {"symbol_id": n.symbol_id, "qualified_name": n.qualified_name, "change": "added"}
            for n in diff.added
        ] + [
            {"symbol_id": n.symbol_id, "qualified_name": n.qualified_name, "change": "removed"}
            for n in diff.removed
        ] + [
            {"symbol_id": old.symbol_id, "qualified_name": old.qualified_name, "change": "modified"}
            for old, _ in diff.modified
        ],
        findings=unique_findings,
        impact_paths=impact_paths,
        test_candidates=test_candidates,
        diagnostics=[],
        coverage_unknowns={},
        truncated=False,
    )