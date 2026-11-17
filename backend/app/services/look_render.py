"""Постановка отрисовки образов дня на модели (§3.3; SWAP 2.0, волна 1 §5.1).

Вынесено из `api/wardrobe.py` без смены поведения (architect 19.10): той же постановкой
пользуются старый `GET /wardrobe/daily` и «Сегодня» 2.0 (`services/today_service.py`), а
импортировать приватную функцию роутера из другого роутера нельзя.
"""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.ratelimit import DailyLookRenderQuotaExceeded, enforce_daily_look_render_quota
from app.models.look import Look
from app.services import look_service, look_tryon, quota_hits, tryon_model

#: §3.3: «отрисовка этого образа уже поставлена». Не в БД, потому что это состояние очереди, а не
#: продукта: живёт минуты, самовосстанавливается по сроку и не переживает смысла.
RENDER_MARK = "look:daily_render:{look_id}"

#: (user_id, look_id, model_key, plan, generation_mode) → постановка задачи воркера. Тот же тип,
#: что `api.deps.DailyRenderEnqueuer`; здесь свой, чтобы сервис не импортировал слой роутеров.
DailyRenderEnqueuer = Callable[..., Awaitable[None]]  # (…, mode[, budget_ctx])


@dataclass(frozen=True)
class RenderOutcome:
    """Чем кончилась попытка заказать кадры: кому картинка едет и упёрлись ли мы в дневной кап."""

    #: id образов, у которых цепочка действительно поставлена (→ `DailyLookRead.tryon_pending`).
    pending: set[int]
    #: Дневной кап отрисовок исчерпан (→ `DailySlateRead.tryon_quota_reached`). Отдельно от пустого
    #: `pending`, потому что пустота бывает по трём разным причинам, а объяснить человеку надо
    #: именно эту: она временная и сама пройдёт в полночь UTC.
    quota_reached: bool


async def enqueue_renders(
    session: AsyncSession,
    redis: Redis,
    looks: list[Look],
    source: tryon_model.ModelSource,
    render: DailyRenderEnqueuer,
    *,
    budget_ctx: dict[str, Any] | None = None,
    max_garments: int | None = None,
) -> RenderOutcome:
    """Поставить отрисовку образов слейта — по одному разу на образ. Возвращает id тех, у кого
    картинка действительно ЕДЕТ, и признак упора в дневной кап.

    План строится тем же `build_plan`, что у ручной примерки: расхождение означало бы, что карточка
    и примерка рисуют разные образы. Оба денежных предохранителя ручного пути тоже здесь: длина
    цепочки и дневной кап.

    Упор в кап — не ошибка запроса: слейт человек получает как обычно, просто без новой картинки.
    Тот же принцип, что у отказа по трансграничному согласию (см. `daily_slate`; с D-122 он бьёт
    только по своему фото).

    ⚠️ И ровно поэтому набор возвращается наружу. «Отдадим слейт без картинки» — половина решения:
    вторая половина в том, что клиент обязан ОТЛИЧИТЬ её от «картинка едет». Он этого не умел и
    рисовал спиннер «Образ готовится» на любой карточке с пустым кадром, то есть при упоре в кап
    человек смотрел на вечную загрузку того, что не приедет никогда, до самой смены суток. Здесь и
    только здесь известно, чем кончилась попытка, — отсюда `DailyLookRead.tryon_pending`.
    """
    settings = get_settings()
    pending = [lk for lk in looks if lk.tryon_result_key is None]
    if not pending:
        return RenderOutcome(set(), False)
    # Выключатель отрисовки (`DAILY_LOOK_RENDER_ENABLED=false`). До маркера и до квоты: ни то, ни
    # другое трогать нельзя, иначе после включения первое открытие упёрлось бы в «уже поставлено»
    # или в сожжённый впустую бакет. Наружу — «кадра не будет, и это не кап»: клиент рисует
    # раскладку вещей, а не спиннер и не подпись про лимит.
    if not settings.daily_look_render_enabled:
        return RenderOutcome(set(), False)
    enqueued: set[int] = set()
    members = await look_service.members_for(session, [lk.id for lk in pending])
    for lk in pending:
        plan = look_tryon.build_plan([(li.slot, wi) for li, wi in members.get(lk.id, [])])
        if not plan:
            continue  # нечего надевать (например, только сумка) — платить не за что
        # Тот же кап длины цепочки, что у ручной примерки (`start_look_tryon` → 422
        # look_tryon_too_many). Шаг цепочки — это ПЛАТНЫЙ вызов fashn, а слоистый образ (D-98:
        # платье поверх верха и низа, плюс верхняя одежда и обувь) даёт пять шагов при капе в
        # четыре. Кап стоял только на ручном пути, хотя план строит один и тот же `build_plan`.
        #
        # Здесь режем, а не отвергаем: образ собрали МЫ, человек его не выбирал, и отказ означал бы
        # «предложили комплект, но показывать не будем». Режется ХВОСТ — порядок цепочки идёт от
        # тела наружу, и обрезать голову значит надевать пальто на голое тело.
        plan = plan[: min(max_garments or len(plan), settings.wardrobe_tryon_chain_max_garments)]
        # Маркер «уже поставлено». `nx` — атомарная защита от двух параллельных открытий экрана;
        # срок заведомо длиннее цепочки (она идёт минуты), чтобы повтор не удвоил счёт, но и не
        # вечный — иначе сорвавшийся рендер никогда бы не попробовали заново.
        if not await redis.set(RENDER_MARK.format(look_id=lk.id), "1", nx=True, ex=1800):
            # Маркер уже стоит — цепочку поставил предыдущий запрос, и она идёт прямо сейчас.
            # Для клиента это «картинка едет», а не «её не будет»: карточка ждёт по делу.
            enqueued.add(lk.id)
            continue
        # Дневной кап — ПОСЛЕ маркера и ДО постановки. Порядок не косметика: бакет считает только
        # допущенные, а до маркера мы ещё не знаем, будет ли новая цепочка вообще. Человек,
        # заглянувший в гардероб пять раз за утро, доходит сюда все пять раз — проверка выше сожгла
        # бы бюджет за четыре рендера, которых не было.
        try:
            await enforce_daily_look_render_quota(redis, settings, user_id=lk.user_id)
        except DailyLookRenderQuotaExceeded:
            # Маркер снимаем: он значит «отрисовка поставлена», а её не поставили. Оставить —
            # значит запретить рендер этого образа ещё на полчаса и после того, как кап перестанет
            # быть при чём (сутки сменились, человек сменил фигуру).
            with contextlib.suppress(Exception):
                await redis.delete(RENDER_MARK.format(look_id=lk.id))
            # D-138 (draft): отказ проглочен и до обработчика ошибок не дойдёт — «упёрлись в
            # лимит» пишем здесь сами (BA 02 AC-12). Своей сессией, а не сессией запроса: в ней
            # сейчас несохранённый слейт, и коммит посреди выдачи — не место для учёта.
            await quota_hits.record_detached(lk.user_id, "daily_look")
            # `enqueued` намеренно не пополняем — ни этим образом, ни теми, до кого не дошли:
            # кап дневной и общий на юзера, остальным он откажет так же. Пустое место в наборе и
            # есть тот самый сигнал «картинки не будет», ради которого он возвращается.
            #
            # А вот ПОЧЕМУ её не будет, из пустого места не следует: ровно так же выглядят «своё
            # фото без согласия на трансграничную передачу» и «в образе нечего надевать». Для
            # человека это три разных новости — одна чинится согласием, вторая не чинится никак,
            # третья пройдёт сама в полночь UTC. Отсюда отдельный признак наружу.
            return RenderOutcome(enqueued, True)
        # Бюджет тарифа (платные, 07 §2.3) — шестым аргументом, только когда он есть: задачи
        # бесплатных идут в прежней форме.
        await render(
            lk.user_id,
            lk.id,
            source.key,
            [dict(step.__dict__) for step in plan],
            source.generation_mode,
            *((budget_ctx,) if budget_ctx is not None else ()),
        )
        # SWAP 2.0, волна 1 (§2.4 п. 6): статус в базе, а не только метка в Valkey — из него
        # выводятся экраны «Сегодня» 9д / 9л. Дальше его ведёт воркер цепочки.
        lk.render_state = "queued"
        # Новая постановка — новое списание: возврат прошлой упавшей попытки не должен закрыть
        # возврат этой (tester 17.11; как в `on_me.start`).
        lk.tryon_charge_refunded = False
        enqueued.add(lk.id)
    return RenderOutcome(enqueued, False)
