#!/bin/sh
# Старт API-контейнера: миграции + сид ПЕРЕД сервером, из ЭТОГО ЖЕ образа.
# Урок 2026-07-15: Coolify Pre-deployment command выполняется в СТАРОМ контейнере (там нет новых
# файлов миграций) → код уехал вперёд базы, login лёг 500-кой (users.tryon_used отсутствовала).
# Здесь код и миграции атомарно одной версии. Alembic идемпотентен; seed — идемпотентный upsert.
# Worker (Dockerfile.worker) миграции НЕ гоняет — единственный мигратор = API (нет гонки).
set -e

alembic upgrade head
python -m app.seed

exec uvicorn app.main:app --host 0.0.0.0 --port 8000 \
  --proxy-headers --forwarded-allow-ips '*'
