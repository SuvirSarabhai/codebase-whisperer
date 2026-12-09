"""Repository capture orchestration."""

from __future__ import annotations

import hashlib
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from whisperer.contracts import (
    Snapshot,
    SnapshotId,
    SnapshotMode,
    SnapshotStatus,
    RepoId,
)
from .registry import register_repository, get_repository, RepositoryRecord
from .manifest import capture_repository as do_capture, CaptureResult, write_manifest


@dataclass(frozen=True)
class SnapshotRecord:
    """Stored snapshot record."""
    snapshot: Snapshot
    manifest: list


def _get_git_sha(repo_root: Path, ref: str = "HEAD") -> str:
    """Get the full 40-char SHA for a Git reference."""
    result = subprocess.run(
        ["git", "rev-parse", ref],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Failed to get Git SHA for {ref}: {result.stderr}")
    sha = result.stdout.strip()
    if len(sha) != 40:
        raise ValueError(f"Expected 40-char SHA, got: {sha}")
    return sha


def _get_git_status(repo_root: Path) -> tuple[list[str], list[str]]:
    """Get tracked and untracked files from Git."""
    # Tracked files
    result = subprocess.run(
        ["git", "ls-files"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    tracked = result.stdout.strip().split("\n") if result.stdout.strip() else []

    # Untracked files (non-ignored)
    result = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    untracked = result.stdout.strip().split("\n") if result.stdout.strip() else []

    return tracked, untracked


def _clone_github_repo(url: str, target_dir: Path, timeout: int = 120) -> str:
    """Clone a GitHub repository and return the default branch SHA."""
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["git", "clone", "--depth", "1", url, str(target_dir)],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Failed to clone {url}: {result.stderr}")
    # Get the SHA of the cloned commit
    return _get_git_sha(target_dir)


def build_snapshot(
    repo_id: RepoId,
    base_sha: str,
    mode: SnapshotMode = SnapshotMode.BASE,
) -> Snapshot:
    """Build a snapshot for a registered repository."""
    record = get_repository(repo_id)
    if record is None:
        raise ValueError(f"Repository not found: {repo_id}")

    # Determine repository root
    if record.source_kind.value == "local":
        repo_root = Path(record.canonical_path_or_url)
    else:
        # For GitHub, we need to have cloned it - use storage root
        repo_root = Path(record.storage_root) / "repo"

    # Verify the SHA matches
    actual_sha = _get_git_sha(repo_root)
    if actual_sha != base_sha:
        raise ValueError(
            f"Repository SHA mismatch: expected {base_sha}, got {actual_sha}"
        )

    # Get storage root
    storage_root = Path(record.storage_root)
    snapshot_dir = storage_root / "snapshots" / base_sha
    snapshot_dir.mkdir(parents=True, exist_ok=True)

    # Capture repository
    capture_result = do_capture(repo_root, storage_root)

    # Write manifest
    manifest_path = snapshot_dir / "manifest.json"
    write_manifest(capture_result.manifest, manifest_path)

    # Compute manifest hash
    from .manifest import compute_manifest_hash
    manifest_hash = compute_manifest_hash(capture_result.manifest)

    # Create snapshot ID from manifest hash (64-char SHA-256)
    snapshot_id = SnapshotId(manifest_hash)

    # Create snapshot record
    snapshot = Snapshot(
        snapshot_id=snapshot_id,
        repo_id=repo_id,
        base_sha=base_sha,
        mode=mode,
        manifest_hash=manifest_hash,
        status=SnapshotStatus.READY,
        diagnostics={
            "capture": capture_result.diagnostics,
            "file_count": len(capture_result.manifest),
            "total_bytes": sum(e.size_bytes for e in capture_result.manifest),
        },
        created_at=datetime.utcnow(),
    )

    # Save snapshot metadata
    snapshot_path = snapshot_dir / "snapshot.json"
    snapshot_path.write_text(snapshot.model_dump_json(indent=2))

    return snapshot


def register_and_capture(
    source: str,
    base_ref: Optional[str] = None,
) -> tuple[RepositoryRecord, Snapshot]:
    """Register a repository and build its initial snapshot."""
    # Register
    record = register_repository(source, base_ref)

    # For GitHub, clone first
    if record.source_kind.value == "github":
        repo_root = Path(record.storage_root) / "repo"
        _clone_github_repo(record.canonical_path_or_url, repo_root)

    # Get the base SHA
    if record.source_kind.value == "local":
        repo_root = Path(record.canonical_path_or_url)
    else:
        repo_root = Path(record.storage_root) / "repo"

    base_sha = _get_git_sha(repo_root, record.default_ref)

    # Build snapshot
    snapshot = build_snapshot(record.repo_id, base_sha)

    return record, snapshot