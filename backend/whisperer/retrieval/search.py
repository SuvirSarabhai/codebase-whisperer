"""Code search with multiple retrieval modes."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import chromadb
import sqlite3

from whisperer.contracts import (
    Chunk,
    SnapshotId,
)
from whisperer.graph.persistence import GraphStore, get_graph_store


@dataclass(frozen=True)
class SearchResult:
    """Result of a code search."""
    chunks: list[Chunk]
    scores: list[float]
    expansion_provenance: list[dict]


def _init_fts_db(db_path: Path) -> None:
    """Initialize FTS5 database."""
    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                chunk_id,
                snapshot_id,
                path,
                text,
                symbol_id,
                content_hash,
                tokenize='porter'
            )
        """)
        conn.commit()


def search_code(
    snapshot_id: SnapshotId,
    query: str,
    mode: str = "hybrid",
    k: int = 20,
    storage_root: Optional[Path] = None,
) -> SearchResult:
    """Search code using the specified mode."""
    if storage_root is None:
        storage_root = Path(".whisperer")

    fts_db_path = storage_root / "search.db"
    chroma_path = storage_root / "chroma"

    keyword_chunks: list[Chunk] = []
    keyword_scores: list[float] = []
    vector_chunks: list[Chunk] = []
    vector_scores: list[float] = []

    # Keyword search (FTS5)
    if mode in ("keyword", "hybrid"):
        _init_fts_db(fts_db_path)
        with sqlite3.connect(fts_db_path) as conn:
            conn.row_factory = sqlite3.Row
            # Escape query for FTS5 - wrap in quotes for phrase search, escape special chars
            escaped_query = query.replace('"', '""')
            # Escape FTS5 special characters
            for ch in ['(', ')', '{', '}', '[', ']', ':', '*', '+', '-', '!', '@', '^', '~', '?']:
                escaped_query = escaped_query.replace(ch, f'\\{ch}')
            # Wrap in quotes for phrase matching
            fts_query = f'"{escaped_query}"'
            rows = conn.execute(
                """
                SELECT chunk_id, path, text, symbol_id, content_hash,
                       bm25(chunks_fts) as score
                FROM chunks_fts
                WHERE chunks_fts MATCH ? AND snapshot_id = ?
                ORDER BY score
                LIMIT ?
                """,
                (fts_query, snapshot_id, k),
            ).fetchall()

            for row in rows:
                chunk = Chunk(
                    chunk_id=row["chunk_id"],
                    snapshot_id=snapshot_id,
                    path=row["path"],
                    start_line=0,  # Will be filled from metadata
                    end_line=0,
                    symbol_id=row["symbol_id"] or None,
                    content_hash=row["content_hash"],
                    text=row["text"],
                )
                keyword_chunks.append(chunk)
                keyword_scores.append(-row["score"])  # BM25 lower is better

    # Vector search (Chroma)
    if mode in ("vector", "hybrid"):
        try:
            chroma_client = chromadb.PersistentClient(path=str(chroma_path))
            collection_name = f"snapshot_{snapshot_id}"
            collection = chroma_client.get_collection(collection_name)

            # Simple pseudo-embedding for query
            import hashlib
            hash_bytes = hashlib.sha256(query.encode()).digest()
            query_embedding = []
            for i in range(384):
                query_embedding.append(hash_bytes[i % len(hash_bytes)] / 255.0)

            results = collection.query(
                query_embeddings=[query_embedding],
                n_results=k,
                where={"snapshot_id": snapshot_id},
            )

            if results["ids"]:
                for i, chunk_id in enumerate(results["ids"][0]):
                    meta = results["metadatas"][0][i]
                    doc = results["documents"][0][i]
                    chunk = Chunk(
                        chunk_id=chunk_id,
                        snapshot_id=snapshot_id,
                        path=meta["path"],
                        start_line=meta["start_line"],
                        end_line=meta["end_line"],
                        symbol_id=meta["symbol_id"] or None,
                        content_hash=meta["content_hash"],
                        text=doc,
                    )
                    vector_chunks.append(chunk)
                    # Chroma returns cosine distance, convert to similarity
                    vector_scores.append(1.0 - results["distances"][0][i])
        except Exception:
            pass

    # Fuse results
    if mode == "keyword":
        final_chunks = keyword_chunks
        final_scores = keyword_scores
    elif mode == "vector":
        final_chunks = vector_chunks
        final_scores = vector_scores
    else:
        # Hybrid: RRF fusion
        # RRF score = sum(1 / (60 + rank))
        chunk_ranks: dict[str, tuple[Chunk, float]] = {}

        # Add keyword results with ranks
        for rank, (chunk, score) in enumerate(zip(keyword_chunks, keyword_scores)):
            chunk_ranks[chunk.chunk_id] = (chunk, 1.0 / (60 + rank + 1))

        # Add vector results with ranks
        for rank, (chunk, score) in enumerate(zip(vector_chunks, vector_scores)):
            if chunk.chunk_id in chunk_ranks:
                existing_chunk, existing_score = chunk_ranks[chunk.chunk_id]
                chunk_ranks[chunk.chunk_id] = (existing_chunk, existing_score + 1.0 / (60 + rank + 1))
            else:
                chunk_ranks[chunk.chunk_id] = (chunk, 1.0 / (60 + rank + 1))

        # Sort by RRF score descending
        sorted_chunks = sorted(chunk_ranks.values(), key=lambda x: x[1], reverse=True)
        final_chunks = [c for c, s in sorted_chunks[:k]]
        final_scores = [s for c, s in sorted_chunks[:k]]

    # Graph expansion (if mode == "graph")
    expansion_provenance = []
    if mode == "graph":
        # Get symbol IDs from top chunks
        symbol_seeds = []
        for chunk in final_chunks[:5]:  # Top 5 seeds
            if chunk.symbol_id:
                symbol_seeds.append(chunk.symbol_id)

        if symbol_seeds:
            store = get_graph_store(storage_root)
            G = store.build_networkx_graph(snapshot_id)

            expansion_chunks = []
            for seed in symbol_seeds:
                if seed in G:
                    # Get neighbors (1 hop)
                    neighbors = list(G.successors(seed)) + list(G.predecessors(seed))
                    for neighbor in neighbors[:10]:  # Cap at 10 neighbors
                        neighbor_data = G.nodes[neighbor]
                        # Find chunks for this neighbor
                        # This is a simplified version - would need chunk lookup
                        pass

    return SearchResult(
        chunks=final_chunks,
        scores=final_scores,
        expansion_provenance=expansion_provenance,
    )