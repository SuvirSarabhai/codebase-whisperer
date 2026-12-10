# Codebase Whisperer

A local repository intelligence and change-safety tool for Python projects, planned around two workflows: **Understand** (answers with source citations) and **Analyse** (deterministic structural findings and potential impact).

The local workspace includes a CLI, FastAPI, a read-only MCP server, and a Next.js web interface. See [PROGRESS.md](PROGRESS.md) for verified behavior and release gates.

## Repository layout

```text
backend/whisperer/
  contracts.py       Shared schemas and typed errors
  api.py             FastAPI adapter
  cli.py             Click adapter
  mcp_server.py      Read-only stdio MCP adapter
  repo/              Git registration, capture, manifests and diffs
  graph/             AST symbols, resolution, persistence and queries
  safety/            Symbol comparison, rules, impact and test candidates
  retrieval/         Chunks, FTS, embeddings, fusion and graph expansion
  qa/                Provider adapter, prompts and citation validation
frontend/
  app/               Next.js App Router screens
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

## Run locally

From the repository root, install the Python backend into a Python 3.11 virtual environment and start FastAPI:

```powershell
.\.venv\Scripts\python.exe -m pip install -e "backend[dev]"
.\.venv\Scripts\python.exe -m uvicorn whisperer.api:app --host 127.0.0.1 --port 8000
```

In another terminal, use Node.js and pnpm to start the web workspace:

```powershell
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

Open [the local workspace](http://127.0.0.1:3000). See the [frontend README](frontend/README.md) for evaluation inputs and backend configuration.
