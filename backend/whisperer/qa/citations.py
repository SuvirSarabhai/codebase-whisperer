"""Citation validation for Q&A results."""

from __future__ import annotations

from dataclasses import dataclass

from whisperer.contracts import (
    Chunk,
    QAStatus,
    SnapshotId,
)


@dataclass(frozen=True)
class CitationValidationResult:
    """Result of citation validation."""

    valid: bool
    valid_citations: list[dict]
    invalid_citations: list[dict]
    missing_chunks: list[str]
    status: QAStatus


def validate_citations(
    answer: str | None,
    citations: list[dict],
    context_chunks: list[Chunk],
    snapshot_id: SnapshotId,
) -> CitationValidationResult:
    """Validate that all citations refer to provided context chunks."""
    valid_citations = []
    invalid_citations = []
    missing_chunks = []

    # Build chunk ID set for quick lookup
    chunk_ids = {c.chunk_id for c in context_chunks}

    for citation in citations:
        chunk_id = citation.get("chunk_id")
        if not chunk_id:
            invalid_citations.append(
                {
                    "citation": citation,
                    "reason": "Missing chunk_id",
                }
            )
            continue

        if chunk_id in chunk_ids:
            valid_citations.append(citation)
        else:
            missing_chunks.append(chunk_id)
            invalid_citations.append(
                {
                    "citation": citation,
                    "reason": f"Chunk ID not in provided context: {chunk_id}",
                }
            )

    # Determine status
    if not answer:
        status = QAStatus.INSUFFICIENT_EVIDENCE
    elif invalid_citations and not valid_citations:
        status = QAStatus.GENERATION_UNAVAILABLE
    elif invalid_citations:
        status = QAStatus.ANSWERED  # Partial validity
    else:
        status = QAStatus.ANSWERED

    valid = len(invalid_citations) == 0

    return CitationValidationResult(
        valid=valid,
        valid_citations=valid_citations,
        invalid_citations=invalid_citations,
        missing_chunks=missing_chunks,
        status=status,
    )
