"""Карта знака (SWAP 2.0, волна 3, `14-wave3-spec.md` 1.6): Z2, Z2а (вещей нет), Z2б (вещи
есть, под знак ничего).

- Верх — знак, его даты, Венера, архетип, палитра (профиль знака `autopost.zodiac`, строки Венеры
  `assets/style/venus.json`).
- «Из твоего, как любит Скорпион» — до четырёх её вещей Шкафа со счётом под знак не ниже
  `THRESHOLDS.strong`. Счёт — тот же `zodiac.score`, что у рубрики канала: признаки её вещи
  (`visual_attrs`, словарь детектора) кладутся в транзиентную строку признаков товара.
- Z2б (волна 4, шаг 8): «Покажу, что в твоих вещах ближе всего» — её своя вещь с лучшим счётом,
  если он не ниже `THRESHOLDS.near`.
- «Не хватает кожаной юбки» — герой из каталога через `catalog_fill`: её размер, пэкшот, в
  наличии, не скрыт, мимо её «не хочу», в фирменном цвете знака и мимо «избегать» знака.

Кэш `stars_card:{uid}` на сутки — с отпечатком всего, от чего карта зависит (знаки, Шкаф, «не
хочу»): смена любого из них даёт новый отпечаток, и хуков в каждой записи Шкафа не нужно.
Удаление аккаунта и сброс мудборда стирают ключ (`style_service.forget`). Даты в карте нет.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.enums import WardrobeSourceType
from app.models.shop import ShopProduct
from app.models.shop_product_features import SOURCE_SONNET, ShopProductFeatures
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.schemas.style import StarsCardRead, StarsItemRead, StarsMissingRead
from app.services import (
    catalog_fill,
    onboarding2_service,
    shop_service,
    style_service,
    wardrobe_home,
    wardrobe_service,
)
from app.services.autopost import wording, zodiac
from app.services.storage import StorageProvider
from app.services.style_dicts import DICTS

_log = logging.getLogger(__name__)

CARD_TTL_SEC: Final = 86_400
ITEMS_MAX: Final = 4
#: Сколько товаров спрашиваем у добора: часть отсеют цвет знака и его «избегать».
_FILL_LIMIT: Final = 12

#: Родительный падеж вещи для «Не хватает …» (только взрослые атомики: карта — про неё).
GENITIVE: Final[dict[str, str]] = {
    "футболка": "футболки",
    "рубашка": "рубашки",
    "свитер": "свитера",
    "худи": "худи",
    "топ": "топа",
    "джинсы": "джинсов",
    "брюки": "брюк",
    "юбка": "юбки",
    "шорты": "шорт",
    "легинсы": "легинсов",
    "платье": "платья",
    "комбинезон": "комбинезона",
    "сарафан": "сарафана",
    "куртка": "куртки",
    "пальто": "пальто",
    "пуховик": "пуховика",
    "плащ": "плаща",
    "жакет": "жакета",
    "жилет": "жилета",
    "кроссовки": "кроссовок",
    "ботинки": "ботинок",
    "туфли": "туфель",
    "босоножки": "босоножек",
    "сумка": "сумки",
    "рюкзак": "рюкзака",
    "клатч": "клатча",
    "шапка": "шапки",
    "шарф": "шарфа",
    "перчатки": "перчаток",
    "ремень": "ремня",
    "очки": "очков",
    "украшение": "украшения",
}
#: Вид материала → прилагательное в родительном: мужской и средний, женский, множественное.
_MATERIAL_GEN: Final[dict[str, tuple[str, str, str]]] = {
    "DENIM": ("джинсового", "джинсовой", "джинсовых"),
    "KNIT": ("вязаного", "вязаной", "вязаных"),
    "LEATHER": ("кожаного", "кожаной", "кожаных"),
    "SUEDE": ("замшевого", "замшевой", "замшевых"),
    "FUR": ("мехового", "меховой", "меховых"),
    "LACE": ("кружевного", "кружевной", "кружевных"),
    "SATIN": ("атласного", "атласной", "атласных"),
    "QUILTED": ("стёганого", "стёганой", "стёганых"),
}


def card_key(user_id: int) -> str:
    return f"stars_card:{user_id}"


def missing_caption(category_key: str | None, material: str | None) -> str | None:
    """«Не хватает кожаной юбки»: вещь в родительном и материал, если он известен. Без слова для
    атомика — `None` (строка не показывается)."""
    word = wording.category_singular(category_key)
    gen = GENITIVE.get(word or "")
    if word is None or gen is None:
        return None
    forms = _MATERIAL_GEN.get((material or "").upper())
    if forms is None:
        return f"Не хватает {gen}"
    gender = wardrobe_home._gender(word)
    adj = forms[2] if gender == "pl" else forms[1] if gender == "f" else forms[0]
    return f"Не хватает {adj} {gen}"


def attrs_features(attrs: Mapping[str, Any] | None) -> ShopProductFeatures | None:
    """Признаки её вещи (`visual_attrs`) как транзиентная строка признаков товара — чтобы вещь
    Шкафа считалась под знак тем же `zodiac.score`, что товар. В базу не пишется. Детектор Шкафа
    уже отсеял неуверенное, поэтому уверенность — полная."""
    if not attrs:
        return None
    tags = attrs.get("style_tags")
    return ShopProductFeatures(
        source=SOURCE_SONNET,
        attrs_confidence=1.0,
        color_primary=attrs.get("color_primary"),
        color_secondary=attrs.get("color_secondary"),
        material_look=attrs.get("material_look"),
        print=attrs.get("print"),
        fit=attrs.get("fit"),
        silhouette=attrs.get("silhouette"),
        length=attrs.get("length"),
        style_tags=list(tags) if isinstance(tags, list) else None,
    )


def item_score(wi: WardrobeItem, p: zodiac.Profile) -> float:
    return zodiac.score(attrs_features(wi.visual_attrs), p)


def _venus(user: User) -> tuple[str | None, str | None]:
    line = DICTS.venus.get(user.venus_sign or "")
    if line is None:
        return None, None
    return f"Венера {line.prep}", line.text


async def _fingerprint(session: AsyncSession, user: User, lens: Mapping[str, Any] | None) -> str:
    """Всё, от чего зависит карта: знаки, её Шкаф (число, последняя правка), её «не хочу» и
    размеры. Один агрегат — дешевле самой карты в десятки раз."""
    n, last, top = (
        await session.execute(
            select(
                func.count(WardrobeItem.id),
                func.max(WardrobeItem.updated_at),
                func.max(WardrobeItem.id),
            ).where(WardrobeItem.user_id == user.id)
        )
    ).one()
    raw = json.dumps(
        [
            user.sun_sign,
            user.venus_sign,
            int(n or 0),
            last.isoformat() if last else None,
            int(top or 0),
            sorted((lens or {}).get("avoid") or ()),
            # Герой — в её размере.
            [user.size_top, user.size_bottom, user.size_shoe],
        ]
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


async def _hero(
    session: AsyncSession,
    storage: StorageProvider,
    user: User,
    p: zodiac.Profile,
    own_groups: set[str],
    lens: Mapping[str, Any] | None,
) -> StarsMissingRead | None:
    """Герой «Не хватает …»: сначала из групп, которых в её Шкафу нет; нет таких — из любых."""
    for groups in (own_groups, set()):
        res = await catalog_fill.fill(
            session,
            user,
            groups,
            limit=_FILL_LIMIT,
            packshot_only=True,
            style=lens,
            sign=p,
            sign_first=True,
            # «Не хватает …» — из каталога по знаку: её сохранённое шло бы первой ступенью без
            # порядка по знаку и отсеивалось палитрой целиком (гейт tester 21.10, M-3).
            levels=("taste", "fresh"),
        )
        if not res.products:
            continue
        ids = [prod.id for prod in res.products]
        feats = {
            f.product_id: f
            for f in (
                await session.scalars(
                    select(ShopProductFeatures).where(ShopProductFeatures.product_id.in_(ids))
                )
            ).all()
        }
        best: tuple[float, ShopProduct, ShopProductFeatures] | None = None
        for prod in res.products:
            feat = feats.get(prod.id)
            if feat is None or not zodiac.in_palette(feat, p) or zodiac.excluded(feat, p):
                continue
            caption = missing_caption(prod.category_key, feat.material_look)
            if caption is None:
                continue
            score = zodiac.score(feat, p)
            if best is None or score > best[0]:
                best = (score, prod, feat)
        if best is None:
            continue
        _score, prod, feat = best
        caption = missing_caption(prod.category_key, feat.material_look)
        cards = shop_service.cards_for(
            storage, await shop_service._hydrate(session, [prod.id]), [prod.id]
        )
        if caption and cards:
            return StarsMissingRead(caption=caption, product=cards[0])
    return None


async def build(
    session: AsyncSession, storage: StorageProvider, user: User, lens: Mapping[str, Any] | None
) -> StarsCardRead:
    p = zodiac.require(user.sun_sign)
    rows = await wardrobe_service.list_items(session, user_id=user.id)
    mine = [
        r
        for r in rows
        if r.source_type in (WardrobeSourceType.OWN, WardrobeSourceType.SHOP_PRODUCT)
    ]
    scored = sorted(
        ((item_score(wi, p), wi) for wi in mine),
        key=lambda x: (-x[0], wi_order(x[1])),
    )
    items = [
        StarsItemRead(
            id=wi.id,
            image=storage.url(wardrobe_service.display_key(wi)),
            own=wi.source_type == WardrobeSourceType.OWN,
        )
        for score, wi in scored
        if zodiac.is_strong(score)
    ][:ITEMS_MAX]
    empty = not any(wi.source_type == WardrobeSourceType.OWN for wi in mine)
    missing = None
    closest: StarsItemRead | None = None
    if not empty:
        own_groups = {wi.group_key for wi in mine if wi.group_key}
        missing = await _hero(session, storage, user, p, own_groups, lens)
        if not items:
            # Z2б (волна 4, шаг 8): «Покажу, что в твоих вещах ближе всего» — её своя вещь с
            # лучшим счётом, только если он не ниже `near`.
            best = next(
                ((sc, wi) for sc, wi in scored if wi.source_type == WardrobeSourceType.OWN), None
            )
            if best is not None and zodiac.is_near(best[0]):
                closest = StarsItemRead(
                    id=best[1].id,
                    image=storage.url(wardrobe_service.display_key(best[1])),
                    own=True,
                )
    venus, venus_line = _venus(user)
    dates = zodiac.dates_text(p)
    return StarsCardRead(
        sign=p.key,
        glyph=p.glyph,
        name=p.name,
        name_gen=p.name_gen,
        dates=dates[:1].upper() + dates[1:],
        venus=venus,
        archetype=p.archetype,
        venus_line=venus_line,
        palette=list(p.palette),
        palette_words=", ".join(w.strip() for w in p.words.colors.split(",")[:3]),
        items=items,
        wardrobe_empty=empty,
        missing=missing,
        can_tryon=bool(
            missing is not None
            and missing.product.tryon_available
            and onboarding2_service.has_body_photo(user)
        ),
        closest=closest,
    )


def wi_order(wi: WardrobeItem) -> int:
    """Новые вещи первыми при равном счёте."""
    return -int(wi.id)


async def card(
    session: AsyncSession, redis: Redis | None, storage: StorageProvider, user: User
) -> StarsCardRead:
    """Карта из кэша, если отпечаток тот же; иначе собрать и положить на сутки."""
    lens = await style_service.lens_for(session, redis, user.id)
    fp = await _fingerprint(session, user, lens)
    if redis is not None:
        try:
            raw = await redis.get(card_key(user.id))
            if raw:
                cached = json.loads(raw)
                if cached.get("fp") == fp:
                    return StarsCardRead.model_validate(cached["card"])
        except Exception:  # noqa: BLE001 — кэш, не правда
            _log.warning("stars card cache read failed", exc_info=True)
    out = await build(session, storage, user, lens)
    if redis is not None:
        try:
            await redis.set(
                card_key(user.id),
                json.dumps({"fp": fp, "card": out.model_dump(mode="json")}),
                # В карте — подписанные ссылки на вещи Шкафа (живут `presigned_url_ttl_sec`):
                # кэш не переживает их (гейты 21.10, P-1 / M-4), иначе плитки — 403 до суток.
                ex=min(CARD_TTL_SEC, max(60, get_settings().presigned_url_ttl_sec - 300)),
            )
        except Exception:  # noqa: BLE001
            _log.warning("stars card cache write failed", exc_info=True)
    return out


async def forget(redis: Redis | None, user_id: int) -> None:
    """Смена даты или знака, удаление: карта уходит сразу (отпечаток поймал бы и так — это
    чтобы кэш не пережил знак ни на минуту)."""
    if redis is None:
        return
    try:
        await redis.delete(card_key(user_id))
    except Exception:  # noqa: BLE001
        _log.warning("stars card forget failed", exc_info=True)
