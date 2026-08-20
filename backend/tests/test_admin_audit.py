"""D-113: журнал привилегированных действий модератора.

Мотив (security review 2026-08-19, M-3): журнала не существовало вовсе. Коррекция баланса, бан,
takedown, снос посевного аккаунта оседали только в логе приложения — Loki старит его за 30 дней,
и он же выдаётся наружу ручкой `/admin/logs/dump`. Вход в CRM идёт по ОБЩЕМУ паролю (D-49), так
что при двух операторах различить их сегодня нечем в принципе.

Регрессия здесь молчит: если запись перестанет появляться, ни один экран не сломается и ни один
другой тест не покраснеет — узнается это только в тот момент, когда журнал понадобится.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.admin_audit_log import REASON_MAX_LEN, AdminAuditLog
from app.models.enums import AdminAuditAction
from app.models.user import User
from app.workers import retention

pytestmark = pytest.mark.asyncio


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, *, mod: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Оля", is_moderator=mod)
        s.add(u)
        await s.flush()
        return u.id


async def _rows(sm: async_sessionmaker[AsyncSession]) -> list[AdminAuditLog]:
    async with sm() as s:
        return list((await s.scalars(select(AdminAuditLog).order_by(AdminAuditLog.id))).all())


def _enable_billing(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")
    monkeypatch.setattr(s, "yookassa_secret_key", "sk-test")


async def test_billing_adjust_is_recorded_with_balance_before_and_after(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Единственное место, где модератор двигает ЧУЖИЕ деньги.

    Баланс до/после — требование гейта legal-advisor: одна дельта не позволяет проверить, что не
    было двойной коррекции по одному обращению.
    """
    _enable_billing(monkeypatch)
    mod = await _user(sm, "+79995559001", mod=True)
    victim = await _user(sm, "+79995559002")

    r = await api.post(
        "/admin/billing/adjust",
        headers=_auth(mod),
        json={"user_id": victim, "amount": 5, "ticket": "SUP-1", "wallet": "tryon"},
    )
    assert r.status_code == 200, r.text
    after = r.json()["balance"]

    rows = await _rows(sm)
    assert len(rows) == 1
    row = rows[0]
    assert row.action is AdminAuditAction.BILLING_ADJUST
    assert row.moderator_id == mod
    assert row.target_type == "user" and row.target_id == victim
    assert row.amount == 5
    assert row.balance_after == after
    assert row.balance_before == after - 5
    assert row.reason is not None and "SUP-1" in row.reason


async def test_repeated_adjust_by_ticket_writes_no_second_row(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Коррекция идемпотентна по номеру обращения. Журнал обязан идти за фактом, а не за
    запросом: вторая строка означала бы действие, которого не было, и при разборе спора
    выглядела бы как двойное начисление."""
    _enable_billing(monkeypatch)
    mod = await _user(sm, "+79995559003", mod=True)
    victim = await _user(sm, "+79995559004")
    body = {"user_id": victim, "amount": 3, "ticket": "SUP-2", "wallet": "tryon"}

    for _ in range(2):
        r = await api.post("/admin/billing/adjust", headers=_auth(mod), json=body)
        assert r.status_code == 200, r.text

    assert len(await _rows(sm)) == 1


async def test_ban_is_recorded_in_the_same_transaction(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Бан — 30 дней ограничений для живого человека. Пишется в ТУ ЖЕ транзакцию, что и сам бан:
    иначе журнал разъедется с реальностью ровно в спорном случае."""
    from app.models.enums import UserReportReason
    from app.models.user_report import UserReport

    mod = await _user(sm, "+79995559005", mod=True)
    reporter = await _user(sm, "+79995559006")
    target = await _user(sm, "+79995559007")
    async with sm() as s, s.begin():
        rep = UserReport(
            reporter_id=reporter, reported_user_id=target, reason=UserReportReason.SCAM_NO_SHOW
        )
        s.add(rep)
        await s.flush()
        rid = rep.id

    r = await api.post(
        f"/admin/user-reports/{rid}/resolve", headers=_auth(mod), json={"resolution": "BANNED"}
    )
    assert r.status_code == 204, r.text

    rows = await _rows(sm)
    assert [x.action for x in rows] == [AdminAuditAction.USER_BANNED]
    assert rows[0].target_id == target and rows[0].moderator_id == mod

    async with sm() as s:
        u = await s.get(User, target)
        assert u is not None and u.banned_until is not None  # бан и запись — вместе


async def test_dismissed_report_writes_nothing(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Список действий закрытый и узкий: в журнал идёт НЕОБРАТИМОЕ и ДЕНЕЖНОЕ. Отклонённая
    жалоба ничего с человеком не делает — шум обесценил бы журнал, искать в нём стало бы некому."""
    from app.models.enums import UserReportReason
    from app.models.user_report import UserReport

    mod = await _user(sm, "+79995559008", mod=True)
    reporter = await _user(sm, "+79995559009")
    target = await _user(sm, "+79995559010")
    async with sm() as s, s.begin():
        rep = UserReport(
            reporter_id=reporter, reported_user_id=target, reason=UserReportReason.SCAM_NO_SHOW
        )
        s.add(rep)
        await s.flush()
        rid = rep.id

    r = await api.post(
        f"/admin/user-reports/{rid}/resolve", headers=_auth(mod), json={"resolution": "DISMISSED"}
    )
    assert r.status_code == 204
    assert await _rows(sm) == []


async def test_audit_survives_deletion_of_the_target_account(
    sm: async_sessionmaker[AsyncSession], mem_storage: object
) -> None:
    """Гейт legal-advisor 2026-08-20: строка НЕ чистится при удалении аккаунта затронутого
    пользователя.

    У журнала своё основание обработки (ст. 6 ч. 1 п. 7) — запись о бане это в первую очередь
    запись о РЕШЕНИИ ОПЕРАТОРА, а не о пользователе. Ретроактивная зачистка противоречила бы
    самой цели: учёт решений обязан переживать попытку субъекта «замести следы». Деанонимизация
    происходит сама собой — `target_id` ссылается на внутренний `User.id`, а `pseudonymize_phones`
    (D-32) через 30 дней превращает телефон в `pseudo:<hmac>` и обнуляет имя.

    Отсутствие FK на цель — часть этого же решения: иначе каскад унёс бы самые интересные записи.
    """
    from app.services import audit_service

    mod = await _user(sm, "+79995559011", mod=True)
    target = await _user(sm, "+79995559012")
    async with sm() as s, s.begin():
        audit_service.record(
            s,
            AdminAuditAction.USER_BANNED,
            moderator_id=mod,
            target_type="user",
            target_id=target,
        )

    # Полное удаление строки пользователя (жёстче, чем делает продукт: там soft-delete).
    async with sm() as s, s.begin():
        u = await s.get(User, target)
        assert u is not None
        await s.delete(u)

    rows = await _rows(sm)
    assert len(rows) == 1, "журнал унесло вместе с аккаунтом — каскад там запрещён"
    assert rows[0].target_id == target


async def test_reason_is_truncated_not_rejected(sm: async_sessionmaker[AsyncSession]) -> None:
    """Лимит на свободный текст — не стилистика: без потолка модератор скопирует туда кусок
    переписки, и это создаст ВТОРУЮ копию тех же ПД с горизонтом 3 года, поверх уже принятых
    окон (чат 90 дней, фото чата 30).

    Режем ДО вставки: превышение обязано давать усечённую запись, а не 500 на действии модератора
    — журнал не имеет права ронять то, что он всего лишьописывает.
    """
    from app.services import audit_service

    mod = await _user(sm, "+79995559013", mod=True)
    async with sm() as s, s.begin():
        audit_service.record(
            s, AdminAuditAction.ITEM_TAKEDOWN, moderator_id=mod, reason="я" * (REASON_MAX_LEN * 3)
        )
    rows = await _rows(sm)
    assert rows[0].reason is not None and len(rows[0].reason) == REASON_MAX_LEN


async def test_retention_drops_rows_past_the_window_only(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """3 года = срок исковой давности (ст. 196 ГК РФ) — верхняя граница, за которой у записи нет
    цели. Проверяем обе стороны порога: старое уходит, свежее остаётся."""
    from app.services import audit_service

    mod = await _user(sm, "+79995559014", mod=True)
    async with sm() as s, s.begin():
        audit_service.record(s, AdminAuditAction.USER_BANNED, moderator_id=mod, target_id=1)
        audit_service.record(s, AdminAuditAction.USER_BANNED, moderator_id=mod, target_id=2)
    async with sm() as s, s.begin():
        old = (await s.scalars(select(AdminAuditLog).order_by(AdminAuditLog.id))).first()
        assert old is not None
        old.created_at = datetime.now(UTC) - timedelta(days=1096)

    n = await retention.purge_admin_audit(sm, days=1095)
    assert n == 1
    async with sm() as s:
        assert (await s.scalar(select(func.count()).select_from(AdminAuditLog))) == 1
    # Идемпотентность: повтор — no-op, как у всех проходов ретеншна.
    assert await retention.purge_admin_audit(sm, days=1095) == 0
