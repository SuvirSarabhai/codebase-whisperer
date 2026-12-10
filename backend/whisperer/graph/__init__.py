"""
AST parsing, symbol table, resolution, and graph persistence.

Two-pass AST: collect definitions, then resolve imports/calls.
Produces typed nodes and edges for NetworkX MultiDiGraph.
"""

from __future__ import annotations

import ast
import hashlib
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import networkx as nx

from whisperer.contracts import (
    Chunk,
    ChunkId,
    Edge,
    EdgeId,
    EdgeKind,
    ManifestEntry,
    Node,
    NodeKind,
    Resolution,
    SnapshotId,
    SymbolId,
)

# ──────────────────────────────────────────────────────────────────────
# AST visitor for definition collection (pass 1)
# ──────────────────────────────────────────────────────────────────────


@dataclass(slots=True)
class Definition:
    qualified_name: str
    kind: NodeKind
    path: str
    start_line: int
    end_line: int
    signature: dict[str, Any]
    node: ast.AST


class DefinitionCollector(ast.NodeVisitor):
    """First pass: collect all definitions with qualified names and spans."""

    def __init__(self, module_path: str, module_name: str):
        self.module_path = module_path
        self.module_name = module_name
        self.definitions: list[Definition] = []
        self._current_class: str | None = None

    def _qualified(self, name: str) -> str:
        parts = [self._current_class or self.module_name]
        parts.append(name)
        return ".".join(parts)

    def visit_Module(self, node: ast.Module) -> None:
        # Compute end_line from body since Module may not have end_lineno in Python 3.11
        end_line = 1
        if node.body:
            last_node = node.body[-1]
            end_line = getattr(last_node, "end_lineno", None) or getattr(last_node, "lineno", 1)
        self.definitions.append(
            Definition(
                qualified_name=self.module_name,
                kind=NodeKind.MODULE,
                path=self.module_path,
                start_line=1,
                end_line=end_line,
                signature={},
                node=node,
            )
        )
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        qual = self._qualified(node.name)
        self.definitions.append(
            Definition(
                qualified_name=qual,
                kind=NodeKind.CLASS,
                path=self.module_path,
                start_line=node.lineno,
                end_line=node.end_lineno or node.lineno,
                signature={"bases": [self._get_name(b) for b in node.bases]},
                node=node,
            )
        )
        prev = self._current_class
        self._current_class = qual
        self.generic_visit(node)
        self._current_class = prev

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        qual = self._qualified(node.name)
        kind = NodeKind.METHOD if self._current_class else NodeKind.FUNCTION
        self.definitions.append(
            Definition(
                qualified_name=qual,
                kind=kind,
                path=self.module_path,
                start_line=node.lineno,
                end_line=node.end_lineno or node.lineno,
                signature=self._extract_signature(node),
                node=node,
            )
        )

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.visit_FunctionDef(node)

    def _get_name(self, node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return f"{self._get_name(node.value)}.{node.attr}"
        return ""

    def _extract_signature(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, Any]:
        args = node.args
        return {
            "decorated": bool(node.decorator_list),
            "posonly": [a.arg for a in args.posonlyargs],
            "args": [a.arg for a in args.args],
            "kwonly": [a.arg for a in args.kwonlyargs],
            "vararg": args.vararg.arg if args.vararg else None,
            "kwarg": args.kwarg.arg if args.kwarg else None,
            "defaults": [self._const_str(d) for d in args.defaults],
            "kw_defaults": [self._const_str(d) for d in args.kw_defaults],
        }

    def _const_str(self, node: ast.AST | None) -> str | None:
        if node is None:
            return None
        try:
            return ast.get_source_segment("", node) or ast.dump(node)
        except Exception:
            return ast.dump(node)


# ──────────────────────────────────────────────────────────────────────
# Import and call resolution (pass 2)
# ──────────────────────────────────────────────────────────────────────


@dataclass(slots=True)
class ResolvedEdge:
    source_qual: str
    target_qual: str | None
    kind: EdgeKind
    resolution: Resolution
    path: str
    span: tuple[int, int]
    reason: str | None = None
    reference: str | None = None
    call_arguments: tuple[int, tuple[str, ...]] | None = None


def _bound_names(scope: ast.Module | ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """Conservatively collect names that can shadow direct references."""
    names = set()
    if not isinstance(scope, ast.Module):
        names.update(arg.arg for arg in ast.walk(scope.args) if isinstance(arg, ast.arg))
    pending = list(scope.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if not isinstance(scope, ast.Module):
                names.add(node.name)
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if not isinstance(scope, ast.Module):
                names.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
        if isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            names.add(node.name)
        if isinstance(node, ast.MatchMapping) and node.rest:
            names.add(node.rest)
        pending.extend(ast.iter_child_nodes(node))
    return names


class ResolutionVisitor(ast.NodeVisitor):
    """Second pass: resolve imports and calls using collected definitions."""

    def __init__(
        self,
        module_path: str,
        module_name: str,
        all_defs: dict[str, Definition],
        current_file_defs: dict[str, Definition],
    ):
        self.module_path = module_path
        self.module_name = module_name
        self.all_defs = all_defs
        self.current_file_defs = current_file_defs
        self.edges: list[ResolvedEdge] = []
        self._imports: dict[str, str] = {}  # alias -> module
        self._from_imports: dict[str, tuple[str, str]] = {}  # name -> (module, alias)
        self._local_names: set[str] = set()
        self._current_class: str | None = None
        self._current_function: str | None = None

    def visit_Import(self, node: ast.Import) -> None:
        if self._current_function or self._current_class:
            return
        for alias in node.names:
            mod_name = alias.name
            as_name = alias.asname or alias.name.split(".")[0]
            if as_name in self._imports or as_name in self._from_imports:
                self._local_names.add(as_name)
            self._imports[as_name] = mod_name
            # Check if internal
            target_qual = None
            resolution = Resolution.UNRESOLVED
            reason = "external or not in snapshot"
            if mod_name in self.all_defs:
                target_qual = mod_name
                resolution = Resolution.RESOLVED
                reason = None
            elif any(d.qualified_name.startswith(mod_name + ".") for d in self.all_defs.values()):
                # Package import - unresolved for now
                resolution = Resolution.UNRESOLVED
                reason = "package import not resolved to single target"
            self.edges.append(
                ResolvedEdge(
                    source_qual=self.module_name,
                    target_qual=target_qual,
                    kind=EdgeKind.IMPORTS,
                    resolution=resolution,
                    path=self.module_path,
                    span=(node.lineno, node.end_lineno or node.lineno),
                    reason=reason,
                    reference=mod_name,
                )
            )
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if self._current_function or self._current_class:
            return
        package = (
            self.module_name.split(".")[:-1]
            if not self.module_path.endswith("/__init__.py")
            else self.module_name.split(".")
        )
        if node.level > len(package):
            return
        prefix = package[: len(package) - node.level + 1] if node.level else []
        full_module = ".".join([*prefix, *([node.module] if node.module else [])])

        for alias in node.names:
            imported_name = alias.name
            as_name = alias.asname or imported_name
            if as_name in self._imports or as_name in self._from_imports:
                self._local_names.add(as_name)
            self._from_imports[as_name] = (full_module, imported_name)

            # Resolve
            target_qual = f"{full_module}.{imported_name}"
            resolution = Resolution.UNRESOLVED
            reason = "not found in snapshot"
            if target_qual in self.all_defs:
                resolution = Resolution.RESOLVED
                reason = None
            elif full_module in self.all_defs:
                reason = "internal symbol missing"
            self.edges.append(
                ResolvedEdge(
                    source_qual=self.module_name,
                    target_qual=target_qual if resolution != Resolution.UNRESOLVED else None,
                    kind=EdgeKind.IMPORTS,
                    resolution=resolution,
                    path=self.module_path,
                    span=(node.lineno, node.end_lineno or node.lineno),
                    reason=reason,
                    reference=target_qual,
                )
            )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        target = None
        reference = None
        reason = "unsupported call"
        if isinstance(func, ast.Name) and func.id not in self._local_names:
            if func.id in self.current_file_defs and func.id not in self._from_imports:
                reference = self.current_file_defs[func.id].qualified_name
            elif func.id in self._from_imports:
                reference = ".".join(self._from_imports[func.id])
            else:
                prefix = self.module_name + "." + func.id
                reference = prefix if func.id not in self._imports else None
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            base = func.value.id
            if base in self._imports and base not in self._local_names:
                reference = f"{self._imports[base]}.{func.attr}"

        if reference in self.all_defs:
            target = reference
            reason = None
        elif reference:
            reason = "internal symbol missing"

        arguments = None
        if not any(isinstance(arg, ast.Starred) for arg in node.args) and all(
            keyword.arg is not None for keyword in node.keywords
        ):
            arguments = (len(node.args), tuple(keyword.arg for keyword in node.keywords))
        self.edges.append(
            ResolvedEdge(
                source_qual=self._current_function or self.module_name,
                target_qual=target,
                kind=EdgeKind.CALLS,
                resolution=Resolution.RESOLVED if target else Resolution.UNRESOLVED,
                path=self.module_path,
                span=(node.lineno, node.end_lineno or node.lineno),
                reason=reason,
                reference=reference,
                call_arguments=arguments,
            )
        )
        self.generic_visit(node)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        # Lambda parameters introduce a separate lexical scope.
        return

    def visit_ListComp(self, node: ast.ListComp) -> None:
        return

    visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_ListComp

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        if self._current_function is not None:
            return
        previous = self._local_names
        self._local_names = previous | _bound_names(node)
        self._current_function = f"{self._current_class or self.module_name}.{node.name}"
        for statement in node.body:
            self.visit(statement)
        self._current_function = None
        self._local_names = previous

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.visit_FunctionDef(node)

    def _get_name(self, node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return f"{self._get_name(node.value)}.{node.attr}"
        return ""

    def visit_ClassDef(self, node: ast.ClassDef) -> None:

        # Resolve INHERITS edges for base classes
        class_qual = (
            f"{self.module_name}.{node.name}"
            if self._current_class is None
            else f"{self._current_class}.{node.name}"
        )
        prev_class = self._current_class
        self._current_class = class_qual

        for base in node.bases:
            base_name = self._get_name(base)
            if not base_name:
                continue
            # Try to resolve base class in current file defs
            target_qual = None
            resolution = Resolution.UNRESOLVED
            reason = "base class not found in snapshot"
            if base_name in self.current_file_defs:
                target_qual = self.current_file_defs[base_name].qualified_name
                resolution = Resolution.RESOLVED
                reason = None
            elif base_name in self._from_imports:
                mod, imported = self._from_imports[base_name]
                target_qual = f"{mod}.{imported}"
                resolution = (
                    Resolution.RESOLVED if target_qual in self.all_defs else Resolution.INFERRED
                )
                reason = None if resolution == Resolution.RESOLVED else "inferred from import"
            elif base_name in self._imports:
                # Base class from module import
                full_mod = self._imports[base_name]
                target_qual = f"{full_mod}.{base_name}"
                resolution = (
                    Resolution.RESOLVED if target_qual in self.all_defs else Resolution.INFERRED
                )
                reason = (
                    None if resolution == Resolution.RESOLVED else "inferred from module import"
                )

            if target_qual:
                self.edges.append(
                    ResolvedEdge(
                        source_qual=class_qual,
                        target_qual=target_qual if resolution != Resolution.UNRESOLVED else None,
                        kind=EdgeKind.INHERITS,
                        resolution=resolution,
                        path=self.module_path,
                        span=(node.lineno, node.end_lineno or node.lineno),
                        reason=reason,
                    )
                )

        self.generic_visit(node)
        self._current_class = prev_class

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Name):
                self._local_names.add(target.id)
        self.generic_visit(node)


# ──────────────────────────────────────────────────────────────────────
# Graph building and persistence
# ──────────────────────────────────────────────────────────────────────


@dataclass(slots=True)
class GraphBuildResult:
    graph: nx.MultiDiGraph
    nodes: list[Node]
    edges: list[Edge]
    chunks: list[Chunk]
    diagnostics: list[str]


def _make_symbol_id(qualified_name: str, kind: NodeKind, path: str) -> SymbolId:
    """Create deterministic symbol ID from qualified name, kind, and path."""
    content = f"{kind.value}:{qualified_name}:{path}"
    return f"sym_{hashlib.sha256(content.encode()).hexdigest()[:16]}"


def _make_edge_id(
    source: SymbolId, target: SymbolId | None, kind: EdgeKind, path: str, span: tuple[int, int]
) -> EdgeId:
    """Create deterministic edge ID."""
    target_str = target or "unresolved"
    content = f"{source}:{target_str}:{kind.value}:{path}:{span[0]}:{span[1]}"
    return f"edge_{hashlib.sha256(content.encode()).hexdigest()[:16]}"


def _make_chunk_id(snapshot_id: SnapshotId, path: str, start: int, end: int) -> ChunkId:
    """Create deterministic chunk ID."""
    content = f"{snapshot_id}:{path}:{start}:{end}"
    return f"chunk_{hashlib.sha256(content.encode()).hexdigest()[:16]}"


def build_graph(
    snapshot_id: SnapshotId,
    manifest: list[ManifestEntry],
    repo_root: Path,
) -> GraphBuildResult:
    """Build graph from captured source files."""
    graph = nx.MultiDiGraph()
    nodes: list[Node] = []
    edges: list[Edge] = []
    chunks: list[Chunk] = []
    diagnostics: list[str] = []

    # Pass 1: collect all definitions
    all_defs: dict[str, Definition] = {}
    file_defs: dict[str, list[Definition]] = {}
    trees = {}
    sources = {}

    for entry in manifest:
        if entry.kind != "python":
            continue
        abs_path = Path(entry.immutable_location)
        if not abs_path.exists():
            diagnostics.append(f"Source file missing: {entry.relative_path}")
            continue

        try:
            source = abs_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            diagnostics.append(f"Non-UTF-8 file skipped: {entry.relative_path}")
            continue
        except OSError as e:
            diagnostics.append(f"Cannot read {entry.relative_path}: {e}")
            continue

        try:
            tree = ast.parse(source, filename=entry.relative_path)
        except SyntaxError as e:
            diagnostics.append(f"Parse error in {entry.relative_path}: {e}")
            continue

        module_name = (
            entry.relative_path.removesuffix("/__init__.py").replace("/", ".").removesuffix(".py")
        )
        trees[entry.relative_path] = (tree, module_name)
        sources[entry.relative_path] = source
        collector = DefinitionCollector(entry.relative_path, module_name)
        collector.visit(tree)

        for defn in collector.definitions:
            all_defs[defn.qualified_name] = defn
            file_defs.setdefault(entry.relative_path, []).append(defn)

    counts = Counter(d.qualified_name for definitions in file_defs.values() for d in definitions)
    for name, count in counts.items():
        if count > 1:
            diagnostics.append(f"Ambiguous definition: {name}")
            del all_defs[name]

    # Create nodes and build qualified_name -> symbol_id lookup
    qual_to_symbol_id: dict[str, SymbolId] = {}
    for defn in all_defs.values():
        symbol_id = _make_symbol_id(defn.qualified_name, defn.kind, defn.path)
        qual_to_symbol_id[defn.qualified_name] = symbol_id
        node = Node(
            snapshot_id=snapshot_id,
            symbol_id=symbol_id,
            kind=defn.kind,
            qualified_name=defn.qualified_name,
            path=defn.path,
            start_line=defn.start_line,
            end_line=defn.end_line,
            signature=defn.signature,
            fingerprint=hashlib.sha256(ast.dump(defn.node).encode()).hexdigest(),
        )
        nodes.append(node)
        graph.add_node(symbol_id, node=node)

    for path, (_, module_name) in trees.items():
        module_id = qual_to_symbol_id.get(module_name)
        if module_id is None:
            continue
        file_id = _make_symbol_id(path, NodeKind.FILE, path)
        span = (1, max(1, len(sources[path].splitlines())))
        file_node = Node(
            snapshot_id=snapshot_id,
            symbol_id=file_id,
            kind=NodeKind.FILE,
            qualified_name=path,
            path=path,
            start_line=span[0],
            end_line=span[1],
            fingerprint=graph.nodes[module_id]["node"].fingerprint,
        )
        edge = Edge(
            edge_id=_make_edge_id(file_id, module_id, EdgeKind.CONTAINS, path, span),
            snapshot_id=snapshot_id,
            source_id=file_id,
            target_id=module_id,
            kind=EdgeKind.CONTAINS,
            resolution=Resolution.RESOLVED,
            path=path,
            span=span,
        )
        nodes.append(file_node)
        edges.append(edge)
        graph.add_node(file_id, node=file_node)
        graph.add_edge(file_id, module_id, key=edge.edge_id, edge=edge)

    # Add CONTAINS edges (module->classes/functions, class->methods)
    for defn in all_defs.values():
        symbol_id = qual_to_symbol_id[defn.qualified_name]
        parts = defn.qualified_name.split(".")
        if len(parts) > 1:
            parent_qual = ".".join(parts[:-1])
            if parent_qual in qual_to_symbol_id:
                parent_id = qual_to_symbol_id[parent_qual]
                edge_id = _make_edge_id(
                    parent_id,
                    symbol_id,
                    EdgeKind.CONTAINS,
                    defn.path,
                    (defn.start_line, defn.end_line),
                )
                edge = Edge(
                    edge_id=edge_id,
                    snapshot_id=snapshot_id,
                    source_id=parent_id,
                    target_id=symbol_id,
                    kind=EdgeKind.CONTAINS,
                    resolution=Resolution.RESOLVED,
                    path=defn.path,
                    span=(defn.start_line, defn.end_line),
                )
                edges.append(edge)
                graph.add_edge(parent_id, symbol_id, key=edge_id, edge=edge)

    # Pass 2: resolve edges
    for path, (tree, module_name) in trees.items():
        current_defs = {
            d.qualified_name.rsplit(".", 1)[-1]: d
            for d in file_defs[path]
            if d.qualified_name.rpartition(".")[0] == module_name and d.qualified_name in all_defs
        }
        visitor = ResolutionVisitor(
            module_path=path,
            module_name=module_name,
            all_defs=all_defs,
            current_file_defs=current_defs,
        )
        visitor._local_names = _bound_names(tree) | {
            name.rsplit(".", 1)[-1]
            for name, count in counts.items()
            if count > 1 and name.rpartition(".")[0] == module_name
        }
        visitor.visit(tree)

        for redge in visitor.edges:
            # Look up actual source symbol ID from our node registry
            source_id = qual_to_symbol_id.get(redge.source_qual)

            # Find actual target symbol ID
            actual_target_id = None
            if redge.target_qual and redge.target_qual in qual_to_symbol_id:
                actual_target_id = qual_to_symbol_id[redge.target_qual]

            # Only create edge if we have a valid source
            if source_id is None:
                continue

            edge_id = _make_edge_id(source_id, actual_target_id, redge.kind, path, redge.span)
            edge = Edge(
                edge_id=edge_id,
                snapshot_id=snapshot_id,
                source_id=source_id,
                target_id=actual_target_id,
                kind=redge.kind,
                resolution=redge.resolution,
                path=redge.path,
                span=redge.span,
                reason=redge.reason,
                reference=redge.reference,
                call_arguments=redge.call_arguments,
            )
            edges.append(edge)
            if actual_target_id and edge.resolution == Resolution.RESOLVED:
                graph.add_edge(source_id, actual_target_id, key=edge_id, edge=edge)

    # Create chunks for Python symbols
    for defn in all_defs.values():
        lines = sources[defn.path].splitlines()
        chunk_text = "\n".join(lines[defn.start_line - 1 : defn.end_line])

        chunk_id = _make_chunk_id(snapshot_id, defn.path, defn.start_line, defn.end_line)
        chunk = Chunk(
            chunk_id=chunk_id,
            snapshot_id=snapshot_id,
            path=defn.path,
            start_line=defn.start_line,
            end_line=defn.end_line,
            symbol_id=_make_symbol_id(defn.qualified_name, defn.kind, defn.path),
            content_hash=hashlib.sha256(chunk_text.encode()).hexdigest(),
            text=chunk_text,
        )
        chunks.append(chunk)

    return GraphBuildResult(
        graph=graph,
        nodes=nodes,
        edges=edges,
        chunks=chunks,
        diagnostics=diagnostics,
    )


# ──────────────────────────────────────────────────────────────────────
# Query functions
# ──────────────────────────────────────────────────────────────────────


def query_definition(graph: nx.MultiDiGraph, symbol_id: SymbolId) -> Node | None:
    """Get node by symbol ID."""
    if symbol_id in graph:
        return graph.nodes[symbol_id].get("node")
    return None


def _bounded_query(
    graph: nx.MultiDiGraph,
    symbol_id: SymbolId,
    depth: int,
    limit: int,
    *,
    reverse: bool,
) -> tuple[list[Node], list[Edge]]:
    if symbol_id not in graph or limit < 1 or depth < 1:
        return [], []
    kinds = {EdgeKind.CALLS} if reverse else {EdgeKind.CALLS, EdgeKind.IMPORTS}
    seen = {symbol_id}
    queue = deque([(symbol_id, 0)])
    nodes: list[Node] = []
    edges: list[Edge] = []
    while queue:
        current, distance = queue.popleft()
        if distance >= min(depth, 5):
            continue
        neighbors = graph.predecessors(current) if reverse else graph.successors(current)
        for neighbor in sorted(neighbors):
            start, stop = (neighbor, current) if reverse else (current, neighbor)
            relations = [
                item["edge"]
                for item in graph.get_edge_data(start, stop).values()
                if item["edge"].resolution == Resolution.RESOLVED and item["edge"].kind in kinds
            ]
            if not relations or neighbor in seen:
                continue
            seen.add(neighbor)
            nodes.append(graph.nodes[neighbor]["node"])
            edges.append(min(relations, key=lambda edge: edge.edge_id))
            if len(nodes) >= min(limit, 200):
                return nodes, edges
            queue.append((neighbor, distance + 1))
    return nodes, edges


def query_callers(
    graph: nx.MultiDiGraph,
    symbol_id: SymbolId,
    depth: int = 3,
    limit: int = 200,
) -> tuple[list[Node], list[Edge]]:
    return _bounded_query(graph, symbol_id, depth, limit, reverse=True)


def query_dependencies(
    graph: nx.MultiDiGraph,
    symbol_id: SymbolId,
    depth: int = 3,
    limit: int = 200,
) -> tuple[list[Node], list[Edge]]:
    return _bounded_query(graph, symbol_id, depth, limit, reverse=False)
