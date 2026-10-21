"""Один прогон симуляции (один сид) в отдельном процессе: 50 человек × N дней через настоящие
ручки `/shop/*` (ASGI в процессе, без сети), настоящий ночной пересчёт и настоящий живой профиль.

Почему процесс на сид: движок базы, клиент Valkey и настройки в `app` создаются при импорте из
окружения, а кэши процесса (`feed_profile`, `shop_service`) живут до его конца. Отдельный процесс
= чистый старт, ничего не перетекает между сидами.

Время. Лента живёт по часам: сессия режется паузой 30 мин, подложка затухает с полураспадом
30 дней, скрытое держится 7 дней, ночь пересчитывает подложку. Ждать сутки нельзя, поэтому после
каждого «дня» все метки времени людей в базе сдвигаются на сутки назад (это то же, что сутки
вперёд для часов), эфемерное в Valkey чистится, и ночной пересчёт запускается руками —
полным прогоном, как в день полного пересчёта.

Запускается из `run.py`; руками — только для отладки:

    cd backend && uv run python -m scripts.feed_sim.harness --db swap_sim_s0 --seed 0 --out r.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import metrics
from .model import Persona, Position, Utility, calibrate, decide
from .personas import by_id

PAGE = 10
GHOST_CARDS = 400
KEEP_VALKEY = ("shop:sizes:", "shop:price_max:", "feed:profile:pop", "feed:coec:baseline")
# Флаги дев-бэка (как у uvicorn в дев-окружении): для прогона без прод-настроек.
DEV_FLAGS: dict[str, Any] = {
    "feed_signals_enabled": True,
    "shop_feed_enabled": True,
    "shop_profile_v2": "on",
    "shop_attention": True,
    "shop_attr_features": True,
    "shop_soft_quota": True,
    "shop_color_feed_fallback": True,
    "shop_out_counter_enabled": True,
    "feed_kids_profile": True,
}
# Всегда: лимиты рассчитаны на человека, а тут 50 человек листают за минуты.
SIM_FLAGS: dict[str, Any] = {
    "shop_action_rate_per_min": 10**9,
    "shop_action_rate_per_day": 10**9,
    "shop_feed_rate_per_min": 10**9,
    "shop_feed_rate_per_day": 10**9,
}


def configure_env(db_url: str, redis_url: str) -> None:
    """До импорта `app`: база и Valkey симуляции, хранилище в памяти."""
    if not db_url.rsplit("/", 1)[-1].startswith("swap_sim"):
        raise SystemExit("прогон пишет только в базу swap_sim*")
    if redis_url.rstrip("/").endswith("/0"):
        raise SystemExit("Valkey db 0 — дев-бэка; симуляции нужен свой номер базы")
    os.environ["DATABASE_URL"] = db_url
    os.environ["REDIS_URL"] = redis_url
    os.environ["STORAGE_BACKEND"] = "memory"


def parse_overrides(pairs: list[str] | None) -> dict[str, Any]:
    """`--set shop_w_fresh=0` → {"shop_w_fresh": 0.0}: тип — по аннотации поля `Settings`."""
    from app.core.config import Settings

    out: dict[str, Any] = {}
    for pair in pairs or []:
        name, _, raw = pair.partition("=")
        field = Settings.model_fields.get(name.strip())
        if field is None:
            raise SystemExit(f"--set: нет настройки {name!r}")
        ann = field.annotation
        value: Any
        if ann is bool:
            value = raw.strip().lower() in {"1", "true", "yes", "on"}
        elif ann is int:
            value = int(raw)
        elif ann is float:
            value = float(raw)
        else:
            value = raw
        out[name.strip()] = value
    return out


def apply_settings(
    settings_file: Path | None, preset: str, arm: str, overrides: dict[str, Any] | None = None
) -> dict[str, Any]:
    from app.core.config import get_settings

    s = get_settings()
    applied: dict[str, Any] = {}
    source: dict[str, Any] = {}
    if settings_file is not None and settings_file.exists():
        source.update(json.loads(settings_file.read_text()))
    if preset == "dev":
        source.update(DEV_FLAGS)
    source.update(SIM_FLAGS)
    # Эксперимент (`--set`): поверх прод-настроек — то, что проверяем.
    source.update(overrides or {})
    # Плечо: v2 — живой профиль всем (холдаута нет), v1 — вся взрослая лента на формуле волны A.
    source["feed_holdout_pct"] = 0 if arm == "v2" else 100
    for name, value in source.items():
        if name in type(s).model_fields:
            setattr(s, name, value)
            applied[name] = value
    if not s.feed_signals_enabled or not s.shop_feed_enabled:
        raise SystemExit("в настройках выгрузки лента Shop или сбор сигналов выключены")
    return applied


@dataclass
class Shown:
    session: int
    page: int
    pos: int
    product_id: int
    explore: bool
    heart: bool
    out: bool
    u: float


@dataclass
class PersonaRun:
    persona: Persona
    user_id: int
    token: str
    utils: dict[int, Utility] = field(default_factory=dict)  # сессия → полезность
    shown: list[Shown] = field(default_factory=list)
    decided: set[int] = field(default_factory=set)
    decided_before: dict[int, frozenset[int]] = field(default_factory=dict)
    understanding: list[dict[str, Any]] = field(default_factory=list)
    sessions_len: list[int] = field(default_factory=list)
    filters: dict[str, Any] = field(default_factory=dict)
    onboarding: dict[str, Any] = field(default_factory=dict)
    mood: dict[str, Any] = field(default_factory=dict)
    understanding0: dict[str, Any] | None = None


def effective_filters(p: Persona, offered: frozenset[str]) -> dict[str, Any]:
    """Шторка, как её выставит человек: свои размеры — только из тех чипов, что шторка её ленты
    предлагает (`shop_service.filters`: чипы строятся по размерам товаров ленты). Нет ни одного
    её чипа — фильтра по размеру нет (28.09: в детской ленте прода размеров нет ни у одного
    товара, и персона с ростом в фильтре получала пустую ленту, которой в приложении не бывает)."""
    out: dict[str, Any] = {}
    if p.filter_sizes and p.sizes:
        mine = [z for z in p.sizes if z in offered]
        if mine:
            out["sizes"] = mine
    if p.filter_price_max is not None:
        out["price_max"] = p.filter_price_max
    return out


def _ghost_key(p: Persona, f: dict[str, Any]) -> str:
    return json.dumps([p.position, p.city, f.get("sizes"), f.get("price_max")], ensure_ascii=False)


async def _create_user(sm: Any, *, phone: str, name: str, city: str) -> int:
    from app.models.user import User

    async with sm() as s, s.begin():
        u = User(phone=phone, name=name, city=city)
        s.add(u)
        await s.flush()
        return int(u.id)


async def _page(
    client: Any, token: str, position: Position, cursor: str | None, filters: dict[str, Any]
) -> dict[str, Any]:
    params: list[tuple[str, Any]] = [("position", position), ("limit", PAGE)]
    if cursor:
        params.append(("cursor", cursor))
    for z in filters.get("sizes", ()):
        params.append(("sizes", z))
    if filters.get("price_max") is not None:
        params.append(("price_max", filters["price_max"]))
    r = await client.get("/shop/feed", params=params, headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
    return dict(r.json())


async def ghost_order(
    client: Any, token: str, position: Position, filters: dict[str, Any]
) -> list[int]:
    """Неперсональная лента: человек без истории листает, ничего не решая (отданное вычитается
    множеством сессии, поэтому страницы идут дальше)."""
    order: list[int] = []
    cursor: str | None = None
    while len(order) < GHOST_CARDS:
        page = await _page(client, token, position, cursor, filters)
        order.extend(int(c["id"]) for c in page["items"])
        cursor = page.get("next_cursor")
        if not cursor or not page["items"]:
            break
    return order


async def run_session(
    client: Any, run: PersonaRun, session_no: int, items: dict[int, Any], rng: random.Random
) -> None:
    p = run.persona
    util = run.utils[session_no]
    hdr = {"Authorization": f"Bearer {run.token}"}
    filters = run.filters
    run.decided_before[session_no] = frozenset(run.decided)
    cursor: str | None = None
    seen = streak = page_no = 0
    while seen < p.cards:
        page = await _page(client, run.token, p.position, cursor, filters)
        cards = page["items"]
        if not cards:
            break
        for pos, card in enumerate(cards):
            pid = int(card["id"])
            it = items.get(pid)
            u = util.u.get(pid, p.like_rate)
            if it is None:
                heart = rng.random() < u
                body: dict[str, Any] = {"position": pos, "session_seq": seen}
                dec = None
            else:
                dec = decide(p, it, u, util.interest.get(pid, u), rng)
                heart = dec.heart
                body = {
                    "interaction_id": uuid.uuid4().hex,
                    "dwell_ms": dec.dwell_ms,
                    "photo_views": dec.photo_views,
                    "zoomed": dec.zoomed,
                    "info_opened": dec.info_opened,
                    "position": pos,
                    "session_seq": seen,
                    "explore": bool(card.get("explore")),
                }
            if heart:
                r = await client.post(f"/shop/products/{pid}/favorite", json=body, headers=hdr)
                r.raise_for_status()
                if dec is not None and dec.out:
                    r = await client.post(f"/shop/products/{pid}/out", json={}, headers=hdr)
                    r.raise_for_status()
            else:
                skip = {**body, "filtered": bool(filters)}
                r = await client.post(f"/shop/products/{pid}/skip", json=skip, headers=hdr)
                r.raise_for_status()
            run.decided.add(pid)
            run.shown.append(
                Shown(
                    session=session_no,
                    page=page_no,
                    pos=pos,
                    product_id=pid,
                    explore=bool(card.get("explore")),
                    heart=heart,
                    out=bool(dec and dec.out),
                    u=u,
                )
            )
            seen += 1
            streak = 0 if heart else streak + 1
            if streak >= p.boredom or seen >= p.cards:
                break
        if streak >= p.boredom:
            break
        cursor = page.get("next_cursor")
        page_no += 1
        if not cursor:
            break
    run.sessions_len.append(seen)


async def shift_day(engine: Any) -> None:
    """Сутки вперёд: все метки времени людей (таблицы со ссылкой на `users` и сама `users`)
    на сутки назад. Каталог не трогается."""
    from sqlalchemy import text

    catalog = {"categories", "shop_stores", "shop_products", "shop_skus", "shop_product_features"}
    async with engine.begin() as conn:
        tables = (
            (
                await conn.execute(
                    text(
                        "SELECT DISTINCT tc.table_name "
                        "FROM information_schema.table_constraints tc "
                        "JOIN information_schema.constraint_column_usage ccu "
                        "ON ccu.constraint_name = tc.constraint_name "
                        "WHERE tc.constraint_type = 'FOREIGN KEY' AND ccu.table_name = 'users'"
                    )
                )
            )
            .scalars()
            .all()
        )
        for table in sorted({*tables, "users"} - catalog):
            cols = (
                (
                    await conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns WHERE "
                            "table_schema='public' AND table_name=:t AND "
                            "data_type='timestamp with time zone'"
                        ),
                        {"t": table},
                    )
                )
                .scalars()
                .all()
            )
            if cols:
                sets = ", ".join(f'"{c}" = "{c}" - interval \'1 day\'' for c in cols)
                await conn.execute(text(f'UPDATE "{table}" SET {sets}'))  # noqa: S608


async def clear_valkey(redis: Any) -> None:
    """Эфемерное живёт часы (множество отданного, кэш профиля, счётчик уходов, лимиты), а в
    симуляции между «днями» проходят минуты. Остаётся память шторки (30 дней) и нормы ночи."""
    async for key in redis.scan_iter(count=1000):
        if not str(key).startswith(KEEP_VALKEY):
            await redis.delete(key)


async def nightly(sm: Any, redis: Any) -> None:
    from app.core.config import get_settings
    from app.services import feed_profile, shop_service
    from app.workers import feed_signals

    s = get_settings()
    async with sm() as session, session.begin():
        await feed_signals.recompute_taste(session, settings=s)
    await feed_signals.recompute_feature_taste(sm, redis, settings=s, full=True)
    async with sm() as session:
        await feed_signals.compute_coec_baseline(session, redis)
    feed_profile.reset_caches()
    shop_service.reset_live_caches()


async def main_async(args: argparse.Namespace) -> dict[str, Any]:
    configure_env(args.db, args.redis)
    applied = apply_settings(args.settings, args.preset, args.arm, parse_overrides(args.set))
    import logging

    for name in ("httpx", "app", "swap"):
        logging.getLogger(name).setLevel(logging.WARNING)

    import httpx

    from app.api.deps import get_storage
    from app.core.db import SessionFactory, engine
    from app.core.redis import redis
    from app.core.security import create_access_token
    from app.main import app
    from app.models.enums import TasteLane
    from app.services.storage import MemoryStorageProvider

    from . import catalog as cat

    await redis.flushdb()
    storage = MemoryStorageProvider()
    app.dependency_overrides[get_storage] = lambda: storage
    rng = random.Random(f"sim:{args.seed}")  # noqa: S311 — симуляция, не крипто

    personas = by_id(args.personas)
    t0 = time.perf_counter()
    from app.services import shop_service

    async with SessionFactory() as session:
        views = {pos: await cat.load_items(session, pos) for pos in ("main", "kids")}
        offered = {
            pos: frozenset(
                z.key.value for z in (await shop_service.filters(session, position=pos)).sizes
            )
            for pos in ("main", "kids")
        }
    items_by_id = {it.id: it for pos in views for it in views[pos]}

    runs: list[PersonaRun] = []
    for i, p in enumerate(personas):
        uid = await _create_user(
            SessionFactory, phone=f"+7999{args.seed:02d}{i:05d}", name=p.name, city=p.city
        )
        run = PersonaRun(
            persona=p,
            user_id=uid,
            token=create_access_token(uid),
            filters=effective_filters(p, offered[p.position]),
        )
        pool = metrics.filtered_pool(views[p.position], run.filters)
        for sess in range(1, p.sessions + 1):
            taste = p.taste_at(sess)
            prev = run.utils.get(sess - 1)
            same = prev is not None and p.taste_at(sess - 1) is taste
            run.utils[sess] = prev if same and prev is not None else calibrate(p, taste, pool)
        runs.append(run)
    print(
        f"[seed {args.seed}] каталог и полезности: {time.perf_counter() - t0:.1f} c",
        file=sys.stderr,
    )  # noqa: T201

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://sim", timeout=120) as client:
        # Неперсональная лента на каждое сочетание (лента, город, фильтры).
        ghosts: dict[str, list[int]] = {}
        for run in runs:
            p = run.persona
            key = _ghost_key(p, run.filters)
            if key in ghosts:
                continue
            gid = await _create_user(
                SessionFactory,
                phone=f"+7998{args.seed:02d}{len(ghosts):05d}",
                name="ghost",
                city=p.city,
            )
            ghosts[key] = await ghost_order(
                client, create_access_token(gid), p.position, run.filters
            )
        print(f"[seed {args.seed}] неперсональные ленты: {len(ghosts)}", file=sys.stderr)  # noqa: T201

        # Старт по образам (владелец 28.09): до первой карточки ленты человек оценивает образы,
        # ответы ложатся в журнал решений; сразу после — замер понимания «день 0».
        if args.onboarding != "none":
            from . import onboarding as ob

            pools = {}
            for pos in ("main", "kids"):
                look_rng = random.Random(f"looks:{args.seed}:{pos}")  # noqa: S311 — симуляция
                pools[pos] = ob.build_pool(views[pos], pos == "kids", look_rng)
            for run in runs:
                p = run.persona
                util_full = calibrate(p, p.taste_at(1), views[p.position])
                answers, summary = ob.answer(p, util_full, pools[p.position], args.onboarding, rng)
                async with SessionFactory() as session:
                    await ob.apply(session, redis, run.user_id, answers)
                run.onboarding = summary
            async with SessionFactory() as session:
                for run in runs:
                    run.understanding0 = await metrics.understanding(
                        session,
                        redis,
                        user_id=run.user_id,
                        lane=TasteLane.for_position(run.persona.position),
                        position=run.persona.position,
                        filters=run.filters,
                        util=run.utils[1],
                        pool=[
                            it.id
                            for it in metrics.filtered_pool(
                                views[run.persona.position], run.filters
                            )
                        ],
                        day=0,
                    )
            print(f"[seed {args.seed}] старт по образам: {args.onboarding}", file=sys.stderr)  # noqa: T201

        # Мудборд (волна 3): взрослые персоны проходят анкету через `/style/*` до первой сессии.
        # Знак — случайный (`--signs random`): со вкусом он не связан, прогон мерит его как шум.
        if args.mood != "none" or args.signs != "none":
            from sqlalchemy import update

            from app.models.user import User

            from . import moodboard as mb

            mood_rng = random.Random(f"mood:{args.seed}")  # noqa: S311 — симуляция
            for run in runs:
                if run.persona.position != "main":
                    continue
                if args.mood != "none":
                    deck = await mb.deck(client, run.token)
                    answers = mb.answer(run.persona, deck, mood_rng)
                    run.mood = await mb.apply(client, run.token, answers)
                if args.signs == "random":
                    sign = mb.random_sign(mood_rng)
                    async with SessionFactory() as session, session.begin():
                        await session.execute(
                            update(User).where(User.id == run.user_id).values(sun_sign=sign)
                        )
                    run.mood["sign"] = sign
            print(f"[seed {args.seed}] мудборд: {args.mood}, знак: {args.signs}", file=sys.stderr)  # noqa: T201

        days = max(p.sessions for p in personas)
        for day in range(1, days + 1):
            t1 = time.perf_counter()
            for run in runs:
                if day <= run.persona.sessions:
                    await run_session(client, run, day, items_by_id, rng)
            # Понимание — на конец дня, по живому профилю (с сессией этого дня).
            async with SessionFactory() as session:
                for run in runs:
                    if day > run.persona.sessions:
                        continue
                    lane = TasteLane.for_position(run.persona.position)
                    run.understanding.append(
                        await metrics.understanding(
                            session,
                            redis,
                            user_id=run.user_id,
                            lane=lane,
                            position=run.persona.position,
                            filters=run.filters,
                            util=run.utils[day],
                            pool=[
                                it.id
                                for it in metrics.filtered_pool(
                                    views[run.persona.position], run.filters
                                )
                            ],
                            day=day,
                            exclude=frozenset(run.decided),
                            util_next=run.utils.get(day + 1),
                        )
                    )
            await shift_day(engine)
            await clear_valkey(redis)
            await nightly(SessionFactory, redis)
            print(  # noqa: T201
                f"[seed {args.seed}] день {day}: {time.perf_counter() - t1:.0f} c", file=sys.stderr
            )

        # Профиль Shop (размеры, коридор, палитра) — то, что лента думает о ней вне вкуса.
        from app.core.config import get_settings
        from app.services import shop_profile

        profiles: dict[str, Any] = {}
        async with SessionFactory() as session:
            for run in runs:
                prof = await shop_profile.load(
                    session,
                    None,
                    get_settings(),
                    user_id=run.user_id,
                    position=run.persona.position,
                )
                profiles[run.persona.id] = {
                    "sizes": {k: sorted(v) for k, v in prof.sizes.items()},
                    "price_lo": prof.price_lo,
                    "price_hi": prof.price_hi,
                    "colors": sorted(prof.colors),
                }

    out = {
        "seed": args.seed,
        "arm": args.arm,
        "preset": args.preset,
        "catalog": {pos: len(v) for pos, v in views.items()},
        "overrides": args.set or [],
        "onboarding": args.onboarding,
        "mood": args.mood,
        "signs": args.signs,
        "settings": applied,
        "ghosts": ghosts,
        "personas": [
            metrics.persona_result(
                run,
                ghost=ghosts[_ghost_key(run.persona, run.filters)],
                pool=metrics.filtered_pool(views[run.persona.position], run.filters),
                shop_profile=profiles[run.persona.id],
            )
            for run in runs
        ],
        "elapsed_sec": round(time.perf_counter() - t0, 1),
    }
    await engine.dispose()
    await redis.aclose()
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, help="postgresql+asyncpg://…/swap_sim_…")
    ap.add_argument("--redis", default="redis://localhost:6379/12")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--arm", choices=("v2", "v1"), default="v2")
    ap.add_argument("--settings", type=Path)
    ap.add_argument("--preset", choices=("prod", "dev"), default="prod")
    ap.add_argument("--personas")
    ap.add_argument("--set", action="append", help="настройка=значение поверх прод-настроек")
    ap.add_argument(
        "--onboarding", choices=("none", "slider", "slider-random", "pairs"), default="none"
    )
    ap.add_argument("--mood", choices=("none", "all"), default="none")
    ap.add_argument("--signs", choices=("none", "random"), default="none")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    result = asyncio.run(main_async(args))
    args.out.write_text(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
