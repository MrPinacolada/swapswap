"""Вход через мудборд v4 (`moodboard-v4-2026-11-18/SPEC.md`, шаг 4; до 19.11 — вход 3, SPEC-3):
что делает сервер между экранами.

Шаги клиента: стили → «о себе» → границы → фото (`photo`) → мудборды (`boards`) → Нить и первый
образ (`nit`) → «Сегодня» (`POST /onboarding/complete`). Сервер:

- `photo → boards` ставит бесплатную тройку входа (ручка `PUT /onboarding/state`);
- тройка готова (воркер мудборда) — сам задаёт Нити вопрос «По твоему мудборду», пока она смотрит
  мудборды (`thread.ask_by_collage`): ответ не тратит лимит и не считается её действием;
- «Дальше» на мудбордах (`boards → nit`) — нет вопроса, задаёт его без тройки (опора — ответы
  анкеты) и просит первый образ на ней;
- ответ готов и первый образ попрошен — первый образ ответа рисуется на ней одним запросом
  (`on_me.start(entry=True)`): грант входа по номеру и суточный потолок входа те же, неделю
  бесплатной не тратит, расход — частью `onboarding`;
- каждый шаг — серверное `onboarding_step {step, outcome, ms}`; замеры «фото → мудборды»
  (шаг `boards`) и «мудборды → первый образ» (шаг `first_look`).

Состояние — в `users.onboarding_state` (`answer_id`, `build_id`, `want_look`, `first_look`,
`step_at`, `nit_at`), запись — `onboarding2_service.merge_state` под локом входа.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.new_accent import StylistMessage
from app.models.user import User
from app.services import analytics, free_grants, onboarding2_service
from app.services.storage import StorageProvider
from app.services.stylist import thread

_log = logging.getLogger("swap.onboarding3")

#: Исходы первого образа в состоянии входа.
FIRST_LOOK_STATES: Final = ("started", "grant_used", "daily_cap", "no_figure", "failed")

Enqueue = Callable[..., Awaitable[None]]


def _ms_since(iso: object) -> int | None:
    if not isinstance(iso, str):
        return None
    try:
        return max(0, int((datetime.now(UTC) - datetime.fromisoformat(iso)).total_seconds() * 1000))
    except ValueError:
        return None


def emit_step(
    session: AsyncSession,
    user: User,
    step: str,
    outcome: str,
    since: object,
    extra: dict[str, int] | None = None,
) -> None:
    """Серверный шаг входа (SPEC-0-1, 1.5; E7): время от начала шага до исхода. Вход v4 (шаг 8):
    `outcome` — `done` (вперёд), `back` (назад внутри анкеты), `photos` / `no_photos` (с фото или
    без), `ready` (тройка готова, пока она на экране мудбордов); `extra` — счётчики шага."""
    props: dict[str, Any] = {"step": step, "outcome": outcome, **(extra or {})}
    ms = _ms_since(since)
    if ms is not None:
        props["ms"] = ms
    analytics.emit(session, "onboarding_step", props=props, actor=user.id)


async def _answer(session: AsyncSession, user_id: int, answer_id: int) -> StylistMessage | None:
    row = await session.get(StylistMessage, answer_id)
    return row if row is not None and row.user_id == user_id else None


def _in_v4(user: User, *steps: str) -> dict[str, Any] | None:
    st = onboarding2_service.state_of(user)
    if st.get("flow") != onboarding2_service.FLOW_V4 or st["step"] not in steps:
        return None
    return st


async def on_collage_ready(
    sm: async_sessionmaker[AsyncSession], settings: Settings, user_id: int, build_id: int
) -> int | None:
    """Тройка входа готова (воркер мудборда). → id ответа Нити, который надо поставить в очередь."""
    async with sm() as session, session.begin():
        await onboarding2_service.lock(session, user_id)
        user = await session.get(User, user_id)
        if user is None:
            return None
        st = _in_v4(user, "boards", "nit")
        if st is None:
            return None
        if st.get("answer_id"):
            # Пересборка, пока она ещё на экране мудбордов: Нить отвечает по новой тройке (SPEC-3
            # 14.2; tester 17.11, находка 2). Ушла к Нити — ответ уже на экране, не меняем.
            if st["step"] != "boards" or st.get("build_id") == build_id:
                return None
        sent = await thread.ask_by_collage(session, settings, user, build_id)
        patch: dict[str, Any] = {"build_id": build_id}
        if sent is not None:
            patch["answer_id"] = sent.answer.id
        else:
            patch["answer_id"] = await _catalog_answer(session, user, build_id)
        await onboarding2_service.merge_state(session, user, patch)
        emit_step(session, user, "boards", "ready", st.get("step_at"))
        return sent.answer.id if sent is not None and sent.enqueue else None


async def go_nit(session: AsyncSession, settings: Settings, user: User) -> tuple[int | None, bool]:
    """Переход `boards → nit` сделан (ручка уже записала шаг). → (ответ в очередь или `None`,
    готов ли ответ уже — тогда первый образ ставит вызывающий). Коммит — у вызывающего."""
    st = onboarding2_service.state_of(user)
    patch: dict[str, Any] = {"want_look": True, "nit_at": datetime.now(UTC).isoformat()}
    to_enqueue: int | None = None
    answer_id = st.get("answer_id")
    if not answer_id:
        # Тройки ещё нет («Дальше, мудборды пришлю» или сбой): Нить отвечает по ответам анкеты.
        # Сборка входа заведена уже на `photo → boards` — в вопрос идёт только готовая.
        build_id = int(st.get("build_id") or 0)
        if build_id:
            from app.models.new_accent import MoodBuild

            build = await session.get(MoodBuild, build_id)
            if build is None or build.user_id != user.id or build.status != "done":
                build_id = 0
        sent = await thread.ask_by_collage(session, settings, user, build_id)
        if sent is not None:
            answer_id = sent.answer.id
            to_enqueue = answer_id if sent.enqueue else None
        else:
            answer_id = await _catalog_answer(session, user, build_id)
        patch["answer_id"] = answer_id
    await onboarding2_service.merge_state(session, user, patch)
    ready = False
    if answer_id and to_enqueue is None:
        answer = await _answer(session, user.id, int(answer_id))
        ready = answer is not None and answer.status == "done"
    return to_enqueue, ready


async def start_first_look(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    storage: StorageProvider,
    settings: Settings,
    enqueue: Enqueue,
    user_id: int,
) -> str | None:
    """Первый образ ответа на ней — один раз за вход. → исход в состоянии или `None` (рано)."""
    from app.core.errors import AppError
    from app.services.stylist import on_me

    async with sm() as session:
        async with session.begin():
            await onboarding2_service.lock(session, user_id)
            user = await session.get(User, user_id)
            if user is None:
                return None
            st = _in_v4(user, "nit", "done")
            if st is None or not st.get("want_look") or st.get("first_look"):
                return None
            answer_id = st.get("answer_id")
            answer = await _answer(session, user.id, int(answer_id)) if answer_id else None
            if answer is None or answer.status != "done" or answer.kind != "look":
                return None
            look_answer = answer.id
            if not settings.onboarding_tryon_enabled:
                # Выключатель примерки входа действует и на вход 3 (tester 17.11, LOW).
                await onboarding2_service.merge_state(session, user, {"first_look": "failed"})
                return "failed"
            outcome = "started"
            granted = await free_grants.claim(
                session, settings, phone=user.phone, kind="onboarding"
            )
            if not granted:
                outcome = "grant_used"
            elif not await onboarding2_service.take_daily_slot(
                redis, settings, now=datetime.now(UTC)
            ):
                await free_grants.release(session, settings, phone=user.phone, kind="onboarding")
                outcome = "daily_cap"
            await onboarding2_service.merge_state(session, user, {"first_look": outcome})
            if outcome != "started":
                emit_step(session, user, "first_look", outcome, st.get("nit_at"))
                return outcome
        try:
            added = await on_me.start(
                session,
                redis,
                sm,
                storage,
                settings,
                enqueue,
                user=user,
                answer_id=look_answer,
                n=0,
                entry=True,
            )
            # Вещи образа перенесены в Шкаф — вырезка фона, как у кнопки «На мне» (tester 17.11, 4).
            from app.workers.enqueue import enqueue_bg_removal

            for wid in added:
                try:
                    await enqueue_bg_removal(wid)
                except Exception:  # noqa: BLE001
                    _log.warning("onboarding3: bg removal not queued item=%s", wid)
        except AppError as exc:
            outcome = "no_figure" if exc.error == "model_required" else "failed"
            async with sm() as s2, s2.begin():
                fresh = await s2.get(User, user_id)
                if fresh is not None:
                    await free_grants.release(s2, settings, phone=fresh.phone, kind="onboarding")
                    await onboarding2_service.merge_state(s2, fresh, {"first_look": outcome})
                    emit_step(s2, fresh, "first_look", outcome, st.get("nit_at"))
            _log.info("onboarding3 first look user=%s: %s", user_id, exc.error)
            return outcome
    return "started"


async def _catalog_answer(session: AsyncSession, user: User, build_id: int) -> int:
    """Нить недоступна (выключена, кончились кредиты, нет согласия): три образа каталога под
    вещи коллажа или ответы анкеты, текст — шаблон, модель не зовётся (спека 13.2, ответ владельца
    17.11; tester 17.11, находка 5). Пара пишется сразу готовой. → id ответа."""
    from app.models.new_accent import MoodBuild
    from app.services.stylist import compose, texts

    client_id = f"collage:{build_id}"
    existing = await session.scalar(
        select(StylistMessage).where(
            StylistMessage.user_id == user.id, StylistMessage.client_msg_id == client_id
        )
    )
    if existing is not None:
        answer = await thread.answer_for(session, user.id, existing.id)
        if answer is not None:
            return answer.id
    build = await session.get(MoodBuild, build_id) if build_id else None
    mine = build is not None and build.user_id == user.id
    read = build.collage_read if mine and build is not None else None
    plan = build.plan if mine and build is not None and build.status == "done" else None
    from app.services import style_service

    # Лупа профиля: без разбора коллажа опора — цвета её ответов (tester 17.11, LOW).
    lens = await style_service.lens_for(session, None, user.id)
    composed = (
        await compose.plan_compose(session, user, plan, c=None, lens=lens, seed=user.id)
        if plan
        else None
    )
    if composed is None or not composed.looks:
        composed = await compose.collage_compose(
            session, user, read, c=None, lens=lens, seed=user.id
        )
    ctx = {"kind": "collage", "id": build_id, "label": thread.COLLAGE_LABEL}
    question = StylistMessage(
        user_id=user.id,
        author_kind="user",
        kind="text",
        text=thread.COLLAGE_LABEL,
        status="done",
        client_msg_id=client_id,
        payload={"sig": "collage", "context": ctx, "auto": "collage"},
    )
    session.add(question)
    await session.flush()
    answer = StylistMessage(
        user_id=user.id,
        author_kind="nit",
        kind="look" if composed.looks else "text",
        status="done",
        text=texts.COLLAGE_CATALOG,
        payload={
            "reply_to": question.id,
            "looks": compose.to_payload(composed),
            "shop_line": None,
            "chips": [],
            "basis": composed.basis,
            "auto": "collage",
            "fallback": "catalog",
        },
    )
    session.add(answer)
    await session.flush()
    return answer.id


def first_look_done(session: AsyncSession, user: User, *, ok: bool) -> None:
    """Кадр первого образа готов или не вышел (воркер примерки): замер «мудборды → первый образ»."""
    st = onboarding2_service.state_of(user)
    if st.get("flow") != onboarding2_service.FLOW_V4:
        return
    emit_step(session, user, "first_look", "done" if ok else "failed", st.get("nit_at"))
