import { saveBlob } from '../lib/download'
import { api, apiBlob } from './client'

// «Твой мудборд» (docs/research/mood-2026-10-10, анкета v2.4 в v2-4/README.md): анкеты с лендинга
// `/mood` в CRM, только чтение. Ручки под `ModeratorUser`; имя, ник, почту и ссылки на фото бэк
// отдаёт только супер-админу, модератору там `null`. Типы раздела живут здесь, как у «Моды».
//
// Ответы карточка печатает из `readable`: это `data.json` пакета для ChatGPT (бэк,
// `moodboard_package.build_data`), с русскими подписями и статусами. Сырые `answers` нужны только
// анкетам прошлых версий: их CRM показывает как есть.

export type MoodboardStatus = 'DRAFT' | 'SUBMITTED'

/** v2.4: анфас и второй портрет; у анкет прошлых версий были другие слоты. */
export type MoodboardPhotoKind = 'front' | 'second'

/** Статус ответа для ChatGPT: self, aspirational, aesthetic_like, practical, limit, not_for_me,
 *  observation, unknown. Строкой: незнакомый печатается как есть. */
export type MoodboardMeaning = string

export interface MoodboardReadableText {
  id: string
  question: string
  text: string
  status: MoodboardMeaning
}

export interface MoodboardReadableStyle {
  id: string
  direction: string
  passport: number
  reaction: string | null
  status: MoodboardMeaning
  when: string[]
  wearing: string | null
  liked: string
  disliked: string
}

export interface MoodboardReadableDetail {
  id: string
  question: string
  options: string[]
  answer: string
  status: MoodboardMeaning
}

export interface MoodboardReadableSelf {
  id: string
  question: string
  options: string[]
  chosen: string[]
  own: string | null
  status: MoodboardMeaning
  where?: string[]
  too_much?: string
}

export interface MoodboardReadablePlace {
  id: string
  place: string
  variety: string | null
  relevance: string | null
  status: MoodboardMeaning
  atmosphere: string | null
  what_matters: string[]
}

export interface MoodboardReadableColors {
  favorite: { question: string; status: MoodboardMeaning; items: { id: string; color: string; hex: string | null }[] }
  avoid: { id: string; text: string; status: MoodboardMeaning } | null
  face_comparisons: {
    id: string
    left: string
    right: string
    answer: string | null
    noticed: string
    confidence: string | null
    status: MoodboardMeaning
  }[]
  face_observations: { id: string; question: string; answer: string; status: MoodboardMeaning }[]
}

export interface MoodboardReadableAnimal {
  id: string
  animal: string
  type: string | null
  status: MoodboardMeaning
  /** Номер картинки во вложениях пакета; `null`, если не вложена. */
  image: number | null
}

export interface MoodboardReadablePlant {
  id: string
  plant: string
  card: string
  relevance: string | null
  status: MoodboardMeaning
  refine: string[]
  text: string
  image: number | null
}

export interface MoodboardReadable {
  package: string
  questionnaire_version: string
  application_id: number
  photo: { portrait_cell: boolean; photo_sent_to_you: boolean }
  attachments: { n: number; file: string; what: string }[]
  final: { main_association: MoodboardReadableText | null; missing: MoodboardReadableText | null }
  styles: MoodboardReadableStyle[]
  styles_not_answered: string[]
  details: MoodboardReadableDetail[]
  self_answers: MoodboardReadableSelf[]
  places: MoodboardReadablePlace[]
  colors: MoodboardReadableColors
  animals: {
    question: string
    me: MoodboardReadableAnimal[]
    wish: MoodboardReadableAnimal[]
    own: MoodboardReadableText | null
    none: boolean
    recognises: { id: string; chosen: string[]; other: string | null; text: string }
  }
  plants: {
    question: string
    items: MoodboardReadablePlant[]
    own: MoodboardReadableText | null
    none: boolean
  }
}

export interface MoodboardListItem {
  id: number
  /** `null` модератору и у обезличенной анкеты. */
  name: string | null
  telegram: string | null
  email: string | null
  status: MoodboardStatus
  /** Версия анкеты: «2.4» с 15.10, «2.2» у прежних. */
  version: string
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
  /** Сырые разделы как пришли с лендинга. */
  answers: Record<string, unknown>
  /** v2.4 глазами ChatGPT; `null` у анкет прошлых версий. */
  readable: MoodboardReadable | null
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

/** «Скачать JSON»: сырые ответы, под сессией, как ZIP автопостинга (fetch + blob + ссылка). */
export async function downloadMoodboardExport(id: number): Promise<void> {
  saveBlob(await apiBlob(`${BASE}/${id}/export`), `moodboard-${id}.json`)
}

/** «Скачать для генерации»: zip для ChatGPT (v2-4 README §5). Портрет внутри только с её
 *  разрешения; выдачу с портретом бэк пишет в журнал просмотров фото. */
export async function downloadMoodboardPackage(id: number): Promise<void> {
  saveBlob(await apiBlob(`${BASE}/${id}/package`), `mood-${id}.zip`)
}
