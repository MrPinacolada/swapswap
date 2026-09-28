"""Снос пред-размытых полос карточек Shop (владелец 28.09, редизайн карточки).

    python -m app.scripts.shop_drop_bands            # сухой прогон: сколько полос и у кого
    python -m app.scripts.shop_drop_bands --apply    # убрать из базы и удалить из S3

Стекла под подписью на карточке больше нет, и `shop/<store>/<product>/<digest>-band.png`,
которые воркер `shop_media` писал на каждый кадр, никто не читает. Генерацию выключает
`shop_media_bands` (по умолчанию false); этот скрипт убирает то, что уже накоплено.

Порядок внутри пачки: сначала база (из записей кадров уходят `band_key`/`band_h`, у карточки
`picture_blur` = NULL), потом файлы. Наоборот нельзя: удалённый файл при живой ссылке — битая
картинка у клиента со старым бандлом, а ссылка без файла после этого порядка невозможна. Если
удаление файла упадёт, он останется сиротой, и его подберёт уборка сирот (`shop_media_orphans`).

Клиенты со старым бандлом, где полоса ещё рисуется, без `band_url` сами переходят на блюр кадра
на устройстве (`glassBandMode` → blur): вид почти тот же, падений нет.

Запускать ПОСЛЕ деплоя backend и worker с `shop_media_bands = false`: иначе воркер, дописывая
новые кадры, снова положит полосы. `--apply` при включённом флаге откажется работать.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.shop import ShopProduct
from app.services.storage import StorageProvider, is_missing_object

_log = logging.getLogger("swap.shop.drop_bands")

BATCH_PRODUCTS = 200
DELETE_CONCURRENCY = 16

_IDS_SQL = text(
    """
    SELECT p.id FROM shop_products p
     WHERE p.picture_blur IS NOT NULL
        OR EXISTS (SELECT 1 FROM jsonb_array_elements(p.pictures) e
                    WHERE jsonb_typeof(e) = 'object' AND e ? 'band_key')
     ORDER BY p.id
    """
)
_COUNT_SQL = text(
    """
    SELECT count(*) FROM shop_products p, jsonb_array_elements(p.pictures) e
     WHERE jsonb_typeof(e) = 'object' AND e ? 'band_key'
    """
)


def strip_bands(pictures: list[Any] | None) -> tuple[list[Any], list[str]]:
    """Записи кадров без `band_key`/`band_h` и сами ключи полос (в порядке кадров)."""
    out: list[Any] = []
    keys: list[str] = []
    for entry in pictures or []:
        if isinstance(entry, dict) and ("band_key" in entry or "band_h" in entry):
            key = entry.get("band_key")
            if key:
                keys.append(str(key))
            entry = {k: v for k, v in entry.items() if k not in ("band_key", "band_h")}
        out.append(entry)
    return out, keys


async def _delete(storage: StorageProvider, keys: list[str], stats: dict[str, int]) -> None:
    sem = asyncio.Semaphore(DELETE_CONCURRENCY)

    async def one(key: str) -> None:
        async with sem:
            try:
                await storage.delete(key)
                stats["files_deleted"] += 1
            except Exception as exc:  # noqa: BLE001 — один файл не должен ронять пачку
                if is_missing_object(exc):
                    stats["files_missing"] += 1
                else:
                    stats["files_failed"] += 1
                    _log.warning("drop bands: delete failed (%s)", type(exc).__name__)

    await asyncio.gather(*(one(k) for k in keys))


async def run(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    *,
    apply: bool,
    batch: int = BATCH_PRODUCTS,
) -> dict[str, int]:
    stats = {
        "products": 0,
        "bands": 0,
        "products_updated": 0,
        "files_deleted": 0,
        "files_missing": 0,
        "files_failed": 0,
    }
    async with sm() as session:
        ids = [int(i) for i in (await session.execute(_IDS_SQL)).scalars().all()]
        stats["products"] = len(ids)
        stats["bands"] = int(await session.scalar(_COUNT_SQL) or 0)
    if not apply:
        return stats

    for start in range(0, len(ids), batch):
        chunk = ids[start : start + batch]
        keys: list[str] = []
        async with sm() as session, session.begin():
            rows = await session.scalars(
                select(ShopProduct).where(ShopProduct.id.in_(chunk)).with_for_update()
            )
            for product in rows:
                pictures, band_keys = strip_bands(product.pictures)
                keys.extend(band_keys)
                if product.picture_blur:
                    keys.append(product.picture_blur)
                product.pictures = pictures
                product.picture_blur = None
                stats["products_updated"] += 1
        # Файлы — только после коммита: ссылок на них в базе уже нет.
        await _delete(storage, sorted(set(keys)), stats)
        _log.info(
            "drop bands: %d/%d products, files deleted=%d missing=%d failed=%d",
            min(start + batch, len(ids)),
            len(ids),
            stats["files_deleted"],
            stats["files_missing"],
            stats["files_failed"],
        )
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Снос пред-размытых полос карточек Shop (28.09)")
    parser.add_argument("--apply", action="store_true", help="удалить (без флага — сухой прогон)")
    parser.add_argument("--batch", type=int, default=BATCH_PRODUCTS, help="карточек в пачке")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    from app.core.config import get_settings
    from app.core.db import SessionFactory
    from app.services.storage import make_storage

    settings = get_settings()
    if args.apply and settings.shop_media_bands:
        raise SystemExit(
            "shop_media_bands = true: воркер снова положит полосы. Выкатите backend и worker "
            "с выключенным флагом и запустите ещё раз."
        )
    result = asyncio.run(
        run(SessionFactory, make_storage(settings), apply=args.apply, batch=args.batch)
    )
    result_out: dict[str, Any] = {"mode": "apply" if args.apply else "dry-run", **result}
    print(json.dumps(result_out, ensure_ascii=False, indent=2))  # noqa: T201


if __name__ == "__main__":
    main()
