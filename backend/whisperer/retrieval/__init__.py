"""
Chunker, FTS5, embeddings, vector index, fusion and graph expansion.

Implements FR-02, FR-04, FR-06 per Document 01.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import chromadb
    from sentence_transformers import SentenceTransformer

from whisperer.contracts import (
    Chunk,
    ChunkId,
    Edge,
    EdgeKind,
    ManifestEntry,
    Node,
    NodeKind,
    Resolution,
    RetrievalMode,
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
    lines = text.splitlines(keepends=True)
    if len(lines) <= max_lines:
        return [(1, len(lines), text)]

    chunks = []
    start = 0
    while start < len(lines):
        end = min(start + max_lines, len(lines))
        chunk_text = "".join(lines[start:end])
        chunks.append((start + 1, end, chunk_text))
        if end == len(lines):
            break
        start += max_lines - overlap
    return chunks


def create_chunks(
    snapshot_id: SnapshotId,
    nodes: list[Node],
    repo_root: Path,
    manifest: list[ManifestEntry] | None = None,
) -> ChunkResult:
    """Create source-span chunks for Python symbols and Markdown headings."""
    chunks: list[Chunk] = []
    diagnostics: list[str] = []

    entries = {entry.relative_path: entry for entry in manifest or []}
    spans = [
        (node.path, node.start_line, node.end_line, node.symbol_id)
        for node in nodes
        if node.kind != NodeKind.FILE
    ]
    spans.extend(
        (entry.relative_path, 1, None, None)
        for entry in entries.values()
        if entry.kind == "markdown"
    )
    sources = {}
    for path, start, end, symbol_id in spans:
        if path not in sources:
            try:
                source_path = (
                    Path(entries[path].immutable_location)
                    if manifest is not None
                    else repo_root / path
                )
                sources[path] = source_path.read_bytes().decode("utf-8").splitlines(keepends=True)
            except (OSError, UnicodeError, KeyError):
                diagnostics.append(f"Cannot read captured source: {path}")
                sources[path] = []
        lines = sources[path]
        if symbol_id is None:
            boundaries = sorted(
                {0, len(lines), *(i for i, line in enumerate(lines) if line.startswith("#"))}
            )
            sections = [
                (offset + 1, "".join(lines[offset:stop]))
                for offset, stop in zip(boundaries, boundaries[1:], strict=False)
            ]
        else:
            sections = [(start, "".join(lines[start - 1 : end]))]
        for start, chunk_text in sections:
            if len(chunk_text.strip()) == 0:
                continue

            for c_start, c_end, c_text in _split_long_chunk(
                chunk_text, CHUNK_MAX_LINES, CHUNK_OVERLAP_LINES
            ):
                # Convert to absolute line numbers
                abs_start = start + c_start - 1
                abs_end = start + c_end - 1
                identity = f"{snapshot_id}:{path}:{abs_start}:{abs_end}:{symbol_id}"
                chunk_id = f"chunk_{hashlib.sha256(identity.encode()).hexdigest()[:16]}"
                chunks.append(
                    Chunk(
                        chunk_id=chunk_id,
                        snapshot_id=snapshot_id,
                        path=path,
                        start_line=abs_start,
                        end_line=abs_end,
                        symbol_id=symbol_id,
                        content_hash=hashlib.sha256(c_text.encode()).hexdigest(),
                        text=c_text,
                    )
                )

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
        conn.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (chunk.chunk_id,))
        conn.execute(
            "INSERT INTO chunks_fts (chunk_id, snapshot_id, path, symbol_id, content) "
            "VALUES (?, ?, ?, ?, ?)",
            (chunk.chunk_id, chunk.snapshot_id, chunk.path, chunk.symbol_id or "", chunk.text),
        )
        conn.execute(
            "INSERT OR REPLACE INTO chunks_meta "
            "(chunk_id, snapshot_id, path, start_line, end_line, symbol_id, content_hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                chunk.chunk_id,
                chunk.snapshot_id,
                chunk.path,
                chunk.start_line,
                chunk.end_line,
                chunk.symbol_id or "",
                chunk.content_hash,
            ),
        )
    conn.commit()


def search_fts(
    conn: sqlite3.Connection,
    snapshot_id: SnapshotId,
    query: str,
    k: int = DEFAULT_TOP_K,
) -> list[tuple[ChunkId, float]]:
    """BM25 search via FTS5."""
    terms = re.findall(r"[^\W_]+", query)
    if not terms:
        return []
    escaped = " OR ".join(f'"{term}"' for term in terms[:64])

    cursor = conn.execute(
        """
        SELECT chunk_id, rank
        FROM chunks_fts
        WHERE snapshot_id = ? AND chunks_fts MATCH ?
        ORDER BY rank, chunk_id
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

    def close(self) -> None:
        self.client.close()


@lru_cache(maxsize=1)
def _embedding_model() -> SentenceTransformer:
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(EMBEDDING_MODEL, device="cpu", trust_remote_code=False)


def init_vector_index(
    persist_dir: Path,
    snapshot_id: SnapshotId,
    *,
    create: bool = True,
) -> VectorIndex:
    """Initialize ChromaDB persistent client and snapshot-scoped collection."""
    import chromadb
    from chromadb.config import Settings

    if not create and not (persist_dir / "chroma.sqlite3").is_file():
        raise FileNotFoundError("Snapshot vector index is missing")
    model = _embedding_model()
    client = chromadb.PersistentClient(
        path=str(persist_dir.resolve()),
        settings=Settings(anonymized_telemetry=False),
    )
    try:
        name = f"snapshot_{snapshot_id}"
        if create:
            collection = client.get_or_create_collection(
                name=name,
                metadata={"snapshot_id": snapshot_id},
            )
        else:
            collection = client.get_collection(name)
    except BaseException:
        client.close()
        raise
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
    index.collection.upsert(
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
    return list(zip(results["ids"][0], results["distances"][0], strict=False))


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
    provenance: dict[str, dict] | None = None,
) -> list[ChunkId]:
    """One-hop graph expansion from seed chunks via resolved edges."""
    chunk_by_id = {c.chunk_id: c for c in chunks}
    symbol_to_chunks: dict[SymbolId, list[ChunkId]] = {}
    for c in chunks:
        if c.symbol_id:
            symbol_to_chunks.setdefault(c.symbol_id, []).append(c.chunk_id)

    # Build adjacency from resolved edges
    adj: dict[SymbolId, list[tuple[SymbolId, Edge]]] = {}
    for edge in edges:
        if (
            edge.resolution != Resolution.RESOLVED
            or not edge.target_id
            or edge.kind not in {EdgeKind.CALLS, EdgeKind.IMPORTS, EdgeKind.INHERITS}
        ):
            continue
        adj.setdefault(edge.source_id, []).append((edge.target_id, edge))
        adj.setdefault(edge.target_id, []).append(
            (edge.source_id, edge)
        )  # undirected for expansion

    expanded = dict.fromkeys(seed_chunk_ids[:max_seeds])
    frontier = list(expanded)

    for _ in range(max_hops):
        if len(expanded) >= expansion_cap + min(len(seed_chunk_ids), max_seeds):
            break
        next_frontier: list[ChunkId] = []
        for cid in frontier:
            chunk = chunk_by_id.get(cid)
            if not chunk or not chunk.symbol_id:
                continue
            for neighbor_sym, edge in sorted(
                adj.get(chunk.symbol_id, []),
                key=lambda item: (
                    item[1].kind != EdgeKind.CALLS,
                    item[1].target_id != chunk.symbol_id,
                    item[0],
                    item[1].edge_id,
                ),
            ):
                for neighbor_cid in sorted(symbol_to_chunks.get(neighbor_sym, [])):
                    if neighbor_cid not in expanded:
                        expanded[neighbor_cid] = None
                        if provenance is not None:
                            provenance[neighbor_cid] = {
                                "seed_chunk_id": cid,
                                "edge_id": edge.edge_id,
                                "kind": edge.kind.value,
                                "path": edge.path,
                                "span": edge.span,
                            }
                        next_frontier.append(neighbor_cid)
                        if len(expanded) >= expansion_cap + min(len(seed_chunk_ids), max_seeds):
                            break
                if len(expanded) >= expansion_cap + min(len(seed_chunk_ids), max_seeds):
                    break
        frontier = next_frontier
        if not frontier:
            break

    return list(expanded)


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
    vector_index: VectorIndex | None,
) -> RetrievalResult:
    """Unified retrieval entry point."""
    provenance = {"mode": mode.value, "query": query, "k": k}

    if vector_index is None and mode != RetrievalMode.KEYWORD:
        provenance["diagnostics"] = ["Vector index unavailable; using keyword retrieval"]
        results = search_fts(fts_conn, snapshot.snapshot_id, query, k)
        return RetrievalResult(
            [item[0] for item in results],
            [item[1] for item in results],
            {**provenance, "source": "fts"},
        )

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
    kw_results = search_fts(fts_conn, snapshot.snapshot_id, query, DEFAULT_TOP_K)
    vec_results = search_vector(vector_index, snapshot.snapshot_id, query, DEFAULT_TOP_K)
    fused = rrf_fuse(kw_results, vec_results)

    if mode == RetrievalMode.HYBRID:
        return RetrievalResult(
            chunk_ids=[r[0] for r in fused[:k]],
            scores=[r[1] for r in fused[:k]],
            provenance={
                **provenance,
                "source": "rrf",
                "keyword_count": len(kw_results),
                "vector_count": len(vec_results),
            },
        )

    # Match code names even when a natural-language question uses a plain name.
    identifiers = set(re.findall(r"\b[^\W\d]\w*\b", query))
    qualified_names = set(re.findall(r"\b[^\W\d]\w*(?:\.[^\W\d]\w*)+\b", query))
    qualified_matches = {
        node.qualified_name for node in nodes
        if node.snapshot_id == snapshot.snapshot_id
        and node.kind in {NodeKind.FUNCTION, NodeKind.METHOD, NodeKind.CLASS}
        and node.qualified_name in qualified_names
    }
    qualified_short_names = {name.rsplit(".", 1)[-1] for name in qualified_matches}
    explicit = {name for name in identifiers if "_" in name or len(identifiers) == 1}
    explicit.update(qualified_short_names)
    explicit.update(
        quoted or invoked
        for quoted, invoked in re.findall(r"`(?:\w+\.)*(\w+)`|\b(\w+)\s*\(", query)
    )
    candidates = explicit | (
        identifiers
        - {
            "a",
            "an",
            "get",
            "is",
            "of",
            "run",
            "the",
            "to",
            "use",
            "what",
            "when",
            "where",
        }
    )
    matched = {
        node.symbol_id: node
        for node in nodes
        if node.snapshot_id == snapshot.snapshot_id
        and node.kind in {NodeKind.FUNCTION, NodeKind.METHOD, NodeKind.CLASS}
        and node.qualified_name.rsplit(".", 1)[-1] in candidates
    }
    explicitly_matched = {
        key: node
        for key, node in matched.items()
        if node.qualified_name.rsplit(".", 1)[-1] in explicit
    }
    matched = explicitly_matched or matched
    matched = {
        key: node for key, node in matched.items()
        if node.qualified_name in qualified_matches
        or node.qualified_name.rsplit(".", 1)[-1] not in qualified_short_names
    }
    exact_by_symbol: dict[SymbolId, ChunkId] = {}
    for chunk in chunks:
        node = matched.get(chunk.symbol_id)
        if (
            node
            and chunk.snapshot_id == snapshot.snapshot_id
            and chunk.start_line == node.start_line
        ):
            exact_by_symbol.setdefault(node.symbol_id, chunk.chunk_id)
    exact = [
        exact_by_symbol[symbol_id]
        for symbol_id in sorted(
            exact_by_symbol,
            key=lambda key: (
                Path(matched[key].path).name not in query,
                -len(matched[key].qualified_name.rsplit(".", 1)[-1]),
                matched[key].path,
                matched[key].start_line,
            ),
        )[:GRAPH_SEEDS]
    ]
    seeds = list(dict.fromkeys([*exact, *(row[0] for row in fused)]))[:GRAPH_SEEDS]
    origins: dict[str, dict] = {}
    expanded = graph_expand(seeds, chunks, nodes, edges, provenance=origins)
    names = {node.symbol_id: node.qualified_name for node in nodes}
    exact_symbols = {
        symbol_id for symbol_id, chunk_id in exact_by_symbol.items() if chunk_id in exact
    }
    callers: dict[SymbolId, list[Chunk]] = {}
    for chunk in chunks:
        if chunk.symbol_id and chunk.snapshot_id == snapshot.snapshot_id:
            callers.setdefault(chunk.symbol_id, []).append(chunk)
    direct_calls = []
    outgoing_calls = []
    for edge in edges:
        if (
            edge.kind != EdgeKind.CALLS
            or edge.snapshot_id != snapshot.snapshot_id
            or edge.resolution != Resolution.RESOLVED
            or (edge.target_id not in exact_symbols and edge.source_id not in exact_symbols)
            or not edge.path
            or not edge.span
        ):
            continue
        excerpt = next(
            (
                chunk
                for chunk in callers.get(edge.source_id, [])
                if chunk.path == edge.path and chunk.start_line <= edge.span[0] <= chunk.end_line
            ),
            None,
        )
        call = {
            "edge_id": edge.edge_id,
            "kind": edge.kind.value,
            "source_name": names.get(edge.source_id),
            "target_name": names.get(edge.target_id),
            "path": edge.path,
            "span": edge.span,
            "chunk_id": excerpt.chunk_id if excerpt else None,
        }
        if edge.target_id in exact_symbols:
            direct_calls.append(call)
        if edge.source_id in exact_symbols:
            outgoing_calls.append(call)
    more_direct_calls = len(direct_calls) > GRAPH_EXPANSION_CAP
    more_outgoing_calls = len(outgoing_calls) > GRAPH_EXPANSION_CAP
    for calls in (direct_calls, outgoing_calls):
        calls.sort(key=lambda item: (item["path"], item["span"], item["edge_id"]))
        del calls[GRAPH_EXPANSION_CAP:]
    scores = dict(fused)
    neighbors = [
        chunk_id
        for chunk_id in expanded
        if chunk_id not in seeds and chunk_id not in [item[0] for item in fused[:k]]
    ]
    seed_count = min(len(seeds), k if k == 1 else k - 1)
    exact_calls = [
        chunk_id
        for chunk_id, origin in origins.items()
        if origin["seed_chunk_id"] in exact and origin["kind"] == EdgeKind.CALLS.value
    ]
    caller_ids = [item["chunk_id"] for item in direct_calls if item["chunk_id"]]
    ranked = list(
        dict.fromkeys([*exact, *caller_ids, *exact_calls, *seeds[:seed_count], *neighbors, *scores])
    )[:k]
    return RetrievalResult(
        chunk_ids=ranked,
        scores=[scores.get(chunk_id, 0.0) for chunk_id in ranked],
        provenance={
            **provenance,
            "source": "graph",
            "seeds": seeds,
            "exact_symbol_seeds": exact,
            "focus_symbols": [names[key] for key in exact_by_symbol if key in exact_symbols],
            "direct_calls": direct_calls,
            "direct_calls_truncated": more_direct_calls,
            "outgoing_calls": outgoing_calls,
            "outgoing_calls_truncated": more_outgoing_calls,
            "expanded": {chunk_id: origins[chunk_id] for chunk_id in ranked if chunk_id in origins},
            "ranks": {chunk_id: rank for rank, chunk_id in enumerate(ranked, 1)},
            "truncated": len(set(scores) | set(expanded)) > k,
        },
    )
