import { api } from './client'
import type { AdminUserReportItem, UserReportResolution } from '../types'

/** D-63: очередь жалоб на пользователей (открытые по умолчанию; сортировка — больше уникальных
 * репортёров на цель выше, потом новизна). */
export function listUserReports(resolved = false): Promise<AdminUserReportItem[]> {
  return api<AdminUserReportItem[]>(`/admin/user-reports?resolved=${resolved}&limit=50`)
}

/** D-63: вердикт по жалобе. BANNED = D-22 temp-ban (banned_until = now + fraud_ban_days, 30д);
 * повтор по уже решённой → 409 already_resolved. */
export function resolveUserReport(
  reportId: number,
  resolution: UserReportResolution,
): Promise<unknown> {
  return api(`/admin/user-reports/${reportId}/resolve`, {
    method: 'POST',
    body: JSON.stringify({ resolution }),
  })
}
