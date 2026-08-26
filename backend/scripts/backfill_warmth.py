#!/usr/bin/env python3
"""Бэкфилл `wardrobe_items.warmth` для вещей, заведённых до D-118.

**Это платно и его запускает владелец, не агент.** Один вызов Claude Haiku на вещь — ровно тот же
вызов, который для новых вещей происходит попутно при добавлении. Здесь он делается задним числом,
и поэтому его цену видно отдельной строкой. Скрипт ничего не считает нужным сам: без `--apply` он
только показывает, сколько вещей и вызовов получится.

**Бэкфилл НЕ обязателен, и это важно.** Вещь без утепления считается погодной шкалой по кривой
своей ГРУППЫ — ровно как считалась до D-118 (`weather_score._warmth_delta` возвращает ноль).
Ничего не сломано; шкаф просто менее точен. Поэтому разумный порядок — сначала посмотреть, сколько
вещей вообще затронуто, и решить, стоит ли оно вызовов.

Два ограничения, которые не обойти и которые скрипт соблюдает молча:

- **Трансграничное согласие.** Фото уходит за рубеж, значит берутся только вещи тех, у кого
  `trans_border_consent` стоит. Остальные пропускаются — не «позже», а никогда, пока согласия нет.
- **Не перезаписывает.** Обрабатываются только вещи с `warmth IS NULL`. Повторный запуск после
  обрыва доберёт остаток и не заплатит второй раз за то, что уже размечено.

    python scripts/backfill_warmth.py                 # посчитать, ничего не тратя
    python scripts/backfill_warmth.py --apply --limit 50
    python scripts/backfill_warmth.py --apply         # всё, что осталось

Запускать с тем же набором env, с каким поднимается backend: провайдер, ключи и хранилище берутся
из `get_settings()`, одним источником с приложением. Если `VISION_DETECT_PROVIDER` не `anthropic`,
скрипт остановится — со стабом он бы прошёл по всем вещям и не проставил ничего.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.wardrobe_item import WardrobeItem  # noqa: E402
from app.services.storage import make_storage  # noqa: E402
from app.services.vision_detect import make_vision_detect_provider  # noqa: E402


async def _pending(session: AsyncSession, limit: int | None) -> list[WardrobeItem]:
    """Вещи без утепления, чьи владельцы дали трансграничное согласие. Порядок — от старых к
    новым: обрыв на середине оставляет размеченным связный кусок, а не случайную выборку."""
    q = (
        select(WardrobeItem)
        .join(User, User.id == WardrobeItem.user_id)
        .where(
            WardrobeItem.warmth.is_(None),
            User.trans_border_consent.is_(True),
            User.deleted_at.is_(None),
        )
        .order_by(WardrobeItem.id.asc())
    )
    if limit is not None:
        q = q.limit(limit)
    return list(await session.scalars(q))


async def main(apply: bool, limit: int | None) -> int:
    settings = get_settings()
    if apply and settings.vision_detect_provider != "anthropic":
        print(
            f"VISION_DETECT_PROVIDER={settings.vision_detect_provider!r} — это стаб.\n"
            "Он вернёт пустоту на каждой вещи, и прогон только потратит время. Прерываюсь.",
            file=sys.stderr,
        )
        return 2

    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    sm = async_sessionmaker(engine, expire_on_commit=False)
    storage = make_storage(settings)
    provider = make_vision_detect_provider(settings)

    async with sm() as session:
        rows = await _pending(session, limit)
    if not rows:
        print("Вещей без утепления нет — бэкфилл не нужен.")
        await engine.dispose()
        return 0

    print(f"Вещей к разметке: {len(rows)}. Это {len(rows)} вызовов Claude Haiku.")
    if not apply:
        print("Это сухой прогон. Чтобы разметить — добавь --apply.")
        await engine.dispose()
        return 0

    done = skipped = failed = 0
    for wi in rows:
        try:
            raw = await storage.get(wi.original_photo_key)
        except Exception as exc:  # noqa: BLE001 — вычищенный/битый ключ не должен ронять прогон
            print(f"  #{wi.id}: фото недоступно ({exc.__class__.__name__})")
            failed += 1
            continue
        # mime фиксируем как jpeg: `process_image` приводит к нему всё, что кладётся в wardrobe/.
        det = await provider.detect(image=raw, mime="image/jpeg")
        if det.warmth is None:
            # Модель не взялась — оставляем NULL. Проставить «среднее» значило бы выдать догадку
            # за данные: вещь и так считается по кривой группы, и это честнее.
            skipped += 1
            continue
        async with sm() as session, session.begin():
            fresh = await session.get(WardrobeItem, wi.id, with_for_update=True)
            if fresh is None or fresh.warmth is not None:
                continue  # успели удалить или разметить с другой стороны — не трогаем
            fresh.warmth = det.warmth
        done += 1
        if done % 25 == 0:
            print(f"  размечено {done}…")

    print(f"Готово. Размечено {done}, не разобрано {skipped}, фото недоступно {failed}.")
    await engine.dispose()
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="реально размечать (иначе сухой прогон)")
    ap.add_argument("--limit", type=int, default=None, help="обработать не больше N вещей")
    args = ap.parse_args()
    raise SystemExit(asyncio.run(main(args.apply, args.limit)))
