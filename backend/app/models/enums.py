"""Domain enums for the SWAP data model."""

from __future__ import annotations

import enum
from datetime import UTC, datetime


class TryonCreditType(enum.StrEnum):
    """D-55: append-only журнал примерок — единственный источник баланса примерок
    (зеркало PointsTransaction; деньги ↔ баллы изолированы полностью).

    Знаки: WELCOME_GRANT / PURCHASE / BOT_BONUS / SPEND_REVERT > 0;
    SPEND = −1 (одна примерка); REFUND_CLAWBACK < 0 (денежный возврат остатка пакета);
    ADMIN_ADJUST — любой знак (ручная коррекция, кнопка в CRM — later).
    Списание = SPEND без парного SPEND_REVERT (HOLD/RELEASE-форма без лишней строки).
    """

    WELCOME_GRANT = "WELCOME_GRANT"
    PURCHASE = "PURCHASE"
    BOT_BONUS = "BOT_BONUS"
    SPEND = "SPEND"
    SPEND_REVERT = "SPEND_REVERT"
    REFUND_CLAWBACK = "REFUND_CLAWBACK"
    ADMIN_ADJUST = "ADMIN_ADJUST"


class CreditWallet(enum.StrEnum):
    """D-55 (амендмент 2026-07-29): два НЕЗАВИСИМЫХ кошелька в одном журнале tryon_credits —
    owner: «примерки и луки это две разные схемы, не связывать балансы». TRYON — одиночные
    примерки из ленты (1 кредит = 1 вызов провайдера); LOOK — примерки образа целиком
    (1 кредит = 1 лук, до 3 вызовов внутри). Балансы считаются раздельно, конвертации нет."""

    TRYON = "TRYON"
    LOOK = "LOOK"


class PaymentStatus(enum.StrEnum):
    """D-55: PENDING → SUCCEEDED | CANCELED, SUCCEEDED → REFUNDED (аудит 2.1, 2026-07-31).

    Повторный webhook по SUCCEEDED — no-op (идемпотентность зачисления). REFUNDED ставится,
    когда возвращена ВСЯ сумма: частичный возврат оставляет платёж SUCCEEDED и копится в
    `Payment.refunded_rub`, поэтому второй возврат того же платежа не может увести в минус.
    """

    PENDING = "PENDING"
    SUCCEEDED = "SUCCEEDED"
    CANCELED = "CANCELED"
    REFUNDED = "REFUNDED"


class OpsNotifyTargetKind(enum.StrEnum):
    """D-88: тип адресата служебных уведомлений оператора.

    MODERATOR — конкретный человек-модератор; чат резолвится через telegram_links в момент
    отправки, поэтому цель переживает перелинковку чата. CHAT — служебная группа с ботом:
    не завязана на личный аккаунт и переживает уход человека.
    """

    MODERATOR = "MODERATOR"
    CHAT = "CHAT"


class TelegramLinkState(enum.StrEnum):
    """D-65 FR-2: состояние привязки Telegram-чата.

    ACTIVE — бот пишет; DISABLED — юзер отвязал (/stop, DELETE, релинк чата к другому);
    BLOCKED — юзер заблокировал бота (403 при отправке), не ретраим.
    Привязка ≠ авторизация (149-ФЗ ч.10 ст.8): бот не создаёт сессий и не логинит.
    """

    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"
    BLOCKED = "BLOCKED"


class SizeScale(enum.StrEnum):
    """D-52: the size axis an atomic Category uses (hung off Category). None
    = no size (bags/accessories/socks/one-size). User-declared, NEVER neuro-inferred."""

    APPAREL = "APPAREL"  # RU numeric + letter (40..56)
    SHOE = "SHOE"  # RU adult shoe (36..46)
    KIDS_HEIGHT = "KIDS_HEIGHT"  # рост, cm (56..158)
    KIDS_SHOE = "KIDS_SHOE"  # RU kids shoe (16..35)


class ItemSize(enum.StrEnum):
    """D-52: scale-namespaced size codes — the prefix carries the scale, so «44» is never ambiguous
    (`APPAREL_44` vs a shoe). MVP: whole sizes only, no half-sizes. Purely descriptive/filterable —
    does NOT touch price (D-02). Display labels live in category_service.SIZE_SCALE_OPTIONS."""

    # APPAREL — RU numeric (letter shown in the label)
    APPAREL_40 = "APPAREL_40"
    APPAREL_42 = "APPAREL_42"
    APPAREL_44 = "APPAREL_44"
    APPAREL_46 = "APPAREL_46"
    APPAREL_48 = "APPAREL_48"
    APPAREL_50 = "APPAREL_50"
    APPAREL_52 = "APPAREL_52"
    APPAREL_54 = "APPAREL_54"
    APPAREL_56 = "APPAREL_56"
    # SHOE — RU adult 36..46
    # 35 — край взрослой шкалы (владелец 23.09: женская обувь Спортмастера начинается с 35).
    SHOE_35 = "SHOE_35"
    SHOE_36 = "SHOE_36"
    SHOE_37 = "SHOE_37"
    SHOE_38 = "SHOE_38"
    SHOE_39 = "SHOE_39"
    SHOE_40 = "SHOE_40"
    SHOE_41 = "SHOE_41"
    SHOE_42 = "SHOE_42"
    SHOE_43 = "SHOE_43"
    SHOE_44 = "SHOE_44"
    SHOE_45 = "SHOE_45"
    SHOE_46 = "SHOE_46"
    # KIDS_HEIGHT — рост, cm (standard RU/EU grid, 6cm steps)
    KIDS_H_56 = "KIDS_H_56"
    KIDS_H_62 = "KIDS_H_62"
    KIDS_H_68 = "KIDS_H_68"
    KIDS_H_74 = "KIDS_H_74"
    KIDS_H_80 = "KIDS_H_80"
    KIDS_H_86 = "KIDS_H_86"
    KIDS_H_92 = "KIDS_H_92"
    KIDS_H_98 = "KIDS_H_98"
    KIDS_H_104 = "KIDS_H_104"
    KIDS_H_110 = "KIDS_H_110"
    KIDS_H_116 = "KIDS_H_116"
    KIDS_H_122 = "KIDS_H_122"
    KIDS_H_128 = "KIDS_H_128"
    KIDS_H_134 = "KIDS_H_134"
    KIDS_H_140 = "KIDS_H_140"
    KIDS_H_146 = "KIDS_H_146"
    KIDS_H_152 = "KIDS_H_152"
    KIDS_H_158 = "KIDS_H_158"
    # 164…176 — подростковый рост (владелец 23.09: у Спортмастера «164-170», «170-176»).
    KIDS_H_164 = "KIDS_H_164"
    KIDS_H_170 = "KIDS_H_170"
    KIDS_H_176 = "KIDS_H_176"
    # KIDS_SHOE — RU kids 16..35
    KIDS_S_16 = "KIDS_S_16"
    KIDS_S_17 = "KIDS_S_17"
    KIDS_S_18 = "KIDS_S_18"
    KIDS_S_19 = "KIDS_S_19"
    KIDS_S_20 = "KIDS_S_20"
    KIDS_S_21 = "KIDS_S_21"
    KIDS_S_22 = "KIDS_S_22"
    KIDS_S_23 = "KIDS_S_23"
    KIDS_S_24 = "KIDS_S_24"
    KIDS_S_25 = "KIDS_S_25"
    KIDS_S_26 = "KIDS_S_26"
    KIDS_S_27 = "KIDS_S_27"
    KIDS_S_28 = "KIDS_S_28"
    KIDS_S_29 = "KIDS_S_29"
    KIDS_S_30 = "KIDS_S_30"
    KIDS_S_31 = "KIDS_S_31"
    KIDS_S_32 = "KIDS_S_32"
    KIDS_S_33 = "KIDS_S_33"
    KIDS_S_34 = "KIDS_S_34"
    KIDS_S_35 = "KIDS_S_35"
    # 36…40 — подростковая обувь (владелец 23.09: у Спортмастера детская обувь до 40).
    KIDS_S_36 = "KIDS_S_36"
    KIDS_S_37 = "KIDS_S_37"
    KIDS_S_38 = "KIDS_S_38"
    KIDS_S_39 = "KIDS_S_39"
    KIDS_S_40 = "KIDS_S_40"


# D-52: which ItemSize members belong to each scale (derived from the name prefix — the single
# source of truth for validation + the catalog's per-scale chip list).
_SIZE_PREFIX: dict[SizeScale, str] = {
    SizeScale.APPAREL: "APPAREL_",
    SizeScale.SHOE: "SHOE_",
    SizeScale.KIDS_HEIGHT: "KIDS_H_",
    SizeScale.KIDS_SHOE: "KIDS_S_",
}
SIZE_SCALE_MEMBERS: dict[SizeScale, tuple[ItemSize, ...]] = {
    scale: tuple(s for s in ItemSize if s.name.startswith(prefix))
    for scale, prefix in _SIZE_PREFIX.items()
}


class EventStatus(enum.StrEnum):
    """Admin-published offline-swap announcement lifecycle (D-49). No user-generated events.

    DRAFT     — created in the CRM, invisible to users.
    PUBLISHED — visible to users of the event's city until ends_at.
    ENDED     — auto-transition by the worker after ends_at. Terminal.
    CANCELLED — admin withdrew before ends_at. Terminal.

    No reverse transitions — a needed re-run is a fresh DRAFT, not a resurrection (keeps
    EventSeen + the already-sent event:ended WS history coherent).
    """

    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ENDED = "ENDED"
    CANCELLED = "CANCELLED"


class WardrobeSourceType(enum.StrEnum):
    """D-66: where a WardrobeItem's photo came from.

    OWN       — the user photographed their own garment (title = user input / auto-detect D-67).
    SHOP_PRODUCT — товар магазина-партнёра, занесённый в шкаф ДО покупки (владелец 22.09: «в этом
                и смысл, что ты смотришь, как вещь вписывается до покупки»). Снимок: кадр
                копируется в приватный ключ, название и категория застывают, ссылка
                `shop_product_id` гаснет, когда товар уезжает из каталога. Вещи у человека НЕТ
                физически, а примерять и класть в образы — можно.

    `FEED_ITEM` (вещь из ленты Даром) снят вместе с линией: m20 перевёл такие строки в OWN или
    удалил. Значение осталось только в типе Postgres.
    """

    OWN = "OWN"
    SHOP_PRODUCT = "SHOP_PRODUCT"


class BgStatus(enum.StrEnum):
    """D-66: background-removal state of a WardrobeItem photo (self-host rembg worker).

    PENDING → DONE (cutout ready) / FAILED (after retries; UI falls back to the original —
    a failed cutout never blocks using the item in a look).
    """

    PENDING = "PENDING"
    DONE = "DONE"
    FAILED = "FAILED"


class WardrobeDisplayMode(enum.StrEnum):
    """D-66: which photo the wardrobe shows for an item (per-item toggle — cutout quality varies).

    AUTO     — cutout when bg_status=DONE, else the original (default).
    ORIGINAL — the user explicitly kept the background.
    """

    AUTO = "AUTO"
    ORIGINAL = "ORIGINAL"


class WardrobeWarmth(enum.StrEnum):
    """D-118: насколько вещь утеплена. Второй уровень атрибутов гардероба — до него погодная
    шкала знала только ГРУППУ, и шерстяной свитер с хлопковой майкой были для неё одной строкой
    `TOPS` с одинаковым баллом при +30.

    LIGHT — майка, шорты, сарафан, босоножки, панама, ветровка.
    MID   — рубашка, джинсы, платье миди, кроссовки, тренч. Это и есть базовая кривая группы.
    WARM  — свитер, тёплые брюки, пуховик, сапоги, шапка, шарф.

    **NULL — полноправное значение, а не дырка в данных.** Вещь, добавленная до D-118, и вещь,
    у которой распознавание не сработало (нет трансграничного согласия, kill-switch, мимо
    уверенности), warmth не получают — и считаются РОВНО как считались: по кривой группы. Поэтому
    выкат не требует бэкфилла и ничего не ломает задним числом.

    Три ступени, а не пять: шкале нужен знак и порядок величины, а не граммы утеплителя. Пять
    ступеней сделали бы разметку по фото менее надёжной, ничего не добавив к решению «этот свитер
    сегодня не надо».
    """

    LIGHT = "LIGHT"
    MID = "MID"
    WARM = "WARM"


class LookSlot(enum.StrEnum):
    """D-66: the slot a WardrobeItem fills in a Look. One item per slot EXCEPT ACCESSORY (multiple,
    capped in the service). Only TOP/BOTTOM/DRESS/OUTERWEAR are try-on-able on the body (fashn
    fit-groups); FOOTWEAR/BAG/ACCESSORY ride in the collage only (wardrobe.md §4.1)."""

    TOP = "TOP"
    BOTTOM = "BOTTOM"
    DRESS = "DRESS"
    OUTERWEAR = "OUTERWEAR"
    FOOTWEAR = "FOOTWEAR"
    BAG = "BAG"
    ACCESSORY = "ACCESSORY"


class FeedbackKind(enum.StrEnum):
    """D-72: «Написать нам» — the alpha bug/wish channel. User picks the type; no AI classification
    (BA-gate: minimal scope). OTHER needs no separate note — the whole body is free text."""

    BUG = "BUG"
    WISH = "WISH"
    OTHER = "OTHER"
    # SWAP 2.0, волна 1: «Пожаловаться на картинку» — кадр примерки на входе и на «Сегодня»
    # (требование Google Play к ИИ-генерации). `look_id` — в тексте обращения.
    AI_IMAGE = "AI_IMAGE"


class FeedbackPlatform(enum.StrEnum):
    """D-72: client platform stamped on a feedback row (diagnostic metadata, not PD).
    SCREAMING_SNAKE to match every other StrEnum in this file (BA-gate convention note)."""

    IOS = "IOS"
    ANDROID = "ANDROID"


class FeedbackStatus(enum.StrEnum):
    """D-72 triage state. Forward-only (NEW → SEEN → DONE), DONE terminal — no reverse transitions,
    mirroring EventStatus/D-63 (BA-gate). DONE anchors the retention purge (resolved_at)."""

    NEW = "NEW"
    SEEN = "SEEN"
    DONE = "DONE"


class AdminAuditAction(enum.StrEnum):
    """D-113: что именно сделал модератор. Значения — стабильный контракт журнала: их читают
    глазами через годы после события, поэтому переименование = потеря смысла старых строк.

    Список закрытый и намеренно узкий: сюда попадает только НЕОБРАТИМОЕ или ДЕНЕЖНОЕ — то, где
    вопрос «кто это сделал» может встать всерьёз. Просмотры, выгрузки и одобрения модерации не
    пишем: они обратимы, а шум обесценивает журнал (искать станет некому).
    """

    BILLING_ADJUST = "BILLING_ADJUST"  # ручная коррекция баланса примерок
    # Волна 6 (`24-wave6-spec.md` 5.4): ручной период доступа (демо для ревью сторов,
    # компенсация, поддержка) и его отзыв. Денежное по сути: доступ, за который не платили. В
    # `reason` — номер обращения и тариф, в `amount` — дней.
    ACCESS_COMP_GRANTED = "ACCESS_COMP_GRANTED"
    ACCESS_COMP_REVOKED = "ACCESS_COMP_REVOKED"
    USER_BANNED = "USER_BANNED"  # временный бан по жалобе (D-22/D-63)
    ITEM_TAKEDOWN = "ITEM_TAKEDOWN"  # снятие вещи модератором
    SEED_ACCOUNT_DELETED = "SEED_ACCOUNT_DELETED"  # снос посевного аккаунта (необратим)
    # noqa: S105 — это НАЗВАНИЕ действия в журнале, а не секрет; ruff видит «TOKEN» в имени.
    SEED_TOKEN_ISSUED = "SEED_TOKEN_ISSUED"  # noqa: S105 — выдан доступ к посевному (D-86)
    NOTIFY_TARGET_DELETED = "NOTIFY_TARGET_DELETED"  # удалён адресат ops-алертов
    CHAT_PHOTO_REMOVED = "CHAT_PHOTO_REMOVED"  # снятие фото из чужой переписки
    # Выключение ключа обратимо, и по букве правила выше сюда бы не попало. Но это единственное
    # действие в панели, которое СНИМАЕТ ВТОРОЙ ФАКТОР, — ровно тот случай, когда через год
    # спрашивают «кто и когда». Обратное включение не пишем: оно защиту возвращает, не снимает.
    PASSKEY_DISABLED = "PASSKEY_DISABLED"
    # Снятие бана по той же логике, что и выключение ключа: в журнал попадает то действие,
    # которое УБИРАЕТ защиту. «Кто вернул этого человека на площадку» — вопрос ровно того же
    # разбирательства, что и «кто его забанил», и ответ на половину вопроса бесполезен.
    USER_UNBANNED = "USER_UNBANNED"  # бан снят вручную из раздела «Люди»
    # Ответ автору обращения «Написать нам» (D-128). Обратимым он выглядит только на первый
    # взгляд: строку в БД удалить можно, а доставленное человеку сообщение — нет. Из всех
    # действий панели это единственное, где модератор ГОВОРИТ ОТ ЛИЦА СЕРВИСА постороннему
    # человеку, и вопрос «кто это написал» встаёт ровно так же, как «кто забанил».
    FEEDBACK_REPLIED = "FEEDBACK_REPLIED"
    # D-139 (draft), амендмент D-113 (07-decisions): приглашение, создание, отключение и сброс
    # учётки оператора — раздача и отзыв ПРИВИЛЕГИЙ, то есть ровно то необратимое, ради чего
    # журнал заведён. `ADMIN_ACCOUNT_ENABLED` пишем в отличие от `passkeys/enable`: включение
    # учётки ВОЗВРАЩАЕТ человеку доступ к ПД пользователей, и вопрос «кто вернул» встаёт так же,
    # как «кто отключил». В `reason` — только `label` инвайта или `invite:{id}`; ни токена, ни
    # пароля, ни хеша (R-45).
    ADMIN_INVITE_CREATED = "ADMIN_INVITE_CREATED"
    ADMIN_INVITE_REVOKED = "ADMIN_INVITE_REVOKED"
    ADMIN_ACCOUNT_CREATED = "ADMIN_ACCOUNT_CREATED"
    ADMIN_ACCOUNT_DISABLED = "ADMIN_ACCOUNT_DISABLED"
    ADMIN_ACCOUNT_ENABLED = "ADMIN_ACCOUNT_ENABLED"
    ADMIN_ACCOUNT_RESET = "ADMIN_ACCOUNT_RESET"
    # SWAP Shop, раздел «Магазины» в CRM (D-0.36, 08-ui-final §3). Выключение магазина гасит
    # его каталог у всех пользователей разом (и обратно), ручное снятие дёргает сеть партнёра и
    # переписывает каталог, решение по узлу категорий меняет ленту и подхватывается всеми
    # следующими снятиями — по каждому через месяц спросят «кто и когда». В `reason` — только
    # ключ коннектора / узла и новое значение, без ПД (миграция b7d2e4f19c53).
    SHOP_STORE_TOGGLED = "SHOP_STORE_TOGGLED"
    SHOP_SYNC_REQUESTED = "SHOP_SYNC_REQUESTED"
    SHOP_CATEGORY_DECIDED = "SHOP_CATEGORY_DECIDED"
    # Бюджет разбора кадров нейронкой (D-0.46): единственная ручка раздела, которая двигает
    # ДЕНЬГИ (до $1000/сутки на Anthropic). В `reason` — старое и новое значение, в `amount` —
    # новое в центах (NULL = бюджет снят). Security 24.09 (M-4), миграция a5df84339801.
    SHOP_FRAMES_BUDGET = "SHOP_FRAMES_BUDGET"
    # D-151: промокоды на баллы. Выпуск кода — эмиссия баллов (деньги пользователей), отзыв —
    # решение «этот код больше не действует». В `amount` — номинал, в `reason` — только `last4`
    # (полного кода в журнале нет и быть не должно).
    PROMO_CODE_CREATED = "PROMO_CODE_CREATED"
    PROMO_CODE_REVOKED = "PROMO_CODE_REVOKED"
    # D-166: промокоды для листовок. То же правило: в `amount` — номинал, в `reason` — только
    # `last4`. Показ полного кода в CRM — отдельное событие: код открывают для допечатки листовки.
    PROMO_CAMPAIGN_CREATED = "PROMO_CAMPAIGN_CREATED"
    PROMO_CAMPAIGN_REVOKED = "PROMO_CAMPAIGN_REVOKED"
    PROMO_CAMPAIGN_CODE_REVEALED = "PROMO_CAMPAIGN_CODE_REVEALED"
    # D-175/D-176: автопостинг в Telegram-канал. Пост в публичном канале — речь от лица сервиса
    # перед неограниченным кругом лиц, поэтому каждое решение по шаблону и посту пишется. В
    # `reason` — только id шаблона/поста и короткая причина модератора, без текста поста.
    AUTOPOST_TEMPLATE_CREATE = "AUTOPOST_TEMPLATE_CREATE"
    AUTOPOST_TEMPLATE_UPDATE = "AUTOPOST_TEMPLATE_UPDATE"
    AUTOPOST_TEMPLATE_ARCHIVE = "AUTOPOST_TEMPLATE_ARCHIVE"
    AUTOPOST_POST_EDIT = "AUTOPOST_POST_EDIT"
    AUTOPOST_POST_REGENERATE = "AUTOPOST_POST_REGENERATE"
    AUTOPOST_POST_APPROVE = "AUTOPOST_POST_APPROVE"
    AUTOPOST_POST_UNAPPROVE = "AUTOPOST_POST_UNAPPROVE"
    AUTOPOST_POST_REJECT = "AUTOPOST_POST_REJECT"
    AUTOPOST_POST_RETRY = "AUTOPOST_POST_RETRY"
    AUTOPOST_POST_MARK_PUBLISHED = "AUTOPOST_POST_MARK_PUBLISHED"
    AUTOPOST_POST_REMOVE = "AUTOPOST_POST_REMOVE"
    AUTOPOST_POST_GENERATE = "AUTOPOST_POST_GENERATE"
    AUTOPOST_POST_PACKSHOT = "AUTOPOST_POST_PACKSHOT"
    #: §14.3: модератор разложил вещи на холсте (или сбросил к автораскладке, `reason="reset"`).
    AUTOPOST_POST_LAYOUT = "AUTOPOST_POST_LAYOUT"
    #: §15: модератор поставил свою картинку вместо собранного креатива (`reason="custom"`) или
    #: вернул собранный (`reason="restore"`).
    AUTOPOST_POST_IMAGE = "AUTOPOST_POST_IMAGE"
    #: §17 (D-181), страница CRM «Мода»: новая версия сезонного гайда, выключатель тренда
    #: (`reason` = `<axis>:<value>:<mode>`), правка словаря фраз, пересборка трендов кнопкой.
    FASHION_GUIDE_UPDATE = "FASHION_GUIDE_UPDATE"
    FASHION_OVERRIDE = "FASHION_OVERRIDE"
    FASHION_PHRASE_CREATE = "FASHION_PHRASE_CREATE"
    FASHION_PHRASE_UPDATE = "FASHION_PHRASE_UPDATE"
    FASHION_REBUILD = "FASHION_REBUILD"
    #: D-182, анкета «Твой мудборд»: супер-админ открыл карточку с фото лица и фигуры. Просмотр,
    #: и по правилу выше сюда бы не попал, но журнал просмотров фото — условие юр-гейта 10.10:
    #: пока фото смотрит только человек, это не биометрия, и кто смотрел, должно быть видно. В
    #: `reason` — только слоты (`front,profile,full`), без контактов.
    MOODBOARD_PHOTO_VIEW = "MOODBOARD_PHOTO_VIEW"
    #: HR5 2026-10-19 (auth M-4): адресат ops-алертов включён или выключен из CRM. Выключение —
    #: как удаление: только супер-админ и не последнего включённого; `reason` — `on` / `off`.
    NOTIFY_TARGET_TOGGLED = "NOTIFY_TARGET_TOGGLED"
    #: HR5 2026-10-19 (data M-5): оператор CRM открыл фото чужого гардероба (интерьеры, D-66) в
    #: отчёте образов дня. Журнал просмотров по образцу `MOODBOARD_PHOTO_VIEW`.
    WARDROBE_PHOTO_VIEW = "WARDROBE_PHOTO_VIEW"
    #: Волна 4, Нить (`18-wave4-spec.md` 5.3): оператор открыл очередь жалоб на ответы — там
    #: переписка человека снимком, поэтому просмотр пишется, как у фото выше. В `reason` — статус
    #: фильтра и число строк на странице, без текстов.
    STYLIST_REPORT_VIEW = "STYLIST_REPORT_VIEW"
    #: Жалоба на ответ Нити разобрана: `reason` — новый статус (`reviewed` / `actioned`).
    STYLIST_REPORT_RESOLVED = "STYLIST_REPORT_RESOLVED"
    #: Волна 5 (`21-wave5-spec.md` 9.4): очередь жалоб на коллаж — там её лицо, если коллаж рисовали
    #: с её фото. Просмотр пишется с id снимков, разбор — с новым статусом.
    MOOD_REPORT_VIEW = "MOOD_REPORT_VIEW"
    MOOD_REPORT_RESOLVED = "MOOD_REPORT_RESOLVED"


class AutopostKind(enum.StrEnum):
    """D-175: вид поста в Telegram-канал. Значения строчные — так они записаны в спеке и в
    частичных индексах миграции (`kind='daily_look'`). Посты о сделках Даром (`deal_done`, D-176)
    сняты m20."""

    DAILY_LOOK = "daily_look"
    #: D-184: рубрика «образ для знака зодиака». Проходит весь путь образа дня (стилист, пэкшоты,
    #: GPT-картинка, диплинк), поэтому проверки «это пост-образ» идут через `is_look_kind`, а не
    #: через сравнение с `DAILY_LOOK`. Отдельные правила образа дня (один на день, «образ первым»,
    #: `/post-looks/latest`) остаются только за `DAILY_LOOK`.
    ZODIAC_LOOK = "zodiac_look"


#: Виды постов-образов: у них есть `PostLook`, пэкшоты, раскладка, картинка GPT и подпись к ней.
LOOK_KINDS: frozenset[str] = frozenset(
    {AutopostKind.DAILY_LOOK.value, AutopostKind.ZODIAC_LOOK.value}
)


def is_look_kind(kind: str | AutopostKind | None) -> bool:
    """Пост-образ (образ дня или рубрика знака), а не пост о сделке. Единый предикат на бэк и
    тесты: точечные `kind == DAILY_LOOK` означали бы, что рубрика не получит пэкшотов и картинки."""
    return kind is not None and str(kind) in LOOK_KINDS


class AutopostStatus(enum.StrEnum):
    """Жизненный цикл поста (спека tg-autopost §1, таблица статусов).

    draft → approved → publishing → published → removed; publishing → failed → approved;
    draft|approved → rejected; draft|approved (образ дня) → expired. rejected, expired, removed —
    концы."""

    DRAFT = "draft"
    APPROVED = "approved"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    FAILED = "failed"
    REJECTED = "rejected"
    EXPIRED = "expired"
    REMOVED = "removed"


class ShopInteractionOutcome(enum.StrEnum):
    """Решение по карточке Shop в журнале `shop_interactions` (план ленты 25.09, S-LOG).

    Уход в магазин (OUT) здесь НЕ бывает и появиться не должен: он живёт только в
    `shop_out_intents` без товара в открытом виде (M-1/D-60), а живому профилю отдаётся
    эфемерным счётчиком Valkey без `product_id` (`shop_signal_service.bump_out`).
    """

    HEART = "HEART"
    UNHEART = "UNHEART"
    SKIP = "SKIP"
    WARDROBE = "WARDROBE"
    # Поиск (02.10): сам запрос как решение без товара (`product_id` NULL, оси в `search_axes`);
    # в долях «положительных решений» не участвует (`feed_signals.compute_profile_pop`).
    SEARCH = "SEARCH"
    # Волна 2: отмена крестика (`reclaim`) — гасит скип пары, как UNHEART гасит сердце; без неё
    # отменённый крестик учил бы профиль с весом 1,5 (гейт data-scientist 20.10).
    UNSKIP = "UNSKIP"


class TasteSeason(enum.StrEnum):
    """Сезонный срез агрегата вкуса (feed-signals.md §3.2): сырьё умирает в 90 дней, сезонный
    вкус живёт в агрегате — «зимой любит шерсть» переживает legal-потолок сырья, потому что
    агрегат пишется срезами по сезону (сезон — от created_at строки сырья, календарь СП)."""

    WINTER = "WINTER"
    SPRING = "SPRING"
    SUMMER = "SUMMER"
    AUTUMN = "AUTUMN"

    @classmethod
    def of(cls, ts: datetime) -> TasteSeason:
        """Календарь северного полушария (гео MVP — РФ). Живёт на enum'е, потому что сезон
        считают двое: ночной пересчёт вкуса (срез строки) и лента Shop (какой срез читать).
        Разъехаться этим двоим нельзя — вкус писался бы в один сезон, а читался из другого."""
        m = ts.month
        if m in (12, 1, 2):
            return cls.WINTER
        if m in (3, 4, 5):
            return cls.SPRING
        if m in (6, 7, 8):
            return cls.SUMMER
        return cls.AUTUMN

    # SEAS (план ленты 25.09): срез вкуса привязан не только к сезону, но и к его «заходу» — зима
    # 2026 это 01.12.2026–28.02.2027. Без года прошлогодняя зимняя память затиралась первыми днями
    # новой зимы, а срез прошедшего сезона подъедался ретеншном сырья до ≈0,125 своей величины.

    @classmethod
    def year_of(cls, ts: datetime) -> int:
        """Год ЗАХОДА сезона: январь и февраль принадлежат зиме, начавшейся в прошлом декабре."""
        return ts.year - 1 if ts.month in (1, 2) else ts.year

    def start(self, year: int) -> datetime:
        """Начало захода сезона `year` (UTC, как и `of`)."""
        month = {"WINTER": 12, "SPRING": 3, "SUMMER": 6, "AUTUMN": 9}[self.value]
        return datetime(year, month, 1, tzinfo=UTC)

    def end(self, year: int) -> datetime:
        """Конец захода — начало следующего сезона."""
        nxt, nxt_year = self.following(year)
        return nxt.start(nxt_year)

    def following(self, year: int) -> tuple[TasteSeason, int]:
        order = (TasteSeason.WINTER, TasteSeason.SPRING, TasteSeason.SUMMER, TasteSeason.AUTUMN)
        i = order.index(self)
        if self is TasteSeason.AUTUMN:
            return TasteSeason.WINTER, year
        return order[i + 1], (year + 1 if self is TasteSeason.WINTER else year)

    def previous(self, year: int) -> tuple[TasteSeason, int]:
        order = (TasteSeason.WINTER, TasteSeason.SPRING, TasteSeason.SUMMER, TasteSeason.AUTUMN)
        if self is TasteSeason.WINTER:
            return TasteSeason.AUTUMN, year
        prev = order[order.index(self) - 1]
        return prev, (year - 1 if prev is TasteSeason.WINTER else year)


class TasteLane(enum.StrEnum):
    """Линия профиля вкуса (план ленты 25.09, K-LEAK/H5): выбирается ПО ВЕЩИ, а не по экрану.

    ADULT — взрослое; KIDS_SHOP — детское из магазинов (лента Kids). Линии раздельные в обе
    стороны: сердца на детском Ostin не двигают взрослую ленту мамы. `KIDS_DAROM` (детское от
    людей) снят вместе с линией Даром: m20 удалил его строки, значение осталось только в типе
    Postgres.
    """

    ADULT = "ADULT"
    KIDS_SHOP = "KIDS_SHOP"

    @classmethod
    def for_shop(cls, branch: str | None, group_key: str | None = None) -> TasteLane:
        """Товар Shop: ветка `kids` → KIDS_SHOP. Ветки нет (намерение без товара) — по группе
        категории-снимка."""
        if branch is not None:
            return cls.KIDS_SHOP if branch == "kids" else cls.ADULT
        return cls.KIDS_SHOP if group_key == "KIDS" else cls.ADULT

    @classmethod
    def for_position(cls, position: str) -> TasteLane:
        """Лента Shop читает линию своей позиции: `kids` → KIDS_SHOP, основная → ADULT."""
        return cls.KIDS_SHOP if position == "kids" else cls.ADULT


class ReferralClaimStatus(enum.StrEnum):
    """D-132: жизнь заявки, оставленной на лендинге ДО регистрации. PENDING → CONSUMED | EXPIRED
    | VOID, обратных переходов нет.

    ⚠️ EXPIRED и VOID зарезервированы, но success-path их НЕ ставит, и это не недоделка.
    Истёкшую заявку воркер ретеншна сносит ФИЗИЧЕСКИ (её единственная цель — дожить до входа
    приглашённого, дальше это хэш чужого номера без цели), а «Это не я» удаляет строку тем же
    способом — инвариант 1 спеки прямо запрещает мягкий флаг: он читается при проверке как
    фиктивная реализация права субъекта. Значения оставлены в типе, потому что схема — контракт,
    и админский путь аннулирования однажды может ими воспользоваться.
    """

    PENDING = "PENDING"
    CONSUMED = "CONSUMED"
    EXPIRED = "EXPIRED"
    VOID = "VOID"


class ReferralStatus(enum.StrEnum):
    """D-132: исход приглашения, ровно один на приглашённого. Запись создаётся СРАЗУ терминальной
    и только ПОСЛЕ того, как человек сам ответил на шторку, — промежуточных состояний нет.

    CREDITED — связь подтверждена. Награды нет: баллы сняты вместе с Даром (волна 7, 2.6).
    VOID_SELF — владелец ссылки и приглашённый один человек.
    VOID_REFERRER_GONE — пригласившая удалена или под активным баном.
    VOID_CAP_EXCEEDED — суточный лимит начислений на пригласившую (не пишется: начислений нет).
    VOID_FRAUD — админский разворот CREDITED из CRM (единственный переход после создания).

    ⚠️ VOID_DECLINED из §3 спеки НЕ пишется: инвариант 1 (§1) сильнее и требует, чтобы при отказе
    записи `Referral` не появлялось ВОВСЕ — она сохранила бы ровно ту связь, против которой
    человек и возразил. Значение оставлено в типе как часть объявленного контракта схемы.
    """

    CREDITED = "CREDITED"
    VOID_SELF = "VOID_SELF"
    VOID_DECLINED = "VOID_DECLINED"
    VOID_REFERRER_GONE = "VOID_REFERRER_GONE"
    VOID_CAP_EXCEEDED = "VOID_CAP_EXCEEDED"
    VOID_FRAUD = "VOID_FRAUD"


# ── SWAP Shop (D-0.36, docs/research/shop-transition-2026-09-18/19-feed-mapping.md §2) ────────
# Товары магазинов живут в своих таблицах `shop_*`, не в `items`: у них нет хозяйки, состояния,
# баллов и сделки. Значения enum'ов — в верхнем регистре, как у всех соседей в этом файле
# (TS-типы мобилки и админки зеркалят их руками).


class ShopNetwork(enum.StrEnum):
    """Партнёрская сеть, через которую подключён магазин (D-0.32). Адаптер сети —
    `app/shop/networks/<network>.py`; авторизация и формат фида у каждой свои."""

    ADMITAD = "ADMITAD"
    # Сеть выпилена 29.09 (Zarina на проде так и не включилась). Значение остаётся: из enum
    # Postgres его не удалить, а строка магазина от старой попытки снятия без него не загрузится.
    GDESLON = "GDESLON"


class ShopPlacement(enum.StrEnum):
    """В какую магазинную ленту идут товары магазина (D-0.19, D-0.26): MAIN — «SWAP Shop»
    (женское), KIDS — «SWAP Kids», BOTH — коннектор отдаёт обе ветки, лента выбирается по
    `attrs.branch` товара."""

    MAIN = "MAIN"
    KIDS = "KIDS"
    BOTH = "BOTH"


class ShopProductStatus(enum.StrEnum):
    """Жизненный цикл карточки товара (19-feed-mapping §5).

    ACTIVE   — в ленте: узел смаплен на наш атомик, карточка была в последнем снятии.
    UNMAPPED — узел фида без записи в словаре (`shop_category_map.status = PENDING`); в ленту не
               идёт, ждёт решения модератора в CRM. Дефолт при первом появлении — fail-closed.
    HIDDEN   — коннектор выключен через `SHOP_DISABLED_CONNECTORS` (D-0.34) или узел `IGNORED`
               (D-0.35: бельё, купальники); в сохранённых гаснет как недоступный.
    SOLD_OUT — карточки нет в фиде два снятия подряд; из ленты уходит, в сохранённых штамп
               «РАСПРОДАНО».
    """

    ACTIVE = "ACTIVE"
    UNMAPPED = "UNMAPPED"
    HIDDEN = "HIDDEN"
    SOLD_OUT = "SOLD_OUT"


class ShopCategoryMapStatus(enum.StrEnum):
    """Как узел фида получил (или не получил) наш атомик (19-feed-mapping §3).

    AUTO    — из словаря коннектора при снятии фида.
    MANUAL  — модератор выбрал атомик в CRM (`decided_by`/`decided_at`).
    IGNORED — узел не импортируем (D-0.35), решение модератора или правило коннектора.
    PENDING — в очереди CRM; товары узла стоят в `UNMAPPED`.
    """

    AUTO = "AUTO"
    MANUAL = "MANUAL"
    IGNORED = "IGNORED"
    PENDING = "PENDING"


class MoodboardStatus(enum.StrEnum):
    """D-182, анкета «Твой мудборд»: черновик или отправлена.

    Других статусов нет намеренно (владелец 10.10): только собираем и храним, полей оператора и
    статусов работы нет. Переход один, вперёд, при отправке анкеты (`submitted_at`).
    """

    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
