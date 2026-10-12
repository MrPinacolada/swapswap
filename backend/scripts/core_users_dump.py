#!/usr/bin/env python3
# ruff: noqa: S608, E501 — SQL собирается из констант модуля и liveness_dump; строки SQL длинные.
"""Ядро: самые возвращающиеся люди за 30 дней, по объекту на человека (запрос владельца 12.10,
«что делает ядро»). Отбор тот же, что у корзины «4–9 дней» дашборда «Пульс»: дней со свайпами в
любой ленте за 30 дней не меньше MIN_DAYS (4), день по Москве, свайп — сердечко или пропуск Shop,
сердечко или смахивание Даром (`app/services/activity.py`: `ACTIONS` / `SWIPE_KEYS`).

ЗАПУСК В КОНТЕЙНЕРЕ (Coolify → терминал ресурса backend, рядом должен лежать liveness_dump.py):

    python scripts/core_users_dump.py > /tmp/core.json && cat /tmp/core.json
    MIN_DAYS=3 python scripts/core_users_dump.py          # порог дней со свайпами
    SHOW_IDS=1 python scripts/core_users_dump.py          # добавить user_id (только для себя, не пересылать)

КОГО СЧИТАЕМ. В отличие от дашборда, команда и посевные аккаунты НЕ выбрасываются, а помечаются
(`profile.is_team`); `meta.count_dashboard` — сколько из списка совпадает с дашбордом. «Команда» —
всё, что `activity.counted_where` выносит из счёта, кроме посева: учётки CRM, модераторы, номера
команды, демо-аккаунт.

ПРИВАТНОСТЬ. Ни телефона, ни имени, ни Telegram, ни координат. Идентификатор — `id`, HMAC от
user_id на jwt_secret: стабилен между прогонами, без секрета не обращается. Текста поисковых
запросов в базе нет (legal 02.10), выгружаются только оси поиска.

СОБЫТИЯ ПРИЛОЖЕНИЯ (`client:*`: заходы, экраны, нажатия, открытия товара, примерка, конец ленты).
С D-183 строка события несёт человека псевдонимом `actor_id` = HMAC(`ANALYTICS_ACTOR_KEY`,
user_id). Ключ задан — скрипт считает `actor_id` каждого человека ТЕМ ЖЕ кодом, что бэк
(`app.services.analytics.actor_id_for`), и заполняет поля из его строк (`ACTOR_FIELDS`); сам
`actor_id` в выгрузку не попадает. Строк с человеком нет раньше выката D-183 (а событий волны 2 —
раньше её OTA): окно таких полей начинается с первой такой строки, причина — в `meta.no_data`.
Ключа нет (или скрипт запущен вне контейнера) — поля null, причина в `meta.no_data`, как до D-183.
Только чтение: транзакция READ ONLY.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import random
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from liveness_dump import _resolve_url  # noqa: E402

# Действия и «кого считаем» — одно определение с CRM и liveness_dump (D-183).
from app.services.activity import (  # noqa: E402
    ACTIONS,
    SWIPE_KEYS,
    TZ,
    counted_where,
    raw_union_sql,
)

WINDOW = 30
LABEL = {key: label for key, label, _s in ACTIONS}

#: Поля из событий приложения, которые считаются по человеку (D-183), — и откуда каждое.
ACTOR_FIELDS: dict[str, str] = {
    "sessions": "заходы: число разных episode_id в строках человека",
    "session_median_sec": "медиана длины захода: client:session_end.duration_sec",
    "session_max_sec": "самый длинный заход: client:session_end.duration_sec",
    "start_feed_share": "с какой ленты начинался заход: первое в заходе из client:shop_view (position), client:feed_opened (Даром), client:feed_switch (from), client:deck_end (feed); заход без них — unknown (тёплый возврат на тот же экран ленту заново не показывает)",
    "product_opens": "открытия товара по источнику: client:product_open ∪ client:shop_card_tap (старые бандлы), props.source",
    "shop_filters": "применений фильтров Shop: client:shop_filter_applied",
    "kids_toggled": "Kids: client:feed_switch в Kids (to_kids) и из Kids (from_kids), чип Kids в Даром (client:tap kids_chip)",
    "deck_end_count": "конец колоды по лентам: client:deck_end.feed; Даром у старых бандлов — client:deck_exhausted без захода",
    "daily_look_opened": "открытия образа дня: client:tap daily_look_open",
    "daily_look_added": "добавления из образа дня: client:tap daily_add",
    "wardrobe_opens": "показы главного экрана гардероба: client:wardrobe_home",
    "tryon_opens": "открытия шторки примерки: client:tap tryon_open",
    "tryon_photo_picked": "фото для примерки выбрано: client:tryon_photo_picked по source и subject",
    "tryon_viewed": "результат примерки показан: client:tryon_viewed",
    "look_tryon_viewed": "результат примерки образа показан: client:look_tryon_result_viewed",
    "top_screens": "частые экраны: client:screen_view.screen",
}
#: Поля, которые целиком или частью стоят на событиях волны 2 (OTA после волны 1).
WAVE2_FIELDS = ("product_opens", "kids_toggled", "tryon_photo_picked", "look_tryon_viewed")
WAVE2_TYPES = (
    "client:product_open",
    "client:tryon_photo_picked",
    "client:look_tryon_result_viewed",
    "client:chat_open",
)
#: Чего нет ни при каких ключах.
NO_DATA_ALWAYS: dict[str, str] = {
    "shop_search_text": "текст запроса не хранится (legal 02.10), есть только оси поиска (search_axes)",
}
#: Без ключа: всё, что из событий приложения, у человека null (запрос: «не выдумывать, написать
#: нет данных»).
NO_DATA: dict[str, str] = {
    **{
        k: f"{what} — без ANALYTICS_ACTOR_KEY события приложения хранятся без человека (D-60, D-183)"
        for k, what in ACTOR_FIELDS.items()
    },
    **NO_DATA_ALWAYS,
}


def no_data_with_actor(
    *, window_start: datetime, actor_since: datetime | None, wave2_since: datetime | None
) -> dict[str, str]:
    """`meta.no_data` при заданном ключе: чего нет и за какую часть окна (до выката D-183 строк с
    человеком нет, до OTA волны 2 — её событий)."""
    out = dict(NO_DATA_ALWAYS)
    if actor_since is None:
        for k in ACTOR_FIELDS:
            out[k] = "ключ задан, но строк приложения с человеком нет: до выката D-183 событий нет"
        return out
    if actor_since > window_start:
        day = actor_since.date().isoformat()
        for k in ACTOR_FIELDS:
            out[k] = f"до выката D-183 ({day}) событий с человеком нет: поле считается с {day}"
    for k in WAVE2_FIELDS:
        if wave2_since is None:
            out[k] = (
                "событий волны 2 D-183 ещё нет: product_opens и kids_toggled — только по старым событиям (shop_card_tap, feed_switch), без чипа и входов из сохранённых"
            )
        elif wave2_since > window_start:
            day = wave2_since.date().isoformat()
            out[k] = (
                f"до выката волны 2 D-183 ({day}) её событий нет: поле в этой части — только по старым событиям"
            )
    return out


def _hid(secret: bytes, uid: int) -> str:
    return "u_" + hmac.new(secret, str(uid).encode(), hashlib.sha256).hexdigest()[:10]


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


def _day(v: datetime | None) -> str | None:
    """Только дата по МСК: точное время регистрации по `users.created_at` однозначно даёт `id`."""
    return v.astimezone(ZoneInfo(TZ)).date().isoformat() if v is not None else None


def _in(values: tuple[str, ...]) -> str:
    """Список SQL-литералов из констант модуля (ввода извне нет)."""
    return ", ".join(f"'{v}'" for v in values)


def _counters() -> defaultdict[int, Counter[str]]:
    return defaultdict(Counter)


@dataclass
class ActorEvents:
    """События приложения по людям за окно (D-183): счётчики по `uid`. `on` — ключ задан."""

    TYPES: ClassVar[tuple[str, ...]] = (
        "client:product_open",
        "client:shop_card_tap",
        "client:screen_view",
        "client:tap",
        "client:feed_switch",
        "client:deck_end",
        "client:deck_exhausted",
        "client:tryon_photo_picked",
        "client:tryon_viewed",
        "client:look_tryon_result_viewed",
        "client:wardrobe_home",
        "client:shop_filter_applied",
    )
    FEEDS: ClassVar[tuple[str, ...]] = ("shop", "kids", "free")

    on: bool
    since: datetime | None = None
    wave2_since: datetime | None = None
    episodes: dict[int, int] = field(default_factory=dict)
    duration: dict[int, tuple[float, float]] = field(default_factory=dict)
    start_feed: defaultdict[int, Counter[str]] = field(default_factory=_counters)
    by_type: defaultdict[int, Counter[str]] = field(default_factory=_counters)
    opens: defaultdict[int, Counter[str]] = field(default_factory=_counters)
    taps: defaultdict[int, Counter[str]] = field(default_factory=_counters)
    screens: defaultdict[int, Counter[str]] = field(default_factory=_counters)
    kids: defaultdict[int, Counter[str]] = field(default_factory=_counters)
    deck_end: defaultdict[int, Counter[str]] = field(default_factory=_counters)
    picked_source: defaultdict[int, Counter[str]] = field(default_factory=_counters)
    picked_subject: defaultdict[int, Counter[str]] = field(default_factory=_counters)

    def add(self, uid: int, r: dict[str, Any]) -> None:
        t, n = r["t"], int(r["n"])
        self.by_type[uid][t] += n
        if t in ("client:product_open", "client:shop_card_tap"):
            # Одно открытие — одно событие: новый бандл шлёт только product_open, старые — только
            # shop_card_tap (у него `feed` — лента Shop или Kids).
            self.opens[uid][r["source"] or "?"] += n
        elif t == "client:screen_view" and r["screen"]:
            self.screens[uid][r["screen"]] += n
        elif t == "client:tap" and r["target"]:
            self.taps[uid][r["target"]] += n
        elif t == "client:feed_switch":
            self.kids[uid]["to_kids"] += n if r["f_to"] == "kids" else 0
            self.kids[uid]["from_kids"] += n if r["f_from"] == "kids" else 0
        elif t == "client:deck_end" and r["feed"]:
            self.deck_end[uid][r["feed"]] += n
        elif t == "client:deck_exhausted" and r["no_ep"]:
            # Старый бандл (до OTA волны 1): захода нет, `deck_end` он не шлёт. Новый шлёт оба
            # события с заходом — его `deck_exhausted` не считаем, иначе Даром задвоится.
            self.deck_end[uid]["free"] += n
        elif t == "client:tryon_photo_picked":
            self.picked_source[uid][r["source"] or "?"] += n
            self.picked_subject[uid][r["subject"] or "?"] += n

    def fields(self, uid: int) -> dict[str, Any]:
        """Поля `ACTOR_FIELDS` человека; без ключа или без единой строки с человеком — None."""
        if not self.on or self.since is None:
            return dict.fromkeys(ACTOR_FIELDS)
        c, taps, sf = self.by_type[uid], self.taps[uid], self.start_feed[uid]
        dur = self.duration.get(uid)
        known = sum(sf[f] for f in self.FEEDS)
        return {
            "sessions": self.episodes.get(uid, 0),
            "session_median_sec": round(dur[0], 1) if dur else None,
            "session_max_sec": round(dur[1], 1) if dur else None,
            "start_feed_share": {
                **{f: (round(sf[f] / known, 2) if known else None) for f in self.FEEDS},
                "known_episodes": known,
                "unknown_episodes": sf["unknown"],
            },
            "product_opens": dict(self.opens[uid].most_common()),
            "shop_filters": c["client:shop_filter_applied"],
            "kids_toggled": {
                "to_kids": self.kids[uid]["to_kids"],
                "from_kids": self.kids[uid]["from_kids"],
                "kids_chip": taps["kids_chip"],
            },
            "deck_end_count": {f: self.deck_end[uid][f] for f in self.FEEDS},
            "daily_look_opened": taps["daily_look_open"],
            "daily_look_added": taps["daily_add"],
            "wardrobe_opens": c["client:wardrobe_home"],
            "tryon_opens": taps["tryon_open"],
            "tryon_photo_picked": {
                "n": c["client:tryon_photo_picked"],
                "source": dict(self.picked_source[uid]),
                "subject": dict(self.picked_subject[uid]),
            },
            "tryon_viewed": c["client:tryon_viewed"],
            "look_tryon_viewed": c["client:look_tryon_result_viewed"],
            "top_screens": [{"screen": sc, "n": n} for sc, n in self.screens[uid].most_common(5)],
        }


async def main() -> int:  # noqa: C901, PLR0912, PLR0915 — линейный отчёт, дробить нечего
    url = _resolve_url()
    if not url:
        print("не нашёл адрес базы: ни DATABASE_URL, ни настроек приложения", file=sys.stderr)
        return 2

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    min_days = max(1, int(os.environ.get("MIN_DAYS", "4")))
    show_ids = os.environ.get("SHOW_IDS") == "1"
    secret = os.urandom(32)
    retention: int | None = None
    actor_of: Callable[[int], str | None] = lambda _uid: None  # noqa: E731 — без ключа
    actor_kv = 0
    try:
        from app.core.config import get_settings
        from app.services.analytics import ACTOR_KV, actor_id_for

        st = get_settings()
        secret = st.jwt_secret.encode()
        retention = st.interaction_retention_days
        # D-183: псевдоним человека тем же кодом, что пишет бэк; без ключа — None.
        actor_of, actor_kv = actor_id_for, ACTOR_KV
    except Exception:  # noqa: BLE001, S110 — вне контейнера: хэш на случайном ключе, срок неизвестен
        pass

    union = raw_union_sql(since=f"now() - interval '{WINDOW} days'")
    acts = (
        f"WITH raw AS ({union}) SELECT r.kind, r.uid, r.at, (r.at AT TIME ZONE '{TZ}')::date AS day, "
        f"extract(hour FROM r.at AT TIME ZONE '{TZ}')::int AS hr FROM raw r "
        f"WHERE r.at >= now() - interval '{WINDOW} days'"
    )
    swipe_kinds = ", ".join(f"'{k}'" for k in SWIPE_KEYS)
    win = f"now() - interval '{WINDOW} days'"
    # «Команда» = вне счёта дашборда по любой причине, кроме посева (тот помечается отдельно):
    # учётки CRM, модераторы, номера команды, демо-аккаунт (D-183, шаг 3а). Иначе
    # `meta.count_dashboard` разошёлся бы с дашбордом на модераторах.
    team_sql = f"NOT ({counted_where(with_seed=True, alias='u')})"
    by_team_sql = f"NOT ({counted_where(with_seed=True, alias='ru')})"

    engine = create_async_engine(url)
    async with engine.connect() as conn:
        await conn.execute(text("SET TRANSACTION READ ONLY"))

        async def q(sql: str, **params: Any) -> list[dict[str, Any]]:
            return [dict(r) for r in (await conn.execute(text(sql), params)).mappings().all()]

        sel = await q(
            f"WITH a AS ({acts}) SELECT uid, count(DISTINCT day) AS swipe_days FROM a "
            f"WHERE kind IN ({swipe_kinds}) GROUP BY uid HAVING count(DISTINCT day) >= :min "
            "ORDER BY 2 DESC, uid",
            min=min_days,
        )
        ids = [int(r["uid"]) for r in sel]
        if not ids:
            print(json.dumps({"meta": {"count_total": 0}, "people": []}, ensure_ascii=False))
            return 0

        prof = {
            r["id"]: r
            for r in await q(
                "SELECT u.id, u.created_at, u.last_platform, u.city, u.acq_source, u.acq_medium, "
                "u.acq_campaign, u.is_seed, u.deleted_at, u.trans_border_consent, u.telegram_consent, "
                "u.feed_position, u.last_app_seen_on, u.tryon_model_key, "
                f"{team_sql} AS team "
                "FROM users u WHERE u.id = ANY(:ids)",
                ids=ids,
            )
        }
        invited = {
            r["uid"]: r
            for r in await q(
                "SELECT r.invitee_user_id AS uid, "
                f"{by_team_sql} AS by_team, ru.is_seed AS by_seed "
                "FROM referrals r JOIN users ru ON ru.id = r.referrer_user_id "
                "WHERE r.invitee_user_id = ANY(:ids)",
                ids=ids,
            )
        }
        tokens = {
            r["uid"]: int(r["n"])
            for r in await q(
                "SELECT user_id AS uid, count(*) AS n FROM device_tokens WHERE user_id = ANY(:ids) GROUP BY 1",
                ids=ids,
            )
        }
        tg = {
            r["uid"]: r["state"]
            for r in await q(
                "SELECT user_id AS uid, state::text AS state FROM telegram_links WHERE user_id = ANY(:ids)",
                ids=ids,
            )
        }

        # Действия за окно: дни, часы, частые действия.
        act_rows = await q(
            f"WITH a AS ({acts}) SELECT uid, kind, day, hr, at FROM a WHERE uid = ANY(:ids)",
            ids=ids,
        )
        days: dict[int, set[Any]] = defaultdict(set)
        sdays: dict[int, set[Any]] = defaultdict(set)
        hours: dict[int, Counter[int]] = defaultdict(Counter)
        kinds: dict[int, Counter[str]] = defaultdict(Counter)
        last_at: dict[int, Any] = {}
        for r in act_rows:
            u = r["uid"]
            days[u].add(r["day"])
            if r["kind"] in SWIPE_KEYS:
                sdays[u].add(r["day"])
            hours[u][int(r["hr"])] += 1
            kinds[u][r["kind"]] += 1
            if u not in last_at or r["at"] > last_at[u]:
                last_at[u] = r["at"]

        # Shop: решения с признаками (второй экран карточки, фильтр, Kids, оси поиска).
        shop: dict[int, dict[str, Any]] = defaultdict(
            lambda: {"info": 0, "filtered": 0, "kids": 0, "axes": defaultdict(set)}
        )
        for r in await q(
            "SELECT user_id AS uid, outcome::text AS outcome, lane, info_opened, filtered, search_axes, "
            "category_key FROM shop_interactions "
            f"WHERE user_id = ANY(:ids) AND created_at >= {win}",
            ids=ids,
        ):
            s = shop[r["uid"]]
            s["info"] += 1 if r["info_opened"] else 0
            s["filtered"] += 1 if r["filtered"] else 0
            s["kids"] += 1 if r["lane"] == "KIDS_SHOP" else 0
            if r["outcome"] == "SEARCH":
                if r["category_key"]:
                    s["axes"]["category"].add(r["category_key"])
                for axis, vals in (r["search_axes"] or {}).items():
                    for v in vals if isinstance(vals, list) else [vals]:
                        s["axes"][axis].add(str(v))
        saved = {
            r["uid"]: int(r["n"])
            for r in await q(
                "SELECT user_id AS uid, count(*) AS n FROM shop_favorites WHERE user_id = ANY(:ids) GROUP BY 1",
                ids=ids,
            )
        }
        outs: dict[int, dict[str, int]] = defaultdict(dict)
        for r in await q(
            "SELECT i.user_id AS uid, coalesce(s.name, '?') AS store, count(*) AS n FROM shop_out_intents i "
            f"LEFT JOIN shop_stores s ON s.id = i.store_id WHERE i.user_id = ANY(:ids) AND i.created_at >= {win} "
            "GROUP BY 1, 2",
            ids=ids,
        ):
            outs[r["uid"]][r["store"]] = int(r["n"])

        # Даром, чат.
        cnt: dict[int, Counter[str]] = defaultdict(Counter)
        for r in await q(
            f"SELECT 'requests' AS k, receiver_id AS uid, count(*) AS n FROM deals WHERE receiver_id = ANY(:ids) AND created_at >= {win} GROUP BY 2 "
            f"UNION ALL SELECT 'accepted_as_giver', giver_id, count(*) FROM deals WHERE giver_id = ANY(:ids) AND accepted_at >= {win} GROUP BY 2 "
            f"UNION ALL SELECT 'completed_as_receiver', receiver_id, count(*) FROM deals WHERE receiver_id = ANY(:ids) AND status::text = 'COMPLETED' AND settled_at >= {win} GROUP BY 2 "
            f"UNION ALL SELECT 'completed_as_giver', giver_id, count(*) FROM deals WHERE giver_id = ANY(:ids) AND status::text = 'COMPLETED' AND settled_at >= {win} GROUP BY 2 "
            f"UNION ALL SELECT 'items_uploaded', owner_id, count(*) FROM items WHERE owner_id = ANY(:ids) AND created_at >= {win} GROUP BY 2 "
            "UNION ALL SELECT 'items_active_now', owner_id, count(*) FROM items WHERE owner_id = ANY(:ids) AND status::text = 'ACTIVE' GROUP BY 2 "
            f"UNION ALL SELECT 'items_rejected', owner_id, count(*) FROM items WHERE owner_id = ANY(:ids) AND status::text = 'REJECTED' AND created_at >= {win} GROUP BY 2 "
            f"UNION ALL SELECT 'chat_messages', sender_id, count(*) FROM chat_messages WHERE sender_id = ANY(:ids) AND created_at >= {win} GROUP BY 2",
            ids=ids,
        ):
            cnt[r["uid"]][r["k"]] = int(r["n"])

        # Гардероб и образы: образы дня — строки looks с daily_on, они же история показов.
        wardrobe: dict[int, Counter[str]] = defaultdict(Counter)
        for r in await q(
            "SELECT user_id AS uid, source_type::text AS src, count(*) AS n FROM wardrobe_items "
            "WHERE user_id = ANY(:ids) GROUP BY 1, 2",
            ids=ids,
        ):
            wardrobe[r["uid"]][r["src"]] = int(r["n"])
        looks = {
            r["uid"]: r
            for r in await q(
                f"SELECT user_id AS uid, count(*) FILTER (WHERE daily_on IS NULL AND created_at >= {win}) AS own_30d, "
                "count(*) FILTER (WHERE daily_on IS NULL) AS own_total, "
                f"count(DISTINCT daily_on) FILTER (WHERE daily_on >= (now() AT TIME ZONE '{TZ}')::date - {WINDOW - 1}) AS daily_days "
                "FROM looks WHERE user_id = ANY(:ids) GROUP BY 1",
                ids=ids,
            )
        }

        # Примерка: журнал кредитов и успешные вызовы.
        credits: dict[int, dict[str, Any]] = defaultdict(
            lambda: {
                "bal": Counter(),
                "granted": Counter(),
                "spend": 0,
                "revert": 0,
                "spend_30d": 0,
                "look_spend_30d": 0,
            }
        )
        for r in await q(
            "SELECT user_id AS uid, wallet::text AS w, type::text AS t, count(*) AS n, coalesce(sum(amount), 0) AS s, "
            f"count(*) FILTER (WHERE created_at >= {win}) AS n30 FROM tryon_credits WHERE user_id = ANY(:ids) GROUP BY 1, 2, 3",
            ids=ids,
        ):
            c = credits[r["uid"]]
            c["bal"][r["w"]] += int(r["s"])
            if r["t"] in ("WELCOME_GRANT", "BOT_BONUS", "PURCHASE"):
                c["granted"][f"{r['w'].lower()}_{r['t'].lower()}"] += int(r["s"])
            if r["t"] == "SPEND":
                c["spend"] += int(r["n"])
                c["spend_30d" if r["w"] == "TRYON" else "look_spend_30d"] += int(r["n30"])
            if r["t"] == "SPEND_REVERT":
                c["revert"] += int(r["n"])
        succeeded: dict[int, Counter[str]] = defaultdict(Counter)
        for r in await q(
            "SELECT user_id AS uid, feature, count(*) AS n FROM feature_usage WHERE user_id = ANY(:ids) "
            f"AND created_at >= {win} AND feature IN ('tryon_feed', 'tryon_look_credits') GROUP BY 1, 2",
            ids=ids,
        ):
            succeeded[r["uid"]][r["feature"]] = int(r["n"])

        # События приложения по человеку (D-183): только при заданном ключе. `actor_id` живёт
        # только внутри скрипта — в выгрузку уходит `uid` → поля, псевдоним не печатается.
        uid_of = {a: uid for uid in ids if (a := actor_of(uid)) is not None}
        ev = ActorEvents(on=bool(uid_of) and len(uid_of) == len(ids))
        if ev.on:
            # Перемешан: в логе запросов с параметрами порядок `actors` рядом с порядком `ids`
            # соседнего запроса дал бы соответствие человек ↔ псевдоним.
            actors = list(uid_of)
            random.shuffle(actors)
            first = await q(
                "SELECT min(created_at) FILTER (WHERE event_type LIKE 'client:%') AS since, "
                f"min(created_at) FILTER (WHERE event_type IN ({_in(WAVE2_TYPES)})) AS w2 "
                "FROM analytics_events WHERE actor_id IS NOT NULL AND actor_kv = :kv",
                kv=actor_kv,
            )
            ev.since, ev.wave2_since = first[0]["since"], first[0]["w2"]
            base = f"actor_id = ANY(:actors) AND created_at >= {win}"
            for r in await q(
                "SELECT actor_id AS a, event_type AS t, props->>'source' AS source, "
                "props->>'target' AS target, props->>'screen' AS screen, props->>'feed' AS feed, "
                "props->>'from' AS f_from, props->>'to' AS f_to, props->>'subject' AS subject, "
                "(episode_id IS NULL) AS no_ep, count(*) AS n "
                f"FROM analytics_events WHERE {base} AND event_type IN ({_in(ActorEvents.TYPES)}) "
                "GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9, 10",
                actors=actors,
            ):
                ev.add(uid_of[r["a"]], r)
            for r in await q(
                "SELECT actor_id AS a, count(DISTINCT episode_id) AS n FROM analytics_events "
                f"WHERE {base} AND episode_id IS NOT NULL GROUP BY 1",
                actors=actors,
            ):
                ev.episodes[uid_of[r["a"]]] = int(r["n"])
            for r in await q(
                "WITH d AS (SELECT actor_id AS a, (props->>'duration_sec')::numeric AS sec "
                f"FROM analytics_events WHERE {base} AND event_type = 'client:session_end' "
                "AND props->>'duration_sec' ~ '^[0-9]+(\\.[0-9]+)?$') "
                "SELECT a, percentile_cont(0.5) WITHIN GROUP (ORDER BY sec) AS p50, "
                "max(sec) AS mx FROM d GROUP BY a",
                actors=actors,
            ):
                ev.duration[uid_of[r["a"]]] = (float(r["p50"]), float(r["mx"]))
            # С какой ленты начался заход: первое по времени устройства событие ленты в заходе.
            for r in await q(
                "WITH e AS (SELECT DISTINCT actor_id, episode_id FROM analytics_events "
                f"WHERE {base} AND episode_id IS NOT NULL), "
                "f AS (SELECT actor_id, episode_id, CASE event_type "
                "WHEN 'client:shop_view' THEN CASE props->>'position' WHEN 'kids' THEN 'kids' "
                "ELSE 'shop' END "
                "WHEN 'client:feed_opened' THEN 'free' "
                "WHEN 'client:feed_switch' THEN props->>'from' "
                "ELSE props->>'feed' END AS feed, "
                "row_number() OVER (PARTITION BY actor_id, episode_id "
                "ORDER BY coalesce(client_at, created_at), id) AS rn "
                f"FROM analytics_events WHERE {base} AND episode_id IS NOT NULL "
                "AND event_type IN ('client:shop_view', 'client:feed_opened', "
                "'client:feed_switch', 'client:deck_end')) "
                "SELECT e.actor_id AS a, coalesce(f.feed, 'unknown') AS feed, count(*) AS n "
                "FROM e LEFT JOIN f ON f.actor_id = e.actor_id AND f.episode_id = e.episode_id "
                "AND f.rn = 1 GROUP BY 1, 2",
                actors=actors,
            ):
                ev.start_feed[uid_of[r["a"]]][r["feed"]] += int(r["n"])

    await engine.dispose()

    def nz(v: int | None) -> int:
        return int(v or 0)

    people: list[dict[str, Any]] = []
    for uid in ids:
        p = prof.get(uid, {})
        inv = invited.get(uid)
        if p.get("team"):
            who = "команда"
        elif p.get("is_seed"):
            who = "посевной аккаунт (сервисный, D-86)"
        elif inv and inv["by_team"]:
            who = "приглашён командой (реферал)"
        else:
            who = "обычный"
        if p.get("acq_source"):
            acq = "utm: " + "/".join(
                x for x in (p.get("acq_source"), p.get("acq_medium"), p.get("acq_campaign")) if x
            )
        elif inv:
            acq = "реферал от команды" if inv["by_team"] else "реферал от пользователя"
        else:
            acq = "неизвестно"
        model = p.get("tryon_model_key")
        k = kinds[uid]
        s = shop[uid]
        c = credits[uid]
        lk = looks.get(uid, {})
        wd = wardrobe[uid]
        h = [hr for hr, _n in hours[uid].most_common(2)]
        af = ev.fields(uid)  # D-183: из событий приложения, без ключа — None
        person: dict[str, Any] = {
            "id": _hid(secret, uid),
            **({"user_id": uid} if show_ids else {}),
            "profile": {
                "is_team": who,
                "deleted": p.get("deleted_at") is not None,
                "registered_at": _day(p.get("created_at")),
                "platform": p.get("last_platform"),
                "city": p.get("city"),
                "acquisition_source": acq,
                "push_token": uid in tokens,
                "consent_push": bool(p.get("trans_border_consent")) and uid in tokens,
                "bot_linked": tg.get(uid) == "ACTIVE",
                "tg_linked": uid in tg,
                "tg_link_state": tg.get(uid),
            },
            "activity_30d": {
                "active_days": len(days[uid]),
                "swipe_days": len(sdays[uid]),
                "sessions": af["sessions"],
                "session_median_sec": af["session_median_sec"],
                "session_max_sec": af["session_max_sec"],
                "last_seen_on": _iso(p.get("last_app_seen_on")),
                "last_action_at": _iso(last_at.get(uid)),
                "last_feed": {"main": "Shop", "kids": "Kids", "free": "Даром"}.get(
                    p.get("feed_position") or "", p.get("feed_position")
                ),
                "start_feed_share": af["start_feed_share"],
                "top_action_hours_msk": h or None,
            },
            "shop": {
                "shop_swipes": nz(k["shop_heart"]) + nz(k["shop_skip"]),
                "shop_hearts": nz(k["shop_heart"]),
                "shop_unhearts": nz(k["shop_unheart"]),
                "shop_saved_now": saved.get(uid, 0),
                "product_opens": af["product_opens"],
                "card_info_opened": s["info"],
                "shop_out": sum(outs[uid].values()),
                "shop_out_stores": outs[uid] or None,
                "shop_search": nz(k["shop_search"]),
                "shop_search_text": None,
                "search_axes": {a: sorted(v) for a, v in s["axes"].items()} or None,
                "shop_filters": af["shop_filters"],
                "decisions_under_filter": s["filtered"],
                "kids_toggled": af["kids_toggled"],
                "kids_decisions": s["kids"],
                "shop_to_wardrobe": nz(k["shop_wardrobe"]),
            },
            "darom": {
                "darom_likes": nz(k["darom_like"]),
                "darom_skips_kept": nz(k["darom_skip"]),
                "darom_requests": cnt[uid]["requests"],
                "darom_accepted_as_giver": cnt[uid]["accepted_as_giver"],
                "darom_completed_as_receiver": cnt[uid]["completed_as_receiver"],
                "darom_completed_as_giver": cnt[uid]["completed_as_giver"],
                "items_uploaded": cnt[uid]["items_uploaded"],
                "items_active_now": cnt[uid]["items_active_now"],
                "items_rejected": cnt[uid]["items_rejected"],
                "deck_end_count": af["deck_end_count"],
                "chat_messages": cnt[uid]["chat_messages"],
            },
            "wardrobe": {
                "wardrobe_items": sum(wd.values()),
                "wardrobe_own_photo": wd["OWN"],
                "wardrobe_from_shop": wd["SHOP_PRODUCT"],
                "wardrobe_from_darom": wd["FEED_ITEM"],
                "looks_created_30d": nz(lk.get("own_30d")),
                "looks_total": nz(lk.get("own_total")),
                "daily_look_seen_days": nz(lk.get("daily_days")),
                "daily_look_opened": af["daily_look_opened"],
                "daily_look_added": af["daily_look_added"],
                "wardrobe_opens": af["wardrobe_opens"],
            },
            "tryon": {
                "tryon_opens": af["tryon_opens"],
                "tryon_photo_picked": af["tryon_photo_picked"],
                "tryon_started": c["spend_30d"],
                "tryon_succeeded": succeeded[uid]["tryon_feed"],
                "look_tryon_started": c["look_spend_30d"],
                "look_tryon_succeeded": succeeded[uid]["tryon_look_credits"],
                "tryon_viewed": af["tryon_viewed"],
                "look_tryon_viewed": af["look_tryon_viewed"],
                "wallet_balance_now": dict(c["bal"]) or None,
                "credits_granted": dict(c["granted"]) or None,
                "credits_spent_total": c["spend"] - c["revert"],
                "has_fullbody_photo": None
                if model is None
                else ("готовая фигура" if str(model).startswith("models/") else "своё фото"),
            },
            "top_actions": [{"action": LABEL[a], "n": n} for a, n in k.most_common(3)] or None,
            "top_screens": af["top_screens"],
            "one_line": None,
        }
        people.append(person)

    dashboard = [
        x
        for x in people
        if x["profile"]["is_team"] in ("обычный", "приглашён командой (реферал)")
        and not x["profile"]["deleted"]
    ]
    meta = {
        "generated_at": datetime.now(UTC).isoformat(),
        "window_days": WINDOW,
        "min_swipe_days": min_days,
        "definition": f"дней со свайпами за последние {WINDOW} дней ≥ {min_days}; день по Москве; свайп — "
        "сердечко или пропуск Shop, сердечко или смахивание Даром; как swipe_days в liveness_dump.py",
        "count_total": len(people),
        "count_dashboard_like": len(dashboard),
        "note_dashboard": "в дашборде команда и посевные исключены, удалённые аккаунты в счёт входят; "
        "здесь все помечены в profile.is_team и profile.deleted",
        "interaction_retention_days": retention,
        "caveats": [
            "Решения в лентах (сердечки и смахивания Shop и Даром) хранятся interaction_retention_days дней (90): окно 30 дней они покрывают целиком.",
            "Образы дня (looks.daily_on) — это показы автоподбора, не сборка; looks_created считает только собранные самим человеком.",
            "id — HMAC от user_id на секрете бэка: стабилен между прогонами, пересылать можно.",
        ],
        "actor_events": {
            "on": ev.on,
            "since": _iso(ev.since),
            "wave2_since": _iso(ev.wave2_since),
            "what": ACTOR_FIELDS,
        },
        "no_data": no_data_with_actor(
            window_start=datetime.now(UTC) - timedelta(days=WINDOW),
            actor_since=ev.since,
            wave2_since=ev.wave2_since,
        )
        if ev.on
        else NO_DATA,
    }
    summary = [
        {
            "id": x["id"],
            "is_team": x["profile"]["is_team"],
            "active_days": x["activity_30d"]["active_days"],
            "swipe_days": x["activity_30d"]["swipe_days"],
            "shop_hearts": x["shop"]["shop_hearts"],
            "shop_out": x["shop"]["shop_out"],
            "darom_completed": x["darom"]["darom_completed_as_receiver"]
            + x["darom"]["darom_completed_as_giver"],
            "wardrobe_items": x["wardrobe"]["wardrobe_items"],
            "looks_created": x["wardrobe"]["looks_created_30d"],
            "tryon_started": x["tryon"]["tryon_started"],
            "one_line": None,
        }
        for x in people
    ]
    print(
        f"людей в выгрузке {len(people)}, из них как в дашборде {len(dashboard)}", file=sys.stderr
    )
    print(
        json.dumps(
            {"meta": meta, "people": people, "summary": summary},
            ensure_ascii=False,
            default=str,
            separators=(",", ":"),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
