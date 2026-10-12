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
(`profile.is_team`); `meta.count_dashboard` — сколько из списка совпадает с дашбордом.

ПРИВАТНОСТЬ. Ни телефона, ни имени, ни Telegram, ни координат. Идентификатор — `id`, HMAC от
user_id на jwt_secret: стабилен между прогонами, без секрета не обращается. Текста поисковых
запросов в базе нет (legal 02.10), выгружаются только оси поиска.

ЧЕГО НЕТ. Все события приложения (`client:*`: экраны, нажатия, заходы, примерка-шторка, конец
ленты) хранятся без человека (D-60), поэтому всё, что из них, у человека — null, причина в
`meta.no_data`. Только чтение: транзакция READ ONLY.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from liveness_dump import _resolve_url  # noqa: E402

# Действия и номера команды — одно определение с CRM и liveness_dump (D-183).
from app.services.activity import ACTIONS, SWIPE_KEYS, TZ, raw_union_sql  # noqa: E402
from app.services.activity import TEAM_PHONES as EXCLUDE_PHONES  # noqa: E402

WINDOW = 30
LABEL = {key: label for key, label, _s in ACTIONS}

#: Поля, которых у человека нет в данных, и почему (запрос: «не выдумывать, написать нет данных»).
NO_DATA: dict[str, str] = {
    "sessions": "заходы — client:session_end без user_id (D-60)",
    "session_median_sec": "длина захода — client:session_end без user_id (D-60)",
    "session_max_sec": "длина захода — client:session_end без user_id (D-60)",
    "start_feed_share": "с какой ленты начинался заход — client:shop_view и client:feed_opened без user_id (D-60); есть только последняя лента (last_feed): по умолчанию у всех Shop, приложение открывает ту ленту, на которой человек был в прошлый раз",
    "product_opens": "открытия карточки товара — client:shop_card_tap и screen_view ShopProduct без user_id (D-60); есть card_info_opened — второй экран карточки в ленте",
    "shop_search_text": "текст запроса не хранится (legal 02.10), есть только оси поиска (search_axes)",
    "shop_filters": "какие фильтры — client:shop_filter_applied без user_id (D-60); есть decisions_under_filter — сколько решений принято под активным фильтром",
    "kids_toggled": "переключения Kids — client:kids_mode_toggled без user_id (D-60); есть kids_decisions — решений в ленте Kids",
    "deck_end_count": "конец ленты Даром — client:deck_exhausted без user_id (D-60)",
    "daily_look_opened": "открытия образа дня — client:tap daily_look_open без user_id (D-60)",
    "daily_look_added": "добавление из образа дня — client:tap daily_add без user_id (D-60)",
    "wardrobe_opens": "открытия гардероба — client:wardrobe_home без user_id (D-60)",
    "tryon_opens": "открытия шторки примерки — client:tap tryon_open без user_id (D-60)",
    "tryon_photo_selected": "события «выбрала фото для примерки» нет вовсе",
    "tryon_viewed": "результат показан — client:tryon_viewed без user_id (D-60); есть tryon_succeeded — готовые примерки на бэке",
    "top_screens": "экраны — client:screen_view без user_id (D-60)",
}


def _hid(secret: bytes, uid: int) -> str:
    return "u_" + hmac.new(secret, str(uid).encode(), hashlib.sha256).hexdigest()[:10]


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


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
    try:
        from app.core.config import get_settings

        st = get_settings()
        secret = st.jwt_secret.encode()
        retention = st.interaction_retention_days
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
    team = list(EXCLUDE_PHONES)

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
                "(u.phone LIKE 'admin:%' OR u.phone = ANY(:team)) AS team "
                "FROM users u WHERE u.id = ANY(:ids)",
                ids=ids,
                team=team,
            )
        }
        invited = {
            r["uid"]: r
            for r in await q(
                "SELECT r.invitee_user_id AS uid, "
                "(ru.phone LIKE 'admin:%' OR ru.phone = ANY(:team)) AS by_team, ru.is_seed AS by_seed "
                "FROM referrals r JOIN users ru ON ru.id = r.referrer_user_id "
                "WHERE r.invitee_user_id = ANY(:ids)",
                ids=ids,
                team=team,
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
        person: dict[str, Any] = {
            "id": _hid(secret, uid),
            **({"user_id": uid} if show_ids else {}),
            "profile": {
                "is_team": who,
                "deleted": p.get("deleted_at") is not None,
                "registered_at": _iso(p.get("created_at")),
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
                "sessions": None,
                "session_median_sec": None,
                "session_max_sec": None,
                "last_seen_on": _iso(p.get("last_app_seen_on")),
                "last_action_at": _iso(last_at.get(uid)),
                "last_feed": {"main": "Shop", "kids": "Kids", "free": "Даром"}.get(
                    p.get("feed_position") or "", p.get("feed_position")
                ),
                "start_feed_share": None,
                "top_action_hours_msk": h or None,
            },
            "shop": {
                "shop_swipes": nz(k["shop_heart"]) + nz(k["shop_skip"]),
                "shop_hearts": nz(k["shop_heart"]),
                "shop_unhearts": nz(k["shop_unheart"]),
                "shop_saved_now": saved.get(uid, 0),
                "product_opens": None,
                "card_info_opened": s["info"],
                "shop_out": sum(outs[uid].values()),
                "shop_out_stores": outs[uid] or None,
                "shop_search": nz(k["shop_search"]),
                "shop_search_text": None,
                "search_axes": {a: sorted(v) for a, v in s["axes"].items()} or None,
                "shop_filters": None,
                "decisions_under_filter": s["filtered"],
                "kids_toggled": None,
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
                "deck_end_count": None,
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
                "daily_look_opened": None,
                "daily_look_added": None,
                "wardrobe_opens": None,
            },
            "tryon": {
                "tryon_opens": None,
                "tryon_photo_selected": None,
                "tryon_started": c["spend_30d"],
                "tryon_succeeded": succeeded[uid]["tryon_feed"],
                "look_tryon_started": c["look_spend_30d"],
                "look_tryon_succeeded": succeeded[uid]["tryon_look_credits"],
                "tryon_viewed": None,
                "wallet_balance_now": dict(c["bal"]) or None,
                "credits_granted": dict(c["granted"]) or None,
                "credits_spent_total": c["spend"] - c["revert"],
                "has_fullbody_photo": None
                if model is None
                else ("готовая фигура" if str(model).startswith("models/") else "своё фото"),
            },
            "top_actions": [{"action": LABEL[a], "n": n} for a, n in k.most_common(3)] or None,
            "top_screens": None,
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
        "no_data": NO_DATA,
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
