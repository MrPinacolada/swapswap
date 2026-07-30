// D-55 PR-L1: касса на лендинге (/pay). Зеркалит Pydantic-контракт бэка (schemas/billing.py,
// schemas/auth.py) — backend авторитетен. Токен живёт в sessionStorage только на время оплаты
// (access TTL 30 мин); refresh-флоу лендингу не нужен.
import { API_BASE } from './api'

export interface ApiError {
  error: string
  message: string
  status_code: number
}

export interface RequestCodeOut {
  resend_in: number
  dev_code: string | null
  channel?: string
}

export interface TokenOut {
  access_token: string
  refresh_token: string
  is_new_user: boolean
  consent_required: boolean
  reactivation_required?: boolean
}

export interface BillingProduct {
  key: string
  credits: number
  price_rub: number
  /** Кошельки независимы: tryon — одиночные примерки, look — примерки образа (гардероб). */
  wallet: 'tryon' | 'look'
}

export interface BillingConfig {
  enabled: boolean
  products: BillingProduct[]
  balance: number
  look_balance: number
}

/** Публичная витрина цен (без авторизации) — источник прайса для /pricing и для /pay
 * до входа. Цены живут в конфиге бэка: дублировать их в вёрстке нельзя, иначе страница
 * для ЮKassa разъедется с тем, что реально спишется. */
export interface BillingCatalog {
  enabled: boolean
  products: BillingProduct[]
  free_tryon_credits: number
  free_look_credits: number
}

export function billingCatalog(): Promise<BillingCatalog> {
  return call('/billing/products')
}

const TOKEN_KEY = 'swap_pay_token'

export function getPayToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY)
}
export function setPayToken(token: string): void {
  sessionStorage.setItem(TOKEN_KEY, token)
}
export function clearPayToken(): void {
  sessionStorage.removeItem(TOKEN_KEY)
}

/** POST/GET с единым конвертом ошибок бэка ({error, message}). */
async function call<T>(
  path: string,
  init: RequestInit = {},
  token?: string | null,
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...(init.body ? { 'Content-Type': 'application/json' } : {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  }
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers })
  const body = (await res.json().catch(() => null)) as unknown
  if (!res.ok) {
    const err = (body ?? {}) as Partial<ApiError>
    throw Object.assign(new Error(err.message ?? `Ошибка ${res.status}`), {
      code: err.error ?? 'http_error',
      status: res.status,
    })
  }
  return body as T
}

export function requestCode(phone: string): Promise<RequestCodeOut> {
  return call('/auth/request-code', { method: 'POST', body: JSON.stringify({ phone }) })
}

export function verifyCode(phone: string, code: string): Promise<TokenOut> {
  return call('/auth/verify', { method: 'POST', body: JSON.stringify({ phone, code }) })
}

export function billingConfig(token: string): Promise<BillingConfig> {
  return call('/billing/config', {}, token)
}

export function billingBalance(
  token: string,
): Promise<{ balance: number; look_balance: number }> {
  return call('/billing/balance', {}, token)
}

export function createPayment(
  token: string,
  productKey: string,
): Promise<{ payment_id: string; confirmation_url: string }> {
  return call(
    '/billing/payments',
    { method: 'POST', body: JSON.stringify({ product_key: productKey, channel: 'landing' }) },
    token,
  )
}
