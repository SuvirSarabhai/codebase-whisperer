"""Read-only stdio tools over Whisperer's saved snapshots and reports."""

from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from whisperer.contracts import (
    ErrorCode,
    ReportId,
    RetrievalMode,
    SearchCodeRequest,
    SnapshotId,
    SymbolId,
    WhispererError,
)
from whisperer.safety import impact_paths_from
from whisperer.service import load_report, load_snapshot, search_snapshot

server = MCPServer("whisperer")
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)


@server.tool(annotations=READ_ONLY)
def search_code(
    snapshot_id: SnapshotId,
    query: Annotated[str, Field(min_length=1, max_length=1000)],
    mode: RetrievalMode = RetrievalMode.HYBRID,
    k: Annotated[int, Field(ge=1, le=20)] = 8,
) -> dict[str, Any]:
    """Search a saved snapshot and return ranked source previews and symbol IDs."""
    result = search_snapshot(
        SearchCodeRequest(
            snapshot_id=snapshot_id,
            query=query,
            mode=mode,
            k=k,
        )
    )
    snapshot = load_snapshot(snapshot_id)
    symbols = {node.symbol_id: node.qualified_name for node in snapshot.nodes}
    hit_ids = set(result.chunk_ids)
    chunks = {chunk.chunk_id: chunk for chunk in snapshot.chunks if chunk.chunk_id in hit_ids}
    return {
        **result.model_dump(mode="json"),
        "snapshot_id": snapshot_id,
        "evidence": [
            {
                "chunk_id": chunk_id,
                "symbol_id": chunks[chunk_id].symbol_id,
                "qualified_name": symbols.get(chunks[chunk_id].symbol_id),
                "path": chunks[chunk_id].path,
                "start_line": chunks[chunk_id].start_line,
                "end_line": chunks[chunk_id].end_line,
                "preview": chunks[chunk_id].text[:600],
                "preview_truncated": len(chunks[chunk_id].text) > 600,
            }
            for chunk_id in result.chunk_ids
        ],
    }


@server.tool(annotations=READ_ONLY)
def impact_of_change(
    snapshot_id: SnapshotId,
    symbol_id: SymbolId,
    depth: Annotated[int, Field(ge=1, le=5)] = 3,
    limit: Annotated[int, Field(ge=1, le=50)] = 20,
) -> dict[str, Any]:
    """Find potential dependents of a symbol in one snapshot."""
    snapshot = load_snapshot(snapshot_id)
    symbol = next((node for node in snapshot.nodes if node.symbol_id == symbol_id), None)
    if symbol is None:
        raise WhispererError(ErrorCode.NOT_FOUND, "Symbol not found in snapshot")
    paths, truncated = impact_paths_from(snapshot.graph(), symbol, depth, limit)
    return {
        "snapshot_id": snapshot_id,
        "symbol_id": symbol_id,
        "impact_paths": paths,
        "truncated": truncated,
    }


@server.tool(annotations=READ_ONLY)
def get_change_report(report_id: ReportId) -> dict[str, Any]:
    """Read a saved change report. Large sections show up to 50 entries each."""
    data = load_report(report_id).model_dump(mode="json")
    omitted = {}
    for section in (
        "changed_symbols",
        "findings",
        "impact_paths",
        "test_candidates",
        "diagnostics",
    ):
        if len(data[section]) > 50:
            omitted[section] = len(data[section]) - 50
            data[section] = data[section][:50]
    if omitted:
        data.update(truncated=True, omitted=omitted)
    return data


if __name__ == "__main__":
    server.run()
