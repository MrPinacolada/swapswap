// Mirrors the backend Pydantic schemas (backend is the source of truth). Keep in sync in-PR.

export type EventStatus = 'DRAFT' | 'PUBLISHED' | 'ENDED' | 'CANCELLED'

export interface EventAdminRead {
  id: number
  title: string
  description: string | null
  city: string
  address: string
  lat: number
  lon: number
  starts_at: string
  ends_at: string
  cover_image_url: string | null
  status: EventStatus
  published_at: string | null
  cancelled_at: string | null
  created_by: number | null
  created_at: string
  updated_at: string
}

// D-44 category catalog (subset the CRM needs — the approve-time category corrector, QS-L22).
export interface CategoryGroup {
  key: string
  name: string
}

// ── D-72: обратная связь «Написать нам» (зеркало backend/app/schemas/feedback.py) ───────────

// AI_IMAGE — жалоба на картинку примерки из приложения 2.0 (номер образа в тексте обращения).
export type FeedbackKind = 'BUG' | 'WISH' | 'OTHER' | 'AI_IMAGE'
export type FeedbackPlatform = 'IOS' | 'ANDROID'
export type FeedbackStatus = 'NEW' | 'SEEN' | 'DONE'

/** Ответ модератора на обращение. Автор виден только внутри CRM — это аудит общего входа
 *  (D-50), наружу человек получает ответ без имени. `author_name` = null → показываем «—». */
export interface AdminFeedbackReply {
  id: number
  author_id: number | null
  author_name: string | null
  text: string
  created_at: string
}

export interface AdminFeedbackItem {
  id: number
  user_id: number
  user_name: string | null
  kind: FeedbackKind
  text: string
  app_version: string | null
  platform: FeedbackPlatform | null
  status: FeedbackStatus
  created_at: string
  resolved_at: string | null
  replies: AdminFeedbackReply[]
  // Мягкое удаление аккаунта: вход человеку закрыт, ответ он не прочитает никогда.
  user_deleted: boolean
}

// ── D-60: раздел «Аналитика» (зеркало backend/app/schemas/admin_analytics.py) ──────────────

export interface AnalyticsDayCount {
  day: string // YYYY-MM-DD, Europe/Moscow
  count: number
}

/** Все окна «7 дней» здесь — 7 скользящих московских дней, включая сегодня (D−6…D); люди только
 *  те, кто в счёте (`activity.counted_where`, шаг 3а аналитики v2). */
export interface AnalyticsSummary {
  tz: string
  dau_today: number
  dau_yesterday: number
  wau_7d: number
  dau_series: AnalyticsDayCount[]
  /** Shop вместе с Kids: в журнале решений Shop разбивки по лентам нет. */
  shop_swipes_7d_heart: number
  shop_swipes_7d_skip: number
}

/** Люди + адопция гардероба/примерки. «Пользователь» = живой обычный аккаунт (без посевных,
 *  учёток CRM, номеров команды, модераторов, удалённых и демо-аккаунта ревью; шаг 3а) — зеркало
 *  AudienceOut. */
export interface AnalyticsAcquisitionRow {
  source: string | null
  medium: string | null
  campaign: string | null
  content: string | null
  /** Имя врёт про окно: считается по 14 дням, но клики физически живут
   *  `AnalyticsAudience.clicks_window_days` (сегодня 7). Подпись колонки берём оттуда,
   *  само поле не переименовано, чтобы не ломать рендер таблицы ради подписи. */
  clicks_14d: number
  users_total: number
  users_14d: number
}

/** P2.5: одна ключевая фраза, `utm_term` из ссылки (Директ подставляет туда макрос {keyword}).
 *  Отдельный срез, а не пятое поле ключа `AnalyticsAcquisitionRow`: с фразой в ключе группировки
 *  таблица «Откуда пришли» распалась бы на сотни строк по одной регистрации и перестала бы
 *  отвечать на вопрос, ради которого сделана. Зеркало AcquisitionTermRow. */
export interface AnalyticsAcquisitionTermRow {
  term: string
  clicks_14d: number
  users_14d: number
}

export interface AnalyticsAudience {
  users_total: number
  users_new_today: number
  users_new_7d: number
  users_series: AnalyticsDayCount[]
  tryon_item_users: number
  tryon_item_total: number
  tryon_look_users: number
  tryon_look_total: number
  tryon_paid_users: number
  wardrobe_users: number
  wardrobe_items_total: number
  look_users: number
  looks_total: number
  acquisition: AnalyticsAcquisitionRow[]
  acquisition_terms: AnalyticsAcquisitionTermRow[] // топ-30 фраз за 14 дней (P2.5)
  /** За сколько дней клики есть В ДЕЙСТВИТЕЛЬНОСТИ. Без этого числа регистрации делятся на
   *  заведомо неполный знаменатель, и отчёт врёт молча: подпись «14д» обещала окно, которого
   *  нет. Как только поднимут ретеншн кликов, число вырастет само. */
  clicks_window_days: number
  users_unattributed: number
  platform_breakdown: PlatformRow[]
  version_breakdown: AppVersionRow[]
}

export interface PlatformRow {
  platform: string | null // null = «неизвестно»: юзер ещё не прислал ни одного батча
  users_total: number
}

/** D-161: платформа × сборка × OTA. Порядок строк задаёт бэк (Android, iPhone, неизвестно;
 *  внутри — сборка по убыванию, свежий OTA выше встроенного бандла). */
export interface AppVersionRow {
  platform: string | null
  app_version: string | null // null = версия не приходила (бандл до D-161 или ни одного батча)
  update_id: string | null // null при версии = встроенный бандл сборки, OTA не применялась
  update_created_at: string | null // когда опубликован этот OTA (ISO)
  users_total: number
  opened_7d: number // открывали приложение за 7 московских дней (до шага 3а жило в `active_7d`)
  active_7d: number // активные по действиям за 7 московских дней (шаг 3а)
}

export interface BotFunnelWindow {
  days: number | null
  attempts_total: number
  by_outcome: FunnelStage[]
  delivered_total: number
}

export interface LoginCodesWindow {
  days: number | null
  stages: FunnelStage[]
  attrition: FunnelStage[]
}

// ── Платные функции (owner 2026-09-26, D-160) — зеркало schemas/admin_analytics.py ────────────
export interface PaidPeople {
  platform: 'all' | 'android' | 'ios' | 'unknown'
  granted_free: number
  used_free: number
  exhausted_free: number
  on_zero_now: number
  bought: number
  exhausted_and_bought: number
  repeat_buyers: number
}

export interface PaidWindow {
  days: number | null
  started: number
  succeeded: number
  failed: number
  spends: number
  spenders: number
  no_credits_api: number
  paywall_shown_android: number
  paywall_with_cassa: number
  zero_screen_ios: number
  pack_selected: number
  paywall_closed: number
  pay_taps_app: number
  pay_taps_landing: number
  pay_taps_bot: number
  payments_created: number
  payments_succeeded: number
  payments_canceled: number
  revenue_rub: number
  payers: number
  avg_check_rub: number | null
}

export interface PaidPack {
  product_key: string
  credits: number
  price_rub: number
  pay_taps: number
  paid: number
  revenue_rub: number
}

export interface PaidWallet {
  key: 'tryon' | 'look'
  title: string
  free_rule: string
  people: PaidPeople[]
  median_days_to_first_purchase: number | null
  windows: PaidWindow[]
  packs: PaidPack[]
}

export interface PaidAnalytics {
  tz: string
  note: string
  wallets: PaidWallet[]
  bot_nudges: BotFunnelWindow[]
}

export interface BotFunnel {
  tz: string
  window_7d: BotFunnelWindow
  window_14d: BotFunnelWindow
  window_all: BotFunnelWindow
  login_codes_7d: LoginCodesWindow
  login_codes_14d: LoginCodesWindow
  connected: {
    users_total: number
    active: number
    blocked: number
    disabled: number
  }
}

export interface AnalyticsTimeseriesRow {
  day: string
  event_type: string
  count: number
}

export interface FunnelStage {
  key: string
  label: string
  count: number
}

export interface AnalyticsFunnels {
  days: number
  /** P3.5: «вход в приложение» по клиентским событиям pre-auth-канала: app_open, экран номера,
   *  экран кода. Всё по уникальным запускам (session_id = sha256(launch_id)), а не по строкам
   *  событий: повторный заход на тот же экран в том же запуске это не второй человек. */
  app_entry: FunnelStage[]
  /** Текст, который обязан ехать вместе с числами и печататься рядом с ними: `app_entry` и
   *  `sms_*` ниже это два ряда рядом, а не одна воронка. Склеить их в когорту нечем (серверные
   *  события launch_id не несут), деление одного на другое даст красивое неверное число. */
  app_entry_note: string
  sms_sent: number
  sms_verified: number
  /** Мудборд v4: вход по шагам — люди, дошедшие до конца шага (серверное `onboarding_step`). */
  entry_v4: FunnelStage[]
  /** Мостик замысла к вещам: вещи замысла по исходу (`mood_bridge`), не люди. */
  bridge: FunnelStage[]
}

export interface AnalyticsEventRow {
  id: number
  created_at: string
  event_type: string
  session_id: string | null
  props: Record<string, unknown> | null
}

// D-87: ключ входа в CRM (WebAuthn). `backed_up` — не косметика: несинхронизированный ключ
// умирает вместе с устройством, и человек должен это видеть до того, как разобьёт телефон.
export interface PasskeyRow {
  id: number
  label: string
  backed_up: boolean
  created_at: string
  last_used_at: string | null
  /** null — ключ работает; дата — выключен и во входе не участвует. */
  disabled_at: string | null
}

// ── D-88: адресаты служебных уведомлений в Telegram ────────────────────────────────────────

export interface OpsNotifyCandidate {
  user_id: number
  name: string | null
  is_moderator: boolean
  /** false у не-модератора: он привязывал бота под свои коды входа, а не под операционку. */
  can_add: boolean
}

export interface OpsNotifyTarget {
  id: number
  kind: string
  user_id: number | null
  name: string | null
  enabled: boolean
  /** Живость канала считается на чтении: привязка могла умереть после добавления. */
  deliverable: boolean
  last_sent_at: string | null
  last_error: string | null
  last_error_at: string | null
  created_at: string
}

// ── Люди (owner 2026-08-23): карточка пользователя, его вещи, бан ───────────────────────────

export interface AdminUserListItem {
  id: number
  /** Телефон — единственный идентификатор аккаунта в продукте: без него строка списка не
   *  сопоставима с человеком, который пишет в поддержку. Дальше него номер никуда не уходит. */
  phone: string
  name: string | null
  city: string | null
  district: string | null
  created_at: string
  /** Дата в будущем = ограничен прямо сейчас; в прошлом = бан истёк; null = не банился. */
  banned_until: string | null
  is_moderator: boolean
  deleted_at: string | null
  /** Состояние Telegram-бота. НЕ то же, что `telegram_consent`: там про уведомления, здесь про
   *  сам канал. ACTIVE — бот пишет · BLOCKED — человек заблокировал бота · DISABLED — отвязал
   *  сам · null — никогда не подключал. */
  tg: 'ACTIVE' | 'BLOCKED' | 'DISABLED' | null
}

/** Охват бота. Три числа врозь, а не «сколько привязок»: заблокированная привязка из базы не
 *  исчезает, и суммарный счётчик показывал бы охват, которого нет. */
export interface AdminTelegramStats {
  /** Живые люди: удалённые из знаменателя исключены. */
  users_total: number
  active: number
  blocked: number
  disabled: number
}

export interface AdminUserDetail extends AdminUserListItem {
  consent_given_at: string | null
  geo_consent: boolean
  trans_border_consent: boolean
  telegram_consent: boolean
  acq_source: string | null
  acq_campaign: string | null
}

/** Вещь в образе дня — с баллом, который она имела В МОМЕНТ ПОКАЗА (снимок, не пересчёт). */
export interface DailyLookItemRow {
  wardrobe_item_id: number
  slot: string
  title: string | null
  group_key: string | null
  category_key: string | null
  warmth: string | null
  source_type: string
  photo_url: string | null
  score: number | null
}

/**
 * Образ дня для разбора. `caption` и `off_weather_line` — то, что человек ПРОЧИТАЛ под кадром,
 * снятое в момент показа; они не пересчитываются по текущей погоде (owner 2026-09-04).
 * `null` в них значит «снимка нет»: образ показан до появления колонок, либо ни разу не открыт,
 * либо открыт без погоды.
 */
export interface DailyLookRow {
  id: number
  daily_on: string
  created_at: string
  user_id: number
  user_name: string | null
  city: string | null
  frame_url: string | null
  /** Кадр есть, но нарисован на своём фото человека — по согласию виден только ему. */
  frame_hidden: boolean
  shown_at: string | null
  caption: string | null
  off_weather_line: string | null
  badge_tone: string | null
  temp_c: number | null
  feels_like_c: number | null
  condition: string | null
  t_ref: number | null
  off_weather: boolean
  hidden_at: string | null
  saved: boolean
  tryon_failed_slot: string | null
  items: DailyLookItemRow[]
}

/** D-136: ставки, из которых собран отчёт о себестоимости. Печатаются на странице целиком. */
export interface MoneyRates {
  usd_rub: number
  usd_rub_source: string
  usd_rub_at: string | null
  usd_rub_markup_pct: number
  sms_rub: number
  fashn_call_rub: number
  /** Пэкшот — кредитов по режиму (fast 1 · balanced 2 · quality 3), ставка отдельная. */
  packshot_credits: number
  packshot_rub: number
  infra_monthly_rub: number
}

/** D-136: прайс-лист наших расходов на одну фичу. */
export interface MoneyFeature {
  key: string
  title: string
  what: string
  unit_rub: number
  free: string
  cap: string
  ceiling_rub: number
  ceiling_kind: 'lifetime' | 'day'
  paid_by_user: boolean
  note: string
}

export interface MoneyUserRow {
  user_id: number
  name: string | null
  city: string | null
  created_at: string
  deleted: boolean
  sms_count: number
  tryons: number
  look_calls: number
  packshots: number
  mandatory_rub: number
  fashn_rub: number
  total_rub: number
  revenue_rub: number
  net_rub: number
}

/** Вкладка «Окупаемость» (owner 2026-10-02): факт за окно под калькулятор сценария
 *  (`GET /admin/analytics/payback`, зеркало `PaybackFactsOut`). */
export interface PaybackPack {
  key: string
  credits: number
  price_rub: number
}

export interface PaybackFacts {
  days: number
  /** @deprecated Открывали приложение под старым именем (D-183: исторически «активные»
   *  калькулятора); то же, что `app_openers`. Калькулятор считает от `active_users` (шаг 3а). */
  mau: number
  /** Открывали приложение за окно. Не активные: открыть приложение не действие. */
  app_openers: number
  /** Активные по D-183: хотя бы одно действие за окно. От них считает калькулятор. */
  active_users: number
  new_users: number
  shop_out_clicks: number
  shop_click_sessions: number
  shop_price_median_rub: number | null
  tryon_payers: number
  tryon_payments_rub: number
  look_payers: number
  look_payments_rub: number
  tryons: number
  looks_rendered: number
  look_fashn_calls: number
  variable_spend_rub: number
  infra_monthly_rub: number
  ads_spend_rub: number
  fashn_call_rub: number
  sms_rub: number
  tryon_packs: PaybackPack[]
  look_packs: PaybackPack[]
}

export interface MoneyOut {
  rates: MoneyRates
  users_total: number
  page: number
  limit: number
  spend_total_rub: number
  mandatory_total_rub: number
  fashn_total_rub: number
  revenue_total_rub: number
  net_total_rub: number
  excluded_by_phone: number
  features: MoneyFeature[]
  max_per_user_lifetime_rub: number
  max_per_user_daily_rub: number
  infra_monthly_rub: number
  infra_per_active_user_rub: number
  /** Общее правило активных с 13.10 (`activity`): 30 скользящих московских дней, действие в любой
   *  ленте, гардеробе или примерке, без автоподбора образа дня, только люди в счёте. */
  active_users_30d: number
  avg_per_user_rub: number
  median_per_user_rub: number
  rows: MoneyUserRow[]
}

// ── D-138: раздел «Деньги» (зеркало backend/app/schemas/admin_money.py + admin_money_report.py)
// Деньги — целые рубли; счётчики — `int | null` («не заполнено» ≠ 0); деление на ноль → `null`,
// фронт рисует прочерк (BA 02 §0). Ключи каналов/периодов/занятий — enum'ы бэка, подписи к ним
// бэк отдаёт полем `*_title`; локальные списки для селектов — lib/money.ts.

export type AcquisitionChannel = 'vk_ads' | 'telegram_seeding' | 'other_ads' | 'offline_event'
export type FixedCostPeriod = 'monthly' | 'yearly'
/** «Что делали» — шесть значений из Excel. В БД String(32), список правится без миграции. */
export type HoursActivity =
  | 'pickup_trip'
  | 'swap_event'
  | 'shoot_publish'
  | 'moderation'
  | 'handover_chat'
  | 'other'

export type AcquisitionRowIn = {
  spent_on: string // YYYY-MM-DD
  channel: AcquisitionChannel
  title: string | null
  money_rub: number
  hours: number | null
  users_came: number | null
  reached_feed: number | null
  items_brought: number | null
  comment: string | null
}

export type AcquisitionRowOut = AcquisitionRowIn & {
  id: number
  channel_title: string
  rub_per_user: number | null
  rub_per_item: number | null
  created_at: string
  updated_at: string
}

export type AcquisitionTotals = {
  money_rub: number
  hours: number
  users_came: number
  reached_feed: number
  items_brought: number
  rub_per_user: number | null
  rub_per_item: number | null
  feed_share_pct: number | null
}

/** Ровно четыре строки в порядке VK → Telegram → Другая → Офлайн, даже пустые. */
export type ChannelTotals = {
  channel: AcquisitionChannel
  channel_title: string
  money_rub: number
  hours: number
  users_came: number
  reached_feed: number
  items_brought: number
  rub_per_user: number | null
  rub_per_item: number | null
}

export interface AcquisitionListOut {
  rows: AcquisitionRowOut[]
  totals: AcquisitionTotals
  by_channel: ChannelTotals[]
}

export type FixedCostIn = {
  title: string
  period: FixedCostPeriod
  /** Сырая сумма за период: для `yearly` — годовая целиком, бэк сам делит на 12 (BA §A3). */
  amount_rub: number
  comment: string | null
}

export type FixedCostOut = FixedCostIn & {
  id: number
  period_title: string
  monthly_rub: number
  created_at: string
  updated_at: string
}

export interface FixedCostsListOut {
  rows: FixedCostOut[]
  monthly_total_rub: number
  /** Таблица пуста — баннер «не заполнены», а не тихий ноль. */
  empty: boolean
}

export type HoursRowIn = {
  worked_on: string // YYYY-MM-DD
  activity: HoursActivity
  hours: number
  items_brought: number | null
  items_listed: number | null
  /** null = ещё не заполнено; заполняется через 14 дней после `worked_on`. */
  handed_14d: number | null
  comment: string | null
}

export type HoursRowOut = HoursRowIn & {
  id: number
  activity_title: string
  /** worked_on + 14 дней — с этой даты строка «ждёт» (04-ux §4). */
  fill_after: string
  /** `fill_after <= сегодня AND handed_14d IS NULL` — считает бэк. */
  pending: boolean
  hours_per_handed: number | null
  created_at: string
  updated_at: string
}

export interface HoursTotals {
  hours: number
  items_brought: number
  items_listed: number
  handed_14d: number
  pending_rows: number
  hours_per_handed: number | null
  hours_per_listed: number | null
  handed_share_pct: number | null
}

export type HoursByMonth = {
  month: string // YYYY-MM
  hours: number
  items_listed: number
  handed_14d: number
  hours_per_handed: number | null
  hours_per_listed: number | null
}

export interface HoursListOut {
  rows: HoursRowOut[]
  totals: HoursTotals
  by_month: HoursByMonth[]
}

export interface MoneySettingsOut {
  capital_rub: number | null
}

/** Сводка!B5:C11 — по ВСЕМ строкам «Реклама и офлайн» (лист не режется по месяцу). */
export interface SummaryAcquisition {
  ads_total_rub: number
  offline_total_rub: number
  total_rub: number
  hours: number
  users_came: number
  reached_feed: number
  items_brought: number
  rub_per_user_ads: number | null
  rub_per_user_offline: number | null
  rub_per_item_offline: number | null
  rub_per_user: number | null
  rub_per_item: number | null
  feed_share_pct: number | null
  by_channel: ChannelTotals[]
}

export interface SummaryMonthNow {
  fixed_rub: number
  fixed_costs_empty: boolean
  variable_rub: number | null
  total_rub: number | null
  active_users: number
  per_active_rub: number | null
  variable_per_active_rub: number | null
  fixed_share_pct: number | null
  acq_rub: number
}

export interface SummaryTopFeature {
  key: string
  title: string
  rub: number
  share_pct: number | null
  calls: number
}

export type SummaryForecastRow = {
  k: number
  active_users: number
  fixed_rub: number
  variable_rub: number | null
  total_rub: number | null
  per_active_rub: number | null
}

export type SummaryForecastFeature = {
  key: string
  title: string
  calls: number | null
  rub: number | null
  share_pct: number | null
}

/** Сводка!C42:C43 — «Готовы вложить» ÷ «Всего в месяц». */
export interface SummaryRunway {
  capital_rub: number | null
  monthly_total_rub: number | null
  runway_months: number | null
  runway_until: string | null
}

export interface SummaryHours {
  hours_total: number
  items_brought: number
  items_listed: number
  handed_14d: number
  /** Строк, где 14 дней прошло, а «передано» пусто — плашка и бейдж (04-ux §4). */
  pending_rows: number
  hours_per_handed: number | null
  hours_per_listed: number | null
  handed_share_pct: number | null
  target_share_pct: number
  hours_per_handed_at_target: number | null
  /** Сводка!C51: последний месяц, где передано > 0. */
  hours_per_handed_last_month: number | null
  last_month_with_handed: string | null
  by_month: HoursByMonth[]
}

export interface MoneySummaryOut {
  month: string // YYYY-MM
  partial: boolean
  last_completed_month: string
  current_month: string
  tz: string
  usage_since: string
  rates: MoneyRates
  acquisition: SummaryAcquisition
  month_now: SummaryMonthNow
  top_feature: SummaryTopFeature | null
  forecast: SummaryForecastRow[]
  forecast_features_x10: SummaryForecastFeature[]
  runway: SummaryRunway
  hours: SummaryHours
  /** «Формула словами» под каждой цифрой — серые комментарии Excel. Печатается как есть. */
  explain: Record<string, string>
}

export interface FeatureMonthlyRow {
  key: string
  title: string
  unit_rub: number
  unit_label: string
  calls: (number | null)[]
  rub: (number | null)[]
  per_active_rub: (number | null)[]
  share_pct: (number | null)[]
  /** Людей за месяц (DISTINCT); `null` — не считается (код входа) либо до журнала. */
  quota_hits_users: (number | null)[]
  /** «Упёрлись» СОБЫТИЯМИ (анонимные 402 до журнала) — не люди; только примерки, только до
   *  `usage_since`, иначе `null`. Подпись — `quota_hits_note`. */
  quota_hits_events: (number | null)[]
  quota_hits_note: string
  /** YYYY-MM, с которого по этой фиче есть данные; раньше — «нет данных с …». */
  no_data_before: string | null
  /** `YYYY-MM-DD`: до этой даты числа — оценка по косвенным строкам, рядом ставится «≈». */
  estimate_before: string | null
  /** Точность: у нейромодерации рубли — оценка по кадрам, у остальных — по строкам. */
  note: string
  /** Разрезы ВНУТРИ строки (D-0.47: «из них товары магазинов» у «Вещь в гардероб»): часть её
   *  вызовов, не строка сверх — в ИТОГО не входят. Пусто у фич, которые не делятся. */
  subs: FeatureMonthlySub[]
}

export interface FeatureMonthlySub {
  key: string
  title: string
  calls: (number | null)[]
  rub: (number | null)[]
  /** `YYYY-MM-DD`: до этой даты разреза не существовало — прочерк, а не ноль. */
  no_data_before: string | null
  note: string
}

export interface FeaturesMonthlyOut {
  months: string[]
  current_month: string
  partial_last: boolean
  usage_since: string
  tz: string
  rates: MoneyRates
  features: FeatureMonthlyRow[]
  totals: {
    calls: (number | null)[]
    rub: (number | null)[]
    per_active_rub: (number | null)[]
  }
  active_users: number[]
  daily_look_waste: {
    renders: (number | null)[]
    lost_rub: (number | null)[]
  }
}

// ── D-139: именные админ-учётки и инвайты (зеркало backend/app/schemas/admin_accounts.py) ─────

/** `GET /admin/me` — разрешён и в режиме «ключ ещё не заведён» (R-25/R-26). `amr` — из токена,
 *  остальное — из БД на каждый запрос. */
export interface AdminMe {
  user_id: number
  display_name: string
  /** null у супер-админа: у него общий пароль, а не логин. */
  login: string | null
  is_superadmin: boolean
  mfa_required: boolean
  passkeys_enabled_count: number
  amr: string[]
  must_enroll_passkey: boolean
}

export interface AdminLoginOut {
  access_token: string | null
  mfa_required: boolean
  pending_token: string | null
  /** true — сессия есть, но она годится только для регистрации ключа (R-26). */
  must_enroll_passkey: boolean
}

export type InviteStatus = 'pending' | 'used' | 'expired' | 'revoked'

/** Список — без токена и без хеша (R-2). */
export type InviteRow = {
  id: number
  label: string
  created_by: number | null
  created_at: string
  expires_at: string
  used_at: string | null
  used_by_account_id: number | null
  revoked_at: string | null
  /** Не null — re-enroll существующей учётки после reset'а (R-30/R-31). */
  account_id: number | null
  status: InviteStatus
}

/** Ответ создания инвайта / reset'а. `token` приходит ОДИН раз и нигде больше не появится. */
export interface InviteCreated {
  id: number
  label: string
  token: string
  expires_at: string
  account_id: number | null
}

export interface InvitePreviewOut {
  label: string
  expires_at: string
  /** У re-enroll-инвайта логин фиксирован — поле в форме блокируется. */
  login: string | null
  /** Версия текста согласия (legal 03 п.2) — фиксируется на бэке при accept. */
  consent_version: string
}

export type AccountRow = {
  id: number
  user_id: number
  login: string
  display_name: string
  created_at: string
  invited_by: number | null
  invite_id: number | null
  disabled_at: string | null
  /** false после reset: пароля нет, учётка ждёт повторного инвайта. */
  password_set: boolean
  consent_version: string
  consent_at: string
  last_login_at: string | null
  last_login_ip: string | null
  passkeys_enabled_count: number
  /** «Ключа нет с …» (04-ux §5.4); null, когда ключ есть. */
  no_passkey_since: string | null
}

export interface AccountResetOut {
  account: AccountRow
  invite: InviteCreated
}

// ── SWAP Shop, раздел «Магазины» (D-0.36, 08-ui-final §3). Зеркало backend/app/schemas/admin_shop.py ──

export type ShopNetwork = 'ADMITAD' | 'GDESLON'
export type ShopPlacement = 'MAIN' | 'KIDS' | 'BOTH'
export type ShopCategoryMapStatus = 'AUTO' | 'MANUAL' | 'IGNORED' | 'PENDING'

export interface AdminShopProductCounts {
  active: number
  unmapped: number
  hidden: number
  sold_out: number
  /** D-0.46: порядок кадров от нейронки — сколько активных карточек с ≥ 2 кадрами уже
   *  получили его и сколько их всего. */
  frames_analyzed: number
  frames_eligible: number
  /** D-0.48: обработка КАДРОВ (превью + полоса) — единица прогресса кадр, а не карточка.
   *  `media_pending` — сколько карточек ещё ждут обработки; `media_dead` — кадры, которые не
   *  скачались после `MEDIA_DEAD_AFTER` попыток (мёртвая ссылка в фиде): в «осталось» входят,
   *  ждать их бессмысленно. */
  media_done: number
  media_total: number
  media_pending: number
  media_dead: number
}

/** Строка списка магазинов — по реестру коннекторов, поэтому `store_id`/`enabled` могут быть
 *  null: коннектор есть в коде, а снятия ещё не было. */
export interface AdminShopStoreRow {
  connector_key: string
  network: ShopNetwork
  display_name: string
  external_id: string
  placement: ShopPlacement
  /** D-0.34: выключен окружением (SHOP_DISABLED_CONNECTORS). Сильнее флага CRM. */
  env_disabled: boolean
  enabled: boolean | null
  store_id: number | null
  name: string | null
  last_sync_at: string | null
  /** `SyncStats.as_json()` как есть. */
  last_sync_stats: Record<string, unknown> | null
  counts: AdminShopProductCounts
  cities: string[]
  pending_nodes: number
  /** D-0.45: широкий логотип из сети (шапка экрана магазина); null → в приложении буква имени. */
  logo_wide_url: string | null
  /** D-0.48: магазин выпущен в ленту. Необратимо: бэк отвечает 409 на попытку снять. */
  ready_for_feed: boolean
  ready_for_feed_at: string | null
  /** Прогон «обработать все фото»: null — ни разу не запускали. */
  media_backfill: AdminShopMediaBackfill | null
}

/** Состояние прогона обработки кадров магазина (`shop_stores.media_backfill`). */
export interface AdminShopMediaBackfill {
  status: 'running' | 'paused' | 'done'
  started_at?: string
  updated_at?: string
  finished_at?: string
  /** Сколько карточек уже поставили в очередь за этот прогон. */
  queued?: number
  cursor?: number
  stopped_reason?: string
}

export interface AdminShopStorePatch {
  enabled?: boolean
  cities?: string[]
  placement?: 'main' | 'kids' | 'both'
  /** D-0.48: выпуск в ленту. Только `true`: снять нельзя (409). */
  ready_for_feed?: boolean
}

export interface AdminShopCategoryMapRow {
  id: number
  store_id: number
  connector_key: string
  display_name: string
  external_category_id: string
  external_path: string | null
  category_key: string | null
  status: ShopCategoryMapStatus
  decided_by: number | null
  decided_at: string | null
  updated_at: string
  products_count: number
  examples: string[]
}

/** Атомик для селекта (подмножество `CategoryRead`, D-44). */
export interface AdminShopCategoryOption {
  id: number
  key: string
  name: string
  group_key: string
}

export interface AdminShopCategoryMapOut {
  rows: AdminShopCategoryMapRow[]
  total: number
  page: number
  limit: number
  groups: CategoryGroup[]
  categories: AdminShopCategoryOption[]
}

export interface AdminShopCategoryMapDecideOut {
  row: AdminShopCategoryMapRow
  products_affected: number
}

/** D-0.46, владелец 23.09: бюджет на порядок кадров от нейронки, $ на московские сутки.
 *  `budget_usd`: null — не задан (работает env-флаг и потолок позиций), 0 — остановлено. */
export interface AdminShopFramesOut {
  budget_usd: number | null
  spent_today_usd: number
  in_flight_positions: number
  pending_positions: number
  active: boolean
  env_enabled: boolean
  position_usd: number
  model: string
}

// ── Волна 6: доступ на 30 дней (зеркало backend/app/schemas/admin_access.py) ─────────────────

export type AccessPlan = 'basic' | 'pro'

export interface AdminPeriod {
  id: number
  plan: AccessPlan
  starts_at: string
  ends_at: string
  ends_at_original: string | null
  source: 'payment' | 'upgrade' | 'comp'
  state: 'live' | 'ahead' | 'ended' | 'revoked'
  revoke_reason: 'refund' | 'converted' | 'manual' | 'deleted' | null
  ticket: string | null
  /** Только супер-админу. */
  amount_rub: number | null
  yookassa_id: string | null
}

export interface AdminAccessUsage {
  look: number
  look_total: number
  tryon: number
  tryon_total: number
  stylist: number
  video: number
  mood: number
  paid_calls: number | null
  spent_rub: number | null
}

export interface AdminAccess {
  user_id: number
  plan: 'free' | AccessPlan
  period_end: string | null
  next_plan: AccessPlan | null
  next_period_end: string | null
  tryon_wallet: number
  periods: AdminPeriod[]
  usage: AdminAccessUsage | null
  can_manage: boolean
}

export interface AdminCompIn {
  user_id: number
  plan: AccessPlan
  days: number
  ticket: string
  reason: 'store_review' | 'downtime' | 'support'
}

export interface AdminRefundQuote {
  period_id: number
  yookassa_id: string | null
  price_rub: number
  already_refunded_rub: number
  days_left: number
  paid_calls: number
  spent_rub: number
  amount_rub: number
  full: boolean
  /** Дни этого Basic ушли в Pro #id: возврат по нему срежет их с Pro. */
  converted_into_id: number | null
}

export interface AccessMoney {
  month: string
  revenue: { product: 'basic' | 'pro' | 'packs'; payments: number; revenue_rub: number; refunded_rub: number }[]
  live_basic: number
  live_pro: number
  paid_ahead: number
  upgrades: number
  ended: number
  renewed: number
  margins: { plan: AccessPlan; periods: number; avg_spend_rub: number; net_price_rub: number; margin_rub: number }[]
  npd_year: number
  npd_income_rub: number
  npd_limit_rub: number
  npd_pct: number
}

/** Волна 7 (4.3): «Деньги» → «Бюджеты». Зеркало `BudgetsOut` из `schemas/admin_access.py`. */
export interface BudgetPart {
  part: string
  people: number
  credits: number
  /** Средняя доля потраченного от заложенного; `null` — у части нет потолка в кредитах. */
  avg_used_pct: number | null
  /** Доля людей, потративших всю часть. */
  capped_pct: number | null
  cost_rub: number
}

export interface BudgetPlan {
  plan: 'free' | 'basic' | 'pro'
  people: number
  price_rub: number | null
  cost_per_person_rub: number
  /** Цена минус расход на человека, до налога и комиссии; `null` у бесплатного и без трат. */
  margin_rub: number | null
  parts: BudgetPart[]
}

export interface BudgetsMoney {
  month: string
  usd_rub: number
  plans: BudgetPlan[]
}

/** «Деньги» → «Покупки» (владелец 26.10): зеркало `PurchasesOut`. Номер — маской «***45». */
export interface PurchaseRow {
  created_at: string
  user_id: number
  phone_mask: string
  product_key: string
  product: string
  kind: 'pack' | 'access'
  amount_rub: number
  refunded_rub: number
  channel: string
  status: string
}

export type PurchaseKind = 'all' | 'packs' | 'access'

export interface Purchases {
  month: string
  kind: PurchaseKind
  total: number
  paid: number
  paid_rub: number
  refunded_rub: number
  page: number
  limit: number
  rows: PurchaseRow[]
}

/** Волна 7 (4.4): строка журнала `user_consents` в карточке человека. */
export interface AdminConsentRow {
  created_at: string
  consent_version: string | null
  platform: string | null
  trans_border: boolean
  geo: boolean
  telegram: boolean
  mood_face: boolean
  tryon: boolean
}

// ── SPEC-2, шаг 10 (E6): страница эксперимента (зеркало `schemas/admin_analytics.py`) ─────────

/** Доля с «k из n» и 95 % интервалом Уилсона (доли 0..1). `small` — срез мал, долю не читать. */
export interface ShareOut {
  k: number
  n: number
  low: number
  high: number
  small: boolean
}

export interface ExperimentRow {
  cohort: string
  segment: 'all' | 'source' | 'platform'
  value: string
  n: number
  first_value: ShareOut | null
  activated: ShareOut | null
  d1: ShareOut | null
  d7: ShareOut | null
  window: ShareOut | null
  window_push: ShareOut | null
  habit: ShareOut | null
  limit_back: ShareOut | null
  limit_paid: ShareOut | null
  paid_14: ShareOut | null
  paid_30: ShareOut | null
  spend_free_rub: number | null
  spend_paid_rub: number | null
  revenue_rub: number | null
  free_n: number
  paid_n: number
  /** Срез по источнику или платформе меньше 5 человек: числа скрыты. */
  hidden?: boolean
}

export interface ExperimentLimit {
  part: 'stylist' | 'look' | 'tryon'
  hit: number
  back: ShareOut | null
  paid: ShareOut | null
  shown: number
  wait: number
  open_now: number
  close: number
}

export interface ExperimentStopDay {
  day: string
  credits: number
  rub: number
  actives: number
  per_active: number
}

export interface ExperimentOut {
  tz: string
  note: string
  usd_rub: number
  actor_bound: boolean
  stop_rub: number
  rows: ExperimentRow[]
  limits: ExperimentLimit[]
  stop_days: ExperimentStopDay[]
}

export interface PayerRow {
  source: string
  campaign: string
  trigger: string
  payers: number
  payments: number
  revenue_rub: number
}

export interface PayersOut {
  tz: string
  days: number
  rows: PayerRow[]
  sources: { source: string; share: ShareOut; revenue_rub: number }[]
}
