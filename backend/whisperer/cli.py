"""
CLI entry point for Codebase Whisperer.

Commands: register, index, query, analyze, search, ask
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from whisperer.contracts import (
    RetrievalMode,
    SnapshotMode,
    WhispererError,
    ErrorCode,
)
from whisperer.repo import capture_snapshot, register_repo, BuildSnapshotRequest
from whisperer.graph import build_graph, query_definition, query_callers, query_dependencies
from whisperer.safety import analyze_changes
from whisperer.retrieval import (
    retrieve,
    create_chunks,
    init_fts,
    init_vector_index,
    index_chunks_fts,
    index_chunks_vector,
)
from whisperer.qa import ask, AskRequest


# ──────────────────────────────────────────────────────────────────────
# Global state (in-memory for M0; would be persisted in SQLite)
# ──────────────────────────────────────────────────────────────────────

_repo_registry: dict[str, tuple[Path, str]] = {}  # repo_id -> (path, source_kind)
_snapshots: dict[str, dict] = {}  # snapshot_id -> {snapshot, nodes, edges, chunks, graph, fts, vector}


# ──────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────

def _get_repo_path(repo_id: str) -> Path:
    if repo_id not in _repo_registry:
        raise WhispererError(ErrorCode.NOT_FOUND, f"Repository not registered: {repo_id}")
    return _repo_registry[repo_id][0]


def _get_snapshot_data(snapshot_id: str) -> dict:
    if snapshot_id not in _snapshots:
        raise WhispererError(ErrorCode.NOT_FOUND, f"Snapshot not found: {snapshot_id}")
    return _snapshots[snapshot_id]


def _output(data: Any, json_flag: bool) -> None:
    if json_flag:
        click.echo(json.dumps(data, default=str, indent=2))
    else:
        click.echo(data)


# ──────────────────────────────────────────────────────────────────────
# Commands
# ──────────────────────────────────────────────────────────────────────

@click.group()
@click.version_option(version="0.1.0-dev", prog_name="whisperer")
def main() -> None:
    """Codebase Whisperer - Graph-augmented repository intelligence and change-safety."""
    pass


@main.command()
@click.argument("source")
@click.option("--ref", "default_ref", default=None, help="Default Git ref")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def register(source: str, default_ref: str | None, json_output: bool) -> None:
    """Register a local Git repository or public GitHub HTTPS URL."""
    from whisperer.contracts import RegisterRepoRequest
    request = RegisterRepoRequest(source=source, default_ref=default_ref)
    response = register_repo(request)
    _repo_registry[response.repo_id] = (Path(source).resolve() if not source.startswith("http") else Path("."), "local")
    _output({"repo_id": response.repo_id, "canonical": response.canonical_path_or_url, "status": response.status}, json_output)


@main.command()
@click.option("--repo", "repo_id", required=True, help="Repository ID")
@click.option("--base", "base_sha", default=None, help="Base commit SHA")
@click.option("--mode", type=click.Choice(["base", "worktree"]), default="worktree", help="Snapshot mode")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def index(repo_id: str, base_sha: str | None, mode: str, json_output: bool) -> None:
    """Build a snapshot (capture + index) for the repository."""
    repo_path = _get_repo_path(repo_id)
    snapshot_mode = SnapshotMode(mode)

    snapshot, manifest, diagnostics = capture_snapshot(repo_path, base_sha, snapshot_mode)

    # Build graph
    graph_result = build_graph(snapshot.snapshot_id, manifest, repo_path)

    # Create chunks
    chunk_result = create_chunks(snapshot.snapshot_id, graph_result.nodes, repo_path)

    # Initialize FTS and vector index
    fts_db = repo_path / ".whisperer" / "fts" / f"{snapshot.snapshot_id}.db"
    fts_db.parent.mkdir(parents=True, exist_ok=True)
    fts_conn = init_fts(fts_db)
    index_chunks_fts(fts_conn, chunk_result.chunks)

    vector_dir = repo_path / ".whisperer" / "vectors"
    vector_index = init_vector_index(vector_dir, snapshot.snapshot_id)
    index_chunks_vector(vector_index, chunk_result.chunks)

    # Store in memory
    _snapshots[snapshot.snapshot_id] = {
        "snapshot": snapshot,
        "manifest": manifest,
        "nodes": graph_result.nodes,
        "edges": graph_result.edges,
        "chunks": chunk_result.chunks,
        "graph": graph_result.graph,
        "fts_conn": fts_conn,
        "vector_index": vector_index,
        "diagnostics": diagnostics + graph_result.diagnostics + chunk_result.diagnostics,
    }

    _output({
        "snapshot_id": snapshot.snapshot_id,
        "status": snapshot.status.value,
        "nodes": len(graph_result.nodes),
        "edges": len(graph_result.edges),
        "chunks": len(chunk_result.chunks),
        "diagnostics": _snapshots[snapshot.snapshot_id]["diagnostics"],
    }, json_output)


@main.command()
@click.option("--snapshot", "snapshot_id", required=True, help="Snapshot ID")
@click.option("--symbol", "symbol_id", required=True, help="Symbol ID")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def definition(snapshot_id: str, symbol_id: str, json_output: bool) -> None:
    """Get symbol definition by ID."""
    data = _get_snapshot_data(snapshot_id)
    node = query_definition(data["graph"], symbol_id)
    if node:
        _output({
            "symbol_id": node.symbol_id,
            "kind": node.kind.value,
            "qualified_name": node.qualified_name,
            "path": node.path,
            "start_line": node.start_line,
            "end_line": node.end_line,
            "signature": node.signature,
        }, json_output)
    else:
        _output({"error": "Symbol not found"}, json_output)


@main.command()
@click.option("--snapshot", "snapshot_id", required=True, help="Snapshot ID")
@click.option("--symbol", "symbol_id", required=True, help="Symbol ID")
@click.option("--depth", default=3, help="Traversal depth")
@click.option("--limit", default=200, help="Result limit")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def callers(snapshot_id: str, symbol_id: str, depth: int, limit: int, json_output: bool) -> None:
    """Find callers of a symbol (reverse CALLS edges)."""
    data = _get_snapshot_data(snapshot_id)
    nodes, edges = query_callers(data["graph"], symbol_id, depth=depth, limit=limit)
    _output({
        "nodes": [{"symbol_id": n.symbol_id, "qualified_name": n.qualified_name, "kind": n.kind.value} for n in nodes],
        "edges": [{"source_id": e.source_id, "target_id": e.target_id, "kind": e.kind.value} for e in edges],
    }, json_output)


@main.command()
@click.option("--snapshot", "snapshot_id", required=True, help="Snapshot ID")
@click.option("--symbol", "symbol_id", required=True, help="Symbol ID")
@click.option("--depth", default=3, help="Traversal depth")
@click.option("--limit", default=200, help="Result limit")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def dependencies(snapshot_id: str, symbol_id: str, depth: int, limit: int, json_output: bool) -> None:
    """Find dependencies of a symbol (forward CALLS/IMPORTS edges)."""
    data = _get_snapshot_data(snapshot_id)
    nodes, edges = query_dependencies(data["graph"], symbol_id, depth=depth, limit=limit)
    _output({
        "nodes": [{"symbol_id": n.symbol_id, "qualified_name": n.qualified_name, "kind": n.kind.value} for n in nodes],
        "edges": [{"source_id": e.source_id, "target_id": e.target_id, "kind": e.kind.value} for e in edges],
    }, json_output)


@main.command()
@click.option("--repo", "repo_id", required=True, help="Repository ID")
@click.option("--base", "base_sha", required=True, help="Base snapshot ID")
@click.option("--current", "current_sha", required=True, help="Current snapshot ID")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def analyze(repo_id: str, base_sha: str, current_sha: str, json_output: bool) -> None:
    """Analyze changes between two snapshots."""
    base_data = _get_snapshot_data(base_sha)
    current_data = _get_snapshot_data(current_sha)

    report = analyze_changes(
        repo_id=repo_id,
        base_snapshot=base_data["snapshot"],
        current_snapshot=current_data["snapshot"],
        base_nodes=base_data["nodes"],
        current_nodes=current_data["nodes"],
        base_edges=base_data["edges"],
        current_edges=current_data["edges"],
        base_graph=base_data["graph"],
        current_graph=current_data["graph"],
    )

    _output({
        "report_id": report.report_id,
        "changed_symbols": len(report.changed_symbols),
        "findings": [
            {
                "rule_id": f.rule_id,
                "classification": f.classification.value,
                "severity": f.severity.value,
                "explanation": f.explanation,
                "affected_symbols": f.affected_symbol_ids,
            }
            for f in report.findings
        ],
        "impact_paths": len(report.impact_paths),
        "test_candidates": len(report.test_candidates),
    }, json_output)


@main.command()
@click.option("--snapshot", "snapshot_id", required=True, help="Snapshot ID")
@click.option("--query", "query_text", required=True, help="Search query")
@click.option("--mode", type=click.Choice(["keyword", "vector", "hybrid", "graph"]), default="hybrid", help="Retrieval mode")
@click.option("--k", default=20, help="Number of results")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def search(snapshot_id: str, query_text: str, mode: str, k: int, json_output: bool) -> None:
    """Search code in a snapshot."""
    data = _get_snapshot_data(snapshot_id)
    result = retrieve(
        snapshot=data["snapshot"],
        query=query_text,
        mode=RetrievalMode(mode),
        k=k,
        chunks=data["chunks"],
        nodes=data["nodes"],
        edges=data["edges"],
        fts_conn=data["fts_conn"],
        vector_index=data["vector_index"],
    )
    _output({
        "chunk_ids": result.chunk_ids,
        "scores": result.scores,
        "provenance": result.provenance,
    }, json_output)


@main.command()
@click.option("--snapshot", "snapshot_id", required=True, help="Snapshot ID")
@click.option("--question", "question_text", required=True, help="Question to ask")
@click.option("--mode", type=click.Choice(["keyword", "vector", "hybrid", "graph"]), default="hybrid", help="Retrieval mode")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def ask_cmd(snapshot_id: str, question_text: str, mode: str, json_output: bool) -> None:
    """Ask a question about the repository (requires LLM provider)."""
    data = _get_snapshot_data(snapshot_id)

    # First retrieve evidence
    retrieval_result = retrieve(
        snapshot=data["snapshot"],
        query=question_text,
        mode=RetrievalMode(mode),
        k=8,  # Final evidence cap
        chunks=data["chunks"],
        nodes=data["nodes"],
        edges=data["edges"],
        fts_conn=data["fts_conn"],
        vector_index=data["vector_index"],
    )

    # Get chunks for evidence
    evidence_chunks = [c for c in data["chunks"] if c.chunk_id in retrieval_result.chunk_ids]

    # Ask
    request = AskRequest(
        snapshot_id=snapshot_id,
        question=question_text,
        mode=RetrievalMode(mode),
    )
    response = ask(request, evidence_chunks, retrieval_result.provenance)

    _output({
        "status": response.result.status.value,
        "answer": response.result.answer,
        "citations": response.result.citations,
        "retrieval_mode": response.result.retrieval_mode.value,
        "evidence_count": len(response.result.evidence),
        "diagnostics": response.result.diagnostics,
    }, json_output)


if __name__ == "__main__":
    main()