import { api } from './client'
import type {
  AccessMoney,
  AdminAccess,
  AdminCompIn,
  AdminConsentRow,
  AdminPeriod,
  AdminRefundQuote,
  BudgetsMoney,
  PurchaseKind,
  Purchases,
} from '../types'

/** Волна 6 (`24-wave6-spec.md` шаг 5): доступ на 30 дней в CRM. Суммы — только супер-админу. */
export function getUserAccess(userId: number): Promise<AdminAccess> {
  return api<AdminAccess>(`/admin/users/${userId}/access`)
}

/** Ручной период (демо для ревью, компенсация, поддержка). Повтор с тем же обращением — тот же. */
export function grantComp(body: AdminCompIn): Promise<AdminPeriod> {
  return api<AdminPeriod>('/admin/access/comp', { method: 'POST', body: JSON.stringify(body) })
}

/** Отозвать можно только ручной период; оплаченный — возвратом в кабинете ЮKassa. */
export function revokeComp(periodId: number): Promise<void> {
  return api<void>(`/admin/access/${periodId}/revoke`, { method: 'POST' })
}

/** Сумма возврата по формуле 1.6 и номер платежа ЮKassa. Деньги — в кабинете (решение 5.8). */
export function refundQuote(periodId: number): Promise<AdminRefundQuote> {
  return api<AdminRefundQuote>(`/admin/access/${periodId}/refund-quote`)
}

export function getMoneyAccess(month?: string): Promise<AccessMoney> {
  return api<AccessMoney>(`/admin/money/access${month ? `?month=${month}` : ''}`)
}

/** Волна 7 (4.3): расход тарифов против заложенного за месяц — агрегат без ПД. */
export function getMoneyBudgets(month?: string): Promise<BudgetsMoney> {
  return api<BudgetsMoney>(`/admin/money/budgets${month ? `?month=${month}` : ''}`)
}

/** Волна 7 (4.4): журнал согласий человека, новые сверху. Только чтение. */
export function getUserConsents(userId: number): Promise<AdminConsentRow[]> {
  return api<AdminConsentRow[]>(`/admin/users/${userId}/consents`)
}

/** «Деньги» → «Покупки» (владелец 26.10): платежи за пакеты и доступ по людям — супер-админу. */
export function getMoneyPurchases(month: string, kind: PurchaseKind, page = 1): Promise<Purchases> {
  return api<Purchases>(`/admin/money/purchases?month=${month}&kind=${kind}&page=${page}&limit=50`)
}
