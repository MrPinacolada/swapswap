// D-55 PR-L1: касса на лендинге (/pay). Зеркалит Pydantic-контракт бэка (schemas/billing.py,
// schemas/billing_site.py) — backend авторитетен.
//
// Волна 6 (`24-wave6-spec.md` 4.4, security M-6): вход на странице оплаты — свой токен `pay` на
// 15 минут, он открывает только кассу этого аккаунта. Живёт ТОЛЬКО в памяти страницы, не в
// sessionStorage: Метрика и VK-пиксель на сайте работают, но прочитать им нечего. Перезагрузка
// страницы — код заново (решение владельца 4.8).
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

/** Доступ на 30 дней: цена и «что входит» — только с сервера (3.1). */
export interface PeriodProduct {
  key: 'basic_30' | 'pro_30'
  plan: 'basic' | 'pro'
  days: number
  price_rub: number
  includes: string[]
}

export interface BillingConfig {
  enabled: boolean
  products: BillingProduct[]
  balance: number
  look_balance: number
  periods?: PeriodProduct[]
}

/** Публичная витрина цен (без авторизации) — источник прайса для /pricing и для /pay
 * до входа. Цены живут в конфиге бэка: дублировать их в вёрстке нельзя, иначе страница
 * для ЮKassa разъедется с тем, что реально спишется. */
export interface BillingCatalog {
  enabled: boolean
  products: BillingProduct[]
  free_tryon_credits: number
  free_look_credits: number
  periods?: PeriodProduct[]
}

export function billingCatalog(): Promise<BillingCatalog> {
  return call('/billing/products')
}

// Токен оплаты — в памяти модуля (M-6). Прежний ключ sessionStorage подчищаем, если остался.
let payToken: string | null = null
try {
  sessionStorage.removeItem('swap_pay_token')
} catch {
  /* приватный режим — хранилища нет, и ладно */
}

export function getPayToken(): string | null {
  return payToken
}
export function setPayToken(token: string): void {
  payToken = token
}
export function clearPayToken(): void {
  payToken = null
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

export interface SiteCodeOut {
  resend_in: number
  channel: 'telegram' | 'voice' | 'flashcall' | 'dev'
  dev_code: string | null
}

/** Подтверждение аккаунта перед оплатой (ux, гейт 12): имя, маска номера, доступ. */
export interface SiteAccount {
  name: string | null
  phone_mask: string
  plan: 'free' | 'basic' | 'pro'
  period_end: string | null
  next_plan: 'basic' | 'pro' | null
  next_starts_at: string | null
  next_period_end: string | null
  can_buy_ahead: boolean
  tryon_balance: number
}

/** Код в привязанный Telegram или звонком. Ответ одинаковый, есть у номера бот или нет (4.8). */
export function siteCode(phone: string, via: 'telegram' | 'call'): Promise<SiteCodeOut> {
  return call('/billing/site/code', { method: 'POST', body: JSON.stringify({ phone, via }) })
}

/** Код → токен оплаты и аккаунт. Аккаунт не создаётся: нет его — 409 site_account_required. */
export function siteSession(
  phone: string,
  code: string,
): Promise<{ pay_token: string; account: SiteAccount }> {
  return call('/billing/site/session', { method: 'POST', body: JSON.stringify({ phone, code }) })
}

export function siteMe(token: string): Promise<SiteAccount> {
  return call('/billing/site/me', {}, token)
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
