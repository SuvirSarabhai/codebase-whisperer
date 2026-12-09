"""
Repository registration, capture, and manifest management.

Handles local Git roots and public GitHub HTTPS URLs.
Captures immutable source bytes before parsing/indexing.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from whisperer.contracts import (
    BuildSnapshotRequest,
    BuildSnapshotResponse,
    ManifestEntry,
    RegisterRepoRequest,
    RegisterRepoResponse,
    Repository,
    Snapshot,
    SnapshotMode,
    SnapshotStatus,
    SourceKind,
    WhispererError,
    ErrorCode,
)


MANAGED_ROOT = Path(".whisperer/repos")
MAX_FILE_SIZE = 1_048_576  # 1 MiB
MAX_TOTAL_SIZE = 104_857_600  # 100 MiB
MAX_FILES = 2000
CLONE_TIMEOUT = 120  # seconds
ALLOWED_EXTENSIONS = {".py", ".md"}


@dataclass(frozen=True, slots=True)
class CaptureResult:
    repo_path: Path
    base_sha: str
    manifest: list[ManifestEntry]
    diagnostics: list[str]


def _run_git(args: list[str], cwd: Path, timeout: int = CLONE_TIMEOUT) -> subprocess.CompletedProcess:
    """Run git with argument array, shell disabled."""
    cmd = ["git", *args]
    try:
        result = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return result
    except subprocess.TimeoutExpired as e:
        raise WhispererError(
            ErrorCode.UNAVAILABLE,
            f"Git command timed out: {' '.join(cmd)}",
            {"timeout": timeout},
        ) from e
    except Exception as e:
        raise WhispererError(
            ErrorCode.INTERNAL,
            f"Git command failed: {' '.join(cmd)}",
            {"error": str(e)},
        ) from e


def _is_safe_path(path: Path, root: Path) -> bool:
    """Check path doesn't escape root via symlinks or traversal."""
    try:
        resolved = path.resolve()
        root_resolved = root.resolve()
        return resolved.is_relative_to(root_resolved)
    except Exception:
        return False


def _compute_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _collect_tracked_files(repo_path: Path) -> list[Path]:
    """Get tracked files from Git index."""
    result = _run_git(["ls-files", "-z"], repo_path)
    if result.returncode != 0:
        raise WhispererError(
            ErrorCode.INTERNAL,
            "Failed to list tracked files",
            {"stderr": result.stderr},
        )
    files = [Path(f) for f in result.stdout.split("\x00") if f]
    return [f for f in files if f.suffix in ALLOWED_EXTENSIONS]


def _collect_untracked_files(repo_path: Path) -> list[Path]:
    """Get non-ignored untracked files."""
    result = _run_git(["ls-files", "--others", "--exclude-standard", "-z"], repo_path)
    if result.returncode != 0:
        raise WhispererError(
            ErrorCode.INTERNAL,
            "Failed to list untracked files",
            {"stderr": result.stderr},
        )
    files = [Path(f) for f in result.stdout.split("\x00") if f]
    return [f for f in files if f.suffix in ALLOWED_EXTENSIONS]


def _get_base_sha(repo_path: Path, base_sha: str | None) -> str:
    """Resolve base SHA to full commit hash."""
    if base_sha:
        result = _run_git(["rev-parse", base_sha], repo_path)
        if result.returncode != 0:
            raise WhispererError(
                ErrorCode.INVALID_ARGUMENT,
                f"Invalid base revision: {base_sha}",
                {"stderr": result.stderr},
            )
        return result.stdout.strip()
    # Default to HEAD
    result = _run_git(["rev-parse", "HEAD"], repo_path)
    if result.returncode != 0:
        raise WhispererError(
            ErrorCode.INTERNAL,
            "Failed to resolve HEAD",
            {"stderr": result.stderr},
        )
    return result.stdout.strip()


def register_repo(request: RegisterRepoRequest) -> RegisterRepoResponse:
    """Register a local Git root or public GitHub HTTPS URL."""
    source = request.source.strip()

    if source.startswith("https://github.com/"):
        # GitHub HTTPS URL - clone into managed root
        repo_name = source.rstrip("/").removesuffix(".git").split("/")[-1]
        repo_dir = MANAGED_ROOT / f"github_{repo_name}_{os.urandom(4).hex()}"
        repo_dir.parent.mkdir(parents=True, exist_ok=True)

        result = _run_git(["clone", "--depth", "1", source, str(repo_dir)], repo_dir.parent)
        if result.returncode != 0:
            raise WhispererError(
                ErrorCode.INVALID_ARGUMENT,
                f"Failed to clone repository: {source}",
                {"stderr": result.stderr},
            )
        canonical = source
        source_kind = SourceKind.GITHUB
    else:
        # Local path
        local_path = Path(source).resolve()
        if not local_path.exists():
            raise WhispererError(ErrorCode.NOT_FOUND, f"Path does not exist: {source}")
        if not (local_path / ".git").exists():
            raise WhispererError(ErrorCode.INVALID_ARGUMENT, f"Not a Git repository: {source}")
        repo_dir = local_path
        canonical = str(local_path)
        source_kind = SourceKind.LOCAL

    repo = Repository(
        source_kind=source_kind,
        canonical_path_or_url=canonical,
        default_ref=request.default_ref or "HEAD",
    )

    # Ensure managed root exists for local repos too
    MANAGED_ROOT.mkdir(parents=True, exist_ok=True)

    return RegisterRepoResponse(
        repo_id=repo.repo_id,
        canonical_path_or_url=canonical,
        status="registered",
    )


def _capture_files(repo_path: Path, base_sha: str) -> CaptureResult:
    """Capture immutable source bytes for tracked and untracked files."""
    tracked = _collect_tracked_files(repo_path)
    untracked = _collect_untracked_files(repo_path)

    all_files = tracked + untracked
    if len(all_files) > MAX_FILES:
        raise WhispererError(
            ErrorCode.UNPROCESSABLE,
            f"Too many eligible files: {len(all_files)} > {MAX_FILES}",
            {"file_count": len(all_files)},
        )

    manifest: list[ManifestEntry] = []
    total_size = 0
    diagnostics: list[str] = []

    # Create immutable storage directory
    repo_hash = base_sha[:16]
    immutable_root = MANAGED_ROOT / "blobs" / repo_hash
    immutable_root.mkdir(parents=True, exist_ok=True)

    for rel_path in all_files:
        abs_path = repo_path / rel_path

        # Safety checks
        if not _is_safe_path(abs_path, repo_path):
            diagnostics.append(f"Path escapes repository root: {rel_path}")
            continue

        try:
            stat = abs_path.stat()
            if stat.st_size > MAX_FILE_SIZE:
                diagnostics.append(f"File too large: {rel_path} ({stat.st_size} bytes)")
                continue
        except OSError as e:
            diagnostics.append(f"Cannot stat {rel_path}: {e}")
            continue

        # Read and hash content
        try:
            content = abs_path.read_bytes()
        except OSError as e:
            diagnostics.append(f"Cannot read {rel_path}: {e}")
            continue

        content_hash = _compute_hash(content)
        total_size += len(content)

        if total_size > MAX_TOTAL_SIZE:
            diagnostics.append(f"Total capture size exceeded: {total_size} > {MAX_TOTAL_SIZE}")
            break

        # Determine kind
        suffix = rel_path.suffix
        if suffix == ".py":
            kind = "python"
        elif suffix == ".md":
            kind = "markdown"
        else:
            kind = "other"

        # Store immutable copy
        blob_path = immutable_root / content_hash[:2] / content_hash
        blob_path.parent.mkdir(parents=True, exist_ok=True)
        blob_path.write_bytes(content)

        manifest.append(ManifestEntry(
            relative_path=str(rel_path).replace("\\", "/"),
            content_hash=content_hash,
            size_bytes=len(content),
            kind=kind,
            immutable_location=str(blob_path),
        ))

    # Sort manifest for deterministic hash
    manifest.sort(key=lambda m: m.relative_path)

    return CaptureResult(
        repo_path=repo_path,
        base_sha=base_sha,
        manifest=manifest,
        diagnostics=diagnostics,
    )


def build_snapshot(request: BuildSnapshotRequest) -> BuildSnapshotResponse:
    """Build a snapshot from registered repository."""
    # Find repo by ID - in real implementation, would look up from registry
    # For now, assume the repo is already captured or we derive from context
    # This is a simplified implementation for M0
    raise WhispererError(
        ErrorCode.UNPROCESSABLE,
        "build_snapshot requires repo registry integration; not yet implemented",
    )


def _compute_manifest_hash(manifest: list[ManifestEntry]) -> str:
    """Compute canonical manifest hash."""
    hasher = hashlib.sha256()
    for entry in manifest:
        hasher.update(entry.relative_path.encode())
        hasher.update(entry.content_hash.encode())
        hasher.update(str(entry.size_bytes).encode())
        hasher.update(entry.kind.encode())
    return hasher.hexdigest()


def capture_snapshot(repo_path: Path, base_sha: str | None, mode: SnapshotMode) -> tuple[Snapshot, list[ManifestEntry], list[str]]:
    """Capture immutable snapshot and return snapshot record, manifest, diagnostics."""
    resolved_sha = _get_base_sha(repo_path, base_sha)
    capture = _capture_files(repo_path, resolved_sha)
    manifest_hash = _compute_manifest_hash(capture.manifest)

    # Generate a deterministic repo_id from the repo path for testing
    import hashlib
    repo_id = f"repo_{hashlib.sha256(str(repo_path).encode()).hexdigest()[:16]}"

    snapshot = Snapshot(
        repo_id=repo_id,
        base_sha=resolved_sha,
        mode=mode,
        manifest_hash=manifest_hash,
        status=SnapshotStatus.READY,
        diagnostics=capture.diagnostics,
    )

    return snapshot, capture.manifest, capture.diagnostics