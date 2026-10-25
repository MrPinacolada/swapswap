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
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)  # R-42: коррекция — супер-only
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
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)  # R-42: коррекция — супер-only
    victim = await _user(sm, "+79995559004")
    body = {"user_id": victim, "amount": 3, "ticket": "SUP-2", "wallet": "tryon"}

    for _ in range(2):
        r = await api.post("/admin/billing/adjust", headers=_auth(mod), json=body)
        assert r.status_code == 200, r.text

    assert len(await _rows(sm)) == 1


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


# ── Ревью правок 2026-08-20: покрытие остальных действий журнала ────────────────────────────────
#
# Найдено мутационным прогоном: если нейтрализовать ВСЕ вызовы `audit_service.record` в
# `api/admin.py` и `services/deal_service.py`, набор оставался зелёным. То есть проверялись ровно
# два действия из семи (коррекция баланса и бан), а `SEED_ACCOUNT_DELETED`, `SEED_TOKEN_ISSUED`,
# `NOTIFY_TARGET_DELETED` и `ITEM_TAKEDOWN` можно было молча отключить. Плюс `CHAT_PHOTO_REMOVED`,
# который вообще никогда не писался: значение в enum'е было, вызова не было.
#
# Тесты идут ЧЕРЕЗ ЭНДПОИНТЫ, а не через прямой вызов `record`: сломанной оказывается не запись в
# журнал, а её отсутствие в ручке — проверять `record` в изоляции значит проверять не тот стык.

_MOD_IP = "203.0.113.7"


def _via_proxy(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Включить прод-путь чтения IP и вернуть заголовок с адресом «оператора».

    `_client_ip` доверяет X-Forwarded-For только при `trust_proxy_headers` (в деве прокси нет).
    Без этого запросы теста приходят с адреса ASGI-транспорта, и утверждение про IP выродилось бы
    в проверку константы httpx, а не нашей проводки.
    """
    monkeypatch.setattr(get_settings(), "trust_proxy_headers", True)
    return {"X-Forwarded-For": _MOD_IP}


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    from app.models.category import Category

    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья")
        s.add(c)
        await s.flush()
        return c.id


async def test_notify_target_deletion_is_recorded(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Удаление адресата ops-алертов проявляется ТИШИНОЙ — тем, что невозможно заметить. Запись
    в журнале это единственное, по чему потом видно, что канал не «сам отвалился»."""
    from app.models.enums import OpsNotifyTargetKind
    from app.models.ops_notify_target import OpsNotifyTarget

    mod = await _user(sm, "+79995559027", mod=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)  # R-42: удаление — супер-only
    other = await _user(sm, "+79995559028", mod=True)
    async with sm() as s, s.begin():
        doomed = OpsNotifyTarget(kind=OpsNotifyTargetKind.MODERATOR, user_id=mod)
        # Второй ВКЛЮЧЁННЫЙ адресат обязателен: последнего гард удалить не даёт (иначе алертинг
        # выключается одним кликом), и без него ручка вернула бы 409 вместо удаления.
        s.add_all([doomed, OpsNotifyTarget(kind=OpsNotifyTargetKind.MODERATOR, user_id=other)])
        await s.flush()
        target_id = doomed.id

    r = await api.delete(
        f"/admin/notify-targets/{target_id}", headers=_auth(mod) | _via_proxy(monkeypatch)
    )
    assert r.status_code == 204, r.text

    rows = await _rows(sm)
    assert [x.action for x in rows] == [AdminAuditAction.NOTIFY_TARGET_DELETED]
    assert rows[0].moderator_id == mod and rows[0].moderator_ip == _MOD_IP
    assert rows[0].target_type == "notify_target" and rows[0].target_id == target_id


async def test_moderator_ip_survives_from_the_proxy_header(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`moderator_ip` — «то единственное, что различает операторов при общем пароле» (D-49), и до
    ревью правок 2026-08-20 его не проверял ни один тест: колонка могла молча заполняться NULL, и
    журнал при двух операторах терял ровно свой смысл.

    Проверяем прод-путь целиком: за обратным прокси `request.client.host` — это петля самого
    прокси, поэтому адрес берётся из X-Forwarded-For, и именно ПОСЛЕДНИЙ хоп (левые дописывает
    клиент — иначе оператор «различался» бы значением, которое ему прислали снаружи).
    """
    mod = await _user(sm, "+79995559029", mod=True)
    target = await _user(sm, "+79995559030")
    monkeypatch.setattr(get_settings(), "trust_proxy_headers", True)

    r = await api.post(
        f"/admin/users/{target}/ban",
        json={"days": 3},
        headers=_auth(mod) | {"X-Forwarded-For": f"1.2.3.4, {_MOD_IP}"},
    )
    assert r.status_code == 200, r.text

    rows = await _rows(sm)
    assert len(rows) == 1
    assert rows[0].moderator_ip == _MOD_IP, "в журнал уехал клиентский хоп вместо нашего края"
