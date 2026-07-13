import { api } from './client'
import type {
  CategoryCatalog,
  ItemCondition,
  ItemModerationActionResult,
  ModerationQueueItem,
  RejectionReason,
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
