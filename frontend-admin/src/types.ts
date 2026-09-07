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

export type ItemCondition = 'NEW' | 'LIKE_NEW' | 'GOOD' | 'FAIR'

/** Зеркалит `ItemStatus` бэка (app/models/enums.py) — источник правды там. */
export type ItemStatus =
  | 'PENDING'
  | 'ACTIVE'
  | 'NEEDS_REVIEW'
  | 'PENDING_ACCEPTANCE'
  | 'RESERVED'
  | 'HANDED_OVER'
  | 'REJECTED'
  | 'CHARITY_PENDING'
  | 'WITHDRAWN'

export interface ModerationQueueItem {
  id: number
  title: string
  category_id: number
  photos: string[]
  declared_condition: ItemCondition | null
  confidence_category: number | null
  confidence_condition: number | null
  moderation_meta: Record<string, unknown> | null
  resubmit_count: number
  created_at: string
}

export interface ItemModerationActionResult {
  id: number
  status: string
  price_points?: number | null
  rejected_reason?: string | null
}

// D-44 category catalog (subset the CRM needs — the approve-time category corrector, QS-L22).
export interface CategoryGroup {
  key: string
  name: string
}

export interface CategoryOption {
  id: number
  name: string
  group_key: string
}

export interface CategoryCatalog {
  groups: CategoryGroup[]
  categories: CategoryOption[]
}

export type RejectionReason = 'prohibited' | 'photo_unclear' | 'wrong_category'

/** D-103: категория снятия ОПУБЛИКОВАННОЙ вещи. Отдельно от RejectionReason: там причины
 *  первичного отказа с готовым текстом, здесь — рубрикатор к тексту, который пишет человек. */
export type TakedownReason =
  | 'prohibited_item'
  | 'not_apparel'
  | 'misleading'
  | 'photo_third_party'
  | 'points_fraud'
  | 'spam_or_offplatform'
  | 'other'

/** Вещь, которую пользователи видят прямо сейчас (или, в режиме «снятые», видели до снятия).
 *  `live_deals` / `giver_confirmed` — цена решения: их читают ДО нажатия, а не после жалобы. */
export interface LiveItemRow {
  id: number
  title: string
  status: ItemStatus
  photos: string[]
  price_points: number | null
  category_name: string
  owner_id: number
  created_at: string
  activated_at: string | null
  live_deals: number
  disputed: boolean
  giver_confirmed: boolean
  favorites: number
}

export interface TakedownResultOut {
  id: number
  status: ItemStatus
  rejected_reason: string | null
  cancelled_deals: number
  released_points: number
}

export type DealStatus =
  | 'REQUESTED'
  | 'AGREED'
  | 'GIVER_CONFIRMED'
  | 'DISPUTED'
  | 'COMPLETED'
  | 'CANCELLED'

export interface DealParticipant {
  id: number
  name: string | null
}

export interface AdminDealListItem {
  deal_id: number
  item_id: number
  item_title: string
  item_photo_url: string | null
  giver: DealParticipant
  receiver: DealParticipant
  status: DealStatus
  disputed_at: string | null
  created_at: string
  // D-59: пост-спор авто-закрытой сделки (вкладка «Пост-споры»)
  settled_by: string | null
  post_dispute_opened_at: string | null
  post_dispute_reason: string | null
  post_dispute_resolved_at: string | null
  post_dispute_outcome: string | null
}

/** D-80: состояние приложенного фото. `hidden` тут почти не встречается — модератору кадр
 *  показывают именно тогда, когда по нему идёт разбирательство; `removed` = объект удалён
 *  (модератором или по сроку хранения), строка осталась уликой. */
export type ChatImageStatus = 'none' | 'ready' | 'hidden' | 'removed'

export interface ChatMessage {
  id: number
  sender_id: number | null
  /** null у сообщения из одного фото (D-80). */
  text: string | null
  created_at: string
  image_status: ChatImageStatus
  image_url: string | null
  image_w: number | null
  image_h: number | null
  image_blurhash: string | null
}

export interface AdminDealDetail extends AdminDealListItem {
  messages: ChatMessage[]
  /** D-80: основание, по которому показаны ФОТО из переписки («dispute» / «post_dispute» /
   *  «report»), либо null — тогда кадры приходят скрытыми. Без повода смотреть приватные
   *  изображения двух людей нельзя (минимизация, ст. 5 ч. 5). */
  photo_access_trigger: string | null
}

// ── D-63: жалобы на пользователей (зеркало backend/app/schemas/admin.py) ───────────────────

export type UserReportReason =
  | 'HARASSMENT'
  | 'SCAM_NO_SHOW'
  | 'INAPPROPRIATE_PROFILE'
  | 'SPAM'
  | 'FAKE_ACCOUNT'
  // D-80: жалоба на конкретное сообщение чата — приходит только из чата, несёт якорь.
  | 'INAPPROPRIATE_CONTENT'
  | 'OTHER'

export type UserReportResolution = 'DISMISSED' | 'WARNED' | 'BANNED'

export interface AdminReportParticipant {
  id: number
  name: string | null
  avatar_url: string | null
}

export interface AdminUserReportItem {
  id: number
  reporter: AdminReportParticipant
  target: AdminReportParticipant
  reason: UserReportReason
  note: string | null
  created_at: string
  // Уникальных репортёров на цель — первичный ключ сортировки очереди (больше → выше).
  reporter_count: number
  resolved_at: string | null
  resolution: UserReportResolution | null
  // D-80: якорь жалобы из чата. Оба null у обычной жалобы с профиля.
  source_deal_id: number | null
  source_message_id: number | null
}

// ── D-72: обратная связь «Написать нам» (зеркало backend/app/schemas/feedback.py) ───────────

export type FeedbackKind = 'BUG' | 'WISH' | 'OTHER'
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

// ── D-78: заявки на вывоз (зеркало backend/app/schemas/pickup.py) ──────────────────────────

export type PickupRequestStatus = 'NEW' | 'CONTACTED' | 'SCHEDULED' | 'COMPLETED' | 'DECLINED'
export type PickupItemsEstimate = 'UP_TO_5' | 'FROM_6_TO_15' | 'MORE_THAN_15'

/** Аккаунт с тем же телефоном, что и в заявке. Вычисляется на чтении (в таблице такой связи
 * нет): заявку подают до регистрации. */
export interface PickupMatchedUser {
  id: number
  name: string | null
}

export interface AdminPickupRequestItem {
  id: number
  public_ref: string
  contact_name: string
  // Телефон живёт только здесь, в CRM. В логи и в аналитику он не уходит (D-60).
  phone: string
  city: string
  district: string | null
  items_estimate: PickupItemsEstimate
  comment: string | null
  status: PickupRequestStatus
  // Виджет капчи у заявителя не загрузился → строка прошла ослабленную проверку.
  captcha_unavailable: boolean
  matched_user: PickupMatchedUser | null
  created_at: string
  contacted_at: string | null
  scheduled_for: string | null
  resolved_at: string | null
  decline_reason: string | null
}

// ── D-60: раздел «Аналитика» (зеркало backend/app/schemas/admin_analytics.py) ──────────────

export interface AnalyticsDayCount {
  day: string // YYYY-MM-DD, Europe/Moscow
  count: number
}

export interface AnalyticsSummary {
  tz: string
  dau_today: number
  dau_yesterday: number
  wau_7d: number
  dau_series: AnalyticsDayCount[]
  swipes_7d_take: number
  swipes_7d_skip: number
  deals_7d_requested: number
  deals_7d_accepted: number
  deals_7d_completed: number
  items_7d_uploaded: number
  liquidity_14d_activated: number
  liquidity_14d_handed_over_72h: number
  liquidity_14d_pct: number | null
}

/** Люди + адопция гардероба/примерки. «Пользователь» = живой обычный аккаунт
 *  (без посевных, модераторов, удалённых и демо-аккаунта ревью) — зеркало AudienceOut. */
export interface AnalyticsAcquisitionRow {
  source: string | null
  medium: string | null
  campaign: string | null
  content: string | null
  clicks_14d: number
  users_total: number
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
  users_unattributed: number
  platform_breakdown: PlatformRow[]
}

export interface PlatformRow {
  platform: string | null // null = «неизвестно»: юзер ещё не прислал ни одного батча
  users_total: number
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
  items: FunnelStage[]
  deals: FunnelStage[]
  deals_attrition: FunnelStage[]
  sms_sent: number
  sms_verified: number
  feed_loaded: number
  swipe_right: number
}

export interface LiquidityRow {
  city: string | null
  cohort_day: string // YYYY-MM-DD (UTC — бакет метрики №1, не MSK)
  items_activated: number
  handed_over_72h: number
  liquidity_pct: number | null
}

export interface AnalyticsEventRow {
  id: number
  created_at: string
  event_type: string
  session_id: string | null
  item_id: number | null
  deal_id: number | null
  props: Record<string, unknown> | null
}

/** D-85: один вердикт нейромодерации для разбора глазами. Зеркалит `NeuroAuditItem` бэка. */
export interface NeuroAuditItem {
  id: number
  title: string
  status: ItemStatus
  photos: string[]
  created_at: string
  // цена и откуда она взялась
  category_name: string
  group_key: string
  base_price_points: number
  condition: ItemCondition | null
  declared_condition: ItemCondition | null
  price_points: number | null
  condition_factor: number | null
  // что сказала модель
  branch: string | null
  visible_summary: string | null
  detected_group: string | null
  declared_group_match: string | null
  reason_code: string | null
  mismatch_kind: string | null
  rejected_reason: string | null
  confidence_category: number | null
  confidence_condition: number | null
  confidence_declared_match: number | null
  defect_flags: string[]
  photo_issues: string[]
  item_labels: string[]
  visible_item_count: number | null
  // как дорого дался вердикт
  vision_calls: number | null
  fallback: string | null
  resubmit_count: number
  meta: Record<string, unknown>
}

// ── D-86: посевные («сервисные») аккаунты ───────────────────────────────────────────────────
// Зеркало backend/app/schemas/seed.py. Контракт дублируется вручную: общего пакета нет,
// правим обе стороны в одном PR.

export interface SeedAccountItem {
  id: number
  slug: string
  name: string | null
  bio: string | null
  avatar_url: string | null
  city: string | null
  district: string | null
  lat: number | null
  lon: number | null
  rating: number
  /** Не null = аккаунт на паузе: доступ не выдаётся, публиковать нельзя. */
  disabled_at: string | null
  created_at: string
  items_active: number
  items_total: number
  /** Живые сделки. Пока их больше нуля, аккаунт нельзя удалить (бэк отдаст 409). */
  deals_live: number
  deals_done: number
}

export interface SeedTokenOut {
  access_token: string
  expires_in: number
}

/** Профиль посевного аккаунта глазами обычной ручки `/users/me` (D-86). Подмножество UserRead —
 *  берём только то, что редактируется из сессии CRM. */
export interface SeedProfile {
  id: number
  name: string | null
  bio: string | null
  avatar_url: string | null
  city: string | null
  district: string | null
}

// ── D-86: работа от имени посевного аккаунта ────────────────────────────────────────────────
// Подмножества пользовательских контрактов приложения — CRM ходит теми же ручками, что телефон,
// поэтому тут зеркалятся ItemRead / DealRead / ChatMessageRead / CategoryRead, а не свои схемы.

export type SeedSizeScale = 'APPAREL' | 'SHOE' | 'KIDS_HEIGHT' | 'KIDS_SHOE'

export interface SeedSizeOption {
  code: string
  label: string
}

/** D-67: подсказка по фото. Каждое поле независимо nullable — это ПРЕДПОЛОЖЕНИЕ, а не вердикт.
 *  Сервер сам «падает в пустое» (нет согласия на транс-бордер, битое фото, выключенный
 *  провайдер → 200 с null), поэтому отсутствие подсказки неотличимо от выключенной функции. */
export interface SeedVisionHint {
  group_key: string | null
  title: string | null
}

export interface SeedCategoryCatalog {
  groups: { key: string; name: string }[]
  categories: SeedCategory[]
  /** D-52: шкала → её чипы по возрастанию. Размеры НИКОГДА не хардкодятся на клиенте. */
  size_scales: Record<string, SeedSizeOption[]>
}

export interface SeedCategory {
  id: number
  key: string
  name: string
  group_key: string
  base_price_points: number
  sort_order: number
  /** D-52: null = у категории нет размерной оси, шаг размера не показываем. */
  size_scale: SeedSizeScale | null
}

export type SeedItemCondition = 'NEW' | 'LIKE_NEW' | 'GOOD' | 'FAIR'

export type SeedItemStatus =
  | 'PENDING'
  | 'NEEDS_REVIEW'
  | 'ACTIVE'
  | 'PENDING_ACCEPTANCE'
  | 'RESERVED'
  | 'HANDED_OVER'
  | 'REJECTED'
  | 'WITHDRAWN'

export interface SeedItem {
  id: number
  title: string
  photos: string[]
  status: SeedItemStatus
  price_points: number | null
  rejected_reason: string | null
  created_at: string
  // Всё это `/items/mine` отдавал и раньше — просто не было описано в типе, поэтому модератор
  // не видел в таблице, что именно отправил.
  category_id: number
  condition: SeedItemCondition | null
  condition_note: string | null
  size: string | null
  // B-55: задана ли точка передачи. Сами координаты не приезжают НИКОГДА — ни владельцу, ни
  // кому-либо ещё: наружу выходит только смещённый круг. Поэтому в CRM видно «адрес задан или
  // нет», а не сам адрес, и правка всегда перезаписывает точку целиком.
  has_precise_location: boolean
}

export type SeedDealStatus =
  | 'REQUESTED'
  | 'AGREED'
  | 'GIVER_CONFIRMED'
  | 'DISPUTED'
  | 'COMPLETED'
  | 'CANCELLED'

export interface SeedDeal {
  id: number
  item_id: number
  item_title: string | null
  item_photo_url: string | null
  giver_id: number
  receiver_id: number
  status: SeedDealStatus
  created_at: string
}

export interface SeedIncoming {
  deal_id: number
  item_id: number
  item_title: string
  created_at: string
  requester: { id: number; name: string | null; avatar_url: string | null; rating: number; deal_count: number }
}

export interface SeedChatMessage {
  id: number
  sender_id: number | null
  text: string | null
  created_at: string
  image_url: string | null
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
  avatar_url: string | null
  city: string | null
  district: string | null
  rating: number
  created_at: string
  /** Дата в будущем = ограничен прямо сейчас; в прошлом = бан истёк; null = не банился. */
  banned_until: string | null
  is_seed: boolean
  is_moderator: boolean
  deleted_at: string | null
  /** Сколько вещей человек предлагает СЕЙЧАС (ACTIVE / PENDING_ACCEPTANCE / RESERVED). */
  items_live: number
  items_total: number
  deals_done: number
  /** Состояние Telegram-бота. НЕ то же, что `telegram_consent`: там про уведомления, здесь про
   *  сам канал. ACTIVE — бот пишет · BLOCKED — человек заблокировал бота · DISABLED — отвязал
   *  сам · null — никогда не подключал. */
  tg: 'ACTIVE' | 'BLOCKED' | 'DISABLED' | null
}

/** Охват бота. Три числа врозь, а не «сколько привязок»: заблокированная привязка из базы не
 *  исчезает, и суммарный счётчик показывал бы охват, которого нет. */
export interface AdminTelegramStats {
  /** Живые люди: посевные и удалённые из знаменателя исключены. */
  users_total: number
  active: number
  blocked: number
  disabled: number
}

export interface AdminUserItemRow {
  id: number
  title: string | null
  status: ItemStatus
  price_points: number | null
  photos: string[]
  created_at: string
  activated_at: string | null
}

export interface AdminUserDetail extends AdminUserListItem {
  bio: string | null
  points: number
  points_held: number
  points_committed: number
  deals_live: number
  deals_disputed: number
  consent_given_at: string | null
  geo_consent: boolean
  trans_border_consent: boolean
  telegram_consent: boolean
  acq_source: string | null
  acq_campaign: string | null
  rating_penalty: number
  items: AdminUserItemRow[]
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
  neuro_pass_rub_est: number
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
  is_seed: boolean
  deleted: boolean
  sms_count: number
  items: number
  neuro_passes: number
  tryons: number
  look_calls: number
  packshots: number
  deals_period: number
  mandatory_rub: number
  neuro_rub: number
  fashn_rub: number
  total_rub: number
  revenue_rub: number
  net_rub: number
  neuro_exact: boolean
}

export interface MoneyOut {
  rates: MoneyRates
  users_total: number
  page: number
  limit: number
  spend_total_rub: number
  mandatory_total_rub: number
  neuro_total_rub: number
  fashn_total_rub: number
  revenue_total_rub: number
  net_total_rub: number
  neuro_exact_share: number
  deals_period: number
  deals_total: number
  days: number
  cost_per_deal_rub: number
  excluded_by_phone: number
  features: MoneyFeature[]
  max_per_user_lifetime_rub: number
  max_per_user_daily_rub: number
  infra_monthly_rub: number
  infra_per_active_user_rub: number
  active_users_30d: number
  avg_per_user_rub: number
  median_per_user_rub: number
  rows: MoneyUserRow[]
}
