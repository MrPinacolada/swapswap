/**
 * Порядок экранов анкеты (спека §3) и грубая оценка оставшегося времени.
 *
 * Имена экранов — ровно те, что зафиксированы в contract.md («Дополнение 10.10»): по ним CRM
 * строит воронку, поэтому `id` экрана и `screen` в событиях это одна и та же строка.
 */
import { DIRECTIONS, DRAPING, QUESTIONS, minutesWord } from './content'
import type { MoodState } from './model'

export type ScreenKind =
  | 'intro'
  | 'apply'
  | 'dir'
  | 'photos'
  | 'drape'
  | 'animals-grid'
  | 'animal'
  | 'animals-why'
  | 'plant'
  | 'plant-asp'
  | 'q'
  | 'env-space'
  | 'env-variety'
  | 'env-atmo'
  | 'submit'

export interface Screen {
  id: string
  kind: ScreenKind
  /** Шаг 0–8 контракта; 9 — отправка. */
  step: number
  /** Ключ сущности: номер направления, слаг, id вопроса, ключ драпинга, слаг пространства. */
  key?: string
  /** Для уточнений животных: из какой категории отметка. */
  role?: 'me' | 'wish'
}

/** Список строится от ответов: уточнения животных, «это ты или хотела бы» и разновидности среды
 *  появляются и исчезают вместе с отметками. */
export function buildScreens(state: MoodState): Screen[] {
  const out: Screen[] = [
    { id: 'intro', kind: 'intro', step: 0 },
    { id: 'apply', kind: 'apply', step: 1 },
  ]
  for (const d of DIRECTIONS) out.push({ id: `dir-${d.n}`, kind: 'dir', step: 2, key: String(d.n) })
  out.push({ id: 'photos', kind: 'photos', step: 3 })
  DRAPING.forEach((q, i) => out.push({ id: `drape-${i + 1}`, kind: 'drape', step: 4, key: q.key }))

  out.push({ id: 'animals-grid', kind: 'animals-grid', step: 5 })
  for (const a of state.me) out.push({ id: `animal-${a.slug}`, kind: 'animal', step: 5, key: a.slug, role: 'me' })
  for (const a of state.wish) {
    if (state.me.some((m) => m.slug === a.slug)) continue
    out.push({ id: `animal-${a.slug}`, kind: 'animal', step: 5, key: a.slug, role: 'wish' })
  }
  if (state.me.length || state.wish.length || state.animalOwn.trim()) {
    out.push({ id: 'animals-why', kind: 'animals-why', step: 5 })
  }

  for (const slug of state.order.plants) {
    out.push({ id: `plant-${slug}`, kind: 'plant', step: 6, key: slug })
    if (state.plants[slug]?.mark === 'love') {
      out.push({ id: `plant-${slug}-asp`, kind: 'plant-asp', step: 6, key: slug })
    }
  }

  for (const q of QUESTIONS) out.push({ id: `q-${q.id}`, kind: 'q', step: 7, key: q.id })

  out.push({ id: 'env-space', kind: 'env-space', step: 8 })
  for (const s of state.spaces) out.push({ id: `env-${s.space}`, kind: 'env-variety', step: 8, key: s.space })
  out.push({ id: 'env-atmo', kind: 'env-atmo', step: 8 })

  out.push({ id: 'submit', kind: 'submit', step: 9 })
  return out
}

/**
 * Средние секунды на экран. Подобраны так, чтобы вся анкета давала ~34 минуты, то есть верх
 * обещанных 25–35: лучше закончить раньше обещанного, чем позже.
 */
const SECONDS: Record<ScreenKind, number> = {
  intro: 30,
  apply: 60,
  dir: 50,
  photos: 240,
  drape: 60,
  'animals-grid': 100,
  animal: 30,
  'animals-why': 45,
  plant: 40,
  'plant-asp': 10,
  q: 20,
  'env-space': 30,
  'env-variety': 15,
  'env-atmo': 15,
  submit: 20,
}

/** «ещё примерно N минут» по экранам после текущего, включая его самого. */
export function minutesLeftLabel(screens: Screen[], index: number): string | null {
  if (index < 0) return null
  let sec = 0
  for (let i = index; i < screens.length; i++) sec += SECONDS[screens[i].kind]
  const min = Math.round(sec / 60)
  if (min < 1) return 'меньше минуты до конца'
  // «Осталось примерно 1 минута» и «осталось 21 минута» — ошибки согласования; «ещё примерно
  // N минуту / минуты / минут» склоняется правильно при любом N.
  return `ещё примерно ${min} ${minutesWord(min)}`
}
