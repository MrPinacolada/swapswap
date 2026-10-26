"""Память Нити (волна 4, `18-wave4-spec.md` 3.4).

Две части в `stylist_memory`:
- **факты** (`facts`) — пишет код, без модели: реакции на образы (♥ — состав словами и повод;
  «Не очень» — состав и причина, со счётом по причинам), что положила в Шкаф из ответов,
  последние задачи и поводы. Последних 10 ♥ и 10 «Не очень» достаточно, старое уходит;
- **выжимка** (`summary`) — быстрая модель по прошлой выжимке и новым сообщениям (не больше 20).

Выжимка — ПД того же режима, что переписка. Без дат совсем, без тела, здоровья, имён, мест, детей
и повелительных фраз: каждое обновление проходит проверку целиком
(`check.clean_memory_sentences`), а не только новое — так запрещённое не копится.

Гонка с «Очистить переписку»: задача, начатая до очистки, перед записью под блокировкой человека
проверяет, что её исходные сообщения ещё есть. Нет — запись отбрасывается.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import StylistMemory, StylistMessage
from app.models.user import User
from app.services import consent_gate
from app.services.stylist import check, prefs, prompt, quota, thread
from app.services.stylist.provider import StylistProvider, user_hash

FRESH_MAX = 20
KEEP_LIKES = 10
KEEP_MEH = 10
_SENT = re.compile(r"(?<=[.!?])\s+")


def _look_words(look: Mapping[str, Any]) -> str:
    return " + ".join(str(m.get("word") or "") for m in look.get("members") or ())


#: Причины «Не очень» словами — для блока реакций в запросе модели.
REASON_WORDS: dict[str, str] = {
    "not_my_style": "не мой стиль",
    "not_weather": "не по погоде",
    "too_bold": "слишком смело",
    "too_much_shop": "много из магазинов",
    "other": "другое",
}
#: Сколько последних реакций уходит модели: дальше они уже в выжимке, а запрос не пухнет.
REACTIONS_IN_PROMPT = 5


def reactions_block(facts: Mapping[str, Any]) -> str:
    """Её ♥ и «Не очень» на прошлые образы Нити — блоком для модели (волна 4, 3.4; сверка 25.10:
    факты писались, но в запрос не уходили). Только слова категорий и причины, без названий."""
    lines: list[str] = []
    for like in list(facts.get("likes") or ())[-REACTIONS_IN_PROMPT:]:
        words = prompt.clean(str(like.get("look") or ""), 120)
        if words:
            lines.append(f"нравится: {words}")
    for meh in list(facts.get("mehs") or ())[-REACTIONS_IN_PROMPT:]:
        words = prompt.clean(str(meh.get("look") or ""), 120)
        why = ", ".join(REASON_WORDS[r] for r in meh.get("reasons") or () if r in REASON_WORDS)
        if words:
            lines.append(f"не очень{f' ({why})' if why else ''}: {words}")
    return "<reactions>\n" + "\n".join(lines) + "\n</reactions>\n" if lines else ""


def facts_from(answers: list[StylistMessage], prev: Mapping[str, Any]) -> dict[str, Any]:
    """Факты по ответам треда: реакции, причины «Не очень» со счётом, задачи и поводы."""
    likes: list[dict[str, Any]] = []
    mehs: list[dict[str, Any]] = []
    reasons: dict[str, int] = {}
    tasks: list[str] = []
    occasions: list[str] = []
    for row in answers:
        p = row.payload or {}
        ask = p.get("ask") or {}
        if ask.get("task"):
            tasks.append(str(ask["task"]))
        occasion = ask.get("occasion")
        if occasion:
            occasions.append(str(occasion))
        for look in p.get("looks") or ():
            if look.get("reaction") == "like":
                like: dict[str, Any] = {"look": _look_words(look)}
                if occasion:
                    like["occasion"] = str(occasion)
                likes.append(like)
            elif look.get("reaction") == "meh":
                why = [str(r) for r in look.get("reasons") or ()]
                mehs.append({"look": _look_words(look), "reasons": why})
                for r in why:
                    reasons[r] = reasons.get(r, 0) + 1
    out = dict(prev)
    out["likes"] = likes[-KEEP_LIKES:]
    out["mehs"] = mehs[-KEEP_MEH:]
    out["meh_reasons"] = reasons
    out["tasks"] = tasks[-6:]
    out["occasions"] = occasions[-6:]
    # `prefs` (сказанное словами) пишет шаг 7 — сохраняем как есть.
    return out


async def rebuild_facts(session: AsyncSession, user_id: int) -> dict[str, Any]:
    answers = list(
        await session.scalars(
            select(StylistMessage)
            .where(
                StylistMessage.user_id == user_id,
                StylistMessage.author_kind == "nit",
                StylistMessage.status == "done",
            )
            .order_by(StylistMessage.id.desc())
            .limit(200)
        )
    )
    answers.reverse()
    row = await session.get(StylistMemory, user_id)
    return facts_from(answers, (row.facts if row else {}) or {})


def _clean_summary(raw: Mapping[str, Any]) -> tuple[str, dict[str, list[str]]]:
    summary = str(raw.get("summary") or "")
    kept = check.clean_memory_sentences(_SENT.split(summary))
    lists: dict[str, list[str]] = {}
    for key in ("likes", "dislikes", "occasions"):
        lists[key] = check.clean_memory_sentences(str(x) for x in raw.get(key) or ())
    return " ".join(kept)[:600], lists


async def update(
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    provider: StylistProvider,
    user_id: int,
) -> bool:
    """Обновить память: факты кодом, выжимку моделью. `False` — нечего или нельзя (согласие
    отозвано, переписку очистили посреди обновления)."""
    async with sm() as s:
        user = await s.get(User, user_id)
        if user is None or user.deleted_at is not None:
            return False
        row = await s.get(StylistMemory, user_id)
        since = row.last_message_id if row and row.last_message_id else 0
        fresh = list(
            await s.scalars(
                select(StylistMessage)
                .where(
                    StylistMessage.user_id == user_id,
                    StylistMessage.id > since,
                    StylistMessage.status == "done",
                )
                .order_by(StylistMessage.id.asc())
                .limit(FRESH_MAX)
            )
        )
        if not fresh:
            return False
        previous = row.summary if row else ""
        allowed = consent_gate.foreign_allowed(user, "stylist")
        q = await quota.quota(s, user)
    source_ids = [m.id for m in fresh]
    summary = previous
    lists: dict[str, list[str]] = {}
    if allowed and (settings.stylist_live or not settings.is_prod):
        lines = "\n".join(
            f"{'она' if m.author_kind == 'user' else 'нить'}: {prompt.clean(m.text, 300)}"
            for m in fresh
        )
        body = prompt.request(
            settings.stylist_model_fast,
            prompt.memory_messages(prompt.clean(previous, 600), lines),
            tool=prompt.MEMORY_TOOL,
            max_tokens=600,
            user_hash=user_hash(settings, user_id),
        )
        row_id: int | None = None
        if settings.stylist_provider == "anthropic":
            async with sm() as s, s.begin():
                usage = FeatureUsage(
                    feature="stylist_memory",
                    user_id=user_id,
                    calls=1,
                    provider="anthropic",
                    model=settings.stylist_model_fast,
                    part=quota.PART,
                    period_key=q.period_key,
                    plan=q.plan,
                )
                s.add(usage)
                await s.flush()
                row_id = usage.id
        res = await provider.call(body, tool=prompt.MEMORY_TOOL, timeout_sec=20.0)
        if row_id is not None and res.input_tokens is not None:
            async with sm() as s, s.begin():
                usage_row = await s.get(FeatureUsage, row_id)
                if usage_row is not None:
                    usage_row.input_tokens = res.input_tokens
                    usage_row.output_tokens = res.output_tokens
                    usage_row.cost_usd_micro = quota.cost_usd_micro(
                        settings,
                        settings.stylist_model_fast,
                        res.input_tokens,
                        res.output_tokens or 0,
                    )
        cleaned, lists = _clean_summary(res.tool_input)
        summary = cleaned or previous

    async with sm() as s, s.begin():
        await thread.lock(s, user_id)
        still = await s.scalar(
            select(func.count()).where(
                StylistMessage.user_id == user_id, StylistMessage.id.in_(source_ids)
            )
        )
        if not still:
            return False  # переписку очистили, пока шло обновление — не воскрешаем
        facts = await rebuild_facts(s, user_id)
        if lists:
            facts["summary_lists"] = lists
        stmt = pg_insert(StylistMemory).values(
            user_id=user_id, summary=summary, facts=facts, last_message_id=max(source_ids)
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[StylistMemory.user_id],
            set_={
                "summary": stmt.excluded.summary,
                "facts": stmt.excluded.facts,
                "last_message_id": stmt.excluded.last_message_id,
                "updated_at": func.now(),
            },
        )
        await s.execute(stmt)
    return True


async def _write_prefs(session: AsyncSession, user_id: int, layer: list[dict[str, Any]]) -> None:
    row = await session.get(StylistMemory, user_id)
    facts = {**((row.facts if row else None) or {}), "prefs": layer}
    stmt = pg_insert(StylistMemory).values(user_id=user_id, summary="", facts=facts)
    stmt = stmt.on_conflict_do_update(
        index_elements=[StylistMemory.user_id],
        set_={"facts": stmt.excluded.facts, "updated_at": func.now()},
    )
    await session.execute(stmt)
    if row is not None:
        session.expire(row)  # запись мимо ORM: следующее чтение в этой сессии — из базы


def _pairs(layer: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [(p.get("axis"), p.get("value"), p.get("polarity")) for p in layer]


async def save_prefs(session: AsyncSession, user_id: int, raw: list[dict[str, Any]]) -> bool:
    """Сказанное о вкусе в вопросе (7.2 п. 1) → слой Нити. `True` — слой изменился: вызывающий
    после commit сбрасывает лупу (`style_service.forget`), лента видит сказанное сразу."""
    new = prefs.normalize(raw)
    if not new:
        return False
    await thread.lock(session, user_id)
    row = await session.get(StylistMemory, user_id)
    prev = prefs.of(row.facts if row else None)
    merged = prefs.merge(prev, new)
    if _pairs(merged) == _pairs(prev):
        return False
    await _write_prefs(session, user_id, merged)
    return True


async def drop_prefs(
    session: AsyncSession, user_id: int, axis: str | None = None, value: str | None = None
) -> bool:
    """«Убрать» на «Что учитываю в образах»: одну пару или весь слой (7.5). Переписка и выжимка
    остаются — стирается только то, что идёт в подбор."""
    await thread.lock(session, user_id)
    row = await session.get(StylistMemory, user_id)
    prev = prefs.of(row.facts if row else None)
    kept = prefs.without(prev, axis, value)
    if _pairs(kept) == _pairs(prev):
        return False
    await _write_prefs(session, user_id, kept)
    return True


async def refresh_facts(session: AsyncSession, user_id: int) -> None:
    """Пересобрать факты кодом сразу после реакции — без модели и не трогая выжимку: реакции не
    новые сообщения, и задача памяти их бы не заметила."""
    facts = await rebuild_facts(session, user_id)
    stmt = pg_insert(StylistMemory).values(user_id=user_id, summary="", facts=facts)
    stmt = stmt.on_conflict_do_update(
        index_elements=[StylistMemory.user_id],
        set_={"facts": stmt.excluded.facts, "updated_at": func.now()},
    )
    await session.execute(stmt)
