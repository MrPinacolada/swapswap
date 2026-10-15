import { saveBlob } from '../lib/download'
import { api, apiBlob } from './client'

// «Твой мудборд» (docs/research/mood-2026-10-10, README §6 и contract.md): анкеты с лендинга
// `/mood` в CRM, только чтение. Ручки под `ModeratorUser`; имя, ник, почту и ссылки на фото бэк
// отдаёт только супер-админу, модератору там `null`. Типы раздела живут здесь, как у «Моды».
//
// Слаги в ответах типизированы строками: незнакомое значение страница печатает как есть
// (lib/moodboard.ts), а не падает.

export type MoodboardStatus = 'DRAFT' | 'SUBMITTED'

/** Оценка направления или растения: «Нравится», «Нейтрально», «Не моё». */
export type MoodboardMark = 'love' | 'meh' | 'no'

export type MoodboardPhotoKind = 'front' | 'profile' | 'full' | 'fav1' | 'fav2'

export interface MoodboardDirectionAnswer {
  /** 1–14, порядок и тексты ранбука 4.1. */
  n: number
  mark: MoodboardMark
  /** Куски описания, разбитые по запятым. */
  chips: string[]
  text: string
}

export interface MoodboardDraping {
  q1?: 'silver' | 'gold' | 'unknown'
  q2?: 'fresh' | 'dull' | 'unknown'
  q3?: 'fits' | 'tired' | 'unknown'
  q4?: 'lively' | 'kills' | 'unknown'
}

export interface MoodboardAnimalPick {
  slug: string
  /** У кошки слаг типа или свободный текст «моя порода», у остальных свободный текст; null без уточнения. */
  type: string | null
}

export interface MoodboardAnimals {
  me: MoodboardAnimalPick[]
  wish: MoodboardAnimalPick[]
  own: string | null
  features: string[]
  feature_other: string | null
  text: string
}

export interface MoodboardPlantAnswer {
  slug: string
  mark: MoodboardMark
  chips: string[]
  text: string
  /** Только при `love`: «это я» или «хотела бы». */
  aspiration: 'me' | 'wish' | null
}

/** Ключи «1»…«7», значения: буквы кириллицей `а б в г д`. */
export type MoodboardQuestions = Partial<Record<string, string[]>>

export interface MoodboardEnvSpace {
  space: string
  /** Слаг разновидности или `own`, тогда текст в `own`. */
  variety: string | null
  own: string | null
}

export interface MoodboardEnv {
  spaces: MoodboardEnvSpace[]
  atmosphere: string | null
}

/** Каждый раздел пишется целиком; у черновика части разделов может не быть. */
export interface MoodboardAnswers {
  directions?: MoodboardDirectionAnswer[]
  draping?: MoodboardDraping
  animals?: MoodboardAnimals
  plants?: MoodboardPlantAnswer[]
  questions?: MoodboardQuestions
  env?: MoodboardEnv
}

export interface MoodboardListItem {
  id: number
  /** `null` модератору и у обезличенной анкеты. */
  name: string | null
  telegram: string | null
  email: string | null
  status: MoodboardStatus
  /** Максимум достигнутого шага, 1–8. */
  step: number
  /** От первого до последнего события, целые; `null`, если событий нет. */
  minutes: number | null
  /** Сумма времени на экранах (без перерывов между заходами), минуты; tester L5. */
  active_minutes: number | null
  created_at: string
  submitted_at: string | null
  /** Самая ранняя другая анкета с тем же ником или почтой. */
  duplicate_of: number | null
  captcha_unavailable: boolean
  captcha_unavailable_submit: boolean
  anonymized: boolean
}

export interface MoodboardListPage {
  items: MoodboardListItem[]
  total: number
}

export interface MoodboardPhoto {
  kind: MoodboardPhotoKind | string
  w: number
  h: number
  /** Presigned на 10 минут; `null` модератору и у обезличенной анкеты. */
  url: string | null
}

export interface MoodboardFunnelRow {
  screen: string
  seconds: number
}

export interface MoodboardDetail extends MoodboardListItem {
  height_cm: number | null
  answers: MoodboardAnswers
  metaphor_order: { animals: string[]; plants: string[] } | null
  photos: MoodboardPhoto[]
  funnel: MoodboardFunnelRow[]
  consent_at: string | null
  consent_version: string | null
}

const BASE = '/admin/moodboard/applications'

export function listMoodboardApplications(opts: {
  status?: MoodboardStatus
  page?: number
  limit?: number
}): Promise<MoodboardListPage> {
  const q = new URLSearchParams({ page: String(opts.page ?? 1), limit: String(opts.limit ?? 30) })
  if (opts.status) q.set('status', opts.status)
  return api<MoodboardListPage>(`${BASE}?${q.toString()}`)
}

/** Супер-админу каждый ответ с фото бэк пишет в журнал CRM (`MOODBOARD_PHOTO_VIEW`). */
export function getMoodboardApplication(id: number): Promise<MoodboardDetail> {
  return api<MoodboardDetail>(`${BASE}/${id}`)
}

/** «Скачать JSON» для `bridge.py`: под сессией, как ZIP автопостинга (fetch + blob + ссылка). */
export async function downloadMoodboardExport(id: number): Promise<void> {
  saveBlob(await apiBlob(`${BASE}/${id}/export`), `moodboard-${id}.json`)
}

/** «Скачать для генерации»: zip для ChatGPT (спека §10). Внутри анфас: только супер-админу,
 *  бэк пишет выдачу в журнал просмотров фото. */
export async function downloadMoodboardPackage(id: number): Promise<void> {
  saveBlob(await apiBlob(`${BASE}/${id}/package`), `mood-${id}.zip`)
}
