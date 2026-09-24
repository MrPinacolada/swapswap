// D-151: промокоды на баллы. Всё — список, создание, отзыв — только владелец (SuperAdmin); бэк
// отвечает 403 остальным, поэтому ссылка в меню видна только владельцу. Полный код приходит
// один раз — в ответе create.

import { api } from './client'
import type { AdminPromoCodeCreated, AdminPromoCodeListOut, AdminPromoCodeRow, PromoCodeStatus } from '../types'

export type PromoCodeFilter = PromoCodeStatus | 'all'

export function listPromoCodes(q: { status?: PromoCodeFilter; page?: number; limit?: number } = {}): Promise<AdminPromoCodeListOut> {
  const p = new URLSearchParams()
  if (q.status) p.set('status', q.status)
  if (q.page) p.set('page', String(q.page))
  if (q.limit) p.set('limit', String(q.limit))
  const qs = p.toString()
  return api<AdminPromoCodeListOut>(`/admin/promo-codes${qs ? `?${qs}` : ''}`)
}

export function createPromoCode(points: number): Promise<AdminPromoCodeCreated> {
  return api<AdminPromoCodeCreated>('/admin/promo-codes', {
    method: 'POST',
    body: JSON.stringify({ points }),
  })
}

/** 409 — код уже погашен. */
export function revokePromoCode(id: number): Promise<AdminPromoCodeRow> {
  return api<AdminPromoCodeRow>(`/admin/promo-codes/${id}/revoke`, { method: 'POST' })
}
