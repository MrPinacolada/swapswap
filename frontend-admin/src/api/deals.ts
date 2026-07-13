import { api } from './client'
import type { AdminDealDetail, AdminDealListItem, DealStatus } from '../types'

export function listDeals(status: DealStatus = 'DISPUTED'): Promise<AdminDealListItem[]> {
  return api<AdminDealListItem[]>(`/admin/deals?status=${status}&limit=50`)
}

export function getDeal(dealId: number): Promise<AdminDealDetail> {
  return api<AdminDealDetail>(`/admin/deals/${dealId}`)
}

/** Resolve a dispute: `giver` settles (item handed over), `receiver` refunds + penalizes the giver. */
export function resolveDeal(dealId: number, outcome: 'giver' | 'receiver'): Promise<unknown> {
  return api(`/admin/deals/${dealId}/resolve?outcome=${outcome}`, { method: 'POST' })
}
