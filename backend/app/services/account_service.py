"""Account deletion (ст.21 152-ФЗ, D-33). Soft-delete: set User.deleted_at (the anchor for
the 30d phone-pseudonymization worker), null the non-essential profile fields immediately,
drop push tokens. Blocked while the user is party to a live deal (protects the counterparty's
HOLD + chat audit). NOT a hard delete — that would cascade away the consent audit (now SET
NULL) and orphan live deals. After deletion, auth is blocked (403) everywhere."""

from __future__ import annotations

import contextlib
import logging
import secrets
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, delete, exists, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql import Update

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.analytics_event import AnalyticsEvent
from app.models.deal import Deal
from app.models.device_token import DeviceToken
from app.models.enums import (
    LIVE_DEAL_STATUSES,
    DealStatus,
    ItemStatus,
    ReferralClaimStatus,
    TelegramLinkState,
    WardrobeSourceType,
)
from app.models.event import EventSeen
from app.models.feature_quota_hit import FeatureQuotaHit
from app.models.item import Item
from app.models.look import Look
from app.models.new_accent import (
    SUBSCRIPTION_LIVE_WHERE,
    AccessPeriod,
    MoodBuild,
    MoodReport,
    ShopView,
    StyleProfile,
    StylistMemory,
    StylistMessage,
    StylistReport,
    Subscription,
)
from app.models.referral import ReferralLink, ReferralPhoneClaim
from app.models.shop import ShopFavorite, ShopSwipeLeft
from app.models.shop_interaction import ShopInteraction
from app.models.shop_out_intent import ShopOutIntent
from app.models.telegram_link import TelegramLink
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.models.user_category_taste import UserCategoryTaste
from app.models.user_consent import UserConsent
from app.models.user_feature_taste import UserFeatureTaste
from app.models.user_store_taste import UserStoreTaste
from app.models.wardrobe_custom_category import WardrobeCustomCategory
from app.models.wardrobe_drawer_pref import WardrobeDrawerPref
from app.models.wardrobe_item import WardrobeItem
from app.services import analytics, model_presets, render_cache
from app.services.storage import StorageProvider

_log = logging.getLogger(__name__)

# Причина, которой закрывается вещь ушедшего владельца. Одна строка на ДВА пути — штатное
# `delete_account` и разовый добор бэклога (`app/scripts/close_orphan_items.py`): разъедься
# формулировки, и на один и тот же факт в базе лежали бы две разные причины отказа.
OWNER_DELETED_REASON = "Владелец удалил аккаунт."

# Статусы, которые удаление аккаунта НЕ перезаписывает. HANDED_OVER/REJECTED — уже терминальны,
# а WITHDRAWN вдобавок несёт смысл «хозяйка сама сняла»: перезапись его в REJECTED затёрла бы этот
# факт и в метрике, и в причине отказа (terminal_at на нём уже стоит, ретеншн вещь и так заберёт).
ITEM_STATUSES_KEPT_ON_DELETE = (
    ItemStatus.HANDED_OVER,
    ItemStatus.REJECTED,
    ItemStatus.WITHDRAWN,
)


def owner_deleted_clause(
    owner: ColumnElement[int] | InstrumentedAttribute[int],
) -> ColumnElement[bool]:
    """EXISTS по `users`: владелец из колонки `owner` — удалённый аккаунт (`deleted_at` стоит).

    Форма выбрана под самый горячий запрос продукта — ленту (B-85). `NOT EXISTS` планировщик
    сворачивает в анти-джойн по `users_pkey`, то есть один индексный зонд на КАЖДУЮ уже
    отобранную строку, без второго прохода по `items` и без сортировки; ведущий индекс ленты
    (`ix_items_feed_score_active`) остаётся ведущим. Джойна на страницу это не добавляет:
    EXISTS коррелирован, а не соединён. См. планы в docs/BUGFIXES.md (B-85).
    """
    return exists().where((User.id == owner) & (User.deleted_at.is_not(None)))


def retire_items_stmt(*where: ColumnElement[bool]) -> Update:
    """UPDATE, закрывающий вещи ушедшего владельца: → REJECTED с причиной `OWNER_DELETED_REASON`.

    Вынесен из `delete_account`, чтобы разовый добор бэклога закрывал вещи ТЕМ ЖЕ способом, а не
    похожим (B-85). `where` — что именно закрываем: у штатного удаления это `owner_id ==`, у
    скрипта — поимённый список безопасных id.

    `terminal_at` проставляется ЯВНО. Слушатель `models/lifecycle.py` живёт на `before_flush` и
    видит только ORM-присваивания — на массовый `update()` он не срабатывает вовсе, поэтому
    прежний комментарий здесь («terminal_at stamped by the lifecycle listener») был неверен:
    у закрытых удалением вещей якорь оставался NULL, а `purge_item_photos` берёт строки строго
    по `terminal_at IS NOT NULL` — фото такой вещи не покрывались ретеншном НИКОГДА.
    """
    return (
        update(Item)
        .where(Item.status.not_in(ITEM_STATUSES_KEPT_ON_DELETE), *where)
        .values(
            status=ItemStatus.REJECTED,
            rejected_reason=OWNER_DELETED_REASON,
            terminal_at=func.now(),
        )
    )


def unpin_geo_stmt(*where: ColumnElement[bool]) -> Update:
    """M2 (security-audit / D-43): снять приватную точку самовывоза — истинная координата уходит
    сразу, а не только после ретеншн-уборки. Второй общий кусок закрытия вещей (см. выше)."""
    return (
        update(Item)
        .where(Item.geo_pinned.is_(True), *where)
        .values(lat=None, lon=None, geo_pinned=False)
    )


async def _purge_new_accent(session: AsyncSession, user: User, user_id: int) -> list[str]:
    """SWAP 2.0, волна 0 (§3.8): всё, что 2.0 знает о человеке, уходит в момент удаления.

    - кэш цепочки рендера — производные фото тела (`tryon-cache/`): строки и объекты;
    - тред и память стилиста, стиль-профиль (+ объект коллажа);
    - журнал просмотров ленты: иначе строки с `user_id` жили бы 90 дней после удаления, тогда
      как решения ленты чистятся сразу (security 19.10);
    - живая подписка → `cancelled` (`account_deleted`): автосписание останавливается в волне 6;
    - мерки, дата рождения, знаки — обнуляются. `own_items_added` не трогаем: маркер бесплатных
      грантов живёт по номеру (`free_grants`), а не здесь.

    Возвращает ключи объектов S3 — удаляются после commit, как остальные.
    """
    keys = await render_cache.purge_user(session, user_id)
    collage = await session.scalar(
        select(StyleProfile.collage_key).where(StyleProfile.user_id == user_id)
    )
    if collage:
        keys.append(collage)
    # Волна 4 (блокер 4 гейта): фото из вопросов Нити — собрать ключи ДО удаления строк, иначе
    # снимок (может быть с человеком) остался бы в хранилище. Жалобы на ответы живут свой срок со
    # снимком без фото и с обнулённым `user_id`: удаление мягкое, SET NULL внешнего ключа само не
    # сработает — обнуляем здесь.
    from app.services.stylist.thread import photo_keys as stylist_photo_keys

    keys.extend(await stylist_photo_keys(session, user_id))
    # Волна 5 (4.4): все коллажи сборок; id задач провайдера с её фото — в сводку просьб об
    # удалении у Higgsfield (best effort, обещать нельзя). Жалобы на коллаж живут свой срок.
    from app.core.redis import redis as app_redis
    from app.services.mood import builds as mood_builds
    from app.services.mood import share as mood_share

    keys.extend(await mood_builds.collage_keys(session, user_id))
    # Коллажи из её жалоб: после «Сбросить» и пересборок у них нет строки сборки, а ниже жалоба
    # теряет ключ — без этой строки объект с её лицом не нашёл бы никто (security 22.10, N1).
    keys.extend(await mood_builds.reported_keys(session, user_id))
    # Картинки шеринга (на мудборде может быть её лицо) — сразу, не через суточный свип.
    keys.extend(await mood_share.purge_user(app_redis, user_id, ("mood", "stars")))
    await mood_builds.queue_delete_requests(
        app_redis, await mood_builds.face_request_ids(session, user_id)
    )
    # Жалоба остаётся без человека и без картинки: коллаж удаляется вместе со всеми (4.4).
    await session.execute(
        update(MoodReport)
        .where(MoodReport.user_id == user_id)
        .values(user_id=None, collage_key=None)
    )
    await session.execute(delete(MoodBuild).where(MoodBuild.user_id == user_id))
    await session.execute(
        update(StylistReport).where(StylistReport.user_id == user_id).values(user_id=None)
    )
    await session.execute(delete(StylistMessage).where(StylistMessage.user_id == user_id))
    await session.execute(delete(StylistMemory).where(StylistMemory.user_id == user_id))
    await session.execute(delete(StyleProfile).where(StyleProfile.user_id == user_id))
    await session.execute(delete(ShopView).where(ShopView.user_id == user_id))
    await session.execute(
        update(Subscription)
        .where(Subscription.user_id == user_id, text(SUBSCRIPTION_LIVE_WHERE))
        .values(status="cancelled", cancelled_at=func.now(), cancel_reason="account_deleted")
    )
    for field in (
        "figure",
        "height_cm",
        "size_top",
        "size_bottom",
        "size_shoe",
        "birth_day",
        "birth_month",
        "birth_year",
        "sun_sign",
        "venus_sign",
    ):
        setattr(user, field, None)
    return keys


async def delete_account(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, storage: StorageProvider
) -> None:
    old_avatar: str | None = None
    wardrobe_keys: list[str] = []
    autopost_keys: list[str] = []
    async with sm() as session, session.begin():
        # Волна 5: лок сборок коллажа — ДО строки `users`, в том же порядке, что конец сборки в
        # воркере. Иначе дедлок: удаление держит `users` и ждёт сборку, воркер держит сборку и
        # ждёт `users` по внешнему ключу; Postgres убивал воркер, и готовый коллаж оставался в
        # хранилище без строки (tester 22.10, M-5).
        from app.services.mood import builds as mood_builds

        await mood_builds.lock(session, user_id)
        user = await session.get(User, user_id, with_for_update=True)
        if user is None or user.deleted_at is not None:
            return  # already gone (idempotent)
        live = await session.scalar(
            select(Deal.id)
            .where(
                Deal.status.in_(LIVE_DEAL_STATUSES),
                or_(Deal.giver_id == user_id, Deal.receiver_id == user_id),
            )
            .limit(1)
        )
        if live is not None:
            raise AppError(
                "active_deal_exists", "Сначала заверши активные сделки, потом удаляй аккаунт.", 409
            )
        user.deleted_at = datetime.now(UTC)
        # Immediate PD minimization (phone is pseudonymized later by the 30d worker, D-32).
        old_avatar = user.avatar_url
        # §3.3: фото модели для примерки. СВОЁ фото — снимок в полный рост, человек узнаваем
        # целиком; при удалении аккаунта оно обязано уйти вместе с остальным. Готовую фигуру не
        # трогаем — она общая, и удалив `models/m.jpg`, мы сломали бы выбор у всех остальных.
        #
        # Подобрать его было бы некому: `purge_orphan_tryon_models` считает сиротой то, на что не
        # ссылается ни один пользователь, а удаление аккаунта у нас МЯГКОЕ — строка остаётся и
        # продолжает ссылаться. Тот же класс промаха, что уже ловили с фото гардероба.
        old_model = (
            user.tryon_model_key
            if user.tryon_model_key and not model_presets.is_preset_key(user.tryon_model_key)
            else None
        )
        user.tryon_model_key = None
        user.name = None
        user.name_cases = None  # D-48: derived PD — drop the declensions with the name
        user.avatar_url = None
        user.bio = None  # B-04: drop «о себе» immediately (legal req 11)
        user.city = None
        user.district = None
        user.lat = None
        user.lon = None
        # QS-L3 (B-65, legal non-negotiable): clear the consent SNAPSHOT so a later reactivation
        # (D-33 gate) forces FRESH, specific, informed re-consent — reusing a pre-deletion consent
        # after the subject affirmatively deleted is not lawful consent (ст.9). The append-only
        # UserConsent audit rows stay (evidence of the prior lawful processing).
        old_consent_version = user.consent_version
        user.consent_given_at = None
        user.consent_version = None
        # Волна 7 (security M-2): и быстрые флаги целей. Гейт зарубежных вызовов смотрит на них, а
        # не на снимок, — без сброса после возврата аккаунта передачи шли бы по старому «да».
        user.trans_border_consent = False
        user.geo_consent = False
        # Волна 7 (security L-4): украденный refresh не оживает после возврата аккаунта.
        user.token_version += 1
        # Волна 7 (1.5): служебные поля входа и рекламный источник — не нужны после удаления.
        user.onboarding_state = None
        user.push_ask_state = None
        user.acq_source = user.acq_medium = user.acq_campaign = user.acq_content = None
        user.acq_term = None
        # BA-gap fix: retire the user's still-open items so a deleted account's giveaways leave the
        # feed and can't spawn a deal with an absent giver. Live-deal items can't exist here (the
        # 409 above blocks deletion) → every non-terminal item is safe to close → REJECTED (out of
        # feed + terminal_at → retention purges photos, D-32).
        #
        # ⚠️ Это РАЗОВАЯ подчистка в момент удаления, а не инвариант: мимо неё проходят строки,
        # удалённые до появления этой правки (2026-07-13), и гонка публикации в окне удаления.
        # Поэтому читающие ручки (лента, карточка, публичный профиль) обязаны фильтровать по
        # `owner_deleted_clause` САМИ, а бэклог добирается скриптом — см. B-85.
        await session.execute(retire_items_stmt(Item.owner_id == user_id))
        await session.execute(unpin_geo_stmt(Item.owner_id == user_id))
        await session.execute(delete(DeviceToken).where(DeviceToken.user_id == user_id))
        # Telegram-привязка (защитная мера D-55: «chat_id обнуляется при удалении аккаунта»).
        # До правки её не трогал никто: CASCADE по `telegram_links.user_id` при мягком удалении не
        # срабатывает, и бот продолжал отвечать удалённому аккаунту на /balance и /buy, а
        # chat_id — идентификатор человека в Telegram — жил бессрочно. Строку не удаляем, как и
        # при обычной отвязке (аудит), но chat_id гасим: он освобождает unique-слот, и тот же
        # человек сможет привязать чат к новому аккаунту. Согласие на канал — вместе со снимком
        # остальных согласий выше: после реактивации оно даётся заново.
        await session.execute(
            update(TelegramLink)
            .where(TelegramLink.user_id == user_id)
            .values(
                chat_id=None,
                state=TelegramLinkState.DISABLED,
                disabled_at=func.coalesce(TelegramLink.disabled_at, func.now()),
            )
        )
        user.telegram_consent = False
        # Согласие на её фото в коллаже (`mood_face`, гейт legal 22.10) — туда же: после
        # реактивации M10⁰ спрашивает снова, а не рисует с лицом по старому «да» (security M-5).
        user.mood_face_consent = None
        # Строка журнала: отзыв всех целей удалением (security L6 волны 7) — иначе последняя
        # строка показывала бы «да» при сброшенных флагах.
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=old_consent_version or get_settings().consent_version,
                phone_pd=True,  # договор, учёт удаления (ст. 6 ч. 1 п. 5)
                geo_pd=False,
                trans_border=False,
                push_transborder=False,
                age18=True,
                tos=True,
                tryon=False,
                telegram=False,
                mood_face=False,
                platform="account_deleted",
            )
        )
        # D-0.49 фаза B (юрист §5 п.2): намерения «ушла в магазин» и оба агрегата вкуса (по
        # категории, по магазину) — СРАЗУ, в этой же транзакции, не дожидаясь grace ретеншна.
        # CASCADE на их `user_id` не сработает: удаление мягкое, строка `users` остаётся — та же
        # дыра, что ловили с гардеробом ниже. Политика обещает «удаляется вместе с учётной
        # записью», и это про момент удаления, а не про 30-й день. Реактивация в окне grace
        # ничего не теряет по существу: агрегат по категории отстроится ночью из сырья Даром,
        # которое ретеншн держит до конца grace.
        await session.execute(delete(ShopOutIntent).where(ShopOutIntent.user_id == user_id))
        # План ленты 25.09 (S-LOG): журнал решений Shop — туда же, сразу: recsys.md §6 и Цель 12
        # обещают, что накопленное подстройкой магазинов уходит в момент удаления. Проход
        # `purge_deleted_user_signals` для него — бэклог и страховка, как для намерений.
        await session.execute(delete(ShopInteraction).where(ShopInteraction.user_id == user_id))
        await session.execute(delete(UserCategoryTaste).where(UserCategoryTaste.user_id == user_id))
        await session.execute(delete(UserStoreTaste).where(UserStoreTaste.user_id == user_id))
        # Волна C (Ф2): подложка живого профиля — производный профиль вкуса, уходит сразу.
        await session.execute(delete(UserFeatureTaste).where(UserFeatureTaste.user_id == user_id))
        # D-183 (security 12.10, legal 12.10): события аналитики, привязанные к человеку, —
        # отвязываются СРАЗУ, в этой же транзакции. Строки остаются (агрегатные счёты не
        # проседают задним числом), но ни `actor_id`, ни заходы, ни ссылка на запуск, ни время
        # устройства их больше с ним не связывают (`analytics.DETACH_VALUES`, L-1); `actor_kv` = 0
        # держит их в 12-месячной чистке. Ключа нет, а строки с людьми в таблице есть (ключ сняли
        # из env) — найти строки человека нечем: громко в лог, удаление аккаунта это не
        # останавливает. До включения привязки строк с людьми нет, и молчим. Строки под прежним
        # ключом (его сменили) здесь не находятся — их отвязывает ближайшая ночь ретеншна (M-2).
        actor_id = analytics.actor_id_for(user_id)
        if actor_id is not None:
            await session.execute(
                update(AnalyticsEvent)
                .where(AnalyticsEvent.actor_id == actor_id)
                .values(**analytics.DETACH_VALUES)
            )
        elif await session.scalar(select(exists().where(AnalyticsEvent.actor_id.is_not(None)))):
            _log.error(
                "account delete user=%s: ANALYTICS_ACTOR_KEY is unset, analytics rows of this "
                "person (if any) stay bound — unbind them once the key is back (D-183)",
                user_id,
            )
        # Примерочные композиты образов (§4.1) — ЛИЦО/ТЕЛО юзера на кадре: чистим сразу, как
        # аватар (security-review MEDIUM 2026-07-24). Ключи собираем в транзакции, файлы — после.
        tryon_keys = [
            k
            for k in await session.scalars(
                select(Look.tryon_result_key).where(
                    Look.user_id == user_id, Look.tryon_result_key.is_not(None)
                )
            )
            if k is not None  # is_not(None) уже отфильтровал; сужение типа для mypy
        ]
        # SWAP 2.0, волна 1 (§2.5): видео образа на её фото — то же лицо и тело.
        tryon_keys += [
            k
            for k in await session.scalars(
                select(Look.video_key).where(Look.user_id == user_id, Look.video_key.is_not(None))
            )
            if k is not None
        ]
        await session.execute(
            update(Look)
            .where(Look.user_id == user_id)
            .values(tryon_result_key=None, tryon_failed_slot=None, video_key=None)
        )
        # Одиночные примерки с 2026-07-31 тоже persist'ятся (аудит 2.4) — и точно так же несут
        # лицо и фигуру юзера. Оферта п. 6.8 обещает удаление вместе с учётной записью.
        tryon_keys += [
            k
            for k in await session.scalars(
                select(TryOnResult.result_key).where(TryOnResult.user_id == user_id)
            )
            if k is not None
        ]
        await session.execute(delete(TryOnResult).where(TryOnResult.user_id == user_id))
        # Гардероб (D-66). Security review 2026-08-19 (HIGH): слова `wardrobe` в этом файле не было
        # вовсе — и в `workers/retention.py` тоже. Фото своей одежды снимают дома, `storage.py`
        # сам их так и классифицирует («могут включать интерьеры квартир»); при этом удаление
        # аккаунта — soft, `User` физически не удаляется НИКОГДА, поэтому `ondelete="CASCADE"` на
        # `wardrobe_items.user_id` не срабатывает и подобрать их было некому. Результат: интерьер
        # квартиры удалившегося человека жил в S3 бессрочно, вопреки обещанию строкой ниже.
        wardrobe_keys = [
            k
            for row in await session.execute(
                select(WardrobeItem.original_photo_key, WardrobeItem.cutout_photo_key).where(
                    WardrobeItem.user_id == user_id
                )
            )
            for k in row
            if k
        ]
        await session.execute(delete(WardrobeItem).where(WardrobeItem.user_id == user_id))
        # D-142: КОПИИ его вещей в ЧУЖИХ шкафах. Тот же довод, что абзацем выше, только дыра
        # шире: снимок из «Избранного» — это копия чужого фото, лежащая под чужим `user_id`,
        # поэтому предыдущая зачистка её не видела вовсе. Фото одежды снимают дома, и обещание
        # «файл не живёт дольше своей ссылки» распространяется на копии ровно так же.
        #
        # ИСКЛЮЧЕНИЕ — тот, кто вещь реально ПОЛУЧИЛ. У него она физически на руках, и это
        # больше не чужая вещь, а его собственная: гасить ей фото значило бы стереть человеку
        # его же гардероб за поступок постороннего. Сделка COMPLETED — единственный признак,
        # который это подтверждает.
        received = select(Deal.item_id).where(
            Deal.giver_id == user_id, Deal.status == DealStatus.COMPLETED
        )
        copies = (
            await session.execute(
                select(
                    WardrobeItem.id,
                    WardrobeItem.original_photo_key,
                    WardrobeItem.cutout_photo_key,
                )
                .join(Item, Item.id == WardrobeItem.item_id)
                .where(
                    WardrobeItem.source_type == WardrobeSourceType.FEED_ITEM,
                    Item.owner_id == user_id,
                    WardrobeItem.user_id != user_id,
                    WardrobeItem.item_id.not_in(received),
                )
            )
        ).all()
        if copies:
            wardrobe_keys += [k for _, orig, cut in copies for k in (orig, cut) if k]
            # Строку удаляем целиком, а не гасим ключ: пустая плитка без фото в чужом шкафу — это
            # мусор, который человек не может ни починить, ни объяснить. Слоты образов
            # освобождаются каскадом по FK LookItem, как при обычном удалении вещи.
            await session.execute(
                delete(WardrobeItem).where(WardrobeItem.id.in_([c[0] for c in copies]))
            )
        # D-176 (спека tg-autopost §4.3): посты о её сделках, ещё не ушедшие в канал, снимаются
        # с очереди (`rejected`, причина `account_deleted`), копия фото вещи и креатив с ней
        # удаляются (privacy §6.4). Опубликованные не трогаем — в CRM у них отметка «аккаунт
        # удалён» и кнопка «Снять из канала». Импорт локальный: автопостинг тянет Shop и погоду,
        # а удалению аккаунта они не нужны.
        from app.services.autopost.service import on_account_deleted

        autopost_keys = await on_account_deleted(session, user_id)
        # Волна 7 (1.5): строки образов с реакциями и причинами — сразу (кадры и видео сняты выше,
        # состав образа уходит каскадом `look_items`). Раньше обнулялись только кадры.
        await session.execute(delete(Look).where(Look.user_id == user_id))
        # «Сохранённое» и «мимо» — сразу, а не через 30 дней ретеншна: шторка обещает, что
        # удалённое не вернётся и при возврате аккаунта.
        await session.execute(delete(ShopFavorite).where(ShopFavorite.user_id == user_id))
        await session.execute(delete(ShopSwipeLeft).where(ShopSwipeLeft.user_id == user_id))
        await session.execute(
            delete(WardrobeCustomCategory).where(WardrobeCustomCategory.user_id == user_id)
        )
        await session.execute(
            delete(WardrobeDrawerPref).where(WardrobeDrawerPref.user_id == user_id)
        )
        await session.execute(delete(FeatureQuotaHit).where(FeatureQuotaHit.user_id == user_id))
        await session.execute(delete(EventSeen).where(EventSeen.user_id == user_id))
        # Ссылку приглашения гасим сменой токена, а не удалением: CASCADE снёс бы строки `referrals`
        # и заявки — учёт рефералки (security L3 волны 7). Неподтверждённые заявки по ней — сразу.
        link_ids = select(ReferralLink.id).where(ReferralLink.owner_user_id == user_id)
        await session.execute(
            delete(ReferralPhoneClaim).where(
                ReferralPhoneClaim.referral_link_id.in_(link_ids),
                ReferralPhoneClaim.status == ReferralClaimStatus.PENDING,
            )
        )
        await session.execute(
            update(ReferralLink)
            .where(ReferralLink.owner_user_id == user_id)
            .values(token=secrets.token_urlsafe(8))
        )
        # Доступ на 30 дней сгорает (решение владельца 23.10): живой и оплаченные вперёд периоды
        # отзываются; платежи и кредиты остаются (учёт). Возврат денег — по запросу, как в волне 6.
        await session.execute(
            update(AccessPeriod)
            .where(
                AccessPeriod.user_id == user_id,
                AccessPeriod.revoked_at.is_(None),
                AccessPeriod.ends_at > func.now(),
            )
            .values(revoked_at=func.now(), revoke_reason="deleted")
        )
        # SWAP 2.0, волна 0 (§3.8): удаление мягкое, FK CASCADE новых таблиц не срабатывают —
        # чистим явно, в этой же транзакции.
        new_accent_keys = await _purge_new_accent(session, user, user_id)
    # After commit: best-effort purge of the avatar object from storage (B-04 legal req 12 — no
    # file kept past its reference). A stored key only; seeded http:// URLs aren't ours to delete.
    if old_avatar and not old_avatar.startswith("http"):
        with contextlib.suppress(Exception):
            await storage.delete(old_avatar)
    for key in (
        tryon_keys
        + wardrobe_keys
        + autopost_keys
        + new_accent_keys
        + ([old_model] if old_model else [])
    ):
        with contextlib.suppress(Exception):
            await storage.delete(key)
