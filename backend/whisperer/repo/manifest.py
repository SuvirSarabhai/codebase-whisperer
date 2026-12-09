"""Manifest computation and storage."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from whisperer.contracts import ChunkId, ManifestEntry


@dataclass(frozen=True)
class CaptureResult:
    """Result of capturing a repository."""
    manifest: list[ManifestEntry]
    diagnostics: dict[str, list[str]]


def _is_eligible_file(path: Path) -> bool:
    """Check if a file is eligible for capture (Python or Markdown)."""
    return path.suffix in (".py", ".md")


def _should_exclude(path: Path, root: Path) -> bool:
    """Check if a path should be excluded from capture."""
    # Exclude hidden files/directories
    for part in path.relative_to(root).parts:
        if part.startswith("."):
            return True
    # Exclude common binary/large directories
    excluded_dirs = {"__pycache__", ".git", "node_modules", "venv", ".venv", "env", "dist", "build"}
    for part in path.relative_to(root).parts:
        if part in excluded_dirs:
            return True
    return False


def compute_file_hash(path: Path) -> str:
    """Compute SHA-256 hash of file contents."""
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def count_lines(path: Path) -> int:
    """Count lines in a text file."""
    try:
        with path.open("r", encoding="utf-8") as f:
            return sum(1 for _ in f)
    except UnicodeDecodeError:
        # Binary file - count bytes as fallback
        return path.stat().st_size


def compute_manifest_hash(manifest: list[ManifestEntry]) -> str:
    """Compute deterministic hash of a manifest."""
    # Sort by relative_path for determinism
    sorted_entries = sorted(manifest, key=lambda e: e.relative_path)
    # Create canonical JSON
    canonical = json.dumps(
        [
            {
                "relative_path": e.relative_path,
                "content_hash": e.content_hash,
                "size_bytes": e.size_bytes,
                "kind": e.kind,
                "content_location": e.content_location,
                "start_line": e.start_line,
                "end_line": e.end_line,
            }
            for e in sorted_entries
        ],
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def write_manifest(manifest: list[ManifestEntry], output_path: Path) -> None:
    """Write manifest to JSON file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    data = [
        {
            "relative_path": e.relative_path,
            "content_hash": e.content_hash,
            "size_bytes": e.size_bytes,
            "kind": e.kind,
            "content_location": e.content_location,
            "start_line": e.start_line,
            "end_line": e.end_line,
        }
        for e in manifest
    ]
    output_path.write_text(json.dumps(data, indent=2))


def read_manifest(input_path: Path) -> list[ManifestEntry]:
    """Read manifest from JSON file."""
    data = json.loads(input_path.read_text())
    return [
        ManifestEntry(
            relative_path=e["relative_path"],
            content_hash=e["content_hash"],
            size_bytes=e["size_bytes"],
            kind=e["kind"],
            content_location=e["content_location"],
            start_line=e["start_line"],
            end_line=e["end_line"],
        )
        for e in data
    ]


def capture_repository(
    repo_root: Path,
    storage_root: Path,
    max_files: int = 2000,
    max_file_size: int = 1024 * 1024,  # 1 MiB
    max_total_size: int = 100 * 1024 * 1024,  # 100 MiB
) -> CaptureResult:
    """Capture a repository's eligible files immutably."""
    diagnostics = {"excluded": [], "errors": [], "warnings": []}
    manifest: list[ManifestEntry] = []
    total_size = 0
    file_count = 0

    # Find all eligible files
    eligible_files: list[Path] = []
    for path in repo_root.rglob("*"):
        if path.is_file() and _is_eligible_file(path):
            if not _should_exclude(path, repo_root):
                eligible_files.append(path)

    # Sort for deterministic ordering
    eligible_files.sort(key=lambda p: str(p.relative_to(repo_root)))

    # Create content storage directory
    content_dir = storage_root / "content"
    content_dir.mkdir(parents=True, exist_ok=True)

    for path in eligible_files:
        if file_count >= max_files:
            diagnostics["warnings"].append(
                f"Reached max file limit ({max_files}), stopping capture"
            )
            break

        try:
            rel_path = path.relative_to(repo_root)
            size = path.stat().st_size

            if size > max_file_size:
                diagnostics["excluded"].append(
                    f"{rel_path}: file size {size} exceeds limit {max_file_size}"
                )
                continue

            if total_size + size > max_total_size:
                diagnostics["excluded"].append(
                    f"{rel_path}: would exceed total size limit {max_total_size}"
                )
                continue

            # Read and store content
            content = path.read_bytes()
            content_hash = hashlib.sha256(content).hexdigest()

            # Store content with hash-based name
            content_path = content_dir / f"{content_hash}"
            content_path.write_bytes(content)

            # Determine kind
            kind: Literal["python", "markdown"] = (
                "python" if path.suffix == ".py" else "markdown"
            )

            # Count lines
            line_count = count_lines(path)

            entry = ManifestEntry(
                relative_path=str(rel_path).replace("\\", "/"),  # Normalize to forward slashes
                content_hash=content_hash,
                size_bytes=size,
                kind=kind,
                content_location=str(content_path.relative_to(storage_root)),
                start_line=1,
                end_line=line_count,
            )
            manifest.append(entry)
            total_size += size
            file_count += 1

        except Exception as e:
            diagnostics["errors"].append(f"{path}: {e}")

    return CaptureResult(manifest=manifest, diagnostics=diagnostics)