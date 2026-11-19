"""Вкладка «Стиль»: ответы анкеты, профиль, лупа для подбора (SWAP 2.0, волна 3, `14-wave3-spec.md`
шаги 2–3). Расчёт — `style_profile` (чистая функция), словари — `style_dicts`.

Лупа (`style_lens:{uid}` в Valkey) — сжатый профиль для подбора образов и ленты. До «Собрать»
в ней только её прямое слово: «не хочу» и явные цвета; остальное — после `completed_at`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.enums import LookSlot, WardrobeSourceType
from app.models.new_accent import StyleProfile
from app.models.shop import ShopFavorite, ShopSwipeLeft
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.schemas.style import (
    StyleAnswersIn,
    StyleBoardRead,
    StyleChipRead,
    StyleExplainRead,
    StyleNitPrefRead,
    StyleOptionRead,
    StylePaletteRead,
    StyleProfileRead,
    StyleRead,
    StyleShopRead,
    StyleTasteRowRead,
    StyleV4AnswersIn,
    StyleV4CatalogRead,
    StyleV4ColorRead,
    StyleV4QuestionRead,
    StyleV4Read,
    StyleV4StyleRead,
)
from app.services import (
    catalog_fill,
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

IMG_DIR: Final = Path(__file__).resolve().parents[2] / "assets" / "style" / "img"
_EXTRAS: Final = json.loads((IMG_DIR.parent / "extras.json").read_text(encoding="utf-8"))
_KEYS: Final[dict[str, frozenset[str]]] = {
    section: frozenset(x["key"] for x in _EXTRAS[section])
    for section in ("animals", "plants", "places")
}
LENS_TTL_SEC: Final = 7 * 86_400
LENS_FILL_TTL_SEC: Final = 3600
#: Своё слово на результате: без контактов и ссылок (как фраза в волне 5).
_STOP: Final = re.compile(r"\d{5,}|@|https?:|www\.|\.ru\b|\.com\b", re.IGNORECASE)


def _img_version(name: str) -> str:
    return hashlib.sha256((IMG_DIR / name).read_bytes()).hexdigest()[:10]


#: Имя файла → версия по содержимому: картинка кэшируется навсегда, новая — новым адресом.
IMAGES: Final[dict[str, str]] = {
    p.name: _img_version(p.name) for p in IMG_DIR.iterdir() if p.is_file()
}


def img_url(name: str) -> str:
    return f"/style/img/{name}?v={IMAGES[name]}"


def lens_key(user_id: int) -> str:
    return f"style_lens:{user_id}"


def _board(n: int) -> StyleBoardRead:
    b = DICTS.boards[n]
    return StyleBoardRead(
        n=n,
        title=b.title,
        img=img_url(b.img),
        palette=[StylePaletteRead(hex=c.hex, name=c.name) for c in b.palette[:3]],
    )


def _option_list(section: str) -> list[StyleOptionRead]:
    return [
        StyleOptionRead(key=x["key"], label=x["label"], img=img_url(x["img"]))
        for x in _EXTRAS[section]
    ]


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


async def _prefill_colors(session: AsyncSession, user_id: int) -> list[str]:
    """Две самые частые семьи цвета среди её своих вещей и сердечек Shop → ключи веера."""
    counts: dict[str, int] = {}
    own = await session.scalars(
        select(WardrobeItem.visual_attrs).where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.source_type == WardrobeSourceType.OWN,
            WardrobeItem.visual_attrs.is_not(None),
        )
    )
    for attrs in own:
        fam = (attrs or {}).get("color_primary")
        if isinstance(fam, str):
            counts[fam] = counts.get(fam, 0) + 1
    hearts = await session.execute(
        select(ShopProductFeatures.color_primary, func.count())
        .join(ShopFavorite, ShopFavorite.product_id == ShopProductFeatures.product_id)
        .where(
            ShopFavorite.user_id == user_id,
            ShopFavorite.by_system.is_(False),  # палитра — из её сердец, не роста Шкафа (m21)
            ShopProductFeatures.color_primary.is_not(None),
        )
        .group_by(ShopProductFeatures.color_primary)
    )
    for fam, n in hearts:
        counts[str(fam)] = counts.get(str(fam), 0) + int(n)
    out: list[str] = []
    for fam in sorted(counts, key=lambda f: (-counts[f], f)):
        swatch = next((s.key for s in DICTS.colors.values() if s.family == fam), None)
        if swatch and swatch not in out:
            out.append(swatch)
        if len(out) == 2:
            break
    return out


def _stage(row: StyleProfile | None) -> str:
    if row is None or not (row.answers or {}).get("boards"):
        return "empty"
    return "built" if row.completed_at is not None else "partial"


_STATUS_RANK: Final = {"me": 0, "want": 1, "pretty": 2}
#: Поля ответов, которые коллаж не перерисовывают: ревизия на них не растёт (6.3).
_NOT_COLLAGE_INPUT: Final = frozenset({"reaction", "meh", "words_override"})
_ALT_MAX: Final = 5


def _alternatives(row: StyleProfile, liked: list[int]) -> dict[str, list[str]]:
    """Варианты на замену каждому из трёх слов (M11б): слова её досок, настроения её главного
    стиля, имена её палитры. Текущее слово в варианты не входит."""
    answers = row.answers or {}
    status = answers.get("status") or {}
    ranked = sorted(liked, key=lambda n: (_STATUS_RANK.get(status.get(str(n), "pretty"), 2), n))
    words = list(row.words or [])

    def pick(pool: list[str], slot: int) -> list[str]:
        current = words[slot] if slot < len(words) else None
        out: list[str] = []
        for w in pool:
            if w and w != current and w not in out:
                out.append(w)
        return out[:_ALT_MAX]

    names = [name for n in ranked for name in DICTS.boards[n].names]
    tag = (row.moods or [{}])[0].get("tag") if row.moods else None
    moods = [DICTS.words[k].word for k in answers.get("words") or () if k in DICTS.words]
    if tag:
        moods += [
            w.word
            for w in sorted(DICTS.words.values(), key=lambda w: (-w.styles.get(tag, 0.0), w.key))
            if tag in w.styles
        ]
    families = [c.get("family") for c in row.palette or []]
    palette = [s.palette_name for fam in families for s in DICTS.colors.values() if s.family == fam]
    return {"1": pick(names, 0), "2": pick(moods, 1), "3": pick(palette, 2)}


def _profile_read(row: StyleProfile) -> StyleProfileRead:
    answers = row.answers or {}
    liked = [
        int(n)
        for n, v in (answers.get("boards") or {}).items()
        if v == "like" and int(n) in DICTS.boards
    ]
    return StyleProfileRead(
        words=list(row.words or []),
        palette=[StylePaletteRead(hex=c["hex"], name=c["name"]) for c in row.palette or []],
        avoid=_chips(list(row.avoid or [])),
        reaction=answers.get("reaction"),
        boards=[_board(n) for n in liked[:3]],
        alternatives=_alternatives(row, liked),
    )


async def state(session: AsyncSession, user_id: int) -> StyleRead:
    row = await _row(session, user_id)
    answers = dict(row.answers) if row is not None else {}
    stage = _stage(row)
    decided = {int(n) for n in (answers.get("boards") or {}) if int(n) in DICTS.first}
    return StyleRead(
        stage="empty" if stage == "empty" else ("built" if stage == "built" else "partial"),
        seen=len(decided),
        total=len(DICTS.first),
        deck=[_board(n) for n in DICTS.first],
        refine_deck=[_board(n) for n in DICTS.refine],
        words=[StyleOptionRead(key=w.key, label=w.word) for w in DICTS.words.values()],
        avoid=_chips(),
        colors=[StyleOptionRead(key=c.key, label=c.name, hex=c.hex) for c in DICTS.colors.values()],
        prefill_colors=await _prefill_colors(session, user_id),
        animals=_option_list("animals"),
        plants=_option_list("plants"),
        places=_option_list("places"),
        answers=answers,
        rev=row.answers_rev if row is not None else 0,
        profile=_profile_read(row) if row is not None and row.completed_at is not None else None,
    )


def _check(body: StyleAnswersIn) -> None:
    """Ключи — только из словарей: ответ анкеты не место для произвольных строк."""
    # Ключи досок и статусов — только номера досок словаря (гейты 21.10: security M-3 — иначе
    # тысячи ключей копились в JSONB; L-1 — `int()` на «²» или 5000 цифрах давал 500).
    board_keys = [*(body.boards or {}), *(body.status or {})]
    bad = (
        any(not (n.isascii() and n.isdigit() and len(n) <= 3) for n in board_keys)
        or any(int(n) not in DICTS.boards for n in board_keys)
        or any(w not in DICTS.words for w in body.words or ())
        or any(c not in DICTS.colors for c in body.colors or ())
        or any(a not in DICTS.avoid and a != "none" for a in body.avoid or ())
        or (body.animal is not None and body.animal not in _KEYS["animals"])
        or (
            body.refine is not None
            and (
                (body.refine.plant is not None and body.refine.plant not in _KEYS["plants"])
                or any(p not in _KEYS["places"] for p in body.refine.place or ())
            )
        )
    )
    if bad:
        raise AppError("style_bad_answer", "Такого ответа нет.", 422)
    for word in (body.words_override or {}).values():
        if len(word) > 24 or _STOP.search(word):
            raise AppError("style_bad_word", "Только слово про стиль, без контактов и ссылок.", 422)
    # Своя фраза (M9, волна 5): тот же фильтр контактов и ссылок; в генерацию — только образами.
    phrase = body.refine.phrase if body.refine is not None else None
    if phrase is not None and _STOP.search(phrase):
        raise AppError("style_bad_word", "Только про стиль, без контактов и ссылок.", 422)


async def save_answers(
    session: AsyncSession, redis: Redis | None, user_id: int, body: StyleAnswersIn
) -> StyleRead:
    _check(body)
    row = await _row(session, user_id, lock=True)
    if row is None:
        # Первые два ответа приходят разом (у очереди повторов разные ключи разделов): строка —
        # через ON CONFLICT DO NOTHING и затем под локом, а не `add` (гейт tester 21.10, L-1:
        # второй падал на первичном ключе с 500).
        await session.execute(
            pg_insert(StyleProfile).values(user_id=user_id).on_conflict_do_nothing()
        )
        row = await _row(session, user_id, lock=True)
        assert row is not None  # noqa: S101 — строка только что вставлена или уже была
    answers: dict[str, Any] = dict(row.answers or {})
    before = dict(answers)
    sent = body.model_dump(exclude_unset=True)
    # Растение и место приходят отдельными запросами — сливаются по ключу, как доски
    # (гейт tester 21.10, M-5: раньше «Место» стирало «Растение»).
    for key in ("boards", "status", "refine"):
        if key in sent:
            answers[key] = {**(answers.get(key) or {}), **(sent.pop(key) or {})}
    if "avoid" in sent and "none" in (sent["avoid"] or []):
        sent["avoid"] = ["none"]  # «Ничего из этого» снимает остальные
    answers.update(sent)
    row.answers = answers
    # Ревизия — «вход коллажа поменялся» (`stale` на M11). Реакция, «Не очень» и смена слова
    # коллаж не перерисовывают (6.3), иначе ♥ вешала «Ответы поменялись» и звала тратить сборку
    # (tester 22.10, M-1).
    # Повтор того же ответа («изменить → Готово» без правок) ревизию не трогает (сверка 25.10):
    # иначе ложное «Ответы поменялись» звало тратить пересборку, а у Basic она одна в неделю.
    changed = {k for k in answers if answers.get(k) != before.get(k)}
    if changed - _NOT_COLLAGE_INPUT:
        row.answers_rev = (row.answers_rev or 0) + 1
    if row.completed_at is not None:
        _store(row, _compute(answers))
    await session.flush()
    await _cache_lens(session, redis, row)
    return await state(session, user_id)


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
    )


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


async def complete(session: AsyncSession, redis: Redis | None, user_id: int) -> StyleRead:
    row = await _row(session, user_id, lock=True)
    if row is None or not (row.answers or {}).get("boards"):
        # Вход 3 (SPEC-3, шаг 13; гейт пути 17.11): «Пропустить» на всех вопросах — коллаж по
        # умолчанию, а не тупик. Вне входа доски по-прежнему нужны.
        user = await session.get(User, user_id)
        st = (user.onboarding_state or {}) if user is not None else {}
        entry = st.get("flow") == 3 and st.get("step") != "done"  # только пока идёт вход (L-7)
        if not entry:
            raise AppError("style_nothing_to_build", "Сначала посмотри доски.", 409)
        if row is None:
            row = StyleProfile(user_id=user_id, answers={})
            session.add(row)
    now = datetime.now(UTC)
    if row.completed_at is None:
        row.completed_at = now
    else:
        row.rebuilt_count = (row.rebuilt_count or 0) + 1
    row.built_at = now
    _store(row, _compute(row.answers or {}))
    await session.flush()
    await _cache_lens(session, redis, row)
    return await state(session, user_id)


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
_SHOP_SLOTS: Final = (
    LookSlot.DRESS,
    LookSlot.TOP,
    LookSlot.BOTTOM,
    LookSlot.OUTERWEAR,
    LookSlot.FOOTWEAR,
    LookSlot.BAG,
)
SHOP_TILES: Final = 2


async def shop_row(
    session: AsyncSession, redis: Redis | None, storage: StorageProvider, user: User
) -> StyleShopRead:
    """Строка магазина на результате (3.3): добор каталога по профилю — её «не хочу» фильтром,
    совпадение с профилем первым, её размер, в наличии, без скрытого; по одной вещи из группы.
    «Не очень → вещи» (`answers.meh`) — следующие по порядку, первые две пропускаются."""
    lens = await lens_for(session, redis, user.id)
    row = await _row(session, user.id)
    meh = set(((row.answers or {}) if row is not None else {}).get("meh") or ())
    skip: list[int] = []

    async def pick(exclude: list[int]) -> list[int]:
        got: list[int] = []
        for slot in _SHOP_SLOTS:
            res = await catalog_fill.fill(
                session,
                user,
                (),
                missing_slot=slot,
                limit=1,
                exclude_ids=[*exclude, *got],
                style=lens,
            )
            got.extend(p.id for p in res.products)
            if len(got) >= SHOP_TILES:
                break
        return got

    ids = await pick(skip)
    if "items" in meh and ids:
        ids = await pick(ids) or ids
    cards = shop_service.cards_for(storage, await shop_service._hydrate(session, ids), ids)
    return StyleShopRead(items=cards)


async def forget(redis: Redis | None, user_id: int) -> None:
    """Сброс мудборда и удаление аккаунта: лупа и кэш карты знака уходят сразу, не по TTL."""
    if redis is None:
        return
    try:
        await redis.delete(lens_key(user_id), f"stars_card:{user_id}")
    except Exception:  # noqa: BLE001
        _log.warning("style forget failed", exc_info=True)
