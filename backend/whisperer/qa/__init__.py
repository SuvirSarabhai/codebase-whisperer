"""
Provider adapter, prompt assembly, response schema, citation validator.

Implements FR-05 per Document 01.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any

from whisperer.contracts import (
    AskRequest,
    AskResponse,
    Chunk,
    ChunkId,
    QAResult,
    QAStatus,
    RetrievalMode,
    SnapshotId,
    WhispererError,
    ErrorCode,
)


# ──────────────────────────────────────────────────────────────────────
# Configuration
# ──────────────────────────────────────────────────────────────────────

MAX_CONTEXT_TOKENS = 4000
GENERATION_TIMEOUT = 45
MAX_RETRIES = 1

PROVIDER = os.environ.get("WHISPERER_PROVIDER", "none")  # "groq", "gemini", "none"
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-1.5-flash")


# ──────────────────────────────────────────────────────────────────────
# Prompt assembly
# ──────────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are Codebase Whisperer, a repository intelligence assistant.
Answer the user's question using ONLY the provided evidence chunks.
Each chunk has a chunk_id. Cite evidence by including chunk_ids in your answer.
If the evidence is insufficient, say so explicitly.
Do not hallucinate or use outside knowledge.
Format your response as JSON with fields: answer (string), citations (array of chunk_ids), status (answered|insufficient_evidence)."""

USER_PROMPT_TEMPLATE = """Question: {question}

Evidence chunks:
{evidence}

Answer in JSON format."""


def _estimate_tokens(text: str) -> int:
    """Rough token estimate: ~4 chars per token."""
    return len(text) // 4


def assemble_context(chunks: list[Chunk], max_tokens: int = MAX_CONTEXT_TOKENS) -> tuple[str, list[ChunkId]]:
    """Assemble evidence context within token budget."""
    context_parts = []
    used_ids: list[ChunkId] = []
    token_count = 0

    for chunk in chunks:
        chunk_header = f"[chunk_id: {chunk.chunk_id}] {chunk.path}:{chunk.start_line}-{chunk.end_line}\n"
        chunk_text = chunk.text
        chunk_tokens = _estimate_tokens(chunk_header + chunk_text)

        if token_count + chunk_tokens > max_tokens:
            break

        context_parts.append(chunk_header + chunk_text)
        used_ids.append(chunk.chunk_id)
        token_count += chunk_tokens

    return "\n---\n".join(context_parts), used_ids


# ──────────────────────────────────────────────────────────────────────
# Provider adapters
# ──────────────────────────────────────────────────────────────────────

@dataclass(slots=True)
class GenerationResult:
    answer: str
    citations: list[ChunkId]
    status: QAStatus
    raw_response: str


def _call_groq(prompt: str, timeout: int = GENERATION_TIMEOUT) -> str:
    """Call Groq API."""
    try:
        import httpx
    except ImportError:
        raise WhispererError(ErrorCode.UNAVAILABLE, "httpx not installed")

    if not GROQ_API_KEY:
        raise WhispererError(ErrorCode.UNAVAILABLE, "GROQ_API_KEY not set")

    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 1024,
        "response_format": {"type": "json_object"},
    }

    with httpx.Client(timeout=timeout) as client:
        resp = client.post("https://api.groq.com/openai/v1/chat/completions", headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]


def _call_gemini(prompt: str, timeout: int = GENERATION_TIMEOUT) -> str:
    """Call Gemini API."""
    try:
        import httpx
    except ImportError:
        raise WhispererError(ErrorCode.UNAVAILABLE, "httpx not installed")

    if not GEMINI_API_KEY:
        raise WhispererError(ErrorCode.UNAVAILABLE, "GEMINI_API_KEY not set")

    headers = {"Content-Type": "application/json"}
    payload = {
        "contents": [{"parts": [{"text": SYSTEM_PROMPT + "\n\n" + prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 1024,
            "responseMimeType": "application/json",
        },
    }

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"

    with httpx.Client(timeout=timeout) as client:
        resp = client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]


def generate_answer(
    chunks: list[Chunk],
    question: str,
    provider: str = PROVIDER,
) -> GenerationResult:
    """Generate answer using selected provider."""
    context, used_ids = assemble_context(chunks)

    prompt = USER_PROMPT_TEMPLATE.format(question=question, evidence=context)

    last_error: Exception | None = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            if provider == "groq":
                raw = _call_groq(prompt)
            elif provider == "gemini":
                raw = _call_gemini(prompt)
            else:
                return GenerationResult(
                    answer="",
                    citations=[],
                    status=QAStatus.GENERATION_UNAVAILABLE,
                    raw_response="No provider configured",
                )

            # Parse JSON response
            try:
                parsed = json.loads(raw)
                answer = parsed.get("answer", "")
                citations = parsed.get("citations", [])
                status_str = parsed.get("status", "answered")
                status = QAStatus(status_str) if status_str in QAStatus._value2member_map_ else QAStatus.ANSWERED
            except (json.JSONDecodeError, KeyError):
                # Malformed - retry once
                if attempt < MAX_RETRIES:
                    continue
                return GenerationResult(
                    answer="",
                    citations=[],
                    status=QAStatus.GENERATION_UNAVAILABLE,
                    raw_response=raw,
                )

            # Validate citations against provided context
            valid_citations = [c for c in citations if c in used_ids]
            invalid_count = len(citations) - len(valid_citations)

            return GenerationResult(
                answer=answer,
                citations=valid_citations,
                status=status,
                raw_response=raw,
            )

        except Exception as e:
            last_error = e
            if attempt < MAX_RETRIES:
                continue

    return GenerationResult(
        answer="",
        citations=[],
        status=QAStatus.GENERATION_UNAVAILABLE,
        raw_response=str(last_error),
    )


# ──────────────────────────────────────────────────────────────────────
# Citation validation
# ──────────────────────────────────────────────────────────────────────

CITATION_PATTERN = re.compile(r"chunk_[a-f0-9]{16}")


def validate_citations(
    answer: str,
    provided_chunk_ids: list[ChunkId],
    snapshot_id: SnapshotId,
) -> tuple[list[ChunkId], list[str]]:
    """Extract and validate citation IDs from answer text."""
    found = CITATION_PATTERN.findall(answer)
    valid = [cid for cid in found if cid in provided_chunk_ids]
    invalid = [cid for cid in found if cid not in provided_chunk_ids]
    return valid, invalid


# ──────────────────────────────────────────────────────────────────────
# Main Q&A function
# ──────────────────────────────────────────────────────────────────────

def ask(
    request: AskRequest,
    chunks: list[Chunk],
    retrieval_provenance: dict[str, Any],
) -> AskResponse:
    """Main Q&A entry point."""
    # Check provider availability
    if PROVIDER == "none":
        return AskResponse(
            result=QAResult(
                snapshot_id=request.snapshot_id,
                status=QAStatus.GENERATION_UNAVAILABLE,
                answer=None,
                citations=[],
                retrieval_mode=request.mode,
                evidence=[{"chunk_id": c.chunk_id, "path": c.path, "span": (c.start_line, c.end_line)} for c in chunks],
                diagnostics=["No LLM provider configured (WHISPERER_PROVIDER=none)"],
            )
        )

    # Generate
    gen_result = generate_answer(chunks, request.question, PROVIDER)

    # Validate citations
    provided_ids = [c.chunk_id for c in chunks]
    valid_citations, invalid_citations = validate_citations(gen_result.answer, provided_ids, request.snapshot_id)

    diagnostics = list(retrieval_provenance.get("diagnostics", []))
    if invalid_citations:
        diagnostics.append(f"Invalid citations filtered: {invalid_citations}")
    if gen_result.status == QAStatus.GENERATION_UNAVAILABLE:
        diagnostics.append(f"Generation failed: {gen_result.raw_response}")

    return AskResponse(
        result=QAResult(
            snapshot_id=request.snapshot_id,
            status=gen_result.status if gen_result.status != QAStatus.GENERATION_UNAVAILABLE else QAStatus.GENERATION_UNAVAILABLE,
            answer=gen_result.answer if gen_result.status == QAStatus.ANSWERED else None,
            citations=[{"chunk_id": cid} for cid in valid_citations],
            retrieval_mode=request.mode,
            evidence=[{"chunk_id": c.chunk_id, "path": c.path, "span": (c.start_line, c.end_line)} for c in chunks],
            diagnostics=diagnostics,
        )
    )