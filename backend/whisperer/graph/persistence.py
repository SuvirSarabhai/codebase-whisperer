"""Graph persistence using NetworkX and SQLite."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import networkx as nx

from whisperer.contracts import (
    Edge,
    EdgeKind,
    Node,
    NodeKind,
    Resolution,
    SnapshotId,
)

from .ast_extract import SymbolInfo


class GraphStore:
    """Stores and retrieves graph data for a snapshot."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._init_db()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS nodes (
                    snapshot_id TEXT NOT NULL,
                    symbol_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    path TEXT NOT NULL,
                    start_line INTEGER NOT NULL,
                    end_line INTEGER NOT NULL,
                    signature TEXT,
                    qualified_name TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS edges (
                    edge_id TEXT PRIMARY KEY,
                    snapshot_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    target_id TEXT,
                    kind TEXT NOT NULL,
                    resolution TEXT NOT NULL,
                    span_start INTEGER NOT NULL,
                    span_end INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    FOREIGN KEY (source_id) REFERENCES nodes (symbol_id),
                    FOREIGN KEY (target_id) REFERENCES nodes (symbol_id)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_edges_snapshot_source
                ON edges (snapshot_id, source_id)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_edges_snapshot_target
                ON edges (snapshot_id, target_id)
            """)
            conn.commit()

    def save(self, snapshot_id: SnapshotId, symbols: list[SymbolInfo], edges: list[Edge]) -> None:
        """Save symbols and edges for a snapshot."""
        with sqlite3.connect(self.db_path) as conn:
            # Clear existing data for this snapshot
            conn.execute("DELETE FROM nodes WHERE snapshot_id = ?", (snapshot_id,))
            conn.execute("DELETE FROM edges WHERE snapshot_id = ?", (snapshot_id,))

            # Insert nodes
            for sym in symbols:
                signature_json = json.dumps(sym.signature) if sym.signature else None
                qualified_name = getattr(sym, "qualified_name", "")
                conn.execute(
                    """
                    INSERT INTO nodes (snapshot_id, symbol_id, kind, path, start_line,
                                       end_line, signature, qualified_name)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        snapshot_id,
                        sym.symbol_id,
                        sym.kind.value,
                        sym.path,
                        sym.start_line,
                        sym.end_line,
                        signature_json,
                        qualified_name,
                    ),
                )

            # Insert edges
            for edge in edges:
                conn.execute(
                    """
                    INSERT INTO edges (edge_id, snapshot_id, source_id, target_id, kind,
                                       resolution, span_start, span_end, reason)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        edge.edge_id,
                        edge.snapshot_id,
                        edge.source_id,
                        edge.target_id,
                        edge.kind.value,
                        edge.resolution.value,
                        edge.span[0],
                        edge.span[1],
                        edge.reason,
                    ),
                )
            conn.commit()

    def load_nodes(self, snapshot_id: SnapshotId) -> list[Node]:
        """Load all nodes for a snapshot."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM nodes WHERE snapshot_id = ?", (snapshot_id,)
            ).fetchall()

            nodes = []
            for row in rows:
                signature = json.loads(row["signature"]) if row["signature"] else None
                nodes.append(
                    Node(
                        snapshot_id=row["snapshot_id"],
                        symbol_id=row["symbol_id"],
                        kind=NodeKind(row["kind"]),
                        path=row["path"],
                        start_line=row["start_line"],
                        end_line=row["end_line"],
                        signature=signature,
                        qualified_name=row["qualified_name"] or "",
                    )
                )
            return nodes

    def load_edges(self, snapshot_id: SnapshotId) -> list[Edge]:
        """Load all edges for a snapshot."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM edges WHERE snapshot_id = ?", (snapshot_id,)
            ).fetchall()

            edges = []
            for row in rows:
                edges.append(
                    Edge(
                        edge_id=row["edge_id"],
                        snapshot_id=row["snapshot_id"],
                        source_id=row["source_id"],
                        target_id=row["target_id"],
                        kind=EdgeKind(row["kind"]),
                        resolution=Resolution(row["resolution"]),
                        span=(row["span_start"], row["span_end"]),
                        reason=row["reason"],
                    )
                )
            return edges

    def build_networkx_graph(self, snapshot_id: SnapshotId) -> nx.MultiDiGraph:
        """Build a NetworkX MultiDiGraph for a snapshot."""
        G = nx.MultiDiGraph()
        nodes = self.load_nodes(snapshot_id)
        edges = self.load_edges(snapshot_id)

        for node in nodes:
            G.add_node(node.symbol_id, **node.model_dump())

        for edge in edges:
            if edge.target_id is not None:
                G.add_edge(edge.source_id, edge.target_id, key=edge.edge_id, **edge.model_dump())

        return G


def save_graph(
    snapshot_id: SnapshotId, symbols: list[SymbolInfo], edges: list[Edge], storage_root: Path
) -> None:
    """Save graph to storage."""
    db_path = storage_root / "graph.db"
    store = GraphStore(db_path)
    store.save(snapshot_id, symbols, edges)


def load_graph(snapshot_id: SnapshotId, storage_root: Path) -> tuple[list[Node], list[Edge]]:
    """Load graph from storage."""
    db_path = storage_root / "graph.db"
    store = GraphStore(db_path)
    nodes = store.load_nodes(snapshot_id)
    edges = store.load_edges(snapshot_id)
    return nodes, edges


def get_graph_store(storage_root: Path) -> GraphStore:
    """Get a GraphStore instance for the storage root."""
    db_path = storage_root / "graph.db"
    return GraphStore(db_path)
