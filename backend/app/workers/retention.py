"""Retention workers (D-32/D-33, ст.21 152-ФЗ) — make the published Privacy Policy honest.

Daily ARQ cron. Each pass is idempotent (re-run = no-op) and batched. Windows are tunable
via Settings (no migration). The anchor User.deleted_at is stamped by account-deletion, so the
clocks are precise. Проходы Даром (фото вещей, чаты, «мимо», вывоз, точки самовывоза) ушли
вместе с его таблицами 25.10; их объекты в S3 снимает разовый скрипт дня релиза.

- purge_orphan_tryon_composites: свип `tryon/` — кадр примерки без единой ссылки на него.
- purge_orphan_tryon_videos: свип `tryon-video/` (2.0) — видео на ней без строки образа.
- purge_deleted_user_signals: журнал решений Shop, агрегаты вкуса (по категории, по магазину
  и подложка), сохранённое и намерения «ушла в магазин» удалённых аккаунтов — soft-delete не
  даёт сработать CASCADE, подобрать их больше некому.
- purge_shop_out_intents: D-0.49 фаза B (юрист §5 п.2) — сырые намерения живут 120 дней.
- purge_shop_interactions / null_stale_shop_positions: журнал решений Shop (S-LOG) — строка
  90 дней, позиционные колонки 14; те же сроки у просмотров вертикальной ленты (`shop_views`).
- pseudonymize_phones: 30d after account deletion → HMAC the phone + null profile fields;
  12mo later → purge the hash. Also drops device tokens for deleted accounts.
- purge_referral_claims: D-132 — заявки приглашений, у которых вышло 30-дневное окно на
  установку: не дожили до входа приглашённого → хэш чужого номера без цели.
- purge_moodboard / purge_orphan_moodboard_photos: D-182 — анкета мудборда: отправленная
  обезличивается через 30 дней (фото из S3, контакты, IP согласия), черновик без сохранений
  удаляется через 3 дня; плюс свип сирот `moodboard/`.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, and_, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import SessionFactory
from app.models.admin_audit_log import AdminAuditLog
from app.models.analytics_event import AnalyticsEvent
from app.models.darom_release import DaromItemTransfer, DaromReleaseNotice
from app.models.device_token import DeviceToken
from app.models.enums import (
    FeedbackStatus,
    MoodboardStatus,
)
from app.models.feedback import Feedback
from app.models.look import Look
from app.models.moodboard import MoodboardApplication
from app.models.new_accent import SHOP_VIEW_POSITION_COLUMNS, ShopView
from app.models.shop import ShopFavorite, ShopOutClick, ShopSwipeLeft
from app.models.shop_interaction import POSITION_COLUMNS as SHOP_POSITION_COLUMNS
from app.models.shop_interaction import ShopInteraction
from app.models.shop_out_intent import ShopOutIntent
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.models.user_category_taste import UserCategoryTaste
from app.models.user_feature_taste import UserFeatureTaste
from app.models.user_store_taste import UserStoreTaste
from app.models.wardrobe_item import WardrobeItem
from app.services import (
    acquisition_service,
    analytics,
    body_photo,
    moodboard_service,
    referral_service,
    render_cache,
)
from app.services.storage import StorageProvider, make_storage

_log = logging.getLogger("swap.retention")

# Предохранитель батч-циклов (значение и мотив — как в `workers/feed_signals.py`):
# 4000 x retention_batch_size(500) = 2 млн строк за прогон, с запасом больше суточного прироста
# даже @10k DAU. Хвост доберёт завтрашний прогон, но бесконечно крутиться джоба не будет.
_MAX_BATCHES = 4000


async def pseudonymize_phones(sm: async_sessionmaker[AsyncSession], *, settings: Settings) -> int:
    now = datetime.now(UTC)
    pseudo_cut = now - timedelta(days=settings.phone_pseudonymize_days)
    purge_cut = now - timedelta(days=settings.phone_hash_ttl_days)
    salt = settings.phone_hash_salt.encode()
    count = 0
    async with sm() as session, session.begin():
        # 30d: deleted account, phone not yet pseudonymized → HMAC + null profile fields.
        fresh = (
            await session.scalars(
                select(User).where(
                    User.deleted_at.is_not(None),
                    User.deleted_at < pseudo_cut,
                    User.phone.not_like("pseudo:%"),
                    User.phone.not_like("purged:%"),
                    # D-139 (draft), R-21: строку оператора CRM (`admin:{login}`) не трогать даже
                    # при выставленном `deleted_at` — иначе журнал D-113 потеряет читаемое имя
                    # человека. Сервис `deleted_at` админу не ставит никогда; это страховка.
                    User.phone.not_like("admin:%"),
                )
            )
        ).all()
        for user in fresh:
            digest = hmac.new(salt, user.phone.encode(), hashlib.sha256).hexdigest()
            user.phone = f"pseudo:{digest}"
            user.name = None
            user.city = None
            user.district = None
            user.lat = None
            user.lon = None
            count += 1
        # 12mo: drop the anti-fraud hash entirely (unique per user to avoid collision).
        old = (
            await session.scalars(
                select(User).where(
                    User.phone.like("pseudo:%"),
                    User.deleted_at.is_not(None),
                    User.deleted_at < purge_cut,
                )
            )
        ).all()
        for user in old:
            user.phone = f"purged:{user.id}"
            count += 1
        # Deleted accounts keep no push targets.
        await session.execute(
            delete(DeviceToken).where(
                DeviceToken.user_id.in_(select(User.id).where(User.deleted_at.is_not(None)))
            )
        )
    return count


async def purge_shop_out_intents(sm: async_sessionmaker[AsyncSession], *, days: int) -> int:
    """D-0.49 фаза B (юрист §5 п.2): сырые намерения «ушла в магазин» живут
    `shop_intent_retention_days` (120 = окно пересчёта 90 + буфер), дальше — хранение без цели.

    Одиночный DELETE, без батчей: строка узкая, объём — число уходов в магазин, а это на порядки
    меньше свайпов. Метрика уходов живёт в `shop_out_clicks` своей жизнью и своим сроком.
    """
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session, session.begin():
        result = await session.execute(
            delete(ShopOutIntent).where(ShopOutIntent.created_at < cutoff)
        )
        return cast("CursorResult[Any]", result).rowcount or 0


async def purge_shop_interactions(
    sm: async_sessionmaker[AsyncSession],
    *,
    days: int,
    batch: int,
    model: type[ShopInteraction] | type[ShopView] = ShopInteraction,
) -> int:
    """Журнал решений Shop (план ленты 25.09, S-LOG): сырьё живёт `interaction_retention_days`
    (90). Батчами в цикле — крупнейшая таблица проекта, и одиночный DELETE держал бы локи.

    Здесь, а не в ночном пересчёте вкуса (`feed_signals.recompute_taste_profiles`), и БЕЗ гарда
    `feed_signals_enabled`: у того ретеншн останавливается вместе с флагом (см. его докстринг),
    а хранение сверх срока от выключенного сбора законнее не становится."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    total = 0
    for _ in range(_MAX_BATCHES):
        async with sm() as session, session.begin():
            ids = (
                await session.scalars(
                    select(model.id).where(model.created_at < cutoff).limit(batch)
                )
            ).all()
            if ids:
                await session.execute(delete(model).where(model.id.in_(ids)))
        total += len(ids)
        if len(ids) < batch:
            return total
    _log.warning(
        "retention: %s purge hit the batch cap, tail left for tomorrow", model.__tablename__
    )
    return total


async def null_stale_shop_positions(
    sm: async_sessionmaker[AsyncSession],
    *,
    days: int,
    batch: int,
    model: type[ShopInteraction] | type[ShopView] = ShopInteraction,
) -> int:
    """§12.1 legal, как у Даром: `position` / `session_seq` / `explore` журнала Shop NULL-яются
    через `interaction_position_ttl_days` (14) — позиционные данные исчерпывают цель раньше
    строки. Флаг не проверяется по той же причине, что у `purge_shop_interactions`."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    # Волна 2: та же чистка у просмотров вертикальной ленты (`shop_views`), свой список колонок.
    cols = SHOP_VIEW_POSITION_COLUMNS if model is ShopView else SHOP_POSITION_COLUMNS
    total = 0
    for _ in range(_MAX_BATCHES):
        async with sm() as session, session.begin():
            ids = (
                await session.scalars(
                    select(model.id)
                    .where(
                        model.created_at < cutoff,
                        # Волна C: и серверный лог выдачи — список на модели (`POSITION_COLUMNS`).
                        or_(*(getattr(model, col).is_not(None) for col in cols)),
                    )
                    .limit(batch)
                )
            ).all()
            if ids:
                await session.execute(
                    update(model).where(model.id.in_(ids)).values(dict.fromkeys(cols))
                )
        total += len(ids)
        if len(ids) < batch:
            return total
    _log.warning("retention: shop position-null pass hit the batch cap, tail left for tomorrow")
    return total


async def purge_session_analytics(
    sm: async_sessionmaker[AsyncSession], *, days: int, actor_days: int | None = None
) -> int:
    """D-60 (legal-gate, ст.5 ч.1 п.7): строки analytics_events С session-псевдонимом — это
    поведенческая телеметрия, ей положен потолок хранения (12 мес). Чисто агрегатные записи
    (session_id IS NULL) остаются вечными by design (D-34): в них нечего деанонимизировать.

    D-183: строки С ЧЕЛОВЕКОМ — тот же потолок 12 месяцев (`days`), а раньше, через
    `actor_days` (180), с них снимается привязка: `actor_id`, `episode_id`, ссылка на запуск и
    время устройства обнуляются (`analytics.DETACH_VALUES`, security 12.10 L-1), `actor_kv` = 0
    («была привязана»). Метка нужна ровно для удаления: строка без человека и без сессии иначе
    выглядела бы агрегатной и жила бы вечно, вопреки обещанию «не более 12 месяцев». Порядок —
    сначала удаление, потом снятие привязки: наоборот строки старше года успели бы потерять
    человека раньше, чем их удалят, и это было бы то же самое, только дольше.

    Смена ключа (security 12.10, M-2): привязка снимается и со строк ЛЮБОГО возраста, у которых
    `actor_kv` не текущая версия (`analytics.ACTOR_KV`). Ключ сменили — новые строки человека
    пишутся под новой версией, старые под новым ключом уже не находятся ни удалением аккаунта, ни
    путём человека, и держать их привязанными незачем; первая же ночь после выката их отвязывает.
    Процедура — в D-183 («Смена ключа»).
    """
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session, session.begin():
        result = await session.execute(
            delete(AnalyticsEvent).where(
                or_(
                    AnalyticsEvent.session_id.is_not(None),
                    AnalyticsEvent.actor_id.is_not(None),
                    AnalyticsEvent.actor_kv.is_not(None),
                ),
                AnalyticsEvent.created_at < cutoff,
            )
        )
        removed = cast("CursorResult[Any]", result).rowcount or 0
        # У строки с человеком `actor_kv` ≥ 1 всегда (0 бывает только у отвязанных, а у них
        # `actor_id` уже NULL), поэтому «не текущая версия» здесь и значит «не 0 и не текущая».
        # `is_distinct_from` — чтобы и NULL (строки быть не должно) не держал привязку вечно.
        stale = AnalyticsEvent.actor_kv.is_distinct_from(analytics.ACTOR_KV)
        if actor_days is not None:
            actor_cutoff = datetime.now(UTC) - timedelta(days=actor_days)
            stale = or_(stale, AnalyticsEvent.created_at < actor_cutoff)
        detached = await session.execute(
            update(AnalyticsEvent)
            .where(AnalyticsEvent.actor_id.is_not(None), stale)
            .values(**analytics.DETACH_VALUES)
        )
        removed += cast("CursorResult[Any]", detached).rowcount or 0
        # Security 21.09 (M-4): `shop_out_clicks.subid` — тот же session-псевдоним, тот же
        # потолок. Строка остаётся для сверки с кабинетом сети, псевдоним обнуляется.
        clicks = await session.execute(
            update(ShopOutClick)
            .where(ShopOutClick.subid.is_not(None), ShopOutClick.created_at < cutoff)
            .values(subid=None)
        )
        removed += cast("CursorResult[Any]", clicks).rowcount or 0
        return removed


async def purge_admin_audit(sm: async_sessionmaker[AsyncSession], *, days: int) -> int:
    """D-113: журнал привилегированных действий старше окна (3 года по умолчанию).

    Срок — гейт legal-advisor 2026-08-20: 3 года = общий срок исковой давности (ст. 196 ГК РФ),
    то есть верхняя граница, за которой у записи больше нет цели — риск, что решение модератора
    оспорят, к этому моменту закрыт. Держать дольше «на всякий случай» = хранение без цели
    (ст. 5 ч. 7).

    Якорь — `created_at` самой записи, и ТОЛЬКО он. Удаление аккаунта затронутого пользователя
    журнал НЕ трогает (см. докстринг модели): у него своё основание обработки, а зачистка по
    требованию субъекта противоречила бы самой цели — учёт решений оператора обязан переживать
    попытку «замести следы» бана за мошенничество.
    """
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session, session.begin():
        result = await session.execute(
            delete(AdminAuditLog).where(AdminAuditLog.created_at < cutoff)
        )
        return cast("CursorResult[Any]", result).rowcount or 0


async def purge_deleted_user_wardrobes(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    *,
    batch: int,
    grace_days: int,
) -> int:
    """Гардероб удалённых аккаунтов (security review 2026-08-19, HIGH).

        `account_service.delete_account` теперь чистит гардероб сразу — но это не закрывает вопрос:

        1. **Бэклог.** Все, кто удалился ДО правки, остались с фото в S3, а `delete_account` для них
           выходит рано по идемпотентности (`deleted_at is not None`) и второй раз не отработает.
           Этот проход — единственный, кто их подберёт.
        2. **Страховка.** Удаление аккаунта — soft, `User` физически не удаляется никогда, поэтому
           `ondelete="CASCADE"` на `wardrobe_items.user_id` не срабатывает и молчаливого «подберёт
           база» тут нет вообще.

    `grace_days` — то же окно, что у псевдонимизации телефона (30 дней). Пока `/auth/reactivate`
        способен вернуть аккаунт, его гардероб неприкосновенен: удалив шкаф на первую же ночь, мы бы
        восстанавливали человека в пустоту, и починить это было бы нечем (ревью деплоя 2026-08-20).
    """
    cutoff = datetime.now(UTC) - timedelta(days=grace_days)
    async with sm() as session:
        rows = (
            await session.execute(
                select(
                    WardrobeItem.id,
                    WardrobeItem.original_photo_key,
                    WardrobeItem.cutout_photo_key,
                )
                .join(User, User.id == WardrobeItem.user_id)
                .where(User.deleted_at.is_not(None), User.deleted_at < cutoff)
                .limit(batch)
            )
        ).all()
    if not rows:
        return 0

    # СНАЧАЛА объекты, ПОТОМ строки: читателя нет вовсе (аккаунт удалён), зато строка —
    # ЕДИНСТВЕННЫЙ след, ведущий к объекту: свипа по префиксу `wardrobe/` в проекте нет (в отличие
    # от `tryon-src/`). Удалив строку раньше объекта, мы бы потеряли ключ навсегда при первом же
    # сбое S3 — и обещание «подберёт следующий прогон» стало бы ложью, потому что следующий
    # прогон выводит ключи джойном к уже удалённым строкам.
    purged: list[int] = []
    for row_id, original, cutout in rows:
        try:
            for key in (original, cutout):
                if key:
                    await storage.delete(key)
        except Exception:  # noqa: BLE001 — строку НЕ удаляем: она и есть указатель для ретрая
            _log.warning("retention: wardrobe photo delete failed, row %s kept for retry", row_id)
            continue
        purged.append(row_id)

    if purged:
        async with sm() as session, session.begin():
            await session.execute(delete(WardrobeItem).where(WardrobeItem.id.in_(purged)))
    return len(purged)


async def purge_deleted_user_signals(
    sm: async_sessionmaker[AsyncSession], *, batch: int, grace_days: int
) -> int:
    """Журнал решений, агрегаты вкуса, сохранённое и намерения удалённых аккаунтов (гейт-прогон
    2026-08-30, HIGH; фаза B D-0.49 добавила `shop_out_intents` и `user_store_taste`, план ленты
    25.09 — журнал решений Shop `shop_interactions`).

    «Подберёт база» тут не работает — удаление аккаунта МЯГКОЕ (`account_service` ставит
    `deleted_at`, строка `users` остаётся), поэтому `ondelete="CASCADE"` на всех этих FK не
    срабатывает никогда.

    Намерения и оба агрегата `account_service.delete_account` теперь сносит СРАЗУ (юрист §5 п.2),
    поэтому здесь они — бэклог удалившихся до правки и страховка, как у гардероба.

    `grace_days` — то же окно, что у псевдонимизации телефона и у гардероба (30 дней): пока
    `/auth/reactivate` способен вернуть аккаунт, его лента и закладки неприкосновенны.

    Батчами В ЦИКЛЕ — а не одним DELETE, как большинство проходов в этом файле. Причина в объёме:
    журнал решений — крупнейшая таблица проекта (§12.1 feed-signals.md). Агрегаты вкуса идут
    по-юзерно:
    составной PK, суррогатного id нет, а строк на человека максимум «атомики × сезоны» (и
    «магазины» у вкуса по магазину).
    """
    cutoff = datetime.now(UTC) - timedelta(days=grace_days)
    gone = (
        select(User.id)
        .where(User.deleted_at.is_not(None), User.deleted_at < cutoff)
        .scalar_subquery()
    )
    total = 0

    async def _drain(
        model: type[ShopFavorite]
        | type[ShopSwipeLeft]
        | type[ShopOutIntent]
        | type[ShopInteraction],
    ) -> int:
        """Один батч-цикл по таблице с суррогатным id и колонкой `user_id`."""
        drained = 0
        for _ in range(_MAX_BATCHES):
            async with sm() as session, session.begin():
                ids = (
                    await session.scalars(
                        select(model.id).where(model.user_id.in_(gone)).limit(batch)
                    )
                ).all()
                if ids:
                    await session.execute(delete(model).where(model.id.in_(ids)))
            drained += len(ids)
            if len(ids) < batch:
                return drained
        _log.warning("retention: deleted-user pass hit the batch cap on %s", model.__tablename__)
        return drained

    async def _drain_by_user(
        model: type[UserCategoryTaste] | type[UserStoreTaste] | type[UserFeatureTaste],
    ) -> int:
        """Агрегат с составным PK (суррогатного id нет) — по-юзерно. Кандидаты берутся ИЗ САМОЙ
        таблицы, а не из `users`: иначе цикл вечно упирался бы в первый батч удалённых юзеров,
        у которых вкуса уже нет, и хвост за пределами батча не разгребался бы никогда."""
        drained = 0
        for _ in range(_MAX_BATCHES):
            async with sm() as session, session.begin():
                uids = (
                    await session.scalars(
                        select(model.user_id).where(model.user_id.in_(gone)).distinct().limit(batch)
                    )
                ).all()
                if not uids:
                    return drained
                result = await session.execute(delete(model).where(model.user_id.in_(uids)))
                drained += cast("CursorResult[Any]", result).rowcount or 0
        _log.warning("retention: deleted-user pass hit the batch cap on %s", model.__tablename__)
        return drained

    # Security 21.09 (H-1, третье повторение класса HIGH-2 2026-08-30): сохранённые и скрытые
    # товары магазинов тоже пер-юзерные, CASCADE при мягком удалении не срабатывает.
    total += await _drain(ShopFavorite)
    total += await _drain(ShopSwipeLeft)
    # D-0.49 фаза B: намерения «ушла в магазин» — тот же класс строк, тот же несработавший CASCADE.
    total += await _drain(ShopOutIntent)
    # План ленты 25.09 (S-LOG): журнал решений Shop — тот же класс.
    total += await _drain(ShopInteraction)
    total += await _drain_by_user(UserCategoryTaste)
    total += await _drain_by_user(UserStoreTaste)
    # Волна C (Ф2): подложка живого профиля — тот же класс агрегата, тот же несработавший CASCADE.
    total += await _drain_by_user(UserFeatureTaste)
    return total


async def purge_orphan_tryon_src(storage: StorageProvider, *, hours: int) -> int:
    """Осиротевшие фото тела `tryon-src/` (tester MEDIUM-2): нормальный путь удаляет их
    delete-after-fetch в воркере (+компенсация при фейле enqueue), но жёсткая смерть процесса
    между put и enqueue оставляет ПД-объект навсегда. Любой tryon-src старше N часов —
    гарантированный сирота (цепочка живёт минуты)."""
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    purged = 0
    for key, modified in await storage.list_keys("tryon-src/"):
        ts = modified if modified.tzinfo is not None else modified.replace(tzinfo=UTC)
        if ts < cutoff:
            try:
                await storage.delete(key)
                purged += 1
            except Exception:  # noqa: BLE001 — best-effort, доберём следующим прогоном
                _log.warning("retention: failed to purge orphan %s", key)
    return purged


async def purge_orphan_tryon_models(
    sm: async_sessionmaker[AsyncSession], storage: StorageProvider, *, hours: int
) -> int:
    """Осиротевшие фото модели `tryon-model/` (§3.3).

    Правило здесь ДРУГОЕ, чем у `tryon-src/`, и перепутать их дорого. Фото тела одноразовое:
    всё, что старше пары часов, — гарантированный сирота. Фото модели ПОСТОЯННОЕ: человек выбрал
    его один раз и пользуется месяцами, поэтому «старое» ничего не значит. Сирота тут — то, на что
    не ссылается ни один пользователь: замена фото, переход на готовую фигуру, удаление аккаунта.

    Возрастной порог всё равно нужен, но как ЗАЩИТА, а не как критерий: между `storage.put` и
    коммитом строки есть окно, и свежий, ещё не привязанный объект нельзя принимать за сироту.
    Отсюда и своя настройка `tryon_orphan_grace_hours` — «сутки» здесь про гонку, а не про то,
    сколько ПД разрешено лежать.
    """
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    async with sm() as session:
        referenced = set(
            (
                await session.scalars(
                    select(User.tryon_model_key).where(User.tryon_model_key.is_not(None))
                )
            ).all()
        )
    purged = 0
    for key, modified in await storage.list_keys("tryon-model/"):
        if key in referenced:
            continue
        ts = modified if modified.tzinfo is not None else modified.replace(tzinfo=UTC)
        if ts >= cutoff:
            continue  # свежий и ещё не привязанный — не трогаем
        try:
            await storage.delete(key)
            purged += 1
        except Exception:  # noqa: BLE001 — best-effort, доберём следующим прогоном
            _log.warning("retention: failed to purge orphan model %s", key)
    return purged


async def purge_orphan_tryon_composites(
    sm: async_sessionmaker[AsyncSession], storage: StorageProvider, *, hours: int
) -> int:
    """Осиротевшие кадры примерки `tryon/` — самые чувствительные объекты в проекте.

    Это не фото вещи и не фото тела до примерки: это ГОТОВЫЙ композит, где на фигуре человека
    (а у своего фото — и с его лицом) надета вещь. Свипа по этому префиксу не было вовсе, хотя
    оба соседних — `tryon-src/` и `tryon-model/` — им накрыты с самого начала.

    Строка исчезает раньше файла в двух местах, и оба глушат ошибку хранилища через
    `contextlib.suppress`: чистка старых слейтов (`daily_look_service._prune`) и ручное удаление
    образа. Третьим был сброс кадра при смене фигуры — его больше нет (D-123: смена фигуры
    сегодняшний образ не трогает). «Глушим — подберёт свип» было
    обещанием, которое некому исполнить, и путь сюда детерминированный, а не «моргнул S3»:
    достаточно, чтобы удаление объекта не прошло один раз, и ключ потерян навсегда — строки,
    которая на него указывала, уже нет.

    Правило — как у `purge_orphan_tryon_models`, а НЕ как у `tryon-src/`: сирота здесь тот, на
    кого не ссылается ни одна строка, а не тот, кто просто стар. Кадр примерки живёт ровно
    столько, сколько живёт образ, — месяцами, и по возрасту его судить нельзя.

    Ссылки на кадр держат ДВЕ таблицы: `Look.tryon_result_key` (примерка образа, включая копию у
    сохранённого образа дня — она под своим ключом, см. `look_service.copy_look`) и
    `TryOnResult.result_key` (одиночная примерка вещи из ленты). Забыть вторую значило бы стирать
    людям оплаченные результаты из истории примерок.

    Возрастной порог — защита от гонки, а не критерий: между `storage.put` и коммитом строки есть
    окно (`workers/look_tryon.py`, копия в `save_daily_look`), и свежий, ещё не
    привязанный кадр нельзя принимать за сироту. Окно — секунды, поэтому хватает суточного порога,
    и берётся он из `tryon_orphan_grace_hours`, а НЕ из `tryon_src_orphan_hours`: та вторая —
    ПД-политика сырого фото тела, и укоротить её ради 152-ФЗ значило бы заодно начать стирать
    свежие оплаченные кадры.

    152-ФЗ ст. 21 и оферта п. 6.8: удалять то, что перестало быть нужным, — обещание, а не уборка.
    """
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    async with sm() as session:
        referenced = set(
            (
                await session.scalars(
                    select(Look.tryon_result_key).where(Look.tryon_result_key.is_not(None))
                )
            ).all()
        )
        referenced |= set((await session.scalars(select(TryOnResult.result_key))).all())
    purged = 0
    # Префикс со слэшем не задевает соседей: `tryon-src/` и `tryon-model/` под него не подходят.
    for key, modified in await storage.list_keys("tryon/"):
        if key in referenced:
            continue
        ts = modified if modified.tzinfo is not None else modified.replace(tzinfo=UTC)
        if ts >= cutoff:
            continue  # свежий и ещё не привязанный — не трогаем
        try:
            await storage.delete(key)
            purged += 1
        except Exception:  # noqa: BLE001 — best-effort, доберём следующим прогоном
            _log.warning("retention: failed to purge orphan tryon composite %s", key)
    return purged


async def purge_orphan_tryon_videos(
    sm: async_sessionmaker[AsyncSession], storage: StorageProvider, *, hours: int
) -> int:
    """SWAP 2.0 (§2.5): видео первого образа на ней — тот же класс ПД, что кадр `tryon/`, и то же
    правило: сирота — объект без ссылки из `Look.video_key`, возрастной порог — только защита от
    гонки между `storage.put` и записью ключа. Путь к сироте детерминированный (security 19.10
    HIGH-1): образ входа удаляют из Шкафа, удаление файла после commit глушит ошибку хранилища.
    """
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    async with sm() as session:
        referenced = set(
            (await session.scalars(select(Look.video_key).where(Look.video_key.is_not(None)))).all()
        )
    purged = 0
    for key, modified in await storage.list_keys("tryon-video/"):
        if key in referenced:
            continue
        ts = modified if modified.tzinfo is not None else modified.replace(tzinfo=UTC)
        if ts >= cutoff:
            continue
        try:
            await storage.delete(key)
            purged += 1
        except Exception:  # noqa: BLE001 — best-effort, доберём следующим прогоном
            _log.warning("retention: failed to purge orphan tryon video %s", key)
    return purged


async def purge_feedback(sm: async_sessionmaker[AsyncSession], *, days: int) -> int:
    """D-72 (BA-gate): «Написать нам» holds free-text UGC tied to a user, so DONE rows get a
    retention window like every other PD-bearing table — purge N days after resolution. Alpha
    volume is tiny → no batching needed."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session, session.begin():
        result = await session.execute(
            delete(Feedback).where(
                Feedback.status == FeedbackStatus.DONE,
                Feedback.resolved_at.is_not(None),
                Feedback.resolved_at < cutoff,
            )
        )
        return cast("CursorResult[Any]", result).rowcount or 0


async def purge_moodboard(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    *,
    retention_days: int = moodboard_service.RETENTION_DAYS,
    draft_ttl_days: int = moodboard_service.DRAFT_TTL_DAYS,
    batch: int = 500,
) -> int:
    """D-182, анкета «Твой мудборд» (спека §5). Флагом `MOODBOARD_ENABLED` не гасится: срок
    обещан в тексте согласия и от выключения набора не продлевается.

    1. `SUBMITTED` старше 30 дней с отправки → фото из S3, контакты, имя, IP согласия и
       идентификаторы визита (ClientID Метрики, клик-идентификатор) обнуляются, у слотов фото
       обнуляется ключ, ставится `anonymized_at`. Ответы и события остаются: по ним решаем,
       переносить ли анкету в приложение.
    2. `DRAFT` без сохранений дольше 3 дней → удаляется целиком вместе с фото.

    Фото удаляются ДО строки: не удалилось — ключ всё равно уходит из строки, объект становится
    сиротой и уходит свипом `purge_orphan_moodboard_photos`.
    """
    now = datetime.now(UTC)
    anon_cutoff = now - timedelta(days=retention_days)
    draft_cutoff = now - timedelta(days=draft_ttl_days)
    done = 0
    for _ in range(_MAX_BATCHES):
        async with sm() as session:
            rows = (
                await session.execute(
                    select(MoodboardApplication.id, MoodboardApplication.photos)
                    .where(
                        or_(
                            and_(
                                MoodboardApplication.status == MoodboardStatus.SUBMITTED.value,
                                MoodboardApplication.anonymized_at.is_(None),
                                MoodboardApplication.submitted_at < anon_cutoff,
                            ),
                            and_(
                                MoodboardApplication.status == MoodboardStatus.DRAFT.value,
                                MoodboardApplication.updated_at < draft_cutoff,
                            ),
                        )
                    )
                    .order_by(MoodboardApplication.id)
                    .limit(batch)
                )
            ).all()
        if not rows:
            break
        for app_id, photos in rows:
            keys = [str(p["key"]) for p in photos if p.get("key")]
            await moodboard_service.delete_keys(storage, keys)
            async with sm() as session, session.begin():
                app = await session.get(MoodboardApplication, app_id, with_for_update=True)
                if app is None:
                    continue
                if app.status == MoodboardStatus.DRAFT.value:
                    if app.updated_at >= draft_cutoff:  # сохранили, пока мы удаляли фото
                        continue
                    await session.delete(app)
                else:
                    app.telegram = app.email = app.name = app.consent_ip = None
                    app.ym_client_id = app.click_id = app.click_id_kind = None
                    app.photos = [{**p, "key": None} for p in app.photos]
                    app.anonymized_at = now
                done += 1
        if len(rows) < batch:
            break
    return done


async def purge_orphan_moodboard_photos(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    *,
    hours: int = moodboard_service.PHOTO_ORPHAN_HOURS,
) -> int:
    """D-182: объекты под `moodboard/`, на которые не ссылается ни одна заявка (упал коммит после
    заливки, не удалился прошлый кадр слота или фото при ретеншне). Фото лица — ПД, вечной сироты
    в бакете быть не должно. Моложе `hours` не трогаем: залито, но ещё не закоммичено."""
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    listed = [
        key
        for key, modified in await storage.list_keys(moodboard_service.PHOTO_PREFIX)
        if modified < cutoff
    ]
    if not listed:
        return 0
    async with sm() as session:
        photo_lists = (await session.scalars(select(MoodboardApplication.photos))).all()
    referenced = {str(p["key"]) for photos in photo_lists for p in photos if p.get("key")}
    purged = 0
    for key in listed:
        if key in referenced:
            continue
        try:
            await storage.delete(key)
            purged += 1
        except Exception:  # noqa: BLE001 — best-effort, доберём следующим прогоном
            _log.warning("retention: failed to purge orphan moodboard photo %s", key)
    return purged


async def purge_referral_claims(sm: async_sessionmaker[AsyncSession]) -> int:
    """D-132: физически снести заявки приглашений с вышедшим окном (`referral_claim_ttl_days`).

    Заявка существует ровно затем, чтобы дожить до первого входа приглашённого. Не дожила —
    это хэш чужого номера без цели, и держать его нечем оправдать (ст. 5 ч. 5, 152-ФЗ). Окно
    считает не воркер: `expires_at` проставлен при создании, поэтому смена настройки не двигает
    задним числом уже выданные обещания.

    ⚠️ Физическое удаление, а не статус EXPIRED — та же логика, что у отказа «Это не я»
    (инвариант 1 спеки): мягкий флаг при проверке читается как фиктивная чистка. Исход в
    `referrals` это переживает: FK `claim_id` стоит на SET NULL.

    Батчинг не нужен — объём заявок на порядки меньше свайпов, а строка узкая. Само окно
    удаления при этом НИКОГДА не конвертирует молчание в начисление (инвариант 2): воркер только
    удаляет и не создаёт ни одной строки `Referral`.
    """
    return await referral_service.purge_expired_claims(sm)


async def purge_darom_transfers(sm: async_sessionmaker[AsyncSession], *, days: int = 30) -> int:
    """Журнал переноса вещей Даром в Шкаф (m20) живёт 30 дней после переноса фото
    (`29-darom-removal.md`, шаг 2). Строка без `copied_at` — незаконченный перенос, её не трогаем:
    это сигнал перезапустить `scripts/darom_purge.py`."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session, session.begin():
        res = cast(
            "CursorResult[Any]",
            await session.execute(
                delete(DaromItemTransfer).where(
                    DaromItemTransfer.copied_at.is_not(None), DaromItemTransfer.copied_at < cutoff
                )
            ),
        )
        return int(res.rowcount or 0)


async def purge_darom_notices(sm: async_sessionmaker[AsyncSession], *, days: int = 30) -> int:
    """Адресаты разового пуша дня релиза (m20) живут 30 дней: пуш разовый, дальше строка никому не
    нужна. Неотправленные тоже уходят — через месяц «Даром закрыт» уже не новость."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session, session.begin():
        res = cast(
            "CursorResult[Any]",
            await session.execute(
                delete(DaromReleaseNotice).where(DaromReleaseNotice.created_at < cutoff)
            ),
        )
        return int(res.rowcount or 0)


_FAILED = -1  # sentinel in `result`: this pass raised and was skipped, NOT "0 rows matched"


async def _pass(label: str, coro: Coroutine[Any, Any, int]) -> int:
    """Изолирует один проход от остальных (security review 2026-08-19, M-10). Раньше `run_retention`
    была плоской последовательностью `await` без единого try/except: сбой ЛЮБОГО прохода (упавший
    S3-запрос, таймаут БД) обрывал всю цепочку, и все проходы ПОСЛЕ него — включая
    `pseudonymize_phones` и `purge_feedback` — в тот день не бежали вовсе,
    без единого сигнала: `_log.info` в конце просто не выполнялся. Один изолированный сбой не
    должен стоить суток хранения ПД сверх опубликованной политики."""
    try:
        return await coro
    except Exception:
        _log.exception("retention pass failed, skipped: %s", label)
        return _FAILED


async def _render_cache_sweep(storage: StorageProvider) -> int:
    out = await render_cache.sweep(SessionFactory, storage)
    return out["stale"] + out["orphans"]


async def run_retention(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """ARQ cron entrypoint — runs all retention passes once. Best-effort; logs counts.

    Порядок между проходами важен и сохранён — `_pass` меняет только обработку ошибок ВНУТРИ
    прохода, не порядок вызовов между ними.
    """
    _ = ctx
    settings = get_settings()
    storage: StorageProvider = ctx.get("storage") or make_storage(settings)
    phones = await _pass("phones", pseudonymize_phones(SessionFactory, settings=settings))
    # D-0.49 фаза B (юрист §5 п.2): сырые намерения «ушла в магазин» — 120 дней, окно пересчёта
    # плюс буфер. Порядковых обязательств нет: ночной пересчёт (03:20) читает только окно в 90
    # дней, то есть строки, которых этот проход (03:00) заведомо не касается.
    intents = await _pass(
        "shop_out_intents",
        purge_shop_out_intents(SessionFactory, days=settings.shop_intent_retention_days),
    )
    # Журнал решений Shop (S-LOG): сначала позиции (14 дней), потом сами строки (90). Вне гарда
    # `feed_signals_enabled` — см. докстринг `purge_shop_interactions`.
    shop_positions = await _pass(
        "shop_interaction_positions",
        null_stale_shop_positions(
            SessionFactory,
            days=settings.interaction_position_ttl_days,
            batch=settings.retention_batch_size,
        ),
    )
    shop_interactions = await _pass(
        "shop_interactions",
        purge_shop_interactions(
            SessionFactory,
            days=settings.interaction_retention_days,
            batch=settings.retention_batch_size,
        ),
    )
    # Просмотры вертикальной ленты (волна 2): те же 14 / 90 дней, что у журнала решений.
    await _pass(
        "shop_view_positions",
        null_stale_shop_positions(
            SessionFactory,
            days=settings.interaction_position_ttl_days,
            batch=settings.retention_batch_size,
            model=ShopView,
        ),
    )
    await _pass(
        "shop_views",
        purge_shop_interactions(
            SessionFactory,
            days=settings.interaction_retention_days,
            batch=settings.retention_batch_size,
            model=ShopView,
        ),
    )
    # P5.1: агрегат «кампания × день» СТРОГО ДО чистки — иначе он окажется пустым ровно за те
    # дни, ради которых заведён. Отдельным джобом делать не стал: порядок «сложить, потом
    # удалить» — единственное, что защищает агрегат от дыр, а два независимых расписания эту
    # гарантию отдают за ничего. Окно пересчёта на день шире ретеншна: догоняющий запуск (джоба
    # не бежала сутки) не должен оставить в сетке пропуск.
    #
    # ⚠️ `_pass` изолирует падение прохода, но не отменяет порядок: если rollup упал, чистка
    # ниже всё равно унесёт сырьё. Это принятый размен — держать ПД сверх опубликованного срока
    # ради полноты аналитики нельзя (legal-гейт §2.2 п. 5).
    acq_rollup = await _pass(
        "acq_daily_rollup",
        acquisition_service.rollup_daily(
            SessionFactory, days=settings.acquisition_clicks_retention_days + 1
        ),
    )
    # Клики атрибуции (UTM + хэш IP): окно матчинга 72ч, дальше держать незачем —
    # псевдонимизированные ПД без цели (см. acquisition_clicks_retention_days).
    acq_clicks = await _pass("acq_clicks", acquisition_service.cleanup_clicks(SessionFactory))
    analytics_rows = await _pass(
        "analytics",
        purge_session_analytics(
            SessionFactory,
            days=settings.analytics_session_retention_days,
            actor_days=settings.analytics_actor_retention_days,
        ),
    )
    tryon_src = await _pass(
        "tryon_src_orphans", purge_orphan_tryon_src(storage, hours=settings.tryon_src_orphan_hours)
    )
    # Фото фигуры и кадры примерки — на `tryon_orphan_grace_hours`, НЕ на соседней
    # `tryon_src_orphan_hours`. Значение то же, причина разная: у сырого фото тела порог — это
    # ПД-политика (сутки и ни часом больше), здесь — защита от окна между заливкой объекта и
    # коммитом строки. Пока обе роли висели на одной переменной, правка ради 152-ФЗ начинала
    # сносить свежие оплаченные кадры.
    tryon_models = await _pass(
        "tryon_model_orphans",
        purge_orphan_tryon_models(SessionFactory, storage, hours=settings.tryon_orphan_grace_hours),
    )
    feedback_rows = await _pass(
        "feedback", purge_feedback(SessionFactory, days=settings.feedback_retention_days)
    )
    audit_rows = await _pass(
        "admin_audit",
        purge_admin_audit(SessionFactory, days=settings.admin_audit_retention_days),
    )
    wardrobes = await _pass(
        "wardrobes",
        purge_deleted_user_wardrobes(
            SessionFactory,
            storage,
            batch=settings.retention_batch_size,
            # То же окно, что и у псевдонимизации телефона: пока `/auth/reactivate` может вернуть
            # аккаунт (30 дней, `api/auth.py`), его гардероб трогать нельзя — иначе человек
            # восстанавливается в пустой шкаф, и это необратимо.
            grace_days=settings.phone_pseudonymize_days,
        ),
    )
    referral_claims = await _pass("referral_claims", purge_referral_claims(SessionFactory))
    darom_transfers = await _pass("darom_transfers", purge_darom_transfers(SessionFactory))
    darom_notices = await _pass("darom_notices", purge_darom_notices(SessionFactory))
    # D-182: анкеты мудборда — ДО свипа сирот: проход унесёт ключи из строк, и не удалившиеся
    # объекты свип подберёт на следующем прогоне (сирота моложе суток не трогается).
    moodboard_rows = await _pass("moodboard", purge_moodboard(SessionFactory, storage))
    moodboard_orphans = await _pass(
        "moodboard_photo_orphans", purge_orphan_moodboard_photos(SessionFactory, storage)
    )
    # Сырьё/агрегат вкуса и закладки ушедших. Grace — тот же, что у гардероба и телефона: пока
    # `/auth/reactivate` может вернуть аккаунт, его ленту трогать нельзя.
    #
    # Стоит ДО ночного пересчёта профиля (03:00 против 03:20 в `worker.py`) намеренно: сначала
    # ретеншн уносит строки, потом пересчёт идёт уже по живым (`feed_signals._opted_users_subq`).
    # Обратный порядок означал бы, что профиль удалившегося успевает обновиться ещё раз.
    signal_rows = await _pass(
        "deleted_user_signals",
        purge_deleted_user_signals(
            SessionFactory,
            batch=settings.retention_batch_size,
            grace_days=settings.phone_pseudonymize_days,
        ),
    )
    # Кадры примерки — ПОСЛЕДНИМИ, и место выбрано, а не досталось.
    #
    # Раньше свип стоял в середине, и обоснованием было «каждый проход обёрнут `_pass` (M-10),
    # падение одного не уносит следующие». Изоляция там и правда есть, но она про исключение
    # внутри прохода — а единственный реальный способ уронить цепочку здесь другой: общий бюджет
    # времени на джобу. `WorkerSettings.job_timeout` один на всё (посчитан от лестницы
    # модерации, не от ретеншна), и когда он истечёт, ARQ снимет джобу целиком — вместе со всем,
    # что стоит ПОСЛЕ. `_pass` про это не знает и знать не может.
    #
    # А этот проход — самый долгий кандидат: он листает ВЕСЬ префикс `tryon/`, где композиты
    # копятся месяцами, потому что судит по ссылкам, а не по возрасту. Держать за ним `feedback`,
    # `admin_audit` и `wardrobes` значило ставить сутки хранения чужих ПД
    # сверх опубликованной политики в зависимость от того, сколько объектов накопилось в бакете.
    #
    # Переезд ничего не ломает: свип судит по ссылкам из `looks` и `tryon_results`, а этих двух
    # таблиц не касается ни один другой проход — порядковых обязательств у него нет вообще, и
    # место ему выбирает ровно бюджет времени. Хвост — не понижение в правах: у свипа тоже своё
    # ПД-обязательство (152-ФЗ ст. 21, оферта п. 6.8), но он ОДИН, а за ним стояло несколько таких
    # же проходов. Когда времени не хватает на всех, дешевле сдвинуть на сутки один — тем более
    # что его порог (`tryon_orphan_grace_hours`) это защита от гонки, а не обещанное человеку
    # окно хранения, как 180 дней у «Написать нам».
    tryon_composites = await _pass(
        "tryon_composite_orphans",
        purge_orphan_tryon_composites(
            SessionFactory, storage, hours=settings.tryon_orphan_grace_hours
        ),
    )
    # SWAP 2.0, волна 0 (§2.4): кэш цепочки рендера — кадры тела старше 14 дней без попаданий и
    # сироты `tryon-cache/` без строки (грейс сутки). Свой проход, а не `tryon/`: там слушают
    # другие ссылки, и смешивать префиксы значило бы удалять чужое.
    render_cache_rows = await _pass("render_cache", _render_cache_sweep(storage))
    # SWAP 2.0, волна 1 (§2.3): отклонённые снимки тела из онбординга — не дольше часа.
    check_photos = await _pass("tryon_check", body_photo.sweep_check_photos(storage))
    # SWAP 2.0, волна 1 (§2.5): видео на ней без строки образа (security 19.10 HIGH-1).
    tryon_videos = await _pass(
        "tryon_video_orphans",
        purge_orphan_tryon_videos(SessionFactory, storage, hours=settings.tryon_orphan_grace_hours),
    )
    result = {
        "acq_daily_rollup": acq_rollup,
        "acq_clicks": acq_clicks,
        "phones": phones,
        "shop_out_intents": intents,
        "shop_interaction_positions": shop_positions,
        "shop_interactions": shop_interactions,
        "analytics": analytics_rows,
        "tryon_src_orphans": tryon_src,
        "tryon_model_orphans": tryon_models,
        "tryon_composite_orphans": tryon_composites,
        "tryon_video_orphans": tryon_videos,
        "feedback": feedback_rows,
        "moodboard": moodboard_rows,
        "moodboard_photo_orphans": moodboard_orphans,
        "tryon_check_photos": check_photos,
        "referral_claims": referral_claims,
        "darom_transfers": darom_transfers,
        "darom_notices": darom_notices,
        "wardrobes": wardrobes,
        "deleted_user_signals": signal_rows,
        "admin_audit": audit_rows,
        "render_cache": render_cache_rows,
    }
    failed = [k for k, v in result.items() if v == _FAILED]
    if failed:
        _log.error("retention pass: %s (FAILED: %s)", result, failed)
    else:
        _log.info("retention pass: %s", result)
    return result
