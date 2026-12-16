ARG PYTHON_BASE
FROM ghcr.io/astral-sh/uv:0.10.12@sha256:72ab0aeb448090480ccabb99fb5f52b0dc3c71923bffb5e2e26517a1c27b7fec AS uv-bin
FROM ${PYTHON_BASE} AS python-base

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
# Same Alpine 3.24 fixed package versions verified by the Web scan.
RUN apk add --no-cache --upgrade \
    busybox=1.37.0-r32 ssl_client=1.37.0-r32 \
    libcrypto3=3.5.10-r0 libssl3=3.5.10-r0
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=build /app /app
# Code and virtualenv remain root-owned and read-only for the runtime user.
RUN addgroup -g 10001 appuser && \
    adduser -D -u 10001 -G appuser appuser && \
    chmod -R a+rX,go-w /app
USER appuser
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "evidenceos.presentation.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--log-config", "/app/logging.json"]
