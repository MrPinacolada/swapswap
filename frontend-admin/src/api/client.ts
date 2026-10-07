// Thin fetch wrapper: base URL, bearer token, unified `{error,message,status_code}` envelope.
// The token is injected by the auth store (setToken) to avoid a client↔store import cycle.

const BASE = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000'

let token: string | null = null
export function setToken(t: string | null): void {
  token = t
}

let onUnauthorized: (() => void) | null = null
export function setUnauthorizedHandler(h: (() => void) | null): void {
  onUnauthorized = h
}

/** 403 `passkey_enrollment_required` на любом сессионном запросе (15 M8): именная учётка без
 *  ключа попала в разделы (например, `me` не загрузился из-за сети, гард пропустил). Бэк
 *  режет всё, кроме регистрации ключа — клиент должен увести туда же, а не показывать панель,
 *  где каждый блок в ошибке. Код ошибки — `deps.py` (ENROLL_ALLOWLIST). */
const ENROLL_REQUIRED = 'passkey_enrollment_required'
let onEnrollRequired: (() => void) | null = null
export function setEnrollRequiredHandler(h: (() => void) | null): void {
  onEnrollRequired = h
}

export class ApiError extends Error {
  readonly code: string
  readonly status: number
  /** Необязательное `details` общего формата ошибок (CLAUDE.md §12): поля 422 и т.п. */
  readonly details: unknown
  constructor(code: string, message: string, status: number, details?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.details = details
  }
}

async function parse(res: Response): Promise<unknown> {
  const text = await res.text()
  return text ? JSON.parse(text) : null
}

function fail(data: unknown, res: Response, silent401 = false): never {
  const e = (data ?? {}) as { error?: string; message?: string; details?: unknown }
  // `silent401` = запрос шёл не сессией (bearer / noAuth): чужую сессию не трогаем ни по 401,
  // ни по 403.
  if (res.status === 401 && !silent401) onUnauthorized?.()
  if (res.status === 403 && !silent401 && e.error === ENROLL_REQUIRED) onEnrollRequired?.()
  throw new ApiError(e.error ?? 'http_error', e.message ?? res.statusText, res.status, e.details)
}

function authHeaders(base: Record<string, string> = {}): Record<string, string> {
  return token ? { ...base, Authorization: `Bearer ${token}` } : base
}

/** `bearer` — явный токен вместо сессионного (D-87: промежуточный токен второго фактора).
 *  Заодно глушит глобальный обработчик 401: на шаге проверки ключа сессии ещё нет, а дефолтный
 *  обработчик дёрнул бы auth.logout() и вычистил localStorage — то есть выкинул бы человека
 *  из соседней вкладки CRM из-за протухшего промежуточного токена в этой.
 *
 *  `noAuth` — запрос БЕЗ сессии вообще (R-48: страница инвайта не пользуется сессией админки,
 *  даже если та открыта в соседней вкладке). Тоже глушит обработчик 401: чужая сессия не должна
 *  погибнуть из-за невалидной ссылки. */
export async function api<T>(
  path: string,
  init: RequestInit & { bearer?: string; noAuth?: boolean } = {},
): Promise<T> {
  const { bearer, noAuth, ...rest } = init
  const headers = {
    'Content-Type': 'application/json',
    ...((init.headers as Record<string, string> | undefined) ?? {}),
    ...(bearer ? { Authorization: `Bearer ${bearer}` } : noAuth ? {} : authHeaders()),
  }
  const res = await fetch(`${BASE}${path}`, { ...rest, headers })
  const data = await parse(res)
  if (!res.ok) fail(data, res, bearer != null || noAuth === true)
  return data as T
}

/** Скачать файл под сессией (CSV-экспорт «Денег»). Обычная ссылка `<a href>` тут не работает:
 *  токен живёт в заголовке, а не в куке, и бэк ответил бы 401. Поэтому fetch + blob + временная
 *  ссылка. Возвращает blob; имя файла решает вызывающий. */
export async function apiBlob(path: string): Promise<Blob> {
  const res = await fetch(`${BASE}${path}`, { headers: authHeaders() })
  if (!res.ok) fail(await parse(res).catch(() => null), res)
  return res.blob()
}

/** QS-M10 (B-65): fire-and-forget POST with an EXPLICIT bearer, bypassing the shared 401 handler
 * (used by logout to revoke the token server-side — the store clears the token right after, and we
 * must not re-enter onUnauthorized). Failures are swallowed: logout proceeds regardless. */
export function postBeacon(path: string, bearer: string): void {
  void fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${bearer}` },
  }).catch(() => undefined)
}

/** Multipart (event create/patch with an optional cover File). No Content-Type → the browser sets
 * the multipart boundary itself, so FastAPI sees real Form fields + an UploadFile. */
export async function apiForm<T>(path: string, method: 'POST' | 'PATCH', form: FormData): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { method, headers: authHeaders(), body: form })
  const data = await parse(res)
  if (!res.ok) fail(data, res)
  return data as T
}
