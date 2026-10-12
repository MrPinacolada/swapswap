"""P2/P3/P5 (marketing/ads/2026-09-07-plan/code-fixes.md): utm_term, клик-идентификатор,
публичный pre-auth канал телеметрии и бессрочный агрегат кликов.

Что проверяется и почему именно это:
- новые поля доезжают до строки и режутся МОЛЧА (аналитика не роняет скачивание, G-01);
- незнакомое имя клик-идентификатора дропает ПАРУ, а не пишет мусор в ключ выгрузки;
- разрыв §0: кампания без источника больше не числится неатрибуцированной;
- публичный канал не принимает ни session_end, ни лишних props, ни больше 10 событий за батч;
- ip_hash стал HMAC — смена секрета меняет хэш (то есть секрет в нём реально участвует);
- агрегат заполняется ДО чистки и пересчитывается идемпотентно.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.acquisition_click import AcquisitionClick, AcquisitionDaily
from app.models.analytics_event import AnalyticsEvent
from app.models.pickup_request import PickupRequest
from app.models.user import User
from app.services import acquisition_service, analytics


async def _user(sm: async_sessionmaker, phone: str, *, moderator: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники", is_moderator=moderator)
        s.add(u)
        await s.flush()
        return u.id


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _clicks(sm: async_sessionmaker) -> list[AcquisitionClick]:
    async with sm() as s:
        return list((await s.scalars(select(AcquisitionClick))).all())


# ── P2.1: новые поля клика ───────────────────────────────────────────────────────────────────


async def test_click_records_term_and_click_id(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    r = await api.post(
        "/analytics/acquisition",
        json={
            "utm_source": "yandex",
            "utm_medium": "cpc",
            "utm_campaign": "search",
            "utm_content": "12345678",
            "utm_term": "отдать вещи даром казань",
            "click_id": "ABC123",
            "click_id_kind": "yclid",
            "platform": "get_android",
        },
    )
    assert r.status_code == 204
    (click,) = await _clicks(sm)
    assert click.utm_term == "отдать вещи даром казань"
    assert click.click_id == "ABC123" and click.click_id_kind == "yclid"


async def test_click_clips_long_values_silently(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """A1-AC-06: 500 знаков → 204 и обрезка, а не 422. Возврат ошибки здесь означал бы, что
    длинная ключевая фраза ломает скачивание."""
    r = await api.post(
        "/analytics/acquisition",
        json={"utm_term": "ф" * 500, "click_id": "z" * 500, "click_id_kind": "gclid"},
    )
    assert r.status_code == 204
    (click,) = await _clicks(sm)
    assert click.utm_term is not None and len(click.utm_term) == 128
    assert click.click_id is not None and len(click.click_id) == 128


async def test_unknown_click_id_kind_drops_the_pair(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Имя не из allowlist → не пишем ни имя, ни значение: пара без вида бесполезна, а доверять
    произвольному имени нельзя (по нему потом пошла бы выгрузка в кабинет площадки)."""
    r = await api.post(
        "/analytics/acquisition",
        json={"utm_source": "vk_ads", "click_id": "XYZ", "click_id_kind": "evil_param"},
    )
    assert r.status_code == 204
    (click,) = await _clicks(sm)
    assert click.click_id is None and click.click_id_kind is None
    assert click.utm_source == "vk_ads"  # остальное записалось


async def test_old_landing_payload_still_works(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """G-02: старый кэш лендинга новых полей не знает — 204, NULL, без ошибок."""
    r = await api.post("/analytics/acquisition", json={"utm_source": "offline"})
    assert r.status_code == 204
    (click,) = await _clicks(sm)
    assert click.utm_term is None and click.click_id is None


# ── P2.7: ip_hash — HMAC, а не голый sha256 ──────────────────────────────────────────────────


def test_ip_hash_depends_on_the_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    """Если хэш не меняется со сменой секрета, значит секрет в нём не участвует — а это ровно
    та ситуация, которую legal-гейт §2.1 назвал «псевдонимизацией на бумаге»."""
    settings = get_settings()
    monkeypatch.setattr(settings, "acquisition_ip_hmac_secret", "secret-one" * 4)
    first = acquisition_service.ip_hash("203.0.113.7")
    monkeypatch.setattr(settings, "acquisition_ip_hmac_secret", "secret-two" * 4)
    second = acquisition_service.ip_hash("203.0.113.7")
    assert first != second
    # И это не sha256(ip): иначе ключ можно было бы просто не знать.
    import hashlib

    assert first != hashlib.sha256(b"203.0.113.7").hexdigest()


# ── P2.2/§0: кампания без источника больше не «неатрибуцированная» ───────────────────────────


async def test_campaign_without_source_is_attributed(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Директ размечает ссылки БЕЗ utm_source. Раньше такой человек одновременно выпадал из
    разбивки по источникам и попадал в users_unattributed — знаменатель врал в обе стороны."""
    await api.post(
        "/analytics/acquisition",
        json={"utm_campaign": "search", "utm_content": "111", "utm_term": "куда отдать вещи"},
    )
    uid = await _user(sm, "+79990000401")
    await acquisition_service.match_registration(sm, uid, "127.0.0.1")
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None
        assert u.acq_source is None and u.acq_campaign == "search"
        assert u.acq_term == "куда отдать вещи"

    mod = await _user(sm, "+79990000402", moderator=True)
    a = (await api.get("/admin/analytics/audience", headers=_auth(mod))).json()
    assert a["users_unattributed"] == 0  # модератор в `real` не входит, юзер атрибуцирован
    rows = {(r["source"], r["campaign"]): r for r in a["acquisition"]}
    assert rows[(None, "search")]["users_total"] == 1
    # P2.5: срез по фразам + честная подпись окна кликов.
    terms = {r["term"]: r for r in a["acquisition_terms"]}
    assert terms["куда отдать вещи"]["clicks_14d"] == 1
    assert terms["куда отдать вещи"]["users_14d"] == 1
    assert a["clicks_window_days"] == get_settings().acquisition_clicks_retention_days


async def test_second_login_does_not_restamp(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """A1-AC-04: инвариант «штамп один раз» пережил смену критерия. Раньше он держался на
    `acq_source IS NULL`, то есть человека с одной лишь кампанией переклеймили бы заново."""
    await api.post("/analytics/acquisition", json={"utm_campaign": "search"})
    uid = await _user(sm, "+79990000403")
    await acquisition_service.match_registration(sm, uid, "127.0.0.1")
    await api.post("/analytics/acquisition", json={"utm_source": "vk_ads", "utm_campaign": "new"})
    await acquisition_service.match_registration(sm, uid, "127.0.0.1")
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.acq_campaign == "search" and u.acq_source is None


# ── P2.4: метки в заявке с /zaberem ──────────────────────────────────────────────────────────


async def test_pickup_request_stores_utm(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    r = await api.post(
        "/pickup-requests",
        json={
            "contact_name": "Аня",
            "phone": "+79990000501",
            "city": "Казань",
            "items_estimate": "UP_TO_5",
            "utm_source": "yandex",
            "utm_medium": "cpc",
            "utm_campaign": "zaberem",
            "utm_term": "вывоз вещей",
            "click_id": "YCL-1",
            "click_id_kind": "yclid",
        },
    )
    assert r.status_code == 201, r.text
    async with sm() as s:
        row = (await s.scalars(select(PickupRequest))).one()
        assert row.utm_source == "yandex" and row.utm_campaign == "zaberem"
        assert row.utm_term == "вывоз вещей"
        assert row.click_id == "YCL-1" and row.click_id_kind == "yclid"


async def test_pickup_request_without_utm_is_not_blocked(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Отсутствие меток лид НЕ блокирует, а незнакомый вид клик-идентификатора дропает пару —
    заявка важнее строки в отчёте."""
    r = await api.post(
        "/pickup-requests",
        json={
            "contact_name": "Оля",
            "phone": "+79990000502",
            "city": "Казань",
            "items_estimate": "UP_TO_5",
            "click_id": "XYZ",
            "click_id_kind": "unknown_param",
        },
    )
    assert r.status_code == 201, r.text
    async with sm() as s:
        row = (await s.scalars(select(PickupRequest))).one()
        assert row.utm_source is None
        assert row.click_id is None and row.click_id_kind is None


@pytest.mark.parametrize(
    "pair",
    [
        {"click_id_kind": "yclid"},  # вид без значения
        {"click_id": "YCL-1"},  # значение без вида
    ],
)
async def test_half_a_click_id_is_never_stored(
    api: httpx.AsyncClient, sm: async_sessionmaker, pair: dict[str, str]
) -> None:
    """Код-ревью 2026-09-07 (L-2): пара «значение + вид» неделима в ОБЕ стороны и в обоих
    контурах. Раньше клик писал вид без значения (в отчёте появлялась площадка, которой в этом
    визите не было), а заявка самовывоза - наоборот, значение без вида.
    """
    assert (await api.post("/analytics/acquisition", json=pair)).status_code == 204
    (click,) = await _clicks(sm)
    assert click.click_id is None and click.click_id_kind is None

    r = await api.post(
        "/pickup-requests",
        json={
            "contact_name": "Ира",
            "phone": "+79990000503",
            "city": "Казань",
            "items_estimate": "UP_TO_5",
            **pair,
        },
    )
    assert r.status_code == 201, r.text
    async with sm() as s:
        row = (await s.scalars(select(PickupRequest))).one()
        assert row.click_id is None and row.click_id_kind is None


# ── P3: публичный pre-auth канал ─────────────────────────────────────────────────────────────


def _pub(events: list[dict[str, object]], launch: str = "launch-pub-0001") -> dict[str, object]:
    return {"launch_id": launch, "platform": "android", "events": events}


async def test_public_batch_accepts_allowlisted_events(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    r = await api.post(
        "/analytics/public-batch",
        json=_pub(
            [
                {"type": "client:app_open", "client_event_id": "pub-open-0001"},
                {
                    "type": "client:screen_view",
                    "client_event_id": "pub-scr-00001",
                    "props": {"screen": "Phone"},
                },
            ]
        ),
    )
    assert r.status_code == 204, r.text
    async with sm() as s:
        rows = list((await s.scalars(select(AnalyticsEvent))).all())
    assert {r.event_type for r in rows} == {"client:app_open", "client:screen_view"}
    sid = analytics.launch_hash("launch-pub-0001")
    assert all(r.session_id == sid for r in rows)
    assert all(r.props is not None and r.props["launch_id"] == "launch-pub-0001" for r in rows)


async def test_public_batch_never_accepts_session_end(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """A3-AC-03: единственное событие, кормящее KPI, публично не принимается никогда — иначе
    открытая ручка записи становится открытой ручкой подделки KPI.

    props строкой, а не числом: с код-ревью 2026-09-07 публичная схема принимает в props только
    строки (M-2), и число дало бы 422 раньше, чем сработал бы allowlist типов - то есть тест
    проверял бы не то, ради чего написан.
    """
    r = await api.post(
        "/analytics/public-batch",
        json=_pub(
            [
                {
                    "type": "client:session_end",
                    "client_event_id": "pub-kpi-00001",
                    "props": {"swipes_take": "999"},
                }
            ]
        ),
    )
    assert r.status_code == 204
    async with sm() as s:
        assert list((await s.scalars(select(AnalyticsEvent))).all()) == []


@pytest.mark.parametrize(
    "event",
    [
        # ПД-подобный ключ в props → дроп события целиком, а не вычистка ключа (A3-AC-04).
        {
            "type": "client:screen_view",
            "client_event_id": "pub-pd-000001",
            "props": {"screen": "Phone", "phone": "+79990000000"},
        },
        # Экран вне pre-auth подмножества (A3-AC-05): Feed без токена человек не видит.
        {
            "type": "client:screen_view",
            "client_event_id": "pub-feed-00001",
            "props": {"screen": "Feed"},
        },
        # Тип не из pre-auth allowlist, хотя в основном он есть.
        {"type": "client:feed_opened", "client_event_id": "pub-feed-00002"},
        # Лишний ключ в props — дроп, даже если он безобиден.
        {
            "type": "client:app_open",
            "client_event_id": "pub-extra-0001",
            "props": {"whatever": "1"},
        },
    ],
)
async def test_public_batch_drops_everything_else(
    api: httpx.AsyncClient, sm: async_sessionmaker, event: dict[str, object]
) -> None:
    assert (await api.post("/analytics/public-batch", json=_pub([event]))).status_code == 204
    async with sm() as s:
        assert list((await s.scalars(select(AnalyticsEvent))).all()) == []


@pytest.mark.parametrize("screen", [{"a": 1}, ["Phone"]])
async def test_public_batch_refuses_unhashable_prop_value_without_500(
    api: httpx.AsyncClient, sm: async_sessionmaker, screen: object
) -> None:
    """Security review 2026-09-07: `props.get("screen") not in FROZENSET` роняло `TypeError:
    unhashable type` — то есть телом из двух строк и БЕЗ токена публичная ручка отдавала 500 с
    трейсбэком в лог (а логи выдаются наружу `/admin/logs/dump`).

    Проверяется главное: не 500 и не строка в БД. Код при этом с код-ревью 2026-09-07 (M-2) стал
    422 вместо 204: props публичного канала теперь `dict[str, str]` (≤2 ключей, значения ≤32),
    и словарь в значении - структурная невалидность тела, а не бизнес-невалидность события.
    Размен описан в схеме `PublicClientEventIn`: клиент этого канала наш и шлёт только строки.
    """
    r = await api.post(
        "/analytics/public-batch",
        json=_pub(
            [
                {
                    "type": "client:screen_view",
                    "client_event_id": "pub-unhash-01",
                    "props": {"screen": screen},
                }
            ]
        ),
    )
    assert r.status_code == 422, r.text
    async with sm() as s:
        assert list((await s.scalars(select(AnalyticsEvent))).all()) == []


@pytest.mark.parametrize("screen", [{"a": 1}, ["Phone"]])
async def test_authorized_batch_survives_unhashable_prop_value(
    api: httpx.AsyncClient, sm: async_sessionmaker, screen: object
) -> None:
    """H-1 на АВТОРИЗОВАННОМ канале: там `props` остаётся `dict[str, Any]` (батчи шлют APK
    разных возрастов, и 422 за формат одного поля уронил бы весь батч старой сборки), поэтому
    гард `_key` - единственное, что стоит между непримитивом и 500-й. Проверяем именно его."""
    uid = await _user(sm, "+79990000802")
    r = await api.post(
        "/analytics/batch",
        json={
            "launch_id": "launch-unhash-1",
            "events": [
                {
                    "type": "client:screen_view",
                    "client_event_id": "evt-unhash-01",
                    "props": {"screen": screen},
                }
            ],
        },
        headers=_auth(uid),
    )
    assert r.status_code == 204, r.text
    async with sm() as s:
        assert list((await s.scalars(select(AnalyticsEvent))).all()) == []


async def test_public_batch_rejects_client_event_id_outside_charset(
    api: httpx.AsyncClient,
) -> None:
    """M-6: `client_event_id` уезжает в имя ключа Valkey. Пробелы и переводы строк в именах
    ключей делают дампы неразбираемыми; uuid v4 мобилки в набор укладывается."""
    body = _pub([{"type": "client:app_open", "client_event_id": "pub id\n0001"}])
    assert (await api.post("/analytics/public-batch", json=body)).status_code == 422


async def test_public_batch_rejects_oversized_props(api: httpx.AsyncClient) -> None:
    """M-2: потолка размера тела в проекте нет ни в middleware, ни в edge-конфиге репозитория,
    поэтому размер полезной нагрузки события ограничивает схема: ≤2 ключей и ≤32 символа в
    значении. Иначе десять событий с многомегабайтным props парсились бы в память целиком."""
    for props in ({"screen": "P" * 33}, {"screen": "Phone", "platform": "android", "x": "y"}):
        body = _pub(
            [{"type": "client:screen_view", "client_event_id": "pub-big-00001", "props": props}]
        )
        assert (await api.post("/analytics/public-batch", json=body)).status_code == 422


async def test_public_batch_rejects_launch_id_outside_charset(api: httpx.AsyncClient) -> None:
    """`launch_id` — единственное свободное значение, которое неаутентифицированный клиент кладёт
    в JSONB `props`. Набор символов закрыт (uuid клиента в него укладывается)."""
    body = _pub([{"type": "client:app_open", "client_event_id": "pub-lid-00001"}])
    body["launch_id"] = "<script>alert(1)</script>"
    assert (await api.post("/analytics/public-batch", json=body)).status_code == 422


async def test_public_batch_global_daily_cap_is_a_silent_drop(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Общий потолок поверх окна по IP и квоты на запуск: оба обходятся ротацией (адрес дёшев,
    `launch_id` выбирает клиент). Упёрлись — тихий дроп и 204, не 429."""
    monkeypatch.setattr(get_settings(), "public_analytics_global_per_day", 2)
    for i in range(4):
        r = await api.post(
            "/analytics/public-batch",
            json=_pub(
                [{"type": "client:app_open", "client_event_id": f"pub-gcap-{i:05d}"}],
                launch=f"launch-gcap-{i:04d}",
            ),
        )
        assert r.status_code == 204, r.text
    async with sm() as s:
        assert len(list((await s.scalars(select(AnalyticsEvent))).all())) == 2


async def test_public_batch_rejects_oversized_batch(api: httpx.AsyncClient) -> None:
    """Больше 10 событий — структурная невалидность, то есть 422 на запрос (не тихий дроп):
    столько на пути из трёх экранов взяться неоткуда."""
    events = [
        {"type": "client:app_open", "client_event_id": f"pub-many-{i:05d}"} for i in range(11)
    ]
    assert (await api.post("/analytics/public-batch", json=_pub(events))).status_code == 422


async def test_public_batch_rate_limits_by_ip(api: httpx.AsyncClient) -> None:
    """A3-AC-06: 31-й запрос с одного IP за минуту → 429, сервер жив."""
    codes = set()
    for i in range(32):
        r = await api.post(
            "/analytics/public-batch",
            json=_pub(
                [{"type": "client:app_open", "client_event_id": f"pub-rl-{i:06d}"}],
                launch=f"launch-rl-{i:04d}",
            ),
        )
        codes.add(r.status_code)
    assert codes == {204, 429}


async def test_public_batch_launch_daily_cap_is_a_silent_drop(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Сверх десяти принятых событий на один запуск — тихий дроп и 204, а не 429: отказ научил
    бы клиент ретраить то, что и так избыточно."""
    for i in range(15):
        r = await api.post(
            "/analytics/public-batch",
            json=_pub([{"type": "client:app_open", "client_event_id": f"pub-cap-{i:06d}"}]),
        )
        assert r.status_code == 204
    async with sm() as s:
        rows = list((await s.scalars(select(AnalyticsEvent))).all())
    assert len(rows) == 10


async def test_quota_drop_does_not_burn_the_client_event_id(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M-5: событие, отбитое суточной квотой запуска, не должно «сжигать» свой id.

    Дедуп-ключ ставится ДО квоты (иначе сетевой ретрай уже принятого батча съедал бы бюджет
    запуска), поэтому при отказе он снимается. Пока он оставался лежать 48 часов, честный
    ретрай - единственный сценарий, ради которого дедуп и существует - молча терялся.
    """
    monkeypatch.setattr(get_settings(), "public_analytics_launch_per_day", 1)
    body = _pub(
        [
            {"type": "client:app_open", "client_event_id": "pub-m5-000001"},
            {"type": "client:app_open", "client_event_id": "pub-m5-000002"},
        ]
    )
    assert (await api.post("/analytics/public-batch", json=body)).status_code == 204
    # Порог подняли (ровно то, что A3-FR-06 предписывает сделать через сутки после выката) -
    # и отбитое квотой событие доезжает повторной отправкой.
    monkeypatch.setattr(get_settings(), "public_analytics_launch_per_day", 10)
    assert (await api.post("/analytics/public-batch", json=body)).status_code == 204
    async with sm() as s:
        rows = list((await s.scalars(select(AnalyticsEvent))).all())
    assert len(rows) == 2  # первое не задвоилось, второе доехало


async def test_public_batch_dedups_in_its_own_namespace(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    body = _pub([{"type": "client:app_open", "client_event_id": "pub-dedup-001"}])
    assert (await api.post("/analytics/public-batch", json=body)).status_code == 204
    assert (await api.post("/analytics/public-batch", json=body)).status_code == 204
    async with sm() as s:
        assert len(list((await s.scalars(select(AnalyticsEvent))).all())) == 1


async def test_app_entry_funnel_counts_launches(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """P3.5: три ряда по уникальным запускам + текстовая пометка, что это НЕ одна воронка с SMS."""
    for i in range(2):
        await api.post(
            "/analytics/public-batch",
            json=_pub(
                [
                    {"type": "client:app_open", "client_event_id": f"pub-fn-o-{i:05d}"},
                    {
                        "type": "client:screen_view",
                        "client_event_id": f"pub-fn-p-{i:05d}",
                        "props": {"screen": "Phone"},
                    },
                ],
                launch=f"launch-funnel-{i:04d}",
            ),
        )
    mod = await _user(sm, "+79990000601", moderator=True)
    body = (await api.get("/admin/analytics/funnels", headers=_auth(mod))).json()
    stages = {st["key"]: st["count"] for st in body["app_entry"]}
    assert stages["app_open"] == 2 and stages["screen_phone"] == 2
    assert stages["screen_code"] == 0
    assert "не одна воронка" in body["app_entry_note"]


# ── P6: шестой разъезд allowlist'ов ──────────────────────────────────────────────────────────


async def test_ota_reload_failed_is_accepted(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Мобилка шлёт его с релиза OtaReloadHost, а сервер дропал молча. Пока такое событие
    дропается, отчёт «сколько событий доехало» врёт, и релизный рассинхрон неотличим от провала
    кампании (code-fixes.md §6.2)."""
    uid = await _user(sm, "+79990000801")
    r = await api.post(
        "/analytics/batch",
        json={
            "launch_id": "launch-ota-0001",
            "events": [{"type": "client:ota_reload_failed", "client_event_id": "evt-ota-00001"}],
        },
        headers=_auth(uid),
    )
    assert r.status_code == 204
    async with sm() as s:
        rows = list(
            (
                await s.scalars(
                    select(AnalyticsEvent).where(
                        AnalyticsEvent.event_type == "client:ota_reload_failed"
                    )
                )
            ).all()
        )
    assert len(rows) == 1


async def test_ota_update_stage_is_accepted(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    """Жёсткое OTA (12.10): стадии экрана обновления — метрика здоровья выката. Дроп здесь означал
    бы, что доля таймаутов и сбоев невидима ровно тогда, когда она нужна."""
    uid = await _user(sm, "+79990000802")
    r = await api.post(
        "/analytics/batch",
        json={
            "launch_id": "launch-ota-0002",
            "events": [
                {
                    "type": "client:ota_update",
                    "client_event_id": "evt-ota-00002",
                    "props": {"stage": "timeout", "cold": True, "ms": 8000},
                }
            ],
        },
        headers=_auth(uid),
    )
    assert r.status_code == 204
    async with sm() as s:
        rows = list(
            (
                await s.scalars(
                    select(AnalyticsEvent).where(AnalyticsEvent.event_type == "client:ota_update")
                )
            ).all()
        )
    assert len(rows) == 1
    assert rows[0].props is not None and rows[0].props.get("stage") == "timeout"


# ── P5.1: агрегат кликов ─────────────────────────────────────────────────────────────────────


async def test_rollup_daily_fills_aggregate_and_is_idempotent(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    for _ in range(3):
        await api.post(
            "/analytics/acquisition",
            json={"utm_source": "yandex", "utm_medium": "cpc", "utm_campaign": "search"},
        )
    uid = await _user(sm, "+79990000701")
    await acquisition_service.match_registration(sm, uid, "127.0.0.1")
    # Сдвигаем клики и регистрацию во ВЧЕРА: сегодняшние сутки ещё идут, и с код-ревью
    # 2026-09-07 они не сворачиваются (иначе в бессрочную таблицу уехало бы заведомо неполное
    # число). Вчера - первые полные сутки, которые джоба видит.
    yesterday = datetime.now(UTC) - timedelta(days=1)
    async with sm() as s, s.begin():
        await s.execute(update(AcquisitionClick).values(created_at=yesterday))
        await s.execute(update(User).where(User.id == uid).values(created_at=yesterday))

    assert await acquisition_service.rollup_daily(sm, days=8) == 1
    # Повторный прогон (догоняющий запуск, второй воркер) не удваивает числа.
    await acquisition_service.rollup_daily(sm, days=8)
    async with sm() as s:
        row = (await s.scalars(select(AcquisitionDaily))).one()
    assert row.clicks == 3 and row.attributed_users == 1
    assert row.utm_source == "yandex" and row.utm_content == ""  # метки без NULL под индексом
    assert row.day == yesterday.date()


async def test_rollup_folds_only_whole_utc_days(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Граничный день окна (код-ревью 2026-09-07, rollup_daily).

    Было `since = now - retention`: граница резала самые старые сутки посередине, их утренние
    клики в агрегат не попадали, а upsert затирал этим огрызком полное число прошлого прогона.
    Дальше сырьё удалялось - и заниженное число оставалось в бессрочной таблице навсегда.

    Проверяем ровно границы: клик за секунду ДО начала окна (это уже предыдущие сутки) и за
    секунду ПОСЛЕ (первая секунда окна - та самая, которую старая граница теряла), плюс вечерний
    клик тех же суток и клик «сегодня», который сворачивать рано.
    """
    monkeypatch.setattr(get_settings(), "acquisition_clicks_retention_days", 7)
    now = datetime.now(UTC)
    midnight = datetime.combine(now.date(), time.min, tzinfo=UTC)
    # Первые сутки, целиком пережившие чистку: `cleanup_clicks` режет по now-7д, то есть
    # посередине суток (now-7д), значит целы только сутки начиная со следующих.
    oldest = midnight - timedelta(days=6)
    async with sm() as s, s.begin():
        for at in (
            oldest - timedelta(seconds=1),
            oldest + timedelta(seconds=1),
            oldest + timedelta(hours=23, minutes=59),
            now,
        ):
            s.add(AcquisitionClick(ip_hash="h" * 64, utm_source="yandex", created_at=at))

    assert await acquisition_service.rollup_daily(sm, days=8) == 1
    await acquisition_service.rollup_daily(sm, days=8)  # идемпотентно и на границе
    async with sm() as s:
        row = (await s.scalars(select(AcquisitionDaily))).one()
    assert row.day == oldest.date()
    assert row.clicks == 2  # обе секунды внутри окна, соседние сутки не задеты


async def test_cleanup_reads_the_retention_setting(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P5.1: срок в коде — настройка, а не константа (срок в Политике и срок в коде обязаны
    быть одним числом). Поведение по умолчанию прежнее: 7 дней."""
    async with sm() as s, s.begin():
        s.add(
            AcquisitionClick(
                ip_hash="x" * 64,
                created_at=datetime.now(UTC) - timedelta(days=9),
            )
        )
    monkeypatch.setattr(get_settings(), "acquisition_clicks_retention_days", 30)
    assert await acquisition_service.cleanup_clicks(sm) == 0  # 9 дней < 30 → живёт
    monkeypatch.setattr(get_settings(), "acquisition_clicks_retention_days", 7)
    assert await acquisition_service.cleanup_clicks(sm) == 1
