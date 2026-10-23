"""Запуск воркера (D-142): ОДИН процесс, ДВЕ очереди ARQ.

Зачем. До этого очередь была одна, и вырезка фона делила её с нейромодерацией: пачка добавлений в
шкаф задерживала публикацию вещей у всей платформы — вырезка держит `_BG_SEMAPHORE` и минуты
процессорного времени, а модерация стояла за ней. Разнести их обязательно.

Почему один процесс, а не два ресурса. Решение владельца 2026-09-09: второй ресурс в Coolify
означает второй набор переменных окружения, а они там уже разъезжались (см. память про Coolify).
Одна команда — один набор. Цена решения честная: изоляция логическая, не процессная. Тяжёлая
вырезка по-прежнему отнимает CPU у того же контейнера, но БОЛЬШЕ НЕ БЛОКИРУЕТ очередь модерации,
а это и было настоящей болью.

Кроны живут только в основном воркере: два расписания на одну работу означали бы двойные пуши.

⚠️ ВЫКАТ. Команда ресурса `worker` в Coolify меняется с
    `arq app.workers.worker.WorkerSettings`
на
    `python -m app.workers.run`
`docker-compose.yml` из репозитория на прод не доезжает (сборка по-ресурсно), поэтому команду
правят руками в UI. Порядок: сначала ВОРКЕР, потом бэкенд. Обратный порядок даёт окно, в котором
новый бэкенд кладёт вырезки в очередь, которую никто не читает.

⚠️ ПЕРЕХОДНОЕ ОКНО. `remove_background` намеренно зарегистрирован В ОБОИХ воркерах. Задачи,
поставленные старым бэкендом в общую очередь, никуда не денутся и будут доедены основным воркером;
новые уедут в медиа-очередь. Убрать дубль можно через сутки после выката — к этому моменту старых
задач в общей очереди не останется.
"""

from __future__ import annotations

import asyncio
from typing import Any, cast

from arq import func
from arq.worker import Worker

from app.core.config import get_settings
from app.services.mood import consts as mood_consts
from app.workers.autopost import (
    autopost_gpt_image,
    autopost_packshot,
    gpt_image_job_timeout_sec,
    packshot_job_timeout_sec,
)
from app.workers.look_video import run_look_video
from app.workers.mood import run_mood_build
from app.workers.shop import (
    MEDIA_JOB_TIMEOUT_SEC,
    shop_frames_collect,
    shop_frames_submit,
    shop_media,
    shop_store_logo,
)
from app.workers.wardrobe import remove_background
from app.workers.worker import WorkerSettings

_settings = get_settings()


def _media_worker() -> Worker:
    """Воркер медиа-очереди: вырезка фона и медиа товаров SWAP Shop (превью + полоса D-0.20),
    без кронов и без модерации.

    ⚠️ `on_startup` ОБЯЗАТЕЛЕН и не является копипастой. `remove_background` читает провайдера
    вырезки и хранилище из `ctx` ПО КЛЮЧУ (`ctx["bg_removal_provider"]`, `ctx["storage"]`), а
    кладёт их туда только этот хук. Без него каждая задача очереди падает на KeyError, вещь
    остаётся в вечном PENDING, через полчаса свип переводит её в FAILED — и так КАЖДАЯ вещь
    гардероба, потому что вся вырезка теперь уезжает именно в эту очередь. Ровно это и поймал
    гейт по партии. `shop_media` читает `ctx["storage"]` тем же способом.
    """
    return Worker(
        functions=[
            remove_background,
            func(shop_media, timeout=MEDIA_JOB_TIMEOUT_SEC),
            func(shop_store_logo, timeout=MEDIA_JOB_TIMEOUT_SEC),
            func(shop_frames_submit, timeout=MEDIA_JOB_TIMEOUT_SEC),
            func(shop_frames_collect, timeout=MEDIA_JOB_TIMEOUT_SEC),
            # §12.1: пэкшот вещи образа дня (fashn до минуты, как вырезка шкафа).
            func(autopost_packshot, timeout=packshot_job_timeout_sec(_settings)),
            # §16: картинка образа дня через OpenAI (до полутора минут на запрос, один повтор).
            func(autopost_gpt_image, timeout=gpt_image_job_timeout_sec(_settings)),
            # SWAP 2.0, волна 1 (§2.5): видео первого образа (fashn до четырёх минут).
            func(run_look_video, timeout=300),
            # Волна 5: коллаж мудборда (генерация у провайдера до двух минут, вся сборка до пяти).
            func(run_mood_build, timeout=mood_consts.BUILD_STALE_SEC + 60),
        ],
        queue_name=_settings.arq_media_queue,
        redis_settings=WorkerSettings.redis_settings,
        job_timeout=WorkerSettings.job_timeout,
        max_tries=WorkerSettings.max_tries,
        on_startup=WorkerSettings.on_startup,
        on_shutdown=WorkerSettings.on_shutdown,
        # Сигналы обрабатывает только основной воркер: два обработчика на один SIGTERM гасят друг
        # друга, и контейнер уходит в принудительный kill вместо аккуратной остановки.
        handle_signals=False,
    )


def _main_worker() -> Worker:
    """Основной воркер: всё остальное плюс кроны. `remove_background` оставлен ради переходного
    окна выката — см. шапку модуля."""
    return Worker(
        # `cast` — WorkerSettings.functions объявлен обычным списком корутин; arq принимает их
        # как есть, но по типам ждёт свой Sequence[Function | WorkerCoroutine].
        functions=cast(Any, WorkerSettings.functions),
        cron_jobs=WorkerSettings.cron_jobs,
        redis_settings=WorkerSettings.redis_settings,
        job_timeout=WorkerSettings.job_timeout,
        max_tries=WorkerSettings.max_tries,
        on_startup=WorkerSettings.on_startup,
        on_shutdown=WorkerSettings.on_shutdown,
    )


async def _run() -> None:
    main = _main_worker()
    media = _media_worker()
    try:
        await asyncio.gather(main.async_run(), media.async_run())
    finally:
        # Медиа-воркер сигналов не слушает, поэтому закрывать его надо руками — иначе при
        # остановке контейнера он останется висеть с открытым соединением к Valkey.
        await media.close()


def main() -> None:
    try:
        asyncio.run(_run())
    except asyncio.CancelledError:
        # SIGTERM при деплое: arq отменяет главную задачу основного воркера, и отмена выходила из
        # `asyncio.run` трейсбеком на каждый рестарт (пять за 03–17.09, разбор 2026-09-17). Это
        # штатная остановка, а не сбой; настоящие ошибки задач сюда не попадают — их arq логирует
        # сам и в `j_failed`.
        pass


if __name__ == "__main__":
    main()
