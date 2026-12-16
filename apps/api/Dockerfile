FROM ghcr.io/astral-sh/uv:0.10.12@sha256:72ab0aeb448090480ccabb99fb5f52b0dc3c71923bffb5e2e26517a1c27b7fec AS uv-bin
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS python-base

FROM python-base AS build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_DEV=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=uv-bin /uv /uvx /usr/local/bin/
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./alembic.ini
COPY logging.json ./logging.json
RUN uv sync --locked --no-dev --no-editable

# Reuse the exact Python base and virtualenv path, without copying uv/uvx.
FROM python-base AS runtime
# Explicit security patch versions reported by Trivy (Debian 13).
# A missing/superseded version fails the build; review updates rather than
# falling back to an unpinned package upgrade.
RUN apt-get update && \
    apt-get install -y --no-install-recommends --only-upgrade \
      libc-bin=2.41-12+deb13u6 libc6=2.41-12+deb13u6 \
      libssl3t64=3.5.10-1~deb13u1 openssl=3.5.10-1~deb13u1 \
      openssl-provider-legacy=3.5.10-1~deb13u1 \
      libzstd1=1.5.7+dfsg-1+deb13u1 \
      login.defs=1:4.17.5-0+deb13u1 passwd=1:4.17.5-0+deb13u1 && \
    rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=build /app /app
# Code and virtualenv remain root-owned and read-only for the runtime user.
RUN useradd --uid 10001 --create-home appuser && \
    chmod -R a+rX,go-w /app
USER appuser
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "evidenceos.presentation.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--log-config", "/app/logging.json"]
