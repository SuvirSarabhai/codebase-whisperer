"""Isolated, temporary browser workspaces for the public GitHub workflow."""

import os
import re
import shutil
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from time import time
from uuid import uuid4

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from whisperer import repo
from whisperer.contracts import ErrorCode, WhispererError

COOKIE = "__Host-whisperer_workspace"
SESSION_AGE = 6 * 60 * 60
MAX_WORKSPACES = 12
MAX_REPOS = 2
MAX_SNAPSHOTS = 6
MAX_OPERATIONS = 18
_sessions = Lock()
_busy = Lock()
_active: dict[Path, int] = {}
_token = re.compile(r"[0-9a-f]{32}")
_id = r"[0-9a-f]{16}"
_read = re.compile(
    rf"/(?:workspace|indexing|repos/repo_{_id}|reports/report_{_id}|"
    rf"snapshots/snap_{_id}(?:/(?:explorer|evidence|source))?)"
)
_write = re.compile(
    rf"/(?:repos|repos/repo_{_id}/(?:snapshots|fetch-compare)|search|"
    rf"snapshots/snap_{_id}/label|reports/report_{_id}/label)"
)


def enabled() -> bool:
    return os.getenv("WHISPERER_PUBLIC_MODE") == "1"


def _root() -> Path:
    return Path(os.getenv("WHISPERER_GUEST_ROOT", ".whisperer/guest")).resolve()


def _enter(session: str, create: bool) -> tuple[Path | None, bool]:
    root = _root()
    with _sessions:
        candidate = root / session if _token.fullmatch(session) else None
        if candidate and (candidate / ".created").is_file():
            if time() - (candidate / ".created").stat().st_mtime < SESSION_AGE:
                _active[candidate] = _active.get(candidate, 0) + 1
                return candidate, False
        if not create:
            return None, False
        root.mkdir(parents=True, exist_ok=True)
        count = 0
        for path in root.iterdir():
            marker = path / ".created"
            if (
                not _token.fullmatch(path.name) or path.is_symlink()
                or path.resolve().parent != root or not marker.is_file()
            ):
                continue
            if path not in _active and time() - marker.stat().st_mtime >= SESSION_AGE:
                shutil.rmtree(path)
            else:
                count += 1
        if count >= MAX_WORKSPACES:
            return None, False
        workspace = root / uuid4().hex
        workspace.mkdir()
        (workspace / ".created").touch()
        _active[workspace] = 1
        return workspace, True


async def dispatch(
    request: Request, call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    public_proxy = request.headers.get("x-whisperer-public") == "1"
    if enabled() != public_proxy:
        return JSONResponse({"message": "Public workspace configuration mismatch."}, 503)
    if not public_proxy:
        return await call_next(request)
    path, method = request.url.path, request.method
    allowed = (method == "GET" and _read.fullmatch(path)) or (
        method == "POST" and _write.fullmatch(path)
    )
    if not allowed:
        return JSONResponse({"message": "This action is unavailable in public workspaces."}, 403)
    session = request.cookies.get(COOKIE, "")
    workspace, created = await run_in_threadpool(_enter, session, path == "/workspace")
    if workspace is None:
        if path == "/indexing":
            return JSONResponse({"busy": False, "repo_id": None})
        message = "Guest workspaces are full. Try again later." if path == "/workspace" else (
            "Your guest workspace expired. Reload the page to start a new session."
        )
        return JSONResponse({"message": message}, 429 if path == "/workspace" else 401)
    context = repo.guest_root.set(workspace)
    try:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        if created:
            response.set_cookie(
                COOKIE, workspace.name, httponly=True, secure=True, samesite="lax",
                max_age=SESSION_AGE,
            )
        return response
    finally:
        repo.guest_root.reset(context)
        with _sessions:
            _active[workspace] -= 1
            if not _active[workspace]:
                del _active[workspace]


@contextmanager
def expensive_operation(kind: str):
    workspace = repo.guest_root.get()
    if workspace is None:
        yield
        return
    if not _busy.acquire(blocking=False):
        raise WhispererError(ErrorCode.CONFLICT, "Another guest is indexing. Try again shortly.")
    try:
        if kind == "registration":
            records = (workspace / "registered").glob("repo_*.json")
            if sum(1 for _ in records) >= MAX_REPOS:
                raise WhispererError(ErrorCode.CONFLICT, "This workspace already has two repos.")
        else:
            records = (workspace / "index").glob("snap_*/record.json")
            if sum(1 for _ in records) >= MAX_SNAPSHOTS:
                raise WhispererError(ErrorCode.CONFLICT, "Guest snapshot limit reached.")
        counter = workspace / ".operations"
        used = int(counter.read_text()) if counter.is_file() else 0
        if used >= MAX_OPERATIONS:
            raise WhispererError(ErrorCode.CONFLICT, "This session has reached its indexing limit.")
        if shutil.disk_usage(workspace).free < 512 * 1024 * 1024:
            raise WhispererError(ErrorCode.UNAVAILABLE, "Guest storage is temporarily full.")
        counter.write_text(str(used + 1))
        yield
    finally:
        _busy.release()
