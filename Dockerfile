# Chef production image: builds the frontend, then runs FastAPI (which serves it).
# Build:  docker build -t chef .
# Never bake secrets into the image; pass them at runtime (see DEPLOYMENT.md).

FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# frontend/.env is excluded by .dockerignore; the built app talks to its own origin.
RUN npm run build

FROM python:3.11-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    CHEF_ENV=production CHEF_WORKSPACES_DIR=/data/workspaces
# Node is used by the Validator for `node --check` syntax checks of generated JavaScript.
RUN apt-get update && apt-get install -y --no-install-recommends nodejs && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 chef && mkdir -p /data/workspaces && chown -R chef /data
WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt
COPY agent/ agent/
COPY app/ app/
COPY migrations/ migrations/
COPY alembic.ini server.py main.py chef_admin.py ./
COPY deploy/entrypoint.sh /entrypoint.sh
COPY --from=web /web/dist frontend/dist
RUN chmod 0755 /entrypoint.sh
USER chef
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status==200 else 1)"
ENTRYPOINT ["/entrypoint.sh"]
