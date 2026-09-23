// Раздел «Магазины» (D-0.36, 08-ui-final §3): магазины-партнёры, снятие фидов, очередь узлов.
// Контракт — backend/app/api/admin_shop.py + schemas/admin_shop.py; типы в ../types.ts.

import { api } from './client'
import type {
  AdminShopFramesOut,
  AdminShopCategoryMapDecideOut,
  AdminShopCategoryMapOut,
  AdminShopStorePatch,
  AdminShopStoreRow,
  ShopCategoryMapStatus,
} from '../types'

export function listShopStores(): Promise<AdminShopStoreRow[]> {
  return api<AdminShopStoreRow[]>('/admin/shop/stores')
}

export function patchShopStore(connectorKey: string, data: AdminShopStorePatch): Promise<AdminShopStoreRow> {
  return api<AdminShopStoreRow>(`/admin/shop/stores/${encodeURIComponent(connectorKey)}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  })
}

/** D-0.48: прогон «обработать все фото магазина» — запустить, остановить, продолжить.
 *  Ручка только переключает состояние: кадры кладёт в очередь крон воркера, порциями. */
export function shopMediaBackfill(
  connectorKey: string,
  action: 'start' | 'stop' | 'resume',
): Promise<AdminShopStoreRow> {
  return api<AdminShopStoreRow>(
    `/admin/shop/stores/${encodeURIComponent(connectorKey)}/media-backfill`,
    { method: 'POST', body: JSON.stringify({ action }) },
  )
}

/** Ручное снятие фида: 202 `{queued: true}`; 409 — коннектор выключен окружением. */
export function syncShopStore(connectorKey: string): Promise<{ queued: boolean }> {
  return api<{ queued: boolean }>(`/admin/shop/stores/${encodeURIComponent(connectorKey)}/sync`, {
    method: 'POST',
  })
}

export interface CategoryMapQuery {
  connector_key?: string
  status?: ShopCategoryMapStatus
  page?: number
  limit?: number
}

export function listShopCategoryMap(q: CategoryMapQuery = {}): Promise<AdminShopCategoryMapOut> {
  const p = new URLSearchParams()
  if (q.connector_key) p.set('connector_key', q.connector_key)
  if (q.status) p.set('status', q.status)
  if (q.page) p.set('page', String(q.page))
  if (q.limit) p.set('limit', String(q.limit))
  const qs = p.toString()
  return api<AdminShopCategoryMapOut>(`/admin/shop/category-map${qs ? `?${qs}` : ''}`)
}

/** `categoryKey` — наш атомик (→ MANUAL) или null (→ IGNORED, «не показывать»). */
export function decideShopCategoryMap(
  mapId: number,
  categoryKey: string | null,
): Promise<AdminShopCategoryMapDecideOut> {
  return api<AdminShopCategoryMapDecideOut>(`/admin/shop/category-map/${mapId}`, {
    method: 'PUT',
    body: JSON.stringify({ category_key: categoryKey }),
  })
}

/** D-0.46: бюджет на порядок кадров, $/сутки (московские). */
export function getShopFrames(): Promise<AdminShopFramesOut> {
  return api<AdminShopFramesOut>('/admin/shop/frames')
}

export function putShopFramesBudget(budgetUsd: number | null): Promise<AdminShopFramesOut> {
  return api<AdminShopFramesOut>('/admin/shop/frames', {
    method: 'PUT',
    body: JSON.stringify({ budget_usd: budgetUsd }),
  })
}

