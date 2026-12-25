# syntax=docker/dockerfile:1
#
# TenantMind backend image: the FastAPI API, the Celery worker, the migration
# job and the stale-upload reconciler all run from this one image with
# different commands (see deploy/docker-compose.yml).
#
# Builds on amd64 and arm64 (Oracle Ampere A1). Every dependency in
# requirements.txt ships wheels for both, so no compiler is needed.
#
#   docker build -t tenantmind-backend ./backend
#   docker build --build-arg INSTALL_RERANK=true -t tenantmind-backend ./backend
#
# INSTALL_RERANK=true also installs requirements-rerank.txt (CPU PyTorch and
# sentence-transformers, about 1 GB more), which turns cross-encoder reranking
# on. Leave it off unless you want reranking; retrieval works without it.

FROM python:3.12-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# ---- dependencies, in a virtualenv copied into the final stage -------------
FROM base AS deps
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY requirements.txt requirements-rerank.txt /tmp/requirements/
ARG INSTALL_RERANK=false
RUN pip install -r /tmp/requirements/requirements.txt \
 && if [ "$INSTALL_RERANK" = "true" ]; then \
        pip install -r /tmp/requirements/requirements-rerank.txt; \
    fi

# ---- runtime ----------------------------------------------------------------
FROM base AS runtime
RUN groupadd --system --gid 10001 tenantmind \
 && useradd --system --uid 10001 --gid tenantmind --home-dir /srv --no-create-home tenantmind
COPY --from=deps /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH

# The settings module treats the parent of backend/ as the project root, so
# the code lives at /srv/backend. No .env file is copied: in a container every
# setting comes from the environment.
WORKDIR /srv/backend
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

# Uploaded files. The API writes here and the worker reads the same files, so
# both containers mount one shared volume at this path.
RUN mkdir -p /data/storage && chown tenantmind:tenantmind /data/storage
ENV APP_ENV=production \
    STORAGE_ROOT=/data/storage

USER tenantmind
EXPOSE 8000

# --no-proxy-headers: the API works out the client address itself, from
# X-Forwarded-For sent by the proxies listed in LOGIN_TRUSTED_PROXIES, so
# uvicorn must not rewrite the peer address first. WEB_CONCURRENCY sets the
# number of uvicorn worker processes (default 1).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
