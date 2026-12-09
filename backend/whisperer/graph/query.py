"""Graph query operations."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import networkx as nx

from whisperer.contracts import (
    Edge,
    Node,
    SnapshotId,
    SymbolId,
)
from .persistence import GraphStore, get_graph_store


@dataclass(frozen=True)
class QueryResult:
    """Result of a graph query."""
    nodes: list[Node]
    edges: list[Edge]
    paths: list[list[SymbolId]]
    unknowns: list[str]
    truncated: bool


def query_graph(
    snapshot_id: SnapshotId,
    symbol_id: SymbolId,
    direction: str = "both",
    depth: int = 3,
    limit: int = 200,
    storage_root: Optional[Path] = None,
) -> QueryResult:
    """Query the graph for a symbol's neighbors."""
    if storage_root is None:
        storage_root = Path(".whisperer")

    store = get_graph_store(storage_root)
    G = store.build_networkx_graph(snapshot_id)

    if symbol_id not in G:
        return QueryResult(
            nodes=[],
            edges=[],
            paths=[],
            unknowns=[f"Symbol not found: {symbol_id}"],
            truncated=False,
        )

    # Determine traversal direction
    if direction == "forward":
        # Outgoing edges (callers, dependencies)
        visited = nx.bfs_tree(G, symbol_id, depth_limit=depth)
    elif direction == "backward":
        # Incoming edges (called by, dependents)
        visited = nx.bfs_tree(G.reverse(), symbol_id, depth_limit=depth)
    else:
        # Both directions
        visited_forward = nx.bfs_tree(G, symbol_id, depth_limit=depth)
        visited_backward = nx.bfs_tree(G.reverse(), symbol_id, depth_limit=depth)
        visited_nodes = set(visited_forward.nodes()) | set(visited_backward.nodes())
        visited = G.subgraph(visited_nodes)

    # Limit results
    nodes_list = list(visited.nodes())[:limit]
    subgraph = G.subgraph(nodes_list)

    # Get nodes and edges
    nodes = []
    edges = []
    for node_id in subgraph.nodes():
        node_data = subgraph.nodes[node_id]
        nodes.append(Node(**node_data))

    for u, v, key, edge_data in subgraph.edges(keys=True, data=True):
        edges.append(Edge(**edge_data))

    # Find paths from symbol_id to other nodes
    paths = []
    if direction in ("forward", "both"):
        try:
            for target in subgraph.nodes():
                if target != symbol_id:
                    try:
                        path = nx.shortest_path(subgraph, symbol_id, target)
                        if len(path) > 1:
                            paths.append(path)
                    except nx.NetworkXNoPath:
                        pass
        except Exception:
            pass

    # Limit paths
    paths = paths[:limit]

    return QueryResult(
        nodes=nodes,
        edges=edges,
        paths=paths,
        unknowns=[],
        truncated=len(nodes) >= limit or len(edges) >= limit,
    )