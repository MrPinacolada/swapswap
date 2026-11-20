"""Вкладка «Стиль»: ответы анкеты, профиль, лупа для подбора (SWAP 2.0, волна 3, `14-wave3-spec.md`
шаги 2–3). Расчёт — `style_profile` (чистая функция), словари — `style_dicts`.

Лупа (`style_lens:{uid}` в Valkey) — сжатый профиль для подбора образов и ленты. До «Собрать»
в ней только её прямое слово: «не хочу» и явные цвета; остальное — после `completed_at`.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.enums import WardrobeSourceType
from app.models.new_accent import StyleProfile
from app.models.shop import ShopFavorite, ShopSwipeLeft
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.schemas.style import (
    StyleChipRead,
    StyleExplainRead,
    StyleNitPrefRead,
    StyleOptionRead,
    StylePaletteRead,
    StyleProfileRead,
    StyleTasteRowRead,
    StyleV4AnswersIn,
    StyleV4CatalogRead,
    StyleV4ColorRead,
    StyleV4QuestionRead,
    StyleV4Read,
    StyleV4StyleRead,
)
from app.services import (
    onboarding2_service,
    shop_service,
    style_profile,
    style_v4,
    taste_context,
)
from app.services.autopost import zodiac
from app.services.storage import StorageProvider
from app.services.style_dicts import DICTS
from app.services.stylist import prefs as nit_prefs

_log = logging.getLogger(__name__)

LENS_TTL_SEC: Final = 7 * 86_400
LENS_FILL_TTL_SEC: Final = 3600


def lens_key(user_id: int) -> str:
    return f"style_lens:{user_id}"


def _chips(keys: list[str] | None = None) -> list[StyleChipRead]:
    chips = (
        # Фишки `v4_*` выводятся из границ анкеты v4, выбора среди них нет — в список чипов не идут.
        [c for c in DICTS.avoid.values() if not c.key.startswith("v4_")]
        if keys is None
        else [DICTS.avoid[k] for k in keys if k in DICTS.avoid]
    )
    return [
        StyleChipRead(key=c.key, label=c.label, detect="attr" if c.detect == "attr" else "stem")
        for c in chips
    ]


async def _row(session: AsyncSession, user_id: int, *, lock: bool = False) -> StyleProfile | None:
    q = select(StyleProfile).where(StyleProfile.user_id == user_id)
    if lock:
        q = q.with_for_update()
    row: StyleProfile | None = await session.scalar(q)
    return row


def _profile_read(row: StyleProfile) -> StyleProfileRead:
    return StyleProfileRead(
        words=list(row.words or []),
        palette=[StylePaletteRead(hex=c["hex"], name=c["name"]) for c in row.palette or []],
        avoid=_chips(list(row.avoid or [])),
    )


def _compute(answers: Mapping[str, Any]) -> style_profile.Profile:
    """Профиль из ответов: анкета v4 (`answers["v4"]`), если она есть, иначе прежняя (до шага 7)."""
    v4 = answers.get("v4")
    if isinstance(v4, Mapping):
        return style_v4.compute(v4, answers.get("mood_items") or ())
    return style_profile.compute(answers)


def _store(row: StyleProfile, p: style_profile.Profile) -> None:
    row.palette = p.palette
    row.silhouettes = [
        {"axis": axis, "value": code, "w": w}
        for axis in ("silhouette", "fit", "length")
        for code, w in p.axes.get(axis, [])
    ]
    row.moods = [{"tag": code, "w": w} for code, w in p.axes.get("styles", [])]
    row.avoid = p.avoid
    row.words = p.words
    row.animal = (row.answers or {}).get("animal")
    answers = dict(row.answers or {})
    answers["derived"] = {axis: p.axes.get(axis, []) for axis in ("material", "print")}
    row.answers = answers


def _catalog_v4(storage: StorageProvider) -> StyleV4CatalogRead:
    c = style_v4.CATALOG
    return StyleV4CatalogRead(
        react=[StyleOptionRead(key=k, label=v) for k, v in c.react_labels.items()],
        styles=[
            StyleV4StyleRead(
                id=s.id,
                core=s.core,
                name=s.name,
                words=list(s.words),
                pal=list(s.pal),
                img=storage.url(s.img),
            )
            for s in c.styles.values()
        ],
        questions=[
            StyleV4QuestionRead(id=q.id, text=q.text, max=q.max, options=list(q.options))
            for q in c.questions.values()
        ],
        lengths=list(c.lengths),
        heel=list(c.heel),
        metal=list(c.metal),
        colors=[StyleV4ColorRead(name=n, hex=h) for n, (h, _f) in c.colors.items()],
    )


async def state_v4(session: AsyncSession, storage: StorageProvider, user_id: int) -> StyleV4Read:
    row = await _row(session, user_id)
    answers = dict((row.answers or {}).get("v4") or {}) if row is not None else {}
    built = row is not None and row.completed_at is not None and bool(answers)
    return StyleV4Read(
        catalog=_catalog_v4(storage),
        answers=answers or style_v4.empty(),
        next_style=style_v4.next_style(answers) if answers.get("order") else None,
        styles_done=style_v4.styles_done(answers),
        rev=row.answers_rev if row is not None else 0,
        profile=_profile_read(row) if built and row is not None else None,
        photos={
            str(slot): storage.url(str(key), ttl_sec=PHOTO_URL_TTL_SEC)
            for slot, key in ((row.mood_photos or {}) if row is not None else {}).items()
            if slot in style_v4.PHOTO_SLOTS and key
        },
    )


#: Её фото в ответе — короткой подписанной ссылкой (как превью в CRM, D-182 L-3).
PHOTO_URL_TTL_SEC = 600
PHOTO_PREFIX = "mood4"


async def put_photo_v4(
    session: AsyncSession,
    storage: StorageProvider,
    user_id: int,
    slot: str,
    data: bytes,
    content_type: str,
    ext: str,
) -> str | None:
    """Её фото в слот мудборда (шаг 4.1): приватный `mood4/{user}/{slot}-….{ext}`, новый ключ на
    каждую замену (кэш и старые ссылки не показывают прежнее). → прежний ключ слота — удалить
    после коммита. Объект кладётся до записи: упадёт запись — его подберёт сброс мудборда."""
    if slot not in style_v4.PHOTO_SLOTS:
        raise AppError("not_found", "Нет такого фото.", 404)
    row = await _row(session, user_id, lock=True)
    if row is None:
        await session.execute(
            pg_insert(StyleProfile).values(user_id=user_id).on_conflict_do_nothing()
        )
        row = await _row(session, user_id, lock=True)
        assert row is not None  # noqa: S101 — строка только что вставлена или уже была
    key = f"{PHOTO_PREFIX}/{user_id}/{slot}-{uuid.uuid4().hex[:12]}.{ext}"
    await storage.put(key, data, content_type)
    photos = dict(row.mood_photos or {})
    old = photos.get(slot)
    photos[slot] = key
    row.mood_photos = photos
    await session.flush()
    return str(old) if old else None


async def drop_photo_v4(session: AsyncSession, user_id: int, slot: str) -> str | None:
    """Убрать фото из слота. → ключ объекта — удалить после коммита."""
    if slot not in style_v4.PHOTO_SLOTS:
        raise AppError("not_found", "Нет такого фото.", 404)
    row = await _row(session, user_id, lock=True)
    if row is None:
        return None
    photos = dict(row.mood_photos or {})
    old = photos.pop(slot, None)
    row.mood_photos = photos or None
    await session.flush()
    return str(old) if old else None


async def drop_photos_v4(session: AsyncSession, user_id: int) -> list[str]:
    """Все её фото мудборда — при отзыве «Моё фото в мудбордах» (шаг 6, D-197). Отметка о фото
    в рост, ставшем фото для примерки, остаётся: та копия живёт по цели примерки. → ключи
    объектов — удалить после коммита."""
    row = await _row(session, user_id, lock=True)
    if row is None or not row.mood_photos:
        return []
    photos = dict(row.mood_photos)
    keys = [str(photos.pop(s)) for s in style_v4.PHOTO_SLOTS if photos.get(s)]
    row.mood_photos = photos or None
    await session.flush()
    return keys


async def save_v4(
    session: AsyncSession,
    redis: Redis | None,
    storage: StorageProvider,
    user_id: int,
    body: StyleV4AnswersIn,
) -> StyleV4Read:
    """Шаг анкеты v4 сохраняется сразу (возврат открывает тот же шаг). Профиль начинает действовать,
    как только отвечены все 28 стилей, и дальше пересчитывается на каждом сохранении."""
    row = await _row(session, user_id, lock=True)
    if row is None:
        await session.execute(
            pg_insert(StyleProfile).values(user_id=user_id).on_conflict_do_nothing()
        )
        row = await _row(session, user_id, lock=True)
        assert row is not None  # noqa: S101 — строка только что вставлена или уже была
    answers: dict[str, Any] = dict(row.answers or {})
    before = answers.get("v4")
    v4 = style_v4.merge(
        before if isinstance(before, Mapping) else None, body.model_dump(exclude_unset=True)
    )
    answers["v4"] = v4
    row.answers = answers
    if v4 != before:
        row.answers_rev = (row.answers_rev or 0) + 1
    if style_v4.styles_done(v4):
        now = datetime.now(UTC)
        row.completed_at = row.completed_at or now
        row.built_at = now
        _store(row, _compute(answers))
    await session.flush()
    await _cache_lens(session, redis, row)
    return await state_v4(session, storage, user_id)


async def seed_legacy_profile(
    session: AsyncSession, redis: Redis | None, user_id: int, answers: Mapping[str, Any]
) -> StyleProfile:
    """Профиль из ответов прежней анкеты (доски, слова, цвета, «не хочу») без ручек — для симуляции
    ленты (`scripts/feed_sim`) и тестов. Саму анкету люди больше не проходят (шаг 7 мудборда v4),
    а у прошедших её раньше профиль считается тем же `_compute`."""
    await session.execute(pg_insert(StyleProfile).values(user_id=user_id).on_conflict_do_nothing())
    row = await _row(session, user_id, lock=True)
    assert row is not None  # noqa: S101 — строка только что вставлена или уже была
    now = datetime.now(UTC)
    row.answers = dict(answers)
    row.completed_at = row.completed_at or now
    row.built_at = now
    _store(row, _compute(row.answers))
    await session.flush()
    await _cache_lens(session, redis, row)
    return row


async def reset(session: AsyncSession, redis: Redis | None, user_id: int) -> None:
    row = await _row(session, user_id, lock=True)
    if row is not None:
        await session.delete(row)
    await forget(redis, user_id)


def _lens_of(row: StyleProfile) -> dict[str, Any] | None:
    answers = row.answers or {}
    if row.completed_at is not None:
        return style_profile.lens(_compute(answers))
    avoid = [a for a in answers.get("avoid") or () if a in DICTS.avoid]
    families = [DICTS.colors[c].family for c in answers.get("colors") or () if c in DICTS.colors]
    if not avoid and not families:
        return None
    return {"families": families, "axes": {}, "avoid": avoid}


async def _write_lens(
    redis: Redis | None, user_id: int, lens: dict[str, Any] | None, *, fill: bool = False
) -> None:
    """Пустая лупа тоже кэшируется (`null`): у большинства профиля нет, и без этого каждая
    страница ленты ходила бы в базу (4.3: «без нового запроса в БД на страницу»).

    `fill` — дозапись из чтения (`lens_for`): только если ключа нет (NX) и на час. Иначе страница
    ленты, прочитавшая базу до коммита ответа или сброса, перезаписала бы свежую лупу старой на
    неделю."""
    if redis is None:
        return
    try:
        if fill:
            await redis.set(lens_key(user_id), json.dumps(lens), ex=LENS_FILL_TTL_SEC, nx=True)
        else:
            await redis.set(lens_key(user_id), json.dumps(lens), ex=LENS_TTL_SEC)
    except Exception:  # noqa: BLE001 — кэш, правда в БД
        _log.warning("style lens cache write failed", exc_info=True)


async def _merged(
    session: AsyncSession, user_id: int, row: StyleProfile | None
) -> dict[str, Any] | None:
    """Лупа = мудборд + слой Нити поверх (свежее сказанное перебивает анкету)."""
    base = _lens_of(row) if row is not None else None
    return nit_prefs.apply(base, await nit_prefs.layer(session, user_id))


async def apply_plan(
    session: AsyncSession, redis: Redis | None, user_id: int, plan: Mapping[str, Any] | None
) -> None:
    """Тройка готова (шаг 3.4): вещи её замысла — слоем «на мудбордах» в профиль, лупа ленты и
    «Сегодня» — заново. Ревизия ответов не растёт: мудборды от этого не «устаревают». Пустой
    замысел (прежний коллаж, «Вернуть прежний» без него) слой не трогает."""
    items = style_v4.plan_items(plan)
    if not items:
        return
    row = await _row(session, user_id, lock=True)
    if row is None or not isinstance((row.answers or {}).get("v4"), Mapping):
        return
    answers = dict(row.answers or {})
    answers["mood_items"] = items
    row.answers = answers
    if row.completed_at is not None:
        _store(row, _compute(answers))
    await session.flush()
    await _cache_lens(session, redis, row)


async def _cache_lens(session: AsyncSession, redis: Redis | None, row: StyleProfile) -> None:
    await _write_lens(redis, row.user_id, await _merged(session, row.user_id, row))


async def lens_for(
    session: AsyncSession, redis: Redis | None, user_id: int
) -> dict[str, Any] | None:
    """Лупа для подбора и ленты: из Valkey, при промахе — из БД (и обратно в кэш, пустая тоже).
    Слой Нити уже внутри: правка сказанного сбрасывает ключ (`forget`)."""
    if redis is not None:
        try:
            raw = await redis.get(lens_key(user_id))
            if raw is not None:
                cached: dict[str, Any] | None = json.loads(raw)
                return cached
        except Exception:  # noqa: BLE001
            _log.warning("style lens cache read failed", exc_info=True)
    lens = await _merged(session, user_id, await _row(session, user_id))
    await _write_lens(redis, user_id, lens, fill=True)
    return lens


#: Строки «что ещё знает подбор» (волна 4, 7.3) — подписи на экране, порядок как в контексте Нити.
_TASTE_ROWS: Final = (
    ("likes", "Нравится в ленте"),
    ("skips", "Пролистываешь в ленте"),
    ("today", "Образ на сегодня"),
    ("shelf", "Образы на полке"),
    ("tryons", "Примерки"),
    ("outs", "Переходы в магазины"),
)


async def explain(
    session: AsyncSession, redis: Redis | None, settings: Settings, user: User
) -> StyleExplainRead:
    """«Что учитываю в образах» (4.4): что подбор знает о ней. Знак словами, без даты. С волны 4 —
    тем же сборщиком, что контекст Нити (`taste_context`): что видит Нить, то видит и она."""
    taste = await taste_context.build(session, redis, settings, user)
    row = await _row(session, user.id)
    built = row is not None and row.completed_at is not None
    answers = (row.answers or {}) if row is not None else {}
    avoid = [a for a in answers.get("avoid") or () if a in DICTS.avoid]
    sign: str | None = None
    sun = zodiac.by_key(user.sun_sign)
    if sun is not None:
        venus = DICTS.venus.get(user.venus_sign or "")
        sign = f"{sun.name}, Венера {venus.prep}" if venus is not None else sun.name
    saved = await session.scalar(
        select(func.count())
        .select_from(ShopFavorite)
        .where(ShopFavorite.user_id == user.id, ShopFavorite.by_system.is_(False))  # m21
    )
    hidden = await session.scalar(
        select(func.count())
        .select_from(ShopSwipeLeft)
        .where(ShopSwipeLeft.user_id == user.id, ShopSwipeLeft.until > func.now())
    )
    own = await session.scalar(
        select(func.count())
        .select_from(WardrobeItem)
        .where(
            WardrobeItem.user_id == user.id,
            WardrobeItem.source_type == WardrobeSourceType.OWN,
        )
    )
    return StyleExplainRead(
        palette=(
            [StylePaletteRead(hex=c["hex"], name=c["name"]) for c in row.palette or []]
            if built and row is not None
            else []
        ),
        words=list(row.words or []) if built and row is not None else [],
        sign=sign,
        avoid=_chips(avoid),
        saved=int(saved or 0),
        hidden=int(hidden or 0),
        own_items=int(own or 0),
        size=shop_service.SIZE_LABELS.get(user.size_top or ""),
        has_photo=onboarding2_service.has_body_photo(user),
        city=user.city,
        nit=[
            StyleNitPrefRead(
                axis=str(p["axis"]),
                value=str(p["value"]),
                polarity="dislike" if p.get("polarity") == "dislike" else "like",
                label=nit_prefs.label(p),
            )
            for p in reversed(taste.nit)
        ],
        taste=[
            StyleTasteRowRead(key=key, title=title, words=list(getattr(taste, key)))
            for key, title in _TASTE_ROWS
            if getattr(taste, key)
        ],
    )


#: Слоты строки «Вещи в твоём направлении»: по вещи из разных групп, пока не наберётся две.
async def forget(redis: Redis | None, user_id: int) -> None:
    """Сброс мудборда и удаление аккаунта: лупа и кэш карты знака уходят сразу, не по TTL."""
    if redis is None:
        return
    try:
        await redis.delete(lens_key(user_id), f"stars_card:{user_id}")
    except Exception:  # noqa: BLE001
        _log.warning("style forget failed", exc_info=True)
