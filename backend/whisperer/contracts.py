"""
Versioned schemas and typed errors for Codebase Whisperer.

All core data contracts are defined here. Changes require coordinated review.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, StringConstraints

# ──────────────────────────────────────────────────────────────────────
# Identifiers and enums
# ──────────────────────────────────────────────────────────────────────

RepoId = Annotated[str, StringConstraints(pattern=r"^repo_[a-f0-9]{16}$")]
SnapshotId = Annotated[str, StringConstraints(pattern=r"^snap_[a-f0-9]{16}$")]
SymbolId = Annotated[str, StringConstraints(pattern=r"^sym_[a-f0-9]{16}$")]
EdgeId = Annotated[str, StringConstraints(pattern=r"^edge_[a-f0-9]{16}$")]
ChunkId = Annotated[str, StringConstraints(pattern=r"^chunk_[a-f0-9]{16}$")]
FindingId = Annotated[str, StringConstraints(pattern=r"^finding_[a-f0-9]{16}$")]
ReportId = Annotated[str, StringConstraints(pattern=r"^report_[a-f0-9]{16}$")]


class SourceKind(StrEnum):
    LOCAL = "local"
    GITHUB = "github"


class SnapshotMode(StrEnum):
    BASE = "base"
    WORKTREE = "worktree"


class SnapshotStatus(StrEnum):
    BUILDING = "building"
    READY = "ready"
    FAILED = "failed"


class NodeKind(StrEnum):
    FILE = "file"
    MODULE = "module"
    CLASS = "class"
    FUNCTION = "function"
    METHOD = "method"


class EdgeKind(StrEnum):
    IMPORTS = "IMPORTS"
    CALLS = "CALLS"
    CONTAINS = "CONTAINS"
    INHERITS = "INHERITS"


class Resolution(StrEnum):
    RESOLVED = "resolved"
    INFERRED = "inferred"
    UNRESOLVED = "unresolved"


class FindingClassification(StrEnum):
    CONFIRMED = "confirmed"
    REVIEW = "review"


class FindingSeverity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class QAStatus(StrEnum):
    ANSWERED = "answered"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    GENERATION_UNAVAILABLE = "generation_unavailable"


class RetrievalMode(StrEnum):
    KEYWORD = "keyword"
    VECTOR = "vector"
    HYBRID = "hybrid"
    GRAPH = "graph"


# ──────────────────────────────────────────────────────────────────────
# Error codes
# ──────────────────────────────────────────────────────────────────────


class ErrorCode(StrEnum):
    INVALID_ARGUMENT = "invalid_argument"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    UNPROCESSABLE = "unprocessable"
    UNAVAILABLE = "unavailable"
    INTERNAL = "internal"


class WhispererError(Exception):
    def __init__(
        self,
        code: ErrorCode,
        message: str,
        details: dict[str, Any] | None = None,
    ):
        self.code = code
        self.message = message
        self.details = details or {}
        super().__init__(message)


# ──────────────────────────────────────────────────────────────────────
# Core records
# ──────────────────────────────────────────────────────────────────────


class Repository(BaseModel):
    repo_id: RepoId = Field(default_factory=lambda: f"repo_{uuid4().hex[:16]}")
    source_kind: SourceKind
    canonical_path_or_url: str
    default_ref: str = "HEAD"
    created_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = {"frozen": True}


class ManifestEntry(BaseModel):
    relative_path: str
    content_hash: str  # SHA-256 hex
    size_bytes: int
    kind: Literal["python", "markdown", "other"]
    immutable_location: str  # path under managed root

    model_config = {"frozen": True}


class Snapshot(BaseModel):
    snapshot_id: SnapshotId = Field(default_factory=lambda: f"snap_{uuid4().hex[:16]}")
    repo_id: RepoId
    base_sha: str  # full commit hash
    mode: SnapshotMode
    manifest_hash: str  # SHA-256 of canonical sorted manifest
    status: SnapshotStatus = SnapshotStatus.BUILDING
    diagnostics: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = {"frozen": True}


class Node(BaseModel):
    snapshot_id: SnapshotId
    symbol_id: SymbolId = Field(default_factory=lambda: f"sym_{uuid4().hex[:16]}")
    kind: NodeKind
    qualified_name: str  # module + qualified name, disambiguated
    path: str  # canonical relative path
    start_line: int  # 1-based inclusive
    end_line: int  # 1-based inclusive
    signature: dict[str, Any] = Field(default_factory=dict)

    fingerprint: str | None = None

    model_config = {"frozen": True}


class Edge(BaseModel):
    edge_id: EdgeId = Field(default_factory=lambda: f"edge_{uuid4().hex[:16]}")
    snapshot_id: SnapshotId
    source_id: SymbolId
    target_id: SymbolId | None = None
    kind: EdgeKind
    resolution: Resolution
    path: str | None = None  # file path where edge originates
    span: tuple[int, int] | None = None  # (start_line, end_line) 1-based inclusive
    reason: str | None = None  # why unresolved/inferred
    reference: str | None = None
    call_arguments: tuple[int, tuple[str, ...]] | None = None

    model_config = {"frozen": True}


class Chunk(BaseModel):
    chunk_id: ChunkId = Field(default_factory=lambda: f"chunk_{uuid4().hex[:16]}")
    snapshot_id: SnapshotId
    path: str
    start_line: int
    end_line: int
    symbol_id: SymbolId | None = None
    content_hash: str
    text: str

    model_config = {"frozen": True}


class Finding(BaseModel):
    finding_id: FindingId = Field(default_factory=lambda: f"finding_{uuid4().hex[:16]}")
    rule_id: str
    classification: FindingClassification
    severity: FindingSeverity
    explanation: str
    base_evidence: list[dict[str, Any]] = Field(default_factory=list)
    current_evidence: list[dict[str, Any]] = Field(default_factory=list)
    affected_symbol_ids: list[SymbolId] = Field(default_factory=list)
    reason: str | None = None

    model_config = {"frozen": True}


class ChangeReport(BaseModel):
    report_id: ReportId = Field(default_factory=lambda: f"report_{uuid4().hex[:16]}")
    repo_id: RepoId
    base_snapshot_id: SnapshotId
    current_snapshot_id: SnapshotId
    changed_symbols: list[dict[str, Any]] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    impact_paths: list[dict[str, Any]] = Field(default_factory=list)
    test_candidates: list[dict[str, Any]] = Field(default_factory=list)
    diagnostics: list[str] = Field(default_factory=list)
    coverage_unknowns: dict[str, Any] = Field(default_factory=dict)
    truncated: bool = False
    created_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = {"frozen": True}


class QAResult(BaseModel):
    snapshot_id: SnapshotId
    status: QAStatus
    answer: str | None = None
    citations: list[dict[str, Any]] = Field(default_factory=list)
    retrieval_mode: RetrievalMode
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
    diagnostics: list[str] = Field(default_factory=list)

    model_config = {"frozen": True}


# ──────────────────────────────────────────────────────────────────────
# Service I/O
# ──────────────────────────────────────────────────────────────────────


class RegisterRepoRequest(BaseModel):
    source: str  # local path or GitHub HTTPS URL
    default_ref: str | None = None


class RegisterRepoResponse(BaseModel):
    repo_id: RepoId
    canonical_path_or_url: str
    status: str


class BuildSnapshotRequest(BaseModel):
    repo_id: RepoId
    base_sha: str | None = None
    mode: SnapshotMode = SnapshotMode.WORKTREE
    build_vectors: bool = True


class BuildSnapshotResponse(BaseModel):
    snapshot_id: SnapshotId
    manifest: list[ManifestEntry]
    diagnostics: list[str]


class QueryGraphRequest(BaseModel):
    snapshot_id: SnapshotId
    symbol_id: SymbolId
    direction: Literal["forward", "reverse", "both"] = "both"
    depth: int = Field(default=3, ge=1, le=5)
    limit: int = Field(default=200, ge=1, le=200)


class QueryGraphResponse(BaseModel):
    nodes: list[Node]
    edges: list[Edge]
    paths: list[list[SymbolId]] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    truncated: bool = False


class AnalyzeChangesRequest(BaseModel):
    repo_id: RepoId
    base_snapshot_id: SnapshotId
    current_snapshot_id: SnapshotId


class AnalyzeChangesResponse(BaseModel):
    report_id: ReportId


class SearchCodeRequest(BaseModel):
    snapshot_id: SnapshotId
    query: str
    mode: RetrievalMode = RetrievalMode.HYBRID
    k: int = Field(default=20, ge=1, le=100)


class SearchCodeResponse(BaseModel):
    chunk_ids: list[ChunkId]
    scores: list[float]
    provenance: dict[str, Any] = Field(default_factory=dict)


class AskRequest(BaseModel):
    snapshot_id: SnapshotId
    question: str
    allow_external: bool = False
    mode: RetrievalMode = RetrievalMode.HYBRID


class AskResponse(BaseModel):
    result: QAResult
