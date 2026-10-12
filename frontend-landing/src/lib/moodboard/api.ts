/**
 * Клиент публичных ручек «Твой мудборд» (contract.md, docs/research/mood-2026-10-10).
 *
 * Заявка определяется по HttpOnly-куке `swap_mb`, которую ставит бэк (спека §4а). Токена в JS нет
 * и не бывает: поэтому каждый запрос идёт с `credentials: 'include'`, а в адресах нет `{id}`.
 * Заголовок `X-Moodboard: 1` обязателен на всех ручках: простая форма с чужого сайта его не
 * пошлёт, это вторая линия защиты от подделки запроса рядом с `SameSite=Strict`.
 */
import { API_BASE, ApiError } from '../api'
import type { Atmosphere, Letter, Mark, PhotoKind, SpaceSlug } from './content'

// ── формы контракта ──────────────────────────────────────────────────────────────────────────

export interface DirectionOut {
  n: number
  mark: Mark
  chips: string[]
  text: string
}

export interface DrapingOut {
  q1?: 'silver' | 'gold' | 'unknown'
  q2?: 'fresh' | 'dull' | 'unknown'
  q3?: 'fits' | 'tired' | 'unknown'
  q4?: 'lively' | 'kills' | 'unknown'
}

export interface AnimalPick {
  slug: string
  /** Тип кошки (слаг), свободный текст уточнения или null. */
  type: string | null
}

export interface AnimalsOut {
  me: AnimalPick[]
  wish: AnimalPick[]
  own: string | null
  features: string[]
  feature_other: string | null
  text: string
}

export interface PlantOut {
  slug: string
  mark: Mark
  chips: string[]
  text: string
  aspiration: 'me' | 'wish' | null
}

export type QuestionsOut = Partial<Record<'1' | '2' | '3' | '4' | '5' | '6' | '7', Letter[]>>

export interface EnvSpaceOut {
  space: SpaceSlug
  /** null — разновидность ещё не выбрана (бэк принимает, к отправке нужна). */
  variety: string | null
  own: string | null
}

export interface EnvOut {
  spaces: EnvSpaceOut[]
  atmosphere: Atmosphere | null
}

export interface Answers {
  directions?: DirectionOut[]
  draping?: DrapingOut
  animals?: AnimalsOut
  plants?: PlantOut[]
  questions?: QuestionsOut
  env?: EnvOut
}

export type SectionKey = keyof Answers

export interface MoodEvent {
  kind: 'enter' | 'done'
  screen: string
  at: string
}

export interface Draft {
  step: number
  status: 'DRAFT'
  height_cm: number | null
  answers: Answers
  photos: { kind: PhotoKind; w: number; h: number }[]
  metaphor_order: { animals: string[]; plants: string[] }
}

export interface CreateIn {
  telegram: string
  email: string
  name: string
  consent: true
  captcha_token: string | null
  captcha_unavailable: boolean
  hp_website: string
  form_open_ms: number
  ym_client_id?: string
  utm_source?: string
  utm_medium?: string
  utm_campaign?: string
  utm_content?: string
  utm_term?: string
  click_id?: string
  click_id_kind?: string
}

export interface PatchIn {
  answers?: Answers
  height_cm?: number
  step?: number
  events?: MoodEvent[]
}

/** Сколько событий бэк принимает за один PATCH (контракт: ≤ 200). */
export const EVENTS_PER_PATCH = 200

// ── транспорт ────────────────────────────────────────────────────────────────────────────────

/** Сеть недоступна (fetch бросил TypeError): отличаем от ответа сервера с ошибкой. */
export class NetworkError extends Error {
  constructor() {
    super('network')
    this.name = 'NetworkError'
  }
}

/** Ошибка из конверта плюс `details` (нужен для `moodboard_incomplete.details.missing`). */
export class MoodApiError extends ApiError {
  constructor(
    code: string,
    message: string,
    status: number,
    readonly details: unknown = null,
  ) {
    super(code, message, status)
    this.name = 'MoodApiError'
  }
}

const BASE = `${API_BASE}/moodboard`

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('X-Moodboard', '1')
  headers.set('Accept', 'application/json')
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, { ...init, headers, credentials: 'include' })
  } catch (e) {
    if ((e as Error)?.name === 'AbortError') throw e
    throw new NetworkError()
  }
  if (!res.ok) {
    let code = res.status === 404 ? 'not_found' : 'request_failed'
    let message = ''
    let details: unknown = null
    try {
      const data = (await res.json()) as { error?: string; message?: string; details?: unknown }
      if (data.error) code = data.error
      if (data.message) message = data.message
      details = data.details ?? null
    } catch {
      /* тело не JSON (502 от прокси) — остаётся код по статусу */
    }
    throw new MoodApiError(code, message, res.status, details)
  }
  return (await res.json()) as T
}

function json(method: string, body: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }
}

/** Ответ сервера после разбора: бэк может прислать пустые разделы как null — приводим к форме. */
function normalize(raw: Partial<Draft> | null | undefined): Draft {
  const d = raw ?? {}
  return {
    step: typeof d.step === 'number' ? d.step : 1,
    status: 'DRAFT',
    height_cm: typeof d.height_cm === 'number' ? d.height_cm : null,
    answers: (d.answers && typeof d.answers === 'object' ? d.answers : {}) as Answers,
    photos: Array.isArray(d.photos) ? d.photos : [],
    metaphor_order: {
      animals: Array.isArray(d.metaphor_order?.animals) ? d.metaphor_order.animals : [],
      plants: Array.isArray(d.metaphor_order?.plants) ? d.metaphor_order.plants : [],
    },
  }
}

// ── ручки ────────────────────────────────────────────────────────────────────────────────────

/** Открыт ли набор. 404 (флаг выключен целиком) читаем как «закрыт». */
export async function getStatus(signal?: AbortSignal): Promise<{ enabled: boolean }> {
  try {
    const data = await call<{ enabled?: unknown }>('/status', { signal })
    return { enabled: data.enabled === true }
  } catch (e) {
    if (e instanceof MoodApiError && e.status === 404) return { enabled: false }
    throw e
  }
}

/** Черновик по куке. `null` — куки нет, черновик истёк или уже отправлен (404). */
export async function getApplication(signal?: AbortSignal): Promise<Draft | null> {
  try {
    return normalize(await call<Draft>('/application', { signal }))
  } catch (e) {
    if (e instanceof MoodApiError && e.status === 404) return null
    throw e
  }
}

export async function createApplication(body: CreateIn, signal?: AbortSignal): Promise<Draft> {
  return normalize(await call<Draft>('/application', { ...json('POST', body), signal }))
}

export async function patchApplication(body: PatchIn): Promise<Draft> {
  return normalize(await call<Draft>('/application', json('PATCH', body)))
}

export async function uploadPhoto(kind: PhotoKind, file: Blob): Promise<Draft> {
  const form = new FormData()
  form.append('kind', kind)
  form.append('file', file, `${kind}.jpg`)
  // Content-Type не ставим: границу multipart браузер проставит сам.
  return normalize(await call<Draft>('/application/photos', { method: 'POST', body: form }))
}

export async function deletePhoto(kind: PhotoKind): Promise<Draft> {
  return normalize(
    await call<Draft>(`/application/photos/${encodeURIComponent(kind)}`, { method: 'DELETE' }),
  )
}

export async function submitApplication(body: {
  captcha_token: string | null
  captcha_unavailable: boolean
}): Promise<{ status: 'SUBMITTED' }> {
  return call<{ status: 'SUBMITTED' }>('/application/submit', json('POST', body))
}
