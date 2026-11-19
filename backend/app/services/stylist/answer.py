"""Ответ Нити: разбор → сборка → ответ → проверка (волна 4, `18-wave4-spec.md` шаг 2).

| Шаг | Кто | Что |
| --- | --- | --- |
| 0 | код | Слова про вес, диеты, самоповреждение — готовый текст без модели |
| 1 | модель А | Свободный текст: тема, задача, повод, день, якоря, `own_only`, `prefs` |
| 2 | код | Не стиль — готовый текст; иначе сборка образов с каталогом (`compose`) |
| 3 | модель Б | «Почему так», строка магазина, чипы; новых вещей не выбирает |
| 4 | код | Проверка; нарушение — один повтор, второе — готовый текст поверх образов |

Уточнения («Ещё варианты», «Попроще»…) — без модели: подборщик с правкой и шаблон. Каждый вызов
провайдера — строка `feature_usage` до вызова, токены и стоимость — после (волна 0).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.enums import ShopProductStatus, WardrobeSourceType
from app.models.feature_usage import FeatureUsage
from app.models.look_item import LookItem
from app.models.new_accent import MoodBuild, StylistMemory, StylistMessage
from app.models.shop import ShopProduct
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import consent_gate, geo, style_service, taste_context, wardrobe_service, weather
from app.services.autopost import wording
from app.services.storage import StorageProvider
from app.services.stylist import check, chips, compose, prompt, quota, texts
from app.services.stylist import memory as stylist_memory
from app.services.stylist import prefs as stylist_prefs
from app.services.stylist.provider import ProviderError, StylistProvider, user_hash
from app.services.weather_score import Conditions, DayWeather, conditions_for_day

_log = logging.getLogger(__name__)

StatusCb = Callable[[str], Awaitable[None]]
_SHIFT_CHIPS = {"more", "simpler", "dressier", "warmer"}
_OCCASION_CHIPS = {"everyday", "office", "date", "party"}
HISTORY_N = 6


@dataclass
class Outcome:
    kind: str
    text: str
    looks: list[dict[str, Any]] = field(default_factory=list)
    shop_line: dict[str, Any] | None = None
    chips: list[str] = field(default_factory=list)
    #: Живой ответ в лимите (1.4): только `full`, только когда ответ написала модель.
    counted: bool = False
    model: str | None = None
    fallback: str | None = None
    scope: str = "style"
    #: Что разбор понял о задаче — для уточнений чипами.
    ask: dict[str, Any] = field(default_factory=dict)
    #: Сказанное о вкусе словами (шаг 7): слой Нити в лупе.
    prefs: list[dict[str, Any]] = field(default_factory=list)
    #: Фото вопроса удалить сразу (шаг 4: в кадре ребёнок) — после commit, вызывающим.
    drop_photo: bool = False
    basis: str | None = None


@dataclass
class _Ctx:
    session: AsyncSession
    sm: async_sessionmaker[AsyncSession]
    redis: Redis
    settings: Settings
    provider: StylistProvider
    user: User
    answer_id: int
    q: quota.Quota
    status: StatusCb


# ── учёт вызовов ─────────────────────────────────────────────────────────────────────────────


class ConsentRevoked(Exception):
    """Согласие отозвано посреди ответа: дальше за рубеж ничего не уходит (1.5, security L-1)."""


async def _call(
    ctx: _Ctx,
    feature: str,
    body: Mapping[str, Any],
    *,
    tool: str,
    limit_sec: float,
) -> dict[str, Any]:
    """Вызов провайдера со строкой расхода ДО вызова (своя транзакция — переживает падение
    воркера) и токенами с ценой после. Заглушка строк не пишет: денег нет."""
    model = str(body.get("model"))
    live = ctx.settings.stylist_provider == "anthropic"
    # Согласие — перед КАЖДЫМ вызовом (1.5), а не раз на задачу: отзыв посреди ответа иначе
    # пропускал бы ещё 1–3 вызова за рубеж (security L-1 / tester, 22.10). Свежая строка.
    async with ctx.sm() as s:
        fresh = await s.get(User, ctx.user.id)
        if not consent_gate.foreign_allowed(fresh, "stylist"):
            raise ConsentRevoked()
    row_id: int | None = None
    if live:
        async with ctx.sm() as s, s.begin():
            row = FeatureUsage(
                feature=feature,
                user_id=ctx.user.id,
                calls=1,
                ref_id=ctx.answer_id,
                provider="anthropic",
                model=model,
                part=quota.PART,
                period_key=ctx.q.period_key,
                plan=ctx.q.plan,
            )
            s.add(row)
            await s.flush()
            row_id = row.id
    res = await ctx.provider.call(body, tool=tool, timeout_sec=limit_sec)
    if row_id is not None and res.input_tokens is not None:
        async with ctx.sm() as s, s.begin():
            done = await s.get(FeatureUsage, row_id)
            if done is not None:
                done.input_tokens = res.input_tokens
                done.output_tokens = res.output_tokens
                done.cost_usd_micro = quota.cost_usd_micro(
                    ctx.settings, model, res.input_tokens, res.output_tokens or 0
                )
    return res.tool_input


# ── контекст ─────────────────────────────────────────────────────────────────────────────────


def _day_of(kind: str, today: date) -> date:
    if kind == "tomorrow":
        return today + timedelta(days=1)
    if kind == "weekend":
        shift = (5 - today.weekday()) % 7
        return today + timedelta(days=shift)
    return today


async def _weather(
    ctx: _Ctx, weather_provider: weather.WeatherProvider, today: date, day_kind: str
) -> tuple[Conditions | None, dict[str, DayWeather | None]]:
    """Условия на нужный день и строки погоды для модели: сегодня, завтра и, если спросили,
    выходные. Нет прогноза — `None`: называть погоду нельзя (2.3)."""
    try:
        snap = await weather.get(ctx.redis, weather_provider, ctx.settings, ctx.user.city)
    except Exception:  # noqa: BLE001 — погода украшение, ответ без неё возможен
        snap = None
    if snap is None:
        return None, {}
    tz = geo.city_tz(ctx.user.city)
    now = datetime.now(UTC)
    days = {"сегодня": today, "завтра": today + timedelta(days=1)}
    if day_kind == "weekend":
        days["суббота"] = _day_of("weekend", today)
    lines: dict[str, DayWeather | None] = {}
    target = _day_of(day_kind, today)
    cond: Conditions | None = None
    for label, d in days.items():
        got = conditions_for_day(snap, tz, d, now=now)
        lines[label] = got[1] if got else None
        if d == target and got:
            cond = got[0]
    return cond, lines


def _weather_numbers(lines: Mapping[str, DayWeather | None]) -> set[str]:
    out: set[str] = set()
    for dw in lines.values():
        if dw is not None:
            out |= {str(abs(round(dw.min_feels))), str(abs(round(dw.max_feels)))}
    return out


async def _history(ctx: _Ctx, before_id: int) -> str:
    rows = list(
        await ctx.session.scalars(
            select(StylistMessage)
            .where(
                StylistMessage.user_id == ctx.user.id,
                StylistMessage.id < before_id,
                StylistMessage.status == "done",
            )
            .order_by(StylistMessage.id.desc())
            .limit(HISTORY_N)
        )
    )
    lines: list[str] = []
    for row in reversed(rows):
        who = "она" if row.author_kind == "user" else "нить"
        lines.append(f"{who}: {prompt.clean(row.text, 300)}")
    memory = await ctx.session.get(StylistMemory, ctx.user.id)
    mem = (
        f"<memory>\n{prompt.clean(memory.summary, 600)}\n</memory>\n"
        if memory and memory.summary
        else ""
    )
    reactions = stylist_memory.reactions_block(memory.facts or {}) if memory else ""
    return mem + reactions + "<history>\n" + "\n".join(lines) + "\n</history>"


def _occasion(raw: object) -> str | None:
    """Повод из разбора или прошлой задачи — только из закрытого списка схемы."""
    return str(raw) if raw in prompt.OCCASIONS else None


def _ask_from_chip(
    chip: chips.Chip, *, anchor_ids: tuple[int, ...] = (), whole_look: bool = False
) -> compose.Ask:
    it = chip.intent
    return compose.Ask(
        task=it.task,
        shift=it.shift if it.shift in ("simpler", "dressier", "warmer") else "none",
        looks_wanted=it.looks_wanted,
        own_only=it.own_only,
        anchor_ids=anchor_ids,
        exclude_slots=it.exclude_slots,
        occasion=it.occasion,
        whole_look=whole_look,
    )


def _whole_look(context: Mapping[str, Any] | None, anchors: tuple[int, ...]) -> bool:
    """Контекст — образ (со «Сегодня»), а не одна её вещь: его вещи можно менять сдвигом."""
    return bool(context) and (context or {}).get("kind") != "item" and len(anchors) > 1


async def _context_anchors(ctx: _Ctx, context: Mapping[str, Any] | None) -> tuple[int, ...]:
    """Контекст вопроса → якоря: своя вещь — она; образ дня — его вещи."""
    if not context:
        return ()
    if context.get("kind") == "item":
        return (int(context["id"]),)
    if context.get("kind") == "product":
        return ()  # товар магазина — не вещь Шкафа: якорем идёт отдельно (`_product_anchor`)
    ids = await ctx.session.scalars(
        select(LookItem.wardrobe_item_id).where(LookItem.look_id == int(context["id"]))
    )
    return tuple(int(i) for i in ids)


async def _product_anchor(ctx: _Ctx, context: Mapping[str, Any] | None) -> ShopProduct | None:
    """Товар из контекста вопроса (B3). Сняли с продажи, пока ответ шёл, — отвечаем без якоря."""
    if not context or context.get("kind") != "product":
        return None
    prod: ShopProduct | None = await ctx.session.scalar(
        select(ShopProduct).where(
            ShopProduct.id == int(context["id"]), ShopProduct.status == ShopProductStatus.ACTIVE
        )
    )
    return prod


_MEDIA = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
_GROUP_WORD = {
    "TOPS": "верх",
    "BOTTOMS": "низ",
    "DRESSES": "платье",
    "OUTERWEAR": "верхняя одежда",
    "FOOTWEAR": "обувь",
    "BAGS": "сумка",
    "ACCESSORIES": "аксессуар",
}
_WARMTH_RU = {"LIGHT": "лёгкое", "MID": "", "WARM": "тёплое"}


async def _read_photo(ctx: _Ctx, storage: StorageProvider, key: str) -> dict[str, Any]:
    """Разбор фото (шаг 4) — глубокой моделью, фото уходит только сюда."""
    data = await storage.get(key)
    media = _MEDIA.get(key.rsplit(".", 1)[-1].lower(), "image/jpeg")
    body = prompt.photo_request(
        ctx.settings.stylist_model_deep,
        data,
        media,
        max_tokens=400,
        user_hash=user_hash(ctx.settings, ctx.user.id),
    )
    return await _call(
        ctx,
        "stylist_photo",
        body,
        tool=prompt.PHOTO_TOOL,
        limit_sec=float(ctx.settings.stylist_write_timeout_sec),
    )


def _photo_items(got: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Вещи разбора — только из словарей; слово вещи — кириллицей, иначе слово группы."""
    out: list[dict[str, Any]] = []
    for raw in got.get("items") or ():
        if not isinstance(raw, Mapping) or raw.get("group") not in prompt.PHOTO_GROUPS:
            continue
        group = str(raw["group"])
        color = raw.get("color") if raw.get("color") in stylist_prefs.VALUES_COLOR else None
        material = (
            raw.get("material") if raw.get("material") in stylist_prefs.VALUES_MATERIAL else None
        )
        warmth = raw.get("warmth") if raw.get("warmth") in prompt.PHOTO_WARMTH else None
        out.append(
            {
                "group": group,
                "word": prompt.photo_word(raw.get("category_word")) or _GROUP_WORD[group],
                "color": color,
                "material": material,
                "warmth": warmth,
            }
        )
    return out


def _collage_words(read: Mapping[str, Any]) -> str:
    """Вещи коллажа словами для подсказки модели: «верхняя одежда · бежевый | …»."""
    out: list[str] = []
    for it in read.get("items") or ():
        words = [_GROUP_WORD.get(str(it.get("group")), "вещь")]
        color = stylist_prefs.WORDS["color"].get(str(it.get("color")))
        if color:
            words.append(color)
        out.append(" · ".join(words))
    return " | ".join(out) or "без вещей"


async def _collage_looks(
    session: AsyncSession,
    user: User,
    plan: Mapping[str, Any] | None,
    read: Mapping[str, Any] | None,
    c: Conditions | None,
    lens: Mapping[str, Any] | None,
    seed: int,
) -> compose.Composed:
    """Первый ответ входа: по замыслу тройки (мостик v4); ни одного якоря или замысла нет — по
    ответам анкеты, как прежде (вход не остаётся без образов)."""
    if plan:
        got = await compose.plan_compose(session, user, plan, c=c, lens=lens, seed=seed)
        if got.looks:
            return got
    return await compose.collage_compose(session, user, read, c=c, lens=lens, seed=seed)


def _plan_words(plan: Mapping[str, Any]) -> str:
    """Мудборды тройки словами для подсказки модели: «Утро у моря: платье · бежевый | …».
    Только названия замысла и слова словаря — ни её ответов, ни её фото."""
    out: list[str] = []
    for board, items in zip(plan.get("boards") or (), compose.plan_looks(plan), strict=False):
        title = prompt.clean(str((board or {}).get("title") or ""), 60)
        anchor = compose.plan_anchor(items)
        words: list[str] = []
        if anchor is not None:
            words.append(wording.category_singular(str(anchor.get("category"))) or "вещь")
            color = stylist_prefs.WORDS["color"].get(str(anchor.get("color")))
            if color:
                words.append(color)
        out.append(f"{title}: {' · '.join(words)}" if words else title)
    return " | ".join(o for o in out if o) or "без вещей"


def _photo_words(item: Mapping[str, Any]) -> str:
    words = [str(item["word"])]
    if item.get("color"):
        words.append(stylist_prefs.WORDS["color"][str(item["color"])])
    if item.get("material"):
        words.append(stylist_prefs.WORDS["material"][str(item["material"])])
    if item.get("warmth") and _WARMTH_RU.get(str(item["warmth"])):
        words.append(_WARMTH_RU[str(item["warmth"])])
    return " · ".join(words)


# ── главный ход ──────────────────────────────────────────────────────────────────────────────


async def produce(
    session: AsyncSession,
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    settings: Settings,
    provider: StylistProvider,
    weather_provider: weather.WeatherProvider,
    user: User,
    question: StylistMessage,
    answer: StylistMessage,
    *,
    status: StatusCb,
    storage: StorageProvider | None = None,
) -> Outcome:
    p = answer.payload or {}
    qp = question.payload or {}
    q = quota.Quota(
        plan=p.get("plan") or "free",
        period_key=str(p.get("period_key") or ""),
        left=None,
        period_end=None,
    )
    ctx = _Ctx(session, sm, redis, settings, provider, user, answer.id, q, status)
    mode = str(p.get("mode") or "full")
    chip = chips.get(qp.get("chip_id") or "") if qp.get("chip_id") else None
    lens = await style_service.lens_for(session, redis, user.id)
    today = datetime.now(UTC).astimezone(geo.city_tz(user.city)).date()

    # Уточнение — без модели.
    if p.get("refine_of") and chip is not None:
        return await _refine(ctx, chip, int(p["refine_of"]), lens, today, weather_provider)

    text = question.text or ""
    anchors = await _context_anchors(ctx, qp.get("context"))
    whole = _whole_look(qp.get("context"), anchors)
    photo_item: dict[str, Any] | None = None
    items = await wardrobe_service.list_items(session, user_id=user.id)
    own = [wi for wi in items if wi.source_type != WardrobeSourceType.SHOP_PRODUCT]
    saved = [wi for wi in items if wi.source_type == WardrobeSourceType.SHOP_PRODUCT]
    refs = prompt.Refs()
    history = await _history(ctx, question.id)
    # Шаг 7.3: что приложение знает о ней — тем же сборщиком, что экран «Что учитываю в образах».
    taste = [
        prompt.clean(line, 300)
        for line in (await taste_context.build(session, redis, settings, user)).lines()
    ]

    route: dict[str, Any] = {}
    scope = "style"
    prefs: list[dict[str, str]] = []
    photo: list[WardrobeItem] = []
    shop_anchor = await _product_anchor(ctx, qp.get("context"))
    # Первый ответ входа по коллажу (SPEC-3, шаг 14, C4): вопрос задал сервер, разбора вопроса
    # нет — опоры дают вещи коллажа, лимит не тратится.
    collage_ctx = qp.get("context") if (qp.get("context") or {}).get("kind") == "collage" else None
    collage_read: Mapping[str, Any] | None = None
    mood_plan: Mapping[str, Any] | None = None
    if collage_ctx is not None:
        build = await session.scalar(
            select(MoodBuild).where(
                MoodBuild.id == int(collage_ctx["id"]), MoodBuild.user_id == user.id
            )
        )
        collage_read = build.collage_read if build is not None else None
        # Мудборд v4: опора — замысел тройки (шаг 3); прежний разбор — у старых коллажей.
        mood_plan = build.plan if build is not None and build.status == "done" else None
        text = texts.COLLAGE_ASK
        if mood_plan:
            taste = [*taste, "на мудбордах: " + _plan_words(mood_plan)]
        elif collage_read:
            taste = [*taste, "на мудборде: " + _collage_words(collage_read)]
    if shop_anchor is not None:
        # В подсказку модели идёт только слово категории (правило 2.5), не название из фида.
        taste = [*taste, "вещь из магазина: " + compose.product_word(shop_anchor)]
    # Отказ по тексту (кризис, тело, вне стиля) — до платного разбора фото (сверка 25.10): вопрос
    # с фото и кризисным текстом раньше всё равно шёл в Sonnet.
    if chip is None:
        pre = check.pre_scope(text)
        if pre is not None:
            return Outcome("system", texts.REFUSALS[pre], scope=pre)
    photo_key = qp.get("photo_key")
    if photo_key and chip is None and storage is not None:
        await status("look_photo")
        got = await _read_photo(ctx, storage, str(photo_key))
        if got.get("child_present"):
            return Outcome("system", texts.PHOTO_CHILD, scope="photo_child", drop_photo=True)
        seen = _photo_items(got)
        if got.get("not_clothing") or not seen:
            return Outcome(
                "system",
                texts.PHOTO_NOTHING,
                chips=list(texts.PHOTO_NOTHING_CHIPS),
                scope="photo_nothing",
            )
        photo = [compose.photo_anchor(user.id, seen[0])]
        photo_item = dict(seen[0])
        taste = [*taste, "на фото: " + " | ".join(_photo_words(x) for x in seen)]
    if collage_ctx is not None:
        ask = compose.Ask(looks_wanted=compose.COLLAGE_LOOKS)
        day_kind = "today"
    elif chip is not None:
        ask = _ask_from_chip(chip, anchor_ids=anchors, whole_look=whole)
        day_kind = chip.intent.day
    else:
        # Статуса здесь нет (владелец 05.11): пока вопрос не разобран, неизвестно, нужен ли Шкаф
        # вообще. На «как дела» экран не должен показывать сборку образов.
        cond_now, lines_now = await _weather(ctx, weather_provider, today, "today")
        context = prompt.context_block(
            today=today,
            weather=lines_now,
            user=user,
            lens=lens,
            own=own,
            saved=saved,
            refs=refs,
            taste=taste,
        )
        body = prompt.request(
            settings.stylist_model_fast,
            prompt.route_messages(context, history, prompt.fence(text)),
            tool=prompt.ROUTE_TOOL,
            max_tokens=settings.stylist_route_max_tokens,
            user_hash=user_hash(settings, user.id),
        )
        route = await _call(
            ctx,
            "stylist_route",
            body,
            tool=prompt.ROUTE_TOOL,
            limit_sec=float(settings.stylist_route_timeout_sec),
        )
        scope = str(route.get("scope") or "style")
        if scope not in ("style", "style_with_body"):
            return Outcome(
                "system", texts.REFUSALS.get(scope, texts.REFUSALS["other_topic"]), scope=scope
            )
        prefs = stylist_prefs.normalize(route.get("prefs") or [])
        named = tuple(refs.by_ref[r].id for r in route.get("anchor_refs") or () if r in refs.by_ref)
        anchor_ids = anchors + named
        ask = compose.Ask(
            task=str(route.get("task") or "outfit"),
            shift=str(route.get("shift") or "none"),
            looks_wanted=int(route.get("looks_wanted") or 2),
            own_only=bool(route.get("own_only")),
            anchor_ids=anchor_ids,
            exclude_ids=tuple(
                refs.by_ref[r].id for r in route.get("exclude_refs") or () if r in refs.by_ref
            ),
            exclude_slots=tuple(route.get("exclude_slots") or ()),
            occasion=_occasion(route.get("occasion")),
            # Назвала вещи сама — их не трогаем, даже если вопрос задан со «Сегодня».
            whole_look=whole and not named,
        )
        day_kind = str(route.get("day") or "unspecified")

    chitchat = ask.task == "chitchat"
    if not chitchat:
        await status("build_looks")
    cond, lines = await _weather(ctx, weather_provider, today, day_kind)
    composed: compose.Composed | None = None
    if mode != "short" and not chitchat:
        composed = (
            await _collage_looks(session, user, mood_plan, collage_read, cond, lens, answer.id)
            if collage_ctx is not None
            else await compose.compose(
                session,
                user,
                ask,
                c=cond,
                lens=lens,
                seed=answer.id,
                fewer_shop=await _fewer_shop(ctx),
                extra_anchors=photo,
                anchor_products=[shop_anchor] if shop_anchor is not None else (),
            )
        )
        if composed.anchor_missing and not composed.looks:
            return Outcome(
                "system", texts.ANCHOR_MISSING, chips=["shoot_item"], scope=scope, prefs=prefs
            )
        if not composed.looks:
            return Outcome(
                "system", texts.NOTHING, chips=list(texts.NOTHING_CHIPS), scope=scope, prefs=prefs
            )
        if composed.shop_line is not None:
            await status("pick_shop")

    prefix_parts: list[str] = []
    if scope == "style_with_body":
        prefix_parts.append(texts.BODY_PREFIX)
    if (
        composed is not None
        and composed.basis in ("saved", "shop")
        and not ask.own_only
        and collage_ctx is None
    ):
        prefix_parts.append(texts.SAVED_PREFIX)
    context = prompt.context_block(
        today=today,
        weather=lines,
        user=user,
        lens=lens,
        own=own,
        saved=saved,
        refs=refs,
        taste=taste,
    )
    looks_txt = prompt.looks_block(composed, refs) if composed else "<looks>\nобразов нет\n</looks>"
    question_txt = prompt.fence(text)
    allowed_words = [m.word for look in composed.looks for m in look.members] if composed else []
    # Решение владельца 22.10 (уточнение 2.5): её собственные вещи из Шкафа и вещи из её вопроса —
    # не выдумка, даже вне образа («к твоему серому пальто…»). Сторож держит только несуществующее.
    allowed_words += [compose.item_word(wi) for wi in own] + check.asked_items(text)
    allowed_numbers = _weather_numbers(lines)
    look_refs = {f"look{look.n + 1}" for look in composed.looks} if composed else set()

    note: str | None = None
    written: dict[str, Any] | None = None
    model_used: str | None = None
    for _attempt in range(2):
        msgs = prompt.write_messages(
            context,
            history,
            question_txt + prompt.retry_block(note),
            looks_txt,
            short=mode == "short",
            prefix=None,
        )
        body = prompt.request(
            settings.stylist_model_fast,
            msgs,
            tool=prompt.WRITE_TOOL,
            max_tokens=300 if mode == "short" else settings.stylist_write_max_tokens,
            user_hash=user_hash(settings, user.id),
        )
        try:
            out = await _call(
                ctx,
                "stylist_write",
                body,
                tool=prompt.WRITE_TOOL,
                limit_sec=float(settings.stylist_write_timeout_sec),
            )
        except ProviderError as exc:
            _log.warning("stylist write failed answer=%s reason=%s", answer.id, exc.reason)
            break
        bubbles = [str(b) for b in out.get("bubbles") or [] if str(b).strip()][:3]
        line = out.get("shop_line") if isinstance(out.get("shop_line"), dict) else None
        texts_to_check = bubbles + ([str(line.get("text") or "")] if line else [])
        found = check.problems(
            texts_to_check, allowed_numbers=allowed_numbers, allowed_words=allowed_words
        )
        if bubbles and not found:
            written = out
            model_used = str(body.get("model"))
            break
        _log.info(
            "stylist answer rejected answer=%s problems=%s",
            answer.id,
            ", ".join(found) or "пустой ответ",
        )
        note = check.retry_note(found, texts_to_check, allowed_words)

    shop_line = composed.shop_line if composed else None
    chip_ids: list[str] = []
    if written is not None:
        bubbles = [str(b) for b in written.get("bubbles") or [] if str(b).strip()][:3]
        line = written.get("shop_line")
        if isinstance(line, dict) and shop_line is not None and line.get("look") in look_refs:
            shop_line = {**shop_line, "text": str(line.get("text") or shop_line["text"])[:60]}
        chip_ids = [c for c in written.get("chips") or [] if chips.get(str(c))][:3]
        fallback = None
    else:
        bubbles = [texts.FALLBACK]
        fallback = "template"
    # Чипов не больше трёх. Обязательные — по краям, чипы модели — в оставшиеся места:
    # - «Добавить вещь в Шкаф» первым у вопроса с фото (шаг 4, 12в);
    # - «Только из моего» последним, когда в образах есть магазин (12б, холст 22.10): выход из
    #   каталога не должен зависеть от того, сколько чипов предложила модель.
    front = ["add_photo_item"] if photo else []
    back = (
        ["own_only"]
        if composed is not None and any(look.shop_members() for look in composed.looks)
        else []
    )
    rest = [c for c in chip_ids if c not in (*front, *back)]
    chip_ids = front + rest[: 3 - len(front) - len(back)] + back
    final = "\n\n".join([" ".join(prefix_parts)] + bubbles if prefix_parts else bubbles)
    return Outcome(
        kind="look" if composed and composed.looks else "text",
        text=final,
        looks=compose.to_payload(composed) if composed else [],
        shop_line=shop_line,
        chips=chip_ids,
        counted=mode == "full"
        and written is not None
        and chip is None
        and not chitchat
        and collage_ctx is None,
        model=model_used,
        fallback=fallback,
        scope=scope,
        ask={
            "task": ask.task,
            "shift": ask.shift,
            "looks_wanted": ask.looks_wanted,
            "own_only": ask.own_only,
            "anchor_ids": list(ask.anchor_ids),
            "exclude_ids": list(ask.exclude_ids),
            "exclude_slots": list(ask.exclude_slots),
            "occasion": ask.occasion,
            "whole_look": ask.whole_look,
            # Вещь с фото вопроса — признаками, чтобы уточнение («Ещё варианты», «Попроще») её не
            # теряло (гейт 26.10, tester M-4). Само фото удаляется как раньше.
            **({"photo": photo_item} if photo_item else {}),
            "day": day_kind,
        },
        prefs=prefs,
        basis=composed.basis if composed else None,
    )


async def _fewer_shop(ctx: _Ctx) -> bool:
    """«Много вещей из магазинов» в памяти (3.3): каталог только на пустые места скелета."""
    memory = await ctx.session.get(StylistMemory, ctx.user.id)
    reasons = ((memory.facts or {}).get("meh_reasons") or {}) if memory else {}
    return int(reasons.get("too_much_shop") or 0) > 0


async def _refine(
    ctx: _Ctx,
    chip: chips.Chip,
    refine_of: int,
    lens: Mapping[str, Any] | None,
    today: date,
    weather_provider: weather.WeatherProvider,
) -> Outcome:
    """Уточнение кодом: прошлая задача с правкой чипа, шаблонный текст, модели нет (2.7)."""
    prev = await ctx.session.get(StylistMessage, refine_of)
    base: dict[str, Any] = dict(((prev.payload or {}).get("ask") or {}) if prev else {})
    it = chip.intent
    shift = it.shift if it.shift in ("simpler", "dressier", "warmer") else base.get("shift", "none")
    ask = compose.Ask(
        task=it.task if it.task != "outfit" else str(base.get("task") or "outfit"),
        shift=shift if chip.id in _SHIFT_CHIPS else str(base.get("shift") or "none"),
        looks_wanted=int(base.get("looks_wanted") or 2),
        own_only=it.own_only or bool(base.get("own_only")),
        anchor_ids=tuple(int(i) for i in base.get("anchor_ids") or ()),
        exclude_ids=tuple(int(i) for i in base.get("exclude_ids") or ()),
        exclude_slots=tuple(base.get("exclude_slots") or ()) + tuple(it.exclude_slots),
        occasion=it.occasion or _occasion(base.get("occasion")),
        whole_look=bool(base.get("whole_look")),
    )
    photo_base = base.get("photo")
    extra = [compose.photo_anchor(ctx.user.id, photo_base)] if isinstance(photo_base, dict) else []
    shown: set[int] = set()
    if prev is not None and chip.id == "more":
        for look in (prev.payload or {}).get("looks") or ():
            for m in look.get("members") or ():
                if m.get("wid"):
                    shown.add(int(m["wid"]))
    day_kind = str(base.get("day") or "unspecified")
    cond, _lines = await _weather(ctx, weather_provider, today, day_kind)
    composed = await compose.compose(
        ctx.session,
        ctx.user,
        ask,
        c=cond,
        lens=lens,
        seed=ctx.answer_id,
        recently_shown=frozenset(shown),
        fewer_shop=await _fewer_shop(ctx),
        extra_anchors=extra,
    )
    if not composed.looks:
        return Outcome("system", texts.NOTHING, chips=list(texts.NOTHING_CHIPS))
    return Outcome(
        kind="look",
        text=texts.REFINE.get(chip.id, texts.FALLBACK),
        looks=compose.to_payload(composed),
        shop_line=composed.shop_line,
        chips=[c for c in ("more", "simpler", "own_only") if c != chip.id][:3],
        ask={
            **base,
            "shift": ask.shift,
            "own_only": ask.own_only,
            "task": ask.task,
            "occasion": ask.occasion,
        },
        basis=composed.basis,
    )
