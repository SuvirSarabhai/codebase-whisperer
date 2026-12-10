"""Conservative reference resolution for Python symbols."""

from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass
from pathlib import Path

from whisperer.contracts import (
    Edge,
    EdgeId,
    EdgeKind,
    NodeKind,
    Resolution,
    SnapshotId,
)

from .ast_extract import SymbolInfo


@dataclass(frozen=True)
class ResolutionResult:
    """Result of resolving references."""

    edges: list[Edge]
    unresolved: list[dict]


def _make_edge_id() -> EdgeId:
    """Create a deterministic edge ID."""
    import os

    return EdgeId(hashlib.sha256(os.urandom(32)).hexdigest()[:64])


def _build_symbol_index(symbols: list[SymbolInfo]) -> dict[str, SymbolInfo]:
    """Build an index of symbols by qualified name."""
    index = {}
    for sym in symbols:
        index[sym.qualified_name] = sym
    return index


def _resolve_imports(
    file_path: Path,
    snapshot_id: SnapshotId,
    symbol_index: dict[str, SymbolInfo],
    source_symbol: SymbolInfo,
) -> list[Edge]:
    """Resolve import statements in a file."""
    edges = []

    try:
        content = file_path.read_text(encoding="utf-8")
        tree = ast.parse(content, filename=str(file_path))
    except (UnicodeDecodeError, SyntaxError):
        return edges

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                # Try to resolve the imported module
                module_name = alias.name
                target = None
                resolution = Resolution.UNRESOLVED
                reason = "external or unresolved import"

                # Check if it's a local module
                if module_name in symbol_index:
                    target = symbol_index[module_name].symbol_id
                    resolution = Resolution.RESOLVED
                    reason = "direct"
                elif module_name.startswith("."):
                    # Relative import - could resolve with more context
                    resolution = Resolution.UNRESOLVED
                    reason = "relative import not fully resolved"

                edge = Edge(
                    edge_id=_make_edge_id(),
                    snapshot_id=snapshot_id,
                    source_id=source_symbol.symbol_id,
                    target_id=target,
                    kind=EdgeKind.IMPORTS,
                    resolution=resolution,
                    span=(node.lineno, node.end_lineno or node.lineno),
                    reason=reason,
                )
                edges.append(edge)

        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            level = node.level

            for alias in node.names:
                imported_name = alias.name
                target = None
                resolution = Resolution.UNRESOLVED
                reason = "external or unresolved import"

                # Build the full import path
                if level > 0:
                    # Relative import
                    base = (
                        source_symbol.qualified_name.rsplit(".", level)[0]
                        if level <= source_symbol.qualified_name.count(".")
                        else ""
                    )
                    full_name = (
                        f"{base}.{module}.{imported_name}" if module else f"{base}.{imported_name}"
                    )
                else:
                    full_name = f"{module}.{imported_name}" if module else imported_name

                if full_name in symbol_index:
                    target = symbol_index[full_name].symbol_id
                    resolution = Resolution.RESOLVED
                    reason = "direct"
                elif module in symbol_index:
                    # Import from module
                    target = symbol_index[module].symbol_id
                    resolution = Resolution.RESOLVED
                    reason = "direct module import"

                edge = Edge(
                    edge_id=_make_edge_id(),
                    snapshot_id=snapshot_id,
                    source_id=source_symbol.symbol_id,
                    target_id=target,
                    kind=EdgeKind.IMPORTS,
                    resolution=resolution,
                    span=(node.lineno, node.end_lineno or node.lineno),
                    reason=reason,
                )
                edges.append(edge)

    return edges


def _resolve_calls(
    file_path: Path,
    snapshot_id: SnapshotId,
    symbol_index: dict[str, SymbolInfo],
    source_symbol: SymbolInfo,
) -> list[Edge]:
    """Resolve direct function calls in a file."""
    edges = []

    try:
        content = file_path.read_text(encoding="utf-8")
        tree = ast.parse(content, filename=str(file_path))
    except (UnicodeDecodeError, SyntaxError):
        return edges

    # Find the function/method node for this symbol
    target_node = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.lineno == source_symbol.start_line:
                target_node = node
                break

    if target_node is None:
        return edges

    # Track local definitions to handle shadowing
    local_names = set()

    class CallVisitor(ast.NodeVisitor):
        def __init__(self):
            self.calls: list[tuple[ast.Call, int, int]] = []

        def visit_Name(self, node: ast.Name):
            if isinstance(node.ctx, ast.Store):
                local_names.add(node.id)
            self.generic_visit(node)

        def visit_FunctionDef(self, node: ast.FunctionDef):
            local_names.add(node.name)
            self.generic_visit(node)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
            local_names.add(node.name)
            self.generic_visit(node)

        def visit_ClassDef(self, node: ast.ClassDef):
            local_names.add(node.name)
            self.generic_visit(node)

        def visit_Call(self, node: ast.Call):
            self.calls.append((node, node.lineno, node.end_lineno or node.lineno))
            self.generic_visit(node)

    visitor = CallVisitor()
    visitor.visit(target_node)

    for call_node, start_line, end_line in visitor.calls:
        func_name = None
        if isinstance(call_node.func, ast.Name):
            func_name = call_node.func.id
        elif isinstance(call_node.func, ast.Attribute):
            # Method call - we can't resolve without type inference
            func_name = call_node.func.attr
        else:
            continue

        # Check for shadowing
        if func_name in local_names:
            edge = Edge(
                edge_id=_make_edge_id(),
                snapshot_id=snapshot_id,
                source_id=source_symbol.symbol_id,
                target_id=None,
                kind=EdgeKind.CALLS,
                resolution=Resolution.UNRESOLVED,
                span=(start_line, end_line),
                reason="shadowed by local definition",
            )
            edges.append(edge)
            continue

        # Try to resolve
        target = None
        resolution = Resolution.UNRESOLVED
        reason = "unresolved call"

        if func_name in symbol_index:
            target = symbol_index[func_name].symbol_id
            resolution = Resolution.RESOLVED
            reason = "direct"

        edge = Edge(
            edge_id=_make_edge_id(),
            snapshot_id=snapshot_id,
            source_id=source_symbol.symbol_id,
            target_id=target,
            kind=EdgeKind.CALLS,
            resolution=resolution,
            span=(start_line, end_line),
            reason=reason,
        )
        edges.append(edge)

    return edges


def _resolve_contains(
    symbols: list[SymbolInfo],
    snapshot_id: SnapshotId,
) -> list[Edge]:
    """Resolve CONTAINS relationships (modules contain classes/functions)."""
    edges = []

    # Build parent-child relationships
    for sym in symbols:
        if sym.kind in (NodeKind.CLASS, NodeKind.FUNCTION, NodeKind.METHOD):
            # Find parent
            parts = sym.qualified_name.split(".")
            if len(parts) > 1:
                parent_name = ".".join(parts[:-1])
                for parent_sym in symbols:
                    if parent_sym.qualified_name == parent_name:
                        edge = Edge(
                            edge_id=_make_edge_id(),
                            snapshot_id=snapshot_id,
                            source_id=parent_sym.symbol_id,
                            target_id=sym.symbol_id,
                            kind=EdgeKind.CONTAINS,
                            resolution=Resolution.RESOLVED,
                            span=(sym.start_line, sym.end_line),
                            reason="direct",
                        )
                        edges.append(edge)
                        break

    return edges


def _resolve_inherits(
    symbols: list[SymbolInfo],
    snapshot_id: SnapshotId,
) -> list[Edge]:
    """Resolve INHERITS relationships (class inheritance)."""
    symbol_index = _build_symbol_index(symbols)
    edges = []

    for sym in symbols:
        if sym.kind == NodeKind.CLASS and sym.signature:
            bases = sym.signature.get("bases", [])
            for base in bases:
                # Try to resolve the base class
                target = None
                resolution = Resolution.UNRESOLVED
                reason = "unresolved base class"

                if base in symbol_index:
                    target = symbol_index[base].symbol_id
                    resolution = Resolution.RESOLVED
                    reason = "direct"

                edge = Edge(
                    edge_id=_make_edge_id(),
                    snapshot_id=snapshot_id,
                    source_id=sym.symbol_id,
                    target_id=target,
                    kind=EdgeKind.INHERITS,
                    resolution=resolution,
                    span=(sym.start_line, sym.end_line),
                    reason=reason,
                )
                edges.append(edge)

    return edges


def resolve_references(
    symbols: list[SymbolInfo],
    snapshot_id: SnapshotId,
    storage_root: Path,
    manifest_entries: list,
) -> ResolutionResult:
    """Resolve all references between symbols."""
    symbol_index = _build_symbol_index(symbols)
    all_edges: list[Edge] = []
    unresolved: list[dict] = []

    # Group symbols by file
    symbols_by_file: dict[str, list[SymbolInfo]] = {}
    for sym in symbols:
        if sym.path not in symbols_by_file:
            symbols_by_file[sym.path] = []
        symbols_by_file[sym.path].append(sym)

    # Resolve for each file
    for rel_path, file_symbols in symbols_by_file.items():
        # Find the manifest entry for this file
        entry = next((e for e in manifest_entries if e.relative_path == rel_path), None)
        if entry is None or entry.kind != "python":
            continue

        content_path = storage_root / entry.content_location

        # Get module symbol for imports
        module_symbol = next((s for s in file_symbols if s.kind == NodeKind.MODULE), None)
        if module_symbol:
            # Resolve imports at module level
            all_edges.extend(
                _resolve_imports(content_path, snapshot_id, symbol_index, module_symbol)
            )

        # Resolve calls and other relations for each function/class
        for sym in file_symbols:
            if sym.kind in (NodeKind.FUNCTION, NodeKind.METHOD):
                all_edges.extend(_resolve_calls(content_path, snapshot_id, symbol_index, sym))

    # Resolve CONTAINS relationships
    all_edges.extend(_resolve_contains(symbols, snapshot_id))

    # Resolve INHERITS relationships
    all_edges.extend(_resolve_inherits(symbols, snapshot_id))

    # Collect unresolved edges
    for edge in all_edges:
        if edge.resolution == Resolution.UNRESOLVED:
            unresolved.append(
                {
                    "source": edge.source_id,
                    "target": edge.target_id,
                    "kind": edge.kind.value,
                    "reason": edge.reason,
                    "span": edge.span,
                }
            )

    return ResolutionResult(edges=all_edges, unresolved=unresolved)
