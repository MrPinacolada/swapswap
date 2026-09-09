# Multi-stage: deps (uv) → slim runtime. Same image runs API and ARQ worker (command differs).
FROM python:3.12-slim AS deps
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml ./
# uv.lock is committed in CI; fall back to a fresh resolve if absent.
COPY uv.lock* ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --no-dev --no-install-project

FROM python:3.12-slim AS runtime
RUN useradd --create-home --uid 10001 app
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=deps /app/.venv /app/.venv
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
# ВРЕМЕННО (2026-08-19): разовый замер гардероба, шаг 4 плана. Прод-БД наружу не смотрит, снять
# числа можно только изнутри контейнера. Удалить эту строку вместе с backend/scripts/ сразу после
# прогона — образу постоянно возить одноразовый скрипт незачем.
COPY scripts ./scripts
COPY docker/start-api.sh ./start-api.sh
USER app
EXPOSE 8000
# API. Coolify/Traefik fronts this container (never published to the host) → trust its
# X-Forwarded-For so per-IP rate-limit + TRUST_PROXY_HEADERS see the real client, not the proxy.
# --forwarded-allow-ips=* is safe here: only the edge proxy can reach :8000. NB: no HEALTHCHECK in
# the image on purpose — the worker runs this SAME image (CMD overridden to
# `python -m app.workers.run` — две очереди ARQ в одном процессе, D-142) and has no HTTP port;
# per-service health lives in
# Coolify (API → GET /health) / docker-compose instead.
# Старт через start-api.sh: alembic + seed ИЗ ЭТОГО образа перед сервером (Coolify pre-deploy
# бежит в старом контейнере и новых миграций не видит — инцидент 2026-07-15).
CMD ["sh", "./start-api.sh"]
