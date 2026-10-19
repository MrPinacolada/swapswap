"""Автопостинг в Telegram-канал: шаблоны, посты, генерация, отправка (D-175, D-176).

Спека — `docs/research/tg-autopost-2026-10-07/README.md` (§1–§5, контракт §11). Роутеры
(`api/admin_autopost.py`, `api/post_looks.py`) и крон (`workers/autopost.py`) тонкие — вся
логика здесь.

Инварианты:
- данные поста о сделке — только белый список `placeholders.REGISTRY[DEAL_DONE]`: город из
  списка 31, атомик, дни. Ни имени, ни названия вещи, ни района (тест);
- переходы статусов — только под `SELECT … FOR UPDATE` и с оптимистичной версией из CRM;
- в Telegram не ходим внутри транзакции: статус `publishing` коммитится ДО вызова;
- потерянный ответ Telegram → `failed` без автоповтора (дубль в канале хуже пропуска);
- пост о сделке удалённой или забаненной отдающей не уходит в канал ни одним путём: одобрение,
  повтор и отправка перепроверяют её, генератор — в той же транзакции, что пишет черновик;
- отправки сериализованы advisory-локом (`SEND_LOCK_KEY`): проверка интервала и переход в
  `publishing` у двух задач не пересекаются.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import random
import re
import secrets
import string
import zipfile
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import uuid4

from pydantic import ValidationError
from redis.asyncio import Redis
from sqlalchemy import and_, case, func, literal, or_, select, update
from sqlalchemy import false as sa_false
from sqlalchemy import true as sa_true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql import ColumnElement

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.models.autopost import (
    AutopostCreativeTemplate,
    AutopostPost,
    AutopostTextTemplate,
    PostLook,
)
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    LOOK_KINDS,
    AdminAuditAction,
    AutopostKind,
    AutopostStatus,
    DealSettledBy,
    DealStatus,
    LookSlot,
    ShopProductStatus,
    WardrobeSourceType,
    is_look_kind,
)
from app.models.feature_usage import FeatureUsage
from app.models.item import Item
from app.models.shop import ShopFavorite, ShopProduct, ShopStore
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.schemas import autopost as schemas
from app.services import audit_service, ops_notify, outfit_service, shop_media, shop_service
from app.services import weather as weather_mod
from app.services.autopost import (
    geometry,
    gpt_image_state,
    links,
    packshot_state,
    placeholders,
    render,
    scene,
    scheduling,
    stylist,
    telegram,
    wording,
    zodiac,
)
from app.services.fashion import service as fashion
from app.services.fashion import vocab as fashion_vocab
from app.services.shop_frames import ordered_pictures, wardrobe_frame
from app.services.storage import StorageProvider
from app.services.weather import WeatherProvider, WeatherSnapshot
from app.services.weather_score import Conditions, conditions_from, default_warmth, season_ok
from app.shop.registry import parse_disabled

_log = logging.getLogger("swap.autopost")

#: Группы, из которых собирается образ дня (спека §4.1): без аксессуаров и сумок.
LOOK_GROUPS = ("TOPS", "BOTTOMS", "DRESSES", "OUTERWEAR", "FOOTWEAR")
#: §14.2: у шаблона с холстом число вещей к шаблону не привязано — пробуем 4 → 3 → 2, как
#: раньше перебирали раскладки `look-4/3/2`.
SCENE_COUNTS = (4, 3, 2)
#: Сколько популярных товаров на группу даём подборщику.
POOL_PER_GROUP = 12
#: §17.5: сколько трендовых товаров добирать в группу сверх популярных.
TREND_PER_GROUP = 4
#: Окно популярности (сохранения за 30 дней) и карантин товара после поста.
POPULARITY_DAYS = 30
REPEAT_QUARANTINE_DAYS = 14
#: Вещь Даром: пост не позже 6 дней после передачи (на 7-й ретеншн удаляет фото).
DEAL_MAX_AGE_DAYS = 6
#: У отдающей не больше одного поста о сделке за 7 дней.
GIVER_COOLDOWN_DAYS = 7
#: «Последний опубликованный» образ для запасного показа в приложении (§6.2 п.4).
LATEST_LOOK_DAYS = 3
#: Пост о сделке, не ушедший за 7 дней с создания (черновик, одобрен, не отправился), сгорает
#: вместе с файлами: копия чужого фото не живёт дольше оригинала (security M-2).
DEAL_POST_TTL = timedelta(days=7)
#: Ключ глобального advisory-лока отправки (`pg_advisory_xact_lock`). Число произвольное, но
#: постоянное и ни с чем не совпадающее: остальные advisory-локи проекта берут id пользователя.
SEND_LOCK_KEY = 0x5A9_7057
#: Приватный префикс копии фото вещи Даром (не в `storage._PUBLIC_PREFIXES`, security L-1).
DEAL_SRC_PREFIX = "autopost-src/deals/"
#: Пост в `publishing` дольше этого — воркер прервался посреди отправки.
STALE_PUBLISHING = timedelta(minutes=15)
#: Повторы отправки (§5): 5xx и обрыв до отправки — до 3 повторов с паузой.
SEND_RETRIES = 3
RETRY_PAUSE_SEC = 3.0
MAX_RETRY_AFTER_SEC = 60

_PUBLIC_ID_ALPHABET = string.ascii_letters + string.digits
_LIVE_DAY_EXCLUDED = (AutopostStatus.REJECTED.value, AutopostStatus.EXPIRED.value)
_EDITABLE = (AutopostStatus.DRAFT.value, AutopostStatus.APPROVED.value)
#: D-184: «живой» пост рубрики знака (индекс `uq_autopost_posts_zodiac_live_sign`): `failed` не
#: живой, знак можно собрать заново.
_ZODIAC_LIVE = (
    AutopostStatus.DRAFT.value,
    AutopostStatus.APPROVED.value,
    AutopostStatus.PUBLISHING.value,
)
#: D-184: сколько вещей с лучшим скором под знак добирать в группу сверх популярных (§18.4).
ZODIAC_PER_GROUP = 8
#: D-184: «знак дня» и ручной пост рубрики живут два дня после `for_date` (PM 20: погода
#: устаревает); сезонный сгорает в конце своего дня, как образ дня.
ZODIAC_POST_DAYS = 2
OCCASION_SEASON, OCCASION_WEEKLY, OCCASION_MANUAL = "season", "weekly", "manual"


def _zodiac_manual(p: AutopostPost) -> bool:
    """Пост рубрики, собранный кнопкой в CRM (владелец 16.10): уходит сразу после одобрения, как
    внеочередной образ, и расписание остальных не двигает. Посты крона (сезон, знак дня) идут
    общей очередью."""
    return p.kind == AutopostKind.ZODIAC_LOOK.value and p.occasion == OCCASION_MANUAL


def _moves_others() -> list[ColumnElement[bool]]:
    """SQL-условие «пост двигает расписание остальных»: не внеочередной образ (§12.2) и не ручной
    пост рубрики (`_zodiac_manual`). Одно место для `_busy_times` и проверок в `send_post`
    (tester 16.10 H-1: расхождение этих двух мест давало петлю `rescheduled`)."""
    return [
        AutopostPost.out_of_turn.is_(False),
        or_(
            AutopostPost.kind != AutopostKind.ZODIAC_LOOK.value,
            AutopostPost.occasion.is_distinct_from(OCCASION_MANUAL),
        ),
    ]


#: Ключ кэша покрытия знаков в Valkey (§18.8) и его срок.
ZODIAC_COVERAGE_KEY = "autopost:zodiac:coverage"
ZODIAC_COVERAGE_TTL_SEC = 300
#: Порог «холодно» для требования верхней одежды в покрытии (§18.8): «ощущается как» ≤ 12°.
ZODIAC_COLD_FEELS_C = 12

#: Пауза между повторами — подменяется в тестах.
sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

SendEnqueuer = Callable[[int, int, datetime], Awaitable[None]]


def _now() -> datetime:
    return datetime.now(UTC)


def new_public_id() -> str:
    return "".join(secrets.choice(_PUBLIC_ID_ALPHABET) for _ in range(10))


def _window(s: Settings) -> scheduling.Window:
    return scheduling.Window(
        start_hour=s.autopost_window_start_hour_msk,
        end_hour=s.autopost_window_end_hour_msk,
        gap=timedelta(minutes=s.autopost_min_gap_minutes),
    )


# ── ошибки ─────────────────────────────────────────────────────────────────────────────────────


def _not_found() -> AppError:
    return AppError("autopost_post_not_found", "Пост не найден.", 404)


def _bad_status(status: str, allowed: Sequence[str]) -> AppError:
    return AppError(
        "autopost_bad_status",
        "Это действие недоступно в текущем статусе поста.",
        409,
        {"status": status, "allowed": list(allowed)},
    )


def _version_conflict(current: int) -> AppError:
    return AppError(
        "autopost_version_conflict",
        "Пост уже изменили. Обнови карточку.",
        409,
        {"version": current},
    )


def _account_gone() -> AppError:
    return AppError(
        "autopost_account_deleted",
        "Аккаунт отдающей удалён или заблокирован: этот пост публиковать нельзя.",
        409,
    )


async def _giver_gone(
    session: AsyncSession, deal_id: int | None, now: datetime, *, lock: bool = False
) -> bool:
    """Отдающая сделки удалена или в бане. `lock` — `FOR SHARE` на её строку: удаление аккаунта
    и бан пишут в ту же строку, поэтому до конца нашей транзакции они ждут нас, а мы, если они
    успели раньше, читаем уже их итог (READ COMMITTED перечитывает строку после ожидания)."""
    if deal_id is None:
        return False
    q = select(User.deleted_at, User.banned_until).join(Deal, Deal.giver_id == User.id)
    q = q.where(Deal.id == deal_id)
    if lock:
        q = q.with_for_update(read=True, of=User)
    row = (await session.execute(q)).first()
    if row is None:
        return True
    deleted_at, banned_until = row
    return deleted_at is not None or (banned_until is not None and banned_until > now)


# ── шаблоны текста ─────────────────────────────────────────────────────────────────────────────


async def user_names(session: AsyncSession, ids: set[int | None]) -> dict[int, str]:
    """id модератора → имя для CRM (`updated_by`, `decided_by`)."""
    clean = {i for i in ids if i}
    if not clean:
        return {}
    rows = await session.execute(select(User.id, User.name).where(User.id.in_(clean)))
    return {uid: name for uid, name in rows.all() if name}


def text_template_out(
    t: AutopostTextTemplate, names: dict[int, str] | None = None
) -> schemas.TextTemplateOut:
    return schemas.TextTemplateOut(
        id=t.id,
        kind=t.kind,
        name=t.name,
        body=t.body,
        is_active=t.is_active,
        archived_at=t.archived_at,
        placeholders=placeholders.used(t.body),
        updated_at=t.updated_at,
        updated_by=(names or {}).get(t.updated_by) if t.updated_by else None,
        occasion=t.occasion,
    )


def _check_occasion(kind: str, occasion: str | None) -> None:
    """D-184: повод `season` бывает только у шаблонов рубрики знака."""
    if occasion is not None and kind != AutopostKind.ZODIAC_LOOK.value:
        raise AppError(
            "autopost_occasion_unsupported",
            "Повод «сезон» бывает только у шаблонов рубрики знака.",
            422,
        )


async def list_text_templates(
    session: AsyncSession, *, kind: AutopostKind | None, archived: bool
) -> list[AutopostTextTemplate]:
    q = select(AutopostTextTemplate)
    if kind is not None:
        q = q.where(AutopostTextTemplate.kind == kind.value)
    q = q.where(
        AutopostTextTemplate.archived_at.is_not(None)
        if archived
        else AutopostTextTemplate.archived_at.is_(None)
    )
    return list(await session.scalars(q.order_by(AutopostTextTemplate.id)))


async def create_text_template(
    session: AsyncSession,
    *,
    kind: AutopostKind,
    name: str,
    body: str,
    is_active: bool,
    actor_id: int,
    actor_ip: str | None,
    occasion: str | None = None,
) -> AutopostTextTemplate:
    placeholders.raise_first(placeholders.check_template(kind, body))
    _check_occasion(kind.value, occasion)
    t = AutopostTextTemplate(
        kind=kind.value,
        name=name.strip(),
        body=body,
        is_active=is_active,
        created_by=actor_id,
        updated_by=actor_id,
        occasion=occasion,
    )
    session.add(t)
    await session.flush()
    audit_service.record(
        session,
        AdminAuditAction.AUTOPOST_TEMPLATE_CREATE,
        moderator_id=actor_id,
        moderator_ip=actor_ip,
        target_type="autopost_text_template",
        target_id=t.id,
    )
    await session.commit()
    await session.refresh(t)
    return t


async def update_text_template(
    session: AsyncSession,
    *,
    template_id: int,
    name: str | None,
    body: str | None,
    is_active: bool | None,
    archived: bool | None,
    actor_id: int,
    actor_ip: str | None,
    occasion: str | None = None,
    set_occasion: bool = False,
) -> AutopostTextTemplate:
    """`set_occasion` — в запросе было поле `occasion` (D-184): `None` тогда снимает повод, а без
    поля повод не трогается."""
    t = await session.get(AutopostTextTemplate, template_id, with_for_update=True)
    if t is None:
        raise AppError("autopost_template_not_found", "Шаблон не найден.", 404)
    if body is not None:
        placeholders.raise_first(placeholders.check_template(AutopostKind(t.kind), body))
        t.body = body
    if set_occasion:
        _check_occasion(t.kind, occasion)
        t.occasion = occasion
    if name is not None:
        t.name = name.strip()
    if is_active is not None:
        t.is_active = is_active
    action = AdminAuditAction.AUTOPOST_TEMPLATE_UPDATE
    if archived is not None:
        if archived and t.archived_at is None:
            t.archived_at = _now()
            t.is_active = False
            action = AdminAuditAction.AUTOPOST_TEMPLATE_ARCHIVE
        elif not archived:
            t.archived_at = None
    t.updated_by = actor_id
    t.updated_at = _now()
    audit_service.record(
        session,
        action,
        moderator_id=actor_id,
        moderator_ip=actor_ip,
        target_type="autopost_text_template",
        target_id=t.id,
    )
    await session.commit()
    await session.refresh(t)
    return t


def preview(kind: AutopostKind, body: str) -> schemas.TextPreviewOut:
    """Превью на примерах. Ошибки проверки здесь не 422, а `warnings` — форма показывает их
    по мере набора; сохранить такой шаблон всё равно нельзя."""
    problems = placeholders.check_template(kind, body)
    text = placeholders.substitute(body, placeholders.examples(kind))
    return schemas.TextPreviewOut(
        text=text,
        length=placeholders.caption_length(text),
        warnings=[p.message for p in problems],
    )


# ── шаблоны креативов ──────────────────────────────────────────────────────────────────────────


async def list_creative_templates(
    session: AsyncSession, storage: StorageProvider, *, kind: AutopostKind | None
) -> list[schemas.CreativeTemplateOut]:
    q = select(AutopostCreativeTemplate).order_by(AutopostCreativeTemplate.id)
    if kind is not None:
        q = q.where(AutopostCreativeTemplate.kind == kind.value)
    return [
        schemas.CreativeTemplateOut(
            id=c.id,
            kind=c.kind,
            key=c.key,
            png_url=storage.url(c.png_key),
            layouts=list(c.layouts),
            is_active=c.is_active,
        )
        for c in await session.scalars(q)
    ]


# ── сериализация поста ─────────────────────────────────────────────────────────────────────────


async def post_out(
    session: AsyncSession, storage: StorageProvider, s: Settings, p: AutopostPost
) -> schemas.PostOut:
    return (await posts_out(session, storage, s, [p]))[0]


async def posts_out(
    session: AsyncSession, storage: StorageProvider, s: Settings, posts: Sequence[AutopostPost]
) -> list[schemas.PostOut]:
    look_ids = {p.post_look_id for p in posts if p.post_look_id}
    looks: dict[int, PostLook] = {}
    if look_ids:
        looks = {
            pl.id: pl
            for pl in await session.scalars(select(PostLook).where(PostLook.id.in_(look_ids)))
        }
    # §14.5: холст шаблона (размер для редактора) и автораскладка считаются по геометрии креатива.
    creative_ids = {p.creative_template_id for p in posts if p.creative_template_id}
    creatives: dict[int, AutopostCreativeTemplate] = {}
    if creative_ids:
        creatives = {
            c.id: c
            for c in await session.scalars(
                select(AutopostCreativeTemplate).where(
                    AutopostCreativeTemplate.id.in_(creative_ids)
                )
            )
        }
    product_ids = sorted(
        {
            int(m["product_id"])
            for pl in looks.values()
            for m in pl.members
            if m.get("product_id") is not None
        }
    )
    products: dict[int, tuple[ShopProduct, ShopStore]] = {}
    if product_ids:
        rows = await session.execute(
            select(ShopProduct, ShopStore)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(ShopProduct.id.in_(product_ids))
        )
        products = {prod.id: (prod, st) for prod, st in rows.all()}
    deal_ids = {p.deal_id for p in posts if p.deal_id}
    deals: dict[int, tuple[Deal, User | None]] = {}
    if deal_ids:
        rows2 = await session.execute(
            select(Deal, User)
            .outerjoin(User, User.id == Deal.giver_id)
            .where(Deal.id.in_(deal_ids))
        )
        deals = {d.id: (d, u) for d, u in rows2.all()}

    names = await user_names(session, {p.decided_by for p in posts})
    now = _now()
    out: list[schemas.PostOut] = []
    for p in posts:
        look = None
        pl = looks.get(p.post_look_id) if p.post_look_id else None
        creative = creatives.get(p.creative_template_id) if p.creative_template_id else None
        scene_out = _scene_out(creative)
        # D-184: hero-вещь и скоры вещей под знак — из `data.zodiac` поста рубрики.
        zod = zodiac_data(p)
        zod_scores = zod.get("scores") if isinstance(zod.get("scores"), dict) else {}
        if pl is not None:
            states = {
                int(m["product_id"]): packshot_state.member(p.packshots, int(m["product_id"]), now)
                for m in pl.members
            }
            auto = _auto_placements(pl, states, scene_out)
            members = []
            for m in pl.members:
                pid = int(m["product_id"])
                pair = products.get(pid)
                prod, st = pair if pair else (None, None)
                ps = states[pid]
                raw_score = zod_scores.get(str(pid)) if isinstance(zod_scores, dict) else None
                members.append(
                    schemas.PostLookMemberAdmin(
                        product_id=pid,
                        title=prod.title if prod else None,
                        store_name=shop_service.brand_name(st.connector_key, st.name)
                        if st
                        else None,
                        photo_url=_photo_url(storage, prod) if prod else None,
                        admin_url=f"/shop/stores?store={st.id}&product={pid}" if st else None,
                        packshot_status=cast(schemas.PackshotStatusLit, ps.status),
                        packshot_url=packshot_state.url(storage, ps),
                        packshot_error=ps.error,
                        slot=str(m.get("slot") or ""),
                        packshot_w=ps.w,
                        packshot_h=ps.h,
                        auto=auto.get(pid),
                        sign_score=float(raw_score)
                        if isinstance(raw_score, int | float) and not isinstance(raw_score, bool)
                        else None,
                    )
                )
            # §13.8: кто собрал образ — для бейджа «Стилист: Opus / по правилам» и фразы `why`.
            st_raw = (p.data or {}).get("stylist")
            stylist_out = None
            if isinstance(st_raw, dict):
                why = st_raw.get("why")
                stylist_out = schemas.PostLookStylistAdmin(
                    ok=bool(st_raw.get("ok")), why=why if isinstance(why, str) and why else None
                )
            hero_raw = zod.get("hero_id")
            look = schemas.PostLookAdmin(
                members=members,
                stylist=stylist_out,
                hero_product_id=int(hero_raw)
                if isinstance(hero_raw, int) and not isinstance(hero_raw, bool)
                else None,
            )
        deal = None
        flags = schemas.PostFlags()
        if p.deal_id and p.deal_id in deals:
            d, giver = deals[p.deal_id]
            values = (p.data or {}).get("values") or {}
            deal = schemas.PostDealAdmin(
                id=d.id,
                city=values.get("city"),
                category=values.get("category"),
                settled_by=d.settled_by,
                settled_at=d.settled_at,
            )
            flags = schemas.PostFlags(
                account_deleted=bool(giver is not None and giver.deleted_at is not None)
            )
        # §15.1: пока стоит своя картинка, в канал уйдёт она — гейты пэкшотов и раскладки не
        # действуют, CRM видит оба флага как `true`.
        custom = bool(p.custom_image_key)
        key = creative_key(p)
        # §16: состояние картинки GPT (зависший `pending` читается как `failed`) и почему кнопка
        # «Нарисовать GPT» закрыта. У сделки картинки GPT нет: причина — всегда.
        gpt_state = gpt_image_state.read_state(p, now)
        gpt_reason = (
            gpt_image_state.unavailable_reason(s)
            if is_look_kind(p.kind)
            else "Картинка GPT: только у образа дня."
        )
        prof = zodiac.by_key(p.sign) if p.sign else None
        out.append(
            schemas.PostOut(
                id=p.id,
                kind=p.kind,
                status=p.status,
                sign=schemas.PostSignOut(key=prof.key, name=prof.name, glyph=prof.glyph)
                if prof is not None
                else None,
                occasion=p.occasion,
                text=p.text,
                image_url=storage.url(key) if key else None,
                data=gpt_image_state.public_data(p),
                for_date=p.for_date,
                deal_id=p.deal_id,
                post_look_public_id=pl.public_id if pl else None,
                text_template_id=p.text_template_id,
                creative_template_id=p.creative_template_id,
                version=p.version,
                scheduled_for=p.scheduled_for,
                published_at=p.published_at,
                tg_message_url=links.message_url(s, p.tg_chat_id, p.tg_message_id),
                fail_reason=p.fail_reason,
                decided_by=names.get(p.decided_by) if p.decided_by else None,
                decided_at=p.decided_at,
                created_at=p.created_at,
                look=look,
                deal=deal,
                flags=flags,
                out_of_turn=p.out_of_turn,
                packshot_ready=custom or _packshot_ready(p, pl, now),
                layout=_layout_out(p),
                scene=scene_out,
                layout_ready=custom or _layout_ready(p, pl, now),
                image_custom=custom,
                gpt_image=schemas.PostGptImage(
                    status=cast(schemas.GptImageStatusLit, gpt_state.status),
                    error=gpt_state.error,
                    started_at=gpt_state.started_at,
                    applied=gpt_state.applied,
                )
                if gpt_state is not None
                else None,
                gpt_image_reason=gpt_reason,
                image_subtitle=gpt_image_state.image_subtitle(p) if is_look_kind(p.kind) else None,
                image_subtitle_edited=is_look_kind(p.kind) and gpt_image_state.subtitle_edited(p),
            )
        )
    return out


def zodiac_data(p: AutopostPost) -> dict[str, Any]:
    """`data.zodiac` поста рубрики (D-184): `{sign, occasion, hero_id, hero_source, scores}`;
    у остальных постов пусто."""
    raw = (p.data or {}).get("zodiac")
    return raw if isinstance(raw, dict) else {}


def _packshot_ready(p: AutopostPost, pl: PostLook | None, now: datetime) -> bool:
    """§12.1: образ дня публикуется только с пэкшотами всех вещей. У сделки пэкшотов нет."""
    if not is_look_kind(p.kind):
        return True
    if pl is None:
        return False
    return packshot_state.ready(
        p.packshots, packshot_state.member_ids(pl.members), now, p.image_key
    )


def _layout_ready(p: AutopostPost, pl: PostLook | None, now: datetime) -> bool:
    """§14.2: креатив нарисован из текущих пэкшотов И текущей раскладки. Включает
    `_packshot_ready`. У шаблона со слотами (нет сцены) раскладки нет — совпадает с ним."""
    if not is_look_kind(p.kind):
        return True
    if not _packshot_ready(p, pl, now):
        return False
    if not p.scene_key:
        return True
    return (p.packshots or {}).get(packshot_state.RENDERED_LAYOUT) == scene.signature(p.layout)


def _scene_out(creative: AutopostCreativeTemplate | None) -> schemas.PostScene | None:
    if creative is None or not geometry.is_scene(creative.geometry):
        return None
    x, y, w, h = geometry.scene_rect(creative.geometry)
    return schemas.PostScene(
        x=x, y=y, w=w, h=h, canvas_w=geometry.CANVAS[0], canvas_h=geometry.CANVAS[1]
    )


def _layout_out(p: AutopostPost) -> schemas.PostLayout | None:
    norm = scene.normalize(p.layout)
    if norm is None:
        return None
    return schemas.PostLayout(
        auto=norm["auto"], items=[schemas.PostLayoutItem(**it) for it in norm["items"]]
    )


def _auto_placements(
    pl: PostLook,
    states: dict[int, packshot_state.MemberState],
    scene_out: schemas.PostScene | None,
) -> dict[int, schemas.PostAutoPlacement]:
    """Автораскладка для редактора — только когда у всех вещей есть пэкшот с размером: до этого
    редактор закрыт, а считать позу по сырым фото нечего."""
    if scene_out is None:
        return {}
    members: list[scene.Member] = []
    for m in pl.members:
        st = states[int(m["product_id"])]
        if st.status != packshot_state.DONE or st.w is None or st.h is None:
            return {}
        members.append((int(m["product_id"]), str(m.get("slot") or ""), st.w, st.h))
    return {
        pl_.product_id: schemas.PostAutoPlacement(**pl_.as_api())
        for pl_ in scene.auto_layout(members, scene_out.w, scene_out.h)
    }


def _preview_entry(prod: ShopProduct) -> dict[str, Any] | None:
    for pic in ordered_pictures(prod):
        if isinstance(pic, dict) and pic.get("preview_key"):
            return pic
    return None


def _photo_url(storage: StorageProvider, prod: ShopProduct) -> str | None:
    entry = _preview_entry(prod)
    if entry is not None:
        return storage.url(str(entry["preview_key"]))
    for pic in prod.pictures or []:
        src = pic.get("src") if isinstance(pic, dict) else pic
        # Только http(s): фильтр на входе фида стоит с 07.10, а строки старше него теперь
        # впервые уходят в CRM кликабельной ссылкой (security §15 L-2).
        if src and str(src).lower().startswith(("http://", "https://")):
            return str(src)
    return None


async def list_posts(
    session: AsyncSession,
    *,
    statuses: Sequence[AutopostStatus] | None,
    kind: AutopostKind | None,
    page: int,
    limit: int,
) -> tuple[list[AutopostPost], int]:
    where: list[ColumnElement[bool]] = []
    if statuses:
        where.append(AutopostPost.status.in_([x.value for x in statuses]))
    if kind is not None:
        where.append(AutopostPost.kind == kind.value)
    total = int(await session.scalar(select(func.count(AutopostPost.id)).where(*where)) or 0)
    rows = await session.scalars(
        select(AutopostPost)
        .where(*where)
        .order_by(
            func.coalesce(AutopostPost.scheduled_for, AutopostPost.created_at).desc(),
            AutopostPost.id.desc(),
        )
        .offset((page - 1) * limit)
        .limit(limit)
    )
    return list(rows), total


async def get_post(session: AsyncSession, post_id: int) -> AutopostPost:
    p = await session.get(AutopostPost, post_id)
    if p is None:
        raise _not_found()
    return p


async def _locked(session: AsyncSession, post_id: int) -> AutopostPost:
    p = await session.scalar(
        select(AutopostPost).where(AutopostPost.id == post_id).with_for_update()
    )
    if p is None:
        raise _not_found()
    return p


def _check(p: AutopostPost, version: int | None, allowed: Sequence[str]) -> None:
    if version is not None and p.version != version:
        raise _version_conflict(p.version)
    if p.status not in allowed:
        raise _bad_status(p.status, allowed)


def _touch(p: AutopostPost) -> None:
    p.version += 1
    p.updated_at = _now()


def _audit(
    session: AsyncSession,
    action: AdminAuditAction,
    p: AutopostPost,
    actor_id: int | None,
    actor_ip: str | None,
    reason: str | None = None,
) -> None:
    audit_service.record(
        session,
        action,
        moderator_id=actor_id,
        moderator_ip=actor_ip,
        target_type="autopost_post",
        target_id=p.id,
        reason=reason,
    )


# ── правки из CRM ──────────────────────────────────────────────────────────────────────────────


async def edit_text(
    session: AsyncSession,
    *,
    post_id: int,
    text: str,
    version: int,
    actor_id: int,
    actor_ip: str | None,
) -> AutopostPost:
    p = await _locked(session, post_id)
    _check(p, version, _EDITABLE)
    placeholders.raise_first(placeholders.check_post_text(text, AutopostKind(p.kind)))
    p.text = text
    _touch(p)
    _audit(session, AdminAuditAction.AUTOPOST_POST_EDIT, p, actor_id, actor_ip)
    await session.commit()
    return p


_SUBTITLE_BAD_CHARS = re.compile(r"[<>\n\r\t]")


async def edit_image_subtitle(
    session: AsyncSession,
    *,
    post_id: int,
    subtitle: str,
    reset: bool,
    version: int,
    actor_id: int,
    actor_ip: str | None,
) -> AutopostPost:
    """Подпись под вещами для картинки GPT (владелец 12.10: правка текста поста в картинку не
    попадала). Действует на следующий запуск «Нарисовать GPT»; уже нарисованную не меняет.
    Пустая — строки на картинке нет; `reset` — снова фраза стилиста."""
    p = await _locked(session, post_id)
    _check(p, version, _EDITABLE)
    if not is_look_kind(p.kind):
        raise AppError("autopost_not_look", "Подпись картинки есть только у образа дня.", 409)
    data = dict(p.data or {})
    if reset:
        data.pop(gpt_image_state.SUBTITLE_KEY, None)
    else:
        text = " ".join(subtitle.split())
        if _SUBTITLE_BAD_CHARS.search(subtitle.strip()):
            raise AppError(
                "autopost_subtitle_bad",
                "Подпись на картинке: одна строка, без разметки.",
                422,
            )
        if len(text) > gpt_image_state.SUBTITLE_MAX_CHARS:
            raise AppError(
                "autopost_subtitle_long",
                f"Подпись на картинке: не длиннее {gpt_image_state.SUBTITLE_MAX_CHARS} символов.",
                422,
            )
        if text:
            placeholders.raise_first(placeholders.check_post_text(text, AutopostKind(p.kind)))
        data[gpt_image_state.SUBTITLE_KEY] = text
    p.data = data
    _touch(p)
    _audit(session, AdminAuditAction.AUTOPOST_POST_EDIT, p, actor_id, actor_ip)
    await session.commit()
    return p


async def _busy_times(session: AsyncSession, s: Settings, *, exclude_id: int) -> list[datetime]:
    gap = timedelta(minutes=s.autopost_min_gap_minutes)
    since = _now() - gap - timedelta(minutes=1)
    rows = await session.execute(
        select(AutopostPost.status, AutopostPost.scheduled_for, AutopostPost.published_at).where(
            AutopostPost.id != exclude_id,
            *_moves_others(),
            or_(
                and_(
                    AutopostPost.status.in_(
                        [AutopostStatus.APPROVED.value, AutopostStatus.PUBLISHING.value]
                    ),
                    AutopostPost.scheduled_for.is_not(None),
                ),
                and_(
                    AutopostPost.status.in_(
                        [AutopostStatus.PUBLISHED.value, AutopostStatus.REMOVED.value]
                    ),
                    AutopostPost.published_at >= since,
                ),
            ),
        )
    )
    out: list[datetime] = []
    for status, sched, pub in rows.all():
        if status in (AutopostStatus.PUBLISHED.value, AutopostStatus.REMOVED.value):
            if pub is not None:
                out.append(pub)
        elif sched is not None:
            out.append(sched)
    return out


async def _look_holds(session: AsyncSession, s: Settings) -> dict[date, datetime]:
    """Дни, где образ дня ещё не ушёл: день → момент, который он держит (§5, «образ первым»)."""
    today = scheduling.msk_date(_now())
    rows = await session.execute(
        select(AutopostPost.for_date, AutopostPost.status, AutopostPost.scheduled_for).where(
            AutopostPost.kind == AutopostKind.DAILY_LOOK.value,
            AutopostPost.out_of_turn.is_(False),  # сделки внеочередной образ не ждут (§12.2)
            AutopostPost.for_date >= today,
            AutopostPost.status.in_(
                [
                    AutopostStatus.DRAFT.value,
                    AutopostStatus.APPROVED.value,
                    AutopostStatus.PUBLISHING.value,
                ]
            ),
        )
    )
    holds: dict[date, datetime] = {}
    for d, status, sched in rows.all():
        if d is None:
            continue
        if status == AutopostStatus.DRAFT.value or sched is None:
            holds[d] = scheduling.msk_at(d, s.autopost_window_start_hour_msk)
        else:
            holds[d] = sched
    return holds


async def _look_pending(session: AsyncSession, d: date) -> bool:
    """Образ дня `d` ещё не ушёл: черновик или одобрен (у `publishing` своя проверка)."""
    n = await session.scalar(
        select(func.count(AutopostPost.id)).where(
            AutopostPost.kind == AutopostKind.DAILY_LOOK.value,
            AutopostPost.out_of_turn.is_(False),
            AutopostPost.for_date == d,
            AutopostPost.status.in_(_EDITABLE),
        )
    )
    return bool(n)


async def _schedule(
    session: AsyncSession,
    s: Settings,
    p: AutopostPost,
    *,
    now: datetime | None = None,
    earliest: datetime | None = None,
) -> datetime:
    now = now or _now()
    if p.out_of_turn or _zodiac_manual(p):
        # §12.2: одобренный внеочередной образ уходит сразу — без окна 09–21 и паузы 2 ч.
        # Владелец 16.10: пост рубрики, собранный кнопкой в CRM, ведёт себя так же (его путь:
        # собрать → проверить → картинка GPT → тест в служебный чат → опубликовать); в общей
        # очереди с окном и паузой идут только посты крона (сезон и знак дня).
        return now
    w = _window(s)
    taken = await _busy_times(session, s, exclude_id=p.id)
    if p.kind == AutopostKind.DAILY_LOOK.value and p.for_date is not None:
        day = scheduling.msk_at(p.for_date, w.start_hour)
        return scheduling.slot(
            now=now, taken=taken, w=w, earliest=max(day, earliest) if earliest else day
        )
    if p.kind == AutopostKind.ZODIAC_LOOK.value:
        # D-184 (§18.1): рубрика в общей очереди, после образа дня своего дня (`look_hold` +
        # пауза, как у сделок), но без правила «не раньше 11:00» и не вне очереди.
        return scheduling.slot(
            now=now,
            taken=taken,
            w=w,
            earliest=earliest,
            look_hold=await _look_holds(session, s),
        )
    # Сделка: не раньше 11:00 своего дня (09:00 за образом) и не раньше слота неушедшего образа
    # + интервал (§5, tester M-2).
    return scheduling.slot(
        now=now,
        taken=taken,
        w=w,
        earliest=earliest,
        look_hold=await _look_holds(session, s),
        deal=True,
    )


async def approve(
    session: AsyncSession,
    s: Settings,
    *,
    post_id: int,
    version: int,
    actor_id: int,
    actor_ip: str | None,
    enqueue: SendEnqueuer | None,
) -> AutopostPost:
    p = await _locked(session, post_id)
    _check(p, version, (AutopostStatus.DRAFT.value,))
    if not creative_key(p):
        raise AppError("autopost_no_image", "У поста нет креатива: собери его заново.", 409)
    if p.kind == AutopostKind.DEAL_DONE.value and await _giver_gone(session, p.deal_id, _now()):
        raise _account_gone()
    # §15.1: при своей картинке гейты пэкшотов и раскладки не действуют — в канал уйдёт она.
    if is_look_kind(p.kind) and not p.custom_image_key:
        pl = await session.get(PostLook, p.post_look_id) if p.post_look_id else None
        if not _packshot_ready(p, pl, _now()):
            # §12.1 (владелец): без пэкшотов всех вещей образ не публикуется.
            raise AppError(
                "autopost_packshot_required",
                "Сначала пэкшоты всех вещей образа: «Пэкшотить».",
                409,
            )
        if not _layout_ready(p, pl, _now()):
            # §14.2: креатив должен быть нарисован из текущей раскладки холста.
            raise AppError(
                "autopost_layout_required",
                "Креатив ещё не перерисован из текущей раскладки: сохрани её в «Разложить».",
                409,
            )
    p.status = AutopostStatus.APPROVED.value
    p.decided_by = actor_id
    p.decided_at = _now()
    p.fail_reason = None
    p.scheduled_for = await _schedule(session, s, p)
    _touch(p)
    _audit(session, AdminAuditAction.AUTOPOST_POST_APPROVE, p, actor_id, actor_ip)
    await session.commit()
    if enqueue is not None:
        await _safe_enqueue(enqueue, p)
    return p


async def _safe_enqueue(enqueue: SendEnqueuer, p: AutopostPost) -> None:
    """Отложенная задача отправки. Не поставилась — не беда: крон-страховка подберёт пост по
    `scheduled_for` (минуты :29 и :59)."""
    if p.scheduled_for is None:
        return
    try:
        await enqueue(p.id, p.version, p.scheduled_for)
    except Exception:  # noqa: BLE001
        _log.warning("autopost: enqueue send #%s failed, cron will pick it up", p.id)


async def unapprove(
    session: AsyncSession, *, post_id: int, version: int, actor_id: int, actor_ip: str | None
) -> AutopostPost:
    p = await _locked(session, post_id)
    _check(p, version, (AutopostStatus.APPROVED.value,))
    p.status = AutopostStatus.DRAFT.value
    p.scheduled_for = None
    _touch(p)
    _audit(session, AdminAuditAction.AUTOPOST_POST_UNAPPROVE, p, actor_id, actor_ip)
    await session.commit()
    return p


def _deal_files(p: AutopostPost) -> list[str]:
    """Файлы поста о сделке, которые уходят вместе с отказом от публикации (privacy §6.4): копия
    фото вещи, креатив с ней и своя картинка модератора (§15.2: тот же жизненный цикл — её
    выбирали под эту вещь). У образа дня в креативе только фото магазинов — его храним."""
    if p.kind != AutopostKind.DEAL_DONE.value:
        return []
    keys = [k for k in (p.source_photo_key, p.image_key, p.custom_image_key) if k]
    p.source_photo_key = None
    p.image_key = None
    p.custom_image_key = None
    return keys


async def _delete_files(storage: StorageProvider, keys: Sequence[str]) -> None:
    for k in keys:
        try:
            await storage.delete(k)
        except Exception:  # noqa: BLE001 — уборка best-effort; ключ останется сиротой
            _log.warning("autopost: storage delete failed for %s", k.split("/", 1)[0])


async def reject(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    post_id: int,
    reason: str,
    version: int,
    actor_id: int,
    actor_ip: str | None,
) -> AutopostPost:
    p = await _locked(session, post_id)
    _check(p, version, _EDITABLE)
    p.status = AutopostStatus.REJECTED.value
    p.fail_reason = reason.strip()[:300]
    p.scheduled_for = None
    p.decided_by = actor_id
    p.decided_at = _now()
    keys = _deal_files(p)
    _touch(p)
    _audit(session, AdminAuditAction.AUTOPOST_POST_REJECT, p, actor_id, actor_ip, reason)
    await session.commit()
    await _delete_files(storage, keys)
    return p


async def retry(
    session: AsyncSession,
    s: Settings,
    *,
    post_id: int,
    actor_id: int,
    actor_ip: str | None,
    enqueue: SendEnqueuer | None,
) -> AutopostPost:
    p = await _locked(session, post_id)
    _check(p, None, (AutopostStatus.FAILED.value,))
    if not creative_key(p):
        raise AppError(
            "autopost_no_image",
            "Пост не собрался, отправлять нечего. Для образа дня — «Собрать заново».",
            409,
        )
    if (
        is_look_kind(p.kind)
        and not p.out_of_turn  # внеочередной не привязан к своему дню (§12.2)
        and (last_day := look_last_day(p)) is not None
        and last_day < scheduling.msk_date(_now())
    ):
        # Вчерашний образ сегодня уже не «образ дня» (tester L-9): его день прошёл. У рубрики
        # (D-184) свой последний день: сезонный как образ дня, остальные через два дня.
        raise AppError(
            "autopost_day_passed", "День этого образа прошёл: повторять его поздно.", 409
        )
    if p.kind == AutopostKind.DEAL_DONE.value and await _giver_gone(session, p.deal_id, _now()):
        raise _account_gone()
    p.status = AutopostStatus.APPROVED.value
    p.fail_reason = None
    p.attempts = 0
    p.scheduled_for = await _schedule(session, s, p)
    _touch(p)
    _audit(session, AdminAuditAction.AUTOPOST_POST_RETRY, p, actor_id, actor_ip)
    await session.commit()
    if enqueue is not None:
        await _safe_enqueue(enqueue, p)
    return p


async def mark_published(
    session: AsyncSession,
    s: Settings,
    *,
    post_id: int,
    tg_message_url: str | None,
    actor_id: int,
    actor_ip: str | None,
) -> AutopostPost:
    p = await _locked(session, post_id)
    _check(p, None, (AutopostStatus.FAILED.value,))
    p.status = AutopostStatus.PUBLISHED.value
    p.published_at = p.published_at or _now()
    p.tg_chat_id = p.tg_chat_id or (s.tg_channel_chat_id or None)
    # HR5 2026-10-19 (M-3): ссылка принимается только на НАШ канал, id сообщения уходит в аудит,
    # а пост помечается «отмечен вручную» — «Снять из канала» такой пост ботом не удаляет: сверить,
    # что по ссылке лежит именно он, мы не можем.
    mid = links.own_channel_message_id(s, tg_message_url)
    if tg_message_url and tg_message_url.strip() and mid is None:
        await session.rollback()
        raise AppError(
            "autopost_foreign_message_url",
            "Ссылка должна вести на пост в нашем канале.",
            422,
        )
    if mid is not None:
        p.tg_message_id = mid
    p.data = {**(p.data or {}), "marked_manually": True}
    p.fail_reason = None
    _touch(p)
    _audit(
        session,
        AdminAuditAction.AUTOPOST_POST_MARK_PUBLISHED,
        p,
        actor_id,
        actor_ip,
        reason=f"msg:{mid}" if mid is not None else "msg:-",
    )
    await session.commit()
    return p


async def remove(
    session: AsyncSession,
    storage: StorageProvider,
    s: Settings,
    *,
    post_id: int,
    actor_id: int,
    actor_ip: str | None,
) -> AutopostPost:
    p = await _locked(session, post_id)
    _check(p, None, (AutopostStatus.PUBLISHED.value,))
    manual = bool((p.data or {}).get("marked_manually"))
    if p.tg_message_id and p.tg_chat_id and not manual:
        # Сеть внутри открытой транзакции здесь сознательно: строка поста под локом, второе
        # нажатие «Снять» ждёт исхода первого, а не шлёт второй deleteMessage.
        outcome, err = await telegram.delete_message(s, p.tg_chat_id, p.tg_message_id)
        if outcome == "error":
            await session.rollback()
            raise AppError(
                "autopost_tg_delete_failed",
                f"Telegram не удалил пост: {err}. Удали руками и повтори.",
                502,
            )
    p.status = AutopostStatus.REMOVED.value
    keys = _deal_files(p)
    _touch(p)
    _audit(
        session,
        AdminAuditAction.AUTOPOST_POST_REMOVE,
        p,
        actor_id,
        actor_ip,
        # Отмеченный вручную пост бот не трогает (M-3): из канала его убирают руками.
        reason="manual:not_deleted_in_tg" if manual else None,
    )
    await session.commit()
    await _delete_files(storage, keys)
    return p


async def test_send(
    session: AsyncSession, storage: StorageProvider, s: Settings, *, post_id: int
) -> schemas.TestSendOut:
    p = await get_post(session, post_id)
    if not s.tg_bot_token or not s.tg_channel_test_chat_id:
        return schemas.TestSendOut(ok=False, error="Не задан бот или служебный чат.")
    key = creative_key(p)
    if not key:
        return schemas.TestSendOut(ok=False, error="У поста нет креатива.")
    try:
        image = await storage.get(key)
    except Exception:  # noqa: BLE001
        return schemas.TestSendOut(ok=False, error="Креатив не читается из хранилища.")
    public_id = await _public_id(session, p)
    res = await telegram.send_photo(
        s,
        s.tg_channel_test_chat_id,
        image,
        p.text,
        links.button(s, AutopostKind(p.kind), public_id, sign=p.sign),
    )
    return schemas.TestSendOut(
        ok=res.outcome == "ok", error=None if res.outcome == "ok" else res.error
    )


async def _public_id(session: AsyncSession, p: AutopostPost) -> str | None:
    if not p.post_look_id:
        return None
    pl = await session.get(PostLook, p.post_look_id)
    return pl.public_id if pl else None


def look_last_day(p: AutopostPost) -> date | None:
    """Последний день, когда пост-образ ещё уместен (D-184): образ дня и сезонный пост рубрики —
    свой `for_date`; «знак дня» и ручной пост рубрики — `for_date + 2` (погода устаревает). После
    него пост сгорает в `tick` (в 23:59 МСК) и не повторяется. `None` — у поста нет дня."""
    if p.for_date is None:
        return None
    if p.kind == AutopostKind.ZODIAC_LOOK.value and p.occasion != OCCASION_SEASON:
        return p.for_date + timedelta(days=ZODIAC_POST_DAYS)
    return p.for_date


# ── генерация: общее ───────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Deps:
    """То, что генерации нужно снаружи. В API — из зависимостей, в воркере — из контекста."""

    redis: Redis
    storage: StorageProvider
    weather: WeatherProvider
    #: Скачивание фото товара по ссылке фида (запасной путь). Подменяется в тестах.
    fetch_url: Callable[[str], Awaitable[bytes | None]] | None = None


def _rnd(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 — воспроизводимый выбор, не криптография


async def _last_template_ids(
    session: AsyncSession, kind: AutopostKind
) -> tuple[int | None, int | None]:
    """Шаблоны текста и креатива прошлого поста этого вида (не повторяем подряд, §4.1/§8)."""
    row = (
        await session.execute(
            select(AutopostPost.text_template_id, AutopostPost.creative_template_id)
            .where(AutopostPost.kind == kind.value, AutopostPost.image_key.is_not(None))
            .order_by(AutopostPost.created_at.desc(), AutopostPost.id.desc())
            .limit(1)
        )
    ).first()
    return (row[0], row[1]) if row else (None, None)


def _shuffled_without(items: list[Any], avoid_id: int | None, rnd: random.Random) -> list[Any]:
    """Случайный порядок; прошлый — в конец (если других нет, он всё же годится)."""
    pool = list(items)
    rnd.shuffle(pool)
    return [x for x in pool if x.id != avoid_id] + [x for x in pool if x.id == avoid_id]


async def _active_text_templates(
    session: AsyncSession, kind: AutopostKind
) -> list[AutopostTextTemplate]:
    return list(
        await session.scalars(
            select(AutopostTextTemplate)
            .where(
                AutopostTextTemplate.kind == kind.value,
                AutopostTextTemplate.is_active.is_(True),
                AutopostTextTemplate.archived_at.is_(None),
            )
            .order_by(AutopostTextTemplate.id)
        )
    )


async def _active_creatives(
    session: AsyncSession, kind: AutopostKind
) -> list[AutopostCreativeTemplate]:
    return list(
        await session.scalars(
            select(AutopostCreativeTemplate)
            .where(
                AutopostCreativeTemplate.kind == kind.value,
                AutopostCreativeTemplate.is_active.is_(True),
            )
            .order_by(AutopostCreativeTemplate.id)
        )
    )


def _pick_text(
    templates: list[AutopostTextTemplate],
    values: dict[str, str | None],
    kind: AutopostKind | None = None,
) -> tuple[AutopostTextTemplate, str] | None:
    """Первый шаблон, для которого есть все значения (§8: нет формы города → другой шаблон).
    `kind` — для линта готового текста по виду (у рубрики ещё и основы гороскопа)."""
    for t in templates:
        if placeholders.missing_values(t.body, values):
            continue
        text = placeholders.substitute(t.body, values)
        if placeholders.check_post_text(text, kind):
            continue  # значение породило запрещённое слово или перебор длины — мимо
        return t, text
    return None


def zodiac_templates_for(
    templates: Sequence[AutopostTextTemplate], occasion: str
) -> list[AutopostTextTemplate]:
    """D-184 (§18.4 п.5): шаблоны рубрики по поводу. Сезонный пост — сначала с
    `occasion='season'`, потом остальные (если сезонный не подошёл по значениям); «знак дня» и
    ручной — только без повода. Порядок внутри групп сохраняется (его задаёт вызывающий)."""
    season = [t for t in templates if t.occasion == OCCASION_SEASON]
    plain = [t for t in templates if t.occasion is None]
    return season + plain if occasion == OCCASION_SEASON else plain


async def _render_and_store(
    storage: StorageProvider,
    creative: AutopostCreativeTemplate,
    photos: list[bytes],
    texts: dict[str, str | None],
    *,
    scene_png: bytes | None = None,
) -> str:
    template_png = await storage.get(creative.png_key)
    jpeg = await asyncio.to_thread(
        render.render, template_png, creative.geometry, photos, texts, scene=scene_png
    )
    key = f"tgpost/posts/{uuid4().hex}.jpg"
    await storage.put(key, jpeg, "image/jpeg")
    return key


#: Состав образа для рендера: (product_id, slot) в порядке `PostLook.members`.
LookMembers = Sequence[tuple[int, str]]


def look_members(pl: PostLook) -> list[tuple[int, str]]:
    return [(int(m["product_id"]), str(m.get("slot") or "")) for m in pl.members]


async def render_look(
    storage: StorageProvider,
    creative: AutopostCreativeTemplate,
    photos: list[bytes],
    texts: dict[str, str | None],
    *,
    members: LookMembers,
    layout: dict[str, Any] | None,
    post_id: int | None,
) -> tuple[str, str | None]:
    """Креатив образа дня: `(image_key, scene_key)`.

    Шаблон со слотами — как раньше, `scene_key` None. Шаблон с холстом (§14.2): фото вещей
    кладутся на один холст автораскладкой по слотам плюс дельты `layout`, холст — в подложку.
    Сцена сохраняется (`tgpost/scenes/<post_id>.png`, для приложения) только с `post_id`: это
    делается для креатива из пэкшотов; черновик с сырыми фото сцену не хранит."""
    if not geometry.is_scene(creative.geometry):
        return await _render_and_store(storage, creative, photos, texts), None
    if len(photos) != len(members):
        raise render.RenderError("фото и состав образа разошлись")
    _x, _y, w, h = geometry.scene_rect(creative.geometry)
    bg = str(creative.geometry["scene"].get("bg", "#FFFFFF"))

    def _build() -> bytes:
        sized: list[scene.Member] = [
            (pid, slot, *scene.image_size(data))
            for (pid, slot), data in zip(members, photos, strict=True)
        ]
        placed = scene.placements(sized, layout, w, h)
        images = {pid: data for (pid, _s), data in zip(members, photos, strict=True)}
        return scene.compose(w, h, bg, images, placed)

    scene_png = await asyncio.to_thread(_build)
    image_key = await _render_and_store(storage, creative, [], texts, scene_png=scene_png)
    scene_key = None
    if post_id is not None:
        scene_key = scene.new_key(post_id)
        await storage.put(scene_key, scene_png, "image/png")
    return image_key, scene_key


def with_dims(state: dict[str, Any], ids: Sequence[int], photos: Sequence[bytes]) -> dict[str, Any]:
    """Дописать размер пэкшота в записи, где его нет (пэкшоты до §14): автораскладка в CRM
    считается от него, а файл мы только что читали."""
    out = dict(state)
    for pid, data in zip(ids, photos, strict=True):
        entry = out.get(str(pid))
        if isinstance(entry, dict) and (entry.get("w") is None or entry.get("h") is None):
            try:
                w, h = scene.image_size(data)
            except Exception:  # noqa: BLE001, S112 — размер не критичен, рендер уже прошёл
                _log.warning("autopost: packshot size unreadable for product #%s", pid)
                continue
            out[str(pid)] = {**entry, "w": w, "h": h}
    return out


async def _notify(
    sm: async_sessionmaker[AsyncSession] | None,
    redis: Redis,
    event: ops_notify.OpsEvent,
    p: AutopostPost,
) -> None:
    if sm is None:
        return
    payload: dict[str, object] = {"post_id": p.id, "kind": p.kind}
    if event is ops_notify.OpsEvent.AUTOPOST_FAILED:
        payload["reason"] = (p.fail_reason or "")[:160]
    await ops_notify.send(sm, redis, get_settings(), event=event, entity_id=p.id, payload=payload)


# ── генерация: образ дня (§4.1) ────────────────────────────────────────────────────────────────


def _avg_snapshot(snaps: list[WeatherSnapshot]) -> WeatherSnapshot:
    """«Средние условия» трёх городов — среднее полей снимков (для подборщика)."""

    def avg(name: str) -> float | None:
        vals = [getattr(x, name) for x in snaps if getattr(x, name) is not None]
        return sum(vals) / len(vals) if vals else None

    conds = [x.condition for x in snaps]
    return WeatherSnapshot(
        temp_c=avg("temp_c") or 0.0,
        feels_like_c=avg("feels_like_c") or 0.0,
        wind_ms=avg("wind_ms") or 0.0,
        condition=max(set(conds), key=conds.count) if conds else "",
        humidity=avg("humidity") or 0.0,
        precip_mm_h=avg("precip_mm_h") or 0.0,
        window_min_feels_c=avg("window_min_feels_c"),
        window_max_feels_c=avg("window_max_feels_c"),
        window_swing_c=avg("window_swing_c"),
        window_hours=min(x.window_hours for x in snaps),
        precip_max_mm_h=avg("precip_max_mm_h") or 0.0,
        wind_max_ms=avg("wind_max_ms") or 0.0,
    )


async def _weather3(
    deps: Deps, s: Settings
) -> tuple[dict[str, int | None], list[WeatherSnapshot], dict[str, str]]:
    """Температуры, снимки и состояние неба по городам подписи (код города → `condition`)."""
    temps: dict[str, int | None] = {}
    snaps: list[WeatherSnapshot] = []
    conds: dict[str, str] = {}
    for code, city, _label in wording.LOOK_CITIES:
        snap = await weather_mod.get(deps.redis, deps.weather, s, city)
        # «Ощущается как» (владелец 07.10): одеваются по ощущению, а не по термометру.
        temps[code] = round(snap.feels_like_c) if snap is not None else None
        if snap is not None:
            snaps.append(snap)
            conds[code] = snap.condition
    return temps, snaps, conds


def has_box(prod: ShopProduct) -> bool:
    """У товара есть рамка вещи на кадре для шкафа (D-0.46): пэкшот режется по ней (§12.1)."""
    frame = wardrobe_frame(prod)
    return frame is not None and frame.box is not None


Pool = dict[int, tuple[ShopProduct, str]]


async def _look_pool(
    session: AsyncSession,
    now: datetime,
    *,
    excluded_connectors: frozenset[str] = frozenset(),
) -> tuple[Pool, set[int]]:
    """Популярные товары на группу: больше сохранений за 30 дней, при равенстве свежее. Без
    пользователя, лента Shop (не Kids), в наличии, с превью; без товаров из постов 14 дней.

    §12.1: вторым числом — товары с рамкой вещи (`has_box`). На группу берём до
    `POOL_PER_GROUP` с рамкой и столько же без неё (запасной путь), поэтому и окно запроса шире:
    рамка есть не у каждого популярного товара.

    §13.6: `excluded_connectors` — магазины, чьи товары в образы канала не берутся (у программы
    Admitad запрещён трафик из мессенджеров); в ленте приложения они остаются."""
    recent, favs, excluded = await _pool_filters(session, now, excluded_connectors)
    out: Pool = {}
    boxed: set[int] = set()
    for group in LOOK_GROUPS:
        rows = await session.scalars(
            select(ShopProduct)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .outerjoin(favs, favs.c.product_id == ShopProduct.id)
            .where(
                Category.group_key == group,
                *shop_service._visible_where("main"),
                ShopProduct.id.not_in(list(recent) or [0]),
                *excluded,
            )
            .order_by(
                func.coalesce(favs.c.n, 0).desc(),
                ShopProduct.first_seen_at.desc(),
                ShopProduct.id.desc(),
            )
            .limit(POOL_PER_GROUP * 6)
        )
        with_box = without_box = 0
        for prod in rows:
            if _preview_entry(prod) is None:
                continue
            if has_box(prod):
                if with_box >= POOL_PER_GROUP:
                    continue
                with_box += 1
                boxed.add(int(prod.id))
            else:
                if without_box >= POOL_PER_GROUP:
                    continue
                without_box += 1
            out[int(prod.id)] = (prod, group)
    return out, boxed


async def _pool_filters(
    session: AsyncSession, now: datetime, excluded_connectors: frozenset[str]
) -> tuple[set[int], Any, list[ColumnElement[bool]]]:
    """Общее у пула и добора (§17.5): товары постов 14 дней, сохранения за 30 дней,
    исключённые магазины."""
    recent_rows = await session.scalars(
        select(PostLook.members).where(
            PostLook.for_date >= scheduling.msk_date(now) - timedelta(days=REPEAT_QUARANTINE_DAYS)
        )
    )
    recent = {int(m["product_id"]) for members in recent_rows for m in members}
    favs = (
        select(ShopFavorite.product_id, func.count(ShopFavorite.id).label("n"))
        .where(ShopFavorite.created_at >= now - timedelta(days=POPULARITY_DAYS))
        .group_by(ShopFavorite.product_id)
        .subquery()
    )
    excluded: list[ColumnElement[bool]] = []
    if excluded_connectors:
        excluded.append(ShopStore.connector_key.not_in(sorted(excluded_connectors)))
    return recent, favs, excluded


async def _trend_pool_extra(
    session: AsyncSession,
    now: datetime,
    pool: Pool,
    boxed: set[int],
    entries: Sequence[tuple[str, str, list[str]]],
    cond: Conditions | None,
    *,
    excluded_connectors: frozenset[str] = frozenset(),
) -> int:
    """§17.5: добор в пул. В каждую группу до `TREND_PER_GROUP` товаров, у которых значение оси
    совпадает с `trends.in` недели (и категория с категориями тренда, если они есть): те же
    фильтры, что у пула (видимость, наличие, превью, 14 дней без повторов, исключённые
    магазины), сезон по погоде, порядок «сохранения, потом свежесть». Уже попавшие в пул не
    дублируются. Пишет в `pool`/`boxed` на месте, возвращает число добавленных."""
    if not entries:
        return 0
    recent, favs, excluded = await _pool_filters(session, now, excluded_connectors)
    match = or_(
        *(
            and_(
                fashion_vocab.matches_sql(axis, value),
                ShopProduct.category_key.in_(cats) if cats else sa_true(),
            )
            for axis, value, cats in entries
        )
    )
    added = 0
    for group in LOOK_GROUPS:
        rows = await session.scalars(
            select(ShopProduct)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .join(ShopProductFeatures, ShopProductFeatures.product_id == ShopProduct.id)
            .outerjoin(favs, favs.c.product_id == ShopProduct.id)
            .where(
                Category.group_key == group,
                *shop_service._visible_where("main"),
                ShopProduct.id.not_in(list(recent | set(pool)) or [0]),
                match,
                *excluded,
            )
            .order_by(
                func.coalesce(favs.c.n, 0).desc(),
                ShopProduct.first_seen_at.desc(),
                ShopProduct.id.desc(),
            )
            .limit(TREND_PER_GROUP * 6)
        )
        taken = 0
        for prod in rows:
            if taken >= TREND_PER_GROUP:
                break
            if _preview_entry(prod) is None or not season_ok(prod.category_key, cond):
                continue
            pool[int(prod.id)] = (prod, group)
            if has_box(prod):
                boxed.add(int(prod.id))
            taken += 1
        added += taken
    return added


def look_stages(pool: Pool, boxed: set[int]) -> list[Pool]:
    """Пулы для подборщика по убыванию предпочтения (§12.1, «предпочитает товары с рамкой»):
    только с рамкой → с рамкой, а в группах, где таких нет, любые → все. Одинаковые ступени
    схлопываются."""
    only = {pid: v for pid, v in pool.items() if pid in boxed}
    groups_boxed = {g for _p, g in only.values()}
    mixed = {pid: v for pid, v in pool.items() if pid in boxed or v[1] not in groups_boxed}
    stages: list[Pool] = []
    for st in (only, mixed, pool):
        if st and all(set(st) != set(prev) for prev in stages):
            stages.append(st)
    return stages


def _transient(prod: ShopProduct, group: str) -> WardrobeItem:
    """Товар как временная вещь шкафа для подборщика (как `shop_look_card._transient`, только
    без пользователя)."""
    return WardrobeItem(
        id=-int(prod.id),
        user_id=0,
        source_type=WardrobeSourceType.SHOP_PRODUCT,
        group_key=group,
        category_key=prod.category_key,
        title=prod.title,
        # Тепло по атомику, как у вещи шкафа (`wardrobe_service`, FR-1.3): без него подборщик
        # считал босоножки нейтральной обувью и ставил их в образ на +9° (владелец 07.10).
        warmth=default_warmth(prod.category_key),
    )


LookMembersList = list[tuple[LookSlot, ShopProduct]]


def assemble_look(
    pool: dict[int, tuple[ShopProduct, str]],
    cond: Any,
    *,
    n: int,
    seed: int,
    accept: Callable[[LookMembersList], bool] | None = None,
) -> LookMembersList | None:
    """Образ ровно из `n` вещей тем же подборщиком, что у карточки образа: без слоёного скелета,
    не больше одной вещи из магазина. Случайность — от `seed` (дата): повтор даёт тот же образ.
    `accept` (D-184) — дополнительное условие на состав (у рубрики: есть hero-вещь)."""
    # Сезонное правило каталога (босоножки и шорты в холод, сапоги в жару) — до подборщика: его
    # собственные кривые тепла мягкие под маленький шкаф (`weather_score.season_ok`).
    items = [_transient(p, g) for p, g in pool.values() if season_ok(p.category_key, cond)]
    for o in outfit_service.generate(items, cond, count=60, seed=seed):
        slots = [slot for slot, _wi in o.members]
        if LookSlot.DRESS in slots and (LookSlot.TOP in slots or LookSlot.BOTTOM in slots):
            continue
        if len(o.members) != n:
            continue
        prods = [pool[-wi.id][0] for _slot, wi in o.members]
        if len({p.store_id for p in prods}) != len(prods):
            continue
        members = [(slot, pool[-wi.id][0]) for slot, wi in o.members]
        if accept is not None and not accept(members):
            continue
        return members
    return None


@dataclass(frozen=True)
class RulesLook:
    """Образ по правилам: креатив, под который он собрался, состав и ступень пула (§12.4)."""

    creative: AutopostCreativeTemplate
    members: LookMembersList
    stage: Pool


def compose_by_rules(
    pool: Pool,
    boxed: set[int],
    creatives: Sequence[AutopostCreativeTemplate],
    cond: Conditions,
    *,
    seed: int,
    accept: Callable[[LookMembersList], bool] | None = None,
) -> RulesLook | None:
    """§12.1: сначала образ из товаров с рамкой вещи (пэкшот режется по ней), остальные — только
    если иначе не собирается; креативы в заданном порядке; у шаблона с холстом число вещей
    4 → 3 → 2 (§14.2)."""
    for stage in look_stages(pool, boxed):
        for c in creatives:
            for n in sorted(c.layouts, reverse=True) or SCENE_COUNTS:
                members = assemble_look(stage, cond, n=n, seed=seed, accept=accept)
                if members:
                    return RulesLook(creative=c, members=members, stage=stage)
    return None


async def _product_photo(deps: Deps, prod: ShopProduct) -> bytes | None:
    entry = _preview_entry(prod)
    if entry is not None:
        try:
            return await deps.storage.get(str(entry["preview_key"]))
        except Exception:  # noqa: BLE001 — превью пропало: запасной путь по ссылке фида
            _log.warning("autopost: preview missing for product #%s", prod.id)
    src = None
    for pic in ordered_pictures(prod):
        src = pic.get("src") if isinstance(pic, dict) else pic
        if src:
            break
    if not src:
        return None
    if deps.fetch_url is not None:
        return await deps.fetch_url(str(src))
    async with shop_media.guarded_client(20.0) as client:
        return await shop_media.download_image(client, str(src), max_bytes=15 * 1024 * 1024)


def look_values(
    temps: dict[str, int | None],
    conditions: Mapping[str, str] | Sequence[str],
    words: list[str],
    d: date,
    *,
    mood: str | None = None,
    sign: zodiac.Profile | None = None,
) -> dict[str, str | None]:
    """Значения плейсхолдеров образа — ТОЛЬКО ключи реестра `daily_look`. `mood` (§13.4) — фраза
    стилиста; `None`, когда образ собран по правилам: шаблон с `{{mood}}` тогда не берётся.

    `conditions` по городам (код → состояние): погода в городах разная — `weather` фразой «в
    Москве и Питере облачно, в Казани ясно», а в `meta` слово у каждого города (владелец 10.10).
    Список без городов — прежнее одно слово по большинству.

    `sign` (D-184): значения рубрики знака поверх значений образа дня — ключи реестра
    `zodiac_look` плюс `rubric` («Образ для Скорпиона»), который идёт только на креатив
    (`geometry.TEXT_KEYS`), как `meta`."""
    if isinstance(conditions, Mapping):
        weather = wording.weather_phrase(conditions)
        split = wording.split_weather(conditions)
    else:
        weather = wording.weather_word(list(conditions))
        split = None
    out: dict[str, str | None] = {
        "temps": wording.temps_line(temps),
        "items": wording.join_items(words),
        "mood": mood,
        "temp_msk": wording.temp_text(temps.get("msk")),
        "temp_kzn": wording.temp_text(temps.get("kzn")),
        "temp_spb": wording.temp_text(temps.get("spb")),
        "weather": weather,
        "weekday": wording.weekday_in(d),
        "date": wording.date_text(d),
        # Одна тихая строка под заголовком креатива (владелец 07.10: «каша из текста» из четырёх
        # отдельных подписей): день · температуры · погода. Только для креатива, в подписи поста
        # эти части подставляются по отдельности.
        "meta": " · ".join(
            part
            for part in (
                wording.weekday_in(d),
                wording.temps_line(temps, split),
                None if split else weather,
            )
            if part
        ),
    }
    if sign is not None:
        out.update(
            {
                "sign": sign.name,
                "sign_gen": sign.name_gen,
                "sign_dat": sign.name_dat,
                "sign_dates": zodiac.dates_text(sign),
                "archetype": sign.archetype,
                "rubric": sign.rubric,
            }
        )
    return out


async def _live_daily(session: AsyncSession, d: date) -> AutopostPost | None:
    live: AutopostPost | None = await session.scalar(
        select(AutopostPost).where(
            AutopostPost.kind == AutopostKind.DAILY_LOOK.value,
            AutopostPost.out_of_turn.is_(False),
            AutopostPost.for_date == d,
            AutopostPost.status.not_in(_LIVE_DAY_EXCLUDED),
        )
    )
    return live


@dataclass
class LookBuild:
    """Промежуточный итог сборки поста-образа до записи в базу: общий для образа дня и рубрики
    знака (D-184). `reason` не `None` — пост пишется как `failed` с этой причиной."""

    temps: dict[str, int | None]
    conds: dict[str, str]
    reason: str | None = None
    creative: AutopostCreativeTemplate | None = None
    members: LookMembersList | None = None
    outcome: stylist.StylistOutcome | None = None
    values: dict[str, str | None] = field(default_factory=dict)
    chosen: tuple[AutopostTextTemplate, str] | None = None
    photos: list[bytes] = field(default_factory=list)
    image_key: str | None = None
    #: Что дописать в `data` поста сверх `values`, `temps` и `stylist` (у рубрики — `zodiac`).
    extra_data: dict[str, Any] = field(default_factory=dict)


async def _load_photos(deps: Deps, members: LookMembersList) -> tuple[list[bytes], str | None]:
    """Фото вещей образа в порядке состава; нет фото у вещи — причина для `failed`."""
    photos: list[bytes] = []
    for _slot, prod in members:
        data = await _product_photo(deps, prod)
        if data is None:
            return photos, f"нет фото товара #{prod.id}"
        photos.append(data)
    return photos, None


async def _render_draft(deps: Deps, build: LookBuild, *, label: str) -> None:
    """Черновик с сырыми фото: на холсте они лежат автораскладкой, чтобы модератор видел образ;
    сцена не хранится (появится вместе с пэкшотами, §14.2). Любой сбой рендера — `failed`."""
    if build.reason is not None or build.creative is None or not build.members:
        return
    try:
        build.image_key, _scene_key = await render_look(
            deps.storage,
            build.creative,
            build.photos,
            build.values,
            members=[(int(p.id), slot.value) for slot, p in build.members],
            layout=None,
            post_id=None,
        )
    except Exception as e:  # noqa: BLE001 — любой сбой рендера = failed с причиной
        _log.warning("autopost: %s render failed: %s", label, type(e).__name__)
        build.reason = f"креатив не собрался ({type(e).__name__})"


async def _write_look_post(
    session: AsyncSession,
    deps: Deps,
    build: LookBuild,
    *,
    kind: AutopostKind,
    d: date,
    title: str,
    actor_id: int | None,
    actor_ip: str | None,
    sign: str | None = None,
    occasion: str | None = None,
    out_of_turn: bool = False,
    audit_reason: str | None = None,
) -> AutopostPost | None:
    """Снимок образа и пост одним коммитом. `None` — конфликт частичного индекса (второй запуск
    того же дня или знака): откат, файл креатива удаляется. §13.5: провайдер ответил — строка
    расхода пишется тем же коммитом, даже если ответ не прошёл проверку."""
    post_look = None
    if build.reason is None and build.members:
        post_look = PostLook(
            public_id=new_public_id(),
            for_date=d,
            temps=build.temps,
            members=[{"product_id": int(p.id), "slot": slot.value} for slot, p in build.members],
            title=title,
            sign=sign,
        )
        session.add(post_look)
        await session.flush()
    post_data: dict[str, Any] = {"values": build.values, "temps": build.temps}
    if build.outcome is not None:
        post_data["stylist"] = build.outcome.as_data()
    post_data.update(build.extra_data)
    ok = build.reason is None
    post = AutopostPost(
        kind=kind.value,
        status=AutopostStatus.DRAFT.value if ok else AutopostStatus.FAILED.value,
        text_template_id=build.chosen[0].id if build.chosen and ok else None,
        creative_template_id=build.creative.id if build.creative and ok else None,
        text=build.chosen[1] if build.chosen and ok else "",
        data=post_data,
        image_key=build.image_key,
        post_look_id=post_look.id if post_look else None,
        for_date=d,
        fail_reason=build.reason,
        out_of_turn=out_of_turn,
        sign=sign,
        occasion=occasion,
    )
    session.add(post)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        if build.image_key:
            await _delete_files(deps.storage, [build.image_key])
        return None
    if build.outcome is not None and build.outcome.usage is not None:
        # §13.5: провайдер ответил — счёт выставлен, даже если ответ не прошёл проверку.
        # Одним коммитом с постом (`ref_id` = пост); гонка двух запусков дня откатит и
        # строку — осознанный недосчёт, как у пэкшотов.
        session.add(
            FeatureUsage(
                feature=stylist.USAGE_FEATURE,
                user_id=None,
                calls=1,
                ref_id=post.id,
                input_tokens=build.outcome.usage.input_tokens,
                output_tokens=build.outcome.usage.output_tokens,
            )
        )
    if actor_id is not None or audit_reason is not None:
        _audit(
            session,
            AdminAuditAction.AUTOPOST_POST_GENERATE,
            post,
            actor_id,
            actor_ip,
            audit_reason,
        )
    await session.commit()
    return post


async def _notify_outcome(
    sm: async_sessionmaker[AsyncSession], deps: Deps, post: AutopostPost
) -> None:
    event = (
        ops_notify.OpsEvent.AUTOPOST_DRAFT
        if post.status == AutopostStatus.DRAFT.value
        else ops_notify.OpsEvent.AUTOPOST_FAILED
    )
    await _notify(sm, deps.redis, event, post)


async def generate_daily_look(
    sm: async_sessionmaker[AsyncSession],
    deps: Deps,
    s: Settings,
    *,
    now: datetime | None = None,
    actor_id: int | None = None,
    actor_ip: str | None = None,
    notify: bool = True,
    out_of_turn: bool = False,
) -> AutopostPost | None:
    """Черновик образа дня (§4.1). `None` — у дня уже есть живой пост (второй запуск ничего не
    делает). Не собралось — пост `failed` с причиной, видно в CRM.

    `out_of_turn` (§12.2) — внеочередной образ по кнопке модератора: собирается всегда, даже
    если образ дня уже есть; товары образов последних 14 дней (и сегодняшнего) не берёт, так
    что выходит другой образ."""
    now = now or _now()
    d = scheduling.msk_date(now)
    async with sm() as session:
        live = None if out_of_turn else await _live_daily(session, d)
        if live is not None:
            # «Собрать заново» поверх несобравшегося дня: такой пост без креатива — освобождаем
            # день (в отклонённые, с прежней причиной), иначе он держал бы день до полуночи.
            if (
                actor_id is not None
                and live.status == AutopostStatus.FAILED.value
                and not live.image_key
            ):
                live = await _locked(session, live.id)
                live.status = AutopostStatus.REJECTED.value
                live.fail_reason = f"пересобран: {live.fail_reason or ''}"[:300]
                _touch(live)
                await session.commit()
            else:
                return None

        temps, snaps, conds = await _weather3(deps, s)
        build = LookBuild(temps=temps, conds=conds)
        prev_text, prev_creative = await _last_template_ids(session, AutopostKind.DAILY_LOOK)
        # Образ дня воспроизводим от даты; внеочередной — нет: второй за день должен отличаться.
        seed = secrets.randbits(31) if out_of_turn else d.toordinal()
        rnd = _rnd(seed)
        if not snaps:
            build.reason = "нет погоды ни в одном из трёх городов"
        else:
            cond = conditions_from(_avg_snapshot(snaps))
            creatives = _shuffled_without(
                await _active_creatives(session, AutopostKind.DAILY_LOOK), prev_creative, rnd
            )
            if not creatives:
                build.reason = "нет активного шаблона креатива образа"
            pool, boxed = (
                await _look_pool(
                    session,
                    now,
                    excluded_connectors=parse_disabled(s.autopost_excluded_connectors),
                )
                if creatives
                else ({}, set())
            )
            # §17: тренды недели (флаг, выключатели, погода) и добор трендовых вещей в пул.
            # Сбой здесь образ не роняет: без трендов собирается как раньше.
            trends_block: dict[str, Any] | None = None
            if creatives:
                pool_before, boxed_before = dict(pool), set(boxed)
                try:
                    # Точка сохранения: ошибка SQL здесь не оставляет транзакцию образа прерванной
                    # (tester L2).
                    async with session.begin_nested():
                        trends_block = await fashion.trends_for_look(session, s, cond, now=now)
                        await _trend_pool_extra(
                            session,
                            now,
                            pool,
                            boxed,
                            fashion.in_entries(trends_block),
                            cond,
                            excluded_connectors=parse_disabled(s.autopost_excluded_connectors),
                        )
                except Exception as exc:  # noqa: BLE001 — мода не роняет образ дня
                    _log.warning("autopost: fashion trends failed %s", type(exc).__name__)
                    trends_block = None
                    pool.clear()
                    pool.update(pool_before)
                    boxed.clear()
                    boxed.update(boxed_before)
            rules = compose_by_rules(pool, boxed, creatives, cond, seed=seed) if creatives else None
            if creatives and rules is None:
                build.reason = "образ не собрался ни под один шаблон креатива"
            mood: str | None = None
            if rules is not None:
                build.creative = rules.creative
                build.members = rules.members
                # §13: стилист получает тот же пул (ступень), из которого собрался образ по
                # правилам, и то же `n`; его ответ проходит те же жёсткие правила. Не прошёл или
                # не ответил — остаётся образ по правилам, уже собранный выше, без настроения.
                try:
                    build.outcome = await _stylist_pick(
                        session,
                        deps,
                        s,
                        pool=rules.stage,
                        cond=cond,
                        n=len(rules.members),
                        snaps=snaps,
                        conds=conds,
                        temps=temps,
                        d=d,
                        trends=trends_block,
                    )
                except Exception as exc:  # noqa: BLE001 — стилист не роняет образ дня (M-1)
                    _log.warning("autopost: stylist raised %s, rules fallback", type(exc).__name__)
                    build.outcome = stylist.StylistOutcome(
                        s.autopost_stylist_model, False, stylist.REASON_EXCEPTION
                    )
                if build.outcome.ok and build.outcome.members:
                    build.members = list(build.outcome.members)
                    mood = build.outcome.mood
                words = [wording.product_word(p.title, p.category_key) for _s, p in build.members]
                build.values = look_values(temps, conds, words, d, mood=mood)
                build.chosen = _pick_text(
                    _shuffled_without(
                        await _active_text_templates(session, AutopostKind.DAILY_LOOK),
                        prev_text,
                        rnd,
                    ),
                    build.values,
                )
                if build.chosen is None:
                    build.reason = "нет подходящего шаблона текста"
                else:
                    build.photos, photo_reason = await _load_photos(deps, build.members)
                    if photo_reason is not None:
                        build.reason = photo_reason

        await _render_draft(deps, build, label="daily look")
        post = await _write_look_post(
            session,
            deps,
            build,
            kind=AutopostKind.DAILY_LOOK,
            d=d,
            title=f"Образ дня, {wording.date_text(d)}",
            actor_id=actor_id,
            actor_ip=actor_ip,
            out_of_turn=out_of_turn,
        )
        if post is None:
            return None
    if notify:
        await _notify_outcome(sm, deps, post)
    return post


async def _stylist_pick(
    session: AsyncSession,
    deps: Deps,
    s: Settings,
    *,
    pool: Pool,
    cond: Conditions,
    n: int,
    snaps: list[WeatherSnapshot],
    temps: dict[str, int | None],
    d: date,
    trends: dict[str, Any] | None = None,
    conds: Mapping[str, str] | None = None,
    sign: zodiac.Profile | None = None,
    scores: Mapping[int, float] | None = None,
    palette: Collection[int] | None = None,
) -> stylist.StylistOutcome:
    """§13: один вызов стилиста на образ. Признаки товаров и имена магазинов (чтобы вырезать их
    из названий) читаются здесь; сам запрос — в `stylist.pick_look`. §17: сезонный гайд из CRM
    (всегда, если есть), блок `trends` недели и акценты последних образов (когда тренды есть).
    D-184: у рубрики (`sign`) — блок знака, скор вещей и порог hero; трендов у рубрики нет."""
    features, store_names = await stylist.load_context(session, pool)
    weather = stylist.Weather.build(
        day=d,
        temps=temps,
        conditions=conds if conds is not None else [x.condition for x in snaps],
        c=cond,
    )
    return await stylist.pick_look(
        deps.redis,
        s,
        pool=pool,
        c=cond,
        n=n,
        weather=weather,
        features=features,
        store_names=store_names,
        recent_moods=await _recent_moods(session),
        trends=trends,
        recent_accents=await fashion.recent_accents(session) if trends else (),
        guide=await fashion.active_guide_text(session),
        zodiac=stylist.zodiac_block(sign) if sign is not None else None,
        zodiac_scores=scores if sign is not None else None,
        hero_min=zodiac.THRESHOLDS.strong if sign is not None else None,
        zodiac_palette=palette if sign is not None else None,
    )


async def _recent_moods(session: AsyncSession) -> list[str]:
    """Фразы настроения последних образов (образ дня, внеочередные и рубрика знака, любой статус)
    — модели, чтобы не повторялась (владелец 08.10: «один и тот же mood»). Свежие первыми, без
    дублей."""
    rows = await session.scalars(
        select(AutopostPost.data)
        .where(AutopostPost.kind.in_(sorted(LOOK_KINDS)))
        .order_by(AutopostPost.id.desc())
        .limit(stylist.RECENT_MOODS_MAX * 3)
    )
    out: list[str] = []
    for data in rows:
        mood = ((data or {}).get("values") or {}).get("mood")
        if isinstance(mood, str) and mood and mood not in out:
            out.append(mood)
        if len(out) >= stylist.RECENT_MOODS_MAX:
            break
    return out


async def recent_notes(session: AsyncSession) -> list[str]:
    """Подписи к вещам последних образов (`data.stylist.notes`, образ дня и рубрика) — стилисту,
    чтобы не писал каждый день «стёганое тепло с мехом» (владелец 10.10). Свежие первыми, без
    дублей."""
    rows = await session.scalars(
        select(AutopostPost.data)
        .where(AutopostPost.kind.in_(sorted(LOOK_KINDS)))
        .order_by(AutopostPost.id.desc())
        .limit(stylist.RECENT_NOTES_POSTS)
    )
    out: list[str] = []
    for data in rows:
        notes = ((data or {}).get("stylist") or {}).get("notes")
        if not isinstance(notes, dict):
            continue
        for text in notes.values():
            if isinstance(text, str) and text and text not in out:
                out.append(text)
    return out[: stylist.RECENT_NOTES_MAX]


# ── генерация: рубрика знака зодиака (D-184, §18.4) ──────────────────────────────────────────


def _zodiac_match_sql(p: zodiac.Profile) -> ColumnElement[bool]:
    """SQL-предфильтр добора: у товара есть хоть один код профиля знака по любой оси (цвет,
    вид материала, стиль, принт кроме однотонного, форма). Точный скор считается в Python."""
    pairs: list[tuple[str, str]] = []
    pairs += [(fashion_vocab.AXIS_COLOR, c) for c in sorted(p.colors)]
    pairs += [(fashion_vocab.AXIS_MATERIAL, m) for m in sorted(p.materials)]
    pairs += [(fashion_vocab.AXIS_STYLE, st) for st in sorted(p.styles)]
    pairs += [(fashion_vocab.AXIS_PRINT, pr) for pr in sorted(p.prints) if pr != zodiac.SOLID]
    for shape in sorted(p.shapes):
        for axis in (
            fashion_vocab.AXIS_FIT,
            fashion_vocab.AXIS_SILHOUETTE,
            fashion_vocab.AXIS_LENGTH,
        ):
            if fashion_vocab.valid(axis, shape):
                pairs.append((axis, shape))
    return or_(*(fashion_vocab.matches_sql(axis, value) for axis, value in pairs))


def _zodiac_rank_sql(p: zodiac.Profile) -> ColumnElement[Any]:
    """Грубый скор под знак в SQL для ПОРЯДКА окна добора (точный считает `zodiac.score` в
    Python): стиль 0.5, вид материала 0.3, цвет 0.2, по одному совпадению на ось. Без него окно
    `ZODIAC_PER_GROUP * 6` по популярности заполняли вещи с одним совпадением по цвету (чёрное
    есть у каждого магазина), а сильные по стилю и материалу в него не попадали вовсе (прогон на
    деве 16.10: у Скорпиона 0 сильных верхов при размеченных)."""

    def any_of(axis: str, values: Iterable[str]) -> ColumnElement[bool]:
        conds = [fashion_vocab.matches_sql(axis, v) for v in sorted(values)]
        return or_(*conds) if conds else sa_false()

    weighted = (
        (0.5, fashion_vocab.AXIS_STYLE, p.styles),
        (0.3, fashion_vocab.AXIS_MATERIAL, p.materials),
        (0.2, fashion_vocab.AXIS_COLOR, p.colors),
    )
    total: ColumnElement[Any] = literal(0.0)
    for weight, axis, values in weighted:
        total = total + case((any_of(axis, values), literal(weight)), else_=literal(0.0))
    return total


async def _zodiac_pool_extra(
    session: AsyncSession,
    now: datetime,
    pool: Pool,
    boxed: set[int],
    p: zodiac.Profile,
    cond: Conditions | None,
    *,
    excluded_connectors: frozenset[str] = frozenset(),
) -> int:
    """§18.4 п.2: добор в пул под знак. В каждую группу до `ZODIAC_PER_GROUP` вещей с лучшим
    скором под знак: SQL-предфильтр по кодам профиля, скор в Python, те же фильтры, что у пула
    (видимость, наличие, превью, карантин 14 дней, исключённые магазины, сезон). Вещи с кодом из
    `avoid` не добираются. Уже попавшие в пул не дублируются. Пишет в `pool`/`boxed` на месте,
    возвращает число добавленных."""
    recent, favs, excluded = await _pool_filters(session, now, excluded_connectors)
    match = _zodiac_match_sql(p)
    added = 0
    for group in LOOK_GROUPS:
        rows = await session.execute(
            select(ShopProduct, ShopProductFeatures)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .join(ShopProductFeatures, ShopProductFeatures.product_id == ShopProduct.id)
            .outerjoin(favs, favs.c.product_id == ShopProduct.id)
            .where(
                Category.group_key == group,
                *shop_service._visible_where("main"),
                ShopProduct.id.not_in(list(recent | set(pool)) or [0]),
                match,
                *excluded,
            )
            # Сначала сильные по стилю и материалу, внутри одного грубого скора — популярные.
            .order_by(
                _zodiac_rank_sql(p).desc(),
                func.coalesce(favs.c.n, 0).desc(),
                ShopProduct.first_seen_at.desc(),
                ShopProduct.id.desc(),
            )
            .limit(ZODIAC_PER_GROUP * 6)
        )
        scored: list[tuple[float, int, ShopProduct]] = []
        for order, (prod, feat) in enumerate(rows.all()):
            if _preview_entry(prod) is None or not season_ok(prod.category_key, cond):
                continue
            if zodiac.excluded(feat, p):
                continue
            scored.append((-zodiac.score(feat, p), order, prod))
        scored.sort(key=lambda t: (t[0], t[1]))
        for _neg, _order, prod in scored[:ZODIAC_PER_GROUP]:
            pool[int(prod.id)] = (prod, group)
            if has_box(prod):
                boxed.add(int(prod.id))
            added += 1
    return added


def zodiac_top_half(pool: Pool, scores: Mapping[int, float]) -> Pool:
    """§18.4 п.4: верхняя половина каждой группы по скору под знак (не меньше одной вещи)."""
    by_group: dict[str, list[int]] = {}
    for pid, (_prod, group) in pool.items():
        by_group.setdefault(group, []).append(pid)
    keep: set[int] = set()
    for ids in by_group.values():
        ids.sort(key=lambda pid: (-scores.get(pid, 0.0), pid))
        keep.update(ids[: max(1, (len(ids) + 1) // 2)])
    return {pid: v for pid, v in pool.items() if pid in keep}


def _stage_containing(pool: Pool, boxed: set[int], members: LookMembersList) -> Pool:
    """Ступень пула (§12.4), в которой есть все вещи образа по правилам: её получает стилист
    рубрики, как у образа дня. Нет такой — весь пул."""
    ids = {int(p.id) for _s, p in members}
    for stage in look_stages(pool, boxed):
        if ids <= set(stage):
            return stage
    return pool


def _best_member(
    members: LookMembersList, scores: Mapping[int, float], *, within: Collection[int] | None = None
) -> int:
    """Вещь образа с максимальным скором; `within` — только среди этих id (вещи в цвете знака)."""
    ids = [int(p.id) for _s, p in members if within is None or int(p.id) in within]
    return max(
        ids or [int(p.id) for _s, p in members], key=lambda pid: (scores.get(pid, 0.0), -pid)
    )


async def _zodiac_live(session: AsyncSession, sign: str) -> AutopostPost | None:
    live: AutopostPost | None = await session.scalar(
        select(AutopostPost)
        .where(
            AutopostPost.kind == AutopostKind.ZODIAC_LOOK.value,
            AutopostPost.sign == sign,
            AutopostPost.status.in_(_ZODIAC_LIVE),
        )
        .order_by(AutopostPost.id.desc())
        .limit(1)
    )
    return live


async def generate_zodiac_look(
    sm: async_sessionmaker[AsyncSession],
    deps: Deps,
    s: Settings,
    *,
    sign: str,
    occasion: str,
    now: datetime | None = None,
    actor_id: int | None = None,
    actor_ip: str | None = None,
    notify: bool = True,
) -> AutopostPost | None:
    """Черновик поста рубрики «образ для знака» (§18.4). `None` — у знака уже есть живой пост
    (черновик, одобренный, уходящий) или день уже занят автоматическим постом (конфликт индекса
    `uq_autopost_posts_zodiac_day`). Не собралось — пост `failed` с причиной, видно в CRM; без
    hero-вещи (скор под знак не ниже порога) пост не собирается (PM 21)."""
    profile = zodiac.require(sign)
    if occasion not in (OCCASION_SEASON, OCCASION_WEEKLY, OCCASION_MANUAL):
        raise ValueError(f"неизвестный повод {occasion!r}")
    now = now or _now()
    d = scheduling.msk_date(now)
    async with sm() as session:
        if await _zodiac_live(session, profile.key) is not None:
            return None
        temps, snaps, conds = await _weather3(deps, s)
        build = LookBuild(temps=temps, conds=conds)
        prev_text, prev_creative = await _last_template_ids(session, AutopostKind.ZODIAC_LOOK)
        # Воспроизводимо от даты и знака (карантин 14 дней всё равно уводит пересборку от
        # отклонённого состава).
        seed = d.toordinal() * 13 + profile.index
        rnd = _rnd(seed)
        hero: tuple[int, str] | None = None
        scores: dict[int, float] = {}
        if not snaps:
            build.reason = "нет погоды ни в одном из трёх городов"
        else:
            cond = conditions_from(_avg_snapshot(snaps))
            creatives = _shuffled_without(
                await _active_creatives(session, AutopostKind.ZODIAC_LOOK), prev_creative, rnd
            )
            if not creatives:
                build.reason = "нет активного шаблона креатива рубрики"
            else:
                excluded = parse_disabled(s.autopost_excluded_connectors)
                pool, boxed = await _look_pool(session, now, excluded_connectors=excluded)
                await _zodiac_pool_extra(
                    session, now, pool, boxed, profile, cond, excluded_connectors=excluded
                )
                features, _names = await stylist.load_context(session, pool)
                # §18.1: исключения знака — жёсткий фильтр с порогом на группу.
                dropped = zodiac.apply_exclusions(
                    {pid: group for pid, (_p, group) in pool.items()}, features, profile
                )
                for pid in dropped:
                    pool.pop(pid, None)
                    boxed.discard(pid)
                scores = {pid: zodiac.score(features.get(pid), profile) for pid in pool}
                # Владелец 16.10: подпись называет цвета знака, поэтому hero обязана быть в одном
                # из них (`in_palette`), иначе пост «перечисляет цвета, но не включает их в образ».
                palette_ids = {pid for pid in pool if zodiac.in_palette(features.get(pid), profile)}

                def has_hero(members: LookMembersList) -> bool:
                    return any(
                        int(p.id) in palette_ids and zodiac.is_strong(scores.get(int(p.id), 0.0))
                        for _s, p in members
                    )

                # §18.4 п.4: запасной путь по правилам на верхней половине пула по скору, с
                # hero. Верхняя половина может не собраться из-за правила «одна вещь из
                # магазина» (сильные вещи часто из одного-двух магазинов), тогда hero ищется на
                # всём пуле: образу нужна одна сильная вещь, а не все. Нет и так — образ без
                # hero только ради креатива и `n` для стилиста.
                rules = compose_by_rules(
                    zodiac_top_half(pool, scores),
                    boxed,
                    creatives,
                    cond,
                    seed=seed,
                    accept=has_hero,
                ) or compose_by_rules(pool, boxed, creatives, cond, seed=seed, accept=has_hero)
                base = rules or compose_by_rules(pool, boxed, creatives, cond, seed=seed)
                if base is None:
                    build.reason = "образ не собрался ни под один шаблон креатива"
                else:
                    build.creative = base.creative
                    mood: str | None = None
                    try:
                        build.outcome = await _stylist_pick(
                            session,
                            deps,
                            s,
                            pool=_stage_containing(pool, boxed, base.members),
                            cond=cond,
                            n=len(base.members),
                            snaps=snaps,
                            conds=conds,
                            temps=temps,
                            d=d,
                            sign=profile,
                            scores=scores,
                            palette=palette_ids,
                        )
                    except Exception as exc:  # noqa: BLE001 — стилист не роняет пост (M-1)
                        _log.warning(
                            "autopost: zodiac stylist raised %s, rules fallback", type(exc).__name__
                        )
                        build.outcome = stylist.StylistOutcome(
                            s.autopost_stylist_model, False, stylist.REASON_EXCEPTION
                        )
                    if (
                        build.outcome.ok
                        and build.outcome.members
                        and build.outcome.hero_id is not None
                        and build.outcome.hero_source is not None
                    ):
                        build.members = list(build.outcome.members)
                        mood = build.outcome.mood
                        hero = (build.outcome.hero_id, build.outcome.hero_source)
                    elif rules is not None:
                        build.members = rules.members
                        hero = (
                            _best_member(rules.members, scores, within=palette_ids),
                            stylist.HERO_RULES,
                        )
                    elif not palette_ids:
                        build.reason = "нет вещей в цветах знака"
                    else:
                        build.reason = "нет вещи, по которой узнаётся знак"
                    if build.reason is None and build.members:
                        words = [
                            wording.product_word(p.title, p.category_key) for _s, p in build.members
                        ]
                        build.values = look_values(temps, conds, words, d, mood=mood, sign=profile)
                        templates = zodiac_templates_for(
                            _shuffled_without(
                                await _active_text_templates(session, AutopostKind.ZODIAC_LOOK),
                                prev_text,
                                rnd,
                            ),
                            occasion,
                        )
                        build.chosen = _pick_text(templates, build.values, AutopostKind.ZODIAC_LOOK)
                        if build.chosen is None:
                            build.reason = "нет подходящего шаблона текста"
                        else:
                            build.photos, photo_reason = await _load_photos(deps, build.members)
                            if photo_reason is not None:
                                build.reason = photo_reason
        # §18.4 п.7: `data.zodiac` без ПД: знак, повод, hero и скоры вещей образа.
        build.extra_data["zodiac"] = {
            "sign": profile.key,
            "occasion": occasion,
            "hero_id": hero[0] if hero else None,
            "hero_source": hero[1] if hero else None,
            "scores": {
                str(int(p.id)): scores.get(int(p.id), 0.0) for _s, p in (build.members or [])
            },
        }
        await _render_draft(deps, build, label="zodiac look")
        post = await _write_look_post(
            session,
            deps,
            build,
            kind=AutopostKind.ZODIAC_LOOK,
            d=d,
            title=f"{profile.rubric}, {wording.date_text(d)}",
            actor_id=actor_id,
            actor_ip=actor_ip,
            sign=profile.key,
            occasion=occasion,
            audit_reason=f"zodiac:{profile.key}:{occasion}",
        )
        if post is None:
            return None
    if notify:
        await _notify_outcome(sm, deps, post)
    return post


ZodiacDraftHook = Callable[[AutopostPost], Awaitable[None]]


async def _zodiac_day_taken(session: AsyncSession, d: date) -> bool:
    n = await session.scalar(
        select(func.count(AutopostPost.id)).where(
            AutopostPost.kind == AutopostKind.ZODIAC_LOOK.value,
            AutopostPost.for_date == d,
            AutopostPost.status.not_in(_LIVE_DAY_EXCLUDED),
        )
    )
    return bool(n)


async def _zodiac_live_signs(session: AsyncSession) -> set[str]:
    rows = await session.scalars(
        select(AutopostPost.sign).where(
            AutopostPost.kind == AutopostKind.ZODIAC_LOOK.value,
            AutopostPost.status.in_(_ZODIAC_LIVE),
        )
    )
    return {str(x) for x in rows if x}


async def _zodiac_last_dates(session: AsyncSession) -> dict[str, date]:
    """Знак → дата последнего поста рубрики не `rejected`/`expired` (для ротации «знака дня»)."""
    rows = await session.execute(
        select(AutopostPost.sign, func.max(AutopostPost.for_date))
        .where(
            AutopostPost.kind == AutopostKind.ZODIAC_LOOK.value,
            AutopostPost.status.not_in(_LIVE_DAY_EXCLUDED),
            AutopostPost.for_date.is_not(None),
        )
        .group_by(AutopostPost.sign)
    )
    return {str(sign): last for sign, last in rows.all() if sign and last}


def pick_weekly_sign(
    season: zodiac.Profile, live: set[str], last: Mapping[str, date]
) -> zodiac.Profile | None:
    """§18.5 п.3: «знак дня» — из знаков без живого поста минимум по ключу (дата последнего
    поста или «никогда», затем шаги вперёд по кругу от сезонного знака). Детерминированно."""
    free = [p for p in zodiac.profiles() if p.key not in live]
    if not free:
        return None
    return min(free, key=lambda p: (last.get(p.key, date.min), zodiac.ring_distance(season, p)))


async def generate_zodiac_auto(
    sm: async_sessionmaker[AsyncSession],
    deps: Deps,
    s: Settings,
    *,
    now: datetime | None = None,
    on_draft: ZodiacDraftHook | None = None,
) -> str:
    """Крон рубрики (§18.5), дата по Москве. Исход строкой: `disabled` (флаг рубрики), `covered`
    (день уже занят постом рубрики, у сезонного знака живой пост или конфликт индекса), `season`
    (создан сезонный пост), `weekly` (создан «знак дня»), `skip` (не день рубрики или все знаки
    заняты). `on_draft` зовётся с созданным черновиком (воркер ставит картинку GPT)."""
    if not s.autopost_zodiac_enabled:
        return "disabled"
    now = now or _now()
    d = scheduling.msk_date(now)
    async with sm() as session:
        if await _zodiac_day_taken(session, d):
            return "covered"
        live = await _zodiac_live_signs(session)
        last = await _zodiac_last_dates(session)
    season = zodiac.sign_for(d)
    start, _end = zodiac.season_bounds(d)
    if start == d:
        if season.key in live:
            return "covered"
        post = await generate_zodiac_look(
            sm, deps, s, sign=season.key, occasion=OCCASION_SEASON, now=now
        )
        outcome = OCCASION_SEASON
    elif d.isoweekday() in s.autopost_zodiac_weekday_list:
        pick = pick_weekly_sign(season, live, last)
        if pick is None:
            return "skip"
        post = await generate_zodiac_look(
            sm, deps, s, sign=pick.key, occasion=OCCASION_WEEKLY, now=now
        )
        outcome = OCCASION_WEEKLY
    else:
        return "skip"
    if post is None:
        return "covered"
    if on_draft is not None and post.status == AutopostStatus.DRAFT.value:
        await on_draft(post)
    return outcome


def next_zodiac_auto_date(
    today: date, weekdays: Sequence[int], *, today_taken: bool, horizon_days: int = 400
) -> date | None:
    """Ближайший день, когда крон рубрики что-то соберёт: смена знака или день недели из
    настройки. Сегодня учитывается, только если день ещё не занят."""
    for i in range(horizon_days):
        d = today + timedelta(days=i)
        if i == 0 and today_taken:
            continue
        if zodiac.season_bounds(d)[0] == d or d.isoweekday() in weekdays:
            return d
    return None


# ── покрытие знаков и страница «Звёзды» в CRM (§18.8) ────────────────────────────────────────

#: Пороги вердикта покрытия (BA): сильных вещей в группе для `ok` / `thin`.
COVERAGE_OK = {"TOPS": 6, "BOTTOMS": 6, "FOOTWEAR": 6, "OUTERWEAR": 2, "DRESSES": 4}
COVERAGE_THIN = {"TOPS": 4, "BOTTOMS": 4, "FOOTWEAR": 4, "OUTERWEAR": 1, "DRESSES": 2}
COVERAGE_TAGGED_OK = 0.7
COVERAGE_CONNECTORS_OK = 3
COVERAGE_HERO_OK = 2
COVERAGE_HERO_THIN = 1
_GROUP_GEN = {
    "TOPS": "верха",
    "BOTTOMS": "низа",
    "DRESSES": "платьев",
    "OUTERWEAR": "верхней одежды",
    "FOOTWEAR": "обуви",
}


def zodiac_verdict(
    groups: Mapping[str, Mapping[str, int]],
    tagged_share: float,
    hero_candidates: int,
    connectors: int,
    *,
    cold: bool,
) -> tuple[str, list[str]]:
    """`ok` | `thin` | `none` по порогам §18.8 и заметки по-русски («мало обуви», «не размечено
    40%»). Верхняя одежда требуется только в холод («ощущается как» ≤ 12° хоть в одном городе);
    платья заменяются парой верх + низ."""

    def strong(group: str) -> int:
        return int(groups.get(group, {}).get("strong", 0))

    def level(mins: Mapping[str, int], hero_min: int, *, strict: bool) -> bool:
        core = all(strong(g) >= mins[g] for g in ("TOPS", "BOTTOMS", "FOOTWEAR"))
        outer = not cold or strong("OUTERWEAR") >= mins["OUTERWEAR"]
        dresses = strong("DRESSES") >= mins["DRESSES"] or (
            strong("TOPS") >= mins["TOPS"] and strong("BOTTOMS") >= mins["BOTTOMS"]
        )
        extra = (
            tagged_share >= COVERAGE_TAGGED_OK and connectors >= COVERAGE_CONNECTORS_OK
            if strict
            else True
        )
        return core and outer and dresses and hero_candidates >= hero_min and extra

    notes: list[str] = []
    for group in ("TOPS", "BOTTOMS", "FOOTWEAR"):
        if strong(group) < COVERAGE_OK[group]:
            notes.append(("нет " if strong(group) == 0 else "мало ") + _GROUP_GEN[group])
    if cold and strong("OUTERWEAR") < COVERAGE_OK["OUTERWEAR"]:
        notes.append(("нет " if strong("OUTERWEAR") == 0 else "мало ") + _GROUP_GEN["OUTERWEAR"])
    if strong("DRESSES") < COVERAGE_OK["DRESSES"] and not (
        strong("TOPS") >= COVERAGE_OK["TOPS"] and strong("BOTTOMS") >= COVERAGE_OK["BOTTOMS"]
    ):
        notes.append(("нет " if strong("DRESSES") == 0 else "мало ") + _GROUP_GEN["DRESSES"])
    if tagged_share < COVERAGE_TAGGED_OK:
        notes.append(f"не размечено {round((1 - tagged_share) * 100)}%")
    if connectors < COVERAGE_CONNECTORS_OK:
        notes.append("мало магазинов")
    if hero_candidates < COVERAGE_HERO_OK:
        notes.append("нет hero-вещи" if hero_candidates == 0 else "одна hero-вещь")
    if level(COVERAGE_OK, COVERAGE_HERO_OK, strict=True):
        return "ok", notes
    if level(COVERAGE_THIN, COVERAGE_HERO_THIN, strict=False):
        return "thin", notes
    return "none", notes


async def zodiac_coverage(
    session: AsyncSession, deps: Deps, s: Settings, *, now: datetime | None = None
) -> dict[str, dict[str, Any]]:
    """Покрытие каталога по знакам (§18.8): сильные вещи (скор ≥ порога) по группам в пуле 18.4
    без стилиста, доля размеченных в пуле, кандидаты в hero, магазины сильных вещей и вердикт.
    Погода дня, если есть, иначе без сезонного фильтра. Ключ — знак."""
    now = now or _now()
    temps, snaps, _conds = await _weather3(deps, s)
    cond = conditions_from(_avg_snapshot(snaps)) if snaps else None
    cold = any(t is not None and t <= ZODIAC_COLD_FEELS_C for t in temps.values())
    excluded = parse_disabled(s.autopost_excluded_connectors)
    base_pool, base_boxed = await _look_pool(session, now, excluded_connectors=excluded)
    connector_by_store: dict[int, str] = {}
    out: dict[str, dict[str, Any]] = {}
    for prof in zodiac.profiles():
        pool: Pool = dict(base_pool)
        boxed = set(base_boxed)
        await _zodiac_pool_extra(
            session, now, pool, boxed, prof, cond, excluded_connectors=excluded
        )
        pool = {pid: v for pid, v in pool.items() if season_ok(v[0].category_key, cond)}
        features, _names = await stylist.load_context(session, pool)
        dropped = zodiac.apply_exclusions(
            {pid: group for pid, (_p, group) in pool.items()}, features, prof
        )
        tagged = [pid for pid in pool if pid in features]
        kept = [pid for pid in tagged if pid not in dropped]
        scores = {pid: zodiac.score(features[pid], prof) for pid in kept}
        groups: dict[str, dict[str, int]] = {g: {"strong": 0, "total": 0} for g in LOOK_GROUPS}
        for _pid, (_prod, group) in pool.items():
            groups[group]["total"] += 1
        strong_ids = [pid for pid in kept if zodiac.is_strong(scores[pid])]
        for pid in strong_ids:
            groups[pool[pid][1]]["strong"] += 1
        # Кандидат в hero — сильная по скору И в фирменном цвете знака (владелец 16.10).
        palette_ids = [pid for pid in kept if zodiac.in_palette(features[pid], prof)]
        hero_candidates = sum(1 for pid in palette_ids if zodiac.is_hero(scores[pid]))
        store_ids = {int(pool[pid][0].store_id) for pid in strong_ids}
        missing = sorted(store_ids - set(connector_by_store))
        if missing:
            rows = await session.execute(
                select(ShopStore.id, ShopStore.connector_key).where(ShopStore.id.in_(missing))
            )
            connector_by_store.update({int(sid): str(key) for sid, key in rows.all()})
        connectors = len({connector_by_store.get(sid, str(sid)) for sid in store_ids})
        total = len(pool)
        tagged_share = round(len(tagged) / total, 2) if total else 0.0
        verdict, notes = zodiac_verdict(
            groups, tagged_share, hero_candidates, connectors, cold=cold
        )
        if not palette_ids:
            notes = ["нет вещей в цветах знака", *notes]
        out[prof.key] = {
            "groups": groups,
            "tagged_share": tagged_share,
            "hero_candidates": hero_candidates,
            "connectors": connectors,
            "verdict": verdict,
            "notes": notes,
        }
    return out


async def zodiac_coverage_cached(
    session: AsyncSession, deps: Deps, s: Settings, *, now: datetime | None = None
) -> dict[str, dict[str, Any]]:
    """Покрытие из Valkey (`ZODIAC_COVERAGE_KEY`, 5 минут), иначе считается и кладётся. Valkey
    недоступен — считается без кэша: страница CRM важнее кэша."""
    try:
        raw = await deps.redis.get(ZODIAC_COVERAGE_KEY)
    except Exception:  # noqa: BLE001 — Valkey лёг: считаем без кэша
        raw = None
    if raw:
        try:
            cached = json.loads(raw)
            if isinstance(cached, dict) and set(cached) == set(_BY_SIGN):
                # Security L-2 (16.10): кривая запись в кэше не должна давать 500 до конца TTL,
                # поэтому форма проверяется здесь, а не при сборке страницы; не прошла — пересчёт.
                for entry in cached.values():
                    schemas.ZodiacCoverageOut.model_validate(entry)
                return cast(dict[str, dict[str, Any]], cached)
        except (ValueError, ValidationError):
            _log.warning("autopost zodiac: coverage cache unreadable, recomputing")
    fresh = await zodiac_coverage(session, deps, s, now=now)
    try:
        await deps.redis.set(ZODIAC_COVERAGE_KEY, json.dumps(fresh), ex=ZODIAC_COVERAGE_TTL_SEC)
    except Exception:  # noqa: BLE001
        _log.warning("autopost zodiac: coverage cache write failed")
    return fresh


_BY_SIGN = {p.key: p for p in zodiac.profiles()}


def _post_ref(p: AutopostPost) -> schemas.ZodiacPostRef:
    return schemas.ZodiacPostRef(
        id=p.id,
        status=cast(schemas.StatusLit, p.status),
        for_date=p.for_date,
        published_at=p.published_at,
        occasion=p.occasion,
        fail_reason=p.fail_reason,
    )


async def zodiac_page(
    session: AsyncSession, deps: Deps, s: Settings, *, now: datetime | None = None
) -> schemas.ZodiacPageOut:
    """`GET /admin/autopost/zodiac` (§18.8): сегодня, сезон и следующий знак, расписание,
    12 карточек с покрытием (кэш), живым и последним постом."""
    now = now or _now()
    today = scheduling.msk_date(now)
    season = zodiac.sign_for(today)
    start, end = zodiac.season_bounds(today)
    nxt, nxt_start = zodiac.next_change(today)
    coverage = await zodiac_coverage_cached(session, deps, s, now=now)
    posts = list(
        await session.scalars(
            select(AutopostPost)
            .where(AutopostPost.kind == AutopostKind.ZODIAC_LOOK.value)
            .order_by(AutopostPost.id.desc())
        )
    )
    live: dict[str, AutopostPost] = {}
    last: dict[str, AutopostPost] = {}
    totals: dict[str, int] = {}
    for p in posts:
        key = p.sign or ""
        totals[key] = totals.get(key, 0) + 1
        if key not in last:
            last[key] = p
        if p.status in _ZODIAC_LIVE and key not in live:
            live[key] = p
    weekdays = s.autopost_zodiac_weekday_list
    enabled = bool(s.autopost_zodiac_enabled and s.autopost_enabled)
    next_auto = (
        next_zodiac_auto_date(today, weekdays, today_taken=await _zodiac_day_taken(session, today))
        if enabled
        else None
    )
    signs: list[schemas.ZodiacSignOut] = []
    for prof in zodiac.profiles():
        cov = coverage.get(prof.key) or {}
        signs.append(
            schemas.ZodiacSignOut(
                key=prof.key,
                name=prof.name,
                name_gen=prof.name_gen,
                name_dat=prof.name_dat,
                glyph=prof.glyph,
                starts=prof.starts_text,
                ends=prof.ends_text,
                dates_text=zodiac.dates_text(prof),
                archetype=prof.archetype,
                palette=list(prof.palette),
                words=schemas.ZodiacWordsOut(
                    colors=prof.words.colors,
                    materials=prof.words.materials,
                    style=prof.words.style,
                    avoid=prof.words.avoid,
                ),
                hero_rule=prof.hero_rule,
                is_season=prof.key == season.key,
                coverage=schemas.ZodiacCoverageOut.model_validate(cov)
                if cov
                else schemas.ZodiacCoverageOut(),
                live_post=_post_ref(live[prof.key]) if prof.key in live else None,
                last_post=_post_ref(last[prof.key]) if prof.key in last else None,
                posts_total=totals.get(prof.key, 0),
            )
        )
    return schemas.ZodiacPageOut(
        today=today,
        season=schemas.ZodiacSeasonOut(
            key=season.key, name=season.name, glyph=season.glyph, starts=start, ends=end
        ),
        next=schemas.ZodiacNextOut(key=nxt.key, name=nxt.name, glyph=nxt.glyph, starts=nxt_start),
        schedule=schemas.ZodiacScheduleOut(
            enabled=s.autopost_zodiac_enabled,
            autopost_enabled=s.autopost_enabled,
            weekdays=weekdays,
            next_auto=next_auto,
        ),
        signs=signs,
    )


async def regenerate_daily_look_members(
    session: AsyncSession, deps: Deps, pl: PostLook, packshots: dict[str, Any] | None = None
) -> tuple[list[bytes], bool]:
    """Фото вещей образа для перерисовки креатива и «все ли — пэкшоты». Готовый пэкшот вещи
    берётся вместо фото магазина (§12.1: «вернуть сырое фото нельзя»)."""
    ids = [int(m["product_id"]) for m in pl.members]
    prods = {
        p.id: p for p in await session.scalars(select(ShopProduct).where(ShopProduct.id.in_(ids)))
    }
    now = _now()
    photos: list[bytes] = []
    all_packshots = bool(ids)
    for pid in ids:
        ps = packshot_state.member(packshots, pid, now)
        if ps.status == packshot_state.DONE and ps.key:
            try:
                photos.append(await deps.storage.get(ps.key))
                continue
            except Exception:  # noqa: BLE001 — файл пропал: дальше фото магазина
                _log.warning("autopost: packshot file missing for product #%s", pid)
        all_packshots = False
        prod = prods.get(pid)
        data = await _product_photo(deps, prod) if prod is not None else None
        if data is None:
            raise AppError(
                "autopost_photo_missing", f"Нет фото товара #{pid}, собрать заново нельзя.", 409
            )
        photos.append(data)
    return photos, all_packshots


# ── генерация: сделки Даром (§4.2) ─────────────────────────────────────────────────────────────


def deal_values(
    *, city: str, category_key: str | None, activated_at: datetime | None, settled_at: datetime
) -> dict[str, str | None]:
    """Значения плейсхолдеров сделки — ТОЛЬКО ключи реестра `deal_done` (белый список)."""
    days = None
    if activated_at is not None:
        days = (scheduling.msk_date(settled_at) - scheduling.msk_date(activated_at)).days
    return {
        "city": city,
        "city_in": wording.city_in(city),
        "city_from": wording.city_from(city),
        "category": wording.category_singular(category_key),
        "days_text": wording.days_text(days),
    }


def eligible_deals_query(now: datetime, s: Settings) -> Any:
    """Сделки, о которых можно написать (§4.2), новые первыми. Условия — все сразу:

    - `COMPLETED`, спора по пути не было (`disputed_at` пуст);
    - «Я забрала» — сразу; автозачёт — только когда закрылось окно пост-спора (D-59) и его не
      открывали; закрытая админом — мимо;
    - ни у одной стороны нет бана и удаления;
    - с передачи не больше 6 дней, фото на месте;
    (удаление и бан перепроверяются ещё раз в транзакции, которая пишет черновик);
    - город отдающей из списка 31;
    - сделку ещё не постили (и не отклоняли), у отдающей не было поста о сделке 7 дней.
    """
    giver = User.__table__.alias("giver")
    receiver = User.__table__.alias("receiver")
    window_closed = now - timedelta(hours=s.post_dispute_window_hours)
    giver_recent = (
        select(Deal.giver_id)
        .join(AutopostPost, AutopostPost.deal_id == Deal.id)
        .where(AutopostPost.created_at >= now - timedelta(days=GIVER_COOLDOWN_DAYS))
    )
    return (
        select(Deal, Item, Category.key, giver.c.city)
        .join(Item, Item.id == Deal.item_id)
        .join(Category, Category.id == Item.category_id)
        .join(giver, giver.c.id == Deal.giver_id)
        .join(receiver, receiver.c.id == Deal.receiver_id)
        .where(
            Deal.status == DealStatus.COMPLETED,
            Deal.disputed_at.is_(None),
            Deal.post_dispute_opened_at.is_(None),
            Deal.settled_at.is_not(None),
            Deal.settled_at >= now - timedelta(days=DEAL_MAX_AGE_DAYS),
            or_(
                Deal.settled_by == DealSettledBy.RECEIVER,
                and_(Deal.settled_by == DealSettledBy.AUTO, Deal.settled_at <= window_closed),
            ),
            giver.c.deleted_at.is_(None),
            receiver.c.deleted_at.is_(None),
            or_(giver.c.banned_until.is_(None), giver.c.banned_until <= now),
            or_(receiver.c.banned_until.is_(None), receiver.c.banned_until <= now),
            giver.c.city.in_(list(wording.CITY_FORMS)),
            func.cardinality(Item.photos) > 0,
            ~select(AutopostPost.id).where(AutopostPost.deal_id == Deal.id).exists(),
            Deal.giver_id.not_in(giver_recent),
        )
        .order_by(Deal.settled_at.desc(), Deal.id.desc())
    )


async def generate_deal_posts(
    sm: async_sessionmaker[AsyncSession],
    deps: Deps,
    s: Settings,
    *,
    now: datetime | None = None,
    notify: bool = True,
) -> list[AutopostPost]:
    now = now or _now()
    created: list[AutopostPost] = []
    async with sm() as session:
        rows = (await session.execute(eligible_deals_query(now, s).limit(50))).all()
    seen_givers: set[int] = set()
    for deal, item, category_key, city in rows:
        if len(created) >= s.autopost_deal_drafts_per_day:
            break
        if deal.giver_id in seen_givers:
            continue
        seen_givers.add(deal.giver_id)
        post = await _make_deal_post(sm, deps, deal, item, category_key, str(city))
        if post is not None:
            created.append(post)
    if notify:
        for p in created:
            event = (
                ops_notify.OpsEvent.AUTOPOST_DRAFT
                if p.status == AutopostStatus.DRAFT.value
                else ops_notify.OpsEvent.AUTOPOST_FAILED
            )
            await _notify(sm, deps.redis, event, p)
    return created


def _ext(key: str) -> str:
    tail = key.rsplit(".", 1)[-1].lower() if "." in key else "jpg"
    return tail if tail in ("jpg", "jpeg", "png", "webp") else "jpg"


_CONTENT_TYPES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


async def _make_deal_post(
    sm: async_sessionmaker[AsyncSession],
    deps: Deps,
    deal: Deal,
    item: Item,
    category_key: str | None,
    city: str,
) -> AutopostPost | None:
    if deal.settled_at is None:  # отфильтровано запросом; сужение типа
        return None
    values = deal_values(
        city=city,
        category_key=category_key,
        activated_at=item.activated_at,
        settled_at=deal.settled_at,
    )
    reason: str | None = None
    copy_key: str | None = None
    ext = _ext(item.photos[0])
    copy_target = f"{DEAL_SRC_PREFIX}{uuid4().hex}.{ext}"
    image_key: str | None = None
    chosen = None
    creative = None
    try:
        # Чтение + запись, а не `copy`: оригинал в публичном бакете, копия — в приватном
        # (security L-1), а серверная копия между бакетами зависит от провайдера.
        photo = await deps.storage.get(item.photos[0])
        await deps.storage.put(copy_target, photo, _CONTENT_TYPES[ext])
        copy_key = copy_target
    except Exception:  # noqa: BLE001 — фото уже нет (ретеншн успел) — сделку пропускаем
        _log.info("autopost: deal #%s photo unavailable, skipped", deal.id)
        await _delete_files(deps.storage, [copy_target])
        return None
    async with sm() as session:
        prev_text, prev_creative = await _last_template_ids(session, AutopostKind.DEAL_DONE)
        rnd = _rnd(deal.id)
        chosen = _pick_text(
            _shuffled_without(
                await _active_text_templates(session, AutopostKind.DEAL_DONE), prev_text, rnd
            ),
            values,
        )
        creatives = [
            c
            for c in _shuffled_without(
                await _active_creatives(session, AutopostKind.DEAL_DONE), prev_creative, rnd
            )
            if 1 in c.layouts
        ]
        creative = creatives[0] if creatives else None
        if chosen is None:
            reason = "нет подходящего шаблона текста"
        elif creative is None:
            reason = "нет активного шаблона креатива сделки"
        else:
            try:
                image_key = await _render_and_store(deps.storage, creative, [photo], values)
            except Exception as e:  # noqa: BLE001
                reason = f"креатив не собрался ({type(e).__name__})"
        if reason is not None:
            # Копия без поста не хранится (privacy §6.4).
            await _delete_files(deps.storage, [copy_target])
            copy_key = None
        # Гонка «выбрали сделку → удаление аккаунта или бан → пишем черновик» (security M-1):
        # отдающая перепроверяется под `FOR SHARE` в транзакции, которая пишет черновик. Удаление
        # аккаунта уже обновило её строку — ждём его и видим `deleted_at`; не успело — оно ждёт
        # наш коммит и снимает черновик своим `on_account_deleted`.
        if await _giver_gone(session, deal.id, _now(), lock=True):
            await session.rollback()
            _log.info("autopost: deal #%s giver gone before draft, skipped", deal.id)
            await _delete_files(deps.storage, [k for k in (copy_target, image_key) if k])
            return None
        post = AutopostPost(
            kind=AutopostKind.DEAL_DONE.value,
            status=AutopostStatus.DRAFT.value if reason is None else AutopostStatus.FAILED.value,
            text_template_id=chosen[0].id if chosen and reason is None else None,
            creative_template_id=creative.id if creative and reason is None else None,
            text=chosen[1] if chosen and reason is None else "",
            data={"values": values},
            image_key=image_key,
            source_photo_key=copy_key,
            deal_id=deal.id,
            fail_reason=reason,
        )
        session.add(post)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            await _delete_files(deps.storage, [k for k in (copy_key, image_key) if k])
            return None
    return post


# ── перегенерация (CRM «Другой текст / креатив») ──────────────────────────────────────────────


async def regenerate(
    session: AsyncSession,
    deps: Deps,
    *,
    post_id: int,
    text_template_id: int | None,
    creative_template_id: int | None,
    version: int,
    actor_id: int,
    actor_ip: str | None,
) -> AutopostPost:
    p = await _locked(session, post_id)
    _check(p, version, _EDITABLE)
    kind = AutopostKind(p.kind)
    values: dict[str, str | None] = dict((p.data or {}).get("values") or {})
    rnd = _rnd(p.id * 7919 + p.version)

    new_text: tuple[AutopostTextTemplate, str] | None = None
    if text_template_id is not None:
        t = await session.get(AutopostTextTemplate, text_template_id)
        if t is None or t.kind != p.kind or t.archived_at is not None:
            raise AppError("autopost_template_not_found", "Шаблон текста не найден.", 404)
        if placeholders.missing_values(t.body, values):
            raise AppError(
                "autopost_template_unfit",
                "Для этого шаблона нет всех значений поста.",
                422,
                {"missing": placeholders.missing_values(t.body, values)},
            )
        new_text = (t, placeholders.substitute(t.body, values))
    elif creative_template_id is None:
        others = [
            t for t in await _active_text_templates(session, kind) if t.id != p.text_template_id
        ]
        rnd.shuffle(others)
        if kind == AutopostKind.ZODIAC_LOOK:
            # D-184: случайный «Другой текст» держится повода поста; явный выбор шаблона выше
            # пускает любой шаблон вида.
            others = zodiac_templates_for(others, p.occasion or OCCASION_MANUAL)
        new_text = _pick_text(others, values, kind)
        if new_text is None:
            raise AppError("autopost_no_other_template", "Другого подходящего шаблона нет.", 409)
    if new_text is not None:
        # Тот же набор проверок, что у правки руками (tester L-4): шаблон мог пройти проверку на
        # примерах, а на настоящих значениях дать перебор длины или запрещённое слово. 422 до
        # любых изменений — пост и его креатив остаются прежними.
        placeholders.raise_first(placeholders.check_post_text(new_text[1], kind))

    if creative_template_id is not None:
        creative = await session.get(AutopostCreativeTemplate, creative_template_id)
        if creative is None or creative.kind != p.kind or not creative.is_active:
            raise AppError("autopost_creative_not_found", "Шаблон креатива не найден.", 404)
        old_scene = p.scene_key
        if is_look_kind(kind):
            pl = await session.get(PostLook, p.post_look_id) if p.post_look_id else None
            if pl is None:
                raise AppError("autopost_no_look", "У поста нет образа: собери день заново.", 409)
            if not geometry.is_scene(creative.geometry) and len(pl.members) not in creative.layouts:
                raise AppError(
                    "autopost_creative_layout_mismatch",
                    f"У шаблона нет раскладки под {len(pl.members)} вещи.",
                    422,
                )
            photos, from_packshots = await regenerate_daily_look_members(
                session, deps, pl, p.packshots
            )
            old_image = p.image_key
            # §14.3: «Другой креатив» раскладку сохраняет; сцена хранится только из пэкшотов.
            p.image_key, p.scene_key = await render_look(
                deps.storage,
                creative,
                photos,
                values,
                members=look_members(pl),
                layout=p.layout,
                post_id=p.id if from_packshots else None,
            )
            # Креатив из пэкшотов всех вещей — готов к публикации (§12.1); иначе метка снимается.
            marks = dict(p.packshots or {})
            marks[packshot_state.RENDERED] = p.image_key if from_packshots else None
            marks[packshot_state.RENDERED_LAYOUT] = (
                scene.signature(p.layout) if from_packshots and p.scene_key else None
            )
            if from_packshots:
                marks = with_dims(marks, packshot_state.member_ids(pl.members), photos)
            p.packshots = marks
        else:
            if not p.source_photo_key:
                raise AppError("autopost_photo_missing", "Копии фото вещи нет.", 409)
            photos = [await deps.storage.get(p.source_photo_key)]
            old_image = p.image_key
            p.image_key = await _render_and_store(deps.storage, creative, photos, values)
        p.creative_template_id = creative.id
        if old_image:
            await _delete_files(deps.storage, [old_image])
        if old_scene and old_scene != p.scene_key:
            await _delete_files(deps.storage, [old_scene])
    if new_text is not None:
        p.text_template_id = new_text[0].id
        p.text = new_text[1]
    p.status = AutopostStatus.DRAFT.value
    p.scheduled_for = None
    _touch(p)
    _audit(session, AdminAuditAction.AUTOPOST_POST_REGENERATE, p, actor_id, actor_ip)
    await session.commit()
    return p


# ── раскладка холста (§14.3, CRM «Разложить») ─────────────────────────────────────────────────


async def set_layout(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    post_id: int,
    version: int,
    items: list[dict[str, Any]] | None,
    actor_id: int,
    actor_ip: str | None,
) -> AutopostPost:
    """Раскладка модератора (`items` — дельты поверх автораскладки) или сброс к автораскладке
    (`items is None`). Креатив и сцена перерисовываются синхронно под локом поста и пишутся
    одним коммитом с раскладкой: после ответа `layout_ready` уже true. Только когда пэкшоты всех
    вещей готовы: редактор в CRM до этого закрыт, а сырые фото раскладывать не из чего."""
    p = await _locked(session, post_id)
    _check(p, version, _EDITABLE)
    if not is_look_kind(p.kind):
        raise AppError("autopost_layout_unsupported", "Раскладка — только у образа дня.", 409)
    pl = await session.get(PostLook, p.post_look_id) if p.post_look_id else None
    if pl is None:
        raise AppError("autopost_no_look", "У поста нет образа: собери день заново.", 409)
    creative = (
        await session.get(AutopostCreativeTemplate, p.creative_template_id)
        if p.creative_template_id
        else None
    )
    if creative is None or not geometry.is_scene(creative.geometry):
        raise AppError(
            "autopost_layout_unsupported",
            "У этого креатива нет холста: выбери «Другой креатив» с холстом.",
            409,
        )
    now = _now()
    if not _packshot_ready(p, pl, now):
        raise AppError(
            "autopost_packshot_required", "Сначала пэкшоты всех вещей образа: «Пэкшотить».", 409
        )
    ids = packshot_state.member_ids(pl.members)
    # Нулевые дельты не хранятся: набор из одних нулей ≡ автораскладка (тот же отпечаток), и
    # CRM показывает «Автораскладка», а не «Раскладка модератора» без единого сдвига.
    deltas = [] if items is None else [d for d in scene.parse_items(items, ids) if d.is_set]
    layout: dict[str, Any] = {"auto": not deltas, "items": [d.as_json() for d in deltas]}
    photos: list[bytes] = []
    for pid in ids:
        key = packshot_state.member(p.packshots, pid, now).key
        try:
            photos.append(await storage.get(key or ""))
        except Exception as e:  # noqa: BLE001 — файл пэкшота пропал: повтор «Пэкшотить заново»
            raise AppError(
                "autopost_photo_missing", f"Файл пэкшота вещи #{pid} не читается.", 409
            ) from e
    values = dict((p.data or {}).get("values") or {})
    try:
        image_key, scene_key = await render_look(
            storage, creative, photos, values, members=look_members(pl), layout=layout, post_id=p.id
        )
    except Exception as e:  # noqa: BLE001 — сбой рендера наружу словами, пост не трогаем
        _log.warning("autopost: layout render failed #%s (%s)", post_id, type(e).__name__)
        raise AppError(
            "autopost_render_failed", f"Креатив не собрался ({type(e).__name__}).", 500
        ) from e
    old_image, old_scene = p.image_key, p.scene_key
    p.image_key = image_key
    p.scene_key = scene_key
    p.layout = layout
    marks = dict(p.packshots or {})
    marks[packshot_state.RENDERED] = image_key
    marks[packshot_state.RENDERED_LAYOUT] = scene.signature(layout)
    p.packshots = with_dims(marks, ids, photos)
    p.fail_reason = None
    _touch(p)
    _audit(
        session,
        AdminAuditAction.AUTOPOST_POST_LAYOUT,
        p,
        actor_id,
        actor_ip,
        "reset" if items is None else None,
    )
    await session.commit()
    await _delete_files(
        storage, [k for k in (old_image, old_scene) if k and k not in (image_key, scene_key)]
    )
    return p


# ── своя картинка и фото поста (§15, CRM «Своя картинка» / «Вернуть собранный» / «Скачать») ───


def creative_key(p: AutopostPost) -> str | None:
    """§15.3: действующий креатив поста — своя картинка модератора, без неё собранный. Единая
    точка для показа в CRM, одобрения, повтора, «Теста» и отправки в канал."""
    return p.custom_image_key or p.image_key


async def set_custom_image(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    post_id: int,
    version: int,
    raw: bytes,
    actor_id: int,
    actor_ip: str | None,
) -> AutopostPost:
    """§15.1: картинка модератора вместо собранного креатива (draft|approved). Собранный остаётся
    в `image_key` под ней; прежняя своя удаляется после коммита (best effort, как прочие файлы).
    Новый файл кладётся ДО коммита, как `_render_and_store`: строка никогда не указывает на то,
    чего нет в хранилище. 422 `autopost_image_invalid` — причина из `render.prepare_custom_image`.
    """
    p = await _locked(session, post_id)
    _check(p, version, _EDITABLE)
    try:
        jpeg = await asyncio.to_thread(render.prepare_custom_image, raw)
    except render.RenderError as e:
        raise AppError("autopost_image_invalid", str(e), 422) from e
    key = f"tgpost/posts/{uuid4().hex}.jpg"
    await storage.put(key, jpeg, "image/jpeg")
    old = p.custom_image_key
    p.custom_image_key = key
    # §16.6: своя картинка руками снимает состояние картинки GPT целиком; поздний результат
    # воркера выбрасывается по метке.
    gpt_image_state.with_entry(p, None)
    _touch(p)
    _audit(session, AdminAuditAction.AUTOPOST_POST_IMAGE, p, actor_id, actor_ip, "custom")
    try:
        await session.commit()
    except Exception:
        await _delete_files(storage, [key])  # строка не записалась — файл не оставляем сиротой
        raise
    if old:
        await _delete_files(storage, [old])
    return p


async def clear_custom_image(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    post_id: int,
    version: int,
    actor_id: int,
    actor_ip: str | None,
) -> AutopostPost:
    """§15.1: «Вернуть собранный» — снять свою картинку без перерисовки (draft|approved). Если
    своей картинки нет, ничего не меняется: ни версия, ни аудит."""
    p = await _locked(session, post_id)
    _check(p, version, _EDITABLE)
    old = p.custom_image_key
    if not old:
        return p
    if p.status == AutopostStatus.APPROVED.value:
        # В очереди пост остаётся: собранный креатив должен проходить те же проверки, что
        # «Опубликовать» (tester §15 M-1), иначе крон унесёт в канал образ из сырых фото.
        if not p.image_key:
            raise AppError("autopost_no_image", "Собранного креатива нет: сними с публикации.", 409)
        if is_look_kind(p.kind):
            pl = await session.get(PostLook, p.post_look_id) if p.post_look_id else None
            if not _packshot_ready(p, pl, _now()):
                raise AppError(
                    "autopost_packshot_required",
                    "У собранного креатива нет пэкшотов всех вещей: "
                    "сначала сними пост с публикации.",
                    409,
                )
            if not _layout_ready(p, pl, _now()):
                raise AppError(
                    "autopost_layout_required",
                    "Собранный креатив не перерисован из текущей раскладки: "
                    "сначала сними пост с публикации.",
                    409,
                )
    p.custom_image_key = None
    gpt_image_state.with_entry(p, None)  # §16.6: как и своя картинка руками
    _touch(p)
    _audit(session, AdminAuditAction.AUTOPOST_POST_IMAGE, p, actor_id, actor_ip, "restore")
    await session.commit()
    await _delete_files(storage, [old])
    return p


_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _image_ext(data: bytes) -> str | None:
    """Расширение по байтам, а не по ключу: превью и кадры магазинов лежат под `.jpg`, а внутри
    бывает PNG или WebP. Незнакомые байты (CDN магазина вернул не картинку) — `None`, в архив
    такое не кладём (security §15 L-4)."""
    if data.startswith(_PNG_MAGIC):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    return None


async def _get_or_none(storage: StorageProvider, key: str) -> bytes | None:
    try:
        return await storage.get(key)
    except Exception:  # noqa: BLE001 — файл пропал: пропускаем, ZIP не роняем
        return None


async def _photo_or_none(deps: Deps, prod: ShopProduct) -> bytes | None:
    try:
        return await _product_photo(deps, prod)
    except Exception:  # noqa: BLE001 — CDN магазина не ответил: пропускаем
        return None


async def look_photos(
    session: AsyncSession, deps: Deps, p: AutopostPost
) -> list[tuple[ShopProduct, bytes]]:
    """Магазинные кадры вещей образа в порядке состава `PostLook.members`, как они идут в
    рендер (`_product_photo`: наше превью или кадр магазина через SSRF-гард). Один помощник на
    ZIP «Скачать фото» (§15.6) и картинку GPT (§16): оба должны видеть один и тот же набор
    кадров. Пэкшоты (`packshots[pid].key`) сюда НЕ входят никогда, даже готовые (владелец
    08.10: в чат GPT он кидал именно скачанные магазинные фото, и результат ему нравится таким);
    ZIP кладёт их отдельными файлами сам. Вещь, фото которой не достать или это не картинка
    (`_image_ext`, security §15 L-4), пропускается с warning; пропавший товар — тоже."""
    pl = await session.get(PostLook, p.post_look_id) if p.post_look_id else None
    ids = packshot_state.member_ids(pl.members) if pl is not None else []
    if not ids:
        return []
    prods = {
        sp.id: sp
        for sp in await session.scalars(select(ShopProduct).where(ShopProduct.id.in_(ids)))
    }
    out: list[tuple[ShopProduct, bytes]] = []
    for pid in ids:
        prod = prods.get(pid)
        photo = await _photo_or_none(deps, prod) if prod is not None else None
        if prod is None or photo is None or _image_ext(photo) is None:
            _log.warning("autopost: post #%s has no usable photo of product #%s", p.id, pid)
            continue
        out.append((prod, photo))
    return out


async def photos_zip(session: AsyncSession, deps: Deps, *, post_id: int) -> bytes:
    """§15.6: ZIP с фото поста для модератора («Скачать фото»). Образ — фото каждой вещи как они
    идут в рендер (`look_photos`) и готовый пэкшот, если есть, в порядке состава; сделка — копия
    фото вещи. Любой статус поста. Фото, которого не достать, пропускается (warning); нечего
    класть — 404 `autopost_photos_missing`. В памяти, `ZIP_STORED`: до 4 фото и 4 пэкшотов, и
    все они уже сжаты."""
    p = await get_post(session, post_id)
    files: list[tuple[str, bytes]] = []
    if is_look_kind(p.kind):
        pl = await session.get(PostLook, p.post_look_id) if p.post_look_id else None
        ids = packshot_state.member_ids(pl.members) if pl is not None else []
        photos = {prod.id: data for prod, data in await look_photos(session, deps, p)}
        now = _now()
        for n, pid in enumerate(ids, 1):
            photo = photos.get(pid)
            ext = _image_ext(photo) if photo is not None else None
            if photo is not None and ext is not None:
                files.append((f"{n}-{pid}.{ext}", photo))
            ps = packshot_state.member(p.packshots, pid, now)
            if ps.status == packshot_state.DONE and ps.key:
                shot = await _get_or_none(deps.storage, ps.key)
                if shot is None:
                    _log.warning(
                        "autopost: photos.zip #%s skips packshot of product #%s", p.id, pid
                    )
                else:
                    files.append((f"{n}-{pid}-packshot.png", shot))
    elif p.source_photo_key:
        src = await _get_or_none(deps.storage, p.source_photo_key)
        ext = _image_ext(src) if src is not None else None
        if src is None or ext is None:
            _log.warning("autopost: photos.zip #%s skips deal photo", p.id)
        else:
            files.append((f"1-deal.{ext}", src))
    if not files:
        raise AppError("autopost_photos_missing", "Фото поста не найдены: скачивать нечего.", 404)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for name, data in files:
            zf.writestr(name, data)
    return buf.getvalue()


# ── отправка (§5) ──────────────────────────────────────────────────────────────────────────────


async def send_post(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    storage: StorageProvider,
    s: Settings,
    *,
    post_id: int,
    enqueue: SendEnqueuer | None = None,
    now: datetime | None = None,
) -> str:
    """Отправить одобренный пост, если подошло его время. Возвращает исход строкой (для логов и
    тестов). Идемпотентна: не `approved` или время не пришло — ничего не делает."""
    # Флаг `AUTOPOST_ENABLED` отправку не гасит: одобренный модератором пост уходит всегда, флаг
    # отвечает только за автоматическую сборку по расписанию (владелец 07.10).
    if not s.tg_bot_token or not s.tg_channel_chat_id:
        return "no_channel"
    now = now or _now()
    gone_keys: list[str] | None = None
    async with sm() as session:
        # Одна отправка за раз (tester L-8): без лока две задачи, проснувшиеся в один слот, обе
        # видели «никто не публикуется, интервал свободен» и обе уходили в канал. Лок
        # транзакционный: отпускается коммитом, который уже записал `publishing`, и вторая задача
        # видит его и переезжает на следующий слот. Сеть в Telegram — после коммита, вне лока.
        await session.execute(select(func.pg_advisory_xact_lock(SEND_LOCK_KEY)))
        # Порядок локов — строка пользователя, ПОТОМ строка поста: так же, как удаление аккаунта
        # (`delete_account` берёт пользователя, `on_account_deleted` — его посты). Обратный порядок
        # давал дедлок «отправка ↔ удаление» (tester + security LOW). `kind` и `deal_id` поста не
        # меняются, поэтому читаем их без лока, чтобы узнать отдающую до лока поста.
        head = (
            await session.execute(
                select(AutopostPost.kind, AutopostPost.deal_id).where(AutopostPost.id == post_id)
            )
        ).first()
        if head is None:
            return "skip"
        is_deal = head.kind == AutopostKind.DEAL_DONE.value
        giver_gone = is_deal and await _giver_gone(session, head.deal_id, now, lock=True)
        p = await session.scalar(
            select(AutopostPost).where(AutopostPost.id == post_id).with_for_update(skip_locked=True)
        )
        if p is None or p.status != AutopostStatus.APPROVED.value:
            return "skip"
        if p.scheduled_for is None or p.scheduled_for > now + timedelta(seconds=30):
            return "not_yet"
        gap = timedelta(minutes=s.autopost_min_gap_minutes)
        if giver_gone:
            # Аккаунт удалили или забанили после одобрения (security M-1): пост с очереди
            # снимается насовсем, копия фото и креатив удаляются (privacy §6.4).
            p.status = AutopostStatus.REJECTED.value
            p.fail_reason = "account_deleted"
            p.scheduled_for = None
            gone_keys = _deal_files(p)
            _touch(p)
            await session.commit()
        else:
            today = scheduling.msk_date(now)
            # §12.2 и владелец 16.10: внеочередной образ и ручной пост рубрики уходят сразу — ни
            # паузы, ни «кто-то публикуется», ни ожидания образа дня; расписание остальных они не
            # двигают (tester 16.10 H-1: иначе ручной пост в паузе после образа дня крутился в
            # петле `rescheduled` на `now`).
            immediate = p.out_of_turn or _zodiac_manual(p)
            # Образ дня первым: сделка и пост крона рубрики (§18.1, tester 16.10 M-1) ждут
            # неушедший образ своего дня.
            yields = is_deal or (p.kind == AutopostKind.ZODIAC_LOOK.value and not immediate)
            if yields and scheduling.deal_yields_to_look(
                now, look_pending=await _look_pending(session, today)
            ):
                # Образ дня первым (tester M-2): пока образ этого дня в черновике или одобрен,
                # сделка ждёт — но не дольше 15:00 МСК.
                cutoff = scheduling.look_priority_cutoff(today)
                p.scheduled_for = await _schedule(
                    session, s, p, now=now, earliest=min(now + gap, cutoff)
                )
                _touch(p)
                await session.commit()
                if enqueue is not None:
                    await _safe_enqueue(enqueue, p)
                return "waiting_look"
            # Интервал перепроверяется в момент отправки: «Отметить опубликованным» или соседняя
            # отправка могли занять окно после того, как слот был выдан.
            recent = await session.scalar(
                select(func.max(AutopostPost.published_at)).where(
                    AutopostPost.id != p.id,
                    *_moves_others(),  # не двигают остальных (§12.2, ручной пост рубрики)
                    AutopostPost.status.in_(
                        [AutopostStatus.PUBLISHED.value, AutopostStatus.REMOVED.value]
                    ),
                )
            )
            publishing = await session.scalar(
                select(func.count(AutopostPost.id)).where(
                    AutopostPost.id != p.id,
                    *_moves_others(),
                    AutopostPost.status == AutopostStatus.PUBLISHING.value,
                )
            )
            # Две отправки всё равно не пересекаются: advisory-лок выше.
            if not immediate and (publishing or (recent is not None and now - recent < gap)):
                p.scheduled_for = await _schedule(session, s, p, now=now)
                _touch(p)
                await session.commit()
                if enqueue is not None:
                    await _safe_enqueue(enqueue, p)
                return "rescheduled"
            p.status = AutopostStatus.PUBLISHING.value
            p.attempts += 1
            _touch(p)
            image_key, text, kind = creative_key(p), p.text, AutopostKind(p.kind)
            sign = p.sign
            public_id = await _public_id(session, p)
            await session.commit()
    if gone_keys is not None:
        await _delete_files(storage, gone_keys)
        return "account_deleted"

    result: telegram.SendResult
    try:
        if not image_key:
            raise ValueError("no image")
        image = await storage.get(image_key)
    except Exception:  # noqa: BLE001
        result = telegram.SendResult("rejected", error="креатив не читается из хранилища")
    else:
        button = links.button(s, kind, public_id, sign=sign)
        retries = 0
        while True:
            result = await telegram.send_photo(s, s.tg_channel_chat_id, image, text, button)
            if result.outcome == "retry_after" and retries < SEND_RETRIES:
                retries += 1
                await sleep(float(min(result.retry_after or 5, MAX_RETRY_AFTER_SEC)))
                continue
            if result.outcome == "transient" and retries < SEND_RETRIES:
                retries += 1
                await sleep(RETRY_PAUSE_SEC * retries)
                continue
            break

    async with sm() as session:
        p = await _locked(session, post_id)
        if result.outcome == "ok":
            p.status = AutopostStatus.PUBLISHED.value
            p.published_at = _now()
            p.tg_chat_id = s.tg_channel_chat_id
            p.tg_message_id = result.message_id
            p.fail_reason = None
        else:
            p.status = AutopostStatus.FAILED.value
            p.fail_reason = (result.error or result.outcome)[:300]
        _touch(p)
        await session.commit()
    if result.outcome != "ok":
        await _notify(sm, redis, ops_notify.OpsEvent.AUTOPOST_FAILED, p)
    return result.outcome


async def tick(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    storage: StorageProvider,
    s: Settings,
    *,
    now: datetime | None = None,
    enqueue: SendEnqueuer | None = None,
) -> dict[str, int]:
    """Крон-страховка: просрочка образа дня в 23:59 МСК, сгоревшие посты о сделках (7 дней с
    создания), зависшие `publishing`, и одобренные посты, чья отложенная задача не дошла."""
    now = now or _now()
    stats = {"expired": 0, "deals_expired": 0, "stale": 0, "sent": 0, "zodiac_expired": 0}
    deal_keys: list[str] = []
    today = scheduling.msk_date(now)
    msk_now = now.astimezone(UTC) + scheduling.MSK
    day_over = (msk_now.hour, msk_now.minute) >= (23, 59)
    async with sm() as session, session.begin():
        expire_cond = AutopostPost.for_date <= today if day_over else AutopostPost.for_date < today
        res = await session.execute(
            update(AutopostPost)
            .where(
                AutopostPost.kind == AutopostKind.DAILY_LOOK.value,
                AutopostPost.out_of_turn.is_(False),  # внеочередной не сгорает (§12.2)
                AutopostPost.status.in_(_EDITABLE),
                expire_cond,
            )
            .values(
                status=AutopostStatus.EXPIRED.value,
                fail_reason="не одобрен до конца своего дня",
                scheduled_for=None,
                version=AutopostPost.version + 1,
                updated_at=now,
            )
        )
        stats["expired"] = int(getattr(res, "rowcount", 0) or 0)
        # D-184 (§18.5): рубрика знака. Сезонный пост сгорает как образ дня, «знак дня» и ручной
        # через два дня после `for_date` (погода устаревает), тем же правилом 23:59 МСК.
        late = today - timedelta(days=ZODIAC_POST_DAYS)
        late_cond = AutopostPost.for_date <= late if day_over else AutopostPost.for_date < late
        for cond_expr, reason in (
            (
                and_(AutopostPost.occasion == OCCASION_SEASON, expire_cond),
                "не одобрен до конца дня смены знака",
            ),
            (
                and_(AutopostPost.occasion != OCCASION_SEASON, late_cond),
                "не одобрен за два дня: погода устарела",
            ),
        ):
            res = await session.execute(
                update(AutopostPost)
                .where(
                    AutopostPost.kind == AutopostKind.ZODIAC_LOOK.value,
                    AutopostPost.status.in_(_EDITABLE),
                    cond_expr,
                )
                .values(
                    status=AutopostStatus.EXPIRED.value,
                    fail_reason=reason,
                    scheduled_for=None,
                    version=AutopostPost.version + 1,
                    updated_at=now,
                )
            )
            stats["zodiac_expired"] += int(getattr(res, "rowcount", 0) or 0)
        # Посты о сделках, не ушедшие за 7 дней (security M-2): черновик, одобренный и
        # несостоявшийся сгорают, копия фото вещи и креатив удаляются. Оригинал фото к этому
        # времени уже удалил ретеншн — копия не должна его пережить.
        stale_deals = list(
            await session.scalars(
                select(AutopostPost)
                .where(
                    AutopostPost.kind == AutopostKind.DEAL_DONE.value,
                    AutopostPost.status.in_(
                        [*_EDITABLE, AutopostStatus.FAILED.value],
                    ),
                    AutopostPost.created_at < now - DEAL_POST_TTL,
                )
                .with_for_update(skip_locked=True)
            )
        )
        for p in stale_deals:
            p.status = AutopostStatus.EXPIRED.value
            p.fail_reason = "не ушёл за 7 дней"
            p.scheduled_for = None
            deal_keys += _deal_files(p)
            p.version += 1
            p.updated_at = now
        stats["deals_expired"] = len(stale_deals)
        res = await session.execute(
            update(AutopostPost)
            .where(
                AutopostPost.status == AutopostStatus.PUBLISHING.value,
                AutopostPost.updated_at < now - STALE_PUBLISHING,
            )
            .values(
                status=AutopostStatus.FAILED.value,
                fail_reason="неизвестно, ушёл ли пост: отправка прервалась",
                version=AutopostPost.version + 1,
                updated_at=now,
            )
        )
        stats["stale"] = int(getattr(res, "rowcount", 0) or 0)
    await _delete_files(storage, deal_keys)
    async with sm() as session:
        due = list(
            await session.scalars(
                select(AutopostPost.id)
                .where(
                    AutopostPost.status == AutopostStatus.APPROVED.value,
                    AutopostPost.scheduled_for <= now,
                )
                .order_by(AutopostPost.scheduled_for, AutopostPost.id)
            )
        )
    for pid in due:
        outcome = await send_post(sm, redis, storage, s, post_id=pid, enqueue=enqueue, now=now)
        if outcome == "ok":
            stats["sent"] += 1
    return stats


# ── удаление аккаунта (§4.3) ───────────────────────────────────────────────────────────────────


async def on_account_deleted(session: AsyncSession, user_id: int) -> list[str]:
    """В транзакции удаления аккаунта: посты о сделках, где она отдающая, в `draft`/`approved`/
    `failed` → `rejected` (`account_deleted`). `failed` тоже: из него «Повторить» вернул бы пост в
    очередь (security M-1). Возвращает ключи файлов (копия фото и креатив) — удалить
    ПОСЛЕ коммита. Опубликованным ничего не делаем: в CRM у них отметка «аккаунт удалён»
    (считается по `deleted_at` отдающей) и кнопка «Снять из канала»."""
    posts = list(
        await session.scalars(
            select(AutopostPost)
            .join(Deal, Deal.id == AutopostPost.deal_id)
            .where(
                Deal.giver_id == user_id,
                AutopostPost.status.in_([*_EDITABLE, AutopostStatus.FAILED.value]),
            )
            .with_for_update(of=AutopostPost)
        )
    )
    keys: list[str] = []
    for p in posts:
        p.status = AutopostStatus.REJECTED.value
        p.fail_reason = "account_deleted"
        p.scheduled_for = None
        keys += _deal_files(p)
        _touch(p)
    return keys


# ── приложение: образ из канала (§6.3) ─────────────────────────────────────────────────────────


def _on_sale(prod: ShopProduct, st: ShopStore) -> bool:
    return (
        prod.status == ShopProductStatus.ACTIVE
        and bool(prod.available)
        and prod.missing_streak < get_settings().shop_feed_hide_after_misses
        and shop_service._store_live(st)
    )


async def post_look_out(
    session: AsyncSession, storage: StorageProvider, pl: PostLook
) -> schemas.PostLookOut:
    ids = [int(m["product_id"]) for m in pl.members]
    h = await shop_service._hydrate(session, ids)
    live = [
        pid
        for pid in ids
        if pid in h.products and _on_sale(h.products[pid], h.stores[h.products[pid].store_id])
    ]
    cards = {c.id: c for c in shop_service.cards_for(storage, h, live)}
    temps = pl.temps or {}
    # §12.1: пэкшоты живут на посте (у образа он один). Без поста или без пэкшота — null.
    row = (
        await session.execute(
            select(
                AutopostPost.packshots,
                AutopostPost.scene_key,
                AutopostCreativeTemplate.geometry,
                AutopostPost.occasion,
            )
            .outerjoin(
                AutopostCreativeTemplate,
                AutopostCreativeTemplate.id == AutopostPost.creative_template_id,
            )
            .where(AutopostPost.post_look_id == pl.id)
            .order_by(AutopostPost.id.desc())
            .limit(1)
        )
    ).first()
    packshots = row[0] if row else None
    # D-184: знак образа рубрики (приложению, этап 2); у образа дня всё null.
    prof = zodiac.by_key(pl.sign) if pl.sign else None
    # §14.4: собранная сцена (ключ уникален на каждую перерисовку, кэш CDN не мешает) и размер
    # её холста из геометрии шаблона — приложению для пропорции кадра.
    scene_url = storage.url(row[1]) if row and row[1] else None
    scene_out: schemas.PostLookSceneOut | None = None
    if scene_url and row is not None and isinstance(row[2], dict) and geometry.is_scene(row[2]):
        _x, _y, scene_w, scene_h = geometry.scene_rect(row[2])
        scene_out = schemas.PostLookSceneOut(w=scene_w, h=scene_h)
    now = _now()
    return schemas.PostLookOut(
        public_id=pl.public_id,
        title=pl.title,
        for_date=pl.for_date,
        temps=schemas.PostLookTemps(
            msk=temps.get("msk"), kzn=temps.get("kzn"), spb=temps.get("spb")
        ),
        scene_url=scene_url,
        scene=scene_out,
        sign=schemas.PostSignOut(key=prof.key, name=prof.name, glyph=prof.glyph)
        if prof is not None
        else None,
        occasion=str(row[3]) if prof is not None and row is not None and row[3] else None,
        archetype=prof.archetype if prof is not None else None,
        members=[
            schemas.PostLookMemberOut(
                product=cards.get(int(m["product_id"])),
                slot=str(m["slot"]),
                packshot_url=packshot_state.url(
                    storage, packshot_state.member(packshots, int(m["product_id"]), now)
                ),
            )
            for m in pl.members
        ],
    )


async def get_post_look(
    session: AsyncSession, storage: StorageProvider, public_id: str
) -> schemas.PostLookOut:
    pl = await session.scalar(select(PostLook).where(PostLook.public_id == public_id))
    if pl is None:
        raise AppError("post_look_not_found", "Образ не найден.", 404)
    return await post_look_out(session, storage, pl)


async def latest_post_look(
    session: AsyncSession, storage: StorageProvider, *, now: datetime | None = None
) -> schemas.PostLookOut | None:
    now = now or _now()
    pl = await session.scalar(
        select(PostLook)
        .join(AutopostPost, AutopostPost.post_look_id == PostLook.id)
        .where(
            AutopostPost.kind == AutopostKind.DAILY_LOOK.value,
            AutopostPost.status == AutopostStatus.PUBLISHED.value,
            AutopostPost.published_at >= now - timedelta(days=LATEST_LOOK_DAYS),
        )
        .order_by(AutopostPost.published_at.desc())
        .limit(1)
    )
    if pl is None:
        return None
    return await post_look_out(session, storage, pl)
