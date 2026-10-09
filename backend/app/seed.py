"""Seed reference data: `python -m app.seed` (idempotent)."""

from __future__ import annotations

import asyncio

from app.core.db import SessionFactory
from app.services.category_service import seed_categories
from app.services.fashion.seed import seed_phrases


async def _main() -> None:
    async with SessionFactory() as session, session.begin():
        count = await seed_categories(session)
        # §17 (D-181): словарь фраз моды v1 — только недостающие, правки CRM не трогает.
        phrases = await seed_phrases(session)
    print(f"seeded {count} categories, {phrases} fashion phrases")  # noqa: T201 — CLI script


if __name__ == "__main__":
    asyncio.run(_main())
