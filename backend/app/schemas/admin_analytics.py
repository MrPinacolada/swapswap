"""D-60: контракты раздела «Аналитика» в CRM (зеркалятся в frontend-admin/src/types.ts)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel


class DayCount(BaseModel):
    day: str  # YYYY-MM-DD, Europe/Moscow (BA-gate: карточки читает владелец в Москве)
    count: int


class SummaryOut(BaseModel):
    """Главная «Аналитики». D-183, шаг 3а: все окна «7d» — скользящие 7 московских дней (D−6…D),
    люди — только в счёте (`activity.counted_where`), источники — те же, что у «активных»."""

    tz: str  # "Europe/Moscow"
    dau_today: int
    dau_yesterday: int
    wau_7d: int
    dau_series: list[DayCount]  # 14 дней, для спарклайна
    # Shop вместе с Kids (Kids входит в Shop; отдельно на «Обзоре» не выделяем).
    shop_swipes_7d_heart: int  # Shop: сердечки (`shop_interactions`, вид shop_heart)
    shop_swipes_7d_skip: int  # Shop: пропуски (вид shop_skip)


class AcquisitionRow(BaseModel):
    """Одна UTM-связка: сколько кликов «скачать» она дала за 14 дней и сколько регистраций
    сматчилось с ней (IP-мост, окно 72ч — атрибуция примерная). source=None = без метки."""

    source: str | None
    medium: str | None
    campaign: str | None
    content: str | None
    clicks_14d: int
    users_total: int
    users_14d: int


class AcquisitionTermRow(BaseModel):
    """P2.5: одна ключевая фраза (`utm_term`, макрос `{keyword}` Директа) за 14 дней.

    Отдельный срез, а не пятое поле ключа `AcquisitionRow` (BA A1-FR-07): с фразой в ключе
    таблица «откуда пришли» распалась бы на сотни строк по одной регистрации. `clicks_14d`
    здесь ограничен тем же ретеншном кликов, что и в `AcquisitionRow` — см.
    `AudienceOut.clicks_window_days`.
    """

    term: str
    clicks_14d: int
    users_14d: int


class PlatformRow(BaseModel):
    """Разбивка юзеров по платформе последней активности. `platform=None` — честный
    бакет «неизвестно»: колонка заполняется только живыми батчами телеметрии, сразу после
    выката там ~все (owner 2026-08-27)."""

    platform: str | None
    users_total: int


class AppVersionRow(BaseModel):
    """D-161: сколько людей на какой сборке и OTA. `app_version=None` — клиент ещё не прислал
    версию (бандл до D-161 или ни одного батча). `update_id=None` при версии — встроенный бандл
    сборки, OTA поверх не применялась. Человек считается по сборке своего последнего батча.

    D-183, шаг 3а: два разных числа. `opened_7d` — «Открывали за 7 дн»: был хоть один батч
    телеметрии за 7 московских дней (`last_app_seen_on`); без него «сидят на старой сборке» не
    отличить от «перестали открывать приложение». `active_7d` — «Активных за 7 дн»: сделали хоть
    одно действие за 7 скользящих московских дней (`services/activity.py`). До 13.10 под именем
    `active_7d` отдавалось то, что теперь `opened_7d`."""

    platform: str | None
    app_version: str | None
    update_id: str | None
    update_created_at: datetime | None
    users_total: int
    opened_7d: int
    active_7d: int


class AudienceOut(BaseModel):
    """Люди и адопция гардероба/примерки. «Пользователь» здесь = человек в счёте
    (`activity.counted_where`: без учёток CRM, модераторов, номеров команды и
    демо-аккаунта ревью сторов, D-183) с живым аккаунтом (без удалённых)."""

    users_total: int
    users_new_today: int
    users_new_7d: int
    users_series: list[DayCount]  # регистрации по дням, 14 дней, MSK
    tryon_item_users: int  # людей с ≥1 примеркой вещи
    tryon_item_total: int  # всего примерок вещей (SPEND − SPEND_REVERT, кошелёк TRYON)
    tryon_look_users: int  # людей с ≥1 примеркой образа
    tryon_look_total: int  # образов с сохранённым результатом примерки
    tryon_paid_users: int  # людей, купивших хотя бы один пакет (PURCHASE)
    wardrobe_users: int  # людей с ≥1 вещью в гардеробе
    wardrobe_items_total: int
    look_users: int  # людей, собравших ≥1 образ
    looks_total: int
    acquisition: list[AcquisitionRow]  # разбивка «откуда пришли», клики + регистрации
    acquisition_terms: list[AcquisitionTermRow]  # топ-30 ключевых фраз за 14 дней (P2.5)
    # За сколько дней В ДЕЙСТВИТЕЛЬНОСТИ есть клики: `clicks_14d` считается по окну 14 дней, но
    # сами строки живут `acquisition_clicks_retention_days` (сегодня 7). Без этого числа
    # регистрации делятся на заведомо неполный знаменатель, и отчёт врёт молча. Отдельное поле,
    # а не переименование колонки: по `clicks_14d` рендерится таблица в CRM.
    clicks_window_days: int
    users_unattributed: int
    platform_breakdown: list[PlatformRow]  # регистраций без опознанного источника
    version_breakdown: list[AppVersionRow]


class TimeseriesRow(BaseModel):
    day: str  # YYYY-MM-DD (MSK)
    event_type: str  # уже lower()-нормализован
    count: int


class FunnelStage(BaseModel):
    key: str
    label: str
    count: int


class FunnelsOut(BaseModel):
    days: int
    # P3.5: «вход в приложение» по клиентским событиям pre-auth-канала — app_open → экран
    # номера → экран кода, всё по уникальным запускам (session_id = sha256(launch_id)).
    app_entry: list[FunnelStage]
    # Текст, который обязан ехать вместе с числами: `app_entry` и sms_* ниже — два ряда рядом,
    # а не одна воронка (склеить их в когорту нечем, серверные события launch_id не несут).
    app_entry_note: str
    # Агрегатные числа (НЕ per-record: sms — pre-auth без коррелятора).
    sms_sent: int
    sms_verified: int
    # Мудборд v4, шаг 8: вход по шагам (серверное `onboarding_step`, по людям) и мостик замысла к
    # вещам (`mood_bridge`, по вещам замысла): нашлась из сохранённого, по вкусу или не нашлась.
    entry_v4: list[FunnelStage] = []
    bridge: list[FunnelStage] = []


class EventRow(BaseModel):
    """Строка сырого потока для CRM. D-183: `actor_id`, `episode_id` и `client_at` сюда НЕ
    входят и входить не должны — путь человека видит только супер-админ отдельной ручкой с
    причиной и аудитом (волна 3); замок — `tests/test_analytics_v2.py`."""

    id: int
    created_at: datetime
    event_type: str
    session_id: str | None
    props: dict[str, Any] | None


class BotFunnelWindow(BaseModel):
    """Одно окно воронки нуджей: попытки → почему не дошло → доставлено."""

    days: int | None  # None = за всё время
    attempts_total: int
    by_outcome: list[FunnelStage]
    delivered_total: int  # = бакет sent, вынесен как headline


class LoginCodesWindow(BaseModel):
    """Доставка кодов входа через бота (D-73) — ДРУГАЯ воронка, не смешивается с платёжной."""

    days: int | None
    stages: list[FunnelStage]  # issued → opened → delivered
    attrition: list[FunnelStage]


class TelegramConnectedOut(BaseModel):
    """Зеркало admin_user_service.TelegramStats — сколько людей достижимы ботом."""

    users_total: int
    active: int
    blocked: int
    disabled: int


class BotFunnelOut(BaseModel):
    tz: str
    window_7d: BotFunnelWindow
    window_14d: BotFunnelWindow
    window_all: BotFunnelWindow
    login_codes_7d: LoginCodesWindow
    login_codes_14d: LoginCodesWindow
    connected: TelegramConnectedOut


class PaidPeople(BaseModel):
    """Воронка людей кошелька за всё время, одна платформа (`all` — сумма)."""

    platform: str  # all | android | ios | unknown (по users.last_platform)
    granted_free: int  # получили бесплатное
    used_free: int  # потратили хотя бы одну бесплатную
    exhausted_free: int  # израсходовали всё бесплатное = упёрлись в оплату
    on_zero_now: int  # сейчас на нуле (упёрлись и не докупили)
    bought: int  # купили хоть раз
    exhausted_and_bought: int  # упёрлись и купили
    repeat_buyers: int  # купили 2+ раза


class PaidWindow(BaseModel):
    """События кошелька за окно. Счётчики анонимного потока — не люди (D-60)."""

    days: int | None  # None = всё время
    started: int
    succeeded: int
    failed: int
    spends: int  # списания по журналу (у образа — только платные)
    spenders: int
    no_credits_api: int  # сервер ответил «примерок нет» (402)
    paywall_shown_android: int  # client:paywall shown, Android — экран «закончились»
    paywall_with_cassa: int  # из показов — с пакетами на экране (касса включена)
    zero_screen_ios: int  # client:paywall shown, iOS — экран без кассы
    pack_selected: int
    paywall_closed: int  # закрыли кассу, не оплатив
    pay_taps_app: int  # «Оплатить» по каналам (серверное tryon_purchase_initiated)
    pay_taps_landing: int
    pay_taps_bot: int
    payments_created: int
    payments_succeeded: int
    payments_canceled: int
    revenue_rub: int  # за вычетом возвратов
    payers: int
    avg_check_rub: int | None


class PaidPack(BaseModel):
    product_key: str
    credits: int
    price_rub: int
    pay_taps: int  # за всё время
    paid: int
    revenue_rub: int


class PaidWallet(BaseModel):
    key: str  # tryon | look
    title: str
    free_rule: str  # сколько даётся бесплатно — текущие настройки
    people: list[PaidPeople]
    median_days_to_first_purchase: float | None
    windows: list[PaidWindow]  # 7, 30, всё
    packs: list[PaidPack]


class PaidAnalyticsOut(BaseModel):
    """Раздел «Платные функции» (owner 2026-09-26)."""

    tz: str
    note: str  # почему люди и события не делятся друг на друга
    wallets: list[PaidWallet]
    # Нуджи бота «купи ещё» — только iOS (на Android вместо них касса в приложении).
    bot_nudges: list[BotFunnelWindow]  # 7, 30, всё


class PaybackPack(BaseModel):
    key: str
    credits: int
    price_rub: int


class PaybackFactsOut(BaseModel):
    """Вкладка «Окупаемость» (owner 2026-10-02): ФАКТ за 30 дней, от которого калькулятор
    отталкивается. Сам сценарий считается в CRM — допущения (доля покупающих, комиссия магазина)
    вводит владелец, сервер их не знает и не хранит.

    Люди, их платежи, примерки, образы и вещи — только люди в счёте (`activity.counted_where`,
    D-183): без учёток CRM, модераторов, номеров команды и демо-аккаунта. Окна «за
    `days`» по людям — `days` московских дней, включая сегодня."""

    days: int
    #: Открывали приложение за `days` московских дней, включая сегодня, — то же окно, что у
    #: `active_users` (`users.last_app_seen_on`, D-161). Это НЕ «активные»
    #: (D-183: активный сделал действие, см. `active_users`): человек мог открыть и закрыть.
    #: Имя историческое и остаётся ради калькулятора CRM (`AnalyticsPaybackPage.vue` подписывает
    #: его «открывали приложение»); то же число под честным именем — `app_openers`.
    mau: int
    app_openers: int
    #: Активные за `days` скользящих московских дней — сделали хоть одно действие
    #: (`services/activity.py`, одно определение с главной CRM и `liveness_dump.py`).
    active_users: int
    new_users: int
    #: Уходы в магазин (`shop_out_clicks`): все клики и сколько разных сессий кликали.
    shop_out_clicks: int
    shop_click_sessions: int
    #: Медиана цены живых товаров — стартовое значение «среднего чека» в магазине.
    shop_price_median_rub: int | None
    #: Оплаты по линиям: примерки (`tryon_*`) и образы (`look_*`) — разные пакеты и кошельки.
    tryon_payers: int
    tryon_payments_rub: int
    look_payers: int
    look_payments_rub: int
    #: Факт переменных затрат за окно: коды входа новых, примерки, образы.
    tryons: int
    #: Отрисованные образы и вызовы fashn на них (шаг на вещь). Время отрисовки у образа не
    #: хранится — окно по `looks.updated_at`, это приближение.
    looks_rendered: int
    look_fashn_calls: int
    variable_spend_rub: float
    infra_monthly_rub: float
    ads_spend_rub: int
    fashn_call_rub: float
    sms_rub: float
    tryon_packs: list[PaybackPack]
    look_packs: list[PaybackPack]


class DailyLookItemRow(BaseModel):
    """Вещь в образе — вместе с баллом, который она имела В МОМЕНТ ПОКАЗА.

    `score` приходит из снимка `looks.shown_as`, а не считается заново: у вещи могли переопределить
    утепление или атомарную категорию, и свежий пересчёт описывал бы решение, которого подбор не
    принимал. `None` — образ показан до появления снимка либо показан без погоды.
    """

    wardrobe_item_id: int
    slot: str
    title: str | None
    group_key: str | None
    category_key: str | None
    warmth: str | None
    source_type: str
    photo_url: str | None
    score: float | None


class DailyLookRow(BaseModel):
    """Один образ дня для разбора в CRM.

    Ключевое: `caption` и `off_weather_line` — это то, что человек ПРОЧИТАЛ под кадром, снятое в
    момент показа. Они не пересчитываются на текущую погоду, иначе владелец, открывший CRM через
    неделю, разбирал бы не ту выдачу, которую видел человек (owner 2026-09-04).
    """

    id: int
    daily_on: str
    created_at: datetime
    user_id: int
    user_name: str | None
    city: str | None
    frame_url: str | None
    #: Кадр есть, но не отдан: он нарисован на СВОЁМ фото человека, а такой результат по
    #: согласию «доступен только самому пользователю». CRM говорит об этом словами, а не пустотой.
    frame_hidden: bool
    #: `None` — снимка нет: образ либо показан до миграции, либо ни разу не открыт, либо открыт
    #: без погоды. Это честное «не знаем», подставлять сегодняшний пересчёт нельзя.
    shown_at: datetime | None
    caption: str | None
    off_weather_line: str | None
    badge_tone: str | None
    temp_c: float | None
    feels_like_c: float | None
    condition: str | None
    t_ref: float | None
    off_weather: bool
    hidden_at: datetime | None
    saved: bool
    tryon_failed_slot: str | None
    items: list[DailyLookItemRow]


class MoneyRatesOut(BaseModel):
    """Ставки, из которых собраны все суммы. Отдаются наружу целиком и печатаются на странице:
    цифра о деньгах без происхождения — это не отчёт, а слух."""

    usd_rub: float
    usd_rub_source: str  # override | market | cache | stale | fallback
    usd_rub_at: str | None
    usd_rub_markup_pct: float
    sms_rub: float
    fashn_call_rub: float
    #: Пэкшот — кредитов по режиму (fast 1 · balanced 2 · quality 3); CRM печатает его в строке
    #: ставок, а до 25.10 поля в ответе не было вовсе.
    packshot_credits: int
    packshot_rub: float
    infra_monthly_rub: float


class MoneyUserRow(BaseModel):
    user_id: int
    name: str | None
    city: str | None
    created_at: datetime
    deleted: bool
    sms_count: int
    tryons: int
    look_calls: int
    packshots: int
    mandatory_rub: float
    fashn_rub: float
    total_rub: float
    revenue_rub: float
    net_rub: float


class MoneyFeatureRow(BaseModel):
    """Прайс-лист НАШИХ расходов на одну фичу: разовая цена, бесплатная квота, потолок ущерба."""

    key: str
    title: str
    what: str
    unit_rub: float
    free: str
    cap: str
    ceiling_rub: float
    ceiling_kind: str  # lifetime | day
    paid_by_user: bool
    note: str


class MoneyOut(BaseModel):
    rates: MoneyRatesOut
    users_total: int
    page: int
    limit: int
    spend_total_rub: float
    mandatory_total_rub: float
    fashn_total_rub: float
    revenue_total_rub: float
    net_total_rub: float
    #: Сколько аккаунтов убрал фильтр по номерам (наши собственные).
    excluded_by_phone: int
    features: list[MoneyFeatureRow]
    max_per_user_lifetime_rub: float
    max_per_user_daily_rub: float
    infra_monthly_rub: float
    #: Постоянные расходы в месяц ÷ `active_users_30d`.
    infra_per_active_user_rub: float
    #: D-183, шаг 3а: активные за 30 скользящих московских дней по общему правилу
    #: (`services/activity.py`: действия в Shop, гардеробе и примерке; без автоподбора
    #: образов дня; без учёток CRM, модераторов, команды и демо-аккаунта). До 13.10 тут
    #: был свой счёт (без Shop, с образами дня, 30×24 часа, с командой) — число скачком изменилось.
    active_users_30d: int
    avg_per_user_rub: float
    median_per_user_rub: float
    rows: list[MoneyUserRow]


# ── SPEC-0-1, 1.2 и 1.3: возврат по действию и платящие по источнику ────────────────────────


class ShareOut(BaseModel):
    """Доля с «k из n» и 95 % интервалом Уилсона. `small` — срез мал, долю не читать."""

    k: int
    n: int
    low: float
    high: float
    small: bool


class RetentionRowOut(BaseModel):
    #: Понедельник недели регистрации (Москва).
    cohort: date
    #: `all` | `source` | `platform`.
    segment: str
    value: str
    n: int
    #: `None` — когорта ещё не созрела до этого дня.
    d1: ShareOut | None
    d7: ShareOut | None
    window: ShareOut | None
    #: Из вернувшихся в окне 6–8: в день возврата открывала пуш.
    window_push: ShareOut | None
    #: Срез по источнику или платформе меньше 5 человек: доли скрыты.
    hidden: bool = False


class RetentionOut(BaseModel):
    tz: str
    note: str
    rows: list[RetentionRowOut]


class PayerRowOut(BaseModel):
    source: str
    campaign: str
    trigger: str
    payers: int
    payments: int
    revenue_rub: int


class PayerSourceOut(BaseModel):
    source: str
    share: ShareOut
    revenue_rub: int


class PayersOut(BaseModel):
    tz: str
    days: int
    rows: list[PayerRowOut]
    sources: list[PayerSourceOut]


# ── SPEC-2, шаг 10 (E6): страница эксперимента ───────────────────────────────────────────────


class ExperimentRowOut(BaseModel):
    """Семь чисел когорты. `None` у доли — не созрело (или нет тех, из кого считать)."""

    cohort: date
    segment: str
    value: str
    n: int
    first_value: ShareOut | None
    activated: ShareOut | None
    d1: ShareOut | None
    d7: ShareOut | None
    window: ShareOut | None
    window_push: ShareOut | None
    habit: ShareOut | None
    limit_back: ShareOut | None
    limit_paid: ShareOut | None
    paid_14: ShareOut | None
    paid_30: ShareOut | None
    spend_free_rub: float | None
    spend_paid_rub: float | None
    revenue_rub: float | None
    free_n: int
    paid_n: int
    hidden: bool = False


class ExperimentLimitOut(BaseModel):
    part: str
    hit: int
    back: ShareOut | None
    paid: ShareOut | None
    shown: int
    wait: int
    open_now: int
    close: int


class ExperimentStopDayOut(BaseModel):
    day: date
    credits: int
    rub: float
    actives: int
    per_active: float


class ExperimentOut(BaseModel):
    tz: str
    note: str
    usd_rub: float
    actor_bound: bool
    stop_rub: float
    rows: list[ExperimentRowOut]
    limits: list[ExperimentLimitOut]
    stop_days: list[ExperimentStopDayOut]
