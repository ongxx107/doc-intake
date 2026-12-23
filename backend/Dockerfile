# syntax=docker/dockerfile:1

FROM python:3.13-slim AS base

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/

# The virtual environment lives outside /app so that a source bind mount in
# development cannot shadow it.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Both targets run as this unprivileged user, so the upload and model volumes
# can be shared between a development and a production container.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /data /models \
    && chown -R app:app /data /models

WORKDIR /app

# Dependencies first: this layer is rebuilt only when the lockfile changes.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev


FROM base AS dev

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen
USER app

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn docintake.main:app --host 0.0.0.0 --port 8000"]


FROM base AS prod

COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

USER app

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn docintake.main:app --host 0.0.0.0 --port 8000"]
