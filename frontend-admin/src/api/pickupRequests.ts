import { api } from './client'
import type { AdminPickupRequestItem, PickupRequestStatus } from '../types'

/** D-78: очередь заявок на вывоз «Заберём и выложим сами». Без status → открытые
 * (NEW+CONTACTED+SCHEDULED); newest-first. Город — свободный текст, сравнение на бэке
 * регистронезависимое. */
export function listPickupRequests(
  opts: { status?: PickupRequestStatus; city?: string } = {},
): Promise<AdminPickupRequestItem[]> {
  const p = new URLSearchParams({ limit: '50' })
  if (opts.status) p.set('status', opts.status)
  if (opts.city) p.set('city', opts.city)
  return api<AdminPickupRequestItem[]>(`/admin/pickup-requests?${p.toString()}`)
}

/** D-78: маршрут только вперёд (NEW → CONTACTED → SCHEDULED → COMPLETED) либо DECLINED из
 * любого нетерминального. Назад и повтор → 409 invalid_transition, DECLINED без причины → 422. */
export function setPickupRequestStatus(
  id: number,
  status: PickupRequestStatus,
  extra: { decline_reason?: string; scheduled_for?: string } = {},
): Promise<unknown> {
  return api(`/admin/pickup-requests/${id}/status`, {
    method: 'POST',
    body: JSON.stringify({ status, ...extra }),
  })
}
