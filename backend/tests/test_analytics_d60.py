"""D-60: клиентский канал аналитики + admin-раздел + новые серверные события.

Батч: структурная невалидность = 422 на запрос; бизнес-невалидность одного события = тихий дроп
+ 204; dedup по client_event_id; session_id считает сервер; PD-ключ в props → дроп, не 500.
Admin: moderator-only, lower()-нормализация регистровой коллизии, воронки/summary/liquidity.
"""

from __future__ import annotations

import hashlib

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.user import User
from app.services import analytics
from app.workers.retention import purge_session_analytics


async def _user(sm: async_sessionmaker, phone: str, *, moderator: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники", is_moderator=moderator)
        s.add(u)
        await s.flush()
        return u.id


def _auth(user_id: int) -> tuple[dict[str, str], str]:
    token = create_access_token(user_id)
    return {"Authorization": f"Bearer {token}"}, token


async def _rows(sm: async_sessionmaker, event_type: str) -> list[AnalyticsEvent]:
    async with sm() as s:
        return list(
            (
                await s.scalars(
                    select(AnalyticsEvent).where(AnalyticsEvent.event_type == event_type)
                )
            ).all()
        )


async def test_batch_accepts_and_stamps_session_and_launch(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79996001001")
    headers, token = _auth(uid)
    r = await api.post(
        "/analytics/batch",
        json={
            "launch_id": "launch-0001-aaaa",
            "platform": "android",
            "events": [
                {
                    "type": "client:session_end",
                    "client_event_id": "evt-0001-aaaa",
                    "props": {"swipes_take": 3, "swipes_skip": 7, "duration_sec": 61},
                },
                {"type": "client:feed_opened", "client_event_id": "evt-0002-aaaa"},
            ],
        },
        headers=headers,
    )
    assert r.status_code == 204, r.text
    rows = await _rows(sm, "client:session_end")
    assert len(rows) == 1
    row = rows[0]
    # session_id считает СЕРВЕР из bearer (закрытие carry-over S9+); launch_id домержен в props.
    assert row.session_id == hashlib.sha256(token.encode()).hexdigest()[:16]
    assert row.props is not None
    assert row.props["launch_id"] == "launch-0001-aaaa"
    assert row.props["swipes_take"] == 3 and row.props["platform"] == "android"
    assert len(await _rows(sm, "client:feed_opened")) == 1


async def test_batch_dedups_and_drops_business_invalid(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79996001002")
    headers, _token = _auth(uid)
    body = {
        "launch_id": "launch-0002-bbbb",
        "events": [
            {"type": "client:deck_exhausted", "client_event_id": "evt-dedup-0001"},
            # не в allowlist → тихий дроп, батч всё равно 204
            {"type": "client:totally_unknown", "client_event_id": "evt-unknown-01"},
            # screen вне enum → дроп
            {
                "type": "client:screen_view",
                "client_event_id": "evt-screen-0001",
                "props": {"screen": "SuperSecretScreen"},
            },
            # незнакомая версия схемы → дроп (BA-gate: старые/новые APK не роняют батч)
            {
                "type": "client:undo",
                "client_event_id": "evt-schema-0001",
                "props": {"schema_v": 99},
            },
            # ПД-подобный ключ в props → дроп события, не 500
            {
                "type": "client:tap",
                "client_event_id": "evt-pd-000001",
                "props": {"target": "upload_start", "photo_url": "s3://oops"},
            },
        ],
    }
    assert (await api.post("/analytics/batch", json=body, headers=headers)).status_code == 204
    # Ретрай того же батча (сеть моргнула) → dedup по client_event_id, второй строки нет.
    assert (await api.post("/analytics/batch", json=body, headers=headers)).status_code == 204
    assert len(await _rows(sm, "client:deck_exhausted")) == 1
    for t in ("client:totally_unknown", "client:screen_view", "client:undo", "client:tap"):
        assert await _rows(sm, t) == []


async def test_kids_layer_and_consent_gate_are_accepted(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Разъезд списков — не гипотеза, а факт из логов прода 02–09.08: шесть открытий слоя Kids
    и заход на экран согласий выброшены с `unknown_*`. Мобилка шлёт их сама, значит принимать
    обязан бэк — иначе метрики по свежей фиче нет вообще, а её отсутствие читается как «фичей
    не пользуются»."""
    uid = await _user(sm, "+79996001007")
    headers, _token = _auth(uid)
    body = {
        "launch_id": "launch-0007-gggg",
        "events": [
            {
                "type": "client:tap",
                "client_event_id": "evt-kids-000001",
                "props": {"target": "kids_layer_open"},
            },
            {
                "type": "client:screen_view",
                "client_event_id": "evt-consent-0001",
                "props": {"screen": "ConsentGate"},
            },
        ],
    }
    assert (await api.post("/analytics/batch", json=body, headers=headers)).status_code == 204
    assert len(await _rows(sm, "client:tap")) == 1
    assert len(await _rows(sm, "client:screen_view")) == 1


async def test_the_empty_state_compose_tap_is_not_dropped(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """`daily_empty_compose` — кнопка «Собрать» из строки «почему сегодняшнего образа нет».

    Тот же класс разъезда, что у `kids_layer_open` и `wardrobe_add_open`: мобилка шлёт таргет с
    релиза, а серверный allowlist о нём не знает — и событие пропадает молча, батч при этом 204.
    Здесь пропажа особенно дорогая: это ЧИСЛИТЕЛЬ «ушла собирать сама, потому что нам нечего было
    предложить», то есть единственная мера того, спасает ли пустое состояние хоть кого-то.

    Отдельный таргет от `daily_compose` (обычная строка «Собрать образ самой» под непустой
    лентой) — слить их значит потерять как раз это различие, поэтому проверяем оба сразу.
    """
    uid = await _user(sm, "+79996001010")
    headers, _token = _auth(uid)
    body = {
        "launch_id": "launch-0010-jjjj",
        "events": [
            {
                "type": "client:tap",
                "client_event_id": "evt-empty-comp-1",
                "props": {"target": "daily_empty_compose"},
            },
            {
                "type": "client:tap",
                "client_event_id": "evt-daily-comp-1",
                "props": {"target": "daily_compose"},
            },
        ],
    }
    assert (await api.post("/analytics/batch", json=body, headers=headers)).status_code == 204
    rows = await _rows(sm, "client:tap")
    assert {r.props["target"] for r in rows if r.props} == {
        "daily_empty_compose",
        "daily_compose",
    }, "таргет пустого состояния выброшен молча"


async def test_the_promo_button_tap_is_not_dropped(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """`daily_look_promo_add` — кнопка «Добавить вещь» на полноэкранном анонсе образа дня (D-125).

    Своего таргета у неё не было, и это ломало ровно тот замер, ради которого экран и утвердили:
    кнопка ведёт в шторку добавления, шторка шлёт `wardrobe_add_open` — но его же шлёт любой другой
    вход (таб гардероба, «Избранное», шторка вещи), так что нажатие анонса растворялось без следа.
    Числитель к серверному `daily_look_promo_shown` должен быть отличим, поэтому проверяем оба
    таргета сразу: общий вход остаётся собой, кнопка анонса видна отдельно.
    """
    uid = await _user(sm, "+79996001011")
    headers, _token = _auth(uid)
    body = {
        "launch_id": "launch-0011-kkkk",
        "events": [
            {
                "type": "client:tap",
                "client_event_id": "evt-promo-add-1",
                "props": {"target": "daily_look_promo_add"},
            },
            {
                "type": "client:tap",
                "client_event_id": "evt-add-open-1",
                "props": {"target": "wardrobe_add_open"},
            },
        ],
    }
    assert (await api.post("/analytics/batch", json=body, headers=headers)).status_code == 204
    rows = await _rows(sm, "client:tap")
    assert {r.props["target"] for r in rows if r.props} == {
        "daily_look_promo_add",
        "wardrobe_add_open",
    }, "тап по кнопке анонса выброшен молча — числитель замера D-125 не собрать"


# Таргеты, которые мобилка шлёт СЕГОДНЯ. Снимок сверки 2026-09-03 (`grep -rho "target: '[a-z_]*'"
# mobile/src | sort -u` плюс два места, где `target` приходит переменной: `TodayStrip.Invitation`
# из `dailyEmpty.ts` и `daily_pick_model` пропом). Список literal, а не производный от
# `CLIENT_TAP_TARGETS`, — иначе тест повторял бы за кодом и разъезд, ради которого он написан,
# прошёл бы мимо: три раза подряд (`kids_layer_open` 08-09, `wardrobe_add_open` 08-25,
# `push_banner` 09-03) серверный список отставал от мобилки и события дропались молча.
#
# Обратная сторона списка (`event_banner`, `chat_open` в allowlist'е, но клиент их не шлёт) здесь
# НЕ проверяется: лишнее разрешённое значение ничего не теряет, а старые APK ещё живы.
_LIVE_CLIENT_TAP_TARGETS = (
    "upload_start",
    "filter_open",
    "profile_open",
    "kids_layer_open",
    "tryon_open",
    "look_tryon_open",
    "look_build_from_item",
    "wardrobe_add_open",
    "wardrobe_add_photo",
    "wardrobe_drawer_open",
    "daily_look_open",
    "daily_own_open",
    "daily_compose",
    "daily_add",
    "daily_pick_model",
    "daily_empty_compose",
    "daily_retry",
    "daily_look_promo_add",
    "push_banner",
    "update_banner",
    # D-137 «Витрина»: вписаны ВМЕСТЕ с серверным allowlist'ом, до релиза мобилки. Ровно этот
    # порядок и есть вывод из четырёх прошлых инцидентов — список отставал от клиента, и события
    # дропались молча неделями.
    "wardrobe_item_open",
    "wardrobe_sort_open",
    "wardrobe_sort_give",
    # D-170: сегменты гардероба «Образы · Вещи».
    "wardrobe_segment",
)


async def test_every_live_client_tap_target_is_accepted(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Сверка списков целиком, а не по одному таргету за инцидент.

    Повод — прод-логи 31.08–03.09: пять `drop client:tap: unknown_tap_target (push_banner)`. Это
    четвёртый случай одного и того же класса, поэтому проверяем весь набор разом: любой таргет,
    который мобилка шлёт, обязан доезжать до `analytics_events`.

    Незнакомый таргет при этом обязан по-прежнему дропаться молча (батч — 204): старый APK не
    должен ронять весь запрос, а мусор в allowlist не пускаем.
    """
    uid = await _user(sm, "+79996001012")
    headers, _token = _auth(uid)
    events = [
        {
            "type": "client:tap",
            "client_event_id": f"evt-live-tap-{i:03d}",
            "props": {"target": t},
        }
        for i, t in enumerate(_LIVE_CLIENT_TAP_TARGETS)
    ]
    events.append(
        {
            "type": "client:tap",
            "client_event_id": "evt-live-tap-bad",
            "props": {"target": "definitely_not_a_target"},
        }
    )
    r = await api.post(
        "/analytics/batch",
        json={"launch_id": "launch-0012-llll", "events": events},
        headers=headers,
    )
    assert r.status_code == 204, r.text
    stored = {row.props["target"] for row in await _rows(sm, "client:tap") if row.props}
    assert stored == set(_LIVE_CLIENT_TAP_TARGETS), (
        "мобилка шлёт таргеты, которых нет в CLIENT_TAP_TARGETS — они дропаются молча: "
        f"{sorted(set(_LIVE_CLIENT_TAP_TARGETS) - stored)}"
    )


async def test_batch_structural_invalid_is_422(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79996001003")
    headers, _token = _auth(uid)
    r = await api.post(
        "/analytics/batch",
        json={
            "launch_id": "launch-0003-cccc",
            "events": [{"type": "deal_completed", "client_event_id": "evt-forge-0001"}],
        },
        headers=headers,
    )
    assert r.status_code == 422  # подделка серверного события не проходит структурный уровень


async def test_admin_analytics_moderator_only_and_normalizes_case(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import get_settings

    uid = await _user(sm, "+79996001004")
    mod = await _user(sm, "+79996001005", moderator=True)
    # Сырой поток `/events` — только супер-админу (D-183, шаг 3а); остальное — любой учётке CRM.
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)
    async with sm() as s, s.begin():
        analytics.emit(s, "item_moderated:NEEDS_REVIEW", item_id=11)  # легаси-регистр в БД
        analytics.emit(s, "item_moderated:needs_review", item_id=12)
        analytics.emit(s, "item_uploaded", item_id=11)

    headers, _t = _auth(uid)
    assert (await api.get("/admin/analytics/summary", headers=headers)).status_code == 403

    mh, _t = _auth(mod)
    summary = (await api.get("/admin/analytics/summary", headers=mh)).json()
    assert summary["tz"] == "Europe/Moscow" and "dau_today" in summary

    funnels = (await api.get("/admin/analytics/funnels", headers=mh)).json()
    needs = next(s for s in funnels["items"] if s["key"] == "needs_review")
    assert needs["count"] == 2  # оба регистра слились после lower()

    ts = (await api.get("/admin/analytics/timeseries?days=7", headers=mh)).json()
    assert {r["event_type"] for r in ts} >= {"item_moderated:needs_review", "item_uploaded"}

    events = (await api.get("/admin/analytics/events?event_type=ITEM_UPLOADED", headers=mh)).json()
    assert len(events) == 1 and events[0]["item_id"] == 11

    assert (await api.get("/admin/analytics/liquidity", headers=mh)).status_code == 200


async def test_sms_sent_and_feed_loaded_emitted(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Тест про аналитику, не про доставку кода: провайдер и Valkey-квоты тут только мешают.
    # Патчим КЛАСС, а не экземпляр: SmsService строится на каждый запрос (см. auth._sms_service).
    from app.api import auth as auth_api

    async def _fake_request_code(_self: object, phone: str) -> tuple[str, int]:
        return "123456", 60

    monkeypatch.setattr(auth_api.SmsService, "request_code", _fake_request_code)
    assert (await api.post("/auth/request-code", json={"phone": "+79996001006"})).status_code == 200
    assert len(await _rows(sm, "sms_sent")) == 1

    uid = await _user(sm, "+79996001007")
    headers, token = _auth(uid)
    assert (await api.get("/items/feed", headers=headers)).status_code == 200
    rows = await _rows(sm, "feed_loaded")
    assert len(rows) == 1
    assert rows[0].session_id == hashlib.sha256(token.encode()).hexdigest()[:16]
    assert rows[0].props is not None and rows[0].props["feed_mode"] == "all"
    # Пагинация (cursor) НЕ считается новым открытием ленты.
    assert (await api.get("/items/feed?cursor=999999", headers=headers)).status_code == 200
    assert len(await _rows(sm, "feed_loaded")) == 1


async def test_retention_purges_only_session_rows(sm: async_sessionmaker[AsyncSession]) -> None:
    async with sm() as s, s.begin():
        analytics.emit(s, "client:session_end", session_id="abcd1234abcd1234", props={"x": 1})
        analytics.emit(s, "item_uploaded", item_id=1)
    async with sm() as s, s.begin():
        await s.execute(
            text("UPDATE analytics_events SET created_at = now() - interval '400 days'")
        )
    purged = await purge_session_analytics(sm, days=365)
    assert purged == 1
    async with sm() as s:
        left = list((await s.scalars(select(AnalyticsEvent.event_type))).all())
    assert left == ["item_uploaded"]  # агрегатная строка живёт (D-34), псевдонимная — упокоена


# ── /admin/analytics/audience: люди + адопция гардероба/примерки ─────────────────────────────


async def test_audience_counts_real_users_and_adoption(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """«Всего пользователей» не считает посевных/модераторов/удалённых; примерки и гардероб
    считаются по операционным таблицам и только по живым обычным аккаунтам."""
    from datetime import UTC, datetime

    from app.models.enums import (
        BgStatus,
        CreditWallet,
        TryonCreditType,
        WardrobeDisplayMode,
        WardrobeSourceType,
    )
    from app.models.look import Look
    from app.models.tryon_credit import TryonCredit
    from app.models.wardrobe_item import WardrobeItem

    mod = await _user(sm, "+79990000201", moderator=True)
    alive = await _user(sm, "+79990000202")
    other = await _user(sm, "+79990000203")
    async with sm() as s, s.begin():
        s.add(User(phone="+79990000204", district="Хамовники", is_seed=True))
        s.add(User(phone="+79990000205", district="Хамовники", deleted_at=datetime.now(UTC)))
        # alive: примерка вещи (2 списания, одно ревертнуто) + купленный пакет
        s.add_all(
            [
                TryonCredit(
                    user_id=alive,
                    wallet=CreditWallet.TRYON,
                    type=TryonCreditType.SPEND,
                    amount=-1,
                    idempotency_key="spend:a",
                ),
                TryonCredit(
                    user_id=alive,
                    wallet=CreditWallet.TRYON,
                    type=TryonCreditType.SPEND,
                    amount=-1,
                    idempotency_key="spend:b",
                ),
                TryonCredit(
                    user_id=alive,
                    wallet=CreditWallet.TRYON,
                    type=TryonCreditType.SPEND_REVERT,
                    amount=1,
                    idempotency_key="spend:b:revert",
                ),
                TryonCredit(
                    user_id=alive,
                    wallet=CreditWallet.TRYON,
                    type=TryonCreditType.PURCHASE,
                    amount=10,
                    idempotency_key="purchase:p1",
                ),
            ]
        )
        # alive: гардероб из 2 вещей, 2 лука (один с результатом примерки), other: 1 вещь
        for uid, key in ((alive, "w1"), (alive, "w2"), (other, "w3")):
            s.add(
                WardrobeItem(
                    user_id=uid,
                    source_type=WardrobeSourceType.OWN,
                    original_photo_key=key,
                    bg_status=BgStatus.PENDING,
                    display_mode=WardrobeDisplayMode.AUTO,
                )
            )
        s.add(Look(user_id=alive, title="с примеркой", tryon_result_key="looks/r1.png"))
        s.add(Look(user_id=alive, title="без примерки"))

    headers, _ = _auth(mod)
    r = await api.get("/admin/analytics/audience", headers=headers)
    assert r.status_code == 200
    a = r.json()

    # 2 живых обычных (alive, other): посевной, удалённый и модератор не в счёте
    assert a["users_total"] == 2
    assert a["users_new_7d"] == 2
    assert sum(row["count"] for row in a["users_series"]) == 2

    assert a["tryon_item_users"] == 1
    assert a["tryon_item_total"] == 1  # 2 SPEND − 1 REVERT
    assert a["tryon_paid_users"] == 1
    assert a["tryon_look_users"] == 1
    assert a["tryon_look_total"] == 1
    assert a["wardrobe_users"] == 2
    assert a["wardrobe_items_total"] == 3
    assert a["look_users"] == 1
    assert a["looks_total"] == 2


async def test_audience_moderator_only(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    plain = await _user(sm, "+79990000206")
    headers, _ = _auth(plain)
    r = await api.get("/admin/analytics/audience", headers=headers)
    assert r.status_code == 403


# ── UTM-атрибуция: клик лендинга → регистрация (owner 2026-08-12) ────────────────────────────


async def test_acquisition_click_matches_new_user(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """POST /analytics/acquisition пишет клик с хэшем IP; match_registration штампует UTM в
    нового юзера с тем же IP; /audience показывает связку «клики + регистрации»."""
    from app.services import acquisition_service

    r = await api.post(
        "/analytics/acquisition",
        json={
            "utm_source": "offline",
            "utm_medium": "flyer",
            "utm_campaign": "cafe_kazan",
            "utm_content": "front",
            "platform": "get_android",
        },
    )
    assert r.status_code == 204

    uid = await _user(sm, "+79990000301")
    # ASGI-транспорт httpx даёт клиенту 127.0.0.1 — тот же IP, что записал эндпоинт выше.
    await acquisition_service.match_registration(sm, uid, "127.0.0.1")
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None
        assert u.acq_source == "offline"
        assert u.acq_campaign == "cafe_kazan"
        assert u.acq_content == "front"

    # Повторный матч не перезаписывает: источник — свойство прихода, не последнего клика.
    await api.post("/analytics/acquisition", json={"utm_source": "search"})
    await acquisition_service.match_registration(sm, uid, "127.0.0.1")
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.acq_source == "offline"

    mod = await _user(sm, "+79990000302", moderator=True)
    headers, _ = _auth(mod)
    a = (await api.get("/admin/analytics/audience", headers=headers)).json()
    rows = {(x["source"], x["content"]): x for x in a["acquisition"]}
    row = rows[("offline", "front")]
    assert row["users_total"] == 1
    assert row["clicks_14d"] == 1
    # Второй клик (search) без регистраций тоже виден.
    assert rows[("search", None)]["clicks_14d"] == 1
    assert rows[("search", None)]["users_total"] == 0


async def test_acquisition_no_click_leaves_user_unattributed(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    from app.services import acquisition_service

    uid = await _user(sm, "+79990000303")
    await acquisition_service.match_registration(sm, uid, "10.99.99.99")  # кликов с этого IP нет
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.acq_source is None


def test_screen_allowlist_covers_the_whole_navigation() -> None:
    """Экран приходит АВТОМАТИЧЕСКИ из имени роута (`App.tsx`, onStateChange), поэтому список на
    бэке обязан покрывать всю навигацию. Разъезжался он уже трижды: D-66 (гардероб), 09.08
    (ConsentGate) и 18.08 (BlockedUsers, Feedback) — каждый раз молча, дропом в лог.

    Тест читает сам навигатор, а не копию списка: копия разъедется так же, как разъехалось всё
    остальное."""
    import re
    from pathlib import Path

    from app.services.analytics import CLIENT_SCREENS

    nav = Path(__file__).resolve().parents[2] / "mobile/src/navigation/RootNavigator.tsx"
    if not nav.exists():  # бэкенд собирается и без мобилки рядом
        pytest.skip("mobile/ рядом нет")
    routes = set(re.findall(r'name="([A-Za-z0-9]+)"', nav.read_text()))
    # SWAP 2.0: вкладки и стек входа живут своими навигаторами.
    for extra in (
        "mobile/src/navigation/TabNavigator2.tsx",
        "mobile/src/screens/onboarding2/Onboarding2Navigator.tsx",
    ):
        path = Path(__file__).resolve().parents[2] / extra
        if path.exists():
            routes |= set(re.findall(r'name="([A-Za-z0-9]+)"', path.read_text()))
    # Контейнеры: getCurrentRoute отдаёт лист, а не их. «Add» — слот диска «+», на него не уходят.
    routes -= {"Tabs", "Onboarding2", "Add"}
    routes |= {"Feed", "Favorites", "Give", "Wardrobe", "Profile"}  # вкладки
    missing = routes - CLIENT_SCREENS
    assert not missing, f"экраны шлются, но дропаются как unknown_screen: {sorted(missing)}"


async def test_summary_counts_swipes_by_events_and_dau_sees_wardrobe(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Владелец-баг 2026-08-27 «числа врут», два инварианта разом.

    1. «Свайпы·7д (беру)» считаются по append-only журналу, НЕ по строкам favorites (те
       физически удаляются при анфаворите/конверсии в заявку и усыхали задним числом). С D-183
       (шаг 3а) журнал — решения колоды Даром (`item_interactions`), как у «активных».
       Мутационная защита: строк favorites здесь нет вовсе — откат счёта на favorites даёт 0.
    2. DAU видит юзера, который в этот день только завёл вещь в гардероб — раньше union
       активности гардероб не покрывал, и такой юзер в DAU не существовал.
    """
    from app.models.enums import InteractionOutcome, WardrobeSourceType
    from app.models.item_interaction import ItemInteraction
    from app.models.wardrobe_item import WardrobeItem

    keeper = await _user(sm, "+79996001041")
    mod = await _user(sm, "+79996001042", moderator=True)

    async with sm() as s, s.begin():
        # Сердечко в колоде осталось строкой журнала; сама строка favorites уже
        # сконвертировалась в заявку и удалена.
        s.add(
            ItemInteraction(
                user_id=keeper,
                category_key="TOPS",
                group_key="TOPS",
                outcome=InteractionOutcome.FAVORITE,
            )
        )
        s.add(
            WardrobeItem(
                user_id=keeper,
                source_type=WardrobeSourceType.OWN,
                original_photo_key="w/k.jpg",
            )
        )

    mh, _t = _auth(mod)
    summary = (await api.get("/admin/analytics/summary", headers=mh)).json()
    assert summary["swipes_7d_take"] == 1  # журнал жив, хотя favorites-строки нет
    assert summary["dau_today"] >= 1  # гардеробная активность видна в DAU


async def test_platform_capture_and_admin_breakdown(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Owner 2026-08-27 «кто на ios кто на android»: last_platform пишется из батча ТОЛЬКО при
    смене значения, коммитится даже когда весь батч отсеян allowlist'ом, мусор не проходит;
    audience отдаёт разбивку с явным null-бакетом."""
    uid = await _user(sm, "+79996001050")
    silent = await _user(sm, "+79996001053")  # ни одного батча → бакет «неизвестно»
    mod = await _user(sm, "+79996001051", moderator=True)
    assert silent  # noqa: S101 — важен сам факт существования юзера без платформы
    headers, _t = _auth(uid)

    # Батч целиком из неизвестных событий (старый APK) — но платформа обязана закоммититься.
    r = await api.post(
        "/analytics/batch",
        json={
            "launch_id": "launch-plat-0001",
            "platform": "ios",
            "events": [{"type": "client:unknown_junk", "client_event_id": "evt-plat-0001"}],
        },
        headers=headers,
    )
    assert r.status_code == 204
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.last_platform == "ios"

    # Мусорная платформа не затирает значение.
    await api.post(
        "/analytics/batch",
        json={
            "launch_id": "launch-plat-0002",
            "platform": "web-junk",
            "events": [{"type": "client:feed_opened", "client_event_id": "evt-plat-0002"}],
        },
        headers=headers,
    )
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.last_platform == "ios"

    mh, _t = _auth(mod)
    audience = (await api.get("/admin/analytics/audience", headers=mh)).json()
    buckets = {row["platform"]: row["users_total"] for row in audience["platform_breakdown"]}
    assert buckets.get("ios") == 1
    assert buckets.get(None) == 1  # юзер без единого батча — честное «неизвестно», не исключён


async def test_app_version_capture_and_admin_breakdown(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """D-161 «кто на какой версии апки сидит»: сборка и OTA пишутся из батча, кривые значения
    не роняют батч (422 погасил бы всю аналитику), день активности — только датой (D-60);
    audience разбивает людей по платформе × сборке × OTA и отделяет активных за 7 дней."""
    ota_user = await _user(sm, "+79996001060")
    embedded = await _user(sm, "+79996001061")
    dormant = await _user(sm, "+79996001062")
    await _user(sm, "+79996001063")  # ни одного батча → строка «версия неизвестна»
    mod = await _user(sm, "+79996001064", moderator=True)
    ota = "0B1C2D3E-4F50-4a6b-8c7d-9e0f1a2b3c4d"

    async def send(uid: int, n: int, **fields: object) -> None:
        headers, _t = _auth(uid)
        r = await api.post(
            "/analytics/batch",
            json={
                "launch_id": f"launch-ver-{n:04d}",
                "platform": "android",
                "events": [{"type": "client:unknown_junk", "client_event_id": f"evt-ver-{n:04d}"}],
                **fields,
            },
            headers=headers,
        )
        assert r.status_code == 204

    await send(
        ota_user,
        1,
        app_version="0.1.3",
        update_id=ota,
        update_created_at="2026-09-24T11:05:00.000Z",
    )
    await send(embedded, 2, app_version="0.1.2", update_id=None)
    await send(dormant, 3, app_version="0.1.0")
    async with sm() as s:
        u = await s.get(User, ota_user)
        assert u is not None
        assert (u.last_app_version, u.last_update_id) == ("0.1.3", ota.lower())
        assert u.last_update_created_at is not None and u.last_update_created_at.day == 24
        assert u.last_app_seen_on is not None  # дата, не время: см. колонку
        d = await s.get(User, dormant)
        assert d is not None
        d.last_app_seen_on = d.last_app_seen_on.replace(year=2025)  # type: ignore[union-attr]
        await s.commit()

    # Мусор и чужой формат версии (fingerprint-хэш) — не 422 и не затирают записанное.
    await send(ota_user, 4, app_version="a" * 40, update_id="x" * 64, update_created_at="junk")
    await send(ota_user, 5, app_version="latest")
    async with sm() as s:
        u = await s.get(User, ota_user)
        assert u is not None and (u.last_app_version, u.last_update_id) == ("0.1.3", ota.lower())

    # Дата OTA из будущего не пишется, сам id — да.
    await send(
        embedded, 6, app_version="0.1.2", update_id=ota, update_created_at="2099-01-01T00:00:00Z"
    )
    async with sm() as s:
        e = await s.get(User, embedded)
        assert (
            e is not None and e.last_update_id == ota.lower() and e.last_update_created_at is None
        )
    await send(embedded, 7, app_version="0.1.2", update_id=None)

    # D-183, шаг 3а: «открывали» (батч телеметрии) и «активные» (действие) — разные числа. У
    # OTA-юзера есть действие (вещь в гардероб), у юзера встроенного бандла — только заходы.
    from app.models.enums import WardrobeSourceType
    from app.models.wardrobe_item import WardrobeItem

    async with sm() as s, s.begin():
        s.add(
            WardrobeItem(
                user_id=ota_user, source_type=WardrobeSourceType.OWN, original_photo_key="w/v.jpg"
            )
        )

    mh, _t = _auth(mod)
    rows = (await api.get("/admin/analytics/audience", headers=mh)).json()["version_breakdown"]
    got = [
        (
            r["platform"],
            r["app_version"],
            r["update_id"],
            r["users_total"],
            r["opened_7d"],
            r["active_7d"],
        )
        for r in rows
    ]
    assert got[:3] == [
        ("android", "0.1.3", ota.lower(), 1, 1, 1),
        ("android", "0.1.2", None, 1, 1, 0),  # открывала, но ничего не сделала
        ("android", "0.1.0", None, 1, 0, 0),  # старая сборка, но человек пропал: не «сидит»
    ]
    assert (None, None, None, 1, 0, 0) in got[3:]  # без батча — честное «неизвестно»


async def test_admin_bot_funnel_endpoint(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    mod = await _user(sm, "+79996001052", moderator=True)
    async with sm() as s, s.begin():
        analytics.emit(s, "bot_nudge:sent", props={"wallet": "tryon"})
        analytics.emit(s, "bot_nudge:not_linked", props={"wallet": "tryon"})
        analytics.emit(s, "tg_code_delivered")

    mh, _t = _auth(mod)
    r = await api.get("/admin/analytics/bot", headers=mh)
    assert r.status_code == 200
    body = r.json()
    w = body["window_all"]
    by = {st["key"]: st["count"] for st in w["by_outcome"]}
    assert by["sent"] == 1 and by["not_linked"] == 1
    assert w["delivered_total"] == 1 and w["attempts_total"] == 2
    codes = {st["key"]: st["count"] for st in body["login_codes_14d"]["stages"]}
    assert codes["delivered"] == 1
    assert set(body["connected"]) == {"users_total", "active", "blocked", "disabled"}
