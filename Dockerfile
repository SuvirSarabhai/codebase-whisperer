FROM node:22-bookworm-slim AS web
WORKDIR /app/frontend
RUN corepack enable
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

FROM python:3.11-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home whisperer \
    && install -d -o whisperer -g whisperer /data/workspaces
WORKDIR /app
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY --from=web --chown=whisperer:whisperer /app/frontend /app/frontend
COPY backend/ /app/backend/
RUN python -c 'import tomllib; spec = tomllib.load(open("/app/backend/pyproject.toml", "rb")); print("\n".join(item for item in spec["project"]["dependencies"] if item.split("==")[0] not in {"chromadb", "sentence-transformers", "torch"}))' > /tmp/public-requirements.txt \
    && pip install --no-cache-dir -r /tmp/public-requirements.txt \
    && rm /tmp/public-requirements.txt
COPY scripts/start-public.sh /app/scripts/start-public.sh
ENV WHISPERER_PUBLIC_MODE=1 \
    WHISPERER_GUEST_ROOT=/data/workspaces \
    PYTHONPATH=/app/backend \
    PORT=3000
USER whisperer
EXPOSE 3000
CMD ["bash", "/app/scripts/start-public.sh"]
