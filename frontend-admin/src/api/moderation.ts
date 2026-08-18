import { api } from './client'
import type {
  CategoryCatalog,
  ItemCondition,
  ItemModerationActionResult,
  LiveItemRow,
  ModerationQueueItem,
  RejectionReason,
  TakedownReason,
  TakedownResultOut,
} from '../types'

export function moderationQueue(page = 1): Promise<ModerationQueueItem[]> {
  return api<ModerationQueueItem[]>(`/admin/moderation/queue?page=${page}&limit=30`)
}

// QS-L22 (B-65): the catalog for the approve-time category corrector (public GET, no auth needed).
export function getCategories(): Promise<CategoryCatalog> {
  return api<CategoryCatalog>('/categories')
}

export function approveItem(
  itemId: number,
  condition: ItemCondition,
  categoryId: number,
): Promise<ItemModerationActionResult> {
  return api<ItemModerationActionResult>(`/admin/moderation/items/${itemId}/approve`, {
    method: 'POST',
    body: JSON.stringify({ condition, category_id: categoryId }),
  })
}

export function rejectItem(
  itemId: number,
  reason: RejectionReason,
): Promise<ItemModerationActionResult> {
  return api<ItemModerationActionResult>(`/admin/moderation/items/${itemId}/reject`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  })
}

// ───────────── D-103: вещи, уже опубликованные в ленте ─────────────

/** `takenDown` переключает выборку на уже снятые — очередь обжалований (на разбор 14 дней,
 *  Правила §5.4, а из списка живых вещь уходит в ту же секунду). */
export function liveItems(
  opts: { q?: string; page?: number; takenDown?: boolean } = {},
): Promise<LiveItemRow[]> {
  const p = new URLSearchParams({ page: String(opts.page ?? 1), limit: '30' })
  if (opts.q) p.set('q', opts.q)
  if (opts.takenDown) p.set('taken_down', 'true')
  return api<LiveItemRow[]>(`/admin/moderation/live?${p}`)
}

export function takedownItem(
  itemId: number,
  body: { reason: TakedownReason; reason_text: string; moderator_label?: string },
): Promise<TakedownResultOut> {
  return api<TakedownResultOut>(`/admin/moderation/items/${itemId}/takedown`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function restoreItem(itemId: number): Promise<ItemModerationActionResult> {
  return api<ItemModerationActionResult>(`/admin/moderation/items/${itemId}/restore`, {
    method: 'POST',
  })
}
