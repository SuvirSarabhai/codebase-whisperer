#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ ! "${WHISPERER_PUBLIC_ORIGIN:-}" =~ ^https://[^/[:space:]]+$ ]]; then
  echo "Set WHISPERER_PUBLIC_ORIGIN to the public HTTPS origin without a trailing slash." >&2
  exit 1
fi

python -m uvicorn whisperer.api:app --host 127.0.0.1 --port 8000 --workers 1 --limit-concurrency 32 &
backend_pid=$!
node /app/frontend/node_modules/next/dist/bin/next start /app/frontend --hostname 0.0.0.0 --port "$PORT" &
frontend_pid=$!

trap 'kill "$backend_pid" "$frontend_pid" 2>/dev/null || true' EXIT
trap 'exit 0' INT TERM
wait -n "$backend_pid" "$frontend_pid"
