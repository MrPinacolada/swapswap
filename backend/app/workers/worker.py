"""ARQ worker settings. Run with: arq app.workers.worker.WorkerSettings"""

from __future__ import annotations

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import Any, cast

from arq import cron, func
from arq.connections import RedisSettings
from arq.typing import WorkerCoroutine

from app.core.config import get_settings
from app.core.logging_setup import setup_logging
from app.core.redis import redis
from app.services import push, push_service
from app.services.bg_removal import make_bg_removal_provider
from app.services.body_photo import run_check_photo_sweep
from app.services.moderation import make_moderation_provider
from app.services.moderation_service import MAX_VISION_CALLS_PER_PASS
from app.services.mood import consts as mood_consts
from app.services.packshot import make_packshot_provider
from app.services.storage import make_storage
from app.workers.access_reminders import access_npd_check, access_reminders
from app.workers.autopost import (
    autopost_generate_daily,
    autopost_generate_deals,
    autopost_generate_zodiac,
    autopost_gpt_image,
    autopost_packshot,
    autopost_send,
    autopost_tick,
    gpt_image_job_timeout_sec,
    packshot_job_timeout_sec,
)
from app.workers.billing_reconcile import reconcile_payments
from app.workers.deal_timeout import run_deal_timeouts
from app.workers.events_expiry import run_event_sweep
from app.workers.fashion import JOB_TIMEOUT_SEC as FASHION_JOB_TIMEOUT_SEC
from app.workers.fashion import fashion_trends_tick
from app.workers.feed_ranking import (
    heal_feed_counters_cron,
    recompute_feed_scores,
)
from app.workers.feed_signals import (
    flush_signal_aggregates,
    recompute_coec_baseline,
    recompute_taste_profiles,
)
from app.workers.feed_stats import feed_stats_daily
from app.workers.heartbeat import worker_heartbeat
from app.workers.look_tryon import (
    run_daily_look_render,
    run_look_tryon,
    run_tryon_saved,
    sweep_stuck_tryon_saved,
)
from app.workers.metrika_conversions import run_pickup_conversion_upload
from app.workers.moderation import (
    moderate_item,
    remoderate_item,
    run_wardrobe_bg_sweep,
    sweep_stuck_pending,
)
from app.workers.mood import (
    mood_weekly,
    push_mood_ready,
    run_mood_build,
    sweep_mood_face_orphans,
    sweep_mood_share,
    sweep_mood_stale,
)
from app.workers.onboarding import run_onboarding_tryon
from app.workers.retention import run_retention
from app.workers.shop import (
    MEDIA_JOB_TIMEOUT_SEC,
    SYNC_JOB_TIMEOUT_SEC,
    shop_frames_collect,
    shop_frames_submit,
    shop_frames_tick,
    shop_media,
    shop_media_backfill_tick,
    shop_media_orphans_sweep,
    shop_store_logo,
    shop_sync_all,
    shop_sync_store,
)
from app.workers.shop_out_context import flush_shop_out_context
from app.workers.shop_saved_push import send_shop_saved_pushes
from app.workers.stylist import (
    run_stylist_answer,
    run_stylist_memory,
    sweep_stuck_stylist,
    sweep_stylist_photo_orphans,
    sweep_stylist_retention,
)
from app.workers.today_push import today_morning_push
from app.workers.wardrobe import remove_background
from app.ws.manager import manager

_settings = get_settings()


def _darom_only(job: Callable[..., Awaitable[Any]]) -> WorkerCoroutine:
    """SWAP 2.0 (волна 0, §1.1): крон линии Даром — при `DAROM_ENABLED=false` (день релиза) no-op.

    Флаг читается на каждом срабатывании, а не при сборке списка: тесты подменяют синглтон
    настроек. `functools.wraps` сохраняет `__qualname__`, а по нему ARQ называет крон
    (`cron:<qualname>`), так что имя задачи и её ключи в Valkey остаются прежними.
    """

    @functools.wraps(job)
    async def wrapper(ctx: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        if not get_settings().darom_enabled:
            return None
        return await job(ctx, *args, **kwargs)

    return cast(WorkerCoroutine, wrapper)


class _DropHeartbeatChatter(logging.Filter):
    """Гасит строки arq про минутный пульс — сам пульс остаётся.

    Разбор логов 2026-08-18: из 11 471 строки воркера за сутки 5669 (49%) были про
    `worker_heartbeat`. Крон обязан ходить раз в минуту и безусловно (инцидент 09.08: два часа
    краш-петли при зелёном мониторе), но arq пишет о КАЖДОМ его запуске старт и финиш, а сам крон
    по определению ничего не делает. В итоге половина лога — сообщения «ничего не произошло», и
    именно они выталкивают полезные записи за кап дампа в 100 000 строк.

    Гасим по имени задачи, а не поднятием уровня всего arq: у остальных кронов (таймауты сделок,
    ранжирование, сверка платежей) строки старта и результата — единственный след их работы.

    ВЕШАЕТСЯ НА ХЕНДЛЕР, А НЕ НА ЛОГГЕР. Первая версия висела на логгере `arq` и не работала
    вовсе (проверено на живом воркере): фильтр логгера применяется только к записям, залогированным
    ЧЕРЕЗ ЭТОТ логгер, а пульс пишет дочерний `arq.worker` — его записи проходят через ХЕНДЛЕРЫ
    предков, но не через их фильтры. Тот же приём, что у маскировки секретов в `setup_logging`.

    Проверка имени стоит первой ради цены: фильтр на корневом хендлере видит КАЖДУЮ строку
    процесса, а `getMessage()` — это %-форматирование, платить за него на всём логе незачем.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if not record.name.startswith("arq"):
            return True
        return "worker_heartbeat" not in record.getMessage()


def quiet_arq_logging() -> None:
    """Убрать из лога воркера дубли и минутный пульс (разбор логов 2026-08-18).

    arq ставит СВОЙ хендлер со своим форматом и при этом пропагирует запись в корневой — каждое
    событие уезжало в лог ДВАЖДЫ (за сутки 2789 строк с префиксом `arq.worker` и 2880 без него).
    Оставляем наш: у него есть уровень, имя логгера и — важнее — фильтр маскировки секретов,
    которого на хендлере arq нет.
    """
    arq_log = logging.getLogger("arq")
    for handler in list(arq_log.handlers):
        arq_log.removeHandler(handler)
    arq_log.propagate = True
    # На хендлеры — см. докстринг фильтра: на логгере он молча не работал.
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, _DropHeartbeatChatter) for f in handler.filters):
            handler.addFilter(_DropHeartbeatChatter())


async def _startup(ctx: dict[str, Any]) -> None:
    setup_logging()  # worker — отдельный процесс: свой root-конфиг (LOG_LEVEL), иначе INFO теряется
    quiet_arq_logging()
    # Storage is shared by the moderation provider (D-29, reads photo bytes) and the
    # retention worker (D-32, deletes purged photos). Built once here.
    storage = make_storage(_settings)
    ctx["storage"] = storage
    # Flip NEURO_PROVIDER=stub + restart to revert to auto-approve (kill-switch).
    ctx["moderation_provider"] = make_moderation_provider(_settings, storage)
    # D-66: self-host background removal (stub | onnx U2Net). Reads/writes photos via `storage`.
    ctx["bg_removal_provider"] = make_bg_removal_provider(_settings)
    # Пэкшот перед вырезкой (fashn, платный, необязательный). `None` — выключен или без ключа:
    # воркер режет оригинал, как раньше. Флаг живёт в окружении ВОРКЕРА, не API — в Coolify они
    # задаются по ресурсам отдельно, и «включил у бэкенда, а у воркера нет» отсюда и видно.
    ctx["packshot_provider"] = make_packshot_provider(_settings)
    if _settings.bg_removal_provider != "onnx" and ctx["packshot_provider"] is not None:
        # Стоп-кран вырезки (`stub`) без вырезки пэкшот бессмыслен: кредит потрачен, а маска
        # всё равно ответит «выреза нет» — и линия откатов покажет 100%, соврав про модель
        # (ревью 2026-09-04). Один флип env не должен ни платить, ни искажать сторожа.
        logging.getLogger("swap.worker").warning(
            "bg-removal: провайдер вырезки %r — пэкшот выключен вместе с ним",
            _settings.bg_removal_provider,
        )
        ctx["packshot_provider"] = None
    logging.getLogger("swap.worker").info(
        "bg-removal: provider=%s packshot=%s",
        _settings.bg_removal_provider,
        "on" if ctx["packshot_provider"] is not None else "off",
    )
    # Publish worker-originated WS events (item:moderated, deal timeouts) to the Valkey fanout so
    # they reach the socket living in the web process — the worker holds no sockets of its own.
    manager.set_publisher(redis)
    # Пуш-конфигурация ВОРКЕРА, отдельной строкой. Здесь живут самые ценные пуши релиза 1 (отмена
    # по таймауту, авто-закрытие T6, обе ступени напоминаний), а переменные окружения Coolify
    # задаёт по ресурсам ОТДЕЛЬНО: «у бэкенда PUSH_* есть, у воркера нет» — состояние, которое
    # больше не видно ниоткуда (/health/deep живёт в API-процессе). Пусть будет видно в логе.
    logging.getLogger("swap.push").info(
        "worker push: provider=%s copy_mode=%s fcm=%s apns=%s",
        _settings.push_provider,
        _settings.push_copy_mode,
        push.fcm_credentials_error(_settings) or "ok",
        push.apns_credentials_error(_settings) or "ok",
    )


async def _shutdown(ctx: dict[str, Any]) -> None:
    """Закрыть долгоживущие HTTP-клиенты пуш-провайдеров (`egress.push_client()` обещает именно
    это; до D-129-фикса `aclose` не звался нигде)."""
    _ = ctx
    await push_service.aclose_providers()


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(_settings.redis_url)
    functions = [
        # Волна 7 (security M-6): модерация вещей — линия Даром, при выключенном флаге не идёт.
        _darom_only(moderate_item),
        _darom_only(remoderate_item),
        remove_background,
        run_look_tryon,
        run_daily_look_render,
        run_tryon_saved,
        run_onboarding_tryon,
        # Волна 4: Нить — ответ и память (`18-wave4-spec.md` шаги 1–3).
        run_stylist_answer,
        # `keep_result=0` (tester M-3, 22.10): постановка с фиксированным `_job_id` на человека,
        # а arq отказывает в задаче, пока лежит РЕЗУЛЬТАТ с тем же id, — память обновлялась бы не
        # чаще раза в час. Та же ловушка, что у `shop_sync_store` ниже.
        func(run_stylist_memory, keep_result=0),
        # SWAP Shop (08-ui-final §1.4): снятие фида одного магазина — свой бюджет времени,
        # общий `job_timeout` считан под модерацию и файл Admitad в него не укладывается.
        # Ставится кроном `shop_sync_all` и вручную из CRM; идемпотентно (upsert + Valkey-лок).
        # `keep_result=0`: постановка идёт с фиксированным `_job_id` на коннектор (дедуп кликов
        # «Снять фид»), а arq отказывает в задаче, пока в Valkey лежит РЕЗУЛЬТАТ с тем же id —
        # с дефолтным часом хранения ручное снятие запиралось бы на час после каждого прогона.
        # Итог снятия и так живёт в `shop_stores.last_sync_stats`, а не в результате задачи.
        func(shop_sync_store, timeout=SYNC_JOB_TIMEOUT_SEC, keep_result=0),
        # `shop_media` ЖИВЁТ В ОЧЕРЕДИ МЕДИА (`run.py`, D-142); здесь — ради того же переходного
        # окна, что у `remove_background`: задача, попавшая в общую очередь, не должна зависнуть.
        func(shop_media, timeout=MEDIA_JOB_TIMEOUT_SEC),
        func(shop_store_logo, timeout=MEDIA_JOB_TIMEOUT_SEC),
        # D-0.46: порядок кадров от нейронки. Живут в медиа-очереди (`run.py`), здесь — на то же
        # переходное окно, что и `shop_media`; `shop_frames_tick` — крон основного воркера.
        func(shop_frames_submit, timeout=MEDIA_JOB_TIMEOUT_SEC),
        func(shop_frames_collect, timeout=MEDIA_JOB_TIMEOUT_SEC),
        shop_frames_tick,
        shop_media_backfill_tick,
        shop_media_orphans_sweep,
        # D-175/D-176: отложенная отправка одобренного поста в Telegram-канал (ставит CRM).
        autopost_send,
        # §12.1: пэкшот вещи образа. Живёт в медиа-очереди (`run.py`), здесь — на то же
        # переходное окно, что `shop_media`.
        func(autopost_packshot, timeout=packshot_job_timeout_sec(_settings)),
        # §16: картинка образа дня через OpenAI — та же медиа-очередь, свой таймаут.
        func(autopost_gpt_image, timeout=gpt_image_job_timeout_sec(_settings)),
        # Волна 5: коллаж мудборда живёт в медиа-очереди (`run.py`), здесь — на переходное окно,
        # как у задач выше: попавшая в общую очередь задача не зависнет. Свой потолок времени.
        func(run_mood_build, timeout=mood_consts.BUILD_STALE_SEC + 60),
        # Утренний пуш «Мудборд готов», если сборка закончилась в тихие часы (9.1).
        func(push_mood_ready, keep_result=0),
    ]
    cron_jobs = [
        # Пульс воркера для /health/deep — каждую минуту и безусловно (инцидент 09.08: воркер
        # два часа крутился в краш-петле, а монитор был зелёным). Первым в списке намеренно:
        # это единственный крон, который ничего не делает и потому не может не отработать.
        cron(worker_heartbeat, minute=set(range(60))),
        # Deal timeouts (T1c/T6; T5 снят по D-141) + reminders, every 5 minutes (D-20/D-26).
        cron(_darom_only(run_deal_timeouts), minute=set(range(0, 60, 5))),
        # D-49: auto-end published events past ends_at, every 5 minutes.
        cron(run_event_sweep, minute=set(range(0, 60, 5))),
        # Feed ranking: flush impressions + recompute feed_score for ACTIVE items, every 5 minutes.
        cron(_darom_only(recompute_feed_scores), minute=set(range(0, 60, 5))),
        # feed-signals §3 (труба A): слить Valkey-буферы dwell/zoom в Item. Свой слот (+1 мин к
        # ранжированию) — сигналы в score v1 не подключены, гнать их одним коммитом незачем.
        cron(_darom_only(flush_signal_aggregates), minute=set(range(1, 60, 5))),
        # Retention purge/pseudonymization, daily at 03:00 UTC (D-32).
        cron(run_retention, hour=3, minute=0),
        # SWAP 2.0, волна 1 (§5.7): утренний пуш «Сегодня», 9:00 по поясу города каждого.
        cron(today_morning_push, minute={0, 15, 30, 45}),
        # SWAP 2.0, волна 1 (§2.3): отклонённые снимки тела — не дольше 15 минут.
        cron(run_check_photo_sweep, minute={7, 22, 37, 52}),
        # SWAP 2.0, волна 3 (5.5): зависшие фоновые примерки — «не вышло» и возврат списанного.
        cron(sweep_stuck_tryon_saved, minute={4, 14, 24, 34, 44, 54}),
        # Волна 4 (1.3): зависшие ответы Нити — «не получилось» через 90 с.
        cron(sweep_stuck_stylist, minute=set(range(60))),
        # Волна 4 (1.8, 5.2): фото из вопросов Нити — 30 дней, жалобы — 90.
        cron(sweep_stylist_retention, hour=3, minute=50),
        # Волна 4, шаг 4: фото к вопросу, которые так и не отправили (слот 15 минут).
        cron(sweep_stylist_photo_orphans, minute=set(range(0, 60, 5))),
        # Волна 5: зависшие сборки коллажа — «не собрался» без списания (2.7).
        cron(sweep_mood_stale, minute={2, 12, 22, 32, 42, 52}),
        # Копии её фото, пережившие падение задачи, и картинки шеринга старше суток (3.3, 8.3).
        cron(sweep_mood_face_orphans, minute=17),
        cron(sweep_mood_share, minute=27),
        # Раз в неделю: сводка просьб об удалении у Higgsfield и чистка жалоб старше 90 дней.
        cron(mood_weekly, weekday=0, hour=7, minute=40),
        # §8: heal feed counters from source + apply the §5 young-account dampener, daily 03:15 UTC.
        cron(_darom_only(heal_feed_counters_cron), hour=3, minute=15),
        # feed-signals §3.2/§3.3: агрегат вкуса + (вторым шагом ВНУТРИ джоба) ретеншн сырья.
        # Слот 03:20 — после heal (03:15), и НЕ слот retention.py (03:00): тот снёс бы сырьё
        # раньше пересчёта.
        cron(recompute_taste_profiles, hour=3, minute=20),
        # feed-signals §12.1: недельный COEC-baseline (favorite-rate по бакетам session_seq),
        # понедельник 03:40 — позиции NULL-яются в 14 дней, недельное окно всегда внутри.
        # С волны 2 кривая считается по ленте магазинов и живёт без Даром (security 20.10).
        cron(recompute_coec_baseline, weekday=0, hour=3, minute=40),
        # B-53: stuck-PENDING backstop (dead moderation job → human queue), every 30 minutes.
        cron(_darom_only(sweep_stuck_pending), minute={0, 30}),
        # Зависшие вырезки фона Шкафа — и без Даром (2.0: вещи в Шкаф переносит и сервер).
        cron(run_wardrobe_bg_sweep, minute={15, 45}),
        # Аудит 2.2: подобрать платежи, по которым не доехал вебхук ЮKassa. Каждые 5 минут —
        # оферта п. 2.5 обещает зачисление «не позднее 1 часа», и это единственная страховка.
        cron(reconcile_payments, minute=set(range(2, 60, 5))),
        # Волна 6 (2.6): напоминания о конце доступа — раз в час, днём по Москве; сам крон
        # молчит при выключенном `ACCESS_PERIODS_ENABLED`.
        cron(access_reminders, minute=5),
        # Волна 6 (5.5): доход года против лимита НПД — раз в сутки, 09:15 по Москве.
        cron(access_npd_check, hour=6, minute=15),
        # D-84: серверная выгрузка конверсий по заявкам на выезд. Каждые 10 минут — Директу на
        # оплате за конверсии нужен свежий сигнал, иначе он перестаёт откручивать; при этом
        # чаще незачем, заявок единицы. Выключено флагом, пока не проверен приём в Директе.
        cron(_darom_only(run_pickup_conversion_upload), minute=set(range(7, 60, 10))),
        # SWAP Shop (08-ui-final §1.4): ежесуточное снятие фидов в `shop_sync_hour_utc` (2:00 UTC =
        # 5:00 МСК, ночь у всех трёх городов). Минута 10 — мимо слотов :00/:15/:20 ретеншна и
        # ранжирования. Сам крон только раскладывает `shop_sync_store` по коннекторам; спит,
        # пока `shop_feed_enabled` выключен.
        cron(shop_sync_all, hour=_settings.shop_sync_hour_utc, minute=10),
        # D-0.46: каждые 10 минут `collect` партий нейронки, в начале часа ещё и `submit`; обе
        # задачи уезжают в медиа-очередь. Без флага `SHOP_FRAMES_ENABLED` крон пустой.
        cron(shop_frames_tick, minute=set(range(3, 60, 10))),
        # D-0.48: шаг прогона «обработать все фото магазина». Каждые 2 минуты — пейсинг
        # держит не расписание, а глубина медиа-очереди; тик просто даёт ей шанс не пустовать.
        cron(shop_media_backfill_tick, minute=set(range(0, 60, 2))),
        # Сироты медиа магазинов: 04:30 UTC — после снятия (02:10) и ретеншна (03:xx), чтобы
        # свежие кадры ночного пересъёма успели закоммититься и не попали под уборку.
        cron(shop_media_orphans_sweep, hour=4, minute=30),
        # Security 05.10 (M-1): почасовые счётчики контекста уходов в магазин → строки агрегата.
        # Минута 4 — мимо слотов :00/:02/:03/:10 соседних кронов.
        cron(flush_shop_out_context, minute=4),
        # Пуши по сохранённому в Shop (05.10): раз в час, отправка — тем, у кого сейчас 9–11 по
        # городу. Минута 13 свободна (чётные заняты бэкфиллом медиа, кратные 5 — остальными).
        cron(send_shop_saved_pushes, minute=13),
        # SWAP 2.0, волна 0 (§3.10): дневная сводка ленты магазинов без людей — база колоды до
        # релиза вертикальной ленты. 00:33 UTC = 03:33 МСК, после закрытия московских суток;
        # минута 33 свободна. Первый запуск на пустой таблице добирает 14 живых дней.
        cron(feed_stats_daily, hour=0, minute=33),
        # D-175/D-176, автопостинг в Telegram-канал (`workers/autopost.py`). Спека ставит 04:00 и
        # 04:10 UTC, но минуты :00 и :10 заняты кронами «каждые 5 минут» — сдвиг на 9 минут, в
        # единственный свободный ряд (:x9). Образ дня 04:09 (07:09 МСК), сделки 04:19 (07:19 МСК).
        cron(autopost_generate_daily, hour=4, minute=9),
        cron(_darom_only(autopost_generate_deals), hour=4, minute=19),
        # D-184 (§18.5): рубрика знака 04:29 UTC (07:29 МСК), после образа дня и сделок; флаги
        # `AUTOPOST_ENABLED` и `AUTOPOST_ZODIAC_ENABLED` проверяет сама задача.
        cron(autopost_generate_zodiac, hour=4, minute=29),
        # Страховка: просрочка образа дня (тик 20:59 UTC = 23:59 МСК), зависшие отправки,
        # одобренные посты без дошедшей отложенной задачи. Без флага делает только уборку.
        cron(autopost_tick, minute={29, 59}),
        # §17 (D-181): мода в образе дня — сбор Wordstat/DataForSEO и сборка трендов раз в час
        # каждый день (квота Wordstat 100 запросов в час). Новая неделя начинается в понедельник
        # 00:39 МСК; собранная неделя — тик без запросов и без пересборки, недобранное
        # догоняется следующими часами (владелец 09.10: после ручного тика сбор встал до
        # воскресенья). Без `FASHION_TRENDS_ENABLED` тик пустой.
        cron(
            fashion_trends_tick,
            name="fashion_trends_tick",
            minute=39,
            timeout=FASHION_JOB_TIMEOUT_SEC,
        ),
    ]
    # B-53: explicit budgets — the arq DEFAULTS (job_timeout=300s, max_tries=5) would kill a
    # worst-case ladder pass mid-flight and then replay the WHOLE ladder up to 5×. The ladder owns
    # transient retries itself; ARQ keeps one crash-class replay (idempotent by PENDING-check).
    job_timeout = 2 * (1 + MAX_VISION_CALLS_PER_PASS) * _settings.neuro_timeout_sec
    max_tries = 2
    on_startup = _startup
    on_shutdown = _shutdown
