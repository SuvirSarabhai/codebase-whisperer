"""Source chunking for retrieval."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from whisperer.contracts import (
    Chunk,
    ChunkId,
    SnapshotId,
    SymbolId,
)
from whisperer.graph.ast_extract import SymbolInfo


@dataclass(frozen=True)
class ChunkResult:
    """Result of chunking."""
    chunks: list[Chunk]
    diagnostics: dict[str, list[str]]


def _make_chunk_id(snapshot_id: SnapshotId, path: str, start_line: int, end_line: int) -> ChunkId:
    """Create a deterministic chunk ID."""
    import hashlib
    content = f"{snapshot_id}|{path}|{start_line}|{end_line}"
    return ChunkId(hashlib.sha256(content.encode()).hexdigest()[:64])


def _chunk_text(
    text: str,
    path: str,
    symbol_id: Optional[SymbolId],
    snapshot_id: SnapshotId,
    max_lines: int = 120,
    overlap: int = 15,
) -> list[Chunk]:
    """Split text into overlapping chunks."""
    lines = text.splitlines(keepends=True)
    chunks = []

    if len(lines) <= max_lines:
        # Single chunk
        content_hash = hashlib.sha256(text.encode()).hexdigest()[:64]
        chunk = Chunk(
            chunk_id=_make_chunk_id(snapshot_id, path, 1, len(lines)),
            snapshot_id=snapshot_id,
            path=path,
            start_line=1,
            end_line=len(lines),
            symbol_id=symbol_id,
            content_hash=content_hash,
            text=text,
        )
        chunks.append(chunk)
    else:
        # Multiple overlapping chunks
        start = 0
        chunk_num = 0
        while start < len(lines):
            end = min(start + max_lines, len(lines))
            chunk_text = "".join(lines[start:end])
            content_hash = hashlib.sha256(chunk_text.encode()).hexdigest()[:64]

            chunk = Chunk(
                chunk_id=_make_chunk_id(snapshot_id, path, start + 1, end),
                snapshot_id=snapshot_id,
                path=path,
                start_line=start + 1,
                end_line=end,
                symbol_id=symbol_id,
                content_hash=content_hash,
                text=chunk_text,
            )
            chunks.append(chunk)

            if end >= len(lines):
                break
            start += max_lines - overlap
            chunk_num += 1

    return chunks


def chunk_symbols(
    symbols: list[SymbolInfo],
    snapshot_id: SnapshotId,
    storage_root: Path,
    manifest_entries: list,
) -> ChunkResult:
    """Create chunks for all symbols."""
    import hashlib

    diagnostics = {"errors": [], "warnings": []}
    all_chunks: list[Chunk] = []

    # Build a map of path -> manifest entry for content retrieval
    entry_by_path = {e.relative_path: e for e in manifest_entries}

    for symbol in symbols:
        if symbol.kind.value == "module":
            continue  # Skip modules, they'll be chunked via their symbols

        entry = entry_by_path.get(symbol.path)
        if entry is None:
            diagnostics["errors"].append(f"No manifest entry for {symbol.path}")
            continue

        if entry.kind != "python":
            continue

        content_path = storage_root / entry.content_location
        try:
            content = content_path.read_text(encoding="utf-8")
        except Exception as e:
            diagnostics["errors"].append(f"Failed to read {symbol.path}: {e}")
            continue

        # Extract the symbol's source span
        lines = content.splitlines(keepends=True)
        start_idx = symbol.start_line - 1
        end_idx = min(symbol.end_line, len(lines))
        symbol_text = "".join(lines[start_idx:end_idx])

        # Chunk the symbol text
        chunks = _chunk_text(
            symbol_text,
            symbol.path,
            symbol.symbol_id,
            snapshot_id,
        )
        all_chunks.extend(chunks)

    # Also chunk markdown files
    for entry in manifest_entries:
        if entry.kind == "markdown":
            content_path = storage_root / entry.content_location
            try:
                content = content_path.read_text(encoding="utf-8")
            except Exception as e:
                diagnostics["errors"].append(f"Failed to read {entry.relative_path}: {e}")
                continue

            chunks = _chunk_text(
                content,
                entry.relative_path,
                None,
                snapshot_id,
            )
            all_chunks.extend(chunks)

    return ChunkResult(chunks=all_chunks, diagnostics=diagnostics)