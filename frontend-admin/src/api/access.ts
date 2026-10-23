import { api } from './client'
import type { AccessMoney, AdminAccess, AdminCompIn, AdminPeriod, AdminRefundQuote } from '../types'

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
