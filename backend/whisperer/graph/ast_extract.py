"""AST-based symbol extraction for Python files."""

from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass
from pathlib import Path

from whisperer.contracts import NodeKind, SnapshotId, SymbolId


@dataclass(frozen=True)
class SymbolInfo:
    """Information about an extracted symbol."""

    symbol_id: SymbolId
    kind: NodeKind
    qualified_name: str
    path: str
    start_line: int
    end_line: int
    signature: dict | None = None


def _make_symbol_id(snapshot_id: SnapshotId, qualified_name: str, kind: NodeKind) -> SymbolId:
    """Create a deterministic symbol ID."""
    content = f"{snapshot_id}|{kind.value}|{qualified_name}"
    return SymbolId(hashlib.sha256(content.encode()).hexdigest()[:64])


def _get_qualified_name(node: ast.AST, parent_prefix: str = "") -> str:
    """Get the qualified name of a symbol."""
    if hasattr(node, "name"):
        name = node.name
    else:
        name = "unknown"
    if parent_prefix:
        return f"{parent_prefix}.{name}"
    return name


def _extract_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict:
    """Extract function signature information."""
    args = []
    for arg in node.args.args:
        arg_info = {"name": arg.arg}
        if arg.annotation:
            arg_info["annotation"] = ast.unparse(arg.annotation)
        args.append(arg_info)

    defaults_count = len(node.args.defaults)
    non_defaults = len(node.args.args) - defaults_count

    for i, arg in enumerate(args):
        if i >= non_defaults:
            arg["has_default"] = True
            default_idx = i - non_defaults
            arg["default"] = ast.unparse(node.args.defaults[default_idx])
        else:
            arg["has_default"] = False

    returns = None
    if node.returns:
        returns = ast.unparse(node.returns)

    return {
        "args": args,
        "returns": returns,
        "is_async": isinstance(node, ast.AsyncFunctionDef),
    }


def extract_symbols_from_file(
    file_path: Path,
    snapshot_id: SnapshotId,
    relative_path: str,
) -> list[SymbolInfo]:
    """Extract all symbols from a Python file."""
    try:
        content = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return []

    try:
        tree = ast.parse(content, filename=str(file_path))
    except SyntaxError:
        return []

    symbols: list[SymbolInfo] = []

    class SymbolVisitor(ast.NodeVisitor):
        def __init__(self):
            self.current_class: str | None = None
            self.current_function: str | None = None

        def visit_Module(self, node: ast.Module) -> None:
            # Module symbol
            symbol_id = _make_symbol_id(
                snapshot_id, relative_path.replace("/", ".").replace(".py", ""), NodeKind.MODULE
            )
            symbols.append(
                SymbolInfo(
                    symbol_id=symbol_id,
                    kind=NodeKind.MODULE,
                    qualified_name=relative_path.replace("/", ".").replace(".py", ""),
                    path=relative_path,
                    start_line=1,
                    end_line=len(content.splitlines()),
                )
            )
            self.generic_visit(node)

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            qualified_name = _get_qualified_name(node, self.current_class or "")
            symbol_id = _make_symbol_id(snapshot_id, qualified_name, NodeKind.CLASS)

            old_class = self.current_class
            self.current_class = qualified_name

            symbols.append(
                SymbolInfo(
                    symbol_id=symbol_id,
                    kind=NodeKind.CLASS,
                    qualified_name=qualified_name,
                    path=relative_path,
                    start_line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    signature={"bases": [ast.unparse(b) for b in node.bases]},
                )
            )
            self.generic_visit(node)
            self.current_class = old_class

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self._visit_function(node)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self._visit_function(node)

        def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
            is_method = self.current_class is not None
            kind = NodeKind.METHOD if is_method else NodeKind.FUNCTION
            qualified_name = _get_qualified_name(node, self.current_class or "")
            symbol_id = _make_symbol_id(snapshot_id, qualified_name, kind)

            old_function = self.current_function
            self.current_function = qualified_name

            symbols.append(
                SymbolInfo(
                    symbol_id=symbol_id,
                    kind=kind,
                    qualified_name=qualified_name,
                    path=relative_path,
                    start_line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    signature=_extract_signature(node),
                )
            )
            self.generic_visit(node)
            self.current_function = old_function

    visitor = SymbolVisitor()
    visitor.visit(tree)
    return symbols


def extract_symbols(
    manifest_entries: list,
    snapshot_id: SnapshotId,
    storage_root: Path,
) -> list[SymbolInfo]:
    """Extract symbols from all Python files in a manifest."""
    all_symbols: list[SymbolInfo] = []

    for entry in manifest_entries:
        if entry.kind == "python":
            content_path = storage_root / entry.content_location
            symbols = extract_symbols_from_file(content_path, snapshot_id, entry.relative_path)
            all_symbols.extend(symbols)

    return all_symbols
