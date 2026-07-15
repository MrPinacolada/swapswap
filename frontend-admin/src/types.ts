// Mirrors the backend Pydantic schemas (backend is the source of truth). Keep in sync in-PR.

export type EventStatus = 'DRAFT' | 'PUBLISHED' | 'ENDED' | 'CANCELLED'

export interface EventAdminRead {
  id: number
  title: string
  description: string | null
  city: string
  address: string
  lat: number
  lon: number
  starts_at: string
  ends_at: string
  cover_image_url: string | null
  status: EventStatus
  published_at: string | null
  cancelled_at: string | null
  created_by: number | null
  created_at: string
  updated_at: string
}

export type ItemCondition = 'NEW' | 'LIKE_NEW' | 'GOOD' | 'FAIR'

export interface ModerationQueueItem {
  id: number
  title: string
  category_id: number
  photos: string[]
  declared_condition: ItemCondition | null
  confidence_category: number | null
  confidence_condition: number | null
  moderation_meta: Record<string, unknown> | null
  resubmit_count: number
  created_at: string
}

export interface ItemModerationActionResult {
  id: number
  status: string
  price_points?: number | null
  rejected_reason?: string | null
}

// D-44 category catalog (subset the CRM needs — the approve-time category corrector, QS-L22).
export interface CategoryGroup {
  key: string
  name: string
}

export interface CategoryOption {
  id: number
  name: string
  group_key: string
}

export interface CategoryCatalog {
  groups: CategoryGroup[]
  categories: CategoryOption[]
}

export type RejectionReason = 'prohibited' | 'photo_unclear' | 'wrong_category'

export type DealStatus =
  | 'REQUESTED'
  | 'AGREED'
  | 'GIVER_CONFIRMED'
  | 'DISPUTED'
  | 'COMPLETED'
  | 'CANCELLED'

export interface DealParticipant {
  id: number
  name: string | null
}

export interface AdminDealListItem {
  deal_id: number
  item_id: number
  item_title: string
  item_photo_url: string | null
  giver: DealParticipant
  receiver: DealParticipant
  status: DealStatus
  disputed_at: string | null
  created_at: string
  // D-59: пост-спор авто-закрытой сделки (вкладка «Пост-споры»)
  settled_by: string | null
  post_dispute_opened_at: string | null
  post_dispute_reason: string | null
  post_dispute_resolved_at: string | null
  post_dispute_outcome: string | null
}

export interface ChatMessage {
  id: number
  sender_id: number | null
  text: string
  created_at: string
}

export interface AdminDealDetail extends AdminDealListItem {
  messages: ChatMessage[]
}
