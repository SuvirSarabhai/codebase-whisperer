"""Prompt assembly for Q&A."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from whisperer.contracts import (
    Chunk,
    SnapshotId,
)
from whisperer.retrieval.search import SearchResult


@dataclass(frozen=True)
class PromptResult:
    """Result of prompt assembly."""
    prompt: str
    context_chunks: list[Chunk]
    token_estimate: int


MAX_CONTEXT_TOKENS = 4000
TOKENS_PER_CHAR = 0.25  # Rough estimate


def _estimate_tokens(text: str) -> int:
    """Rough token estimation."""
    return int(len(text) * TOKENS_PER_CHAR)


def assemble_prompt(
    question: str,
    search_result: SearchResult,
    snapshot_id: SnapshotId,
    max_tokens: int = MAX_CONTEXT_TOKENS,
) -> PromptResult:
    """Assemble a prompt with context chunks."""
    context_chunks = search_result.chunks

    # Build context sections
    context_parts = []
    total_tokens = 0

    # Add system prompt
    system_prompt = (
        "You are Codebase Whisperer, a repository analysis assistant. "
        "Answer the question using ONLY the provided context. "
        "If the context is insufficient, say so explicitly. "
        "Cite sources using [chunk_id] format. "
        "Do not make up information not in the context."
    )
    total_tokens += _estimate_tokens(system_prompt)

    # Add context chunks
    for i, chunk in enumerate(context_chunks):
        chunk_header = f"\n--- Source {i+1} [{chunk.chunk_id}] ---\n"
        chunk_content = f"File: {chunk.path}, Lines: {chunk.start_line}-{chunk.end_line}\n"
        chunk_content += chunk.text

        chunk_tokens = _estimate_tokens(chunk_header + chunk_content)
        if total_tokens + chunk_tokens > max_tokens:
            break

        context_parts.append(chunk_header + chunk_content)
        total_tokens += chunk_tokens

    # Build final prompt
    context_str = "".join(context_parts)

    prompt = f"{system_prompt}\n\nContext:\n{context_str}\n\nQuestion: {question}\n\nAnswer:"

    total_tokens += _estimate_tokens(question) + 50  # Extra for "Answer:" and formatting

    return PromptResult(
        prompt=prompt,
        context_chunks=context_chunks[:len(context_parts)],
        token_estimate=total_tokens,
    )