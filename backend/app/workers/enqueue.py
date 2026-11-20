"""Enqueue ARQ jobs from the API side (lazy, cached pool)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import get_settings
from app.services.autopost import gpt_image_state, packshot_state

_settings = get_settings()
_pool: Any = None


async def _get_pool() -> Any:
    global _pool
    if _pool is None:
        _pool = await create_pool(RedisSettings.from_dsn(_settings.redis_url))
    return _pool


async def enqueue_bg_removal(wardrobe_item_id: int, *, delay_sec: int = 0) -> None:
    """D-66: self-host background removal for a newly added / retried wardrobe item.

    D-142: уезжает в ОТДЕЛЬНУЮ очередь. Раньше она была общей с нейромодерацией, и пачка
    добавлений в шкаф задерживала публикацию вещей у всей платформы: вырезка держит семафор и
    минуты CPU, а очередь одна на всех.
    """
    pool = await _get_pool()
    await pool.enqueue_job(
        "remove_background",
        wardrobe_item_id,
        _queue_name=_settings.arq_media_queue,
        # D-142: задержка — окно отмены. Вещь, добавленную из ленты, человек может убрать тостом
        # за пять секунд, и платить провайдеру за неё к тому моменту не за что. Удалённая вещь
        # задачу не роняет: воркер читает строку и молча выходит, если её уже нет.
        _defer_by=delay_sec if delay_sec > 0 else None,
    )


async def enqueue_shop_sync_store(connector_key: str) -> bool:
    """SWAP Shop: ручной запуск снятия фида из CRM (`POST /admin/shop/stores/{key}/sync`).

    `_job_id` на коннектор — arq сам отбрасывает вторую такую же задачу, пока первая в очереди
    или в работе (QA 21.09, дефект 6 = security L-3: N кликов «Снять фид» давали N полных
    скачиваний фида подряд). Живое снятие CRM ловит раньше — по Valkey-локу, отвечая 409;
    сюда приходит только гонка внутри одной секунды. Результат задачи в Valkey не хранится
    (`keep_result=0` в `WorkerSettings`), иначе тот же `_job_id` запирал бы ручное снятие на час.
    Возвращает False, если arq задачу не принял.
    """
    pool = await _get_pool()
    job = await pool.enqueue_job(
        "shop_sync_store", connector_key, _job_id=f"shop_sync:{connector_key}"
    )
    return job is not None


async def enqueue_shop_media(product_id: int, limit: int | None = None) -> None:
    """SWAP Shop: превью + полоса (D-0.20) для карточки — в очередь медиа (D-142), как вырезка.
    Обычно ставит сам воркер снятия после коммита; отсюда — повтор из CRM."""
    pool = await _get_pool()
    await pool.enqueue_job("shop_media", product_id, limit, _queue_name=_settings.arq_media_queue)


async def enqueue_shop_photos(product_id: int) -> bool:
    """SWAP Shop: доготовить ОСТАЛЬНЫЕ кадры карточки (владелец 21.09).

    Сигнал приходит из ленты, когда человек тапнул за вторым фото: он скорее всего пролистает
    все, и к этому моменту у кадров должна быть полоса. Снятие фида готовит только первые
    (`FEED_PREFETCH_FRAMES`), остальные ждут этого сигнала — иначе мы обрабатываем сотни тысяч
    кадров, которые никто не откроет.

    `_job_id` на карточку: лента шлёт сигнал на каждый первый тап каждой сессии, и без дедупа
    десяток людей на одной карточке дал бы десяток одинаковых задач. `keep_result` нулевой не
    нужен: повторная готовность через час это ровно то, что надо (кадры к тому моменту готовы,
    и задача выйдет на первом же `is_processed`).
    """
    pool = await _get_pool()
    job = await pool.enqueue_job(
        "shop_media",
        product_id,
        None,
        _queue_name=_settings.arq_media_queue,
        _job_id=f"shop_media:all:{product_id}",
    )
    return job is not None


async def enqueue_look_tryon(
    user_id: int,
    look_id: int,
    body_key: str,
    plan: list[dict[str, object]],
    charge: str,
    budget_ctx: dict[str, object] | None = None,
) -> None:
    """§4.1: цепочка примерки образа — до ~180с, поэтому воркер + WS, не синхронный HTTP.
    charge — эндпоинт уже атомарно списал ("" промо | "quota" бесплатный счётчик |
    "spend:<key>" кошелёк LOOK); воркер вернёт списание при неполном успехе."""
    pool = await _get_pool()
    await pool.enqueue_job(
        "run_look_tryon", user_id, look_id, body_key, plan, charge, budget_ctx=budget_ctx
    )


async def enqueue_daily_render(
    user_id: int,
    look_id: int,
    model_key: str,
    plan: list[dict[str, object]],
    mode: str,
    budget_ctx: dict[str, object] | None = None,
) -> None:
    """§3.3: отрисовать образ дня на выбранной модели.

    Отдельно от `enqueue_look_tryon`, хотя цепочка та же, потому что различий три и все важные:
    списания НЕТ (это не квота человека, а наш расход на витрину), модель ПОСТОЯННАЯ (удалять её
    после прогона нельзя — своё фото выбрано один раз, а готовая фигура вообще общая), и режим
    рендера приходит снаружи (готовая фигура дешевле вдвое).
    """
    pool = await _get_pool()
    if budget_ctx is None:
        await pool.enqueue_job("run_daily_look_render", user_id, look_id, model_key, plan, mode)
        return
    # Платным — бюджет тарифа (07 §2.3, сверка 25.10): воркер списывает его по шагу.
    await pool.enqueue_job(
        "run_daily_look_render", user_id, look_id, model_key, plan, mode, budget_ctx=budget_ctx
    )


async def enqueue_tryon_saved(
    user_id: int,
    look_id: int,
    body_key: str,
    plan: list[dict[str, object]],
    charge: str,
    budget_ctx: dict[str, object] | None,
    surface: str,
    product_id: int | None,
    mode: str,
) -> None:
    """Волна 3 (5.2): примерка одной вещи фоном. Одна задача на образ (`_job_id`): повтор того же
    запроса не ставит вторую цепочку."""
    pool = await _get_pool()
    await pool.enqueue_job(
        "run_tryon_saved",
        user_id,
        look_id,
        body_key,
        plan,
        charge,
        budget_ctx,
        surface,
        product_id,
        mode,
        _job_id=f"tryon_saved:{look_id}",
    )


async def enqueue_stylist_answer(answer_id: int) -> None:
    """Волна 4 (1.3): ответ Нити. Без `_job_id`: «Повторить» ставит тот же ответ снова, а двойную
    доставку гасит захват `queued → answering` условным UPDATE в воркере."""
    pool = await _get_pool()
    await pool.enqueue_job("run_stylist_answer", answer_id)


async def enqueue_stylist_memory(user_id: int) -> None:
    """Волна 4 (3.4): обновление памяти Нити — одно на серию вопросов: задача откладывается на две
    минуты, повторная постановка с тем же `_job_id` в это окно не создаёт вторую."""
    pool = await _get_pool()
    await pool.enqueue_job(
        "run_stylist_memory", user_id, _job_id=f"stylist-mem:{user_id}", _defer_by=120
    )


async def enqueue_mood_build(build_id: int, *, resume: str | None = None) -> None:
    """Волна 5 (шаг 1.3): сборка мудбордов — медиа-очередь (генерация у провайдера). Двойную
    доставку гасит захват `queued → building` условным UPDATE в воркере. `resume` — пуск отложенной
    (шаг 5.4): метка пуска — свой id задачи на каждый пуск, прежние id этой сборки заняты."""
    pool = await _get_pool()
    await pool.enqueue_job(
        "run_mood_build",
        build_id,
        _job_id=f"mood:{build_id}:{resume}" if resume else f"mood:{build_id}",
        _queue_name=_settings.arq_media_queue,
    )


async def enqueue_mood_ready_push(build_id: int, defer_sec: int) -> None:
    """Волна 5 (9.1): «Мудборд готов» в тихие часы — утром, одна задача на сборку."""
    pool = await _get_pool()
    await pool.enqueue_job(
        "push_mood_ready", build_id, _job_id=f"mood-push:{build_id}", _defer_by=defer_sec
    )


async def enqueue_look_push_later(
    user_id: int, event_type: str, look_id: int, defer_sec: int
) -> None:
    """Пуш о кадре входа, попавший в тихие часы, — утром; одна задача на образ и событие."""
    pool = await _get_pool()
    await pool.enqueue_job(
        "push_look_later",
        user_id,
        event_type,
        look_id,
        _job_id=f"look-push:{look_id}:{event_type}",
        _defer_by=defer_sec,
    )


async def enqueue_onboarding_tryon(user_id: int, look_id: int, members: list[list[object]]) -> None:
    """SWAP 2.0, волна 1 (§2.4): примерка входа. Перенос вещей магазина в Шкаф и цепочка — в
    воркере под локом образа дня (`workers/onboarding.py`)."""
    pool = await _get_pool()
    await pool.enqueue_job("run_onboarding_tryon", user_id, look_id, members)


async def enqueue_look_video(user_id: int, look_id: int) -> None:
    """Видео образа входа (волна 1, §2.5) и недели (26.10): медиа-очередь, одно на образ."""
    pool = await _get_pool()
    await pool.enqueue_job(
        "run_look_video",
        user_id,
        look_id,
        _job_id=f"look_video:{look_id}",
        _queue_name=_settings.arq_media_queue,
    )


async def enqueue_autopost_send(post_id: int, version: int, at: datetime) -> None:
    """D-175/D-176: отправка одобренного поста в канал ровно в его слот (`scheduled_for`).

    `_job_id` на (пост, версию): каждое изменение поста поднимает версию, поэтому повторное
    одобрение ставит новую задачу, а дубль той же — отбрасывается. Снятое одобрение задачу не
    отменяет: она проснётся, увидит, что пост не `approved`, и выйдет. Не дошла задача —
    подберёт крон-страховка `autopost_tick`."""
    pool = await _get_pool()
    await pool.enqueue_job(
        "autopost_send", post_id, _job_id=f"autopost_send:{post_id}:{version}", _defer_until=at
    )


async def enqueue_autopost_packshot(post_id: int, product_id: int, token: str) -> None:
    """§12.1: пэкшот вещи образа дня — в очередь медиа (D-142), как вырезка шкафа: fashn ждёт
    до минуты, и общей очереди с модерацией это ни к чему. `_job_id` на метку запуска: дубль той
    же постановки отбрасывается, повтор по вещи (новая метка) — нет."""
    pool = await _get_pool()
    await pool.enqueue_job(
        "autopost_packshot",
        post_id,
        product_id,
        token,
        _queue_name=_settings.arq_media_queue,
        _job_id=f"autopost_packshot:{post_id}:{product_id}:{token}",
        # §12.4: не начатая к сроку задача выбрасывается — CRM к тому времени уже показала бы
        # «прервался», и запоздалый прогон платил бы fashn за брошенный запуск.
        _expires=packshot_state.queue_expires_sec(_settings),
    )


async def enqueue_autopost_gpt_image(post_id: int, token: str) -> None:
    """§16: картинка образа дня через GPT — в очередь медиа, как пэкшоты: OpenAI рисует до
    полутора минут, общей очереди с модерацией это ни к чему. `_job_id` на метку запуска: дубль
    той же постановки отбрасывается, повтор (новая метка) — нет. `_expires` — как у пэкшотов:
    не начатая к сроку задача выбрасывается, а не платит OpenAI за брошенный запуск."""
    pool = await _get_pool()
    await pool.enqueue_job(
        "autopost_gpt_image",
        post_id,
        token,
        _queue_name=_settings.arq_media_queue,
        _job_id=f"autopost_gpt_image:{post_id}:{token}",
        _expires=gpt_image_state.queue_expires_sec(_settings),
    )
