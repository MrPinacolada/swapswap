"""Alembic async env. URL + metadata come from the app (single source of truth)."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.core.config import get_settings
from app.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", get_settings().database_url)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


# Сколько миграция ждёт БЛОКИРОВКУ, прежде чем упасть. Не производительность — доступность.
#
# `ALTER TABLE items ...` берёт ACCESS EXCLUSIVE и встаёт в очередь за любым уже идущим чтением
# `items` (самая горячая таблица продукта — лента). Пока DDL ждёт, за ним встают ВСЕ последующие
# запросы к таблице, включая короткие: очередь блокировок в Postgres не обгоняется. Без таймаута
# это ожидание не ограничено ничем.
#
# А `docker/start-api.sh` идёт под `set -e`, поэтому упёршаяся миграция роняет контейнер, и Coolify
# уходит в краш-петлю БЕЗ API. Падение по таймауту лечится повторным деплоем в спокойную минуту;
# приложение, которое не поднимается, не лечится ничем.
_LOCK_TIMEOUT = "3s"
# Потолок на САМУ команду, отдельно от ожидания блокировки: страховка от миграции, которая лок
# ВЗЯЛА и держит его, переписывая большую таблицу. Намеренно щедрый — он не должен срабатывать на
# здоровой миграции, иначе мы своими руками сделаем ту самую краш-петлю, от которой защищаемся.
# Долгой ревизии (бэкфилл, CREATE INDEX на выросшей таблице) поднимать его СЕБЕ, своей строкой:
# `op.execute("SET statement_timeout = '30min'")` — область действия сессия, дальше не течёт.
_STATEMENT_TIMEOUT = "5min"


def _do_run_migrations(connection: Connection) -> None:
    # SET (не SET LOCAL) — уровень СЕССИИ: ревизии бегут в своих транзакциях, и SET LOCAL здесь
    # умер бы раньше первой из них. Значение сессии переживает commit, поэтому...
    connection.execute(text(f"SET lock_timeout = '{_LOCK_TIMEOUT}'"))
    connection.execute(text(f"SET statement_timeout = '{_STATEMENT_TIMEOUT}'"))
    # ...закрываем транзакцию, которую SQLAlchemy 2.0 автоматически открыл под этими SET.
    # Без коммита `context.begin_transaction()` ниже упал бы на «transaction already begun»
    # (тот же приём, что в рецепте alembic про search_path).
    connection.commit()
    # `transaction_per_migration`: каждая ревизия — своя транзакция (HR5 2026-10-19, P-1). Без
    # него все ожидающие ревизии шли ОДНОЙ транзакцией, вопреки комментарию выше: упавшая пятая
    # откатывала четыре удачные, и повторный деплой начинал цепочку заново под тем же локом.
    # Волна 0 SWAP 2.0 кладёт двенадцать ревизий разом — тем более важно.
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    connectable = async_engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(_do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
