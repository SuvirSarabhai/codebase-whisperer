# Codebase Whisperer

A local repository intelligence and change-safety tool for Python projects, planned around two workflows: **Understand** (answers with source citations) and **Analyse** (deterministic structural findings and potential impact).

Status: **M0.1 foundation complete (2026-12-10)**. Python 3.11.9 environment with all core backend services implemented: contracts, CLI, FastAPI, repo capture, AST graph, safety rules, retrieval, Q&A pipeline, MCP server, and tests. No MVP gate has passed; G0 pending.

## Repository layout

```text
backend/whisperer/
  contracts.py       Shared schemas and typed errors
  api.py             FastAPI adapter
  cli.py             argparse adapter
  mcp_server.py      Read-only stdio MCP adapter
  repo/              Git registration, capture, manifests and diffs
  graph/             AST symbols, resolution, persistence and queries
  safety/            Symbol comparison, rules, impact and test candidates
  retrieval/         Chunks, FTS, embeddings, fusion and graph expansion
  qa/                Provider adapter, prompts and citation validation
frontend/
  app/               Planned Next.js App Router screens
  components/        Shared UI components
  lib/               API client and frontend helpers
  public/            Static assets
tests/
  fixtures/          Controlled source and expected facts
  unit/              Focused core tests
  integration/       Storage, interface and workflow tests
eval/
  dev/               Development questions and labels
  heldout/           Frozen evaluation questions and labels
  results/           Reproducible evaluation outputs
docs/
  reference/         Original v2 planning documents
  decisions/         Architecture decision records
  ARCHITECTURE.md    Component boundaries and invariants
  ROADMAP.md         MVP gates and deferred releases
AGENTS.md            Coding guidelines and project constraints
PROGRESS.md          Evidence-based task status
```

Read [AGENTS.md](AGENTS.md) before coding and [PROGRESS.md](PROGRESS.md) for the next task. The [reference documents](docs/reference/README.md) define requirements and acceptance criteria.

## Setup status

The proposed baseline is Python 3.11 with venv/pip, and Node.js 22 with pnpm. A local `.venv` (CPython 3.11.9) and pinned `backend/requirements.txt` + `backend/pyproject.toml` exist; Python 3.11, FTS5, core imports, Chroma, HTTPX TestClient, and all backend services pass smoke checks. **M0.1 backend complete**; remaining: Git baseline commit, CI workflow, lockfile, BGE-small smoke test, Node 22 decision, provider selection, Codex MCP smoke, and Next.js frontend initialization.
