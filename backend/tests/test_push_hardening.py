"""Починки ревью пушей (D-129, релиз 1): гарды, которых не было, и правила, которые молчали.

Каждый тест здесь краснеет БЕЗ соответствующей правки — это его единственное назначение. Порядок
тот же, что в отчёте: сначала «отчитались о доставке, ничего не отправив», потом потолки фанаута,
потом идемпотентность, валидация токена, тексты и тихие часы.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.deal import Deal
from app.models.device_token import DeviceToken
from app.models.user import User
from app.services import deal_service, push_copy, push_service
from app.services.push import PushOutcome, PushPayload, PushResult


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    tokens: tuple[tuple[str, str], ...] = (),
    city: str | None = "Москва",
) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            name="Аня",
            city=city,
            district="Хамовники",
            trans_border_consent=True,
        )
        s.add(u)
        await s.flush()
        for token, platform in tokens:
            s.add(DeviceToken(user_id=u.id, token=token, platform=platform))
        return u.id


async def _counter(sm: async_sessionmaker[AsyncSession], event: str) -> int:
    async with sm() as s:
        return int(
            await s.scalar(
                text("SELECT count(*) FROM analytics_events WHERE event_type = :e"), {"e": event}
            )
            or 0
        )


@pytest.fixture
def push_live(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(get_settings(), "push_provider", "live")
    monkeypatch.setattr(push_service, "is_quiet", lambda *_a, **_kw: False)
    push_service.reset_providers()
    yield
    push_service.set_test_provider(None)
    push_service.reset_providers()


class _Recorder:
    """Провайдер с программируемым исходом. `NoopPushProvider` здесь не годится: он ВСЕГДА
    рапортует «доставлено», а половина тестов ниже как раз про то, что случается при отказе."""

    def __init__(self, result: PushResult) -> None:
        self.result = result
        self.calls: list[tuple[str, str]] = []

    async def send(self, *, token: str, platform: str, payload: PushPayload) -> PushResult:
        self.calls.append((token, platform))
        _ = payload
        return self.result


# ── «отправлено», хотя транспорта нет ────────────────────────────────────────────────────────


async def test_platform_without_transport_is_not_counted_as_sent(
    sm: async_sessionmaker[AsyncSession], push_live: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Полуконфигурация «FCM есть, APNs ещё нет» разрешена прод-гардом и будет первой реальной.
    Раньше iOS-токен в ней получал общий noop и писал `push_send:sent` — метрика, по которой
    решают «работают ли пуши», врала бы ровно про половину парка."""
    s = get_settings()
    monkeypatch.setattr(s, "push_fcm_project_id", "")
    monkeypatch.setattr(s, "push_fcm_service_account_json", "")
    monkeypatch.setattr(s, "push_apns_key_p8", "")
    monkeypatch.setattr(s, "push_apns_key_id", "")
    monkeypatch.setattr(s, "push_apns_team_id", "")
    monkeypatch.setattr(s, "push_apns_topic", "")
    uid = await _user(sm, "+79994440001", tokens=(("ios-token", "ios"),))
    result = await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=1)
    assert result.sent == 0
    assert await _counter(sm, "push_send:sent") == 0
    assert await _counter(sm, "push_send:no_transport") == 1


async def test_no_transport_does_not_burn_the_dedup_guard(
    sm: async_sessionmaker[AsyncSession], push_live: None
) -> None:
    """Ключ идемпотентности ставится ДО отправки (иначе два параллельных фанаута шлют дубль), но
    живёт полный срок только по факту доставки. Прежняя редакция ставила сутки сразу: один 503 —
    и ретрай воркера через пять минут молчал по НАШЕЙ ошибке ровно там, где всё и строилось."""
    push_service.set_test_provider(_Recorder(PushResult(PushOutcome.ERROR, status=503)))
    uid = await _user(sm, "+79994440002", tokens=(("t-503", "fcm"),))
    first = await push_service.notify(sm, user_ids=[uid], event_type="deal:requested", entity_id=42)
    assert first.sent == 0
    ok = _Recorder(PushResult(PushOutcome.SENT, status=200))
    push_service.set_test_provider(ok)
    second = await push_service.notify(
        sm, user_ids=[uid], event_type="deal:requested", entity_id=42
    )
    assert second.sent == 1, "ретрай после ошибки провайдера обязан пройти"
    assert ok.calls == [("t-503", "fcm")]
    third = await push_service.notify(sm, user_ids=[uid], event_type="deal:requested", entity_id=42)
    assert third.sent == 0, "после успешной доставки дедуп держит сутки"


# ── потолки фанаута ──────────────────────────────────────────────────────────────────────────


async def test_token_registration_keeps_only_the_newest_tokens(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Число токенов на человека напрямую превращается в длительность КАЖДОГО будущего
    уведомления: фанаут обходит их все. Без капа авторизованный пользователь вписывал сколько
    угодно строк и растягивал в том числе пятиминутный крон, общий для всей платформы."""
    uid = await _user(sm, "+79994440003")
    cap = get_settings().push_max_tokens_per_user
    for i in range(cap + 3):
        r = await api.post(
            "/push/register",
            json={"device_token": f"tok-{i:03d}", "platform": "fcm"},
            headers=_auth(uid),
        )
        assert r.status_code == 204, r.text
    async with sm() as s:
        rows = list(
            await s.scalars(
                text("SELECT token FROM device_tokens WHERE user_id = :u").bindparams(u=uid)
            )
        )
    assert len(rows) == cap
    assert "tok-000" not in rows, "вытесняется самый старый по updated_at"
    assert f"tok-{cap + 2:03d}" in rows


async def test_register_is_rate_limited(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "push_register_per_hour", 3)
    uid = await _user(sm, "+79994440004")
    codes = []
    for i in range(5):
        r = await api.post(
            "/push/register",
            json={"device_token": f"rl-{i}", "platform": "fcm"},
            headers=_auth(uid),
        )
        codes.append(r.status_code)
    assert codes.count(204) == 3
    assert codes[-1] == 429


async def test_recipient_cap_applies_to_broadcasts(
    sm: async_sessionmaker[AsyncSession], push_live: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Городской фанаут `event:*` адресуется всем, кто видел анонс, и потолка у него не было
    вовсе — внутри одного админского HTTP-запроса."""
    monkeypatch.setattr(get_settings(), "push_max_recipients", 2)
    rec = _Recorder(PushResult(PushOutcome.SENT, status=200))
    push_service.set_test_provider(rec)
    ids = [await _user(sm, f"+7999444100{i}", tokens=((f"cap-{i}", "fcm"),)) for i in range(4)]
    await push_service.notify(sm, user_ids=ids, event_type="event:cancelled", entity_id=1)
    assert len(rec.calls) == 2
    assert await _counter(sm, "push_send:recipients_capped") == 1


# ── валидация токена ─────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "bad",
    [
        "../../3/device/victim-token",  # httpx нормализует путь → чужое устройство
        "abc?x=1",  # инъекция query в запрос к APNs
        "tok en",
        "токен",
    ],
)
async def test_register_rejects_tokens_outside_the_alphabet(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], bad: str
) -> None:
    """Значение подставляется в ПУТЬ запроса к APNs (`/3/device/{token}`). Проверено на живом
    httpx: `../../3/device/X` схлопывается в `/3/device/X`, то есть пуш уехал бы на чужое
    устройство под нашим провайдерским JWT."""
    uid = await _user(sm, f"+7999444200{abs(hash(bad)) % 10}")
    r = await api.post(
        "/push/register", json={"device_token": bad, "platform": "fcm"}, headers=_auth(uid)
    )
    assert r.status_code == 422, r.text


# ── тексты: бэк и мобилка обязаны совпадать посимвольно ──────────────────────────────────────


def test_backend_copy_mirrors_the_mobile_registry() -> None:
    """При `push_copy_mode="alert"` в шторке рисуется СЕРВЕРНАЯ строка, а мобильный реестр в этот
    момент не участвует вовсе. Пока тексты сверялись «по ключам», мобильный тест защищал строку,
    которую человек не увидит: серверный `deal:completed` благодарил получательницу за то, что
    она «не дала пылиться» чужой вещи, хотя событие уходит ОБЕИМ сторонам.

    Тест — зеркало по СТРОКАМ, а не по ключам. Если мобилки нет рядом (бэк собирается своим
    образом), тест пропускается: он про синхронность репозитория, а не про рантайм."""
    import re
    from pathlib import Path

    ts = Path(__file__).resolve().parents[2] / "mobile" / "src" / "lib" / "pushCopy.ts"
    if not ts.exists():
        pytest.skip("mobile/ недоступна в этом окружении")
    src = ts.read_text(encoding="utf-8")
    body = src[src.index("const REGISTRY:") : src.index("\n};", src.index("const REGISTRY:"))]
    pattern = re.compile(
        r"'([^']+)':\s*\{\s*title:\s*'((?:[^'\\]|\\.)*)',\s*body:\s*'((?:[^'\\]|\\.)*)',",
        re.S,
    )
    entries = pattern.findall(body)
    assert len(entries) >= 20, "не разобрали мобильный реестр — проверь формат файла"
    assert {k for k, _t, _b in entries} == set(push_copy.known_event_types())
    for key, title, text_body in entries:
        copy = push_copy.copy_for(key)
        assert (copy.title, copy.body) == (title, text_body), key


# ── тихие часы не должны сжигать одноразовый гард ────────────────────────────────────────────


def test_quiet_seconds_left_points_at_the_morning() -> None:
    s = get_settings()
    assert push_service.quiet_seconds_left(s, "Москва", now=datetime(2026, 9, 1, 20, 0, tzinfo=UTC))
    # 23:00 МСК → до 09:00 десять часов.
    left = push_service.quiet_seconds_left(s, "Москва", now=datetime(2026, 9, 1, 20, 0, tzinfo=UTC))
    assert 10 * 3600 <= left <= 10 * 3600 + 120
    # Полдень — окно не активно.
    assert (
        push_service.quiet_seconds_left(s, "Москва", now=datetime(2026, 9, 1, 9, 0, tzinfo=UTC))
        == 0
    )


async def test_quiet_hours_do_not_burn_the_reminder_guard(
    sm: async_sessionmaker[AsyncSession],
    push_live: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Гард лестницы напоминаний ставится НА СЕМЬ СУТОК и до отправки. Пуш, попавший в
    22:00–09:00, отбрасывается — и гард сгорал вхолостую, то есть напоминание не приходило уже
    никогда. Тихие часы значат «не будить ночью», а не «удалить сообщение»."""
    from app.workers import deal_timeout

    # Тот же клиент Valkey, что подменён автоюз-фикстурой `_push_redis`: глобальный async-
    # синглтон не переживает смену event loop между тестами.
    redis = push_service.redis
    monkeypatch.setattr(deal_timeout, "redis", redis)
    monkeypatch.setattr(push_service, "is_quiet", lambda *_a, **_kw: True)
    push_service.set_test_provider(_Recorder(PushResult(PushOutcome.SENT, status=200)))
    uid = await _user(sm, "+79994440005", tokens=(("quiet-tok", "fcm"),))
    key = deal_service.reminder_guard_key(4242, 4)
    await redis.set(key, "1", ex=7 * 86_400)
    outcome = await push_service.notify(
        sm, user_ids=[uid], event_type="deal:reminder", entity_id=4242, dedup="4"
    )
    assert outcome.sent == 0 and outcome.quiet == 1
    await deal_timeout._defer_guard(key, outcome)
    ttl = await redis.ttl(key)
    # Верхняя граница — сутки: точный срок зависит от часа прогона, а проверяем мы ровно то,
    # что гард УКОРОЧЕН с недели до ближайшего утра. Само вычисление часа — отдельным тестом.
    assert 0 < ttl <= 24 * 3600, "гард обязан дожить только до утра, а не до следующей недели"


async def test_reminder_guard_survives_a_delivered_push(
    sm: async_sessionmaker[AsyncSession], push_live: None
) -> None:
    """Обратная сторона: доставленный пуш гард НЕ укорачивает, иначе напоминание пришло бы
    дважды."""
    from app.workers import deal_timeout

    redis = push_service.redis
    push_service.set_test_provider(_Recorder(PushResult(PushOutcome.SENT, status=200)))
    uid = await _user(sm, "+79994440006", tokens=(("loud-tok", "fcm"),))
    key = deal_service.reminder_guard_key(4343, 4)
    await redis.set(key, "1", ex=7 * 86_400)
    outcome = await push_service.notify(
        sm, user_ids=[uid], event_type="deal:reminder", entity_id=4343, dedup="4"
    )
    assert outcome.sent == 1
    await deal_timeout._defer_guard(key, outcome)
    assert await redis.ttl(key) > 12 * 3600


# ── согласие: отзыв не имеет права падать на длинном `platform` ──────────────────────────────


async def test_push_consent_endpoints_are_gone_and_revoke_nothing(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """D-129 (owner 2026-08-31): отдельного согласия на пуши нет, и обе ручки под него сняты.

    DELETE опасен именно после объединения: он отзывал бы ОБЩЕЕ трансграничное согласие, то есть
    вместе с уведомлениями выключал бы человеку публикацию вещей и примерку. Его вызывающий —
    автоматика в мобилке (`lib/pushTokenSync.ts` в прежней редакции дёргала отзыв, стоило
    выключить уведомления в настройках телефона), и бандлы 0.1.1 до OTA продолжают его дёргать.
    Ответ 404/405 они глотают в своём `catch` — то есть не отзывают ничего, что и требуется."""
    uid = await _user(sm, "+79994440007")
    r = await api.delete("/users/me/push-consent", headers=_auth(uid))
    assert r.status_code in (404, 405), r.text
    r = await api.post("/users/me/push-consent", json={"platform": "android"}, headers=_auth(uid))
    assert r.status_code in (404, 405), r.text
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        assert user.trans_border_consent is True  # ничего не отозвано


# ── дискриминатор идемпотентности для повторной правки анонса ────────────────────────────────


async def test_second_event_edit_is_not_swallowed_by_dedup(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], push_live: None
) -> None:
    """Анонс правят не один раз (сначала адрес, через час время), а идемпотентность держит ключ
    сутки. У `event:updated` дискриминатора не было — вторая правка молча не доезжала ни до кого,
    в отличие от всех остальных многоразовых точек (`deal:reminder` — timepoint, чат — id
    сообщения). Тест идёт через РУЧКУ, а не через `notify`: проверяется именно проводка."""
    from datetime import UTC as _UTC

    from app.models.event import Event, EventStatus

    mod_id = await _user(sm, "+79994440020")
    viewer = await _user(sm, "+79994440021", tokens=(("ev-tok", "fcm"),))
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == mod_id).values(is_moderator=True))
        now = datetime.now(_UTC)
        e = Event(
            title="Своп в центре",
            city="Москва",
            address="ул. Пушкина, 1",
            lat=55.75,
            lon=37.61,
            starts_at=now + timedelta(days=3),
            ends_at=now + timedelta(days=3, hours=3),
            status=EventStatus.PUBLISHED,
            published_at=now,
        )
        s.add(e)
        await s.flush()
        event_id = e.id
    assert (await api.post(f"/events/{event_id}/seen", headers=_auth(viewer))).status_code in (
        200,
        204,
    )
    rec = _Recorder(PushResult(PushOutcome.SENT, status=200))
    push_service.set_test_provider(rec)
    for address in ("Новый адрес, 5", "Ещё новее, 7"):
        r = await api.patch(
            f"/admin/events/{event_id}",
            data={"address": address},
            headers=_auth(mod_id),
        )
        assert r.status_code == 200, r.text
    assert len(rec.calls) == 2, "вторая правка анонса обязана доехать"


# ── чистка мёртвых токенов не должна цеплять живые ───────────────────────────────────────────


async def test_invalid_token_is_pruned_and_others_survive(
    sm: async_sessionmaker[AsyncSession], push_live: None
) -> None:
    push_service.set_test_provider(
        _Recorder(PushResult(PushOutcome.INVALID_TOKEN, status=410, reason="Unregistered"))
    )
    uid = await _user(sm, "+79994440009", tokens=(("dead-1", "ios"),))
    other = await _user(sm, "+79994440010", tokens=(("alive-1", "fcm"),))
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=1)
    async with sm() as s:
        left = set(
            await s.scalars(text("SELECT token FROM device_tokens").bindparams())  # type: ignore[arg-type]
        )
    assert "dead-1" not in left
    assert "alive-1" in left
    assert other  # использован осознанно: вторая строка обязана пережить чистку


# ── воркер: сгоревшая по таймауту сделка уведомляет обе стороны ──────────────────────────────


async def test_worker_cancel_still_notifies_both_sides(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    push_live: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Правка адресата в REST-ветке `/cancel` не имеет права задеть ветку воркера: там
    инициатора нет, сделку закрыло время, и обе стороны узнают об этом впервые."""
    from app.models.category import Category
    from app.models.enums import ItemCondition, ItemStatus, PointsTxType
    from app.models.item import Item
    from app.services.points_service import apply_ledger_entry, atomic
    from app.workers import deal_timeout

    rec = _Recorder(PushResult(PushOutcome.SENT, status=200))
    push_service.set_test_provider(rec)
    giver = await _user(sm, "+79994440011", tokens=(("wg", "fcm"),))
    receiver = await _user(sm, "+79994440012", tokens=(("wr", "fcm"),))
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        it = Item(
            owner_id=giver,
            category_id=c.id,
            photos=["items/x.jpg"],
            title="Платье",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        item_id = it.id
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s,
            user_id=receiver,
            tx_type=PointsTxType.SIGNUP_BONUS,
            amount=9,
            idempotency_key=f"seed:{receiver}",
        )
    deal = int((await api.post(f"/items/{item_id}/request", headers=_auth(receiver))).json()["id"])
    async with sm() as s, s.begin():
        await s.execute(
            update(Deal)
            .where(Deal.id == deal)
            .values(created_at=datetime.now(UTC) - timedelta(hours=99))
        )
    rec.calls.clear()
    monkeypatch.setattr(deal_timeout, "SessionFactory", sm)
    await deal_timeout.run_deal_timeouts({})
    assert sorted(tok for tok, _p in rec.calls) == ["wg", "wr"]


def test_flattened_p8_is_rebuilt_not_rejected() -> None:
    """`.p8`, вставленный «одной строкой», обязан чиниться, а не отвергаться (owner 2026-08-31).

    Переносы в PEM косметические (RFC 7468): вставка в поле Coolify их теряет, но сам ключ при
    этом цел. Отказ здесь заставлял человека гадать, что не так с ключом, который он скопировал
    правильно и целиком, — а `jwt.encode(..., ES256)` без переносов падает на КАЖДОЙ отправке,
    молча, потому что доставка best-effort.
    """
    from app.core.config import _rewrap_pem

    body = "MIGTAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBHkwdwIBAQQg" + "A" * 80
    flat = f"-----BEGIN PRIVATE KEY-----{body}-----END PRIVATE KEY-----"
    out = _rewrap_pem(flat)

    lines = out.strip().split("\n")
    assert lines[0] == "-----BEGIN PRIVATE KEY-----"
    assert lines[-1] == "-----END PRIVATE KEY-----"
    assert "".join(lines[1:-1]) == body  # тело не потеряно и не переставлено
    assert all(len(line) <= 64 for line in lines[1:-1])  # как выдаёт Apple


def test_valid_pem_is_left_untouched() -> None:
    """Уже правильный ключ трогать нельзя: «нормализация» валидного PEM — способ его испортить."""
    from app.core.config import _rewrap_pem

    good = "-----BEGIN PRIVATE KEY-----\nAAAA\nBBBB\n-----END PRIVATE KEY-----\n"
    assert _rewrap_pem(good) == good


def test_non_pem_garbage_is_passed_through_to_the_guard() -> None:
    """Мусор не чиним и не глотаем: у прод-гарда текст ошибки понятнее, чем у крипто-библиотеки."""
    from app.core.config import _rewrap_pem

    assert _rewrap_pem("совсем не ключ") == "совсем не ключ"


def test_double_escaped_p8_loses_the_stray_backslashes() -> None:
    """Coolify удваивает экранирование, и разворот `\\n` оставляет слэш приклеенным к строке.

    Живой случай (owner 2026-08-31): гард кред говорил «в порядке» (маркеры BEGIN/END на месте),
    а `jwt.encode(..., ES256)` падал на «InvalidData(Invalid symbol 92)» — символ 92 это `\\`.
    В алфавите base64 обратного слэша нет, поэтому выбросить его однозначно безопасно.
    """
    from app.core.config import _rewrap_pem

    body = "MIGTAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBHkwdwIBAQQg" + "A" * 40
    sep = "\\\n"  # то, что реально приезжает из Coolify: слэш-остаток плюс настоящий перенос
    dirty = (
        f"-----BEGIN PRIVATE KEY-----{sep}{body[:32]}{sep}{body[32:]}{sep}"
        "-----END PRIVATE KEY-----"
    )
    out = _rewrap_pem(dirty)

    assert "\\" not in out
    assert "".join(out.strip().split("\n")[1:-1]) == body
