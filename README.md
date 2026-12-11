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

## Private access with Tailscale Serve

Run FastAPI and the Next.js production server on the same machine, bound to
loopback. From `frontend/`, run `pnpm build` and `pnpm start`. Install and sign
in to Tailscale on the host and the devices you use to open Whisperer.

On the host, run `tailscale serve --bg 3000`. Use Serve for private access
through your Tailscale network. Copy the HTTPS URL it prints and set
`WHISPERER_PUBLIC_ORIGIN` before starting Next.js again. Use the exact origin
without a trailing slash. For PowerShell:

```powershell
$env:WHISPERER_PUBLIC_ORIGIN = "https://your-device.your-tailnet.ts.net"
pnpm start
```

Keep both app processes running. Start FastAPI from the repository root each
time so registrations, snapshots, reports, and Git Lifecycle activity use the
same local store. From another signed-in device, open the URL and test an
action such as a repository search or **Fetch latest and compare**.

## Public GitHub analysis

The separate public deployment lets a visitor register a public GitHub URL
without signing in. Choose **Index after registration**, then select the
baseline under **Analyse Changes → Fetch latest and compare** when a new commit
is available. Each browser receives its own guest workspace. Guests can search
by keyword and read their own snapshots and reports. They can start a new
session after six hours. Public mode allows two repository registrations and
six retained snapshots per session. It uses size limits and runs one guest
index or clone at a time. Local paths, external answers, and settings writes
are disabled.

Deploy the repository-root `Dockerfile` as a separate service. Set
`WHISPERER_PUBLIC_ORIGIN` to the exact public HTTPS origin, with no trailing
slash. The image enables public mode for both services, binds FastAPI to
loopback, and serves Next.js on `PORT` (3000 by default). Run one container.
On Render, use a Docker Web Service and set the origin to its assigned
`https://<service>.onrender.com` address. A persistent volume at
`/data/workspaces` keeps active sessions across redeploys. Free hosts can
lose guest data during a restart or idle shutdown.

For Tailscale Funnel, run the container on a separate local port and publish
that port through Funnel. Give the container the resulting HTTPS origin.
Use a dedicated host or container with no personal checkouts, credentials,
or private workspace mounted. Before sharing, open two independent browser
sessions, import a controlled public repo in one, and verify that the second
cannot open the first session's snapshot or report.

## Workspace settings

A snapshot captures one Git ref. A public GitHub registration uses the remote
default branch unless you enter a branch or tag. On a local registration,
leaving the ref blank captures the current working files, while entering a ref
in Repositories captures that ref's committed files. Repositories shows the
captured ref, creation and index timestamps, and date-and-time filters.
Snapshot and report display names leave their CLI and MCP IDs intact.

Use **Settings** to choose an answer provider, model ID, and maximum output
tokens per attempt. Add the provider's key to the backend's ignored `.env`
and restart FastAPI to load new keys. Generation choices are shared by the
local web app and CLI. External source sharing still requires opt-in per
question. In Understand, question history is stored in the current browser.

## Reduced MVP demo

Register a local Python Git repository or the [public demo fixture](https://github.com/SuvirSarabhai/test-for-codebase-whisperer). Index it from Repositories, then search for `compute` in Understand. Evidence opens the captured definition. Graph mode also shows the direct call in `app.py`. Enable External answers explicitly to try a cited question with the provider configured in `.env`.

For Analyse Changes, make a copy of the demo repo, capture a baseline, then add a required `y` parameter to `math_ops.compute` while leaving `app.run` unchanged. Capture the working tree and compare the two snapshots. Expect an S03 finding with paired source evidence. The web app's MCP Integration page shows the three read-only Codex tools and the snapshot and report IDs to pass to them.

The prototype supports Python symbols, simple internal imports and calls, and
deterministic S01–S03 checks. Dynamic or ambiguous calls remain unresolved.
Impact paths indicate potential dependents. S05 skipped-test detection,
incremental indexing, and private remote integration are outside the reduced
scope. Public clones are shallow, time-limited, and rejected above the managed
disk quota. Git can briefly exceed that quota while a pack is in flight.
The local embedding model may need an initial public download. See the
[evaluation protocol](eval/README.md) for the frozen benchmark.

## Follow changes on GitHub

Register and index a public GitHub URL once. In **Analyse Changes**, select
a committed baseline and choose **Fetch latest and compare**. Whisperer fetches
the registered branch or tag, saves the new snapshot under the same repository
ID, and opens a report. When both commits match, it reports that there is
no change and skips creating another snapshot or report.

In **Git Lifecycle**, choose a GitHub repository and click **Watch repository**.
Whisperer checks branch and tag tips about once a minute while FastAPI runs,
and shows detected changes in the activity feed and unread badge. The first
check establishes a starting point. The feed contains observed Git ref changes.
Multiple pushes between checks can appear as one update.
