"""User — identified by phone (SMS-verified). Balance is NOT a column; it is the
running sum of PointsTransaction (invariant #1)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    SmallInteger,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin

# D-139 (draft): строка `users` под именную учётку оператора CRM (см. `models/admin_account.py`).
# Тот же приём, что у посевных (`seed:{slug}` в `seed_service.SEED_PHONE_PREFIX`): телефон в этом
# формате не проходит `normalize_phone` (буквы вырезаются, двоеточие тоже) — `/auth/*` для такой
# строки структурно недостижим, а unique по `users.phone` даёт уникальность логина бесплатно.
# Логин из одних цифр запрещён отдельно (R-16): `admin:7999…` после вырезания букв превращался бы
# в правдоподобный номер.
ADMIN_PHONE_PREFIX = "admin:"


def admin_phone(login: str) -> str:
    return f"{ADMIN_PHONE_PREFIX}{login}"


def is_admin_phone(phone: str) -> bool:
    return phone.startswith(ADMIN_PHONE_PREFIX)


class User(Base, IdCreatedMixin):
    __tablename__ = "users"
    __table_args__ = (
        # D-86: посевной аккаунт не может быть модератором. Инвариант на уровне БД, а не в
        # сервисе: посевному выдаётся токен доступа из CRM, и если он окажется модератором,
        # этот токен откроет весь /admin/* — то есть один недосмотр в галочке превращается в
        # полную выдачу админских прав. Такое стерегут ограничением, а не дисциплиной.
        CheckConstraint("NOT (is_seed AND is_moderator)", name="ck_users_seed_not_moderator"),
        # D-139 (draft), R-22: админ-строка без роли модератора не должна появиться «из миграции
        # данных» или ручной правки — иначе её логин и пароль ведут в пустоту, а журнал
        # приписывает действия несуществующему оператору.
        CheckConstraint(
            "phone NOT LIKE 'admin:%' OR is_moderator", name="ck_users_admin_phone_is_moderator"
        ),
        # Волна 0 SWAP 2.0: индекс живёт в базе с давней миграции, а модель о нём не знала —
        # `alembic check` показывал дрейф. Описан здесь, в базе ничего не меняется.
        Index("ix_users_seed", "id", postgresql_where=text("is_seed")),
        # SWAP 2.0 (m6): диапазоны мерок и даты; в миграции — NOT VALID + VALIDATE.
        CheckConstraint(
            "birth_day IS NULL OR birth_day BETWEEN 1 AND 31", name="ck_users_birth_day"
        ),
        CheckConstraint(
            "birth_month IS NULL OR birth_month BETWEEN 1 AND 12", name="ck_users_birth_month"
        ),
        CheckConstraint(
            "birth_year IS NULL OR birth_year BETWEEN 1900 AND 2020", name="ck_users_birth_year"
        ),
        CheckConstraint(
            "height_cm IS NULL OR height_cm BETWEEN 120 AND 220", name="ck_users_height_cm"
        ),
    )

    # 80 chars to hold the pseudonymized form `pseudo:{hmac_sha256_hex}` after deletion (D-32).
    phone: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(120))
    # Pre-computed падежи of the FIRST name (pytrovich, D-48): {dative, genitive, instrumental},
    # for warm grammatical copy («Написать Ане», «у Лены»). NULL when absent or not confidently
    # declinable (ambiguous/foreign → nominative fallback). Derived PD → cleared on deletion.
    name_cases: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    # B-04: free-text «о себе», public to deal participants. Capped 120 (UX + 152-ФЗ minimization,
    # ст.5 ч.1 п.5); column headroom 160. Cleared immediately on account deletion (legal req).
    bio: Mapped[str | None] = mapped_column(String(160))
    # Reliability shown to a giver at the accept-gate (D-13). MVP composition:
    #   rating = clamp(base_ratio − rating_penalty, 1.0, 5.0)
    # base_ratio = completed/denominator×5 (denominator = deals reaching AGREED), floor 4.0
    # for <3 such deals. rating_penalty is the running sum of D-22 discrete penalties
    # (fraud −1.0, cancel −0.1/−0.05) so a recompute on completion never erases a penalty.
    rating: Mapped[float] = mapped_column(Float, default=5.0, server_default="5.0", nullable=False)
    rating_penalty: Mapped[float] = mapped_column(
        Float, default=0.0, server_default="0.0", nullable=False
    )
    # Temp-ban from request/accept after a confirmed-fraud dispute (D-22). NULL = not banned.
    banned_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Moderator flag for /admin/* (D-24). Set out-of-band (seed/CLI); never self-served.
    is_moderator: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # D-86: посевной («сервисный») аккаунт — от его имени владелец публикует вещи, собранные на
    # услуге выездного расхламления. Заводится ТОЛЬКО из CRM, входа по SMS у него нет: телефон
    # хранится в формате `seed:{slug}`, который не проходит `normalize_phone` (все буквы
    # вырезаются, остаток не матчит E.164) — то есть /auth/* для него структурно недостижим.
    #
    # Почему не «просто фейковый номер»: e164-похожий плейсхолдер однажды достанется реальному
    # абоненту, он войдёт по SMS и получит чужой аккаунт с живыми сделками (находка BA-гейта).
    #
    # ⚠️ Флаг ВИДЕН пользователю: приложение рисует по нему пометку «сервисный профиль».
    # Скрытая подмена личности завёрнута legal-гейтом (ст. 152.1 ГК за чужие лица на аватарах +
    # impersonation в правилах App Store) и PM-гейтом (одна вскрывшаяся подмена на альфе в
    # полсотни человек стоит доверия ко всему продукту).
    is_seed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Пауза посевного аккаунта: новые токены не выдаются и публиковать нельзя, но уже ACTIVE-вещи и
    # живые сделки донашиваются штатно. Именно поэтому это НЕ `deleted_at`: удаление форсит
    # открытые вещи в REJECTED и оборвало бы договорённости с реальными людьми.
    seed_disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # §3.3: модель, на которой рендерятся карточки образа дня. S3-ключ — и для своего фото, и
    # для готовой фигуры: они лежат в одном хранилище, поэтому путь до картинки один.
    #
    # Отдельного флага «своё или готовая» НЕТ намеренно: он полностью выводится из ключа
    # (`model_presets.is_preset_key` — готовые лежат под `models/`), а два источника одной истины
    # однажды разъезжаются. От этого же ответа зависят и режим рендера (дешёвый против дорогого),
    # и способ передачи провайдеру (ссылка против байтов) — тем более нельзя держать его копией.
    #
    # ⚠️ Своё фото в полный рост — ПД другого класса, чем аватар: по нему человек узнаваем целиком.
    # Лежит в РФ-хранилище рядом с остальными фото; отдельная цель в согласии — за владельцем.
    tryon_model_key: Mapped[str | None] = mapped_column(String(500))
    city: Mapped[str | None] = mapped_column(String(80))
    district: Mapped[str | None] = mapped_column(String(120))
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    # 152-ФЗ consent denormalized snapshot (D-28); the authoritative per-purpose audit trail
    # is the append-only user_consents table. consent_given_at/version = latest captured.
    consent_given_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_version: Mapped[str | None] = mapped_column(String(20))
    # Trans-border (ст.12) consent gates item upload (photos → Gemini, D-29). Fast gate;
    # the full record lives in user_consents. Default False = upload blocked until granted.
    trans_border_consent: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Geo (ст.9) consent gates writing precise GPS (lat/lon) to the profile (B-08). Manual
    # district (D-17 geo-denied fallback) is allowed without it — it's the alternative to GPS.
    geo_consent: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Try-on (Цель 5, B-13/D-37): a SEPARATE trans-border purpose — the body photo is sensitive
    # PD, distinct from item-photo moderation (Цель 4 = trans_border_consent). Captured point-of-use
    # (POST /users/me/tryon-consent on the first «Примерить»); gates POST /tryon. Default False.
    tryon_consent: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Волна 5 (m16, `21-wave5-spec.md` 2.5): её фото с лицом → Higgsfield Inc. (США) для коллажа
    # мудборда. Отдельная цель: получатель обучается на входах, трансграничное согласие её не
    # покрывает (гейт legal 22.10). Быстрый гейт; журнал — `user_consents.mood_face`. NULL — она
    # ещё не решала (экран M10⁰ показывается), False — «нарисовать без моего фото».
    mood_face_consent: Mapped[bool | None] = mapped_column(Boolean)
    # D-65 FR-6 / D-55 PR-B2: согласие на Telegram-канал (трансграничная передача chat_id +
    # фактов событий в Telegram FZ-LLC, ОАЭ). Fast-gate выдачи link-токена; аудит — в
    # user_consents.telegram. Default False = линковка бота закрыта до согласия.
    telegram_consent: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # МЁРТВОЕ ПОЛЕ (D-129, owner 2026-08-31). Заводилось как ОТДЕЛЬНОЕ согласие на доставку
    # пушей через зарубежные службы (FCM — Google LLC, США; APNs — Apple Inc., США), потому что
    # предмет фото-галки зафиксирован дословно как *фотографии*. Владелец свёл все трансграничные
    # цели в одну галку («мне не нравится куча галок… на мой страх и риск»), юридический риск
    # принят им явно и задокументирован в D-129.
    #
    # С этого момента доставку гейтит `trans_border_consent` — то же поле, что модерацию фото и
    # примерку. Читать это поле НЕЛЬЗЯ НИОТКУДА: две колонки об одном факте однажды разъезжаются
    # (тот же довод, что у `tryon_model_key` выше), и разъехавшись, дают самый дорогой из
    # возможных исходов — пуши идут тому, кто трансграничную передачу не разрешал.
    #
    # Почему колонку не дропнули сразу — прецедент D-127: миграция `a7d3c9f2b418` уже на проде, и
    # откат образа на предыдущий (Coolify, одна кнопка) наткнулся бы на отсутствующую колонку в
    # `SELECT` фанаута. Миграция `b8e4f1a37c29` вместо этого выравнивает её по
    # `trans_border_consent`, чтобы мёртвое поле не ВРАЛО, пока живёт. Снести отдельной уборочной.
    push_transborder_consent: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # МЁРТВОЕ ПОЛЕ (D-127, owner 2026-08-28). Задумывалось как opt-in Цели 11 на профиль вкуса;
    # владелец сменил основание на договорное (персонализация — функция сервиса в обязательной
    # политике), профиль строится всем, поле никем не читается. Колонку не дропаем сейчас:
    # миграция петли a3c9e5f17b42 могла уже уехать на прод — снести отдельной уборочной.
    taste_profile_opt_in: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # D-57 → D-55: счётчик бесплатных примерок tryon_used ПОГЛОЩЁН ledger'ом TryonCredit
    # (welcome-грант + агрегатный SPEND зачислены бэкфилл-миграцией; баланс = Σ журнала).
    # §4.1 (D-66): потрачено примерок ОБРАЗА (единица списания — ЛУК, отдельная квота от D-57;
    # лимит — env WARDROBE_TRYON_FREE_LOOKS). Промо-примерки счётчик НЕ трогают (бесплатны).
    wardrobe_tryon_used: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # D-136: сколько кодов входа мы за человека оплатили. Единственная трата, которая случается у
    # КАЖДОГО, и до этого счётчика её нельзя было назвать: отправки жили только в rate-limit'е
    # Valkey и в анонимном потоке аналитики, где user_id нет by design. Счётчик, а не таблица —
    # отчёту нужна сумма, а не история; номер и код тут не появляются.
    # Заведён 2026-09-07: у всех, кто зарегистрировался раньше, тут 0, и отчёт берёт минимум 1
    # (аккаунт существует — значит код хотя бы один был отправлен и введён).
    sms_sent: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Атрибуция регистрации (owner 2026-08-12): UTM последнего клика «скачать» с того же IP
    # на лендинге в окне 72ч (см. AcquisitionClick). Штампуется ОДИН раз при создании юзера;
    # NULL = источник не опознан (органика/оффлайн без QR/не сматчилось). Атрибуция примерная
    # (IP-матчинг), для решений «какая реклама приводит людей», не для биллинга.
    acq_source: Mapped[str | None] = mapped_column(String(64))
    acq_medium: Mapped[str | None] = mapped_column(String(64))
    acq_campaign: Mapped[str | None] = mapped_column(String(64))
    acq_content: Mapped[str | None] = mapped_column(String(64))
    # P2.1: ключевая фраза кампании (`{keyword}` Директа), 128 знаков - фразы длиннее меток.
    # `acq_click_id` рядом СОЗНАТЕЛЬНО нет: в `users` он жил бы бессрочно, в отличие от
    # `acquisition_clicks`, и связал бы рекламный идентификатор площадки с аккаунтом навсегда.
    # Заморожено до ответа владельца по сроку хранения (BA A1-FR-05, вопрос В-4).
    acq_term: Mapped[str | None] = mapped_column(String(128))
    # Платформа ПОСЛЕДНЕЙ активности ('android'|'ios'), пишет /analytics/batch при смене
    # значения (owner 2026-08-27: «кто на ios кто на android»). NULL = клиент ещё не прислал
    # ни одного батча после выката колонки — в отчётах это честный бакет «неизвестно», не
    # дефолт на одну из платформ. Атрибуция установки (acq_*) — про ДРУГОЕ («какая кнопка
    # привела»), не смешивать.
    last_platform: Mapped[str | None] = mapped_column(String(10))
    # D-161 (owner 2026-09-26: «кто на какой версии апки сидит»). Пишет тот же /analytics/batch:
    # `last_app_version` = runtimeVersion нативной сборки ('0.1.3'), `last_update_id` = UUID
    # OTA-бандла поверх неё, NULL при версии = встроенный бандл сборки (OTA не применялась),
    # `last_update_created_at` = когда этот OTA опубликован (свойство бандла, не человека).
    # Все NULL = клиент без этой правки (бандл до D-161 или дев-клиент).
    last_app_version: Mapped[str | None] = mapped_column(String(20))
    last_update_id: Mapped[str | None] = mapped_column(String(36))
    last_update_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # День (МСК) последнего батча — чтобы отличать тех, кто на старой сборке СИДИТ, от тех, кто
    # на ней просто перестал открывать приложение. Именно дата, а не время: точное время батча
    # рядом с user.id сджойнилось бы с `analytics_events.created_at` и раскрыло бы `session_id`
    # анонимного потока (D-60). Пишется не чаще раза в сутки.
    last_app_seen_on: Mapped[date | None] = mapped_column(Date)

    # Баннер «сердечко ≠ заявка» (gates 2026-08-12): показан ли обучающий баннер после первого
    # успешного свайпа вправо. Server-side, а не AsyncStorage — «once ever» должен пережить
    # переустановку/второе устройство и не сгорать на общем девайсе (прецедент бага в
    # mobile store/onboarding.ts). NULL = ещё не видел → мобилка покажет на ближайшем свайпе
    # вправо (в т.ч. старым юзерам). Backfill миграции: у кого уже была заявка получателем
    # (deals.receiver_id) — считаем «видел», флоу они очевидно поняли.
    favorite_hint_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # «Корешок» (2026-09-03): подавал ли человек хоть одну заявку «Хочу забрать». Зеркало
    # `favorite_hint_seen_at` — тот же довод про переустановку и второй телефон, — но ставится
    # НЕ клиентом по факту показа, а СЕРВЕРОМ в `deal_service.request()` на первой успешной
    # заявке: клиент по нему решает, показывать ли развёрнутую подсказку на корешке (первый
    # раз) или короткую (дальше). Отдельного эндпоинта нет — источник события и так на сервере.
    # NULL = заявок ещё не было. Backfill миграции: у кого есть сделка получателем (любого
    # статуса) — «видел».
    request_hint_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # D-125: показывали ли ОДИН РАЗ ЗА ЖИЗНЬ полноэкранный анонс «в гардеробе собирается образ
    # дня». Не путать с `daily_look_revealed_on` ниже: там показ САМОГО образа, раз в сутки, у
    # человека с полным шкафом; здесь — рассказ о фиче тому, у кого шкаф пустой и образа нет и
    # быть не может. Отметка серверная, потому что «один раз за жизнь» обязано пережить
    # переустановку и второй телефон (тот же довод, что у `favorite_hint_seen_at`).
    daily_look_promo_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # ── Онбординг v2 и Shop (08-ui-final §1.6, D-0.29 / D-0.30) ────────────────────────────
    # Какую версию онбординга человек ПРОШЁЛ: 0 = старый (или никакой), 2 = единый обязательный
    # проход с магазинами. `GET /users/me` считает `onboarding_required = version < 2 AND
    # shop_feed_enabled`; `POST /users/me/onboarding/complete` пишет 2 идемпотентно. Серверная
    # колонка, а не AsyncStorage — обязательный проход обязан пережить переустановку и второй
    # телефон (тот же довод, что у `favorite_hint_seen_at`).
    onboarding_version: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # Разовые подсказки (08-ui-final §2.1): тултип на переключатель лент при первом открытии
    # Shop и тултип диска «Отдать» при первом входе в Даром. NULL = ещё не показывали.
    shop_switcher_hint_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    free_disc_tip_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Серверная позиция ленты `main | kids | free` (D-0.3 / D-0.26): дефолт `free` у всех
    # существующих строк — до переворота единственная лента и была Даром; после включения v2
    # клиент сам ставит `main` (`PUT /users/me/feed-position`). Пока Shop выключен, сервер
    # не даёт записать ничего, кроме `free`.
    feed_position: Mapped[str] = mapped_column(
        String(8), default="free", server_default="free", nullable=False
    )

    # #41 opt-out: hide this user's public profile (GET /users/{id}/public → 404, anti-enum) — the
    # PM-approved privacy safeguard for the wider-than-D-40 disclosure surface. Default visible.
    public_hidden: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Account deletion (ст.21, D-33): soft-delete marker. Set by DELETE /users/me; the
    # phone-pseudonymization worker anchors its 30d clock here. Auth is blocked while set.
    # D-120: когда полноэкранный показ образа дня был в последний раз. Дата, а не флаг: экран
    # показывается не чаще раза в сутки, и «сегодня уже видел» — это сравнение с датой. На сервере,
    # чтобы переустановка и второй телефон не давали второй показ того же дня.
    daily_look_revealed_on: Mapped[date | None] = mapped_column(Date)
    # B-81: день, на который подбор УЖЕ ответил «свежих составов нет» (`rotation_exhausted`).
    # Дата, а не флаг: решение действует ровно до конца суток и отпускает само, без воркера и без
    # чистки — завтра `on_date` просто перестанет совпадать.
    #
    # Зачем вообще хранить отказ. Образ дня персистится строкой в `looks`, и «слейт на сегодня уже
    # есть» читается по ней. А вот ОТКАЗ строки не оставлял, поэтому решение дня существовало ровно
    # до конца запроса: человек видел «все сочетания уже показывали», добавлял вещь в шкаф — и
    # следующее же открытие гардероба находило свежий состав, собирало образ и ПЛАТИЛО за его
    # отрисовку. То есть добавление вещи задним числом отменяло сегодняшнее решение и покупало
    # рендер (owner 2026-08-29).
    #
    # ⚠️ Только исчерпание ротации. `variety_short` (шкаф беден) сюда НЕ пишется и писаться не
    # должен: там пустой экран прямо зовёт «добавь ещё пару вещей», и заморозка превратила бы этот
    # призыв в ложь.
    daily_look_exhausted_on: Mapped[date | None] = mapped_column(Date)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # Refresh-token family version (B-07). Bumped on detected refresh-token reuse (theft) → every
    # outstanding refresh for this user fails its `tv` check → forced re-login. Stateless revoke.
    token_version: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )

    # ── SWAP 2.0, волна 0 (m6; §3.6): мерки, дата рождения, знаки ─────────────────────────────
    # ПД: в аналитику не уходят (`analytics._FORBIDDEN_PROP_KEYS`), обнуляются при удалении
    # аккаунта. Размеры: `unknown` = «не знаю», NULL = не заполнено. В зарубежную модель уходят
    # только мерки категориями и только в контекст Нити (волна 4, решение владельца 21.10, по
    # согласию на сервисы за рубежом): рост интервалом в 5 см, размеры числом шкалы, фигура словом
    # (`stylist.prompt.measures_line`). Дата рождения и знаки — никогда, ни в каком виде.
    figure: Mapped[str | None] = mapped_column(String(16))
    height_cm: Mapped[int | None] = mapped_column(SmallInteger)
    # Коды шкалы D-52 (`APPAREL_44`, `SHOES_38`), как у `items.size` и SKU магазина.
    size_top: Mapped[str | None] = mapped_column(String(16))
    size_bottom: Mapped[str | None] = mapped_column(String(16))
    size_shoe: Mapped[str | None] = mapped_column(String(16))
    # День и месяц — для знака Солнца, год — для Венеры; младше 18 не сохраняем вовсе.
    birth_day: Mapped[int | None] = mapped_column(SmallInteger)
    birth_month: Mapped[int | None] = mapped_column(SmallInteger)
    birth_year: Mapped[int | None] = mapped_column(SmallInteger)
    sun_sign: Mapped[str | None] = mapped_column(String(12))
    venus_sign: Mapped[str | None] = mapped_column(String(12))
    # Выключатель «образ на мне по утрам» (профиль 2.0).
    daily_on_me_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    # Сколько своих вещей человек добавил за всё время. Монотонный: +1 в транзакции создания
    # `WardrobeItem OWN`, удаление не уменьшает — от него растут бесплатные допуски (§2.2).
    own_items_added: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # ── SWAP 2.0, волна 1 (w1-m1) ──
    # Серверный шаг онбординга 2.0: `{step, deck_done, photo_skipped, photo_rejects, look_id,
    # started_at}` (`services/onboarding2_service.py`). Пишет только API, условным UPDATE.
    onboarding_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Строка П4 «Утренний образ пушем?» и флаг утренних пушей: `{shown, last, never, morning}`.
    push_ask_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
