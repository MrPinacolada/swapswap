"""Разовый пуш дня релиза 2.0 о закрытии Даром (`scripts/darom_release_push.py`, шаг 2 п. 4).

Адресатов записывает m20 в `darom_release_notices`; скрипт шлёт по виду, отмечает `sent_at`,
удалённых закрывает без пуша, а у кого ночь — оставляет на повторный запуск.
"""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.darom_release import DaromReleaseNotice
from app.models.user import User
from app.services import push_copy
from app.services.push_service import NotifyResult
from app.workers import retention

SM = async_sessionmaker[AsyncSession]
_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "darom_release_push.py"


def _script() -> Any:
    spec = importlib.util.spec_from_file_location("darom_release_push", _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _user(sm: SM, phone: str, *, deleted: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, deleted_at=datetime.now(UTC) if deleted else None)
        s.add(u)
        await s.flush()
        return u.id


async def test_release_push_by_kind_marks_sent_and_keeps_night(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _script()
    owner = await _user(sm, "+79990770001")
    receiver = await _user(sm, "+79990770002")
    night = await _user(sm, "+79990770003")
    gone = await _user(sm, "+79990770004", deleted=True)
    async with sm() as s, s.begin():
        for uid, kind in (
            (owner, "items"),
            (receiver, "closed"),
            (night, "items"),
            (gone, "closed"),
        ):
            s.add(DaromReleaseNotice(user_id=uid, kind=kind))

    sent: list[tuple[int, str]] = []

    async def _notify(_sm: Any, *, user_ids: Any, event_type: str, **_kw: Any) -> NotifyResult:
        uid = next(iter(user_ids))
        if uid == night:
            return NotifyResult(quiet=1)
        sent.append((uid, event_type))
        return NotifyResult(sent=1)

    monkeypatch.setattr(mod.push_service, "notify", _notify)

    dry = await mod.send(sm, apply=False)
    assert (dry["items"], dry["closed"], dry["deleted"]) == (2, 1, 1) and sent == []

    out = await mod.send(sm, apply=True)
    assert sorted(sent) == sorted(
        [(owner, "release:darom_items"), (receiver, "release:darom_closed")]
    )
    assert (out["items"], out["closed"], out["quiet"], out["deleted"]) == (1, 1, 1, 1)
    async with sm() as s:
        left = set(
            (
                await s.scalars(
                    select(DaromReleaseNotice.user_id).where(DaromReleaseNotice.sent_at.is_(None))
                )
            ).all()
        )
    assert left == {night}  # ночь — на повторный запуск

    sent.clear()
    await mod.send(sm, apply=True)  # повтор: отправленным второй раз не уходит
    assert all(uid == night for uid, _e in sent)


def test_release_texts_are_registered() -> None:
    for key in ("release:darom_items", "release:darom_closed"):
        assert key in push_copy.known_event_types()
        assert push_copy.copy_for(key).title == "Даром закрыт"


async def test_notices_live_thirty_days(sm: SM) -> None:
    uid = await _user(sm, "+79990770005")
    async with sm() as s, s.begin():
        s.add(
            DaromReleaseNotice(
                user_id=uid, kind="items", created_at=datetime.now(UTC) - timedelta(days=31)
            )
        )
    assert await retention.purge_darom_notices(sm) == 1
