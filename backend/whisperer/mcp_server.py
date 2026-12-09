"""
Read-only stdio MCP server for Codebase Whisperer.

Exposes search_code, get_symbol_definition, get_callers, get_dependencies,
impact_of_change, get_change_report using explicit snapshot/report IDs.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from mcp.server import Server
from mcp.types import Tool, TextContent

from whisperer.contracts import (
    RetrievalMode,
    SnapshotId,
    SymbolId,
    EdgeKind,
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


# In-memory stores (M0)
_repo_registry: dict[str, tuple[Path, str]] = {}
_snapshots: dict[str, dict] = {}


def _get_repo_path(repo_id: str) -> Path:
    if repo_id not in _repo_registry:
        raise WhispererError(ErrorCode.NOT_FOUND, f"Repository not registered: {repo_id}")
    return _repo_registry[repo_id][0]


def _get_snapshot_data(snapshot_id: str) -> dict:
    if snapshot_id not in _snapshots:
        raise WhispererError(ErrorCode.NOT_FOUND, f"Snapshot not found: {snapshot_id}")
    return _snapshots[snapshot_id]


def _ensure_snapshot_indexed(snapshot_id: str, repo_path: Path) -> dict:
    """Ensure snapshot is indexed; if not, build it."""
    if snapshot_id in _snapshots:
        return _snapshots[snapshot_id]

    # This would normally load from persistent storage
    # For M0, we require explicit index command first
    raise WhispererError(ErrorCode.NOT_FOUND, f"Snapshot not indexed: {snapshot_id}")


# ──────────────────────────────────────────────────────────────────────
# MCP Tools
# ──────────────────────────────────────────────────────────────────────

async def search_code(
    snapshot_id: str,
    query: str,
    mode: str = "hybrid",
    k: int = 20,
) -> list[TextContent]:
    """Search code in a snapshot."""
    data = _get_snapshot_data(snapshot_id)
    result = retrieve(
        snapshot=data["snapshot"],
        query=query,
        mode=RetrievalMode(mode),
        k=k,
        chunks=data["chunks"],
        nodes=data["nodes"],
        edges=data["edges"],
        fts_conn=data["fts_conn"],
        vector_index=data["vector_index"],
    )
    return [TextContent(type="text", text=json.dumps({
        "chunk_ids": result.chunk_ids,
        "scores": result.scores,
        "provenance": result.provenance,
    }, indent=2))]


async def get_symbol_definition(
    snapshot_id: str,
    symbol_id: str,
) -> list[TextContent]:
    """Get symbol definition by ID."""
    data = _get_snapshot_data(snapshot_id)
    node = query_definition(data["graph"], symbol_id)
    if node:
        return [TextContent(type="text", text=json.dumps({
            "symbol_id": node.symbol_id,
            "kind": node.kind.value,
            "qualified_name": node.qualified_name,
            "path": node.path,
            "start_line": node.start_line,
            "end_line": node.end_line,
            "signature": node.signature,
        }, indent=2))]
    return [TextContent(type="text", text=json.dumps({"error": "Symbol not found"}))]


async def get_callers(
    snapshot_id: str,
    symbol_id: str,
    depth: int = 3,
    limit: int = 200,
) -> list[TextContent]:
    """Find callers of a symbol."""
    data = _get_snapshot_data(snapshot_id)
    nodes, edges = query_callers(data["graph"], symbol_id, depth=depth, limit=limit)
    return [TextContent(type="text", text=json.dumps({
        "nodes": [{"symbol_id": n.symbol_id, "qualified_name": n.qualified_name, "kind": n.kind.value} for n in nodes],
        "edges": [{"source_id": e.source_id, "target_id": e.target_id, "kind": e.kind.value} for e in edges],
    }, indent=2))]


async def get_dependencies(
    snapshot_id: str,
    symbol_id: str,
    depth: int = 3,
    limit: int = 200,
) -> list[TextContent]:
    """Find dependencies of a symbol."""
    data = _get_snapshot_data(snapshot_id)
    nodes, edges = query_dependencies(data["graph"], symbol_id, depth=depth, limit=limit)
    return [TextContent(type="text", text=json.dumps({
        "nodes": [{"symbol_id": n.symbol_id, "qualified_name": n.qualified_name, "kind": n.kind.value} for n in nodes],
        "edges": [{"source_id": e.source_id, "target_id": e.target_id, "kind": e.kind.value} for e in edges],
    }, indent=2))]


async def impact_of_change(
    snapshot_id: str,
    symbol_id: str,
    depth: int = 3,
    limit: int = 200,
) -> list[TextContent]:
    """Get impact paths from a symbol (reverse traversal)."""
    data = _get_snapshot_data(snapshot_id)
    nodes, edges = query_callers(data["graph"], symbol_id, depth=depth, limit=limit)
    paths = [[n.qualified_name for n in nodes]] if nodes else []
    return [TextContent(type="text", text=json.dumps({
        "symbol_id": symbol_id,
        "impact_nodes": [{"symbol_id": n.symbol_id, "qualified_name": n.qualified_name, "kind": n.kind.value} for n in nodes],
        "paths": paths,
    }, indent=2))]


async def get_change_report(report_id: str) -> list[TextContent]:
    """Get change analysis report by ID."""
    # In real implementation, would fetch from storage
    return [TextContent(type="text", text=json.dumps({
        "error": "Report storage not implemented in M0",
        "report_id": report_id,
    }))]


# ──────────────────────────────────────────────────────────────────────
# Server setup
# ──────────────────────────────────────────────────────────────────────

server = Server("whisperer")

@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="search_code",
            description="Search code in a snapshot using keyword/vector/hybrid/graph retrieval",
            inputSchema={
                "type": "object",
                "properties": {
                    "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                    "query": {"type": "string"},
                    "mode": {"type": "string", "enum": ["keyword", "vector", "hybrid", "graph"], "default": "hybrid"},
                    "k": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                },
                "required": ["snapshot_id", "query"],
            },
        ),
        Tool(
            name="get_symbol_definition",
            description="Get symbol definition by ID",
            inputSchema={
                "type": "object",
                "properties": {
                    "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                    "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
                },
                "required": ["snapshot_id", "symbol_id"],
            },
        ),
        Tool(
            name="get_callers",
            description="Find callers of a symbol (reverse CALLS edges)",
            inputSchema={
                "type": "object",
                "properties": {
                    "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                    "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
                    "depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 200},
                },
                "required": ["snapshot_id", "symbol_id"],
            },
        ),
        Tool(
            name="get_dependencies",
            description="Find dependencies of a symbol (forward CALLS/IMPORTS edges)",
            inputSchema={
                "type": "object",
                "properties": {
                    "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                    "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
                    "depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 200},
                },
                "required": ["snapshot_id", "symbol_id"],
            },
        ),
        Tool(
            name="impact_of_change",
            description="Get impact paths from a symbol (reverse traversal)",
            inputSchema={
                "type": "object",
                "properties": {
                    "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                    "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
                    "depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 200},
                },
                "required": ["snapshot_id", "symbol_id"],
            },
        ),
        Tool(
            name="get_change_report",
            description="Get change analysis report by ID",
            inputSchema={
                "type": "object",
                "properties": {
                    "report_id": {"type": "string", "pattern": "^report_[a-f0-9]{16}$"},
                },
                "required": ["report_id"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    try:
        if name == "search_code":
            return await search_code(**arguments)
        elif name == "get_symbol_definition":
            return await get_symbol_definition(**arguments)
        elif name == "get_callers":
            return await get_callers(**arguments)
        elif name == "get_dependencies":
            return await get_dependencies(**arguments)
        elif name == "impact_of_change":
            return await impact_of_change(**arguments)
        elif name == "get_change_report":
            return await get_change_report(**arguments)
        else:
            return [TextContent(type="text", text=json.dumps({"error": f"Unknown tool: {name}"}))]
    except WhispererError as e:
        return [TextContent(type="text", text=json.dumps({"error": e.message, "code": e.code.value, "details": e.details}))]
    except Exception as e:
        return [TextContent(type="text", text=json.dumps({"error": str(e), "code": "internal"}))]


async def main() -> None:
    from mcp.server.stdio import stdio_server
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())