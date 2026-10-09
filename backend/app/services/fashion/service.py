"""Мода в образе дня: сборка трендов, наши сигналы, гайд, выключатели, словарь, страница CRM
(спека tg-autopost §17, D-181). Сбор внешних сигналов — `fashion/collect.py`, формулы —
`fashion/trends.py`, стилист — `autopost/stylist.py`.

Инварианты:
- сборка трендов (`build_week`) внешних вызовов не делает: читает уже собранные точки Wordstat
  и DataForSEO, свои сигналы считает SQL-ем. Её же зовёт кнопка «Пересобрать» в CRM;
- сырые частотности Wordstat наружу не выходят: страница и payload стилиста видят только классы
  и итоговый индекс (license-гейт §17.8);
- выключен `FASHION_TRENDS_ENABLED` или нет ни одного сигнала — `trends_for_look` отдаёт `None`,
  и образ собирается как раньше. Гайд из CRM действует всегда (справочник — в коде стилиста).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.core.config import Settings
from app.core.errors import AppError
from app.models.autopost import AutopostPost, PostLook
from app.models.category import Category
from app.models.enums import AdminAuditAction, AutopostKind, ShopInteractionOutcome
from app.models.fashion import (
    FashionGuide,
    FashionPhrase,
    FashionSignalPoint,
    FashionSourceRun,
    FashionTrend,
    FashionTrendOverride,
)
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_interaction import LANE_ADULT, ShopInteraction
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.schemas import fashion as schemas
from app.services import audit_service, shop_service
from app.services.autopost import scheduling, wording
from app.services.fashion import clients, trends, vocab
from app.services.weather_score import Conditions, season_ok
from app.shop.registry import parse_disabled

_log = logging.getLogger("swap.fashion")

#: Ключ advisory-лока сборки недели (любое постоянное число, своё у моды).
BUILD_LOCK_KEY = 181_017

#: Группы образа дня — те же, что `autopost.service.LOOK_GROUPS` (тест держит совпадение):
#: каталог тренда и добор считаются ровно по тому, из чего собирается образ.
LOOK_GROUPS = ("TOPS", "BOTTOMS", "DRESSES", "OUTERWEAR", "FOOTWEAR")
#: Наши сигналы: окна (§17.3).
AUDIENCE_WINDOWS = (7, 28)
SUPPLY_DAYS = 30
#: Сколько недель истории читать при сборке: год назад + окно + запас.
HISTORY_WEEKS = 60
#: Тренды недели годны 7 дней; прошлонедельные берём, пока не собраны новые.
TRENDS_MAX_AGE = timedelta(days=13)
#: Последних образов для `recent_accents` и для блока «Образы» страницы.
RECENT_ACCENT_POSTS = 5
PAGE_LOOKS = 14
GUIDE_HISTORY = 20
GUIDE_MAX_CHARS = 8000
GUIDE_PREVIEW_CHARS = 120

SOURCES = ("wordstat", "dataforseo", "audience", "supply")
STATUS_OK, STATUS_ERROR, STATUS_NO_KEY, STATUS_DISABLED = "ok", "error", "no_key", "disabled"
#: Флаг и ключи на месте, но источник ещё не запускался: ждёт ночного сбора.
STATUS_PENDING = "pending"
#: Источник прямо сейчас собирается (итог запишется в конце прохода).
STATUS_RUNNING = "running"


def _now() -> datetime:
    return datetime.now(UTC)


def current_week(now: datetime) -> date:
    """Понедельник текущей недели по Москве — неделя, НА которую собираются тренды."""
    return clients.monday(scheduling.msk_date(now))


def last_full_week(now: datetime) -> date:
    """Понедельник последней полной недели — по ней считаются сигналы."""
    return current_week(now) - timedelta(weeks=1)


# ── статусы источников ────────────────────────────────────────────────────────────────────────


async def set_run(
    session: AsyncSession,
    source: str,
    status: str,
    message: str | None,
    *,
    now: datetime,
    week: date | None = None,
    progress: dict[str, Any] | None = None,
) -> None:
    values: dict[str, Any] = {
        "source": source,
        "status": status,
        "message": (message or None) and message[:300],
        "last_run_at": now,
    }
    if week is not None:
        values["week"] = week
    if progress is not None:
        values["progress"] = progress
    stmt = pg_insert(FashionSourceRun).values(**values)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[FashionSourceRun.source],
            set_={k: stmt.excluded[k] for k in values if k != "source"},
        )
    )


# ── точки рядов ───────────────────────────────────────────────────────────────────────────────


async def upsert_points(
    session: AsyncSession, source: str, key: str, geo: str, series: Mapping[date, float]
) -> None:
    if not series:
        return
    rows = [
        {"source": source, "key": key[:160], "geo": geo, "week": w, "value": float(v)}
        for w, v in series.items()
    ]
    stmt = pg_insert(FashionSignalPoint).values(rows)
    await session.execute(
        stmt.on_conflict_do_update(
            constraint="uq_fashion_signal_points",
            set_={"value": stmt.excluded.value, "fetched_at": func.now()},
        )
    )


async def _load_points(
    session: AsyncSession, source: str, since: date
) -> dict[tuple[str, str], dict[date, float]]:
    out: dict[tuple[str, str], dict[date, float]] = defaultdict(dict)
    rows = await session.execute(
        select(
            FashionSignalPoint.key,
            FashionSignalPoint.geo,
            FashionSignalPoint.week,
            FashionSignalPoint.value,
        ).where(FashionSignalPoint.source == source, FashionSignalPoint.week >= since)
    )
    for key, geo, week, value in rows.all():
        out[(key, geo)][week] = float(value)
    return out


# ── наши сигналы и каталог (SQL) ──────────────────────────────────────────────────────────────


def _value_col(axis: str) -> ColumnElement[Any]:
    if axis == vocab.AXIS_STYLE:
        return func.unnest(vocab.axis_sql(axis))
    return vocab.axis_sql(axis)


def _catalog_where(s: Settings) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = [
        Category.group_key.in_(LOOK_GROUPS),
        *shop_service._visible_where("main"),
    ]
    excluded = parse_disabled(s.autopost_excluded_connectors)
    if excluded:
        where.append(ShopStore.connector_key.not_in(sorted(excluded)))
    return where


async def catalog_counts(
    session: AsyncSession, s: Settings, now: datetime
) -> dict[tuple[str, str], tuple[dict[str, int], int]]:
    """Видимый каталог образа по значению оси: {(ось, КОД): ({атомик: штук}, новинок за 30
    дней)}, плюс итоги каталога под ключом (ось, "") — знаменатель доли новинок."""
    cutoff = now - timedelta(days=SUPPLY_DAYS)
    out: dict[tuple[str, str], tuple[dict[str, int], int]] = {}
    for axis in vocab.AXES:
        inner = (
            select(
                _value_col(axis).label("v"),
                ShopProduct.category_key.label("cat"),
                (ShopProduct.first_seen_at >= cutoff).label("new"),
            )
            .select_from(ShopProduct)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .outerjoin(ShopProductFeatures, ShopProductFeatures.product_id == ShopProduct.id)
            .where(*_catalog_where(s))
            .subquery()
        )
        rows = await session.execute(
            select(
                inner.c.v,
                inner.c.cat,
                func.count(),
                func.count().filter(inner.c.new.is_(True)),
            ).group_by(inner.c.v, inner.c.cat)
        )
        total: dict[str, int] = defaultdict(int)
        total_new = 0
        for v, cat, n, n_new in rows.all():
            if v is None:
                if axis != vocab.AXIS_STYLE:
                    total[str(cat)] += int(n)
                    total_new += int(n_new)
                continue
            code = str(v)
            if not vocab.valid(axis, code):
                continue
            cats, new = out.get((axis, code), ({}, 0))
            cats[str(cat)] = cats.get(str(cat), 0) + int(n)
            out[(axis, code)] = (cats, new + int(n_new))
            if axis != vocab.AXIS_STYLE:
                total[str(cat)] += int(n)
                total_new += int(n_new)
        if axis == vocab.AXIS_STYLE:
            # У стиля товар может нести два тега: знаменатель — товары, а не теги.
            row = (
                await session.execute(
                    select(func.count(), func.count().filter(ShopProduct.first_seen_at >= cutoff))
                    .select_from(ShopProduct)
                    .join(ShopStore, ShopStore.id == ShopProduct.store_id)
                    .join(Category, Category.key == ShopProduct.category_key)
                    .where(*_catalog_where(s))
                )
            ).one()
            out[(axis, "")] = ({"*": int(row[0])}, int(row[1]))
        else:
            out[(axis, "")] = (dict(total), total_new)
    return out


def supply_signals(
    counts: Mapping[tuple[str, str], tuple[dict[str, int], int]],
) -> dict[tuple[str, str], float | None]:
    out: dict[tuple[str, str], float | None] = {}
    for (axis, code), (cats, new) in counts.items():
        if not code:
            continue
        tot_cats, tot_new = counts.get((axis, ""), ({}, 0))
        out[(axis, code)] = trends.supply_z(
            float(new), float(tot_new), float(sum(cats.values())), float(sum(tot_cats.values()))
        )
    return out


async def audience_counts(
    session: AsyncSession, now: datetime, days: int
) -> tuple[dict[tuple[str, str], tuple[int, int]], tuple[int, int]]:
    """Сердечки и решения (HEART + SKIP) по значению оси за `days` дней, взрослая лента; плюс
    итог по всем решениям окна."""
    since = now - timedelta(days=days)
    heart = ShopInteraction.outcome == ShopInteractionOutcome.HEART
    where = [
        ShopInteraction.created_at >= since,
        ShopInteraction.lane == LANE_ADULT,
        ShopInteraction.outcome.in_([ShopInteractionOutcome.HEART, ShopInteractionOutcome.SKIP]),
    ]
    total = (
        await session.execute(
            select(func.count().filter(heart), func.count())
            .select_from(ShopInteraction)
            .where(*where)
        )
    ).one()
    out: dict[tuple[str, str], tuple[int, int]] = {}
    if not total[1]:
        return out, (0, 0)
    for axis in vocab.AXES:
        inner = (
            select(_value_col(axis).label("v"), heart.label("h"))
            .select_from(ShopInteraction)
            .join(ShopProductFeatures, ShopProductFeatures.product_id == ShopInteraction.product_id)
            .where(*where)
            .subquery()
        )
        rows = await session.execute(
            select(inner.c.v, func.count().filter(inner.c.h.is_(True)), func.count())
            .where(inner.c.v.is_not(None))
            .group_by(inner.c.v)
        )
        for v, h, n in rows.all():
            if vocab.valid(axis, str(v)):
                out[(axis, str(v))] = (int(h), int(n))
    return out, (int(total[0]), int(total[1]))


# ── сборка недели ─────────────────────────────────────────────────────────────────────────────


async def _phrases(session: AsyncSession, *, enabled_only: bool = True) -> list[FashionPhrase]:
    q = select(FashionPhrase).order_by(FashionPhrase.id)
    if enabled_only:
        q = q.where(FashionPhrase.enabled.is_(True))
    return list(await session.scalars(q))


def dfs_base_key(base: str, phrase: str) -> str:
    """Ключ точки базовой фразы DataForSEO: шкала Google Trends своя у каждого запроса, поэтому
    база хранится рядом с каждой фразой своего запроса, а не одним рядом на категорию."""
    return f"{base}|{phrase}"


def search_values(
    phrases: Sequence[FashionPhrase],
    wordstat: Mapping[tuple[str, str], Mapping[date, float]],
    dfs: Mapping[tuple[str, str], Mapping[date, float]],
    *,
    last_week: date,
    countries: Sequence[str],
) -> dict[tuple[str, str], tuple[dict[str, float | None], list[str]]]:
    """Поисковые сигналы по значению оси: {(ось, КОД): ({ru, msk, spb, kzn, global: z},
    категории с ростом)}. Чистая функция над точками."""
    per_geo: dict[tuple[str, str], dict[str, list[trends.PhraseSignal]]] = defaultdict(
        lambda: defaultdict(list)
    )
    rising_cats: dict[tuple[str, str], set[str]] = defaultdict(set)
    for p in phrases:
        key = (p.axis, p.value)
        per_geo[key]  # значение есть в словаре — строка на странице будет, даже без сигнала
        for field_name, region in vocab.WORDSTAT_REGIONS.items():
            series = wordstat.get((p.phrase_ru, region))
            if not series:
                continue
            base = wordstat.get((p.baseline_ru, region)) if p.baseline_ru else None
            if p.baseline_ru and not base:
                continue
            sig = trends.phrase_signal(
                series, base, last_week, shrink_k=trends.SHRINK_K["wordstat"]
            )
            if sig is not None:
                per_geo[key][field_name].append(sig)
                if field_name == "ru" and sig.z > 0 and p.category_key:
                    rising_cats[key].add(p.category_key)
        glob = p.phrases_global if isinstance(p.phrases_global, dict) else {}
        for country in countries:
            word = glob.get(country)
            if not isinstance(word, str) or not word:
                continue
            series = dfs.get((word, country))
            if not series:
                continue
            base_word = vocab.GLOBAL_BASELINES.get(p.baseline_ru or "", {}).get(country)
            base = dfs.get((dfs_base_key(base_word, word), country)) if base_word else None
            sig = trends.phrase_signal(
                series, base, last_week, shrink_k=trends.SHRINK_K["dataforseo"]
            )
            if sig is not None:
                per_geo[key]["global"].append(sig)
                if sig.z > 0 and p.category_key:
                    rising_cats[key].add(p.category_key)
    out: dict[tuple[str, str], tuple[dict[str, float | None], list[str]]] = {}
    for key, geos in per_geo.items():
        z = {f: trends.aggregate(geos.get(f, [])) for f in ("ru", "msk", "spb", "kzn", "global")}
        out[key] = (z, sorted(rising_cats.get(key, set())))
    return out


async def _overrides(session: AsyncSession) -> dict[tuple[str, str], str]:
    rows = await session.execute(
        select(FashionTrendOverride.axis, FashionTrendOverride.value, FashionTrendOverride.mode)
    )
    return {(a, v): m for a, v, m in rows.all()}


async def build_week(session: AsyncSession, s: Settings, *, now: datetime) -> FashionTrend:
    """Тренды недели из собранных точек и наших сигналов. Без внешних вызовов; идемпотентно
    (перезаписывает строку недели). Коммит — за вызывающим."""
    week = current_week(now)
    last = last_full_week(now)
    since = last - timedelta(weeks=HISTORY_WEEKS)
    phrases = await _phrases(session)
    wordstat = await _load_points(session, "wordstat", since)
    dfs = await _load_points(session, "dataforseo", since)
    search = search_values(
        phrases,
        wordstat,
        dfs,
        last_week=last,
        countries=vocab.countries(s.fashion_global_countries),
    )

    counts = await catalog_counts(session, s, now)
    supply = supply_signals(counts)
    aud7, tot7 = await audience_counts(session, now, AUDIENCE_WINDOWS[0])
    aud28, tot28 = await audience_counts(session, now, AUDIENCE_WINDOWS[1])

    values: list[trends.ValueTrend] = []
    for key in sorted(search):
        z, cats = search[key]
        h7, n7 = aud7.get(key, (0, 0))
        h28, n28 = aud28.get(key, (0, 0))
        z_aud = trends.audience_signal(
            trends.audience_z(h7, n7, *tot7) if n7 else None,
            trends.audience_z(h28, n28, *tot28) if n28 else None,
        )
        zs: dict[str, float | None] = {
            **z,
            "audience": z_aud,
            "supply": supply.get(key),
        }
        zs = {k: (round(v, 4) if v is not None else None) for k, v in zs.items()}
        catalog = counts.get(key, ({}, 0))[0]
        values.append(
            trends.ValueTrend(
                axis=key[0],
                value=key[1],
                z=zs,
                score=(None if (sc := trends.combine(zs)) is None else round(sc, 4)),
                categories=cats,
                catalog=dict(catalog),
            )
        )
        if zs["audience"] is not None:
            await upsert_points(
                session, "audience", f"{key[0]}:{key[1]}", "7d", {last: float(zs["audience"])}
            )
        if zs["supply"] is not None:
            await upsert_points(
                session, "supply", f"{key[0]}:{key[1]}", "30d", {last: float(zs["supply"])}
            )

    sel = trends.select(values, await _overrides(session))
    payload = trends.block(trends.iso_week(week), sel)
    # Две сборки разом (двойное «Пересобрать» или кнопка во время ночного тика) обе не нашли бы
    # строку недели и упали на UNIQUE (security L2): сборки идут по очереди до коммита.
    await session.execute(select(func.pg_advisory_xact_lock(BUILD_LOCK_KEY)))
    row = await session.scalar(select(FashionTrend).where(FashionTrend.week == week))
    if row is None:
        row = FashionTrend(week=week)
        session.add(row)
    row.items = [v.as_json() for v in values]
    row.payload = payload
    row.built_at = now
    await set_run(
        session,
        "audience",
        STATUS_OK,
        None if tot7[1] else "нет решений по карточкам за 7 дней",
        now=now,
    )
    await set_run(session, "supply", STATUS_OK, None, now=now)
    await session.flush()
    return row


# ── использование в образе дня ────────────────────────────────────────────────────────────────


async def latest_trend(session: AsyncSession, now: datetime) -> FashionTrend | None:
    week = current_week(now)
    row: FashionTrend | None = await session.scalar(
        select(FashionTrend)
        .where(FashionTrend.week <= week, FashionTrend.week >= week - TRENDS_MAX_AGE)
        .order_by(FashionTrend.week.desc())
        .limit(1)
    )
    return row


async def trends_for_look(
    session: AsyncSession, s: Settings, cond: Conditions | None, *, now: datetime
) -> dict[str, Any] | None:
    """Блок `trends` для стилиста на сегодня: тренды недели, выключатели владельца на этот
    момент и фильтр «есть в каталоге подходящие по погоде вещи». `None` — флаг выключен, трендов
    нет или выбирать нечего: образ собирается как раньше."""
    if not s.fashion_trends_enabled:
        return None
    row = await latest_trend(session, now)
    if row is None:
        return None
    values = [trends.ValueTrend.from_json(v) for v in row.items or []]
    sel = trends.select(values, await _overrides(session), season=lambda c: season_ok(c, cond))
    return trends.block(trends.iso_week(row.week), sel)


def in_entries(block: Mapping[str, Any] | None) -> list[tuple[str, str, list[str]]]:
    """(ось, КОД, атомики тренда) из блока — для добора в пул (§17.5). Атомики восстанавливаются
    по названиям категорий блока."""
    if not block:
        return []
    by_name = {name: key for key, name in vocab.CATEGORY_NAMES.items()}
    out: list[tuple[str, str, list[str]]] = []
    for e in block.get("in") or []:
        axis, value = str(e.get("axis")), str(e.get("value", "")).upper()
        if vocab.valid(axis, value):
            cats = [by_name[c] for c in e.get("categories") or [] if c in by_name]
            out.append((axis, value, cats))
    return out


async def recent_accents(session: AsyncSession) -> list[dict[str, str]]:
    """Акценты последних образов дня (`data.stylist.accents`), свежие первыми, без дублей —
    строчными, как в блоке `trends`."""
    rows = await session.scalars(
        select(AutopostPost.data)
        .where(AutopostPost.kind == AutopostKind.DAILY_LOOK.value)
        .order_by(AutopostPost.id.desc())
        .limit(RECENT_ACCENT_POSTS)
    )
    out: list[dict[str, str]] = []
    for data in rows:
        for a in ((data or {}).get("stylist") or {}).get("accents") or []:
            if not isinstance(a, dict):
                continue
            entry = {"axis": str(a.get("axis")), "value": str(a.get("value", "")).lower()}
            if entry not in out:
                out.append(entry)
    return out


async def active_guide_text(session: AsyncSession) -> str | None:
    text: str | None = await session.scalar(
        select(FashionGuide.text).where(FashionGuide.is_active.is_(True)).limit(1)
    )
    return text.strip() if text and text.strip() else None


# ── CRM: гайд, выключатели, словарь ───────────────────────────────────────────────────────────


async def _names(session: AsyncSession, ids: Iterable[int | None]) -> dict[int, str]:
    clean = {i for i in ids if i}
    if not clean:
        return {}
    rows = await session.execute(select(User.id, User.name).where(User.id.in_(clean)))
    return {uid: name for uid, name in rows.all() if name}


def _guide_out(g: FashionGuide, names: Mapping[int, str]) -> schemas.GuideOut:
    return schemas.GuideOut(
        id=g.id,
        text=g.text,
        updated_at=g.updated_at,
        updated_by=names.get(g.updated_by) if g.updated_by else None,
    )


async def save_guide(
    session: AsyncSession, text: str, *, actor_id: int, actor_ip: str | None
) -> schemas.GuideOut:
    """Новая активная версия гайда; прошлая остаётся в истории. Пустой — 422."""
    clean = text.strip()
    if not clean:
        raise AppError("validation_error", "Гайд пустой: напиши текст или оставь прежний.", 422)
    if len(clean) > GUIDE_MAX_CHARS:
        raise AppError(
            "validation_error", f"Гайд длиннее {GUIDE_MAX_CHARS} символов: сократи.", 422
        )
    now = _now()
    await session.execute(
        update(FashionGuide).where(FashionGuide.is_active.is_(True)).values(is_active=False)
    )
    g = FashionGuide(text=clean, is_active=True, updated_by=actor_id, updated_at=now)
    session.add(g)
    await session.flush()
    audit_service.record(
        session,
        AdminAuditAction.FASHION_GUIDE_UPDATE,
        moderator_id=actor_id,
        moderator_ip=actor_ip,
        target_type="fashion_guide",
        target_id=g.id,
    )
    await session.commit()
    return _guide_out(g, await _names(session, [actor_id]))


async def set_override(
    session: AsyncSession,
    axis: str,
    value: str,
    mode: str | None,
    *,
    actor_id: int,
    actor_ip: str | None,
) -> None:
    value = value.upper()
    if not vocab.valid(axis, value):
        raise AppError("validation_error", "Нет такого значения в словаре оси.", 422)
    if mode is None:
        await session.execute(
            delete(FashionTrendOverride).where(
                FashionTrendOverride.axis == axis, FashionTrendOverride.value == value
            )
        )
    else:
        stmt = pg_insert(FashionTrendOverride).values(
            axis=axis, value=value, mode=mode, updated_by=actor_id, updated_at=_now()
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[FashionTrendOverride.axis, FashionTrendOverride.value],
                set_={
                    "mode": stmt.excluded.mode,
                    "updated_by": stmt.excluded.updated_by,
                    "updated_at": stmt.excluded.updated_at,
                },
            )
        )
    audit_service.record(
        session,
        AdminAuditAction.FASHION_OVERRIDE,
        moderator_id=actor_id,
        moderator_ip=actor_ip,
        target_type="fashion_trend",
        reason=f"{axis}:{value}:{mode or 'auto'}",
    )
    await session.commit()


def _phrase_out(p: FashionPhrase) -> schemas.PhraseOut:
    return schemas.PhraseOut(
        id=p.id,
        axis=p.axis,
        value=p.value,
        category_key=p.category_key,
        phrase_ru=p.phrase_ru,
        baseline_ru=p.baseline_ru,
        phrases_global=dict(p.phrases_global or {}),
        enabled=p.enabled,
    )


async def list_phrases(
    session: AsyncSession, *, q: str | None, axis: str | None, page: int, limit: int
) -> schemas.PhraseListOut:
    where: list[ColumnElement[bool]] = []
    if axis:
        where.append(FashionPhrase.axis == axis)
    if q and q.strip():
        # `%` и `_` во вводе — буквы, а не шаблон (security L3).
        needle = q.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append(func.lower(FashionPhrase.phrase_ru).like(f"%{needle}%", escape="\\"))
    total = int(
        await session.scalar(select(func.count()).select_from(FashionPhrase).where(*where)) or 0
    )
    rows = await session.scalars(
        select(FashionPhrase)
        .where(*where)
        .order_by(FashionPhrase.axis, FashionPhrase.value, FashionPhrase.id)
        .offset((page - 1) * limit)
        .limit(limit)
    )
    return schemas.PhraseListOut(items=[_phrase_out(p) for p in rows], total=total)


def _check_phrase(axis: str, value: str, category_key: str | None) -> None:
    if not vocab.valid(axis, value):
        raise AppError("validation_error", "Значение не из словаря этой оси.", 422)
    if category_key is not None and category_key not in vocab.CATEGORY_NAMES:
        raise AppError("validation_error", "Нет такой категории.", 422)


async def create_phrase(
    session: AsyncSession, body: schemas.PhraseIn, *, actor_id: int, actor_ip: str | None
) -> schemas.PhraseOut:
    value = body.value.upper()
    _check_phrase(body.axis, value, body.category_key)
    exists = await session.scalar(
        select(FashionPhrase.id).where(FashionPhrase.phrase_ru == body.phrase_ru)
    )
    if exists is not None:
        raise AppError("fashion_phrase_exists", "Такая фраза уже есть в словаре.", 409)
    p = FashionPhrase(
        axis=body.axis,
        value=value,
        category_key=body.category_key,
        phrase_ru=body.phrase_ru,
        baseline_ru=body.baseline_ru,
        phrases_global=dict(body.phrases_global),
        enabled=body.enabled,
        updated_by=actor_id,
        updated_at=_now(),
    )
    session.add(p)
    await session.flush()
    audit_service.record(
        session,
        AdminAuditAction.FASHION_PHRASE_CREATE,
        moderator_id=actor_id,
        moderator_ip=actor_ip,
        target_type="fashion_phrase",
        target_id=p.id,
    )
    await session.commit()
    return _phrase_out(p)


async def patch_phrase(
    session: AsyncSession,
    phrase_id: int,
    body: schemas.PhrasePatchIn,
    *,
    actor_id: int,
    actor_ip: str | None,
) -> schemas.PhraseOut:
    p = await session.get(FashionPhrase, phrase_id, with_for_update=True)
    if p is None:
        raise AppError("not_found", "Фразы нет.", 404)
    fields = body.model_dump(exclude_unset=True)
    if "value" in fields and fields["value"] is not None:
        fields["value"] = str(fields["value"]).upper()
    for name in ("axis", "value", "phrase_ru", "enabled", "phrases_global"):
        if name in fields and fields[name] is None:
            raise AppError("validation_error", f"{name}: пустое значение.", 422)
    merged_axis = fields.get("axis", p.axis)
    merged_value = fields.get("value", p.value)
    merged_cat = fields["category_key"] if "category_key" in fields else p.category_key
    _check_phrase(merged_axis, merged_value, merged_cat)
    if "phrase_ru" in fields and fields["phrase_ru"] != p.phrase_ru:
        clash = await session.scalar(
            select(FashionPhrase.id).where(
                FashionPhrase.phrase_ru == fields["phrase_ru"], FashionPhrase.id != p.id
            )
        )
        if clash is not None:
            raise AppError("fashion_phrase_exists", "Такая фраза уже есть в словаре.", 409)
    for name, val in fields.items():
        setattr(p, name, dict(val) if name == "phrases_global" else val)
    p.updated_by = actor_id
    p.updated_at = _now()
    audit_service.record(
        session,
        AdminAuditAction.FASHION_PHRASE_UPDATE,
        moderator_id=actor_id,
        moderator_ip=actor_ip,
        target_type="fashion_phrase",
        target_id=p.id,
    )
    await session.commit()
    return _phrase_out(p)


async def rebuild(
    session: AsyncSession, s: Settings, *, actor_id: int, actor_ip: str | None
) -> schemas.WeekOut | None:
    now = _now()
    row = await build_week(session, s, now=now)
    audit_service.record(
        session,
        AdminAuditAction.FASHION_REBUILD,
        moderator_id=actor_id,
        moderator_ip=actor_ip,
        target_type="fashion_trend",
        target_id=row.id,
    )
    await session.commit()
    return week_out(row, await _overrides(session))


# ── страница CRM ──────────────────────────────────────────────────────────────────────────────


def week_out(row: FashionTrend, overrides: Mapping[tuple[str, str], str]) -> schemas.WeekOut:
    """Неделя для страницы: классы по источникам и итог, без сырых чисел. `in_payload` и
    `payload` — с выключателями на этот момент и без фильтра погоды дня (он применяется в момент
    образа, см. `trends_for_look`)."""
    values = [trends.ValueTrend.from_json(v) for v in row.items or []]
    sel = trends.select(values, overrides)
    picked = {(v.axis, v.value) for v in sel.in_}
    items = [
        schemas.WeekItemOut(
            axis=v.axis,
            value=v.value,
            cls=v.cls or trends.CLS_FLAT,
            score=round(v.score, 3) if v.score is not None else 0.0,
            signals={f: trends.classify(v.z.get(f)) for f in trends.SIGNAL_FIELDS},
            catalog_count=v.catalog_count(),
            override=overrides.get((v.axis, v.value)),
            in_payload=(v.axis, v.value) in picked,
        )
        for v in sorted(
            values, key=lambda v: (-(v.score if v.score is not None else -99.0), v.axis, v.value)
        )
    ]
    return schemas.WeekOut(
        week=trends.iso_week(row.week),
        built_at=row.built_at,
        items=items,
        out=[schemas.AxisValueOut(axis=v.axis, value=v.value) for v in sel.out],
        payload=trends.block(trends.iso_week(row.week), sel),
    )


def _source_status(s: Settings, source: str) -> str:
    if not s.fashion_trends_enabled:
        return STATUS_DISABLED
    if source == "wordstat" and not clients.wordstat_configured(s):
        return STATUS_NO_KEY
    if source == "dataforseo" and not clients.dataforseo_configured(s):
        return STATUS_NO_KEY
    return STATUS_PENDING


async def _looks(session: AsyncSession) -> list[schemas.LookOut]:
    posts = list(
        await session.scalars(
            select(AutopostPost)
            .where(AutopostPost.kind == AutopostKind.DAILY_LOOK.value)
            .order_by(AutopostPost.id.desc())
            .limit(PAGE_LOOKS)
        )
    )
    look_ids = {p.post_look_id for p in posts if p.post_look_id}
    looks = {
        pl.id: pl
        for pl in await session.scalars(select(PostLook).where(PostLook.id.in_(look_ids or {0})))
    }
    pids = {int(m["product_id"]) for pl in looks.values() for m in pl.members}
    prods = {
        p.id: p
        for p in await session.scalars(select(ShopProduct).where(ShopProduct.id.in_(pids or {0})))
    }
    out: list[schemas.LookOut] = []
    for p in posts:
        data = p.data or {}
        styl = data.get("stylist") or {}
        pl = looks.get(p.post_look_id) if p.post_look_id else None
        items: list[schemas.LookItemOut] = []
        for m in pl.members if pl else []:
            prod = prods.get(int(m["product_id"]))
            if prod is not None:
                items.append(
                    schemas.LookItemOut(
                        title=prod.title,
                        category=wording.product_word(prod.title, prod.category_key),
                    )
                )
        out.append(
            schemas.LookOut(
                post_id=p.id,
                for_date=p.for_date,
                items=items,
                accents=[
                    schemas.AxisValueOut(axis=str(a.get("axis")), value=str(a.get("value")))
                    for a in styl.get("accents") or []
                    if isinstance(a, dict)
                ],
                why=styl.get("why"),
                mood=(data.get("values") or {}).get("mood"),
            )
        )
    return out


async def page(session: AsyncSession, s: Settings) -> schemas.FashionPageOut:
    guides = list(
        await session.scalars(
            select(FashionGuide)
            .order_by(FashionGuide.is_active.desc(), FashionGuide.id.desc())
            .limit(GUIDE_HISTORY + 1)
        )
    )
    names = await _names(session, [g.updated_by for g in guides])
    active = next((g for g in guides if g.is_active), None)
    history = [
        schemas.GuideHistoryOut(
            id=g.id,
            updated_at=g.updated_at,
            updated_by=names.get(g.updated_by) if g.updated_by else None,
            preview=g.text.strip()[:GUIDE_PREVIEW_CHARS],
        )
        for g in guides
        if not g.is_active
    ][:GUIDE_HISTORY]
    now = _now()
    row = await latest_trend(session, now)
    runs = {r.source: r for r in await session.scalars(select(FashionSourceRun))}
    sources = []
    for src in SOURCES:
        r = runs.get(src)
        if r is None:
            sources.append(
                schemas.SourceOut(
                    source=src,
                    last_run_at=None,
                    status=_source_status(s, src),
                    message="ещё не запускался",
                )
            )
        else:
            sources.append(
                schemas.SourceOut(
                    source=src,
                    last_run_at=r.last_run_at,
                    status=r.status,
                    message=r.message,
                )
            )
    return schemas.FashionPageOut(
        guide=_guide_out(active, names) if active else None,
        guide_history=history,
        week=week_out(row, await _overrides(session)) if row is not None else None,
        sources=sources,
        looks=await _looks(session),
        enabled=s.fashion_trends_enabled,
    )
