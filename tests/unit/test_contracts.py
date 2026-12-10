"""Unit tests for contracts and schemas."""

import pytest
from whisperer.contracts import (
    ChangeReport,
    Edge,
    EdgeKind,
    ErrorCode,
    Finding,
    FindingClassification,
    FindingSeverity,
    Node,
    NodeKind,
    QAResult,
    QAStatus,
    Repository,
    Resolution,
    RetrievalMode,
    Snapshot,
    SnapshotMode,
    SnapshotStatus,
    SourceKind,
    WhispererError,
)


class TestEnums:
    def test_source_kind(self):
        assert SourceKind.LOCAL == "local"
        assert SourceKind.GITHUB == "github"

    def test_snapshot_mode(self):
        assert SnapshotMode.BASE == "base"
        assert SnapshotMode.WORKTREE == "worktree"

    def test_edge_kind(self):
        assert EdgeKind.IMPORTS == "IMPORTS"
        assert EdgeKind.CALLS == "CALLS"
        assert EdgeKind.CONTAINS == "CONTAINS"
        assert EdgeKind.INHERITS == "INHERITS"

    def test_resolution(self):
        assert Resolution.RESOLVED == "resolved"
        assert Resolution.INFERRED == "inferred"
        assert Resolution.UNRESOLVED == "unresolved"


class TestRepository:
    def test_create_minimal(self):
        repo = Repository(
            source_kind=SourceKind.LOCAL, canonical_path_or_url="/path/to/repo"
        )
        assert repo.repo_id.startswith("repo_")
        assert len(repo.repo_id) == 21  # "repo_" + 16 hex chars
        assert repo.source_kind == SourceKind.LOCAL
        assert repo.default_ref == "HEAD"

    def test_create_with_all_fields(self):
        repo = Repository(
            source_kind=SourceKind.GITHUB,
            canonical_path_or_url="https://github.com/user/repo",
            default_ref="main",
        )
        assert repo.source_kind == SourceKind.GITHUB
        assert repo.default_ref == "main"


class TestSnapshot:
    def test_create_minimal(self):
        snap = Snapshot(
            repo_id="repo_abcdef1234567890",
            base_sha="a" * 40,
            mode=SnapshotMode.WORKTREE,
            manifest_hash="b" * 64,
        )
        assert snap.snapshot_id.startswith("snap_")
        assert snap.status == SnapshotStatus.BUILDING
        assert snap.diagnostics == []


class TestNode:
    def test_create_function(self):
        node = Node(
            snapshot_id="snap_abcdef1234567890",
            kind=NodeKind.FUNCTION,
            qualified_name="module.func",
            path="module.py",
            start_line=10,
            end_line=20,
            signature={"args": ["x", "y"], "defaults": [None]},
        )
        assert node.kind == NodeKind.FUNCTION
        assert node.signature["args"] == ["x", "y"]


class TestEdge:
    def test_create_resolved(self):
        edge = Edge(
            snapshot_id="snap_abcdef1234567890",
            source_id="sym_1111111111111111",
            target_id="sym_2222222222222222",
            kind=EdgeKind.CALLS,
            resolution=Resolution.RESOLVED,
            path="module.py",
            span=(10, 15),
        )
        assert edge.resolution == Resolution.RESOLVED
        assert edge.target_id == "sym_2222222222222222"

    def test_create_unresolved(self):
        edge = Edge(
            snapshot_id="snap_abcdef1234567890",
            source_id="sym_1111111111111111",
            target_id=None,
            kind=EdgeKind.CALLS,
            resolution=Resolution.UNRESOLVED,
            path="module.py",
            span=(10, 15),
            reason="external symbol",
        )
        assert edge.resolution == Resolution.UNRESOLVED
        assert edge.target_id is None
        assert edge.reason == "external symbol"


class TestFinding:
    def test_confirmed_finding(self):
        finding = Finding(
            rule_id="S01",
            classification=FindingClassification.CONFIRMED,
            severity=FindingSeverity.HIGH,
            explanation="Symbol removed",
            affected_symbol_ids=["sym_1111111111111111"],
        )
        assert finding.classification == FindingClassification.CONFIRMED
        assert finding.severity == FindingSeverity.HIGH

    def test_review_finding(self):
        finding = Finding(
            rule_id="S04",
            classification=FindingClassification.REVIEW,
            severity=FindingSeverity.LOW,
            explanation="Test removed",
        )
        assert finding.classification == FindingClassification.REVIEW


class TestChangeReport:
    def test_create_report(self):
        report = ChangeReport(
            repo_id="repo_abcdef1234567890",
            base_snapshot_id="snap_1111111111111111",
            current_snapshot_id="snap_2222222222222222",
        )
        assert report.report_id.startswith("report_")
        assert report.findings == []
        assert report.truncated is False


class TestQAResult:
    def test_answered(self):
        result = QAResult(
            snapshot_id="snap_abcdef1234567890",
            status=QAStatus.ANSWERED,
            answer="The answer is 42",
            citations=[{"chunk_id": "chunk_1111111111111111"}],
            retrieval_mode=RetrievalMode.HYBRID,
        )
        assert result.status == QAStatus.ANSWERED
        assert result.answer == "The answer is 42"

    def test_insufficient_evidence(self):
        result = QAResult(
            snapshot_id="snap_abcdef1234567890",
            status=QAStatus.INSUFFICIENT_EVIDENCE,
            answer=None,
            citations=[],
            retrieval_mode=RetrievalMode.HYBRID,
        )
        assert result.status == QAStatus.INSUFFICIENT_EVIDENCE
        assert result.answer is None


class TestWhispererError:
    def test_error_creation(self):
        error = WhispererError(
            ErrorCode.NOT_FOUND,
            "Repository not found",
            {"repo_id": "repo_123"},
        )
        assert error.code == ErrorCode.NOT_FOUND
        assert error.message == "Repository not found"
        assert error.details["repo_id"] == "repo_123"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
