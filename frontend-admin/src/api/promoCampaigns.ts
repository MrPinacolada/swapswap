// D-166: промокоды для листовок. Всё только владелец (SuperAdmin); бэк отвечает 403 остальным.
// Полный код — в ответе создания и в `revealPromoCampaignCode` (каждый вызов — строка аудита),
// поэтому показ только по явному нажатию, без предзагрузки.

import { api } from './client'
import type {
  AdminPromoCampaignCreated,
  AdminPromoCampaignCreateIn,
  AdminPromoCampaignListOut,
  AdminPromoCampaignRedemptionList,
  AdminPromoCampaignRow,
  PromoCampaignStatus,
} from '../types'

export type PromoCampaignFilter = PromoCampaignStatus | 'all'

export function listPromoCampaigns(
  q: { status?: PromoCampaignFilter; page?: number; limit?: number } = {},
): Promise<AdminPromoCampaignListOut> {
  const p = new URLSearchParams()
  if (q.status) p.set('status', q.status)
  if (q.page) p.set('page', String(q.page))
  if (q.limit) p.set('limit', String(q.limit))
  const qs = p.toString()
  return api<AdminPromoCampaignListOut>(`/admin/promo-campaigns${qs ? `?${qs}` : ''}`)
}

export function createPromoCampaign(body: AdminPromoCampaignCreateIn): Promise<AdminPromoCampaignCreated> {
  return api<AdminPromoCampaignCreated>('/admin/promo-campaigns', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

/** Полный код для допечатки. Не кэшировать: каждый показ должен дойти до журнала. */
export function revealPromoCampaignCode(id: number): Promise<{ code: string }> {
  return api<{ code: string }>(`/admin/promo-campaigns/${id}/reveal-code`, { method: 'POST' })
}

/** Останавливает будущие погашения, прошлые остаются. Повтор — тихий. */
export function revokePromoCampaign(id: number): Promise<AdminPromoCampaignRow> {
  return api<AdminPromoCampaignRow>(`/admin/promo-campaigns/${id}/revoke`, { method: 'POST' })
}

export function listPromoCampaignRedemptions(
  id: number,
  q: { page?: number; limit?: number } = {},
): Promise<AdminPromoCampaignRedemptionList> {
  const p = new URLSearchParams()
  if (q.page) p.set('page', String(q.page))
  if (q.limit) p.set('limit', String(q.limit))
  const qs = p.toString()
  return api<AdminPromoCampaignRedemptionList>(`/admin/promo-campaigns/${id}/redemptions${qs ? `?${qs}` : ''}`)
}
