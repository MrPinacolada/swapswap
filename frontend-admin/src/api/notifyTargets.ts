import { api } from './client'
import type { OpsNotifyCandidate, OpsNotifyTarget } from '../types'

// D-88: адресаты служебных уведомлений в Telegram.

export function listTargets(): Promise<OpsNotifyTarget[]> {
  return api<OpsNotifyTarget[]>('/admin/notify-targets')
}

export function searchCandidates(q: string): Promise<OpsNotifyCandidate[]> {
  const qs = q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''
  return api<OpsNotifyCandidate[]>(`/admin/notify-targets/candidates${qs}`)
}

export function addTarget(user_id: number): Promise<OpsNotifyTarget> {
  return api<OpsNotifyTarget>('/admin/notify-targets', {
    method: 'POST',
    body: JSON.stringify({ user_id }),
  })
}

export function setTargetEnabled(id: number, enabled: boolean): Promise<OpsNotifyTarget> {
  return api<OpsNotifyTarget>(`/admin/notify-targets/${id}`, {
    method: 'PATCH',
    body: JSON.stringify({ enabled }),
  })
}

export function deleteTarget(id: number): Promise<unknown> {
  return api(`/admin/notify-targets/${id}`, { method: 'DELETE' })
}

/** Без этой кнопки первую проверку канала делает боевая заявка — то есть выясняется, что
 *  уведомления не доходят, ровно в тот момент, когда они были нужны. */
export function sendTest(): Promise<{ sent: number }> {
  return api<{ sent: number }>('/admin/notify-targets/test', { method: 'POST' })
}
