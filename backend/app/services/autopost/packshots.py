"""Пэкшоты вещей образа дня (спека tg-autopost §12.1, владелец 07.10).

Фото магазина обычно на модели, и из коллажа непонятно, из чего образ, поэтому образ дня
публикуется только с пэкшотами. Путь вещи — РОВНО тот же, что у товара в шкаф
(`wardrobe_service.add_shop_product` + `workers/wardrobe.py`, D-0.46):

1. `shop_frames.wardrobe_frame(product)` — кадр, который Sonnet выбрал для шкафа, и рамка вещи;
2. байты кадра — `wardrobe_service.shop_frame_bytes` (наше превью или SSRF-гард до CDN);
3. обрезка по рамке с запасом `SHOP_FRAMES_CROP_PAD` (`shop_frames.crop_fraction`), обработка
   `process_image_full_async(..., extra_formats=FEED_EXTRA_FORMATS, crop=...)`;
4. кадр уже пэкшот магазина (`frame.packshot`) — берётся как есть, fashn не зовётся; иначе
   `PackshotProvider.run` (тот же промпт с подсказкой `describe_garment`, те же режим,
   разрешение, таймаут и выключатель `BG_REMOVAL_PACKSHOT_ENABLED`).

Итог — `tgpost/packshots/<post_id>/<product_id>.png` (публичный префикс: фото товара, ПД нет).
§14.1: после fashn (или сразу, если кадр магазина уже пэкшот) — та же бесплатная локальная
вырезка, что у шкафа (`bg_removal`: u2netp → `finish_mask`), и в файл идёт PNG с альфой; не
вышла — остаётся пэкшот на белом (ляжет на холст прямоугольником, модератор увидит). Размер
файла пишется в запись вещи (`w`, `h`): от него считается автораскладка в CRM.
Когда готова последняя вещь, креатив перерисовывается из пэкшотов: у шаблона с холстом (§14.2)
вещи ложатся автораскладкой (или по сохранённым дельтам), сцена хранится для приложения.

Деньги: оплаченный fashn-пэкшот — строка журнала `feature_usage` с `feature="autopost_packshot"`
(без человека, `ref_id` = пост) в момент, когда провайдер вернул кадр, — как у шкафа (D-138).
В помесячной сетке «Деньги → Фичи» это отдельная строка «Пэкшоты автопостинга»
(`money_monthly`), по ставке `packshot_credits`. Повтор по вещи — новый кредит.

Поток: CRM «Пэкшотить» → `start` (под локом поста: статус `draft`, версия, ничего не идёт) →
по задаче медиа-очереди на вещь → `run` (сеть и CPU вне транзакции) → итог под локом поста,
только если метка запуска (`token`) не сменилась.

Перерисовка (§12.4, гонка последних двух вещей): вещь, закончившая ПОСЛЕДНЕЙ по коммиту, после
своего коммита под локом поста видит «все готовы, креатив не из пэкшотов» и зовёт
`ensure_rendered` — идемпотентный проход «рендер вне транзакции → применить под локом, если
отпечаток вещей не сдвинулся и креатив всё ещё не из пэкшотов». Тот же проход бесплатно
запускает «Пэкшотить», когда все пэкшоты есть, а креатив не перерисован.

Потолки (§12.4): платные кредиты списываются из суточного бюджета CRM при старте — по числу
вещей, которые реально пойдут в fashn (`core/ratelimit.enforce_autopost_packshot_credits`).
"""

from __future__ import annotations

import asyncio
import io
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import uuid4

from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import ratelimit
from app.core.config import Settings
from app.core.errors import AppError
from app.models.autopost import AutopostCreativeTemplate, AutopostPost, PostLook
from app.models.enums import AdminAuditAction, AutopostKind, AutopostStatus
from app.models.feature_usage import FeatureUsage
from app.models.shop import ShopProduct
from app.services import shop_frames, wardrobe_service
from app.services.autopost import packshot_state as ps
from app.services.autopost import render, scene
from app.services.autopost import service as svc
from app.services.bg_removal import BgRemovalProvider
from app.services.images import FEED_EXTRA_FORMATS, process_image_full_async
from app.services.packshot import GarmentHint, PackshotError, PackshotProvider
from app.services.storage import StorageProvider

_log = logging.getLogger("swap.autopost")

#: Ключ журнала расхода (`feature_usage.feature`) — строка «Пэкшоты автопостинга» в «Деньгах».
USAGE_FEATURE = "autopost_packshot"

#: (post_id, product_id, token) → задача медиа-очереди.
PackshotEnqueuer = Callable[[int, int, str], Awaitable[None]]


def unavailable_reason(s: Settings) -> str | None:
    """Почему пэкшот сейчас не сделать (кнопка показывает причину, образ ждёт). Та же логика,
    что у `packshot.make_packshot_provider`: выключатель и ключ fashn."""
    if not s.bg_removal_packshot_enabled:
        return "Пэкшоты выключены (BG_REMOVAL_PACKSHOT_ENABLED)."
    if not (s.tryon_api_key and s.tryon_endpoint):
        return "fashn не настроен: нет ключа или адреса."
    return None


def _now() -> datetime:
    return svc._now()


# ── запуск из CRM ──────────────────────────────────────────────────────────────────────────────


async def start(
    session: AsyncSession,
    s: Settings,
    *,
    post_id: int,
    version: int,
    product_id: int | None,
    actor_id: int,
    actor_ip: str | None,
    enqueue: PackshotEnqueuer | None,
    redis: Redis,
    sm: async_sessionmaker[AsyncSession] | None = None,
    storage: StorageProvider | None = None,
) -> AutopostPost:
    """«Пэкшотить» (все вещи без готового пэкшота) или «Пэкшотить заново» одну вещь.

    Все пэкшоты готовы, а креатив не из них (сорвался рендер, оборвался воркер) — «Пэкшотить»
    без вещи бесплатно перерисовывает креатив (`ensure_rendered`, нужны `sm` и `storage`)."""
    p = await svc._locked(session, post_id)
    svc._check(p, version, (AutopostStatus.DRAFT.value,))
    if p.kind != AutopostKind.DAILY_LOOK.value:
        raise AppError("autopost_packshot_unsupported", "Пэкшоты — только у образа дня.", 409)
    reason = unavailable_reason(s)
    if reason is not None:
        raise AppError("autopost_packshot_disabled", reason, 409)
    pl = await session.get(PostLook, p.post_look_id) if p.post_look_id else None
    if pl is None:
        raise AppError("autopost_no_look", "У поста нет образа: собери день заново.", 409)
    ids = ps.member_ids(pl.members)
    now = _now()
    if product_id is not None:
        if product_id not in ids:
            raise AppError("autopost_packshot_member_not_found", "Этой вещи нет в образе.", 404)
        if ps.member(p.packshots, product_id, now).status == ps.PENDING:
            raise _in_progress()
        targets = [product_id]
    else:
        if ps.any_pending(p.packshots, ids, now):
            raise _in_progress()
        targets = [pid for pid in ids if ps.member(p.packshots, pid, now).status != ps.DONE]
        if not targets:
            # Всё готово: заново — только по вещи (это платно). Креатив не из пэкшотов —
            # перерисовать бесплатно, без fashn.
            if ps.ready(p.packshots, ids, now, p.image_key) or sm is None or storage is None:
                await session.commit()
                return p
            svc._audit(
                session, AdminAuditAction.AUTOPOST_POST_PACKSHOT, p, actor_id, actor_ip, "rerender"
            )
            await session.commit()  # лок поста отпущен: `ensure_rendered` берёт его сам
            await ensure_rendered(sm, storage, post_id)
            await session.refresh(p)
            return p
    paid = await _paid_count(session, targets)
    await ratelimit.enforce_autopost_packshot_credits(redis, s, amount=paid)
    state = dict(p.packshots or {})
    tokens: dict[int, str] = {}
    for pid in targets:
        prev = state.get(str(pid)) if isinstance(state.get(str(pid)), dict) else {}
        tokens[pid] = uuid4().hex
        state[str(pid)] = {
            "status": ps.PENDING,
            "key": (prev or {}).get("key"),
            "error": None,
            "token": tokens[pid],
            "started_at": now.isoformat(),
            "attempts": int((prev or {}).get("attempts") or 0) + 1,
        }
    p.packshots = state
    svc._touch(p)
    svc._audit(
        session,
        AdminAuditAction.AUTOPOST_POST_PACKSHOT,
        p,
        actor_id,
        actor_ip,
        ",".join(str(pid) for pid in targets),
    )
    await session.commit()
    failed: list[int] = []
    for pid in targets:
        if enqueue is None:
            failed.append(pid)
            continue
        try:
            await enqueue(p.id, pid, tokens[pid])
        except Exception:  # noqa: BLE001 — очередь недоступна: вещь в failed, кнопка «заново»
            _log.warning("autopost: enqueue packshot #%s/%s failed", p.id, pid)
            failed.append(pid)
    if failed:
        # В fashn эти вещи не пойдут — их кредиты возвращаются в суточный бюджет.
        try:
            await ratelimit.refund_autopost_packshot_credits(
                redis, amount=await _paid_count(session, failed)
            )
        except Exception:  # noqa: BLE001 — недовозврат лишь ужимает бюджет до конца суток
            _log.warning("autopost: packshot credits refund failed #%s", post_id)
        p = await svc._locked(session, post_id)
        state = dict(p.packshots or {})
        for pid in failed:
            entry = state.get(str(pid))
            if isinstance(entry, dict) and entry.get("token") == tokens[pid]:
                state[str(pid)] = {**entry, "status": ps.FAILED, "error": "не встал в очередь"}
        p.packshots = state
        svc._touch(p)
        await session.commit()
    return p


async def _paid_count(session: AsyncSession, product_ids: list[int]) -> int:
    """Сколько из вещей пойдут в fashn: есть кадр и он не пэкшот магазина (`run` берёт такой
    кадр как есть). Пропавший товар и товар без фото падают до fashn — не считаются."""
    if not product_ids:
        return 0
    rows = await session.scalars(select(ShopProduct).where(ShopProduct.id.in_(product_ids)))
    n = 0
    for prod in rows:
        frame = shop_frames.wardrobe_frame(prod)
        if frame is not None and not frame.packshot:
            n += 1
    return n


def _in_progress() -> AppError:
    return AppError(
        "autopost_packshot_in_progress", "Пэкшот уже делается: дождись результата.", 409
    )


# ── задача воркера ─────────────────────────────────────────────────────────────────────────────


def _to_png(data: bytes) -> bytes:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return data
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        buf = io.BytesIO()
        im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB").save(buf, "PNG")
        return buf.getvalue()


async def _current(
    sm: async_sessionmaker[AsyncSession], post_id: int, product_id: int, token: str
) -> ShopProduct | None | bool:
    """Товар, если запуск ещё актуален; False — метка сменилась или пост пропал."""
    async with sm() as session:
        p = await session.get(AutopostPost, post_id)
        entry = (p.packshots or {}).get(str(product_id)) if p is not None else None
        if not isinstance(entry, dict) or entry.get("token") != token:
            return False
        if ps.member(p.packshots if p else None, product_id, _now()).status != ps.PENDING:
            # Не `pending` или протух (`STALE`): CRM уже показывает «прервался», платить поздно.
            return False
        return await session.get(ShopProduct, product_id)


async def _cutout(bg: BgRemovalProvider, png: bytes, s: Settings, product_id: int) -> bytes | None:
    """§14.1: локальная вырезка пэкшота под бюджетом `bg_removal_timeout_sec` (как у шкафа).
    `None` — выреза нет (стаб, вырожденная маска, таймаут, любой сбой): остаётся белый пэкшот,
    это не отказ вещи."""
    try:
        async with asyncio.timeout(s.bg_removal_timeout_sec or 20):
            return await bg.remove_background(image=png)
    except Exception as exc:  # noqa: BLE001 — вырезка не роняет пэкшот
        _log.warning("autopost: cutout failed #%s (%s)", product_id, type(exc).__name__)
        return None


async def run(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    s: Settings,
    provider: PackshotProvider | None,
    *,
    post_id: int,
    product_id: int,
    token: str,
    bg: BgRemovalProvider | None = None,
) -> str:
    """Пэкшот одной вещи. Возвращает исход строкой (логи и тесты): `stale` | `done` | `failed`.
    `bg` — локальная вырезка фона после пэкшота (§14.1); без неё файл остаётся на белом."""
    prod = await _current(sm, post_id, product_id, token)
    if prod is False:
        return "stale"
    if not isinstance(prod, ShopProduct):
        return await _fail(sm, post_id, product_id, token, "товара больше нет")
    frame = shop_frames.wardrobe_frame(prod)
    if frame is None:
        return await _fail(sm, post_id, product_id, token, "у товара нет фото")
    crop = (
        shop_frames.crop_fraction(frame.box, pad=s.shop_frames_crop_pad)
        if frame.box is not None
        else None
    )
    try:
        raw = await wardrobe_service.shop_frame_bytes(storage, frame, max_bytes=s.max_photo_bytes)
        if raw is None:
            return await _fail(sm, post_id, product_id, token, "фото товара не скачалось")
        img = await process_image_full_async(
            raw, s.image_max_dimension, extra_formats=FEED_EXTRA_FORMATS, crop=crop
        )
    except Exception as exc:  # noqa: BLE001 — сгинувший ключ, CDN, не-картинка
        _log.warning("autopost: packshot frame failed #%s (%s)", product_id, type(exc).__name__)
        return await _fail(sm, post_id, product_id, token, "фото товара не читается")

    paid = False
    if frame.packshot:
        # Кадр магазина уже пэкшот (`packshot_fit` высокий): платить fashn не за что.
        shot = img.data
    else:
        if provider is None:
            return await _fail(sm, post_id, product_id, token, "пэкшоты выключены")
        try:
            async with asyncio.timeout(s.bg_removal_packshot_timeout_sec or 60):
                shot = await provider.run(
                    image=img.data,
                    mime=img.content_type,
                    garment=GarmentHint(title=prod.title, category_key=prod.category_key),
                )
            paid = True
        except Exception as exc:  # noqa: BLE001 — любой отказ fashn = failed с причиной
            _log.warning("autopost: packshot fashn failed #%s (%s)", product_id, type(exc).__name__)
            # Задача принята fashn и оплачена, а кадр не дошёл (бюджет поллинга, скачивание) —
            # расход пишется всё равно. Внешний `asyncio.timeout` (TimeoutError) провайдер не
            # размечает: его бюджет строго меньше внешнего, так что сюда доходит редкий зависший
            # submit/скачивание — расход по нему не пишется (спека §12.4).
            charged = isinstance(exc, PackshotError) and exc.charged
            return await _fail(
                sm,
                post_id,
                product_id,
                token,
                f"fashn не сделал пэкшот ({type(exc).__name__})",
                paid=charged,
            )
    key = ps.key_for(post_id, product_id)
    try:
        png = await asyncio.to_thread(_to_png, shot)
        if bg is not None:
            cut = await _cutout(bg, png, s, product_id)
            if cut is not None:
                png = cut
        dims = await asyncio.to_thread(scene.image_size, png)
        await storage.put(key, png, "image/png")
    except Exception as exc:  # noqa: BLE001
        _log.warning("autopost: packshot store failed #%s (%s)", product_id, type(exc).__name__)
        return await _fail(sm, post_id, product_id, token, "пэкшот не сохранился", paid=paid)
    return await _done(sm, storage, post_id, product_id, token, key, paid=paid, dims=dims)


def _usage(session: AsyncSession, post_id: int) -> None:
    session.add(FeatureUsage(feature=USAGE_FEATURE, user_id=None, calls=1, ref_id=post_id))


async def _fail(
    sm: async_sessionmaker[AsyncSession],
    post_id: int,
    product_id: int,
    token: str,
    error: str,
    *,
    paid: bool = False,
) -> str:
    async with sm() as session:
        p = await session.scalar(
            select(AutopostPost).where(AutopostPost.id == post_id).with_for_update()
        )
        if paid:
            _usage(session, post_id)
        if p is not None:
            entry = (p.packshots or {}).get(str(product_id))
            if isinstance(entry, dict) and entry.get("token") == token:
                state = dict(p.packshots)
                state[str(product_id)] = {**entry, "status": ps.FAILED, "error": error[:200]}
                p.packshots = state
                svc._touch(p)
        await session.commit()
    return "failed"


@dataclass(frozen=True)
class _Rendered:
    image_key: str
    scene_key: str | None
    photos: list[bytes]


@dataclass(frozen=True)
class _RenderInput:
    """Что нужно перерисовке сверх ключей пэкшотов: состав по слотам, раскладка и её отпечаток
    на момент решения (применяется, только если раскладка не сдвинулась)."""

    members: list[tuple[int, str]]
    layout: dict[str, Any] | None
    layout_sig: str


def _render_input(p: AutopostPost, pl: PostLook | None) -> _RenderInput:
    return _RenderInput(
        members=svc.look_members(pl) if pl is not None else [],
        layout=p.layout,
        layout_sig=scene.signature(p.layout),
    )


async def _render_from(
    storage: StorageProvider,
    creative: AutopostCreativeTemplate | None,
    keys: list[str | None],
    values: dict[str, str | None],
    inp: _RenderInput,
    post_id: int,
) -> tuple[_Rendered | None, str | None]:
    """Креатив из пэкшотов: (результат, None) или (None, причина словами для CRM). У шаблона с
    холстом (§14.2) сюда же — сцена для приложения и автораскладка (или дельты модератора)."""
    if creative is None:
        return None, "нет шаблона креатива: собери образ заново"
    try:
        photos: list[bytes] = []
        for k in keys:
            if not k:
                raise render.RenderError("нет файла пэкшота")
            photos.append(await storage.get(k))
        image_key, scene_key = await svc.render_look(
            storage,
            creative,
            photos,
            values,
            members=inp.members,
            layout=inp.layout,
            post_id=post_id,
        )
        return _Rendered(image_key, scene_key, photos), None
    except Exception as exc:  # noqa: BLE001 — сбой рендера виден в CRM, повтор «Пэкшотить»
        _log.warning("autopost: packshot re-render failed (%s)", type(exc).__name__)
        return None, f"креатив из пэкшотов не собрался ({type(exc).__name__})"


def _apply_render(
    p: AutopostPost,
    state: dict[str, Any],
    ids: list[int],
    rendered: _Rendered,
    inp: _RenderInput,
) -> tuple[str | None, str | None]:
    """Записать перерисованный креатив (и сцену) в пост под локом. Возвращает прежние ключи
    креатива и сцены — удалить после коммита."""
    old_image, old_scene = p.image_key, p.scene_key
    p.image_key = rendered.image_key
    p.scene_key = rendered.scene_key
    state[ps.RENDERED] = rendered.image_key
    state[ps.RENDERED_LAYOUT] = inp.layout_sig if rendered.scene_key else None
    if rendered.scene_key and p.layout is None:
        p.layout = {"auto": True, "items": []}  # §14.2: после последнего пэкшота — автораскладка
    state.update(svc.with_dims(state, ids, rendered.photos))
    p.fail_reason = None
    return old_image, old_scene


async def _discard(storage: StorageProvider, rendered: _Rendered | None) -> None:
    """Опоздавший рендер (пост сдвинулся за время сборки) — файлы не нужны."""
    if rendered is not None:
        await svc._delete_files(storage, [k for k in (rendered.image_key, rendered.scene_key) if k])


async def _done(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    post_id: int,
    product_id: int,
    token: str,
    key: str,
    *,
    paid: bool,
    dims: tuple[int, int] | None = None,
) -> str:
    """Записать готовый пэкшот. Если он последний в образе черновика — сначала перерисовать
    креатив из пэкшотов и записать всё одним коммитом: иначе CRM на миг увидела бы «все готовы»
    со старым креативом.

    «Последний» решается на шаге 1 по чтению соседей, и две вещи, закончившие одновременно,
    обе могут решить, что не последние. Поэтому на шаге 3, уже под локом и после своей записи,
    вещь заново смотрит, готовы ли все и из пэкшотов ли креатив, — и если нет, зовёт
    `ensure_rendered` (вторая по коммиту вещь видит обе готовыми всегда: лок их упорядочивает)."""
    # 1) Под локом: расход (деньги потрачены при любом исходе), актуальность, нужна ли перерисовка.
    async with sm() as session:
        p = await session.scalar(
            select(AutopostPost).where(AutopostPost.id == post_id).with_for_update()
        )
        if paid:
            _usage(session, post_id)
        if p is None:
            await session.commit()
            return "stale"
        entry = (p.packshots or {}).get(str(product_id))
        if not isinstance(entry, dict) or entry.get("token") != token:
            await session.commit()
            return "stale"
        pl = await session.get(PostLook, p.post_look_id) if p.post_look_id else None
        ids = ps.member_ids(pl.members) if pl is not None else []
        now = _now()
        others = [pid for pid in ids if pid != product_id]
        last = p.status == AutopostStatus.DRAFT.value and all(
            ps.member(p.packshots, pid, now).status == ps.DONE for pid in others
        )
        creative = (
            await session.get(AutopostCreativeTemplate, p.creative_template_id)
            if last and p.creative_template_id
            else None
        )
        before = ps.snapshot(p.packshots, others, now)
        other_keys = {pid: ps.member(p.packshots, pid, now).key for pid in others}
        values = dict((p.data or {}).get("values") or {})
        inp = _render_input(p, pl)
        await session.commit()

    # 2) Перерисовка вне транзакции (S3 и CPU).
    rendered: _Rendered | None = None
    render_error: str | None = None
    if last:
        rendered, render_error = await _render_from(
            storage,
            creative,
            [key if pid == product_id else other_keys[pid] for pid in ids],
            values,
            inp,
            post_id,
        )

    # 3) Итог под локом, только если метка, соседи и раскладка не сдвинулись.
    old_image: str | None = None
    old_scene: str | None = None
    applied = False
    need_render = False
    async with sm() as session:
        p = await session.scalar(
            select(AutopostPost).where(AutopostPost.id == post_id).with_for_update()
        )
        entry = (p.packshots or {}).get(str(product_id)) if p is not None else None
        if p is not None and isinstance(entry, dict) and entry.get("token") == token:
            now = _now()
            state = dict(p.packshots)
            state[str(product_id)] = {
                **entry,
                "status": ps.DONE,
                "key": key,
                "error": None,
                "finished_at": now.isoformat(),
                "w": dims[0] if dims else None,
                "h": dims[1] if dims else None,
            }
            recorded_failure = False
            same_layout = scene.signature(p.layout) == inp.layout_sig
            if last and same_layout and ps.snapshot(state, others, now) == before:
                if rendered is not None and p.status == AutopostStatus.DRAFT.value:
                    old_image, old_scene = _apply_render(p, state, ids, rendered, inp)
                    applied = True
                elif render_error is not None:
                    p.fail_reason = render_error[:300]
                    recorded_failure = True
            # §12.4: гонка последних вещей — после своей записи все готовы, а креатив не из
            # пэкшотов (сосед дописался между шагами 1 и 3, или соседи сдвинулись за рендер).
            # Сбой рендера, только что записанный, не повторяем: повтор — кнопкой в CRM.
            need_render = (
                not applied
                and not recorded_failure
                and p.status == AutopostStatus.DRAFT.value
                and ps.all_done(state, ids, now)
                and not ps.ready(state, ids, now, p.image_key)
            )
            p.packshots = state
            svc._touch(p)
        await session.commit()
    if not applied:
        await _discard(storage, rendered)
    await svc._delete_files(storage, [k for k in (old_image, old_scene) if k])
    if need_render:
        await ensure_rendered(sm, storage, post_id)
    return "done"


async def ensure_rendered(
    sm: async_sessionmaker[AsyncSession], storage: StorageProvider, post_id: int
) -> str:
    """Перерисовать креатив образа из пэкшотов, если все готовы, а креатив не из них.

    Идемпотентно и безопасно при параллельных вызовах: решение и применение — под локом поста,
    рендер — вне транзакции; применяется, только если отпечаток вещей (статус, ключ, попытка) не
    сдвинулся и креатив всё ещё не из пэкшотов. Опоздавший рендер удаляется.
    Исход: `noop` | `rendered` | `failed` | `stale`."""
    async with sm() as session:
        p = await session.scalar(
            select(AutopostPost).where(AutopostPost.id == post_id).with_for_update()
        )
        if (
            p is None
            or p.status != AutopostStatus.DRAFT.value
            or p.kind != AutopostKind.DAILY_LOOK.value
        ):
            await session.commit()
            return "noop"
        pl = await session.get(PostLook, p.post_look_id) if p.post_look_id else None
        ids = ps.member_ids(pl.members) if pl is not None else []
        now = _now()
        if not ps.all_done(p.packshots, ids, now) or ps.ready(p.packshots, ids, now, p.image_key):
            await session.commit()
            return "noop"
        before = ps.snapshot(p.packshots, ids, now)
        keys = [ps.member(p.packshots, pid, now).key for pid in ids]
        creative = (
            await session.get(AutopostCreativeTemplate, p.creative_template_id)
            if p.creative_template_id
            else None
        )
        values = dict((p.data or {}).get("values") or {})
        inp = _render_input(p, pl)
        await session.commit()

    rendered, render_error = await _render_from(storage, creative, keys, values, inp, post_id)

    old_image: str | None = None
    old_scene: str | None = None
    applied = False
    outcome = "stale"
    async with sm() as session:
        p = await session.scalar(
            select(AutopostPost).where(AutopostPost.id == post_id).with_for_update()
        )
        if p is not None and p.status == AutopostStatus.DRAFT.value:
            now = _now()
            same = (
                ps.snapshot(p.packshots, ids, now) == before
                and scene.signature(p.layout) == inp.layout_sig
            )
            if same and not ps.ready(p.packshots, ids, now, p.image_key):
                state = dict(p.packshots or {})
                if rendered is not None:
                    old_image, old_scene = _apply_render(p, state, ids, rendered, inp)
                    applied = True
                    outcome = "rendered"
                elif render_error is not None:
                    p.fail_reason = render_error[:300]
                    outcome = "failed"
                p.packshots = state
                svc._touch(p)
        await session.commit()
    if not applied:
        await _discard(storage, rendered)
    await svc._delete_files(storage, [k for k in (old_image, old_scene) if k])
    return outcome
