"""Impact path computation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import networkx as nx

from whisperer.contracts import (
    Node,
    Edge,
    SymbolId,
    EdgeKind,
    Resolution,
)
from whisperer.graph.persistence import GraphStore, get_graph_store


@dataclass(frozen=True)
class ImpactResult:
    """Result of impact computation."""
    impact_paths: list[list[SymbolId]]
    visited_nodes: int
    truncated: bool


def compute_impact(
    seed_symbol_ids: list[SymbolId],
    snapshot_id: str,
    direction: str = "reverse",
    max_depth: int = 3,
    max_nodes: int = 200,
    storage_root: Optional[Path] = None,
) -> ImpactResult:
    """Compute impact paths from seed symbols."""
    if storage_root is None:
        storage_root = Path(".whisperer")

    store = get_graph_store(storage_root)
    G = store.build_networkx_graph(snapshot_id)

    all_paths: list[list[SymbolId]] = []
    visited_count = 0
    truncated = False

    for seed in seed_symbol_ids:
        if seed not in G:
            continue

        if direction == "reverse":
            # Traverse incoming edges (who calls this)
            traversal = nx.bfs_tree(G.reverse(), seed, depth_limit=max_depth)
        elif direction == "forward":
            # Traverse outgoing edges (what this calls)
            traversal = nx.bfs_tree(G, seed, depth_limit=max_depth)
        else:
            # Both directions
            traversal_forward = nx.bfs_tree(G, seed, depth_limit=max_depth)
            traversal_backward = nx.bfs_tree(G.reverse(), seed, depth_limit=max_depth)
            visited = set(traversal_forward.nodes()) | set(traversal_backward.nodes())
            traversal = G.subgraph(visited)

        visited_count += len(traversal.nodes())

        if visited_count > max_nodes:
            truncated = True
            break

        # Find paths from seed to all reachable nodes
        for target in traversal.nodes():
            if target != seed:
                try:
                    if direction == "reverse":
                        path = nx.shortest_path(G.reverse(), seed, target)
                    elif direction == "forward":
                        path = nx.shortest_path(G, seed, target)
                    else:
                        # Try both directions
                        try:
                            path = nx.shortest_path(G, seed, target)
                        except nx.NetworkXNoPath:
                            path = nx.shortest_path(G.reverse(), seed, target)
                    all_paths.append(path)
                except nx.NetworkXNoPath:
                    pass

    # Limit paths
    all_paths = all_paths[:max_nodes]

    return ImpactResult(
        impact_paths=all_paths,
        visited_nodes=min(visited_count, max_nodes),
        truncated=truncated,
    )