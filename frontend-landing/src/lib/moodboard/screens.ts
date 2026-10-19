/**
 * Порядок экранов анкеты v2.4 (спека `v2-4/README.md` §2) и грубая оценка оставшегося времени.
 *
 * `id` экрана — это и `screen` в событиях: по нему CRM строит воронку.
 */
import { DIRECTIONS, SELF, minutesWord } from './content'
import type { MoodState } from './model'

export type ScreenKind =
  | 'intro'
  | 'apply'
  | 'style'
  | 'details'
  | 'self'
  | 'places'
  | 'place'
  | 'colors'
  | 'compare'
  | 'photo'
  | 'animals-grid'
  | 'animal'
  | 'animals-why'
  | 'plants-grid'
  | 'plant'
  | 'final'
  | 'submit'

export interface Screen {
  id: string
  kind: ScreenKind
  /** Шаг 1–8 контракта; 9 — отправка, 0 — интро. */
  step: number
  /** Номер направления, ключ вопроса S, код места или растения. */
  key?: string
  /** Для уточнений животных: из какой категории отметка. */
  role?: 'me' | 'wish'
}

/** Список строится от ответов: экраны выбранных мест, животных и растений появляются вместе с
 *  выбором. */
export function buildScreens(state: MoodState): Screen[] {
  const out: Screen[] = [
    { id: 'intro', kind: 'intro', step: 0 },
    { id: 'apply', kind: 'apply', step: 1 },
  ]
  for (const d of DIRECTIONS) out.push({ id: `style-${d.n}`, kind: 'style', step: 2, key: String(d.n) })
  out.push({ id: 'details', kind: 'details', step: 2 })
  for (const q of SELF) out.push({ id: q.key, kind: 'self', step: 3, key: q.key })

  out.push({ id: 'places', kind: 'places', step: 4 })
  for (const p of state.places) out.push({ id: `place-${p.space}`, kind: 'place', step: 4, key: p.space })

  out.push({ id: 'colors', kind: 'colors', step: 5 })
  out.push({ id: 'compare', kind: 'compare', step: 5 })
  out.push({ id: 'photo', kind: 'photo', step: 6 })

  out.push({ id: 'animals-grid', kind: 'animals-grid', step: 7 })
  for (const a of state.me) out.push({ id: `animal-${a.slug}`, kind: 'animal', step: 7, key: a.slug, role: 'me' })
  for (const a of state.wish) {
    if (state.me.some((m) => m.slug === a.slug)) continue
    out.push({ id: `animal-${a.slug}`, kind: 'animal', step: 7, key: a.slug, role: 'wish' })
  }
  if (state.me.length || state.wish.length || state.animalOwn.trim()) {
    out.push({ id: 'animals-why', kind: 'animals-why', step: 7 })
  }

  out.push({ id: 'plants-grid', kind: 'plants-grid', step: 8 })
  for (const slug of state.order.plants) {
    if (state.plants[slug]) out.push({ id: `plant-${slug}`, kind: 'plant', step: 8, key: slug })
  }
  out.push({ id: 'final', kind: 'final', step: 8 })

  out.push({ id: 'submit', kind: 'submit', step: 9 })
  return out
}

/** Средние секунды на экран: грубо, для строки «ещё примерно N минут» (v2.4 не обещает время
 *  заранее, но в пути ориентир полезен). */
const SECONDS: Record<ScreenKind, number> = {
  intro: 30,
  apply: 60,
  style: 35,
  details: 30,
  self: 20,
  places: 25,
  place: 40,
  colors: 40,
  compare: 90,
  photo: 90,
  'animals-grid': 60,
  animal: 25,
  'animals-why': 40,
  'plants-grid': 40,
  plant: 30,
  final: 60,
  submit: 20,
}

/** «ещё примерно N минут» по экранам после текущего, включая его самого. */
export function minutesLeftLabel(screens: Screen[], index: number): string | null {
  if (index < 0) return null
  let sec = 0
  for (let i = index; i < screens.length; i++) sec += SECONDS[screens[i].kind]
  const min = Math.round(sec / 60)
  if (min < 1) return 'меньше минуты до конца'
  // «Осталось примерно 1 минута» — ошибка согласования; «ещё примерно N минуту / минуты / минут»
  // склоняется правильно при любом N.
  return `ещё примерно ${min} ${minutesWord(min)}`
}
