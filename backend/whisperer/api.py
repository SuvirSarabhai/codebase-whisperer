"""Local FastAPI adapter for the shared services."""

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse

from whisperer.contracts import (
    AnalyzeChangesRequest,
    AnalyzeChangesResponse,
    AskRequest,
    AskResponse,
    BuildSnapshotRequest,
    BuildSnapshotResponse,
    ErrorCode,
    RegisterRepoRequest,
    RegisterRepoResponse,
    SearchCodeRequest,
    SearchCodeResponse,
    WhispererError,
)
from whisperer.qa import GenerationSettings
from whisperer.repo import get_registered_repo, register_repo
from whisperer.service import (
    MAX_EVIDENCE_IDS,
    DisplayLabel,
    analyze_snapshots,
    ask_snapshot,
    index_snapshot,
    indexing_status,
    load_report,
    load_snapshot,
    read_source,
    remove_repository,
    save_label,
    save_settings,
    search_snapshot,
    settings_summary,
    snapshot_evidence,
    snapshot_explorer,
    snapshot_summary,
    workspace_catalog,
)

app = FastAPI(title="Codebase Whisperer API", version="0.0.1")
MAX_EVIDENCE_QUERY_LENGTH = MAX_EVIDENCE_IDS * (len("chunk_") + 16 + 1) - 1


@app.get("/workspace")
def api_workspace() -> dict:
    return workspace_catalog()


@app.get("/indexing")
def api_indexing() -> dict:
    return indexing_status()


@app.get("/settings")
def api_get_settings() -> dict:
    return settings_summary()


@app.post("/settings")
def api_save_settings(settings: GenerationSettings) -> dict:
    return save_settings(settings)


@app.post("/snapshots/{snapshot_id}/label")
def api_label_snapshot(snapshot_id: str, label: DisplayLabel) -> dict:
    return save_label("snap", snapshot_id, label)


@app.post("/reports/{report_id}/label")
def api_label_report(report_id: str, label: DisplayLabel) -> dict:
    return save_label("report", report_id, label)


@app.exception_handler(WhispererError)
async def handle_whisperer_error(request: Request, exc: WhispererError) -> JSONResponse:
    code = {
        ErrorCode.INVALID_ARGUMENT: 400,
        ErrorCode.NOT_FOUND: 404,
        ErrorCode.CONFLICT: 409,
        ErrorCode.UNPROCESSABLE: 422,
        ErrorCode.UNAVAILABLE: 503,
    }.get(exc.code, 500)
    return JSONResponse(
        status_code=code,
        content={
            "code": exc.code.value,
            "message": exc.message if code < 500 else "Service unavailable",
        },
    )


@app.post("/repos", response_model=RegisterRepoResponse, status_code=201)
def api_register_repo(request: RegisterRepoRequest) -> RegisterRepoResponse:
    return register_repo(request)


@app.get("/repos/{repo_id}")
def api_get_repo(repo_id: str) -> dict:
    repository, _ = get_registered_repo(repo_id)
    return {"repo_id": repository.repo_id, "path": repository.canonical_path_or_url}


@app.delete("/repos/{repo_id}")
def api_remove_repo(repo_id: str) -> dict:
    remove_repository(repo_id)
    return {"repo_id": repo_id, "status": "removed"}


@app.post("/repos/{repo_id}/snapshots", response_model=BuildSnapshotResponse, status_code=201)
def api_build_snapshot(repo_id: str, request: BuildSnapshotRequest) -> BuildSnapshotResponse:
    if request.repo_id != repo_id:
        raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Repository ID mismatch")
    indexed = index_snapshot(request)
    return BuildSnapshotResponse(
        snapshot_id=indexed.snapshot.snapshot_id,
        manifest=indexed.manifest,
        diagnostics=[
            *indexed.snapshot.diagnostics,
            *([indexed.vector_diagnostic] if indexed.vector_diagnostic else []),
        ],
    )


@app.get("/snapshots/{snapshot_id}")
def api_get_snapshot(snapshot_id: str) -> dict:
    return snapshot_summary(load_snapshot(snapshot_id))


@app.get("/snapshots/{snapshot_id}/explorer")
def api_snapshot_explorer(
    snapshot_id: str, path: str | None = Query(None, max_length=1024)
) -> dict:
    return snapshot_explorer(snapshot_id, path)


@app.get("/snapshots/{snapshot_id}/evidence")
def api_snapshot_evidence(
    snapshot_id: str, ids: str = Query("", max_length=MAX_EVIDENCE_QUERY_LENGTH)
) -> dict:
    return snapshot_evidence(snapshot_id, ids.split(",") if ids else [])


@app.post("/search", response_model=SearchCodeResponse)
def api_search_code(request: SearchCodeRequest) -> SearchCodeResponse:
    return search_snapshot(request)


@app.post("/ask", response_model=AskResponse)
def api_ask(request: AskRequest) -> AskResponse:
    return ask_snapshot(request)


@app.post("/analyze", response_model=AnalyzeChangesResponse)
def api_analyze_changes(request: AnalyzeChangesRequest) -> AnalyzeChangesResponse:
    return AnalyzeChangesResponse(report_id=analyze_snapshots(request).report_id)


@app.get("/reports/{report_id}")
def api_get_report(report_id: str) -> dict:
    return load_report(report_id).model_dump(mode="json")


@app.get("/snapshots/{snapshot_id}/source")
def api_get_source(
    snapshot_id: str, path: str, start: int | None = None, end: int | None = None
) -> dict:
    return read_source(snapshot_id, path, start, end)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
