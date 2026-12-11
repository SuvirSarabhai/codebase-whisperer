"""Persistent snapshots and reports shared by local adapters."""

import json
import os
import re
import sqlite3
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Lock

import networkx as nx
from pydantic import BaseModel, ConfigDict, Field

from whisperer import qa, repo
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
    Repository,
    Resolution,
    RetrievalMode,
    SearchCodeRequest,
    SearchCodeResponse,
    Snapshot,
    SnapshotMode,
    WhispererError,
)
from whisperer.graph import build_graph
from whisperer.retrieval import (
    VectorIndex,
    create_chunks,
    index_chunks_fts,
    index_chunks_vector,
    init_fts,
    init_vector_index,
    retrieve,
)
from whisperer.safety import analyze_changes

MAX_EVIDENCE_IDS = 20
_vector_lock = Lock()
_indexing_repo: str | None = None
INDEX_BUSY = "A repository is being indexed. Wait for it to finish, then try again."


@contextmanager
def _workspace_write_lock():
    repo.managed_root().mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(repo.managed_root() / "index-lock.db", timeout=0.05)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                raise
            raise WhispererError(ErrorCode.CONFLICT, INDEX_BUSY) from exc
        yield


def indexing_status() -> dict:
    guest = repo.guest_root.get()
    active = None if guest else _indexing_repo
    if active:
        return {"busy": True, "repo_id": active}
    try:
        with _workspace_write_lock():
            return {"busy": False, "repo_id": None}
    except WhispererError as exc:
        if exc.code != ErrorCode.CONFLICT:
            raise
        return {"busy": True, "repo_id": None if guest else _indexing_repo}


def remove_repository(repo_id: str) -> None:
    with _workspace_write_lock():
        repo.unregister_repo(repo_id)


class IndexedSnapshot(BaseModel):
    snapshot: Snapshot
    vector_diagnostic: str | None = None
    ref: str | None = None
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
    return repo.managed_root() / "index" / identifier / "record.json"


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


class DisplayLabel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(max_length=80, pattern=r"^[^\x00-\x1f\x7f]*$")


def read_settings() -> qa.GenerationSettings | None:
    path = repo.managed_root() / "generation-settings.json"
    try:
        return qa.GenerationSettings.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None


def settings_summary() -> dict:
    providers = qa.provider_catalog()
    stored = read_settings()
    provider = stored.provider if stored else qa.PROVIDER
    return {
        "provider": provider if provider in providers else "none",
        "model_id": stored.model_id if stored else "",
        "max_output_tokens": stored.max_output_tokens if stored else None,
        "providers": {
            name: {
                "key_env": key, "default_model": model, "default_limit": limit,
                "configured": not key or bool(os.getenv(key)),
            }
            for name, (key, model, limit) in providers.items()
        },
    }


def save_settings(value: qa.GenerationSettings) -> dict:
    _write_record(repo.managed_root() / "generation-settings.json", value)
    return settings_summary()


def _display_label(record: Path) -> str:
    try:
        return DisplayLabel.model_validate_json(record.with_name("label.json").read_bytes()).label
    except (FileNotFoundError, ValueError):
        return ""


def save_label(kind: str, identifier: str, value: DisplayLabel) -> dict:
    record = _record_path(kind, identifier)
    if not record.is_file():
        raise WhispererError(ErrorCode.NOT_FOUND, "Snapshot or report not found")
    _write_record(record.with_name("label.json"), value)
    return value.model_dump()


def snapshot_summary(indexed: IndexedSnapshot) -> dict:
    return {
        **indexed.snapshot.model_dump(mode="json"),
        "files": len(indexed.manifest),
        "nodes": len(indexed.nodes),
        "edges": len(indexed.edges),
        "chunks": len(indexed.chunks),
        "retrieval_ready": indexed.vector_ready,
        "retrieval_diagnostic": indexed.vector_diagnostic,
        "ref": indexed.ref,
        "label": _display_label(_record_path("snap", indexed.snapshot.snapshot_id)),
    }


def workspace_catalog() -> dict:
    """List registered repositories and published records without returning source text."""
    repositories = []
    snapshots = []
    reports = []
    unreadable = 0
    for path in sorted((repo.managed_root() / "registered").glob("repo_*.json")):
        try:
            registered = Repository.model_validate_json(path.read_bytes())
            location = path.with_suffix(".path").read_text(encoding="utf-8")
            repositories.append(
                {
                    **registered.model_dump(mode="json"),
                    "available": Path(location).is_dir(),
                }
            )
        except (OSError, ValueError):
            unreadable += 1
    for path in (repo.managed_root() / "index").glob("*/record.json"):
        try:
            record = json.loads(path.read_bytes())
            if path.parent.name.startswith("snap_"):
                snapshot = Snapshot.model_validate(record["snapshot"])
                snapshots.append(
                    {
                        **snapshot.model_dump(mode="json"),
                        "files": len(record["manifest"]),
                        "nodes": len(record["nodes"]),
                        "edges": len(record["edges"]),
                        "chunks": len(record["chunks"]),
                        "retrieval_ready": record["vector_ready"],
                        "retrieval_diagnostic": record.get("vector_diagnostic"),
                        "ref": record.get("ref"),
                        "label": _display_label(path),
                    }
                )
            elif path.parent.name.startswith("report_"):
                summary = {
                    key: record[key]
                    for key in (
                        "report_id", "repo_id", "base_snapshot_id",
                        "current_snapshot_id", "created_at",
                    )
                }
                reports.append({**summary, "label": _display_label(path)})
        except (OSError, ValueError, KeyError, TypeError):
            unreadable += 1
    return {
        "repositories": repositories,
        "snapshots": sorted(snapshots, key=lambda item: item["created_at"], reverse=True),
        "reports": sorted(reports, key=lambda item: item["created_at"], reverse=True),
        "unreadable": unreadable,
        "root": str(Path.cwd()),
        "python": sys.executable,
    }


def snapshot_explorer(snapshot_id: str, path: str | None = None) -> dict:
    indexed = load_snapshot(snapshot_id)
    if path is None:
        return {"files": sorted(entry.relative_path for entry in indexed.manifest)}
    if not any(entry.relative_path == path for entry in indexed.manifest):
        raise WhispererError(ErrorCode.NOT_FOUND, "Source is outside the captured manifest")
    return {
        "symbols": [
            node.model_dump(
                include={"symbol_id", "qualified_name", "kind", "start_line", "end_line"}
            )
            for node in indexed.nodes
            if node.path == path and node.kind.value not in {"file", "module"}
        ]
    }


def snapshot_evidence(snapshot_id: str, chunk_ids: list[str]) -> dict:
    if len(chunk_ids) > MAX_EVIDENCE_IDS or any(
        not re.fullmatch(r"chunk_[a-f0-9]{16}", identifier) for identifier in chunk_ids
    ):
        raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Provide up to 20 valid chunk IDs")
    indexed = load_snapshot(snapshot_id)
    chunks = {chunk.chunk_id: chunk for chunk in indexed.chunks}
    names = {node.symbol_id: node.qualified_name for node in indexed.nodes}
    return {
        "items": [
            {
                **chunks[key].model_dump(
                    include={"chunk_id", "path", "start_line", "end_line", "symbol_id"}
                ),
                "qualified_name": names.get(chunks[key].symbol_id),
            }
            for key in chunk_ids
            if key in chunks
        ]
    }


def index_snapshot(request: BuildSnapshotRequest) -> IndexedSnapshot:
    global _indexing_repo
    with _workspace_write_lock():
        guest = repo.guest_root.get()
        if not guest:
            _indexing_repo = request.repo_id
        try:
            return _build_index(request)
        finally:
            if not guest:
                _indexing_repo = None


def _build_index(request: BuildSnapshotRequest) -> IndexedSnapshot:
    registered, root = repo.get_registered_repo(request.repo_id)
    # Public repositories are captured directly from their managed Git object store.
    mode = request.mode if registered.source_kind.value == "local" else SnapshotMode.BASE
    ref = request.base_sha or registered.default_ref
    return _capture_index(request, root, ref, mode)


def _capture_index(
    request: BuildSnapshotRequest, root: Path, ref: str, mode: SnapshotMode,
) -> IndexedSnapshot:
    ref_label = repo.describe_ref(root, ref)
    snapshot, manifest, diagnostics = repo.capture_snapshot(
        root,
        ref,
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
            with _vector_lock, closing(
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
        ref=ref_label,
    )
    _write_record(path, indexed)
    return indexed


def fetch_latest_and_compare(repo_id: str, baseline_id: str, build_vectors: bool = False) -> dict:
    global _indexing_repo
    with _workspace_write_lock():
        registered, _ = repo.get_registered_repo(repo_id)
        if registered.source_kind.value != "github":
            raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Select a GitHub repository.")
        baseline = load_snapshot(baseline_id)
        snapshot = baseline.snapshot
        if snapshot.repo_id != repo_id or snapshot.mode != SnapshotMode.BASE:
            raise WhispererError(
                ErrorCode.INVALID_ARGUMENT, "Select a committed snapshot from this repository."
            )
        guest = repo.guest_root.get()
        if not guest:
            _indexing_repo = repo_id
        try:
            # Fetch the registered ref into an isolated, quota-limited Git object store.
            with TemporaryDirectory(dir=repo.managed_root(), prefix="refresh-") as directory:
                checkout = Path(directory) / "latest"
                try:
                    repo.clone_registered_github(registered, checkout)
                except WhispererError as exc:
                    raise WhispererError(
                        exc.code, "Could not fetch the registered GitHub ref. " + exc.message,
                    ) from exc
                revision = repo.resolve_commit(checkout, "HEAD")
                if revision == snapshot.base_sha:
                    return {
                        "status": "unchanged",
                        "current_snapshot_id": baseline_id,
                        "report_id": None,
                    }
                latest = _capture_index(
                    BuildSnapshotRequest(repo_id=repo_id, build_vectors=build_vectors),
                    checkout, registered.default_ref, SnapshotMode.BASE,
                )
            report = _save_analysis(repo_id, baseline, latest)
            return {
                "status": "compared",
                "current_snapshot_id": latest.snapshot.snapshot_id,
                "report_id": report.report_id,
            }
        finally:
            if not guest:
                _indexing_repo = None


def search_snapshot(request: SearchCodeRequest) -> SearchCodeResponse:
    indexed = load_snapshot(request.snapshot_id)
    directory = _record_path("snap", request.snapshot_id).parent
    fts_uri = (directory / "fts.db").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(fts_uri, uri=True)) as connection:
        if indexed.vector_ready and request.mode != RetrievalMode.KEYWORD:
            # Chroma clients for a directory share process-local state. Keep
            # cold model loading and the entire client lifetime serialized.
            with _vector_lock:
                try:
                    with closing(
                        init_vector_index(directory / "vectors", request.snapshot_id, create=False)
                    ) as vector:
                        return _retrieve_snapshot(indexed, request, connection, vector)
                except (OSError, RuntimeError, ValueError):
                    pass
        return _retrieve_snapshot(indexed, request, connection)


def _retrieve_snapshot(
    indexed: IndexedSnapshot, request: SearchCodeRequest, connection: sqlite3.Connection,
    vector: VectorIndex | None = None,
) -> SearchCodeResponse:
    result = retrieve(
        indexed.snapshot, request.query, request.mode, request.k,
        indexed.chunks, indexed.nodes, indexed.edges, connection, vector,
    )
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
    return qa.ask(
        request, [chunks[key] for key in result.chunk_ids], result.provenance, read_settings()
    )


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
    return _save_analysis(request.repo_id, baseline, current)


def _save_analysis(
    repo_id: str, baseline: IndexedSnapshot, current: IndexedSnapshot,
) -> ChangeReport:
    report = analyze_changes(
        repo_id,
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
