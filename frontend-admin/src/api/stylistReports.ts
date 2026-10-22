import { api } from './client'

/** Волна 4, Нить (`18-wave4-spec.md` 5.3). Зеркало `AdminStylistReport*` в `schemas/stylist.py`. */
export type StylistReportReason = 'body_health' | 'offensive' | 'wrong' | 'ads' | 'other'
export type StylistReportStatus = 'new' | 'reviewed' | 'actioned'

/** Образ ответа словами: состав или строка «где взять». Без id вещей и товаров. */
export type StylistReportLook =
  | { members: { word: string | null; role: string | null }[] }
  | { shop_line: string | null }

export interface StylistReportItem {
  id: number
  created_at: string
  /** `null` — аккаунт удалён, жалоба живёт свой срок без человека. */
  user_id: number | null
  reason: StylistReportReason
  comment: string | null
  question_text: string | null
  answer_text: string | null
  answer_looks: StylistReportLook[]
  model: string | null
  prompt_v: string | null
  status: StylistReportStatus
  reviewed_by: number | null
  reviewed_at: string | null
  note: string | null
}

export interface StylistReportList {
  items: StylistReportItem[]
  total: number
}

/** Очередь жалоб: новые — старые сверху, разобранные — свежие сверху. Просмотр пишется в журнал. */
export function listStylistReports(
  status: StylistReportStatus,
  page: number,
  limit: number,
): Promise<StylistReportList> {
  return api<StylistReportList>(`/admin/stylist-reports?status=${status}&page=${page}&limit=${limit}`)
}

export function resolveStylistReport(
  id: number,
  status: Exclude<StylistReportStatus, 'new'>,
  note: string | null,
): Promise<StylistReportItem> {
  return api<StylistReportItem>(`/admin/stylist-reports/${id}/resolve`, {
    method: 'POST',
    body: JSON.stringify({ status, note }),
  })
}
