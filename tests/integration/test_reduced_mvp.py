"""Verification cases for the reduced MVP's snapshot and citation gates."""

import subprocess

from whisperer.contracts import (
    AnalyzeChangesRequest,
    AskRequest,
    BuildSnapshotRequest,
    Chunk,
    Edge,
    EdgeKind,
    Node,
    NodeKind,
    QAStatus,
    RegisterRepoRequest,
    Resolution,
    RetrievalMode,
    Snapshot,
    SnapshotMode,
)
from whisperer.qa import ask
from whisperer.repo import register_repo
from whisperer.retrieval import retrieve
from whisperer.service import (
    analyze_snapshots,
    index_snapshot,
    load_report,
    read_source,
)


def test_baseline_uses_committed_bytes_and_report_survives_storage(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("whisperer.repo.MANAGED_ROOT", tmp_path / "storage")
    checkout = tmp_path / "target"
    checkout.mkdir()
    source = checkout / "example.py"
    source.write_text(
        "def compute(x):\n    return x\n\ndef run():\n    return compute(1)\n"
    )
    for command in (["init"], ["add", "example.py"], ["commit", "-m", "fixture"]):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.test",
                *command,
            ],
            cwd=checkout,
            check=True,
            capture_output=True,
        )
    source.write_text(
        "def compute(x, y):\n    return x + y\n\ndef run():\n    return compute(1)\n"
    )
    registered = register_repo(RegisterRepoRequest(source=str(checkout)))
    baseline = index_snapshot(
        BuildSnapshotRequest(
            repo_id=registered.repo_id,
            mode=SnapshotMode.BASE,
            build_vectors=False,
        )
    )
    worktree = index_snapshot(
        BuildSnapshotRequest(
            repo_id=registered.repo_id,
            mode=SnapshotMode.WORKTREE,
            build_vectors=False,
        )
    )
    source.unlink()
    assert (
        read_source(baseline.snapshot.snapshot_id, "example.py", 1, 1)["text"].strip()
        == "def compute(x):"
    )
    assert (
        read_source(worktree.snapshot.snapshot_id, "example.py", 1, 1)["text"].strip()
        == "def compute(x, y):"
    )
    report = analyze_snapshots(
        AnalyzeChangesRequest(
            repo_id=registered.repo_id,
            base_snapshot_id=baseline.snapshot.snapshot_id,
            current_snapshot_id=worktree.snapshot.snapshot_id,
        )
    )
    assert any(finding.rule_id == "S03" for finding in report.findings)
    assert load_report(report.report_id).model_dump(mode="json") == report.model_dump(
        mode="json"
    )
    assert (
        ask(
            AskRequest(
                snapshot_id=worktree.snapshot.snapshot_id,
                question="What does compute do?",
            ),
            worktree.chunks,
            {},
        ).result.status
        == QAStatus.GENERATION_UNAVAILABLE
    )


def test_provider_citations_are_checked_against_sent_evidence(monkeypatch):
    snapshot_id = "snap_1111111111111111"
    chunk = Chunk(
        snapshot_id=snapshot_id,
        path="example.py",
        start_line=2,
        end_line=2,
        content_hash="a" * 64,
        text="return 42\n",
    )
    monkeypatch.setattr("whisperer.qa.PROVIDER", "groq")
    calls = []

    def respond(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return '{"status":"answered","answer":"Returns 42","citations":["chunk_0000000000000000"]}'
        return (
            '{"status":"answered","answer":"Returns 42","citations":["'
            + chunk.chunk_id
            + '"]}'
        )

    monkeypatch.setattr("whisperer.qa._call_groq", respond)
    result = ask(
        AskRequest(
            snapshot_id=snapshot_id, question="What is returned?", allow_external=True
        ),
        [chunk],
        {},
    ).result
    assert len(calls) == 2
    assert result.status == QAStatus.ANSWERED
    assert result.citations == [
        {
            "chunk_id": chunk.chunk_id,
            "path": "example.py",
            "start_line": 2,
            "end_line": 2,
        }
    ]


def test_graph_mode_adds_cross_file_evidence_beyond_ranked_search(monkeypatch):
    snapshot = Snapshot(
        repo_id="repo_1111111111111111",
        base_sha="a" * 40,
        mode=SnapshotMode.BASE,
        manifest_hash="a" * 64,
    )
    seed, neighbor, unrelated = [
        Chunk(
            snapshot_id=snapshot.snapshot_id,
            path=f"{name}.py",
            start_line=1,
            end_line=1,
            content_hash="a" * 64,
            text=name,
            symbol_id=f"sym_{digit * 16}",
        )
        for name, digit in (("caller", "1"), ("callee", "2"), ("unrelated", "3"))
    ]
    edge = Edge(
        snapshot_id=snapshot.snapshot_id,
        source_id=seed.symbol_id,
        target_id=neighbor.symbol_id,
        kind=EdgeKind.CALLS,
        resolution=Resolution.RESOLVED,
        path=seed.path,
        span=(1, 1),
    )
    ranked = [(seed.chunk_id, 1.0), (unrelated.chunk_id, 0.5)]
    monkeypatch.setattr("whisperer.retrieval.search_fts", lambda *_: ranked)
    monkeypatch.setattr("whisperer.retrieval.search_vector", lambda *_: ranked)
    result = retrieve(
        snapshot,
        "caller",
        RetrievalMode.GRAPH,
        2,
        [seed, neighbor, unrelated],
        [],
        [edge],
        None,
        object(),
    )
    assert result.chunk_ids == [seed.chunk_id, neighbor.chunk_id]
    assert result.provenance["expanded"][neighbor.chunk_id]["edge_id"] == edge.edge_id

    # A longer question still finds a named definition that neither ranker returned.
    definition = Node(
        snapshot_id=snapshot.snapshot_id,
        symbol_id=neighbor.symbol_id,
        kind=NodeKind.FUNCTION,
        qualified_name="callee.read_pcm",
        path=neighbor.path,
        start_line=neighbor.start_line,
        end_line=neighbor.end_line,
    )
    result = retrieve(
        snapshot,
        "What WAV format does read_pcm require and where is it called?",
        RetrievalMode.GRAPH,
        2,
        [seed, neighbor, unrelated],
        [definition],
        [edge],
        None,
        object(),
    )
    assert result.chunk_ids == [neighbor.chunk_id, seed.chunk_id]

    # Already-ranked callers still have a call path for plain names in prose.
    ranked.insert(0, (neighbor.chunk_id, 1.1))
    definition = definition.model_copy(update={"qualified_name": "callee.compute"})
    caller = definition.model_copy(
        update={
            "symbol_id": seed.symbol_id,
            "path": seed.path,
            "qualified_name": "caller.run",
        }
    )
    result = retrieve(
        snapshot,
        "Where is compute from math_ops.py called?",
        RetrievalMode.GRAPH,
        3,
        [seed, neighbor, unrelated],
        [definition, caller],
        [edge],
        None,
        object(),
    )
    assert result.chunk_ids[:2] == [neighbor.chunk_id, seed.chunk_id]
    assert result.provenance["direct_calls"] == [
        {
            "edge_id": edge.edge_id,
            "kind": "CALLS",
            "source_name": "caller.run",
            "target_name": "callee.compute",
            "path": seed.path,
            "span": (1, 1),
            "chunk_id": seed.chunk_id,
        }
    ]
    assert seed.chunk_id not in result.provenance["expanded"]
