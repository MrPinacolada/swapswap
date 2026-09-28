"""База симуляции из выгрузки каталога (`app/scripts/shop_catalog_export.py`) и товары глазами
персоны.

`load_archive` пересоздаёт базу симуляции (по умолчанию `swap_sim`), накатывает схему Alembic,
заливает CSV выгрузки и сдвигает время каталога на «сейчас»: свежесть в скоре считается от
`first_seen_at`, и выгрузка трёхдневной давности иначе состарила бы весь каталог на три дня.

Людей в выгрузке нет — синтетические появятся в `harness`. На прод и на дев-базу `swap`
симуляция не пишет ничего.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import asyncpg

from .model import ItemView, Position

BACKEND = Path(__file__).resolve().parents[2]
TABLES: tuple[str, ...] = (
    "categories",
    "shop_stores",
    "shop_products",
    "shop_skus",
    "shop_product_features",
)

# Цвет из названия — то, что человек видит на фото, когда ни Sonnet, ни фид цвета не дали.
_TITLE_COLORS: tuple[tuple[str, str], ...] = (
    ("черн", "BLACK"),
    ("чёрн", "BLACK"),
    ("серебр", "METALLIC"),
    ("золот", "METALLIC"),
    ("бел", "WHITE"),
    ("молочн", "WHITE"),
    ("сер", "GREY"),
    ("беж", "BEIGE"),
    ("песочн", "BEIGE"),
    ("коричн", "BROWN"),
    ("шоколад", "BROWN"),
    ("красн", "RED"),
    ("бордо", "RED"),
    ("розов", "PINK"),
    ("оранж", "ORANGE"),
    ("желт", "YELLOW"),
    ("жёлт", "YELLOW"),
    ("зелен", "GREEN"),
    ("зелён", "GREEN"),
    ("хаки", "GREEN"),
    ("голуб", "LIGHT_BLUE"),
    ("син", "BLUE"),
    ("фиолет", "PURPLE"),
    ("сирен", "PURPLE"),
    ("лилов", "PURPLE"),
)
_TITLE_GENDER: tuple[tuple[str, str], ...] = (
    ("для девоч", "GIRL"),
    ("девичь", "GIRL"),
    ("для мальч", "BOY"),
    ("мальчиков", "BOY"),
)


def raw_dsn(url: str) -> str:
    return re.sub(r"^postgresql\+asyncpg://", "postgresql://", url)


def _admin_dsn(url: str) -> tuple[str, str]:
    """(DSN служебной базы `postgres`, имя базы симуляции)."""
    dsn = raw_dsn(url)
    head, _, name = dsn.rpartition("/")
    return f"{head}/postgres", name.split("?")[0]


async def _recreate(url: str) -> None:
    admin, name = _admin_dsn(url)
    if name in {"swap", "swap_test"} or not name.startswith("swap_sim"):
        raise SystemExit(f"база симуляции обязана называться swap_sim*, а не {name!r}")
    conn = await asyncpg.connect(admin)
    try:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = $1 AND pid <> pg_backend_pid()",
            name,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}"')
        await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()


def _migrate(url: str) -> str:
    env = {**os.environ, "DATABASE_URL": url}
    subprocess.run(  # noqa: S603 — фиксированная команда, без ввода
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        check=True,
        capture_output=True,
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", "heads"],
        cwd=BACKEND,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.split()[0] if out.stdout.split() else ""


def _unpack(archive: Path, tmp: str, workdir: Path) -> dict[str, Any]:
    """Распаковать выгрузку; манифест и настройки — в `workdir` (прогон читает оттуда флаги и
    веса ленты)."""
    workdir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(tmp, filter="data")
    src = Path(tmp)
    manifest: dict[str, Any] = json.loads((src / "manifest.json").read_text())
    (workdir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    (workdir / "settings.json").write_text((src / "settings.json").read_text())
    return manifest


async def load_archive(archive: Path, *, url: str, workdir: Path) -> dict[str, Any]:
    """Пересоздать базу симуляции и залить в неё каталог."""
    with tempfile.TemporaryDirectory() as tmp:
        manifest = _unpack(archive, tmp, workdir)
        src = Path(tmp)

        await _recreate(url)
        head = _migrate(url)
        if manifest.get("alembic_revision") and manifest["alembic_revision"] != head:
            print(  # noqa: T201
                f"⚠ ревизия выгрузки {manifest['alembic_revision']} ≠ локальной {head}: "
                "колонки сверяются по заголовкам CSV"
            )
        conn = await asyncpg.connect(raw_dsn(url))
        try:
            async with conn.transaction():
                await conn.execute(f"TRUNCATE {', '.join(TABLES)} CASCADE")
                for table in TABLES:
                    path = src / f"{table}.csv"
                    with path.open() as fh:
                        header = fh.readline().strip().split(",")
                    await conn.copy_to_table(
                        table, source=str(path), columns=header, format="csv", header=True
                    )
                    if "id" in header:
                        await conn.execute(
                            f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "  # noqa: S608
                            f"(SELECT coalesce(max(id), 1) FROM {table}))"
                        )
                # Время каталога — на «сейчас»: свежесть и срок годности фида как в момент выгрузки.
                exported = datetime.fromisoformat(manifest["exported_at"])
                delta = datetime.now(UTC) - exported
                for table in TABLES:
                    cols = await conn.fetch(
                        "SELECT column_name FROM information_schema.columns WHERE "
                        "table_schema='public' AND table_name=$1 AND "
                        "data_type='timestamp with time zone'",
                        table,
                    )
                    sets = ", ".join(
                        f'"{c["column_name"]}" = "{c["column_name"]}" + $1' for c in cols
                    )
                    if sets:
                        await conn.execute(f"UPDATE {table} SET {sets}", delta)  # noqa: S608
            counts = {t: await conn.fetchval(f"SELECT count(*) FROM {t}") for t in TABLES}  # noqa: S608
        finally:
            await conn.close()
    return {"alembic": head, "exported_at": manifest["exported_at"], "rows": counts}


def _perceived_colors(
    primary: str | None, secondary: str | None, feed: str | None, text: str
) -> tuple[str, ...]:
    out: list[str] = []
    if primary and primary != "MULTI":
        out.append(primary)
    elif primary == "MULTI":
        out.append("MULTI")
    elif feed:
        out.append(feed)
    else:
        for stem, fam in _TITLE_COLORS:
            if stem in text:
                out.append(fam)
                break
    if secondary and secondary not in out:
        out.append(secondary)
    return tuple(out)


def _perceived_gender(sonnet: str | None, feed: str | None, text: str) -> str | None:
    if sonnet in {"GIRL", "BOY", "UNISEX"}:
        return sonnet
    if feed in {"GIRL", "BOY", "UNISEX"}:
        return feed
    for stem, g in _TITLE_GENDER:
        if stem in text:
            return g
    return None


async def load_items(session: Any, position: Position) -> list[ItemView]:
    """Все товары, видимые в ленте `position` (то же правило видимости, что у ленты), глазами
    человека: цвет по фото при любой уверенности, бренд, слова из названия и описания."""
    from sqlalchemy import select

    from app.models.category import Category
    from app.models.shop import ShopProduct, ShopStore
    from app.models.shop_product_features import ShopProductFeatures
    from app.services import shop_service

    rows = (
        await session.execute(
            select(ShopProduct, ShopStore.connector_key, Category.group_key, ShopProductFeatures)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .outerjoin(Category, Category.key == ShopProduct.category_key)
            .outerjoin(ShopProductFeatures, ShopProductFeatures.product_id == ShopProduct.id)
            .where(*shop_service._visible_where(position))
        )
    ).all()
    out: list[ItemView] = []
    for prod, store, group, f in rows:
        text = f"{prod.title} {prod.description or ''}".lower()
        out.append(
            ItemView(
                id=int(prod.id),
                store=str(store),
                vendor=prod.vendor,
                atom=prod.category_key,
                group=group,
                price=int(prod.price),
                colors=_perceived_colors(
                    f.color_primary if f else None,
                    f.color_secondary if f else None,
                    f.feed_color if f else None,
                    text,
                ),
                print=f.print if f else None,
                styles=tuple(f.style_tags or ()) if f else (),
                silhouette=f.silhouette if f else None,
                fit=f.fit if f else None,
                length=f.length if f else None,
                material=f.material_look if f else None,
                kid_gender=_perceived_gender(
                    f.kids_gender if f else None, f.feed_gender if f else None, text
                ),
                sizes=frozenset(prod.sizes_in_stock or ()),
                sizes_known=prod.sizes_in_stock is not None,
                pictures=len(prod.pictures or []),
                text=text,
            )
        )
    return out
