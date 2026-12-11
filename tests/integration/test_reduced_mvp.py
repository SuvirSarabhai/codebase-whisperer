"""Verification cases for the reduced MVP's snapshot and citation gates."""

import json
import subprocess

import httpx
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
from whisperer.qa import MAX_CONTEXT_TOKENS, _call_nim, ask, assemble_context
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


def test_nim_request_leaves_completion_space_after_reasoning(monkeypatch):
    def respond(request):
        payload = json.loads(request.content)
        assert payload["max_tokens"] == 3072
        assert payload["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr("whisperer.qa.NIM_API_KEY", "example-test-key")
    monkeypatch.setattr("whisperer.qa.httpx.Client", lambda **_: client)
    assert _call_nim("Example prompt") == "{}"


def test_evidence_budget_uses_bytes_and_preserves_later_small_chunks():
    def chunk(path, text):
        return Chunk(
            snapshot_id="snap_1111111111111111", path=path, start_line=1, end_line=1,
            content_hash="a" * 64, text=text,
        )

    filler = chunk("first.py", "")
    overhead = len(f"[chunk_id: {filler.chunk_id}] first.py:1-1\n\n---\n")
    exact = chunk("first.py", "a" * (MAX_CONTEXT_TOKENS - overhead))
    small = chunk("small.py", "return 42")
    assert assemble_context([exact, small])[1] == [exact.chunk_id]
    oversized = chunk("first.py", exact.text + "x")
    assert assemble_context([oversized, small])[1] == [small.chunk_id]
    same_character_count = chunk("first.py", exact.text[:-1] + "é")
    assert assemble_context([same_character_count, small])[1] == [small.chunk_id]

    secret = chunk("hidden.py", 'api_key = "synthetic-placeholder"')
    context, ids = assemble_context([secret, small])
    assert ids == [small.chunk_id]
    assert "synthetic-placeholder" not in context
    chunks = [chunk(f"file{i}.py", "x") for i in range(9)]
    assert assemble_context(chunks)[1] == [item.chunk_id for item in chunks[:8]]


def test_long_answer_survives_provider_retry_and_validation(monkeypatch):
    item = Chunk(
        snapshot_id="snap_1111111111111111", path="fixture.py", start_line=1, end_line=1,
        content_hash="a" * 64, text="return 42",
    )
    answer = "\n\n".join(f"{index}. The function returns 42." for index in range(1, 81))
    replies = iter(["", json.dumps({
        "status": "answered", "answer": answer, "citations": [item.chunk_id],
    })])
    monkeypatch.setattr("whisperer.qa.PROVIDER", "nim")
    monkeypatch.setattr("whisperer.qa._call_nim", lambda _: next(replies))
    result = ask(AskRequest(
        snapshot_id=item.snapshot_id, question="Explain the result.", allow_external=True,
    ), [item], {}).result
    assert result.status == QAStatus.ANSWERED
    assert result.answer == answer
    assert result.citations[0]["path"] == "fixture.py"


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

    # Following a qualified name selects that definition and shows its outgoing call.
    other_run = caller.model_copy(update={
        "symbol_id": unrelated.symbol_id, "path": unrelated.path, "qualified_name": "other.run",
    })
    result = retrieve(
        snapshot, "caller.run", RetrievalMode.GRAPH,
        3, [seed, neighbor, unrelated], [definition, caller, other_run], [edge], None, object(),
    )
    assert result.provenance["focus_symbols"] == ["caller.run"]
    assert not result.provenance["direct_calls"]
    assert result.provenance["outgoing_calls"][0]["target_name"] == "callee.compute"
    assert result.provenance["outgoing_calls"][0]["span"] == (1, 1)
