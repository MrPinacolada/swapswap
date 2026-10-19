"""Автопостинг в Telegram-канал: кроны и задача отправки (D-175/D-176, спека §4–§5).

Расписание (UTC). Минуты выбраны мимо соседних кронов: кратные 5 заняты таймаутами сделок,
анонсами и лентой, :01/:06/… сигналами, :02/:07/… сверкой платежей, :03/:13/… кадрами, :07/:17/…
выгрузкой конверсий, :04 и :13 своими кронами, чётные бэкфиллом медиа. Свободны только
:09, :19, :29, :39, :49, :59.

- 04:09 — черновик образа дня (07:09 МСК; в спеке 04:00, сдвиг на 9 минут — :00 занята пятью
  кронами);
- 04:19 — черновики постов о сделках (07:19 МСК; в спеке 04:10, :10 занята);
- 04:29 — пост рубрики «образ для знака» (07:29 МСК, D-184 §18.5), за `AUTOPOST_ENABLED` и
  `AUTOPOST_ZODIAC_ENABLED`;
- :29 и :59 каждого часа — страховка: просрочка образа дня (тик 20:59 UTC = 23:59 МСК), зависшие
  отправки, одобренные посты, чья отложенная задача не дошла;
- `autopost_send` — отложенная задача, ставится на одобрение ровно на `scheduled_for`;
- `autopost_packshot` — пэкшот одной вещи образа (§12.1), очередь медиа (как вырезка шкафа):
  ставит CRM кнопкой «Пэкшотить»;
- `autopost_gpt_image` — картинка образа дня через OpenAI (§16), та же медиа-очередь: ставит
  CRM кнопкой «Нарисовать GPT» или крон образа дня сразу после черновика
  (`AUTOPOST_GPT_IMAGE_AUTO`).

За `AUTOPOST_ENABLED` только автоматическая сборка по расписанию (образ дня, сделки). Ручные
действия из CRM, отправка одобренного, просрочка и разбор зависших идут и с выключенным флагом.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.models.autopost import AutopostPost
from app.models.enums import AutopostStatus
from app.services.autopost import gpt_image, gpt_image_state, packshot_state, packshots, service
from app.services.bg_removal import make_bg_removal_provider
from app.services.packshot import make_packshot_provider
from app.services.storage import make_storage
from app.services.weather import make_weather_provider

#: §12.4: таймаут ARQ задачи пэкшота — в регистрации обоих воркеров (`run.py`, `worker.py`).
packshot_job_timeout_sec = packshot_state.job_timeout_sec
#: §16: то же для картинки GPT (два запроса к OpenAI по таймауту плюс запас).
gpt_image_job_timeout_sec = gpt_image_state.job_timeout_sec


def _deps(ctx: dict[Any, Any]) -> service.Deps:
    s = get_settings()
    return service.Deps(
        redis=redis,
        storage=ctx.get("storage") or make_storage(s),
        weather=make_weather_provider(s),
    )


def _enqueuer(ctx: dict[Any, Any]) -> service.SendEnqueuer | None:
    pool = ctx.get("redis")
    if pool is None:
        return None

    async def _enqueue(post_id: int, version: int, at: datetime) -> None:
        await pool.enqueue_job(
            "autopost_send", post_id, _job_id=f"autopost_send:{post_id}:{version}", _defer_until=at
        )

    return _enqueue


def _gpt_enqueuer(ctx: dict[Any, Any]) -> gpt_image.GptImageEnqueuer:
    """§16: постановка картинки GPT из крона — тем же пулом ARQ, что отложенная отправка
    (`ctx["redis"]`), в медиа-очередь с теми же `_job_id` и `_expires`, что у кнопки CRM
    (`workers/enqueue.py`). Нет пула (тесты) — постановка бросает, и `auto_start` пишет
    warning, черновик живёт как обычно."""
    pool = ctx.get("redis")
    s = get_settings()

    async def _enqueue(post_id: int, token: str) -> None:
        if pool is None:
            raise RuntimeError("no arq pool in worker ctx")
        await pool.enqueue_job(
            "autopost_gpt_image",
            post_id,
            token,
            _queue_name=s.arq_media_queue,
            _job_id=f"autopost_gpt_image:{post_id}:{token}",
            _expires=gpt_image_state.queue_expires_sec(s),
        )

    return _enqueue


async def autopost_generate_daily(ctx: dict[Any, Any], *_a: Any, **_k: Any) -> str:
    s = get_settings()
    if not s.autopost_enabled:
        return "disabled"
    post = await service.generate_daily_look(SessionFactory, _deps(ctx), s)
    if post is not None and post.status == AutopostStatus.DRAFT.value:
        # §16.6: автозапуск картинки GPT только отсюда (крон образа дня), после коммита
        # черновика; внеочередной образ из CRM — кнопкой. Отказ — warning, черновик живёт.
        await gpt_image.auto_start(
            SessionFactory, s, redis, post_id=post.id, enqueue=_gpt_enqueuer(ctx)
        )
    return "exists" if post is None else post.status


async def autopost_generate_zodiac(ctx: dict[Any, Any], *_a: Any, **_k: Any) -> str:
    """D-184 (§18.5): рубрика «образ для знака» в 04:29 UTC (07:29 МСК), за `AUTOPOST_ENABLED` И
    `AUTOPOST_ZODIAC_ENABLED`. Сезонный пост в день смены знака, «знак дня» по дням недели из
    настройки; картинка GPT стартует как у образа дня (`AUTOPOST_GPT_IMAGE_AUTO`, та же квота)."""
    s = get_settings()
    if not s.autopost_enabled:
        return "disabled"

    async def _draw(post: AutopostPost) -> None:
        await gpt_image.auto_start(
            SessionFactory, s, redis, post_id=post.id, enqueue=_gpt_enqueuer(ctx)
        )

    return await service.generate_zodiac_auto(SessionFactory, _deps(ctx), s, on_draft=_draw)


async def autopost_generate_deals(ctx: dict[Any, Any], *_a: Any, **_k: Any) -> int:
    s = get_settings()
    if not s.autopost_enabled:
        return 0
    return len(await service.generate_deal_posts(SessionFactory, _deps(ctx), s))


async def autopost_tick(ctx: dict[Any, Any], *_a: Any, **_k: Any) -> dict[str, int]:
    s = get_settings()
    return await service.tick(SessionFactory, redis, _deps(ctx).storage, s, enqueue=_enqueuer(ctx))


async def autopost_send(ctx: dict[Any, Any], post_id: int) -> str:
    s = get_settings()
    return await service.send_post(
        SessionFactory, redis, _deps(ctx).storage, s, post_id=post_id, enqueue=_enqueuer(ctx)
    )


async def autopost_packshot(ctx: dict[Any, Any], post_id: int, product_id: int, token: str) -> str:
    """§12.1: пэкшот вещи образа. Провайдер — тот же fashn, что у шкафа, и тот же выключатель
    `BG_REMOVAL_PACKSHOT_ENABLED` (в окружении ВОРКЕРА); строится здесь, а не берётся из `ctx`:
    там пэкшот гасится вместе со стоп-краном вырезки шкафа. §14.1: после fashn — та же
    бесплатная локальная вырезка, что у шкафа (`BG_REMOVAL_PROVIDER`), чтобы вещи легли на холст
    внахлёст; не вышла — остаётся пэкшот на белом."""
    s = get_settings()
    return await packshots.run(
        SessionFactory,
        _deps(ctx).storage,
        s,
        make_packshot_provider(s),
        post_id=post_id,
        product_id=product_id,
        token=token,
        bg=make_bg_removal_provider(s),
    )


async def autopost_gpt_image(ctx: dict[Any, Any], post_id: int, token: str) -> str:
    """§16: картинка образа дня через OpenAI `gpt-image-1`. Ключ и флаг — из env ВОРКЕРА (бэк
    лишь проверяет доступность для кнопки); сеть вне транзакции, итог под локом поста только
    при той же метке запуска."""
    s = get_settings()
    return await gpt_image.run(
        SessionFactory, s, redis, post_id=post_id, token=token, deps=_deps(ctx)
    )
