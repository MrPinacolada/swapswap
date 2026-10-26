#!/usr/bin/env python3
"""Разовый пуш дня релиза 2.0 о закрытии Даром (`29-darom-removal.md`, шаг 2 п. 4).

ЗАПУСК В КОНТЕЙНЕРЕ (Coolify → терминал ресурса backend), ПОСЛЕ старта бэка 2.0 (m20 применена),
днём по Москве (лучше 11–14 ч): тихие часы 22–09 считаются по поясу города, пуш в ночь не уходит —
такая строка остаётся неотправленной и уйдёт повторным запуском.

    python scripts/darom_release_push.py          # сухой прогон: сколько кому уйдёт
    python scripts/darom_release_push.py --send   # отправить

Адресаты — `darom_release_notices`, их записала m20 до дропа сделок: `items` — её вещи переехали в
Шкаф («Даром закрыт · Твои вещи теперь в Шкафу»), `closed` — была живая сделка, а своих вещей в
ленте не было. Тексты — `push_copy_2_0.RELEASE`.

Повторный запуск безопасен: отправленные отмечены `sent_at`, а `push_service` ещё и не шлёт дубль
той же пары (событие, сущность) одному человеку. Удалённые аккаунты и те, кому слать некуда (нет
устройства или согласия на сервисы за рубежом), закрываются без пуша.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

# Корень проекта — в путь поиска модулей руками: в образе проект скопирован в /app без установки.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from sqlalchemy import select, update  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: E402

from app.models.darom_release import DaromReleaseNotice  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import push_service  # noqa: E402

#: Дискриминатор дедупа: тот же пуш одному человеку второй раз не уходит.
DEDUP = "release-2.0"


async def _close(sm: async_sessionmaker[AsyncSession], user_id: int) -> None:
    async with sm() as session, session.begin():
        await session.execute(
            update(DaromReleaseNotice)
            .where(DaromReleaseNotice.user_id == user_id)
            .values(sent_at=datetime.now(UTC))
        )


async def send(sm: async_sessionmaker[AsyncSession], *, apply: bool) -> dict[str, int]:
    """Разослать неотправленным. В сухом прогоне только счётчики по видам."""
    out = {"items": 0, "closed": 0, "quiet": 0, "no_device": 0, "deleted": 0}
    async with sm() as session:
        rows = (
            await session.execute(
                select(DaromReleaseNotice.user_id, DaromReleaseNotice.kind, User.deleted_at)
                .join(User, User.id == DaromReleaseNotice.user_id)
                .where(DaromReleaseNotice.sent_at.is_(None))
                .order_by(DaromReleaseNotice.user_id)
            )
        ).all()
    for user_id, kind, deleted_at in rows:
        if deleted_at is not None:
            out["deleted"] += 1
            if apply:
                await _close(sm, user_id)
            continue
        if not apply:
            out[kind] += 1
            continue
        res = await push_service.notify(
            sm,
            user_ids=[user_id],
            event_type=f"release:darom_{kind}",
            entity_id=0,
            dedup=DEDUP,
        )
        if res.quiet:
            out["quiet"] += 1  # у неё ночь: строка остаётся, уйдёт повторным запуском
            continue
        out[kind if res.sent else "no_device"] += 1
        await _close(sm, user_id)
    return out


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--send", action="store_true", help="отправить (без флага — сухой прогон)")
    args = parser.parse_args()

    from app.core.db import SessionFactory

    mode = "ОТПРАВКА" if args.send else "сухой прогон (--send, чтобы отправить)"
    print(f"Пуш дня релиза о закрытии Даром · {mode}")
    out = await send(SessionFactory, apply=args.send)
    print(
        f"вещи в Шкафу: {out['items']}, заявки закрыты: {out['closed']}, "
        f"некуда слать: {out['no_device']}, удалённые: {out['deleted']}, ночь: {out['quiet']}"
    )
    if args.send and out["quiet"]:
        print("у части ночь по поясу города — запустить ещё раз днём")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
