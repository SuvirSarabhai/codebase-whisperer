"""
CLI entry point for Codebase Whisperer.

Commands: register, index, query, analyze, search, ask
"""

from __future__ import annotations

import json
from typing import Any

import click

from whisperer.contracts import (
    AnalyzeChangesRequest,
    AskRequest,
    BuildSnapshotRequest,
    RegisterRepoRequest,
    RetrievalMode,
    SearchCodeRequest,
    SnapshotMode,
    WhispererError,
)
from whisperer.graph import query_callers, query_definition, query_dependencies
from whisperer.repo import register_repo
from whisperer.service import (
    analyze_snapshots,
    ask_snapshot,
    index_snapshot,
    load_snapshot,
    search_snapshot,
)


def _output(data: Any, json_flag: bool) -> None:
    if json_flag:
        click.echo(json.dumps(data, default=str, indent=2))
    else:
        click.echo(data)


# ──────────────────────────────────────────────────────────────────────
# Commands
# ──────────────────────────────────────────────────────────────────────


class WhispererGroup(click.Group):
    def invoke(self, ctx: click.Context) -> Any:
        try:
            return super().invoke(ctx)
        except WhispererError as exc:
            raise click.ClickException(exc.message) from exc


@click.group(cls=WhispererGroup)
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
    request = RegisterRepoRequest(source=source, default_ref=default_ref)
    response = register_repo(request)
    _output(
        {
            "repo_id": response.repo_id,
            "canonical": response.canonical_path_or_url,
            "status": response.status,
        },
        json_output,
    )


@main.command()
@click.option("--repo", "repo_id", required=True, help="Repository ID")
@click.option("--base", "base_sha", default=None, help="Base commit SHA")
@click.option(
    "--mode", type=click.Choice(["base", "worktree"]), default="worktree", help="Snapshot mode"
)
@click.option(
    "--no-vectors", is_flag=True, help="Build a graph and keyword index for offline analysis"
)
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def index(
    repo_id: str, base_sha: str | None, mode: str, no_vectors: bool, json_output: bool
) -> None:
    """Build a snapshot (capture + index) for the repository."""
    indexed = index_snapshot(
        BuildSnapshotRequest(
            repo_id=repo_id,
            base_sha=base_sha,
            mode=SnapshotMode(mode),
            build_vectors=not no_vectors,
        )
    )
    _output(
        {
            "snapshot_id": indexed.snapshot.snapshot_id,
            "status": indexed.snapshot.status.value,
            "retrieval_ready": indexed.vector_ready,
            "retrieval_diagnostic": indexed.vector_diagnostic,
            "nodes": len(indexed.nodes),
            "edges": len(indexed.edges),
            "chunks": len(indexed.chunks),
            "diagnostics": indexed.snapshot.diagnostics,
        },
        json_output,
    )


@main.command()
@click.option("--snapshot", "snapshot_id", required=True, help="Snapshot ID")
@click.option("--symbol", "symbol_id", required=True, help="Symbol ID")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def definition(snapshot_id: str, symbol_id: str, json_output: bool) -> None:
    """Get symbol definition by ID."""
    graph = load_snapshot(snapshot_id).graph()
    node = query_definition(graph, symbol_id)
    if node:
        _output(
            {
                "symbol_id": node.symbol_id,
                "kind": node.kind.value,
                "qualified_name": node.qualified_name,
                "path": node.path,
                "start_line": node.start_line,
                "end_line": node.end_line,
                "signature": node.signature,
            },
            json_output,
        )
    else:
        _output({"error": "Symbol not found"}, json_output)


@main.command()
@click.option("--snapshot", "snapshot_id", required=True, help="Snapshot ID")
@click.option("--symbol", "symbol_id", required=True, help="Symbol ID")
@click.option("--depth", type=click.IntRange(1, 5), default=3, help="Traversal depth")
@click.option("--limit", type=click.IntRange(1, 200), default=200, help="Result limit")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def callers(snapshot_id: str, symbol_id: str, depth: int, limit: int, json_output: bool) -> None:
    """Find callers of a symbol (reverse CALLS edges)."""
    graph = load_snapshot(snapshot_id).graph()
    nodes, edges = query_callers(graph, symbol_id, depth=depth, limit=limit)
    _output(
        {
            "nodes": [
                {"symbol_id": n.symbol_id, "qualified_name": n.qualified_name, "kind": n.kind.value}
                for n in nodes
            ],
            "edges": [
                {"source_id": e.source_id, "target_id": e.target_id, "kind": e.kind.value}
                for e in edges
            ],
        },
        json_output,
    )


@main.command()
@click.option("--snapshot", "snapshot_id", required=True, help="Snapshot ID")
@click.option("--symbol", "symbol_id", required=True, help="Symbol ID")
@click.option("--depth", type=click.IntRange(1, 5), default=3, help="Traversal depth")
@click.option("--limit", type=click.IntRange(1, 200), default=200, help="Result limit")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def dependencies(
    snapshot_id: str, symbol_id: str, depth: int, limit: int, json_output: bool
) -> None:
    """Find dependencies of a symbol (forward CALLS/IMPORTS edges)."""
    graph = load_snapshot(snapshot_id).graph()
    nodes, edges = query_dependencies(graph, symbol_id, depth=depth, limit=limit)
    _output(
        {
            "nodes": [
                {"symbol_id": n.symbol_id, "qualified_name": n.qualified_name, "kind": n.kind.value}
                for n in nodes
            ],
            "edges": [
                {"source_id": e.source_id, "target_id": e.target_id, "kind": e.kind.value}
                for e in edges
            ],
        },
        json_output,
    )


@main.command()
@click.option("--repo", "repo_id", required=True, help="Repository ID")
@click.option("--base", "base_sha", required=True, help="Base snapshot ID")
@click.option("--current", "current_sha", required=True, help="Current snapshot ID")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def analyze(repo_id: str, base_sha: str, current_sha: str, json_output: bool) -> None:
    """Analyze changes between two snapshots."""
    report = analyze_snapshots(
        AnalyzeChangesRequest(
            repo_id=repo_id,
            base_snapshot_id=base_sha,
            current_snapshot_id=current_sha,
        )
    )
    _output(report.model_dump(mode="json"), json_output)


@main.command()
@click.option("--snapshot", "snapshot_id", required=True, help="Snapshot ID")
@click.option("--query", "query_text", required=True, help="Search query")
@click.option(
    "--mode",
    type=click.Choice(["keyword", "vector", "hybrid", "graph"]),
    default="hybrid",
    help="Retrieval mode",
)
@click.option("--k", type=click.IntRange(1, 100), default=20, help="Number of results")
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
def search(snapshot_id: str, query_text: str, mode: str, k: int, json_output: bool) -> None:
    """Search code in a snapshot."""
    result = search_snapshot(
        SearchCodeRequest(
            snapshot_id=snapshot_id,
            query=query_text,
            mode=RetrievalMode(mode),
            k=k,
        )
    )
    _output(result.model_dump(mode="json"), json_output)


@main.command("ask")
@click.option("--snapshot", "snapshot_id", required=True, help="Snapshot ID")
@click.option("--question", "question_text", required=True, help="Question to ask")
@click.option(
    "--mode",
    type=click.Choice(["keyword", "vector", "hybrid", "graph"]),
    default="hybrid",
    help="Retrieval mode",
)
@click.option("--json", "json_output", is_flag=True, help="Output as JSON")
@click.option(
    "--allow-external",
    is_flag=True,
    help="Allow this question to send retrieved source to the provider",
)
def ask_cmd(
    snapshot_id: str, question_text: str, mode: str, json_output: bool, allow_external: bool
) -> None:
    """Ask a question about the repository (requires LLM provider)."""
    result = ask_snapshot(
        AskRequest(
            snapshot_id=snapshot_id,
            question=question_text,
            mode=RetrievalMode(mode),
            allow_external=allow_external,
        )
    )
    _output(result.result.model_dump(mode="json"), json_output)


if __name__ == "__main__":
    main()
