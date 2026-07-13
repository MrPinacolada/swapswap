import { api } from './client'
import type {
  ItemCondition,
  ItemModerationActionResult,
  ModerationQueueItem,
  RejectionReason,
} from '../types'

export function moderationQueue(page = 1): Promise<ModerationQueueItem[]> {
  return api<ModerationQueueItem[]>(`/admin/moderation/queue?page=${page}&limit=30`)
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
