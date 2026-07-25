import { api } from './client'
import type { AdminFeedbackItem, FeedbackKind, FeedbackStatus } from '../types'

/** D-72: очередь обратной связи. Без status → открытые (NEW+SEEN); newest-first. */
export function listFeedback(
  opts: { status?: FeedbackStatus; kind?: FeedbackKind } = {},
): Promise<AdminFeedbackItem[]> {
  const p = new URLSearchParams({ limit: '50' })
  if (opts.status) p.set('status', opts.status)
  if (opts.kind) p.set('kind', opts.kind)
  return api<AdminFeedbackItem[]>(`/admin/feedback?${p.toString()}`)
}

/** D-72: двигаем статус ВПЕРЁД (NEW → SEEN → DONE); назад/повтор → 409 invalid_transition. */
export function setFeedbackStatus(id: number, status: FeedbackStatus): Promise<unknown> {
  return api(`/admin/feedback/${id}/status`, {
    method: 'POST',
    body: JSON.stringify({ status }),
  })
}
