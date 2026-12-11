"""Local FastAPI adapter for the shared services."""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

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
    RetrievalMode,
    SearchCodeRequest,
    SearchCodeResponse,
    SnapshotId,
    WhispererError,
)
from whisperer.git_lifecycle import (
    GitWatchAction,
    get_watch,
    poll_watches,
    unread_count,
    update_watch,
)
from whisperer.public_workspace import dispatch, enabled, expensive_operation
from whisperer.qa import GenerationSettings
from whisperer.repo import get_registered_repo, guest_root, register_repo
from whisperer.service import (
    MAX_EVIDENCE_IDS,
    DisplayLabel,
    analyze_snapshots,
    ask_snapshot,
    fetch_latest_and_compare,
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


async def _watch_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(poll_watches)
        except (OSError, ValueError):
            logging.getLogger(__name__).exception("Git Lifecycle check failed")
        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if enabled():
        yield
        return
    task = asyncio.create_task(_watch_loop())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Codebase Whisperer API", version="0.0.1", lifespan=lifespan)
app.middleware("http")(dispatch)
MAX_EVIDENCE_QUERY_LENGTH = MAX_EVIDENCE_IDS * (len("chunk_") + 16 + 1) - 1


@app.get("/workspace")
def api_workspace() -> dict:
    catalog = workspace_catalog()
    if guest_root.get():
        catalog.update(public=True, root="", python="")
    return catalog


@app.get("/indexing")
def api_indexing() -> dict:
    return indexing_status()


@app.get("/git-lifecycle")
def api_git_activity() -> dict:
    return {"unread": unread_count()}


@app.get("/repos/{repo_id}/git-lifecycle")
def api_git_watch(repo_id: str) -> dict:
    return get_watch(repo_id).model_dump(exclude={"refs"})


@app.post("/repos/{repo_id}/git-lifecycle")
def api_update_git_watch(repo_id: str, action: GitWatchAction) -> dict:
    return update_watch(repo_id, action).model_dump(exclude={"refs"})


class FetchCompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    baseline_snapshot_id: SnapshotId
    build_vectors: bool = False


@app.post("/repos/{repo_id}/fetch-compare")
def api_fetch_compare(repo_id: str, request: FetchCompareRequest) -> dict:
    with expensive_operation("compare"):
        return fetch_latest_and_compare(
            repo_id, request.baseline_snapshot_id, request.build_vectors and not guest_root.get(),
        )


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
    with expensive_operation("registration"):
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
    if guest_root.get():
        request = request.model_copy(update={"build_vectors": False})
    with expensive_operation("index"):
        indexed = index_snapshot(request)
    return BuildSnapshotResponse(
        snapshot_id=indexed.snapshot.snapshot_id,
        manifest=[] if guest_root.get() else indexed.manifest,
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
    if guest_root.get():
        request = request.model_copy(update={
            "mode": RetrievalMode.KEYWORD, "k": min(request.k, 20),
        })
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
