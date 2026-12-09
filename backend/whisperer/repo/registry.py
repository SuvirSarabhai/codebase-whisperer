"""Repository registry for managing registered repositories."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from whisperer.contracts import RepoId, Repository, SourceKind


@dataclass(frozen=True)
class RepositoryRecord:
    """Stored repository record with metadata."""
    repo_id: RepoId
    source_kind: SourceKind
    canonical_path_or_url: str
    default_ref: str
    created_at: datetime
    storage_root: str  # Path to repository's storage directory


class RepositoryRegistry:
    """Manages repository registration and lookup via SQLite."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._init_db()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS repositories (
                    repo_id TEXT PRIMARY KEY,
                    source_kind TEXT NOT NULL,
                    canonical_path_or_url TEXT NOT NULL,
                    default_ref TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    storage_root TEXT NOT NULL
                )
            """)
            conn.commit()

    def register(
        self,
        repo_id: RepoId,
        source_kind: SourceKind,
        canonical_path_or_url: str,
        default_ref: str,
        storage_root: Path,
    ) -> RepositoryRecord:
        created_at = datetime.utcnow()
        record = RepositoryRecord(
            repo_id=repo_id,
            source_kind=source_kind,
            canonical_path_or_url=canonical_path_or_url,
            default_ref=default_ref,
            created_at=created_at,
            storage_root=str(storage_root),
        )
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO repositories (repo_id, source_kind, canonical_path_or_url,
                                          default_ref, created_at, storage_root)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record.repo_id,
                    record.source_kind.value,
                    record.canonical_path_or_url,
                    record.default_ref,
                    record.created_at.isoformat(),
                    record.storage_root,
                ),
            )
            conn.commit()
        return record

    def get(self, repo_id: RepoId) -> Optional[RepositoryRecord]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM repositories WHERE repo_id = ?", (repo_id,)
            ).fetchone()
            if row is None:
                return None
            return RepositoryRecord(
                repo_id=row["repo_id"],
                source_kind=SourceKind(row["source_kind"]),
                canonical_path_or_url=row["canonical_path_or_url"],
                default_ref=row["default_ref"],
                created_at=datetime.fromisoformat(row["created_at"]),
                storage_root=row["storage_root"],
            )

    def list_all(self) -> list[RepositoryRecord]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM repositories ORDER BY created_at DESC").fetchall()
            return [
                RepositoryRecord(
                    repo_id=row["repo_id"],
                    source_kind=SourceKind(row["source_kind"]),
                    canonical_path_or_url=row["canonical_path_or_url"],
                    default_ref=row["default_ref"],
                    created_at=datetime.fromisoformat(row["created_at"]),
                    storage_root=row["storage_root"],
                )
                for row in rows
            ]


# Global registry instance (initialized on first use)
_registry: Optional[RepositoryRegistry] = None


def _get_registry() -> RepositoryRegistry:
    global _registry
    if _registry is None:
        storage_root = Path(".whisperer")
        storage_root.mkdir(exist_ok=True)
        _registry = RepositoryRegistry(storage_root / "registry.db")
    return _registry


def register_repository(
    source: str,
    base_ref: Optional[str] = None,
) -> RepositoryRecord:
    """Register a new repository."""
    import hashlib
    import re

    # Generate repo_id from source
    source_hash = hashlib.sha256(source.encode()).hexdigest()[:16]
    repo_id = RepoId(f"repo-{source_hash}")

    # Determine source kind
    if source.startswith("https://github.com/"):
        source_kind = SourceKind.GITHUB
        if base_ref is None:
            base_ref = "main"
    else:
        source_kind = SourceKind.LOCAL
        if base_ref is None:
            base_ref = "HEAD"

    # Validate local path
    if source_kind == SourceKind.LOCAL:
        path = Path(source).resolve()
        if not path.exists():
            raise ValueError(f"Local path does not exist: {source}")
        if not (path / ".git").exists():
            raise ValueError(f"Not a Git repository: {source}")
        canonical_path = str(path)
    else:
        # GitHub URL - validate format
        if not re.match(r"^https://github\.com/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+/?$", source):
            raise ValueError(f"Invalid GitHub URL format: {source}")
        canonical_path = source

    # Create storage directory
    registry = _get_registry()
    storage_root = Path(registry.db_path).parent / "repositories" / repo_id
    storage_root.mkdir(parents=True, exist_ok=True)

    return registry.register(
        repo_id=repo_id,
        source_kind=source_kind,
        canonical_path_or_url=canonical_path,
        default_ref=base_ref,
        storage_root=storage_root,
    )


def get_repository(repo_id: RepoId) -> Optional[RepositoryRecord]:
    """Get a registered repository by ID."""
    return _get_registry().get(repo_id)


def list_repositories() -> list[RepositoryRecord]:
    """List all registered repositories."""
    return _get_registry().list_all()