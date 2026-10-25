import { api } from './client'
import type { AdminTelegramStats, AdminUserDetail, AdminUserListItem } from '../types'

/** Список людей. Поиск идёт сразу по номеру, имени и id — тем, что человек знает, придя из
 *  поддержки, из жалобы или по памяти. По id совпадение точное, по остальному — подстрока. */
export function listUsers(opts: {
  q?: string
  banned?: boolean
  /** Служебные учётки (CRM, модераторы, номера команды) — по умолчанию спрятаны. */
  staff?: boolean
  /** Только те, до кого бот реально дописывается (ACTIVE + живой chat_id). */
  tg?: boolean
  page?: number
} = {}): Promise<AdminUserListItem[]> {
  const p = new URLSearchParams({ limit: '50', page: String(opts.page ?? 1) })
  if (opts.q) p.set('q', opts.q)
  if (opts.banned) p.set('banned', 'true')
  if (opts.staff) p.set('staff', 'true')
  if (opts.tg) p.set('tg', 'true')
  return api<AdminUserListItem[]>(`/admin/users?${p.toString()}`)
}

/** Сколько людей достижимы через бота. Путь с сегментом `stats/` — иначе «stats» уехал бы в
 *  `/admin/users/{user_id}` и вернул 422. */
export function telegramStats(): Promise<AdminTelegramStats> {
  return api<AdminTelegramStats>('/admin/users/stats/telegram')
}

export function getUser(id: number): Promise<AdminUserDetail> {
  return api<AdminUserDetail>(`/admin/users/${id}`)
}

/** Бан = D-22: `banned_until = now + days`. Пустой `days` — штатный срок с бэка (30 дней). */
export function banUser(
  id: number,
  days: number | null,
  reason?: string,
): Promise<{ banned_until: string | null }> {
  return api(`/admin/users/${id}/ban`, {
    method: 'POST',
    body: JSON.stringify({ days, reason: reason || null }),
  })
}

export function unbanUser(id: number, reason?: string): Promise<{ banned_until: string | null }> {
  return api(`/admin/users/${id}/unban`, {
    method: 'POST',
    body: JSON.stringify({ reason: reason || null }),
  })
}
