import { api } from './client'

/** Волна 5, жалобы на коллаж мудборда (`21-wave5-spec.md` 9.4). Зеркало `AdminMoodReport*` в `schemas/style.py`. */
export type MoodReportReason = 'not_me' | 'indecent' | 'someone_else' | 'other'
export type MoodReportStatus = 'new' | 'reviewed' | 'actioned'

export interface MoodReportItem {
  id: number
  created_at: string
  build_id: number
  reason: MoodReportReason
  comment: string | null
  /** Подписанная ссылка на 10 минут; `null` — объекта нет или картинка скрыта. */
  image_url: string | null
  /** На коллаже её лицо, а смотрит не супер-админ: ссылку бэк не отдаёт (владелец 23.10). */
  image_hidden: boolean
  face_used: boolean
  model: string | null
  status: MoodReportStatus
  reviewed_at: string | null
  note: string | null
}

export interface MoodReportList {
  items: MoodReportItem[]
  total: number
}

/** Очередь жалоб: новые — старые сверху, разобранные — свежие сверху. Просмотр пишется в журнал. */
export function listMoodReports(status: MoodReportStatus, page: number, limit: number): Promise<MoodReportList> {
  return api<MoodReportList>(`/admin/mood-reports?status=${status}&page=${page}&limit=${limit}`)
}

export function resolveMoodReport(
  id: number,
  status: Exclude<MoodReportStatus, 'new'>,
  note: string | null,
): Promise<MoodReportItem> {
  return api<MoodReportItem>(`/admin/mood-reports/${id}/resolve`, {
    method: 'POST',
    body: JSON.stringify({ status, note }),
  })
}
