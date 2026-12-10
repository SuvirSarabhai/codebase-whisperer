"""Persistent snapshots and reports shared by local adapters."""

import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

import networkx as nx
from pydantic import BaseModel

from whisperer import repo
from whisperer.contracts import (
    AnalyzeChangesRequest,
    AskRequest,
    AskResponse,
    BuildSnapshotRequest,
    ChangeReport,
    Chunk,
    Edge,
    ErrorCode,
    ManifestEntry,
    Node,
    Resolution,
    RetrievalMode,
    SearchCodeRequest,
    SearchCodeResponse,
    Snapshot,
    SnapshotMode,
    WhispererError,
)
from whisperer.graph import build_graph
from whisperer.qa import ask
from whisperer.retrieval import (
    create_chunks,
    index_chunks_fts,
    index_chunks_vector,
    init_fts,
    init_vector_index,
    retrieve,
)
from whisperer.safety import analyze_changes


class IndexedSnapshot(BaseModel):
    snapshot: Snapshot
    vector_diagnostic: str | None = None
    manifest: list[ManifestEntry]
    nodes: list[Node]
    edges: list[Edge]
    chunks: list[Chunk]
    vector_ready: bool

    def graph(self) -> nx.MultiDiGraph:
        graph = nx.MultiDiGraph()
        for node in self.nodes:
            graph.add_node(node.symbol_id, node=node)
        for edge in self.edges:
            if edge.resolution == Resolution.RESOLVED and edge.target_id is not None:
                graph.add_edge(edge.source_id, edge.target_id, key=edge.edge_id, edge=edge)
        return graph


def _record_path(kind: str, identifier: str) -> Path:
    if not re.fullmatch(rf"{kind}_[a-f0-9]{{16}}", identifier):
        raise WhispererError(ErrorCode.INVALID_ARGUMENT, f"Invalid {kind} ID")
    return repo.MANAGED_ROOT / "index" / identifier / "record.json"


def _write_record(path: Path, record: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(record.model_dump_json().encode("utf-8"))
        except OSError:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_record(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise WhispererError(ErrorCode.NOT_FOUND, f"Unknown ID: {path.parent.name}") from exc


def load_snapshot(snapshot_id: str) -> IndexedSnapshot:
    return IndexedSnapshot.model_validate_json(_read_record(_record_path("snap", snapshot_id)))


def load_report(report_id: str) -> ChangeReport:
    return ChangeReport.model_validate_json(_read_record(_record_path("report", report_id)))


def index_snapshot(request: BuildSnapshotRequest) -> IndexedSnapshot:
    registered, root = repo.get_registered_repo(request.repo_id)
    # Public repositories are captured directly from their managed Git object store.
    mode = request.mode if registered.source_kind.value == "local" else SnapshotMode.BASE
    snapshot, manifest, diagnostics = repo.capture_snapshot(
        root,
        request.base_sha or registered.default_ref,
        mode,
        repo_id=request.repo_id,
    )
    graph = build_graph(snapshot.snapshot_id, manifest, root)
    chunks = create_chunks(snapshot.snapshot_id, graph.nodes, root, manifest)
    path = _record_path("snap", snapshot.snapshot_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(init_fts(path.parent / "fts.db")) as connection:
        index_chunks_fts(connection, chunks.chunks)

    vector_ready = False
    vector_diagnostic = None
    if request.build_vectors:
        try:
            with closing(
                init_vector_index(path.parent / "vectors", snapshot.snapshot_id)
            ) as vector:
                index_chunks_vector(vector, chunks.chunks)
            vector_ready = True
        except (OSError, RuntimeError, ValueError) as exc:
            vector_diagnostic = f"Vector index unavailable ({type(exc).__name__})"
    snapshot = snapshot.model_copy(
        update={
            "diagnostics": [*diagnostics, *graph.diagnostics, *chunks.diagnostics],
        }
    )
    indexed = IndexedSnapshot(
        snapshot=snapshot,
        manifest=manifest,
        nodes=graph.nodes,
        edges=graph.edges,
        chunks=chunks.chunks,
        vector_ready=vector_ready,
        vector_diagnostic=vector_diagnostic,
    )
    _write_record(path, indexed)
    return indexed


def search_snapshot(request: SearchCodeRequest) -> SearchCodeResponse:
    indexed = load_snapshot(request.snapshot_id)
    directory = _record_path("snap", request.snapshot_id).parent
    vector = None
    if indexed.vector_ready and request.mode != RetrievalMode.KEYWORD:
        try:
            vector = init_vector_index(directory / "vectors", request.snapshot_id, create=False)
        except (OSError, RuntimeError, ValueError):
            pass
    try:
        fts_uri = (directory / "fts.db").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(fts_uri, uri=True)) as connection:
            result = retrieve(
                indexed.snapshot,
                request.query,
                request.mode,
                request.k,
                indexed.chunks,
                indexed.nodes,
                indexed.edges,
                connection,
                vector,
            )
    finally:
        if vector is not None:
            vector.close()
    return SearchCodeResponse(
        chunk_ids=result.chunk_ids,
        scores=result.scores,
        provenance=result.provenance,
    )


def ask_snapshot(request: AskRequest) -> AskResponse:
    indexed = load_snapshot(request.snapshot_id)
    result = search_snapshot(
        SearchCodeRequest(
            snapshot_id=request.snapshot_id,
            query=request.question,
            mode=request.mode,
            k=8,
        )
    )
    chunks = {chunk.chunk_id: chunk for chunk in indexed.chunks}
    return ask(request, [chunks[key] for key in result.chunk_ids], result.provenance)


def analyze_snapshots(request: AnalyzeChangesRequest) -> ChangeReport:
    baseline = load_snapshot(request.base_snapshot_id)
    current = load_snapshot(request.current_snapshot_id)
    if (
        baseline.snapshot.mode != SnapshotMode.BASE
        or current.snapshot.mode != SnapshotMode.WORKTREE
    ):
        raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Expected base and worktree snapshots")
    if baseline.snapshot.base_sha != current.snapshot.base_sha:
        raise WhispererError(
            ErrorCode.INVALID_ARGUMENT, "Snapshots refer to different base commits"
        )
    report = analyze_changes(
        request.repo_id,
        baseline.snapshot,
        current.snapshot,
        baseline.nodes,
        current.nodes,
        baseline.edges,
        current.edges,
        baseline.graph(),
        current.graph(),
    )
    _write_record(_record_path("report", report.report_id), report)
    return report


def read_source(snapshot_id: str, path: str, start: int | None, end: int | None) -> dict:
    snapshot = load_snapshot(snapshot_id)
    entry = next((item for item in snapshot.manifest if item.relative_path == path), None)
    if entry is None:
        raise WhispererError(ErrorCode.NOT_FOUND, "Source is outside the captured manifest")
    lines = Path(entry.immutable_location).read_bytes().decode("utf-8").splitlines(keepends=True)
    first = 1 if start is None else start
    last = min(len(lines), first + 119) if end is None else end
    if first < 1 or last < first or last > len(lines) or last - first >= 120:
        raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Invalid source span")
    return {
        "path": path,
        "start_line": first,
        "end_line": last,
        "text": "".join(lines[first - 1 : last]),
    }
