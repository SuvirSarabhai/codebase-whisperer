"""Symbol comparison between snapshots."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from whisperer.contracts import (
    Node,
    Edge,
    SymbolId,
    ChangeKind,
    SymbolKind,
)
from whisperer.graph.persistence import load_graph


@dataclass(frozen=True)
class ChangeSet:
    """Set of changes between two snapshots."""
    added_symbols: list[Node]
    removed_symbols: list[Node]
    modified_symbols: list[Node]
    added_edges: list[Edge]
    removed_edges: list[Edge]


def compare_snapshots(
    base_snapshot_id: str,
    current_snapshot_id: str,
    storage_root: Optional[str] = None,
) -> ChangeSet:
    """Compare two snapshots and identify changes."""
    if storage_root is None:
        storage_root = ".whisperer"

    from pathlib import Path
    base_nodes, base_edges = load_graph(base_snapshot_id, Path(storage_root))
    current_nodes, current_edges = load_graph(current_snapshot_id, Path(storage_root))

    # Build symbol ID sets
    base_symbol_ids = {n.symbol_id for n in base_nodes}
    current_symbol_ids = {n.symbol_id for n in current_nodes}

    # Identify added/removed symbols
    added_symbol_ids = current_symbol_ids - base_symbol_ids
    removed_symbol_ids = base_symbol_ids - current_symbol_ids
    common_symbol_ids = base_symbol_ids & current_symbol_ids

    # Build lookup maps
    base_node_map = {n.symbol_id: n for n in base_nodes}
    current_node_map = {n.symbol_id: n for n in current_nodes}

    added_symbols = [current_node_map[sid] for sid in added_symbol_ids]
    removed_symbols = [base_node_map[sid] for sid in removed_symbol_ids]

    # Identify modified symbols (signature or location changed)
    modified_symbols = []
    for sid in common_symbol_ids:
        base_node = base_node_map[sid]
        current_node = current_node_map[sid]
        if base_node.signature != current_node.signature or \
           base_node.start_line != current_node.start_line or \
           base_node.end_line != current_node.end_line:
            modified_symbols.append(current_node)

    # Compare edges
    base_edge_set = {(e.source_id, e.target_id, e.kind.value) for e in base_edges}
    current_edge_set = {(e.source_id, e.target_id, e.kind.value) for e in current_edges}

    added_edge_keys = current_edge_set - base_edge_set
    removed_edge_keys = base_edge_set - current_edge_set

    # Build edge lookup
    current_edge_map = {(e.source_id, e.target_id, e.kind.value): e for e in current_edges}
    base_edge_map = {(e.source_id, e.target_id, e.kind.value): e for e in base_edges}

    added_edges = [current_edge_map[key] for key in added_edge_keys]
    removed_edges = [base_edge_map[key] for key in removed_edge_keys]

    return ChangeSet(
        added_symbols=added_symbols,
        removed_symbols=removed_symbols,
        modified_symbols=modified_symbols,
        added_edges=added_edges,
        removed_edges=removed_edges,
    )