# Whisperer web workspace

This local Next.js app uses the same FastAPI services and captured source as the
CLI and MCP tools. It includes Home, Understand, Repositories, Analyse Changes,
MCP Integration, and Evaluation.

From the repository root, start FastAPI in PowerShell:

    .\.venv\Scripts\python.exe -m uvicorn whisperer.api:app --host 127.0.0.1 --port 8000

In a second terminal:

    cd frontend
    pnpm install --frozen-lockfile
    pnpm dev

Open http://127.0.0.1:3000 and sign up once to create the workspace owner.
After setup, sign in with that email and password. Use **Sign out** in the
top bar to end your browser session. The web app stores password hashes and
revocable seven-day sessions in `.whisperer/web-auth/auth.sqlite`.

For a private HTTPS reverse proxy, finish sign-up at the loopback URL first.
Then set `WHISPERER_PUBLIC_ORIGIN` to the exact external origin in the frontend
environment and restart Next.js. Sign-up is disabled with a public origin configured.
Keep FastAPI bound to loopback. The web session protects the Next.js proxy;
direct local API calls, CLI and MCP continue to use the trusted local backend.

FastAPI should be started from the repository root
so it sees the workspace's existing .whisperer directory. The Next.js server
proxies the supported routes on the local API. Set WHISPERER_API_URL in the
frontend environment if FastAPI uses a different local port.

For backend development, add `--reload --reload-dir backend/whisperer` to the
root-directory command. If you already indexed from another working directory,
keep starting FastAPI from that directory to retain access to its snapshots.

Hybrid is the default search mode. Search is local by default, and enabling
External answers authorizes sending selected source excerpts to the configured
provider. Set the provider credentials in the backend environment. They are
never sent to the browser.

Repositories shows locally registered sources and snapshots. Analyse uses two
snapshots captured against the same Git commit. MCP Integration shows CLI setup
and IDs for the selected context. The Evaluation page takes labelled queries
in tab-separated question/path/optional-line form. It computes Recall@5 for
one expected evidence item per question and reciprocal rank within the first
five results. Citation verification checks captured IDs and spans, and safety
checks compare a saved report with an expected rule. The browser retains the
last 20 retrieval runs; export JSON to keep a portable copy.

Verification commands:

    pnpm lint
    pnpm typecheck
    pnpm build
