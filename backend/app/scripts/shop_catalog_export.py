"""Выгрузка каталога Shop для офлайн-симуляции ленты (владелец 28.09, 50 синтетических людей).

    python -m app.scripts.shop_catalog_export                 # выгрузить и положить в S3
    python -m app.scripts.shop_catalog_export --local out.tgz # только файл, без S3
    python -m app.scripts.shop_catalog_export --delete KEY    # убрать выгрузку из S3

Симуляции нужен каталог ровно таким, каким его видит прод-лента: товары, размеры в наличии,
признаки Sonnet (цвет, принт, стиль, силуэт — на деве их нет вовсе) и настройки ленты. Людей
выгрузка не касается: ни пользователей, ни сердец, ни журнала решений. Единственная ссылка на
человека в этих таблицах — кто выпустил магазин в ленту (`shop_stores.ready_for_feed_by`), она
выгружается пустой.

В архиве: CSV по таблице (`COPY … WITH CSV HEADER`), `manifest.json` с ревизией Alembic, временем
выгрузки по часам базы, числом строк и колонками, и `settings.json` — флаги и веса `feed_*` /
`shop_*` (только числа, флаги и режимы; адреса, ключи и токены сюда не попадают).

Файл ложится в ПРИВАТНЫЙ бакет под `exports/`, наружу — подписанная ссылка на `--ttl-hours`.
Скачали — удалите: `--delete KEY`.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import re
import tarfile
import tempfile
import typing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings

# Порядок = порядок загрузки (родитель раньше ссылок на него).
TABLES: tuple[str, ...] = (
    "categories",
    "shop_stores",
    "shop_products",
    "shop_skus",
    "shop_product_features",
)
# Колонки со ссылкой на пользователя: выгружаются NULL. Полноту держит
# `test_shop_catalog_export.py` по метаданным моделей.
NULL_COLUMNS: dict[str, frozenset[str]] = {
    "shop_stores": frozenset({"ready_for_feed_by"}),
}
EXPORT_PREFIX = "exports/"
_SETTING_PREFIXES = ("feed_", "shop_")
_SENSITIVE = re.compile(r"endpoint|url|secret|token|key|password|dsn", re.IGNORECASE)


def settings_snapshot(s: Settings) -> dict[str, Any]:
    """Флаги, веса и режимы ленты: bool / int / float / Literal. Строки — только безобидные
    (списки коннекторов, модель), и никогда поле с адресом или ключом в имени."""
    out: dict[str, Any] = {}
    for name, field in type(s).model_fields.items():
        if not name.startswith(_SETTING_PREFIXES) or _SENSITIVE.search(name):
            continue
        value = getattr(s, name)
        literal = typing.get_origin(field.annotation) is typing.Literal
        if isinstance(value, bool | int | float) or literal or isinstance(value, str):
            out[name] = value
    return out


async def _columns(conn: Any, table: str) -> list[str]:
    rows = await conn.fetch(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = $1 ORDER BY ordinal_position",
        table,
    )
    return [str(r["column_name"]) for r in rows]


async def dump(engine: AsyncEngine, s: Settings, out_dir: Path) -> dict[str, Any]:
    """CSV по каждой таблице в `out_dir` + манифест. Одна транзакция REPEATABLE READ: товары и
    их размеры из одного снимка, а не из двух моментов снятия фида."""
    manifest: dict[str, Any] = {"tables": {}}
    async with engine.connect() as sa_conn:
        sa_conn = await sa_conn.execution_options(
            isolation_level="REPEATABLE READ", postgresql_readonly=True
        )
        # Первый запрос открывает транзакцию с этими опциями; дальше — сырой asyncpg ради COPY,
        # на том же соединении и в той же транзакции.
        await sa_conn.execute(text("SELECT 1"))
        raw = await sa_conn.get_raw_connection()
        conn = raw.driver_connection
        if conn is None:
            raise RuntimeError("нет соединения asyncpg")
        manifest["exported_at"] = (await conn.fetchval("SELECT now()")).isoformat()
        # Импорт сверяет схему по ревизии. Тестовая база собрана без Alembic — там её нет.
        manifest["alembic_revision"] = (
            await conn.fetchval("SELECT version_num FROM alembic_version LIMIT 1")
            if await conn.fetchval("SELECT to_regclass('alembic_version') IS NOT NULL")
            else None
        )
        for table in TABLES:
            cols = await _columns(conn, table)
            nulls = NULL_COLUMNS.get(table, frozenset())
            select_list = ", ".join(f"NULL AS {c}" if c in nulls else f'"{c}"' for c in cols)
            path = out_dir / f"{table}.csv"
            await conn.copy_from_query(
                f"SELECT {select_list} FROM {table} ORDER BY 1",  # noqa: S608 — имена из TABLES
                output=str(path),
                format="csv",
                header=True,
            )
            count = await conn.fetchval(f"SELECT count(*) FROM {table}")  # noqa: S608
            manifest["tables"][table] = {"rows": int(count), "columns": cols}
        await sa_conn.rollback()
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    (out_dir / "settings.json").write_text(
        json.dumps(settings_snapshot(s), ensure_ascii=False, indent=2, sort_keys=True)
    )
    return manifest


def pack(src: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for f in sorted(src.iterdir()):
            tar.add(f, arcname=f.name)
    return buf.getvalue()


async def export(engine: AsyncEngine, s: Settings) -> tuple[bytes, dict[str, Any]]:
    with tempfile.TemporaryDirectory() as tmp:
        manifest = await dump(engine, s, Path(tmp))
        return pack(Path(tmp)), manifest


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    from app.core.config import get_settings
    from app.core.db import engine
    from app.services.storage import make_storage

    settings = get_settings()
    if args.delete:
        if not args.delete.startswith(EXPORT_PREFIX):
            raise SystemExit(f"удаляю только выгрузки ({EXPORT_PREFIX}…)")
        await make_storage(settings).delete(args.delete)
        return {"deleted": args.delete}

    try:
        data, manifest = await export(engine, settings)
    finally:
        await engine.dispose()
    result: dict[str, Any] = {
        "alembic_revision": manifest["alembic_revision"],
        "exported_at": manifest["exported_at"],
        "rows": {t: m["rows"] for t, m in manifest["tables"].items()},
        "size_mb": round(len(data) / 1_048_576, 1),
    }
    if args.local:
        args.local.write_bytes(data)
        result["file"] = str(args.local)
        return result
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    key = f"{EXPORT_PREFIX}shop-catalog-{stamp}.tar.gz"
    storage = make_storage(
        settings.model_copy(update={"presigned_url_ttl_sec": args.ttl_hours * 3600})
    )
    await storage.put(key, data, "application/gzip")
    result["key"] = key
    result["url"] = storage.url(key)
    result["delete"] = f"python -m app.scripts.shop_catalog_export --delete {key}"
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Выгрузка каталога Shop для симуляции ленты")
    parser.add_argument("--local", type=Path, help="записать архив сюда и не трогать S3")
    parser.add_argument("--ttl-hours", type=int, default=6, help="срок подписанной ссылки")
    parser.add_argument("--delete", metavar="KEY", help="удалить выгрузку из S3 и выйти")
    result = asyncio.run(_run(parser.parse_args()))
    print(json.dumps(result, ensure_ascii=False, indent=2))  # noqa: T201


if __name__ == "__main__":
    main()
