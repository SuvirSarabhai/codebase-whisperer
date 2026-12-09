"""Index building for retrieval (FTS5 and Chroma)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import chromadb

from whisperer.contracts import (
    Chunk,
    SnapshotId,
)
from .chunking import ChunkResult


@dataclass(frozen=True)
class IndexResult:
    """Result of index building."""
    fts_count: int
    chroma_count: int
    diagnostics: dict[str, list[str]]


def _init_fts_db(db_path: Path) -> None:
    """Initialize FTS5 database."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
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
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chunk_metadata (
                chunk_id TEXT PRIMARY KEY,
                snapshot_id TEXT NOT NULL,
                path TEXT NOT NULL,
                start_line INTEGER NOT NULL,
                end_line INTEGER NOT NULL,
                symbol_id TEXT,
                content_hash TEXT NOT NULL
            )
        """)
        conn.commit()


def _init_chroma_client(chroma_path: Path) -> chromadb.Client:
    """Initialize ChromaDB client."""
    chroma_path.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(chroma_path))


def build_indexes(
    chunks: list[Chunk],
    snapshot_id: SnapshotId,
    storage_root: Path,
) -> IndexResult:
    """Build FTS5 and Chroma indexes for a snapshot."""
    diagnostics = {"errors": [], "warnings": []}

    # Initialize databases
    fts_db_path = storage_root / "search.db"
    chroma_path = storage_root / "chroma"
    _init_fts_db(fts_db_path)
    chroma_client = _init_chroma_client(chroma_path)

    # Create or get collection
    collection_name = f"snapshot_{snapshot_id}"
    try:
        collection = chroma_client.get_collection(collection_name)
    except Exception:
        collection = chroma_client.create_collection(
            name=collection_name,
            metadata={"snapshot_id": snapshot_id, "hnsw:space": "cosine"},
        )

    # Filter chunks for this snapshot
    snapshot_chunks = [c for c in chunks if c.snapshot_id == snapshot_id]

    if not snapshot_chunks:
        diagnostics["warnings"].append(f"No chunks for snapshot {snapshot_id}")
        return IndexResult(fts_count=0, chroma_count=0, diagnostics=diagnostics)

    # Build FTS5 index
    fts_count = 0
    with sqlite3.connect(fts_db_path) as conn:
        # Clear existing entries for this snapshot
        conn.execute("DELETE FROM chunks_fts WHERE snapshot_id = ?", (snapshot_id,))
        conn.execute("DELETE FROM chunk_metadata WHERE snapshot_id = ?", (snapshot_id,))

        for chunk in snapshot_chunks:
            conn.execute(
                """
                INSERT INTO chunks_fts (chunk_id, snapshot_id, path, text, symbol_id, content_hash)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk.chunk_id,
                    snapshot_id,
                    chunk.path,
                    chunk.text,
                    chunk.symbol_id or "",
                    chunk.content_hash,
                ),
            )
            conn.execute(
                """
                INSERT INTO chunk_metadata (chunk_id, snapshot_id, path, start_line, end_line, symbol_id, content_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk.chunk_id,
                    snapshot_id,
                    chunk.path,
                    chunk.start_line,
                    chunk.end_line,
                    chunk.symbol_id or "",
                    chunk.content_hash,
                ),
            )
            fts_count += 1
        conn.commit()

    # Build Chroma index
    # Use a simple embedding approach - for now use hash-based pseudo-embeddings
    # In production, this would use a real embedding model
    chroma_count = 0
    try:
        ids = [c.chunk_id for c in snapshot_chunks]
        documents = [c.text for c in snapshot_chunks]
        metadatas = [
            {
                "snapshot_id": snapshot_id,
                "path": c.path,
                "start_line": c.start_line,
                "end_line": c.end_line,
                "symbol_id": c.symbol_id or "",
                "content_hash": c.content_hash,
            }
            for c in snapshot_chunks
        ]

        # Simple pseudo-embeddings based on content hash
        # This is a placeholder - real implementation would use sentence-transformers
        embeddings = []
        for c in snapshot_chunks:
            # Create a deterministic pseudo-embedding from content hash
            hash_bytes = bytes.fromhex(c.content_hash[:32])
            # Pad or truncate to 384 dimensions (common embedding size)
            embedding = []
            for i in range(384):
                embedding.append(hash_bytes[i % len(hash_bytes)] / 255.0)
            embeddings.append(embedding)

        collection.add(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
            embeddings=embeddings,
        )
        chroma_count = len(snapshot_chunks)
    except Exception as e:
        diagnostics["errors"].append(f"Chroma indexing failed: {e}")

    return IndexResult(fts_count=fts_count, chroma_count=chroma_count, diagnostics=diagnostics)