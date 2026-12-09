"""
FastAPI adapter for Codebase Whisperer.

Thin adapter over shared core services. No duplicate business logic.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel

from whisperer.contracts import (
    AnalyzeChangesRequest,
    AnalyzeChangesResponse,
    AskRequest,
    AskResponse,
    BuildSnapshotRequest,
    BuildSnapshotResponse,
    ErrorCode,
    QueryGraphRequest,
    QueryGraphResponse,
    RegisterRepoRequest,
    RegisterRepoResponse,
    SearchCodeRequest,
    SearchCodeResponse,
    SnapshotMode,
    WhispererError,
)
from whisperer.repo import capture_snapshot, register_repo
from whisperer.graph import build_graph, query_callers, query_definition, query_dependencies
from whisperer.safety import analyze_changes
from whisperer.retrieval import (
    retrieve,
    create_chunks,
    init_fts,
    init_vector_index,
    index_chunks_fts,
    index_chunks_vector,
)
from whisperer.qa import ask, AskRequest as QAAskRequest

app = FastAPI(title="Codebase Whisperer API", version="0.1.0-dev")


# In-memory stores (M0; would be persisted)
_repo_registry: dict[str, Path] = {}
_snapshots: dict[str, dict] = {}


def _get_repo_path(repo_id: str) -> Path:
    if repo_id not in _repo_registry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository not found: {repo_id}")
    return _repo_registry[repo_id]


def _get_snapshot(snapshot_id: str) -> dict:
    if snapshot_id not in _snapshots:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Snapshot not found: {snapshot_id}")
    return _snapshots[snapshot_id]


@app.post("/repos", response_model=RegisterRepoResponse, status_code=status.HTTP_201_CREATED)
def api_register_repo(request: RegisterRepoRequest) -> RegisterRepoResponse:
    response = register_repo(request)
    repo_path = Path(request.source).resolve() if not request.source.startswith("http") else Path(".")
    _repo_registry[response.repo_id] = repo_path
    return response


@app.get("/repos/{repo_id}")
def api_get_repo(repo_id: str) -> dict:
    path = _get_repo_path(repo_id)
    return {"repo_id": repo_id, "path": str(path)}


@app.post("/repos/{repo_id}/snapshots", response_model=BuildSnapshotResponse, status_code=status.HTTP_201_CREATED)
def api_build_snapshot(repo_id: str, request: BuildSnapshotRequest) -> BuildSnapshotResponse:
    if request.repo_id != repo_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="repo_id mismatch")

    repo_path = _get_repo_path(repo_id)
    snapshot, manifest, diagnostics = capture_snapshot(repo_path, request.base_sha, request.mode)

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

    # Store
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

    return BuildSnapshotResponse(
        snapshot_id=snapshot.snapshot_id,
        manifest=manifest,
        diagnostics=_snapshots[snapshot.snapshot_id]["diagnostics"],
    )


@app.get("/snapshots/{snapshot_id}")
def api_get_snapshot(snapshot_id: str) -> dict:
    data = _get_snapshot(snapshot_id)
    snap = data["snapshot"]
    return {
        "snapshot_id": snap.snapshot_id,
        "repo_id": snap.repo_id,
        "base_sha": snap.base_sha,
        "mode": snap.mode.value,
        "status": snap.status.value,
        "nodes": len(data["nodes"]),
        "edges": len(data["edges"]),
        "chunks": len(data["chunks"]),
        "diagnostics": data["diagnostics"],
    }


@app.post("/search", response_model=SearchCodeResponse)
def api_search_code(request: SearchCodeRequest) -> SearchCodeResponse:
    data = _get_snapshot(request.snapshot_id)
    result = retrieve(
        snapshot=data["snapshot"],
        query=request.query,
        mode=request.mode,
        k=request.k,
        chunks=data["chunks"],
        nodes=data["nodes"],
        edges=data["edges"],
        fts_conn=data["fts_conn"],
        vector_index=data["vector_index"],
    )
    return SearchCodeResponse(
        chunk_ids=result.chunk_ids,
        scores=result.scores,
        provenance=result.provenance,
    )


@app.post("/ask", response_model=AskResponse)
def api_ask(request: AskRequest) -> AskResponse:
    data = _get_snapshot(request.snapshot_id)

    # Retrieve evidence
    retrieval_result = retrieve(
        snapshot=data["snapshot"],
        query=request.question,
        mode=request.mode,
        k=8,
        chunks=data["chunks"],
        nodes=data["nodes"],
        edges=data["edges"],
        fts_conn=data["fts_conn"],
        vector_index=data["vector_index"],
    )

    evidence_chunks = [c for c in data["chunks"] if c.chunk_id in retrieval_result.chunk_ids]

    qa_request = QAAskRequest(
        snapshot_id=request.snapshot_id,
        question=request.question,
        mode=request.mode,
    )
    response = ask(qa_request, evidence_chunks, retrieval_result.provenance)
    return response


@app.post("/analyze", response_model=AnalyzeChangesResponse)
def api_analyze_changes(request: AnalyzeChangesRequest) -> AnalyzeChangesResponse:
    base_data = _get_snapshot(request.base_snapshot_id)
    current_data = _get_snapshot(request.current_snapshot_id)

    # Verify same repo
    if base_data["snapshot"].repo_id != current_data["snapshot"].repo_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Snapshots must belong to the same repository",
        )

    report = analyze_changes(
        repo_id=base_data["snapshot"].repo_id,
        base_snapshot=base_data["snapshot"],
        current_snapshot=current_data["snapshot"],
        base_nodes=base_data["nodes"],
        current_nodes=current_data["nodes"],
        base_edges=base_data["edges"],
        current_edges=current_data["edges"],
        base_graph=base_data["graph"],
        current_graph=current_data["graph"],
    )

    return AnalyzeChangesResponse(report_id=report.report_id)


@app.get("/reports/{report_id}")
def api_get_report(report_id: str) -> dict:
    # In real implementation, would fetch from storage
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Report storage not implemented")


@app.get("/snapshots/{snapshot_id}/source")
def api_get_source(snapshot_id: str, path: str, start: int | None = None, end: int | None = None) -> dict:
    data = _get_snapshot(snapshot_id)
    # Find chunk
    for chunk in data["chunks"]:
        if chunk.path == path and (start is None or chunk.start_line == start) and (end is None or chunk.end_line == end):
            return {
                "path": chunk.path,
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
                "text": chunk.text,
            }
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)