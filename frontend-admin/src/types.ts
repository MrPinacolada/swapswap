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

/** Все окна «7 дней» здесь — 7 скользящих московских дней, включая сегодня (D−6…D); люди только
 *  те, кто в счёте (`activity.counted_where`, шаг 3а аналитики v2). */
export interface AnalyticsSummary {
  tz: string
  dau_today: number
  dau_yesterday: number
  wau_7d: number
  dau_series: AnalyticsDayCount[]
  /** Только Даром (до шага 3а были «все свайпы», а по факту тоже только Даром). */
  swipes_7d_take: number
  swipes_7d_skip: number
  /** Shop вместе с Kids: в журнале решений Shop разбивки по лентам нет. */
  shop_swipes_7d_heart: number
  shop_swipes_7d_skip: number
  deals_7d_requested: number
  deals_7d_accepted: number
  deals_7d_completed: number
  items_7d_uploaded: number
  liquidity_14d_activated: number
  liquidity_14d_handed_over_72h: number
  liquidity_14d_pct: number | null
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
  items: FunnelStage[]
  deals: FunnelStage[]
  deals_attrition: FunnelStage[]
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
  /** Пэкшот — кредитов по режиму (fast 1 · balanced 2 · quality 3), ставка отдельная. */
  packshot_credits: number
  packshot_rub: number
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
  items_uploaded: number
  variable_spend_rub: number
  infra_monthly_rub: number
  ads_spend_rub: number
  fashn_call_rub: number
  sms_rub: number
  neuro_pass_rub_est: number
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
  /** Волна 7 (4.2): Даром выключен — CRM прячет его разделы. Старый бэк поля не шлёт = включён. */
  darom_enabled?: boolean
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

/** D-151, владелец 24.09: промокоды на баллы. Контракт — backend admin promo-codes.
 *  Полный `code` приходит ТОЛЬКО в ответе создания; в списке — лишь `last4`. */
export type PromoCodeStatus = 'active' | 'redeemed' | 'revoked' | 'expired'

export interface AdminPromoCodeCreated {
  id: number
  code: string
  last4: string
  points: number
  expires_at: string | null
  created_at: string
}

export interface AdminPromoCodeRow {
  id: number
  last4: string
  points: number
  status: PromoCodeStatus
  created_at: string
  created_by_name: string | null
  expires_at: string | null
  redeemed_at: string | null
  redeemed_by_id: number | null
  redeemed_by_name: string | null
  revoked_at: string | null
}

export interface AdminPromoCodeListOut {
  items: AdminPromoCodeRow[]
  total: number
  today_emitted: number
  daily_cap: number
  enabled: boolean
}

/** D-166, владелец 29.09: промокоды для листовок — один код на многих, каждому один раз.
 *  Контракт — backend admin promo-campaigns. Полный `code` — в ответе создания и в ручке показа
 *  (каждый показ пишется в аудит); в списке — лишь `last4`. */
export type PromoCampaignStatus = 'active' | 'exhausted' | 'expired' | 'revoked'

export interface AdminPromoCampaignCreateIn {
  label: string
  points: number
  expires_in_days: number
  max_redemptions: number
  daily_max_redemptions: number
}

export interface AdminPromoCampaignCreated {
  id: number
  code: string
  last4: string
  label: string
  points: number
  expires_at: string
  max_redemptions: number
  daily_max_redemptions: number
  created_at: string
}

export interface AdminPromoCampaignRow {
  id: number
  label: string
  last4: string
  points: number
  status: PromoCampaignStatus
  created_at: string
  created_by_name: string | null
  expires_at: string
  max_redemptions: number
  daily_max_redemptions: number
  redemptions_count: number
  today_redemptions: number
  emitted_points: number
  revoked_at: string | null
}

export interface AdminPromoCampaignListOut {
  items: AdminPromoCampaignRow[]
  total: number
  today_emitted: number
  daily_cap: number
  enabled: boolean
}

export interface AdminPromoCampaignRedemption {
  user_id: number | null
  user_name: string | null
  points: number
  created_at: string
}

export interface AdminPromoCampaignRedemptionList {
  items: AdminPromoCampaignRedemption[]
  total: number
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
