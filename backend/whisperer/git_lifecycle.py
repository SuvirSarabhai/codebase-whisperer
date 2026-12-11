"""Opt-in polling of public Git refs with a bounded, persistent activity feed."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from whisperer import repo
from whisperer.contracts import ErrorCode, Repository, SourceKind, WhispererError
from whisperer.service import _write_record

CHECK_INTERVAL = 60
MAX_EVENTS = 100
_state_lock = Lock()
_check_lock = Lock()


class GitEvent(BaseModel):
    action: Literal["created", "updated", "deleted"]
    ref: str
    before: str | None
    after: str | None
    detected_at: datetime


class GitWatch(BaseModel):
    enabled: bool = False
    refs: dict[str, str] = Field(default_factory=dict)
    last_checked_at: datetime | None = None
    last_attempt_at: datetime | None = None
    error: str | None = None
    unread: int = 0
    events: list[GitEvent] = Field(default_factory=list)


class GitWatchAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["watch", "pause", "check", "read"]


def _path(repo_id: str) -> Path:
    return repo.MANAGED_ROOT / "git-lifecycle" / f"{repo_id}.json"


def _read(path: Path) -> GitWatch:
    try:
        return GitWatch.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return GitWatch()


def _github(repo_id: str) -> Repository:
    registered, _ = repo.get_registered_repo(repo_id)
    if registered.source_kind != SourceKind.GITHUB:
        raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Git Lifecycle monitors GitHub URLs.")
    return registered


def get_watch(repo_id: str) -> GitWatch:
    _github(repo_id)
    return _read(_path(repo_id))


def update_watch(repo_id: str, action: GitWatchAction) -> GitWatch:
    registered = _github(repo_id)
    path = _path(repo_id)
    if action.action == "check":
        return _check(registered, path)
    with _state_lock:
        watch = _read(path)
        if action.action == "read":
            watch.unread = 0
        else:
            watch.enabled = action.action == "watch"
            if watch.enabled:
                watch.last_attempt_at = None
        _write_record(path, watch)
        return watch


def _check(registered: Repository, path: Path) -> GitWatch:
    if not _check_lock.acquire(blocking=False):
        raise WhispererError(ErrorCode.CONFLICT, "A Git Lifecycle check is already running.")
    try:
        try:
            refs = repo.list_public_refs(registered)
            error = None
        except WhispererError as exc:
            refs, error = {}, exc.message
        now = datetime.now(UTC)
        with _state_lock:
            watch = _read(path)
            watch.last_attempt_at = now
            watch.error = error
            if error is None:
                events = []
                if watch.last_checked_at is not None:
                    for ref in sorted(watch.refs.keys() | refs.keys()):
                        before, after = watch.refs.get(ref), refs.get(ref)
                        if before != after:
                            action = "created" if before is None else (
                                "deleted" if after is None else "updated"
                            )
                            events.append(GitEvent(
                                action=action,
                                ref=ref, before=before, after=after, detected_at=now,
                            ))
                watch.events = (events + watch.events)[:MAX_EVENTS]
                watch.unread = min(MAX_EVENTS, watch.unread + len(events))
                watch.refs = refs
                watch.last_checked_at = now
            _write_record(path, watch)
            return watch
    finally:
        _check_lock.release()


def poll_watches() -> None:
    due_before = datetime.now(UTC) - timedelta(seconds=CHECK_INTERVAL)
    for path in sorted((repo.MANAGED_ROOT / "git-lifecycle").glob("repo_*.json")):
        watch = _read(path)
        if not watch.enabled or (
            watch.last_attempt_at and watch.last_attempt_at > due_before
        ):
            continue
        try:
            _check(_github(path.stem), path)
        except WhispererError:
            continue


def unread_count() -> int:
    directory = repo.MANAGED_ROOT / "git-lifecycle"
    return sum(
        _read(path).unread for path in directory.glob("repo_*.json")
        if (repo.MANAGED_ROOT / "registered" / path.name).is_file()
    )
