import { api } from './client'
import type { AdminDealDetail, AdminDealListItem, DealStatus } from '../types'

export function listDeals(status: DealStatus = 'DISPUTED'): Promise<AdminDealListItem[]> {
  return api<AdminDealListItem[]>(`/admin/deals?status=${status}&limit=50`)
}

/** D-59: открытые пост-споры (авто-закрытые сделки, где получатель заявил «вещь не получена»). */
export function listPostDisputes(): Promise<AdminDealListItem[]> {
  return api<AdminDealListItem[]>('/admin/deals?post_disputed=true&limit=50')
}

export function getDeal(dealId: number): Promise<AdminDealDetail> {
  return api<AdminDealDetail>(`/admin/deals/${dealId}`)
}

/** D-59: вердикт по пост-спору. `REJECTED` — только штамп; `FRAUD_CONFIRMED` — списание
 * обманщику (до нуля) + возврат получателю + штраф/бан. Сделка остаётся COMPLETED. */
export function resolvePostDispute(
  dealId: number,
  outcome: 'REJECTED' | 'FRAUD_CONFIRMED',
): Promise<unknown> {
  return api(`/admin/deals/${dealId}/post-dispute/resolve?outcome=${outcome}`, { method: 'POST' })
}

/** Resolve a dispute: `giver` settles (item handed over), `receiver` refunds + penalizes the giver. */
export function resolveDeal(dealId: number, outcome: 'giver' | 'receiver'): Promise<unknown> {
  return api(`/admin/deals/${dealId}/resolve?outcome=${outcome}`, { method: 'POST' })
}
