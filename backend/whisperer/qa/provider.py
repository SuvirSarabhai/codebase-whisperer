"""Provider adapter for LLM-based Q&A."""

from __future__ import annotations

from dataclasses import dataclass

from whisperer.contracts import (
    Chunk,
    QAStatus,
    SnapshotId,
)


@dataclass(frozen=True)
class ProviderResult:
    """Result from the provider."""

    answer: str | None
    citations: list[dict]
    status: QAStatus
    error: str | None = None


class ProviderAdapter:
    """Abstract base for provider adapters."""

    def __init__(self, model: str):
        self.model = model

    async def generate(
        self,
        prompt: str,
        context_chunks: list[Chunk],
        snapshot_id: SnapshotId,
        max_tokens: int = 4000,
        timeout: float = 45.0,
    ) -> ProviderResult:
        """Generate an answer from the provider."""
        raise NotImplementedError


class MockProvider(ProviderAdapter):
    """Mock provider for testing."""

    def __init__(self):
        super().__init__("mock")

    async def generate(
        self,
        prompt: str,
        context_chunks: list[Chunk],
        snapshot_id: SnapshotId,
        max_tokens: int = 4000,
        timeout: float = 45.0,
    ) -> ProviderResult:
        # Simple mock that returns a canned response
        if not context_chunks:
            return ProviderResult(
                answer=None,
                citations=[],
                status=QAStatus.INSUFFICIENT_EVIDENCE,
                error="No context provided",
            )

        # Create a simple answer based on context
        answer = "Based on the provided context, "
        if len(context_chunks) == 1:
            answer += f"the code in {context_chunks[0].path} shows relevant information."
        else:
            paths = ", ".join(sorted({chunk.path for chunk in context_chunks}))
            answer += f"multiple files ({paths}) contain relevant information."

        # Create mock citations
        citations = []
        for _i, chunk in enumerate(context_chunks[:3]):  # Max 3 citations
            citations.append(
                {
                    "chunk_id": chunk.chunk_id,
                    "path": chunk.path,
                    "start_line": chunk.start_line,
                    "end_line": chunk.end_line,
                    "text": chunk.text[:200],
                }
            )

        return ProviderResult(
            answer=answer,
            citations=citations,
            status=QAStatus.ANSWERED,
        )


def get_provider(provider_name: str = "mock") -> ProviderAdapter:
    """Get a provider adapter by name."""
    if provider_name == "mock":
        return MockProvider()
    elif provider_name == "groq":
        from .groq_provider import GroqProvider

        return GroqProvider()
    elif provider_name == "gemini":
        from .gemini_provider import GeminiProvider

        return GeminiProvider()
    else:
        raise ValueError(f"Unknown provider: {provider_name}")
