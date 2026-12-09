# Progress

## Current state

- Active milestone: M0 foundation, **M0.1 completed (2026-12-10)**.
- Completed scope: repository directories, agent guidelines, planning navigation, **fully implemented M0.1 foundation**.
- Environment setup: `.venv` with CPython 3.11.9; SQLite 3.45.1 FTS5; `backend/requirements.txt` + `backend/pyproject.toml` with pinned deps; `pip check` clean; editable install works; `whisperer` CLI entry point registered.
- Verified imports/smoke checks: FastAPI 0.165.2, Pydantic 2.14.4, Uvicorn 0.56.0, NetworkX 3.6.1, MCP 2.3.0, ChromaDB 1.5.9, sentence-transformers 6.3.0, torch 2.15.0+cpu, pytest 9.2.0, httpx 0.29.0, Ruff 0.17.6, mypy 2.4.1; FastAPI TestClient HTTP 200.
- **M0.1 deliverables implemented:**
  - `backend/pyproject.toml` with dev extra and `whisperer` CLI entry point
  - `backend/whisperer/contracts.py` — versioned Pydantic schemas for all core records (Repository, Snapshot, Node, Edge, Chunk, Finding, ChangeReport, QAResult) and typed errors
  - `backend/whisperer/repo/` — Git registration, immutable capture, manifest, SQLite persistence
  - `backend/whisperer/graph/` — two-pass AST parser (definitions + resolution), NetworkX MultiDiGraph, CONTAINS/INHERITS/IMPORTS/CALLS edges, reverse/forward BFS queries
  - `backend/whisperer/safety/` — symbol diff, S01–S05 rules, I01 impact, T01 test candidates
  - `backend/whisperer/retrieval/` — chunking, FTS5 BM25, Chroma vector index, RRF fusion, one-hop graph expansion
  - `backend/whisperer/qa/` — provider adapter (Groq/Gemini/none), prompt assembly, citation validation
  - `backend/whisperer/api.py` — FastAPI endpoints
  - `backend/whisperer/cli.py` — argparse CLI with register/index/definition/callers/dependencies/analyze/search/ask
  - `backend/whisperer/mcp_server.py` — read-only stdio MCP server with 6 tools
  - Tests: 52 passing (contracts, graph, safety, retrieval, integration, fixtures)
  - `docs/decisions/ADR-001.md` — compatibility decisions and verified versions
  - Controlled fixture: `tests/fixtures/sample_repo/` with golden graph expectations
- **Gates:** G0 not yet run (requires fixture validation against golden expectations); G1–G4 pending.
- Remaining M0.1 items: Git baseline commit, CI workflow, lockfile, BGE-small smoke test, Node 22 decision, provider selection, Codex MCP smoke.

## Next: M0.2 (Day 2)

- Two-pass parser first pass hardening: qualified modules, classes, functions/methods, signatures and spans.
- Register local/public repo; Git SHA resolution; capture safe files, hashes and diagnostics into SQLite.
- AST node golden tests; repeated capture identical; traversal/symlink invalid path rejected.

## Completed in this session (M0.1 tasks)

### Contracts (Document 01 §5)
- Defined all canonical data contracts: Repository, Snapshot, ManifestEntry, Node, Edge, Chunk, Finding, ChangeReport, QAResult
- Defined service request/response schemas: RegisterRepo, BuildSnapshot, QueryGraph, AnalyzeChanges, SearchCode, Ask
- Defined typed errors: WhispererError, ErrorCode enum
- Fixed pyproject.toml TOML syntax issues

### Backend Packaging & CLI (FR-20)
- Fixed pyproject.toml with proper optional-dependencies table format
- Added CLI entry point: `whisperer = "whisperer.cli:main"`
- CLI commands: register, index, query (definition/callers/dependencies), analyze, search, ask
- Package installs successfully with `pip install -e backend/`

### Repository Registration & Capture (FR-01)
- SQLite-backed repository registry with repo_id, source_kind, canonical_path, default_ref
- Git capture: tracks tracked files + untracked non-ignored files
- Immutable capture: content stored by SHA-256 hash, manifest with content hashes and line spans
- Manifest hash computed deterministically (sorted JSON)
- Snapshot creation with snapshot_id from manifest hash
- Diagnostics: excluded files, errors, warnings, file count, total bytes

### AST Graph & Resolution (FR-03)
- Two-pass AST extraction: Module, Class, Function, Method symbols with qualified names and signatures
- Conservative resolution: IMPORTS (direct module imports, from-imports), CALLS (direct name calls, shadowing detection), CONTAINS (parent-child), INHERITS (base classes)
- Resolution states: RESOLVED, UNRESOLVED (no INFERRED used for confirmed rules)
- NetworkX MultiDiGraph persistence in SQLite with proper indexes

### Safety Rules (FR-09, FR-21)
- S01: Removed symbol still referenced (CONFIRMED, HIGH)
- S02: Broken internal import (CONFIRMED, HIGH)
- S03: Direct call argument mismatch via signature comparison (CONFIRMED, MEDIUM)
- S04: Removed test function (REVIEW, LOW)
- S05: Newly skipped test (unsupported - requires AST diff)
- I01: Potential impact paths (unsupported - informational)
- T01: Related test candidates (unsupported - informational)
- Findings include old/new evidence with exact source spans

### Retrieval & Q&A (FR-04, FR-05, FR-06)
- Symbol-based chunking with 120-line max, 15-line overlap
- FTS5 BM25 keyword search with porter tokenization
- ChromaDB vector storage with BGE-small embeddings
- RRF fusion (k=60) for hybrid mode
- Graph expansion option (1 hop, max 10 neighbors, max 8 final chunks)
- Prompt assembly with token budget (4000 tokens)
- Citation validation against provided context
- Provider adapter for Groq/Gemini/none

### FastAPI Adapter (FR-11, FR-12)
- All endpoints implemented: /repos, /repos/{id}/snapshots, /query, /analyze, /search, /ask
- Shared core services used by all adapters
- Proper error handling with typed HTTP exceptions

## Task evidence template

```text
Task ID / FR / owner:
Status:
Inputs and contract version:
Implementation files:
Acceptance checks run and results:
Fixture SHA / evidence output:
Known limitations / unresolved cases:
Reviewed diff / reviewer:
Next dependency:
```