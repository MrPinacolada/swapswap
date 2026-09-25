"""Признаки товаров Shop: разовые операции (план ленты 25.09, Ф3; license 25.09 п. 4).

    python -m app.scripts.shop_features coverage
    python -m app.scripts.shop_features backfill-feed          # признаки фида всем магазинам
    python -m app.scripts.shop_features purge-store admitad_x  # снос производных нейронки

`backfill-feed` делает то же, что ночное снятие (`refresh_store_feed`), не дожидаясь ночи: сразу
после выката запасной путь цвета работает на всём каталоге. Платных вызовов нет.

`purge-store` — ответ на претензию сети или магазина (license 25.09 п. 4, срок — сутки): стирает
порядок кадров, рамки, Sonnet-атрибуты и кэш по картинкам этого магазина и ставит
`shop_stores.ai_processing_disabled`, после чего ни один из трёх видов запросов этот магазин не
берёт. Снять флаг — только руками (`UPDATE shop_stores SET ai_processing_disabled = false …`).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.shop import ShopStore
from app.services import shop_features


async def backfill_feed(sm: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    out: dict[str, int] = {}
    async with sm() as session:
        stores = list(await session.scalars(select(ShopStore).where(ShopStore.enabled.is_(True))))
    for store in stores:
        async with sm() as session, session.begin():
            out[store.connector_key] = await shop_features.refresh_store_feed(session, store.id)
    return out


async def purge(sm: async_sessionmaker[AsyncSession], connector_key: str) -> dict[str, int]:
    async with sm() as session, session.begin():
        return await shop_features.purge_store_derived(session, connector_key)


async def coverage(sm: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
    async with sm() as session:
        stores = list(await session.scalars(select(ShopStore)))
        out: dict[str, Any] = {"all": await shop_features.coverage(session)}
        for store in stores:
            out[store.connector_key] = await shop_features.coverage(session, store_ids=[store.id])
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Признаки товаров Shop (план ленты 25.09, Ф3)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("coverage", help="доля активного каталога с цветом по источникам")
    sub.add_parser("backfill-feed", help="признаки фида всем включённым магазинам")
    purge_p = sub.add_parser("purge-store", help="снос производных нейронки по магазину")
    purge_p.add_argument("connector_key")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    from app.core.db import SessionFactory

    if args.cmd == "coverage":
        result: Any = asyncio.run(coverage(SessionFactory))
    elif args.cmd == "backfill-feed":
        result = asyncio.run(backfill_feed(SessionFactory))
    else:
        result = asyncio.run(purge(SessionFactory, args.connector_key))
    print(json.dumps(result, ensure_ascii=False, indent=2))  # noqa: T201


if __name__ == "__main__":
    main()
