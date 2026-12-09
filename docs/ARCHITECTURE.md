# Architecture

This is a scaffold-level summary of Document 01 §§3–9, not an implemented architecture or a replacement for its contracts.

## Shared core

Git registration and immutable capture (`repo`) feed AST symbols/typed relations (`graph`) and source chunks/indexes (`retrieval`). SQLite stores registry, manifests, graph, chunks, reports and FTS5; Chroma stores snapshot-scoped vectors. Storage adapters belong beside the owning feature rather than in an added generic framework.

Understand: snapshot → keyword/vector/hybrid search → optional bounded graph expansion → one provider adapter (`qa`) → validated citations or explicit abstention/failure.

Analyse: baseline/current immutable snapshots → symbol comparison → deterministic safety rules and reverse graph traversal (`safety`) → findings, impact paths, related tests and unknowns. No LLM is required.

`contracts.py` will define Repository, Snapshot, manifest entries, Node, Edge, Chunk, Finding, ChangeReport and QAResult. API, CLI and MCP call the same synchronous core services: register_repo, build_snapshot, query_graph, analyze_changes, search_code and ask. Names and exact schemas follow Document 01; placeholders do not freeze contracts.

## Interface boundaries

- FastAPI: local repository, snapshot, source, search, Q&A and analysis endpoints.
- CLI: register, index, definition, callers, dependencies, analyze and ask.
- MCP: read-only search_code, get_symbol_definition, get_callers, get_dependencies, impact_of_change and get_change_report, using explicit snapshot/report IDs.
- Next.js: registration/status, Q&A/citations and safety reports with pending, failed, stale and empty states. API keys stay on the backend.

## Integrity and limits

Snapshot identity scopes every graph/index/evidence read. Capture bytes before indexing, preserve exact source spans and publish readiness only after required artifacts succeed. Unknown resolution, parse failures, limits and excluded data must remain visible. Never import or execute analyzed code.

Initial source defaults: 2,000 eligible files, 1 MiB/file, 100 MiB capture, 120-second clone timeout; query depth at most 5 and result cap 200. Impact defaults: depth 3 and 200 visited nodes per seed. Validate these in Day 1 work.

Retrieval defaults: top 20 keyword and vector candidates, RRF constant 60, top 5 symbol seeds, one resolved-edge hop, at most 10 expansion chunks, final evidence at most 8 chunks/4,000 tokens (or a lower provider limit). Chunk maximum 120 lines with 15-line overlap for long symbols. Generation timeout 45 seconds and at most one retry. Tune on development data only and record changes.
