// API base for the SWAP backend. Read from Vite env so prod/staging can point
// at the real host; dev defaults to the local backend. The landing only ever
// calls public, unauthenticated legal endpoints (no PD, no auth header).
export const API_BASE: string =
  (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/+$/, '') ??
  'http://localhost:8000'

export interface LegalDocument {
  slug: string
  title: string
  version: string
  body: string
}

/** GET {API_BASE}/legal/documents/{slug} → full document (body is Markdown). */
export async function fetchLegalDocument(
  slug: string,
  signal?: AbortSignal,
): Promise<LegalDocument> {
  const res = await fetch(`${API_BASE}/legal/documents/${encodeURIComponent(slug)}`, {
    headers: { Accept: 'application/json' },
    signal,
  })
  if (!res.ok) {
    throw new Error(`Не удалось загрузить документ (${res.status})`)
  }
  return (await res.json()) as LegalDocument
}

/** Ошибка бэка в едином конверте {error, message, status_code} — форма зеркалит его. */
export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

export type PickupItemsEstimate = 'UP_TO_5' | 'FROM_6_TO_15' | 'MORE_THAN_15'

export interface PickupRequestIn {
  contact_name: string
  phone: string
  city: string
  district?: string
  items_estimate: PickupItemsEstimate
  comment?: string
  /** Токен SmartCaptcha; пусто, если виджет не смонтирован. */
  captcha_token?: string
  /** Виджет не загрузился (домен режется, сети нет, ключ не задан) — сервер ужесточает квоту. */
  captcha_unavailable: boolean
  /** Honeypot: человек это поле не видит и не заполняет. */
  hp_website: string
  /** Миллисекунды с открытия формы — человек не заполняет её за три секунды. */
  form_open_ms: number
  /**
   * ClientID счётчика Метрики (D-84). По нему сервер выгружает конверсию сам — клиентская цель
   * не уходит у людей с блокировщиками, а Директ на оплате за конверсии откручивает ровно пока
   * их видит. Необязателен: счётчик мог быть заблокирован или не успеть ответить.
   */
  ym_client_id?: string
  /**
   * Метки визита из моста `swap.utm` (P2, code-fixes.md §2.4). Заявка - вторая конверсия после
   * скачивания, и без них платный трафик виден на клике и невидим на лиде: посчитать цену заявки
   * по каналу нечем. Все поля опциональны, отсутствие меток лид не блокирует.
   */
  utm_source?: string
  utm_medium?: string
  utm_campaign?: string
  utm_content?: string
  utm_term?: string
  click_id?: string
  click_id_kind?: string
}

/**
 * POST {API_BASE}/pickup-requests — заявка «приедем и заберём вещи».
 *
 * Первый на лендинге запрос, который что-то СОЗДАЁТ (до сих пор были только GET за юр-доками),
 * поэтому здесь и появляется разбор конверта ошибок: форме нужно различать «капча не прошла»
 * (можно перепройти) и «слишком часто» (надо подождать).
 */
export async function submitPickupRequest(
  body: PickupRequestIn,
  signal?: AbortSignal,
): Promise<{ ticket: string }> {
  const res = await fetch(`${API_BASE}/pickup-requests`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok) {
    let code = 'request_failed'
    let message = 'Не получилось отправить заявку.'
    try {
      const data = (await res.json()) as { error?: string; message?: string }
      if (data.error) code = data.error
      if (data.message) message = data.message
    } catch {
      /* тело не JSON (502 от прокси, обрыв) — оставляем дефолтную копию */
    }
    throw new ApiError(code, message, res.status)
  }
  const data = (await res.json()) as { ticket?: string }
  return { ticket: data.ticket ?? '' }
}

// ── Реферальная ссылка (D-132, docs/architecture/referral-spec.md) ────────────────────────────

/**
 * GET {API_BASE}/referrals/resolve/{token} — жива ли ссылка.
 *
 * Ответ намеренно бедный: `{ valid }` и всё. Имени пригласившей бэк НЕ отдаёт (§3 спеки) —
 * страница публичная, ссылку пересылают и скриншотят, и имя стало бы утечкой третьему лицу.
 * На несуществующий токен бэк тоже отвечает 200 `{ valid: false }`, а не 404.
 */
export async function resolveReferral(
  token: string,
  signal?: AbortSignal,
): Promise<{ valid: boolean }> {
  const res = await fetch(`${API_BASE}/referrals/resolve/${encodeURIComponent(token)}`, {
    headers: { Accept: 'application/json' },
    signal,
  })
  if (!res.ok) throw new ApiError('resolve_failed', 'Не удалось проверить ссылку', res.status)
  const data = (await res.json()) as { valid?: unknown }
  return { valid: data.valid === true }
}

/** POST-тело `/referrals/claim-phone`. Поля — дословно §3 спеки, ни больше ни меньше:
 *  контракт пишется параллельно на бэке, и лишнее поле здесь — это 422 у всех сразу. */
export interface ReferralClaimIn {
  token: string
  phone: string
  /** Honeypot: поле скрыто, человек его не видит и не заполняет. */
  hp: string
  /** Токен SmartCaptcha; пусто/undefined, если виджет не смонтировался. */
  captcha_token?: string
}

/**
 * POST {API_BASE}/referrals/claim-phone — «запомни этот номер за этой ссылкой».
 *
 * Сырой номер на бэке не сохраняется: он превращается в HMAC и живёт 30 дней (§2 спеки).
 * Ответ ОДИНАКОВЫЙ независимо от исхода (номер уже зарегистрирован / самоприглашение / всё ок) —
 * иначе форма превращается в оракул «этот номер есть в SWAP». Поэтому здесь не на что смотреть,
 * кроме HTTP-статуса: успех — значит дальше в магазин.
 */
export async function claimReferralPhone(
  body: ReferralClaimIn,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_BASE}/referrals/claim-phone`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok) {
    let code = 'request_failed'
    let message = 'Не получилось отправить номер.'
    try {
      const data = (await res.json()) as { error?: string; message?: string }
      if (data.error) code = data.error
      if (data.message) message = data.message
    } catch {
      /* тело не JSON (502 от прокси, обрыв) — оставляем дефолтную копию */
    }
    throw new ApiError(code, message, res.status)
  }
}
