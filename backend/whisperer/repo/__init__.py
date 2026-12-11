"""
Repository registration, capture, and manifest management.

Handles local Git roots and public GitHub HTTPS URLs.
Captures immutable source bytes before parsing/indexing.
"""

from __future__ import annotations

import hashlib
import os
import re
import signal
import subprocess
from contextlib import suppress
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic
from urllib.parse import urlsplit

from whisperer.contracts import (
    BuildSnapshotRequest as BuildSnapshotRequest,
)
from whisperer.contracts import (
    BuildSnapshotResponse as BuildSnapshotResponse,
)
from whisperer.contracts import (
    ErrorCode,
    ManifestEntry,
    RegisterRepoRequest,
    RegisterRepoResponse,
    Repository,
    Snapshot,
    SnapshotMode,
    SnapshotStatus,
    SourceKind,
    WhispererError,
)

MANAGED_ROOT = Path(".whisperer/repos")
guest_root: ContextVar[Path | None] = ContextVar("guest_root", default=None)
MAX_FILE_SIZE = 1_048_576  # 1 MiB
MAX_TOTAL_SIZE = 104_857_600  # 100 MiB
MAX_CLONE_SIZE = 104_857_600  # 100 MiB retained on disk
MAX_FILES = 2000
CLONE_TIMEOUT = 120  # seconds
ALLOWED_EXTENSIONS = {".py", ".md"}


def managed_root() -> Path:
    return guest_root.get() or MANAGED_ROOT


@dataclass(frozen=True, slots=True)
class CaptureResult:
    repo_path: Path
    base_sha: str
    manifest: list[ManifestEntry]
    diagnostics: list[str]


def _run_git(
    args: list[str], cwd: Path, timeout: int = CLONE_TIMEOUT
) -> subprocess.CompletedProcess:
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
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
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


def resolve_commit(repo_path: Path, base_sha: str | None) -> str:
    """Resolve base SHA to full commit hash."""
    result = _run_git(
        ["rev-parse", "--verify", "--end-of-options", f"{base_sha or 'HEAD'}^{{commit}}"], repo_path
    )
    if result.returncode:
        raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Invalid Git commit")
    return result.stdout.strip()


def _check_clone_size(path: Path) -> None:
    size = 0
    limit = 24 * 1024 * 1024 if guest_root.get() else MAX_CLONE_SIZE
    for directory, _, names in os.walk(path):
        for name in names:
            # Git renames temporary packs while the clone runs.
            with suppress(FileNotFoundError):
                size += (Path(directory) / name).stat().st_size
            if size > limit:
                raise WhispererError(
                    ErrorCode.UNPROCESSABLE, "Public clone exceeds disk size limit"
                )


def describe_ref(repo_path: Path, ref: str) -> str:
    if ref != "HEAD":
        return ref
    result = _run_git(["symbolic-ref", "--short", "--quiet", "HEAD"], repo_path)
    return result.stdout.strip() if result.returncode == 0 else "HEAD"


def clone_registered_github(repository: Repository, destination: Path) -> None:
    _clone_public(repository.canonical_path_or_url, destination, repository.default_ref)


def list_public_refs(repository: Repository) -> dict[str, str]:
    """Read remote branch and tag tips without checking out or executing content."""
    limit = 512 * 1024
    too_many = "Too many remote Git refs"
    unavailable = "Could not read GitHub refs"
    with TemporaryFile() as output:
        try:
            with subprocess.Popen(
                ["git", "-c", "http.followRedirects=false", "-c", "credential.helper=",
                 "ls-remote", "--refs", "--heads", "--tags", "--",
                 repository.canonical_path_or_url],
                stdout=output, stderr=subprocess.DEVNULL,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            ) as process:
                deadline = monotonic() + 15
                try:
                    while True:
                        if os.fstat(output.fileno()).st_size > limit:
                            raise WhispererError(ErrorCode.UNPROCESSABLE, too_many)
                        if monotonic() >= deadline:
                            raise WhispererError(ErrorCode.UNAVAILABLE, "GitHub check timed out")
                        with suppress(subprocess.TimeoutExpired):
                            if process.wait(timeout=0.1):
                                raise WhispererError(ErrorCode.UNAVAILABLE, unavailable)
                            break
                finally:
                    if process.poll() is None:
                        process.kill()
                output.seek(0)
                refs = output.read(limit + 1)
        except OSError as exc:
            raise WhispererError(ErrorCode.UNAVAILABLE, unavailable) from exc
    if len(refs) > limit:
        raise WhispererError(ErrorCode.UNPROCESSABLE, too_many)
    found = {}
    for line in refs.splitlines():
        match = re.fullmatch(rb"([a-f0-9]{40}|[a-f0-9]{64})\t(refs/(?:heads|tags)/.+)", line)
        if match is None:
            raise WhispererError(ErrorCode.UNPROCESSABLE, "Unexpected GitHub ref output")
        sha, name = match.groups()
        found[name.decode("utf-8", errors="replace")] = sha.decode("ascii")
    return found


def _clone_public(source: str, destination: Path, ref: str = "HEAD") -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Keep incomplete clones out of the managed registry and object readers.
    with TemporaryDirectory(
        dir=destination.parent, prefix="clone-", ignore_cleanup_errors=True
    ) as staging:
        checkout = Path(staging).resolve() / "repository"
        command = [
            "git", "-c", "http.followRedirects=false", "-c", "credential.helper=",
            "-c", "core.hooksPath=" + os.devnull, "clone", "--no-checkout",
            "--depth", "1", "--no-tags",
            *([f"--branch={ref}"] if ref != "HEAD" else []),
            "--", source, str(checkout),
        ]
        deadline = monotonic() + (35 if guest_root.get() else CLONE_TIMEOUT)
        try:
            with subprocess.Popen(
                command, cwd=staging, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                start_new_session=os.name != "nt",
            ) as process:
                try:
                    while process.poll() is None:
                        _check_clone_size(checkout)
                        remaining = deadline - monotonic()
                        if remaining <= 0:
                            raise WhispererError(
                                ErrorCode.UNAVAILABLE, "Public Git clone timed out"
                            )
                        with suppress(subprocess.TimeoutExpired):
                            process.wait(timeout=min(0.1, remaining))
                    _check_clone_size(checkout)
                    if process.returncode:
                        raise WhispererError(
                            ErrorCode.INVALID_ARGUMENT, "Could not clone public Git repository"
                        )
                    checkout.rename(destination.resolve())
                finally:
                    if process.poll() is None:
                        # Git's transport and index-pack helpers can still hold
                        # the staging directory open after the parent stops.
                        if os.name == "nt":
                            taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows"))
                            with suppress(OSError, subprocess.TimeoutExpired):
                                subprocess.run(
                                    [str(taskkill / "System32" / "taskkill.exe"),
                                     "/PID", str(process.pid), "/T", "/F"],
                                    capture_output=True, timeout=5, check=False,
                                )
                        else:
                            with suppress(ProcessLookupError):
                                os.killpg(process.pid, signal.SIGKILL)
                        if process.poll() is None:
                            process.kill()
        except OSError as exc:
            raise WhispererError(
                ErrorCode.UNAVAILABLE, "Could not store public Git repository"
            ) from exc


def register_repo(request: RegisterRepoRequest) -> RegisterRepoResponse:
    """Register a local Git root or public GitHub HTTPS URL."""
    source = request.source.strip()

    if "://" in source:
        url = urlsplit(source)
        if (
            url.scheme != "https"
            or url.netloc != "github.com"
            or url.query
            or url.fragment
            or not re.fullmatch(r"/[\w.-]+/[\w.-]+/?", url.path, re.ASCII)
            or any(part in {".", ".."} for part in url.path.strip("/").split("/"))
        ):
            raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Expected a public HTTPS GitHub URL")
        # GitHub HTTPS URL - clone into managed root
        repo_name = source.rstrip("/").removesuffix(".git").split("/")[-1]
        repo_dir = managed_root() / f"github_{repo_name}_{os.urandom(4).hex()}"
        _clone_public(source, repo_dir, request.default_ref or "HEAD")
        canonical = source
        source_kind = SourceKind.GITHUB
    else:
        # Local path
        if guest_root.get():
            raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Enter a public HTTPS GitHub URL.")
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
    managed_root().mkdir(parents=True, exist_ok=True)

    directory = managed_root() / "registered"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{repo.repo_id}.json").write_text(repo.model_dump_json(), encoding="utf-8")
    (directory / f"{repo.repo_id}.path").write_text(str(repo_dir.resolve()), encoding="utf-8")
    return RegisterRepoResponse(
        repo_id=repo.repo_id,
        canonical_path_or_url=canonical,
        status="registered",
    )


def _capture_files(repo_path: Path, base_sha: str, mode: SnapshotMode) -> CaptureResult:
    """Capture immutable source bytes for tracked and untracked files."""
    if mode == SnapshotMode.BASE:
        tree = _run_git(["ls-tree", "-r", "-l", "-z", base_sha], repo_path)
        if tree.returncode:
            raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Cannot read Git tree")
        files = {}
        for record in tree.stdout.split("\0"):
            if not record:
                continue
            metadata, name = record.split("\t", 1)
            permissions, kind, oid, size = metadata.split()
            path = Path(name)
            if (
                kind == "blob"
                and permissions in {"100644", "100755"}
                and path.suffix in ALLOWED_EXTENSIONS
            ):
                files[path] = (oid, int(size))
    else:
        files = dict.fromkeys(
            _collect_tracked_files(repo_path) + _collect_untracked_files(repo_path)
        )
    all_files = sorted(files)
    max_files = 350 if guest_root.get() else MAX_FILES
    max_file_size = 256 * 1024 if guest_root.get() else MAX_FILE_SIZE
    max_total_size = 4 * 1024 * 1024 if guest_root.get() else MAX_TOTAL_SIZE
    if len(all_files) > max_files:
        raise WhispererError(
            ErrorCode.UNPROCESSABLE,
            f"Too many eligible files: {len(all_files)} > {max_files}",
            {"file_count": len(all_files)},
        )

    manifest: list[ManifestEntry] = []
    total_size = 0
    diagnostics: list[str] = []

    # Create immutable storage directory
    repo_hash = base_sha[:16]
    immutable_root = managed_root() / "blobs" / repo_hash
    immutable_root.mkdir(parents=True, exist_ok=True)

    for rel_path in all_files:
        abs_path = repo_path / rel_path
        if rel_path.is_absolute() or ".." in rel_path.parts:
            diagnostics.append(f"Unsafe path: {rel_path}")
            continue
        blob = files[rel_path]
        try:
            if blob is not None:
                oid, size = blob
                if size > max_file_size:
                    diagnostics.append(f"File too large: {rel_path}")
                    continue
                content = subprocess.run(
                    ["git", "cat-file", "blob", oid],
                    cwd=repo_path,
                    capture_output=True,
                    timeout=CLONE_TIMEOUT,
                    check=True,
                ).stdout
            else:
                if abs_path.is_symlink() or not _is_safe_path(abs_path, repo_path):
                    diagnostics.append(f"Unsafe path: {rel_path}")
                    continue
                if not abs_path.is_file():
                    continue
                with abs_path.open("rb") as source:
                    before = os.fstat(source.fileno())
                    content = source.read(max_file_size + 1)
                    after = os.fstat(source.fileno())
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    raise WhispererError(
                        ErrorCode.CONFLICT, f"Source changed during capture: {rel_path}"
                    )
        except (OSError, subprocess.SubprocessError):
            diagnostics.append(f"Cannot capture: {rel_path}")
            continue
        if len(content) > max_file_size or b"\0" in content:
            diagnostics.append(f"Oversized or binary source: {rel_path}")
            continue

        if any(
            part.lower() in {".env", ".secrets", "secrets", ".whisperer"}
            or part.lower().startswith(".env.")
            or part.lower() in {"secrets.py", "credentials.py"}
            for part in rel_path.parts
        ):
            continue
        content_hash = _compute_hash(content)
        total_size += len(content)

        if total_size > max_total_size:
            diagnostics.append(f"Total capture size exceeded: {total_size} > {max_total_size}")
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

        manifest.append(
            ManifestEntry(
                relative_path=str(rel_path).replace("\\", "/"),
                content_hash=content_hash,
                size_bytes=len(content),
                kind=kind,
                immutable_location=str(blob_path.resolve()),
            )
        )

    # Sort manifest for deterministic hash
    manifest.sort(key=lambda m: m.relative_path)

    return CaptureResult(
        repo_path=repo_path,
        base_sha=base_sha,
        manifest=manifest,
        diagnostics=diagnostics,
    )


def get_registered_repo(repo_id: str) -> tuple[Repository, Path]:
    if not re.fullmatch(r"repo_[a-f0-9]{16}", repo_id):
        raise WhispererError(ErrorCode.INVALID_ARGUMENT, "Invalid repository ID")
    directory = managed_root() / "registered"
    try:
        repo = Repository.model_validate_json(
            (directory / f"{repo_id}.json").read_text(encoding="utf-8")
        )
        path = Path((directory / f"{repo_id}.path").read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise WhispererError(ErrorCode.NOT_FOUND, "Repository not registered") from exc
    return repo, path


def unregister_repo(repo_id: str) -> None:
    get_registered_repo(repo_id)
    record = managed_root() / "registered" / f"{repo_id}.json"
    record.rename(record.with_suffix(".removed"))


def _compute_manifest_hash(manifest: list[ManifestEntry]) -> str:
    """Compute canonical manifest hash."""
    hasher = hashlib.sha256()
    for entry in manifest:
        hasher.update(entry.relative_path.encode())
        hasher.update(entry.content_hash.encode())
        hasher.update(str(entry.size_bytes).encode())
        hasher.update(entry.kind.encode())
    return hasher.hexdigest()


def capture_snapshot(
    repo_path: Path, base_sha: str | None, mode: SnapshotMode, *, repo_id: str | None = None
) -> tuple[Snapshot, list[ManifestEntry], list[str]]:
    """Capture immutable snapshot and return snapshot record, manifest, diagnostics."""
    resolved_sha = resolve_commit(repo_path, base_sha)
    capture = _capture_files(repo_path, resolved_sha, mode)
    manifest_hash = _compute_manifest_hash(capture.manifest)

    # Generate a deterministic repo_id from the repo path for testing
    repo_id = repo_id or f"repo_{hashlib.sha256(str(repo_path).encode()).hexdigest()[:16]}"

    snapshot = Snapshot(
        repo_id=repo_id,
        base_sha=resolved_sha,
        mode=mode,
        manifest_hash=manifest_hash,
        status=SnapshotStatus.READY,
        diagnostics=capture.diagnostics,
    )

    return snapshot, capture.manifest, capture.diagnostics
