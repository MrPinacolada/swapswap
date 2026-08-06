import { api } from './client'
import type { ItemStatus, NeuroAuditItem } from '../types'

export interface AuditFilter {
  page?: number
  branch?: 'adult' | 'kids' | ''
  status?: ItemStatus | ''
  group?: string
}

/** D-85: свежие вердикты нейромодерации. Только чтение — панель копит основания для правки
 *  промпта, а не чинит отдельные вещи (цена — снимок на публикации, задним числом её нет). */
export function neuroAudit(f: AuditFilter = {}): Promise<NeuroAuditItem[]> {
  const q = new URLSearchParams({ page: String(f.page ?? 1), limit: '20' })
  if (f.branch) q.set('branch', f.branch)
  if (f.status) q.set('status', f.status)
  if (f.group) q.set('group_key', f.group)
  return api<NeuroAuditItem[]>(`/admin/moderation/audit?${q}`)
}
