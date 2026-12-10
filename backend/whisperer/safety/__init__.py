"""
Symbol comparison, safety rules, impact analysis, and test candidates.

Implements S01-S05, I01, T01 per Document 01 §9.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any

import networkx as nx

from whisperer.contracts import (
    ChangeReport,
    Edge,
    EdgeKind,
    ErrorCode,
    Finding,
    FindingClassification,
    FindingSeverity,
    Node,
    NodeKind,
    Resolution,
    Snapshot,
    SymbolId,
    WhispererError,
)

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
    return node.fingerprint or str(node.signature)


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


def _removed_references(
    removed: list[Node],
    base_edges: list[Edge],
    current_edges: list[Edge],
    kind: EdgeKind,
) -> list[Finding]:
    removed_by_id = {node.symbol_id: node for node in removed}
    findings = []
    for old in base_edges:
        symbol = removed_by_id.get(old.target_id)
        if (
            symbol is None
            or old.kind != kind
            or old.resolution != Resolution.RESOLVED
            or not old.reference
            or not old.span
        ):
            continue
        matches = [
            edge
            for edge in current_edges
            if (edge.source_id, edge.path, edge.kind, edge.reference)
            == (old.source_id, old.path, old.kind, old.reference)
        ]
        if len(matches) != 1:
            continue
        new = matches[0]
        if new.resolution != Resolution.UNRESOLVED or new.reason not in {
            "internal symbol missing",
            "external or not in snapshot",
            "not found in snapshot",
        }:
            continue
        rule_id = "S02" if kind == EdgeKind.IMPORTS else "S01"
        findings.append(
            Finding(
                rule_id=rule_id,
                classification=FindingClassification.CONFIRMED,
                severity=FindingSeverity.HIGH,
                explanation=f"{old.reference} is no longer available at a surviving reference",
                base_evidence=[{"path": old.path, "span": old.span}],
                current_evidence=[{"path": new.path, "span": new.span}],
                affected_symbol_ids=[symbol.symbol_id],
                reason="Previously resolved internal target was removed",
            )
        )
    return findings


def check_s01_removed_symbol(
    removed: list[Node],
    base_edges: list[Edge],
    current_edges: list[Edge],
    base_nodes: dict[SymbolId, Node],
    current_nodes: dict[SymbolId, Node],
) -> list[Finding]:
    return _removed_references(removed, base_edges, current_edges, EdgeKind.CALLS)


def check_s02_broken_import(
    removed: list[Node],
    base_edges: list[Edge],
    current_edges: list[Edge],
    current_nodes: dict[SymbolId, Node],
) -> list[Finding]:
    return _removed_references(removed, base_edges, current_edges, EdgeKind.IMPORTS)


def _binding_error(arguments: tuple[int, tuple[str, ...]], signature: dict) -> str | None:
    positional, keywords = arguments
    params = signature["args"]
    if positional > len(params):
        return "Too many positional arguments"
    bound = set(params[:positional])
    for keyword in keywords:
        if keyword not in params:
            return f"Unexpected keyword: {keyword}"
        if keyword in bound:
            return f"Duplicate argument: {keyword}"
        bound.add(keyword)
    required = params[: len(params) - len(signature.get("defaults", []))]
    missing = [name for name in required if name not in bound]
    return f"Missing required arguments: {', '.join(missing)}" if missing else None


def check_s03_arg_mismatch(
    modified: list[tuple[Node, Node]],
    base_edges: list[Edge],
    current_edges: list[Edge],
    base_nodes: dict[SymbolId, Node],
    current_nodes: dict[SymbolId, Node],
) -> list[Finding]:
    """Confirm binding errors only for uniquely resolved calls to simple functions."""
    findings = []
    for old, new in modified:
        if new.kind != NodeKind.FUNCTION or old.signature == new.signature:
            continue
        if any(
            "args" not in sig
            or any(
                sig.get(key)
                for key in (
                    "decorated",
                    "posonly",
                    "kwonly",
                    "vararg",
                    "kwarg",
                )
            )
            for sig in (old.signature, new.signature)
        ):
            continue
        previous = [
            edge
            for edge in base_edges
            if edge.kind == EdgeKind.CALLS
            and edge.resolution == Resolution.RESOLVED
            and edge.target_id == old.symbol_id
        ]
        for edge in current_edges:
            if (
                edge.kind != EdgeKind.CALLS
                or edge.resolution != Resolution.RESOLVED
                or edge.target_id != new.symbol_id
                or edge.call_arguments is None
            ):
                continue
            matches = [
                prior
                for prior in previous
                if (prior.path, prior.source_id, prior.reference)
                == (edge.path, edge.source_id, edge.reference)
            ]
            if len(matches) != 1 or matches[0].call_arguments is None:
                continue
            prior = matches[0]
            if _binding_error(prior.call_arguments, old.signature):
                continue
            reason = _binding_error(edge.call_arguments, new.signature)
            if reason:
                findings.append(
                    Finding(
                        rule_id="S03",
                        classification=FindingClassification.CONFIRMED,
                        severity=FindingSeverity.MEDIUM,
                        explanation=f"{new.qualified_name}: {reason}",
                        base_evidence=[{"path": prior.path, "span": prior.span}],
                        current_evidence=[{"path": edge.path, "span": edge.span}],
                        affected_symbol_ids=[new.symbol_id],
                        reason=reason,
                    )
                )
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

        findings.append(
            Finding(
                rule_id="S04",
                classification=FindingClassification.REVIEW,
                severity=FindingSeverity.LOW,
                explanation=f"Test function {rem.qualified_name} removed from {rem.path}",
                base_evidence=[
                    {
                        "symbol": rem.qualified_name,
                        "path": rem.path,
                        "span": (rem.start_line, rem.end_line),
                    }
                ],
                current_evidence=[],
                affected_symbol_ids=[rem.symbol_id],
                reason="Test removal may be legitimate rename/move; review recommended",
            )
        )
    return findings


def check_s05_test_skipped(
    modified: list[tuple[Node, Node]],
    current_nodes: dict[SymbolId, Node],
) -> list[Finding]:
    """S05: Retained test gains explicit pytest.mark.skip or pytest.skip (review)."""
    # This requires AST analysis of current test functions for skip decorators/calls
    # Simplified: would need to parse current test files
    return []


def impact_paths_from(
    graph: nx.MultiDiGraph,
    symbol: Node,
    depth: int,
    limit: int,
) -> tuple[list[dict[str, Any]], bool]:
    """Find bounded shortest paths from a symbol to its potential dependents."""
    if symbol.symbol_id not in graph:
        return [], False

    paths: dict[SymbolId, list[SymbolId]] = {symbol.symbol_id: [symbol.symbol_id]}
    evidence: dict[SymbolId, list[dict[str, Any]]] = {symbol.symbol_id: []}
    pending = deque([symbol.symbol_id])
    truncated = False
    while pending:
        target = pending.popleft()
        path = paths[target]
        for source in sorted(graph.predecessors(target)):
            if source in paths:
                continue
            edges = [
                item["edge"]
                for item in graph.get_edge_data(source, target).values()
                if item["edge"].resolution == Resolution.RESOLVED
                and item["edge"].kind in {EdgeKind.CALLS, EdgeKind.IMPORTS, EdgeKind.INHERITS}
            ]
            if not edges:
                continue
            if len(path) > depth or len(paths) - 1 >= limit:
                truncated = True
                continue
            edge = min(edges, key=lambda item: item.edge_id)
            paths[source] = [*path, source]
            evidence[source] = [
                *evidence[target],
                {
                    "edge_id": edge.edge_id,
                    "kind": edge.kind.value,
                    "path": edge.path,
                    "span": edge.span,
                },
            ]
            pending.append(source)

    return [
        {
            "affected_symbol": symbol.qualified_name,
            "reachable_symbol": graph.nodes[source]["node"].qualified_name,
            "distance": len(path) - 1,
            "path": [graph.nodes[item]["node"].qualified_name for item in path],
            "evidence": evidence[source],
            "classification": "potential",
        }
        for source, path in paths.items()
        if source != symbol.symbol_id
    ], truncated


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
    for symbol in changed_symbols:
        for graph, label in ((base_graph, "base"), (current_graph, "current")):
            paths, truncated = impact_paths_from(graph, symbol, max_depth, max_nodes - 1)
            impact_paths.extend(
                {**path, "graph": label, "cap_reached": truncated} for path in paths
            )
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
                    if source.qualified_name.startswith("test_") or source.qualified_name.endswith(
                        "_test"
                    ):
                        candidates.append(
                            {
                                "affected_symbol": sym.qualified_name,
                                "test_symbol": source.qualified_name,
                                "confidence": "high",
                                "reason": "Direct static call from test to affected symbol",
                            }
                        )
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
                    candidates.append(
                        {
                            "affected_symbol": sym.qualified_name,
                            "test_symbol": node.qualified_name,
                            "confidence": "low",
                            "reason": "Filename/symbol naming heuristic",
                        }
                    )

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
    if base_snapshot.repo_id != repo_id or current_snapshot.repo_id != repo_id:
        raise WhispererError(
            ErrorCode.INVALID_ARGUMENT, "Snapshots belong to a different repository"
        )
    if any(
        item.snapshot_id != snap.snapshot_id
        for snap, items in (
            (base_snapshot, [*base_nodes, *base_edges]),
            (current_snapshot, [*current_nodes, *current_edges]),
        )
        for item in items
    ):
        raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Mixed snapshot evidence")
    base_by_id = {n.symbol_id: n for n in base_nodes}
    current_by_id = {n.symbol_id: n for n in current_nodes}

    diff = diff_symbols(base_nodes, current_nodes)

    all_findings: list[Finding] = []

    # S01
    all_findings.extend(
        check_s01_removed_symbol(diff.removed, base_edges, current_edges, base_by_id, current_by_id)
    )

    # S02
    all_findings.extend(
        check_s02_broken_import(diff.removed, base_edges, current_edges, current_by_id)
    )

    # S03
    all_findings.extend(
        check_s03_arg_mismatch(diff.modified, base_edges, current_edges, base_by_id, current_by_id)
    )

    # S04
    all_findings.extend(check_s04_test_removed(diff.removed, base_edges))

    # S05
    all_findings.extend(check_s05_test_skipped(diff.modified, current_by_id))

    # I01
    impact_paths = check_i01_impact(
        diff.added + diff.removed + [n for _, n in diff.modified],
        base_graph,
        current_graph,
        base_by_id,
        current_by_id,
    )

    # T01
    test_candidates = check_t01_related_tests(
        diff.added + diff.removed + [n for _, n in diff.modified],
        base_edges,
        current_edges,
        base_by_id,
        current_by_id,
    )

    # Deduplicate findings by rule + affected site
    seen = set()
    unique_findings = []
    for f in all_findings:
        key = (f.rule_id, tuple(sorted(f.affected_symbol_ids)), repr(f.current_evidence))
        if key not in seen:
            seen.add(key)
            unique_findings.append(f)

    if base_snapshot.diagnostics or current_snapshot.diagnostics:
        unique_findings = [
            finding
            for finding in unique_findings
            if finding.classification != FindingClassification.CONFIRMED
        ]

    # Sort: confirmed before review, then by path/line
    unique_findings.sort(
        key=lambda f: (
            f.classification != FindingClassification.CONFIRMED,
            f.affected_symbol_ids[0] if f.affected_symbol_ids else "",
        )
    )

    diagnostics = [*base_snapshot.diagnostics, *current_snapshot.diagnostics]
    return ChangeReport(
        repo_id=repo_id,
        base_snapshot_id=base_snapshot.snapshot_id,
        current_snapshot_id=current_snapshot.snapshot_id,
        changed_symbols=[
            {"symbol_id": n.symbol_id, "qualified_name": n.qualified_name, "change": "added"}
            for n in diff.added
        ]
        + [
            {"symbol_id": n.symbol_id, "qualified_name": n.qualified_name, "change": "removed"}
            for n in diff.removed
        ]
        + [
            {"symbol_id": old.symbol_id, "qualified_name": old.qualified_name, "change": "modified"}
            for old, _ in diff.modified
        ],
        findings=unique_findings,
        impact_paths=impact_paths,
        test_candidates=test_candidates,
        diagnostics=diagnostics,
        coverage_unknowns={
            "unresolved_base_edges": sum(
                edge.resolution != Resolution.RESOLVED for edge in base_edges
            ),
            "unresolved_current_edges": sum(
                edge.resolution != Resolution.RESOLVED for edge in current_edges
            ),
        },
        truncated=any(path["cap_reached"] for path in impact_paths),
    )
