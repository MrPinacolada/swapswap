"""Нить: ответ, свип зависших, память (волна 4, `18-wave4-spec.md` шаги 1–3).

Ответ забирается условным UPDATE `queued → answering`: повторная доставка задачи ARQ не делает
второй платный вызов. Согласие на сервисы за рубежом проверяется ещё раз перед вызовом
провайдера; отозвали — `failed(consent)`. Готовый ответ — сообщением по сокету в комнату
человека; пуш — только если приложение в фоне и её нет на экране Нити (1.6).
"""

from __future__ import annotations

import contextlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import SessionFactory
from app.core.redis import redis as app_redis
from app.models.new_accent import StylistMessage
from app.models.user import User
from app.schemas.shop import ShopViewIn
from app.services import (
    analytics,
    consent_gate,
    presence,
    push_service,
    shop_signal_service,
    style_service,
)
from app.services.storage import StorageProvider, make_storage
from app.services.stylist import answer, memory, prompt, quota, reports, thread
from app.services.stylist.provider import ProviderError, StylistProvider, make_provider
from app.services.weather import WeatherProvider, make_weather_provider
from app.ws.manager import manager

_log = logging.getLogger(__name__)


async def _send(user_id: int, message: dict[str, Any]) -> None:
    with contextlib.suppress(Exception):
        await manager.send_to_user(user_id, message)


async def _fail(
    sm: async_sessionmaker[AsyncSession], answer_id: int, reason: str
) -> StylistMessage | None:
    async with sm() as s, s.begin():
        row = await s.get(StylistMessage, answer_id, with_for_update=True)
        if row is None or row.status in ("done", "failed"):
            return None
        row.status = "failed"
        row.payload = {**(row.payload or {}), "failure": reason}
        # 9.3: доля ошибок — серверным событием, без текстов.
        analytics.emit(s, "stylist_error", props={"reason": reason}, actor=row.user_id)
        return row


async def run_stylist_answer(ctx: dict[str, Any], answer_id: int) -> None:
    settings = get_settings()
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    redis = ctx.get("app_redis") or app_redis
    storage: StorageProvider = ctx.get("storage") or make_storage(settings)
    provider: StylistProvider = ctx.get("stylist_provider") or make_provider(settings)
    weather_provider: WeatherProvider = ctx.get("weather_provider") or make_weather_provider(
        settings
    )

    async with sm() as s, s.begin():
        user_id = await s.scalar(
            update(StylistMessage)
            .where(StylistMessage.id == answer_id, StylistMessage.status == "queued")
            .values(status="answering")
            .returning(StylistMessage.user_id)
        )
    if user_id is None:
        _log.info("stylist answer=%s: не в очереди, не оживляем", answer_id)
        return

    async def status(step: str) -> None:
        await _send(user_id, {"type": "stylist:status", "message_id": answer_id, "step": step})

    try:
        async with sm() as session:
            ans = await session.get(StylistMessage, answer_id)
            user = await session.get(User, user_id)
            if ans is None or user is None or user.deleted_at is not None:
                return
            p = ans.payload or {}
            question = await session.get(StylistMessage, int(p.get("reply_to") or 0))
            if question is None:
                await _fail(sm, answer_id, "provider")
                return
            if not p.get("refine_of") and not consent_gate.foreign_allowed(user, "stylist"):
                if await _fail(sm, answer_id, "consent"):
                    await _send(
                        user_id,
                        {"type": "stylist:failed", "message_id": answer_id, "reason": "consent"},
                    )
                return
            outcome = await answer.produce(
                session,
                sm,
                redis,
                settings,
                provider,
                weather_provider,
                user,
                question,
                ans,
                status=status,
                storage=storage,
            )
            await session.rollback()  # чтение закончено; запись — своей транзакцией ниже
    except answer.ConsentRevoked:
        if await _fail(sm, answer_id, "consent"):
            await _send(
                user_id, {"type": "stylist:failed", "message_id": answer_id, "reason": "consent"}
            )
        return
    except ProviderError as exc:
        _log.warning("stylist answer=%s provider failed: %s", answer_id, exc.reason)
        if await _fail(sm, answer_id, "provider"):
            await _send(
                user_id, {"type": "stylist:failed", "message_id": answer_id, "reason": "provider"}
            )
        return
    except Exception:
        _log.exception("stylist answer=%s crashed", answer_id)
        if await _fail(sm, answer_id, "provider"):
            await _send(
                user_id, {"type": "stylist:failed", "message_id": answer_id, "reason": "provider"}
            )
        return

    prefs_changed = False
    async with sm() as s, s.begin():
        # Порядок замков как у реакций и очистки: сначала человек, потом строка ответа.
        await thread.lock(s, user_id)
        row = await s.get(StylistMessage, answer_id, with_for_update=True)
        if row is None or row.status != "answering":
            return  # очистили переписку или свип успел — ответ не воскрешаем
        p = dict(row.payload or {})
        p.update(
            {
                "looks": outcome.looks,
                "shop_line": outcome.shop_line,
                "chips": outcome.chips,
                "model": outcome.model,
                "prompt_v": prompt.PROMPT_V,
                "scope": outcome.scope,
                "ask": outcome.ask,
                "basis": outcome.basis,
            }
        )
        if outcome.fallback:
            p["fallback"] = outcome.fallback
        if outcome.prefs:
            p["prefs"] = outcome.prefs
        row.payload = p
        row.kind = outcome.kind
        row.text = outcome.text
        row.status = "done"
        dropped: str | None = None
        if outcome.drop_photo:
            # Шаг 4: в кадре ребёнок — фото удаляется сразу, в вопросе «фото удалено».
            q_row = await s.get(StylistMessage, int(p.get("reply_to") or 0), with_for_update=True)
            if q_row is not None:
                qp = dict(q_row.payload or {})
                dropped = qp.pop("photo_key", None)
                qp["photo_gone"] = True
                q_row.payload = qp
        # Шаг 7.2 п. 1: сказанное о вкусе — слой Нити в лупе.
        prefs_changed = await memory.save_prefs(s, user_id, outcome.prefs)
        analytics.emit(
            s,
            "stylist_answer",
            props=_answer_props(outcome, row.created_at),
            actor=user_id,
        )
        if outcome.counted:
            q = quota.Quota(
                plan=p.get("plan") or "free",
                period_key=str(p.get("period_key") or ""),
                left=None,
                period_end=None,
            )
            await quota.count_answer(s, user_id=user_id, answer_id=answer_id, q=q)
        read = (await thread.read_messages(s, storage, user_id, [row]))[0]
    await _send(user_id, {"type": "stylist:answer", "message": read.model_dump(mode="json")})
    if dropped:
        with contextlib.suppress(Exception):
            await storage.delete(str(dropped))
    if prefs_changed:
        await style_service.forget(redis, user_id)
    await _shown_products(sm, redis, settings, user_id, outcome.looks, outcome.shop_line)
    if outcome.looks:
        await _auto_on_me(sm, redis, storage, settings, user_id, answer_id)
        await _entry_first_look(sm, redis, storage, settings, user_id)
    await _after_answer(sm, redis, user_id, answer_id)


async def _shown_products(
    sm: async_sessionmaker[AsyncSession],
    redis: Any,
    settings: Settings,
    user_id: int,
    looks: list[dict[str, Any]],
    shop_line: dict[str, Any] | None,
) -> None:
    """Вещи магазина в ответе — показы `shop_views` с `ui='stylist'` (7.2 п. 3): лента учится и
    на них и не повторяет сразу то, что она только что видела у Нити."""
    if not settings.feed_signals_enabled:
        return
    pids = {
        int(m["pid"])
        for look in looks
        for m in look.get("members") or ()
        if m.get("pid") and m.get("role") in ("fill", "complement")
    }
    if shop_line and shop_line.get("pid"):
        pids.add(int(shop_line["pid"]))
    if not pids:
        return
    try:
        async with sm() as s, s.begin():
            await shop_signal_service.record_views(
                s,
                redis,
                user_id=user_id,
                views=[ShopViewIn(product_id=pid, ui="stylist") for pid in sorted(pids)],
            )
    except Exception:  # noqa: BLE001 — сигнал, ответ уже доставлен
        _log.warning("stylist shown products failed user=%s", user_id, exc_info=True)


def _t_bucket(seconds: float) -> str:
    if seconds < 10:
        return "lt10"
    if seconds < 20:
        return "10_20"
    if seconds < 45:
        return "20_45"
    return "gt45"


def _answer_props(outcome: answer.Outcome, created_at: datetime) -> dict[str, Any]:
    """`stylist_answer` (9.3): для p95, доли образов с вещью магазина и стоимости — без текстов."""
    model = (outcome.model or "").lower()
    shop = sum(
        1
        for look in outcome.looks
        for m in look.get("members") or ()
        if m.get("role") in ("fill", "complement", "saved")
    )
    return {
        "model": "sonnet" if "sonnet" in model else "haiku" if "haiku" in model else "template",
        "t_bucket": _t_bucket((datetime.now(UTC) - created_at).total_seconds()),
        "looks": len(outcome.looks),
        "basis": outcome.basis,
        "shop_items": shop,
        "kind": outcome.kind,
    }


async def _auto_on_me(
    sm: async_sessionmaker[AsyncSession],
    redis: Any,
    storage: StorageProvider,
    settings: Settings,
    user_id: int,
    answer_id: int,
) -> None:
    """Pro (SPEC-2, шаг 12): первый образ ответа рисуется на ней сам, до трёх в сутки. Любой отказ
    (нет фигуры, бюджет выбран, идёт другая примерка, сбой) молчит: в чате остаётся кнопка."""
    from app.services.stylist import on_me
    from app.workers.enqueue import enqueue_bg_removal, enqueue_tryon_saved

    if redis is None:
        return
    try:
        async with sm() as s:
            user = await s.get(User, user_id)
            if user is None or not await on_me.auto_allowed(s, redis, settings, user):
                return
            added = await on_me.start(
                s,
                redis,
                sm,
                storage,
                settings,
                enqueue_tryon_saved,
                user=user,
                answer_id=answer_id,
                n=0,
                auto=True,
            )
        for wid in added:
            with contextlib.suppress(Exception):
                await enqueue_bg_removal(wid)
    except Exception as exc:  # noqa: BLE001
        _log.info("stylist auto on-me skipped user=%s answer=%s: %s", user_id, answer_id, exc)


async def _entry_first_look(
    sm: async_sessionmaker[AsyncSession],
    redis: Any,
    storage: StorageProvider,
    settings: Settings,
    user_id: int,
) -> None:
    """Вход 3 (SPEC-3, шаг 14): ответ по мудборду готов, а она уже нажала «Смотреть образы» —
    первый образ рисуется на ней. Не вход или рано — ничего."""
    from app.services import onboarding3
    from app.workers.enqueue import enqueue_tryon_saved

    if redis is None:
        return
    try:
        await onboarding3.start_first_look(
            sm, redis, storage, settings, enqueue_tryon_saved, user_id
        )
    except Exception as exc:  # noqa: BLE001
        _log.info("stylist entry first look skipped user=%s: %s", user_id, exc)


async def _after_answer(
    sm: async_sessionmaker[AsyncSession], redis: Any, user_id: int, answer_id: int
) -> None:
    """Пуш — только если её нет на экране Нити (приложение открыто — `skip_active`), и память."""
    viewing = False
    with contextlib.suppress(Exception):
        viewing = bool(await redis.exists(presence.stylist_view_key(user_id)))
    if not viewing:
        await push_service.notify(
            sm,
            user_ids=[user_id],
            event_type="stylist:answered",
            entity_id=answer_id,
            dedup=f"stylist:{answer_id}",
            skip_active=True,
        )
    from app.workers.enqueue import enqueue_stylist_memory

    with contextlib.suppress(Exception):
        await enqueue_stylist_memory(user_id)


async def sweep_stuck_stylist(ctx: dict[str, Any]) -> int:
    """Зависшие ответы (воркер убит, задача потерялась): `queued` / `answering` старше
    `stylist_answer_stale_sec` → `failed(timeout)`; клиент сдался на 60-й секунде."""
    settings = get_settings()
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.stylist_answer_stale_sec)
    async with sm() as s:
        rows = (
            await s.execute(
                select(StylistMessage.id, StylistMessage.user_id).where(
                    StylistMessage.author_kind == "nit",
                    StylistMessage.status.in_(("queued", "answering")),
                    StylistMessage.created_at < cutoff,
                )
            )
        ).all()
    swept = 0
    for answer_id, user_id in rows:
        if await _fail(sm, answer_id, "timeout"):
            swept += 1
            await _send(
                user_id, {"type": "stylist:failed", "message_id": answer_id, "reason": "timeout"}
            )
    return swept


async def sweep_stylist_photo_orphans(ctx: dict[str, Any]) -> int:
    """Фото, загруженные к вопросу и не отправленные за 15 минут (шаг 4): объект удаляется, если
    его не взял ни один вопрос. Взятые живут по сроку хранения фото из вопросов."""
    settings = get_settings()
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    redis = ctx.get("app_redis") or app_redis
    storage: StorageProvider = ctx.get("storage") or make_storage(settings)
    try:
        raw = await redis.zrangebyscore(
            thread.PENDING_PHOTOS, "-inf", datetime.now(UTC).timestamp(), start=0, num=200
        )
    except Exception:  # noqa: BLE001 — Valkey лёг; следующий прогон доберёт
        _log.warning("stylist photo orphans: valkey read failed", exc_info=True)
        return 0
    keys = [k.decode() if isinstance(k, bytes) else str(k) for k in raw]
    if not keys:
        return 0
    async with sm() as s:
        taken = set(
            await s.scalars(
                select(StylistMessage.payload["photo_key"].as_string()).where(
                    StylistMessage.payload["photo_key"].as_string().in_(keys)
                )
            )
        )
    removed = 0
    for key in keys:
        if key not in taken:
            with contextlib.suppress(Exception):
                await storage.delete(key)
                removed += 1
        with contextlib.suppress(Exception):
            await redis.zrem(thread.PENDING_PHOTOS, key)
    return removed


async def run_stylist_memory(ctx: dict[str, Any], user_id: int) -> None:
    """Память Нити (3.4): одна на серию вопросов (`_job_id` + отложенный запуск в `enqueue`)."""
    settings = get_settings()
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    provider: StylistProvider = ctx.get("stylist_provider") or make_provider(settings)
    try:
        await memory.update(sm, settings, provider, user_id)
    except ProviderError as exc:
        _log.warning("stylist memory user=%s provider failed: %s", user_id, exc.reason)


async def sweep_stylist_retention(ctx: dict[str, Any]) -> tuple[int, int]:
    """Раз в сутки (1.8, 5.2): фото из вопросов старше `stylist_photo_ttl_days` — объект удаляется,
    в сообщении «фото удалено»; жалобы старше `stylist_report_keep_days` — строки удаляются."""
    settings = get_settings()
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    storage: StorageProvider = ctx.get("storage") or make_storage(settings)
    cutoff = datetime.now(UTC) - timedelta(days=settings.stylist_photo_ttl_days)
    photos = 0
    async with sm() as s, s.begin():
        rows = list(
            await s.scalars(
                select(StylistMessage).where(
                    StylistMessage.author_kind == "user",
                    StylistMessage.created_at < cutoff,
                    StylistMessage.payload["photo_key"].as_string().is_not(None),
                )
            )
        )
        keys: list[str] = []
        for row in rows:
            p = dict(row.payload or {})
            key = p.pop("photo_key", None)
            if key:
                keys.append(str(key))
            p["photo_gone"] = True
            row.payload = p
            photos += 1
        removed = await reports.sweep(s, settings)
    for key in keys:
        with contextlib.suppress(Exception):
            await storage.delete(key)
    return photos, removed
