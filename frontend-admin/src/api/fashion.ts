import { api } from './client'

// §17 «Мода в образе дня»: страница CRM «Мода». Контракт — docs/research/tg-autopost-2026-10-07
// §17.6 (бэк реализует ровно так). Типы раздела живут здесь, как у автопостинга.
// Чисел Wordstat в ответах нет и быть не должно (license-гейт 17.8): только классы и стрелки.

export type FashionAxis = 'color' | 'print' | 'fit' | 'silhouette' | 'length' | 'material_look' | 'style'

export type TrendClass = 'up' | 'flat' | 'down'

/** Выключатель владельца на значение: `off` — не брать, `on` — брать всегда, null — авто. */
export type TrendOverride = 'off' | 'on' | null

export type FashionSourceKey = 'wordstat' | 'dataforseo' | 'audience' | 'supply'

export type FashionSourceStatus = 'ok' | 'error' | 'no_key' | 'disabled' | 'pending' | 'running'

export interface FashionGuide {
  id: number
  text: string
  updated_at: string
  /** Кто правил: бэк может отдать имя или id, как у шаблонов автопостинга. */
  updated_by: string | number | null
}

export interface FashionGuideVersion {
  id: number
  updated_at: string
  updated_by: string | number | null
  preview: string
}

export interface FashionSignals {
  ru: TrendClass | null
  msk: TrendClass | null
  spb: TrendClass | null
  kzn: TrendClass | null
  global: TrendClass | null
  audience: TrendClass | null
  supply: TrendClass | null
}

export interface FashionTrendItem {
  axis: FashionAxis
  value: string
  cls: TrendClass
  score: number
  signals: FashionSignals
  catalog_count: number
  override: TrendOverride
  in_payload: boolean
}

export interface FashionAxisValue {
  axis: FashionAxis
  value: string
}

export interface FashionWeek {
  /** ISO-неделя «2026-W41». */
  week: string
  built_at: string
  items: FashionTrendItem[]
  out: FashionAxisValue[]
  /** Блок `trends`, ушедший стилисту, как есть; null, если блока нет. */
  payload: Record<string, unknown> | null
}

export interface FashionSource {
  source: FashionSourceKey
  last_run_at: string | null
  status: FashionSourceStatus
  message: string | null
}

export interface FashionLook {
  post_id: number
  for_date: string | null
  items: { title: string | null; category: string | null }[]
  accents: FashionAxisValue[]
  why: string | null
  mood: string | null
}

export interface FashionOverview {
  guide: FashionGuide | null
  guide_history: FashionGuideVersion[]
  week: FashionWeek | null
  sources: FashionSource[]
  looks: FashionLook[]
  /** FASHION_TRENDS_ENABLED. */
  enabled: boolean
}

export type FashionCountry = 'GB' | 'DE' | 'FR' | 'IT' | 'ES'

export interface FashionPhrase {
  id: number
  axis: FashionAxis
  value: string
  category_key: string | null
  phrase_ru: string
  /** У фраз стиля базы нет. */
  baseline_ru: string | null
  phrases_global: Partial<Record<FashionCountry, string>>
  enabled: boolean
}

export type FashionPhraseInput = Omit<FashionPhrase, 'id'>

export interface FashionPhrasePage {
  items: FashionPhrase[]
  total: number
}

const BASE = '/admin/fashion'

function qs(params: Record<string, string | number | undefined | null>): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') q.set(k, String(v))
  const s = q.toString()
  return s ? `?${s}` : ''
}

export function getFashion(): Promise<FashionOverview> {
  return api<FashionOverview>(BASE)
}

export function saveGuide(text: string): Promise<FashionGuide> {
  return api<FashionGuide>(`${BASE}/guide`, { method: 'PUT', body: JSON.stringify({ text }) })
}

export function setOverride(axis: FashionAxis, value: string, mode: TrendOverride): Promise<{ ok: true }> {
  return api<{ ok: true }>(`${BASE}/overrides`, { method: 'PUT', body: JSON.stringify({ axis, value, mode }) })
}

export function rebuildTrends(): Promise<FashionWeek> {
  return api<FashionWeek>(`${BASE}/rebuild`, { method: 'POST' })
}

export function listPhrases(opts: {
  q?: string
  axis?: FashionAxis | ''
  page?: number
  limit?: number
}): Promise<FashionPhrasePage> {
  return api<FashionPhrasePage>(
    `${BASE}/phrases${qs({ q: opts.q?.trim(), axis: opts.axis, page: opts.page ?? 1, limit: opts.limit ?? 50 })}`,
  )
}

export function createPhrase(body: FashionPhraseInput): Promise<FashionPhrase> {
  return api<FashionPhrase>(`${BASE}/phrases`, { method: 'POST', body: JSON.stringify(body) })
}

export function updatePhrase(id: number, patch: Partial<FashionPhraseInput>): Promise<FashionPhrase> {
  return api<FashionPhrase>(`${BASE}/phrases/${id}`, { method: 'PATCH', body: JSON.stringify(patch) })
}
