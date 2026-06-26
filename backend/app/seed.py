"""Seed reference data: `python -m app.seed` (idempotent)."""

from __future__ import annotations

import asyncio

from app.core.db import SessionFactory
from app.services.category_service import seed_categories


async def _main() -> None:
    async with SessionFactory() as session, session.begin():
        count = await seed_categories(session)
    print(f"seeded {count} categories")  # noqa: T201 — CLI script


if __name__ == "__main__":
    asyncio.run(_main())
