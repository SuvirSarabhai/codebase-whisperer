"""
Chunker, FTS5, embeddings, vector index, fusion and graph expansion.

Implements FR-02, FR-04, FR-06 per Document 01.
"""

from __future__ import annotations

import hashlib
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings
from sentence_transformers import SentenceTransformer

from whisperer.contracts import (
    Chunk,
    ChunkId,
    Edge,
    EdgeKind,
    Node,
    RetrievalMode,
    Resolution,
    Snapshot,
    SnapshotId,
    SymbolId,
)


# ──────────────────────────────────────────────────────────────────────
# Configuration
# ──────────────────────────────────────────────────────────────────────

CHUNK_MAX_LINES = 120
CHUNK_OVERLAP_LINES = 15
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
VECTOR_DIM = 384
FTS_RANK_K = 60  # RRF constant
DEFAULT_TOP_K = 20
GRAPH_SEEDS = 5
GRAPH_HOPS = 1
GRAPH_EXPANSION_CAP = 10
FINAL_EVIDENCE_CAP = 8


# ──────────────────────────────────────────────────────────────────────
# Chunker
# ──────────────────────────────────────────────────────────────────────

@dataclass(slots=True)
class ChunkResult:
    chunks: list[Chunk]
    diagnostics: list[str]


def _split_long_chunk(text: str, max_lines: int, overlap: int) -> list[tuple[int, int, str]]:
    """Split text into overlapping line ranges."""
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return [(1, len(lines), text)]

    chunks = []
    start = 0
    while start < len(lines):
        end = min(start + max_lines, len(lines))
        chunk_text = "\n".join(lines[start:end])
        chunks.append((start + 1, end, chunk_text))
        if end == len(lines):
            break
        start += max_lines - overlap
    return chunks


def create_chunks(
    snapshot_id: SnapshotId,
    nodes: list[Node],
    repo_root: Path,
) -> ChunkResult:
    """Create source-span chunks for Python symbols and Markdown headings."""
    chunks: list[Chunk] = []
    diagnostics: list[str] = []

    for node in nodes:
        abs_path = repo_root / node.path
        if not abs_path.exists():
            diagnostics.append(f"Source missing for chunking: {node.path}")
            continue

        try:
            source = abs_path.read_text(encoding="utf-8")
        except Exception as e:
            diagnostics.append(f"Cannot read {node.path} for chunking: {e}")
            continue

        lines = source.splitlines()
        start = max(1, node.start_line)
        end = min(len(lines), node.end_line)
        chunk_text = "\n".join(lines[start - 1:end])

        if len(chunk_text.strip()) == 0:
            continue

        for c_start, c_end, c_text in _split_long_chunk(chunk_text, CHUNK_MAX_LINES, CHUNK_OVERLAP_LINES):
            # Convert to absolute line numbers
            abs_start = node.start_line + c_start - 1
            abs_end = node.start_line + c_end - 1
            chunk_id = f"chunk_{hashlib.sha256(f'{snapshot_id}:{node.path}:{abs_start}:{abs_end}'.encode()).hexdigest()[:16]}"
            chunks.append(Chunk(
                chunk_id=chunk_id,
                snapshot_id=snapshot_id,
                path=node.path,
                start_line=abs_start,
                end_line=abs_end,
                symbol_id=node.symbol_id,
                content_hash=hashlib.sha256(c_text.encode()).hexdigest(),
                text=c_text,
            ))

    return ChunkResult(chunks=chunks, diagnostics=diagnostics)


# ──────────────────────────────────────────────────────────────────────
# FTS5 Index
# ──────────────────────────────────────────────────────────────────────

def init_fts(db_path: Path) -> sqlite3.Connection:
    """Initialize SQLite with FTS5 table for chunks."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
            chunk_id UNINDEXED,
            snapshot_id UNINDEXED,
            path UNINDEXED,
            symbol_id UNINDEXED,
            content,
            tokenize='porter unicode61'
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS chunks_meta (
            chunk_id TEXT PRIMARY KEY,
            snapshot_id TEXT NOT NULL,
            path TEXT NOT NULL,
            start_line INTEGER NOT NULL,
            end_line INTEGER NOT NULL,
            symbol_id TEXT,
            content_hash TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_snapshot ON chunks_meta(snapshot_id)")
    conn.commit()
    return conn


def index_chunks_fts(conn: sqlite3.Connection, chunks: list[Chunk]) -> None:
    """Insert chunks into FTS5 index."""
    for chunk in chunks:
        conn.execute(
            "INSERT OR REPLACE INTO chunks_fts (chunk_id, snapshot_id, path, symbol_id, content) VALUES (?, ?, ?, ?, ?)",
            (chunk.chunk_id, chunk.snapshot_id, chunk.path, chunk.symbol_id or "", chunk.text),
        )
        conn.execute(
            "INSERT OR REPLACE INTO chunks_meta (chunk_id, snapshot_id, path, start_line, end_line, symbol_id, content_hash) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (chunk.chunk_id, chunk.snapshot_id, chunk.path, chunk.start_line, chunk.end_line, chunk.symbol_id or "", chunk.content_hash),
        )
    conn.commit()


def search_fts(
    conn: sqlite3.Connection,
    snapshot_id: SnapshotId,
    query: str,
    k: int = DEFAULT_TOP_K,
) -> list[tuple[ChunkId, float]]:
    """BM25 search via FTS5."""
    # Escape FTS5 query
    escaped = query.replace('"', '""')
    if " " in escaped and not (escaped.startswith('"') and escaped.endswith('"')):
        escaped = f'"{escaped}"'

    cursor = conn.execute(
        """
        SELECT chunk_id, rank
        FROM chunks_fts
        WHERE snapshot_id = ? AND chunks_fts MATCH ?
        ORDER BY rank
        LIMIT ?
        """,
        (snapshot_id, escaped, k),
    )
    return [(row[0], float(row[1])) for row in cursor.fetchall()]


# ──────────────────────────────────────────────────────────────────────
# Vector Index (ChromaDB)
# ──────────────────────────────────────────────────────────────────────

@dataclass(slots=True)
class VectorIndex:
    client: chromadb.ClientAPI
    collection: chromadb.Collection
    model: SentenceTransformer


def init_vector_index(persist_dir: Path, snapshot_id: SnapshotId) -> VectorIndex:
    """Initialize ChromaDB persistent client and snapshot-scoped collection."""
    client = chromadb.PersistentClient(
        path=str(persist_dir),
        settings=Settings(anonymized_telemetry=False),
    )
    collection_name = f"snapshot_{snapshot_id}"
    collection = client.get_or_create_collection(
        name=collection_name,
        metadata={"snapshot_id": snapshot_id},
    )
    model = SentenceTransformer(EMBEDDING_MODEL)
    return VectorIndex(client=client, collection=collection, model=model)


def index_chunks_vector(index: VectorIndex, chunks: list[Chunk]) -> None:
    """Embed and index chunks in ChromaDB."""
    if not chunks:
        return

    texts = [c.text for c in chunks]
    ids = [c.chunk_id for c in chunks]
    metadatas = [
        {
            "snapshot_id": c.snapshot_id,
            "path": c.path,
            "start_line": c.start_line,
            "end_line": c.end_line,
            "symbol_id": c.symbol_id or "",
        }
        for c in chunks
    ]

    embeddings = index.model.encode(texts, convert_to_numpy=True, show_progress_bar=False)
    index.collection.add(
        ids=ids,
        embeddings=embeddings.tolist(),
        metadatas=metadatas,
        documents=texts,
    )


def search_vector(
    index: VectorIndex,
    snapshot_id: SnapshotId,
    query: str,
    k: int = DEFAULT_TOP_K,
) -> list[tuple[ChunkId, float]]:
    """Vector similarity search."""
    query_embedding = index.model.encode([query], convert_to_numpy=True)[0]
    results = index.collection.query(
        query_embeddings=[query_embedding.tolist()],
        n_results=k,
        where={"snapshot_id": snapshot_id},
    )
    if not results["ids"] or not results["ids"][0]:
        return []
    return list(zip(results["ids"][0], results["distances"][0]))


# ──────────────────────────────────────────────────────────────────────
# Fusion and Graph Expansion
# ──────────────────────────────────────────────────────────────────────

def rrf_fuse(
    keyword_results: list[tuple[ChunkId, float]],
    vector_results: list[tuple[ChunkId, float]],
    k: int = FTS_RANK_K,
) -> list[tuple[ChunkId, float]]:
    """Reciprocal Rank Fusion: score = sum(1/(k + rank))."""
    scores: dict[ChunkId, float] = {}

    for rank, (cid, _) in enumerate(keyword_results):
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)

    for rank, (cid, _) in enumerate(vector_results):
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)

    # Deterministic tie-breaking: by chunk_id
    fused = sorted(scores.items(), key=lambda x: (-x[1], x[0]))
    return fused


def graph_expand(
    seed_chunk_ids: list[ChunkId],
    chunks: list[Chunk],
    nodes: list[Node],
    edges: list[Edge],
    max_seeds: int = GRAPH_SEEDS,
    max_hops: int = GRAPH_HOPS,
    expansion_cap: int = GRAPH_EXPANSION_CAP,
) -> list[ChunkId]:
    """One-hop graph expansion from seed chunks via resolved edges."""
    chunk_by_id = {c.chunk_id: c for c in chunks}
    node_by_symbol = {n.symbol_id: n for n in nodes}
    symbol_to_chunks: dict[SymbolId, list[ChunkId]] = {}
    for c in chunks:
        if c.symbol_id:
            symbol_to_chunks.setdefault(c.symbol_id, []).append(c.chunk_id)

    # Build adjacency from resolved edges
    adj: dict[SymbolId, list[SymbolId]] = {}
    for edge in edges:
        if edge.resolution != Resolution.RESOLVED or not edge.target_id:
            continue
        adj.setdefault(edge.source_id, []).append(edge.target_id)
        adj.setdefault(edge.target_id, []).append(edge.source_id)  # undirected for expansion

    expanded: set[ChunkId] = set(seed_chunk_ids[:max_seeds])
    frontier = list(expanded)

    for _ in range(max_hops):
        if len(expanded) >= expansion_cap:
            break
        next_frontier: list[ChunkId] = []
        for cid in frontier:
            chunk = chunk_by_id.get(cid)
            if not chunk or not chunk.symbol_id:
                continue
            for neighbor_sym in adj.get(chunk.symbol_id, []):
                for neighbor_cid in symbol_to_chunks.get(neighbor_sym, []):
                    if neighbor_cid not in expanded:
                        expanded.add(neighbor_cid)
                        next_frontier.append(neighbor_cid)
                        if len(expanded) >= expansion_cap:
                            break
                if len(expanded) >= expansion_cap:
                    break
        frontier = next_frontier
        if not frontier:
            break

    return list(expanded)[:expansion_cap]


# ──────────────────────────────────────────────────────────────────────
# Main retrieval function
# ──────────────────────────────────────────────────────────────────────

@dataclass(slots=True)
class RetrievalResult:
    chunk_ids: list[ChunkId]
    scores: list[float]
    provenance: dict[str, Any]


def retrieve(
    snapshot: Snapshot,
    query: str,
    mode: RetrievalMode,
    k: int,
    chunks: list[Chunk],
    nodes: list[Node],
    edges: list[Edge],
    fts_conn: sqlite3.Connection,
    vector_index: VectorIndex,
) -> RetrievalResult:
    """Unified retrieval entry point."""
    provenance = {"mode": mode.value, "query": query, "k": k}

    if mode == RetrievalMode.KEYWORD:
        results = search_fts(fts_conn, snapshot.snapshot_id, query, k)
        return RetrievalResult(
            chunk_ids=[r[0] for r in results],
            scores=[r[1] for r in results],
            provenance={**provenance, "source": "fts"},
        )

    if mode == RetrievalMode.VECTOR:
        results = search_vector(vector_index, snapshot.snapshot_id, query, k)
        return RetrievalResult(
            chunk_ids=[r[0] for r in results],
            scores=[r[1] for r in results],
            provenance={**provenance, "source": "vector"},
        )

    # Hybrid: RRF fusion
    kw_results = search_fts(fts_conn, snapshot.snapshot_id, query, k)
    vec_results = search_vector(vector_index, snapshot.snapshot_id, query, k)
    fused = rrf_fuse(kw_results, vec_results)

    if mode == RetrievalMode.HYBRID:
        return RetrievalResult(
            chunk_ids=[r[0] for r in fused[:k]],
            scores=[r[1] for r in fused[:k]],
            provenance={**provenance, "source": "rrf", "keyword_count": len(kw_results), "vector_count": len(vec_results)},
        )

    # Graph: expand from top fused seeds
    seeds = [r[0] for r in fused[:GRAPH_SEEDS]]
    expanded = graph_expand(seeds, chunks, nodes, edges)
    expanded_scores = {cid: fused[i][1] for i, cid in enumerate(fused) if cid in expanded}

    # Add remaining fused that weren't expanded
    for cid, score in fused:
        if cid not in expanded_scores:
            expanded_scores[cid] = score

    sorted_expanded = sorted(expanded_scores.items(), key=lambda x: (-x[1], x[0]))
    return RetrievalResult(
        chunk_ids=[r[0] for r in sorted_expanded[:k]],
        scores=[r[1] for r in sorted_expanded[:k]],
        provenance={**provenance, "source": "graph", "seeds": len(seeds), "expanded": len(expanded)},
    )