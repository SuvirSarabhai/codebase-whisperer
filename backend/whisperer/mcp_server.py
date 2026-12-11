"""Read-only stdio MCP server for Codebase Whisperer.

Exposes search_code, get_symbol_definition, get_callers, get_dependencies,
impact_of_change, and get_change_report over saved snapshots and reports.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import (
    Tool,
    ToolAnnotations,
    CallToolResult,
    TextContent,
    ListToolsResult,
    CallToolRequestParams,
)
from mcp.server import ServerRequestContext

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

# Read-only tool annotations
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)

# ──────────────────────────────────────────────────────────────────────
# Tool definitions
# ──────────────────────────────────────────────────────────────────────

TOOLS = [
    Tool(
        name="search_code",
        description="Search a saved snapshot and return ranked source previews and symbol IDs.",
        inputSchema={
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                "query": {"type": "string", "minLength": 1, "maxLength": 1000},
                "mode": {"type": "string", "enum": ["keyword", "vector", "hybrid", "graph"], "default": "hybrid"},
                "k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
            },
            "required": ["snapshot_id", "query"],
        },
        annotations=READ_ONLY,
    ),
    Tool(
        name="get_symbol_definition",
        description="Get the definition of a symbol by its ID.",
        inputSchema={
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
            },
            "required": ["snapshot_id", "symbol_id"],
        },
        annotations=READ_ONLY,
    ),
    Tool(
        name="get_callers",
        description="Find callers of a symbol (reverse CALLS edges).",
        inputSchema={
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            },
            "required": ["snapshot_id", "symbol_id"],
        },
        annotations=READ_ONLY,
    ),
    Tool(
        name="get_dependencies",
        description="Find dependencies of a symbol (forward CALLS/IMPORTS edges).",
        inputSchema={
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            },
            "required": ["snapshot_id", "symbol_id"],
        },
        annotations=READ_ONLY,
    ),
    Tool(
        name="impact_of_change",
        description="Find potential dependents of a symbol in one snapshot (I01).",
        inputSchema={
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            },
            "required": ["snapshot_id", "symbol_id"],
        },
        annotations=READ_ONLY,
    ),
    Tool(
        name="get_change_report",
        description="Read a saved change report.",
        inputSchema={
            "type": "object",
            "properties": {
                "report_id": {"type": "string", "pattern": "^report_[a-f0-9]{16}$"},
            },
            "required": ["report_id"],
        },
        annotations=READ_ONLY,
    ),
]


# ──────────────────────────────────────────────────────────────────────
# Tool handlers
# ──────────────────────────────────────────────────────────────────────

async def _handle_search_code(arguments: dict[str, Any]) -> CallToolResult:
    from whisperer.contracts import SearchCodeRequest, SnapshotId, RetrievalMode
    from whisperer.service import search_snapshot, load_snapshot

    snapshot_id = arguments["snapshot_id"]
    query = arguments["query"]
    mode = arguments.get("mode", "hybrid")
    k = arguments.get("k", 8)

    result = search_snapshot(
        SearchCodeRequest(
            snapshot_id=SnapshotId(snapshot_id),
            query=query,
            mode=mode,
            k=k,
        )
    )
    snapshot = load_snapshot(SnapshotId(snapshot_id))
    symbols = {node.symbol_id: node.qualified_name for node in snapshot.nodes}
    hit_ids = set(result.chunk_ids)
    chunks = {chunk.chunk_id: chunk for chunk in snapshot.chunks if chunk.chunk_id in hit_ids}

    evidence = [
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
    ]

    return CallToolResult(
        content=[{"type": "text", "text": json.dumps({
            **result.model_dump(mode="json"),
            "snapshot_id": snapshot_id,
            "evidence": evidence,
        }, indent=2)}]
    )


async def _handle_get_symbol_definition(arguments: dict[str, Any]) -> CallToolResult:
    from whisperer.contracts import SnapshotId, SymbolId, WhispererError, ErrorCode
    from whisperer.service import load_snapshot

    snapshot_id = arguments["snapshot_id"]
    symbol_id = arguments["symbol_id"]

    snapshot = load_snapshot(arguments["snapshot_id"])
    node = next((node for node in snapshot.nodes if node.symbol_id == arguments["symbol_id"]), None)
    if node is None:
        raise WhispererError(ErrorCode.NOT_FOUND, "Symbol not found in snapshot")

    return CallToolResult(
        content=[{"type": "text", "text": json.dumps({
            "symbol_id": node.symbol_id,
            "kind": node.kind.value,
            "qualified_name": node.qualified_name,
            "path": node.path,
            "start_line": node.start_line,
            "end_line": node.end_line,
            "signature": node.signature,
        }, indent=2)}]
    )


async def _handle_get_callers(arguments: dict[str, Any]) -> CallToolResult:
    from whisperer.contracts import SnapshotId, SymbolId, WhispererError, ErrorCode
    from whisperer.service import load_snapshot
    from collections import deque

    snapshot_id = arguments["snapshot_id"]
    symbol_id = arguments["symbol_id"]
    depth = arguments.get("depth", 3)
    limit = arguments.get("limit", 20)

    snapshot = load_snapshot(snapshot_id)
    graph = snapshot.graph()

    visited = set()
    callers = []
    edges_out = []
    queue = deque([(symbol_id, 0)])

    while queue and len(callers) < limit:
        current, dist = queue.popleft()
        if current in visited or dist > depth:
            continue
        visited.add(current)

        for edge in graph.edges.get(current, {}).values():
            if edge.kind.value == "CALLS":
                edges_out.append({
                    "source_id": edge.target_id,
                    "target_id": current,
                    "kind": edge.kind.value,
                    "resolution": edge.resolution.value,
                })
                if edge.target_id not in visited:
                    node = snapshot.nodes_by_id.get(edge.target_id)
                    if node:
                        callers.append({
                            "symbol_id": node.symbol_id,
                            "qualified_name": node.qualified_name,
                            "kind": node.kind.value,
                        })
                    queue.append((edge.target_id, dist + 1))

    return CallToolResult(
        content=[{"type": "text", "text": json.dumps({
            "symbol_id": symbol_id,
            "callers": callers,
            "edges": edges_out,
        }, indent=2)}]
    )


async def _handle_get_dependencies(arguments: dict[str, Any]) -> CallToolResult:
    from whisperer.contracts import SnapshotId, SymbolId
    from whisperer.service import load_snapshot
    from collections import deque

    snapshot_id = arguments["snapshot_id"]
    symbol_id = arguments["symbol_id"]
    depth = arguments.get("depth", 3)
    limit = arguments.get("limit", 20)

    snapshot = load_snapshot(snapshot_id)
    graph = snapshot.graph()

    visited = set()
    deps = []
    edges_out = []
    queue = deque([(symbol_id, 0)])

    while queue and len(deps) < limit:
        current, dist = queue.popleft()
        if current in visited or dist > depth:
            continue
        visited.add(current)

        for edge in graph.edges.get(current, {}).values():
            if edge.kind.value in ("CALLS", "IMPORTS"):
                edges_out.append({
                    "source_id": current,
                    "target_id": edge.target_id,
                    "kind": edge.kind.value,
                    "resolution": edge.resolution.value,
                })
                if edge.target_id not in visited:
                    node = snapshot.nodes_by_id.get(edge.target_id)
                    if node:
                        deps.append({
                            "symbol_id": node.symbol_id,
                            "qualified_name": node.qualified_name,
                            "kind": node.kind.value,
                        })
                    queue.append((edge.target_id, dist + 1))

    return CallToolResult(
        content=[{"type": "text", "text": json.dumps({
            "symbol_id": symbol_id,
            "dependencies": deps,
            "edges": edges_out,
        }, indent=2)}]
    )


async def _handle_impact_of_change(arguments: dict[str, Any]) -> CallToolResult:
    from whisperer.contracts import SnapshotId, SymbolId, WhispererError, ErrorCode
    from whisperer.service import load_snapshot
    from whisperer.safety import impact_paths_from

    snapshot_id = arguments["snapshot_id"]
    symbol_id = arguments["symbol_id"]
    depth = arguments.get("depth", 3)
    limit = arguments.get("limit", 20)

    snapshot = load_snapshot(snapshot_id)
    symbol = next((node for node in snapshot.nodes if node.symbol_id == symbol_id), None)
    if symbol is None:
        raise WhispererError(ErrorCode.NOT_FOUND, "Symbol not found in snapshot")

    paths, truncated = impact_paths_from(snapshot.graph(), symbol, depth, limit)
    return CallToolResult(
        content=[{"type": "text", "text": json.dumps({
            "snapshot_id": snapshot_id,
            "symbol_id": symbol_id,
            "impact_paths": paths,
            "truncated": truncated,
        }, indent=2)}]
    )


async def _handle_get_change_report(arguments: dict[str, Any]) -> CallToolResult:
    from whisperer.contracts import ReportId
    from whisperer.service import load_report

    report_id = arguments["report_id"]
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

    return CallToolResult(
        content=[{"type": "text", "text": json.dumps(data, indent=2)}]
    )


# ──────────────────────────────────────────────────────────────────────
# Server setup
# ──────────────────────────────────────────────────────────────────────

TOOL_HANDLERS = {
    "search_code": _handle_search_code,
    "get_symbol_definition": _handle_get_symbol_definition,
    "get_callers": _handle_get_callers,
    "get_dependencies": _handle_get_dependencies,
    "impact_of_change": _handle_impact_of_change,
    "get_change_report": _handle_get_change_report,
}

TOOL_DEFINITIONS = [
    Tool(
        name="search_code",
        description="Search a saved snapshot and return ranked source previews and symbol IDs.",
        inputSchema={
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                "query": {"type": "string", "minLength": 1, "maxLength": 1000},
                "mode": {"type": "string", "enum": ["keyword", "vector", "hybrid", "graph"], "default": "hybrid"},
                "k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
            },
            "required": ["snapshot_id", "query"],
        },
        annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False),
    ),
    Tool(
        name="get_symbol_definition",
        description="Get the definition of a symbol by its ID.",
        inputSchema={
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
            },
            "required": ["snapshot_id", "symbol_id"],
        },
        annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False),
    ),
    Tool(
        name="get_callers",
        description="Find callers of a symbol (reverse CALLS edges).",
        inputSchema={
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            },
            "required": ["snapshot_id", "symbol_id"],
        },
        annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False),
    ),
    Tool(
        name="get_dependencies",
        description="Find dependencies of a symbol (forward CALLS/IMPORTS edges).",
        inputSchema={
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            },
            "required": ["snapshot_id", "symbol_id"],
        },
        annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False),
    ),
    Tool(
        name="impact_of_change",
        description="Find potential dependents of a symbol in one snapshot (I01).",
        inputSchema={
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string", "pattern": "^snap_[a-f0-9]{16}$"},
                "symbol_id": {"type": "string", "pattern": "^sym_[a-f0-9]{16}$"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            },
            "required": ["snapshot_id", "symbol_id"],
        },
        annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False),
    ),
    Tool(
        name="get_change_report",
        description="Read a saved change report.",
        inputSchema={
            "type": "object",
            "properties": {
                "report_id": {"type": "string", "pattern": "^report_[a-f0-9]{16}$"},
            },
            "required": ["report_id"],
        },
        annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False),
    ),
]


async def _list_tools(
    context: ServerRequestContext,
    params: Any | None,
) -> Any:
    from mcp.types import ListToolsResult
    return ListToolsResult(tools=TOOL_DEFINITIONS)


async def _call_tool(
    context: ServerRequestContext,
    params: CallToolRequestParams,
) -> Any:
    handler = TOOL_HANDLERS.get(params.name)
    if not handler:
        raise ValueError(f"Unknown tool: {params.name}")
    return await handler(params.arguments)


# ──────────────────────────────────────────────────────────────────────
# Server setup
# ──────────────────────────────────────────────────────────────────────

server = Server(
    name="whisperer",
    on_list_tools=_list_tools,
    on_call_tool=_call_tool,
)


async def main() -> None:
    from mcp.server.stdio import stdio_server
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())