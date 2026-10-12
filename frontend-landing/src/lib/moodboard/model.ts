/**
 * Состояние анкеты на странице и его перевод в разделы контракта (и обратно).
 *
 * Правило сохранения: каждый раздел уходит ЦЕЛИКОМ (бэк мержит по разделам), но в нём только
 * валидные строки. Строка «Нравится» без чипов и текста бэк по контракту не примет (нужен чип
 * или 3 символа) — поэтому она не уходит, пока человек её не дополнит. Иначе одна недописанная
 * строка роняла бы весь раздел с 422.
 */
import { reactive } from 'vue'
import type {
  AnimalPick,
  Answers,
  AnimalsOut,
  DirectionOut,
  DrapingOut,
  EnvOut,
  PlantOut,
  QuestionsOut,
  SectionKey,
} from './api'
import {
  ANIMALS,
  DIRECTIONS,
  DRAPING,
  PLANTS,
  QUESTIONS,
  REQUIRED_PHOTOS,
  type Atmosphere,
  type DrapeKey,
  type Letter,
  type Mark,
  type PhotoKind,
  type SpaceSlug,
} from './content'

export const TEXT_MAX = 300
export const OWN_MAX = 60
export const FEATURE_OTHER_MAX = 100
export const MAX_ME = 2
export const MAX_WISH = 2
export const MAX_FEATURES = 3
export const MAX_SPACES = 2
export const HEIGHT_MIN = 140
export const HEIGHT_MAX = 200

export interface RateAnswer {
  mark: Mark | null
  chips: string[]
  text: string
}

export interface PlantAnswer extends RateAnswer {
  aspiration: 'me' | 'wish' | null
}

export interface AnimalState {
  slug: string
  /** Слаг типа кошки, 'own' (свой текст) или null. */
  catType: string | null
  /** Свободный текст уточнения (для кошки — при catType === 'own'). */
  note: string
}

export interface EnvSpaceState {
  space: SpaceSlug
  variety: string | null
  own: string
}

export interface MoodState {
  dirs: Record<number, RateAnswer>
  draping: Partial<Record<DrapeKey, string>>
  me: AnimalState[]
  wish: AnimalState[]
  animalOwn: string
  features: string[]
  featureOther: string
  animalText: string
  plants: Record<string, PlantAnswer>
  questions: Partial<Record<string, Letter[]>>
  spaces: EnvSpaceState[]
  atmosphere: Atmosphere | null
  /** Строкой: так поле ввода не дёргается на промежуточном «1» и «17». */
  height: string
  photos: Partial<Record<PhotoKind, { w: number; h: number }>>
  order: { animals: string[]; plants: string[] }
}

export function emptyRate(): RateAnswer {
  return { mark: null, chips: [], text: '' }
}

export function createState(): MoodState {
  return reactive<MoodState>(defaults()) as MoodState
}

/** Новая анкета в той же вкладке (черновик потерялся и человек начал заново). */
export function resetState(state: MoodState): void {
  Object.assign(state, defaults())
}

function defaults(): MoodState {
  return {
    dirs: {},
    draping: {},
    me: [],
    wish: [],
    animalOwn: '',
    features: [],
    featureOther: '',
    animalText: '',
    plants: {},
    questions: {},
    spaces: [],
    atmosphere: null,
    height: '',
    photos: {},
    order: { animals: ANIMALS.map((a) => a.slug), plants: PLANTS.map((p) => p.slug) },
  }
}

// ── валидность ───────────────────────────────────────────────────────────────────────────────

/** После «Нравится» и «Нейтрально» нужен хотя бы один чип или 3 символа текста. */
export function rateValid(a: RateAnswer | undefined): boolean {
  if (!a?.mark) return false
  if (a.mark === 'no') return true
  return a.chips.length > 0 || a.text.trim().length >= 3
}

export function questionValid(id: string, value: Letter[] | undefined): boolean {
  const q = QUESTIONS.find((x) => x.id === id)
  if (!q || !value) return false
  if (q.allowEmpty) return true
  return q.multiple ? value.length > 0 : value.length === 1
}

export function spaceValid(s: EnvSpaceState): boolean {
  if (!s.variety) return false
  return s.variety !== 'own' || s.own.trim().length > 0
}

export function heightValue(state: MoodState): number | null {
  const raw = state.height.trim()
  if (!/^\d{3}$/.test(raw)) return null
  const n = Number(raw)
  return n >= HEIGHT_MIN && n <= HEIGHT_MAX ? n : null
}

// ── сериализация разделов ────────────────────────────────────────────────────────────────────

function clip(s: string, max: number): string {
  return s.trim().slice(0, max)
}

function directionsOut(state: MoodState): DirectionOut[] {
  return DIRECTIONS.filter((d) => rateValid(state.dirs[d.n])).map((d) => {
    const a = state.dirs[d.n]
    return { n: d.n, mark: a.mark as Mark, chips: [...a.chips], text: clip(a.text, TEXT_MAX) }
  })
}

function drapingOut(state: MoodState): DrapingOut {
  const out: Record<string, string> = {}
  for (const q of DRAPING) {
    const v = state.draping[q.key]
    if (v) out[q.key] = v
  }
  return out as DrapingOut
}

function pickOut(a: AnimalState): AnimalPick {
  if (a.slug === 'koshka') {
    if (a.catType === 'own') return { slug: a.slug, type: clip(a.note, OWN_MAX) || null }
    return { slug: a.slug, type: a.catType }
  }
  return { slug: a.slug, type: clip(a.note, OWN_MAX) || null }
}

function animalsOut(state: MoodState): AnimalsOut {
  return {
    me: state.me.map(pickOut),
    wish: state.wish.map(pickOut),
    own: clip(state.animalOwn, OWN_MAX) || null,
    features: [...state.features],
    feature_other: state.features.includes('other')
      ? clip(state.featureOther, FEATURE_OTHER_MAX) || null
      : null,
    text: clip(state.animalText, TEXT_MAX),
  }
}

function plantsOut(state: MoodState): PlantOut[] {
  return state.order.plants
    .filter((slug) => rateValid(state.plants[slug]))
    .map((slug) => {
      const a = state.plants[slug]
      return {
        slug,
        mark: a.mark as Mark,
        chips: [...a.chips],
        text: clip(a.text, TEXT_MAX),
        aspiration: a.mark === 'love' ? a.aspiration : null,
      }
    })
}

function questionsOut(state: MoodState): QuestionsOut {
  const out: QuestionsOut = {}
  for (const q of QUESTIONS) {
    const v = state.questions[q.id]
    if (questionValid(q.id, v)) out[q.id] = [...(v as Letter[])]
  }
  return out
}

/** Все выбранные пространства, даже без разновидности: бэк принимает `variety: null` (второй
 *  экран среды ещё впереди), а пустой список пространств — нет. «Своё» без текста уходит как
 *  null: бэк отвергает `own` без слов, и отказ уронил бы весь раздел. */
function envOut(state: MoodState): EnvOut {
  return {
    spaces: state.spaces.map((s) => {
      const own = s.variety === 'own' ? clip(s.own, OWN_MAX) : ''
      const variety = s.variety === 'own' && !own ? null : s.variety
      return { space: s.space, variety, own: variety === 'own' ? own : null }
    }),
    atmosphere: state.atmosphere,
  }
}

/** Раздел целиком в форме контракта. `undefined` — сохранять пока нечего. */
export function serializeSection(state: MoodState, key: SectionKey): Answers[SectionKey] | undefined {
  switch (key) {
    case 'directions': {
      const v = directionsOut(state)
      return v.length ? v : undefined
    }
    case 'draping': {
      const v = drapingOut(state)
      return Object.keys(v).length ? v : undefined
    }
    case 'animals':
      return animalsOut(state)
    case 'plants': {
      const v = plantsOut(state)
      return v.length ? v : undefined
    }
    case 'questions': {
      const v = questionsOut(state)
      return Object.keys(v).length ? v : undefined
    }
    case 'env': {
      const v = envOut(state)
      return v.spaces.length ? v : undefined
    }
  }
}

// ── гидратация из черновика ──────────────────────────────────────────────────────────────────

function str(v: unknown): string {
  return typeof v === 'string' ? v : ''
}

function strArr(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []
}

function isMark(v: unknown): v is Mark {
  return v === 'love' || v === 'meh' || v === 'no'
}

function pickIn(p: unknown): AnimalState | null {
  if (!p || typeof p !== 'object') return null
  const o = p as { slug?: unknown; type?: unknown }
  const slug = str(o.slug)
  if (!ANIMALS.some((a) => a.slug === slug)) return null
  const type = typeof o.type === 'string' ? o.type : null
  if (slug === 'koshka') {
    const known = ['abyssinian', 'somali', 'british', 'oriental', 'mainecoon', 'mixed']
    if (type && known.includes(type)) return { slug, catType: type, note: '' }
    if (type) return { slug, catType: 'own', note: type }
    return { slug, catType: null, note: '' }
  }
  return { slug, catType: null, note: type ?? '' }
}

/** Разделы черновика → состояние страницы. Неизвестные поля и слаги молча отбрасываются. */
export function hydrateSection(state: MoodState, key: SectionKey, value: unknown): void {
  if (value === null || value === undefined) return
  switch (key) {
    case 'directions': {
      if (!Array.isArray(value)) return
      for (const row of value as Partial<DirectionOut>[]) {
        if (typeof row?.n !== 'number' || !isMark(row.mark)) continue
        state.dirs[row.n] = { mark: row.mark, chips: strArr(row.chips), text: str(row.text) }
      }
      return
    }
    case 'draping': {
      const o = value as Record<string, unknown>
      for (const q of DRAPING) {
        const v = o[q.key]
        if (typeof v === 'string' && q.options.some((x) => x.value === v)) state.draping[q.key] = v
      }
      return
    }
    case 'animals': {
      const o = value as Partial<Record<keyof AnimalsOut, unknown>>
      state.me = (Array.isArray(o.me) ? o.me : []).map(pickIn).filter(Boolean).slice(0, MAX_ME) as AnimalState[]
      state.wish = (Array.isArray(o.wish) ? o.wish : []).map(pickIn).filter(Boolean).slice(0, MAX_WISH) as AnimalState[]
      state.animalOwn = str(o.own)
      state.features = strArr(o.features).slice(0, MAX_FEATURES)
      state.featureOther = str(o.feature_other)
      state.animalText = str(o.text)
      return
    }
    case 'plants': {
      if (!Array.isArray(value)) return
      for (const row of value as Partial<PlantOut>[]) {
        const slug = str(row?.slug)
        if (!PLANTS.some((p) => p.slug === slug) || !isMark(row.mark)) continue
        const asp = row.aspiration === 'me' || row.aspiration === 'wish' ? row.aspiration : null
        state.plants[slug] = { mark: row.mark, chips: strArr(row.chips), text: str(row.text), aspiration: asp }
      }
      return
    }
    case 'questions': {
      const o = value as Record<string, unknown>
      for (const q of QUESTIONS) {
        const letters = strArr(o[q.id]).filter((l): l is Letter =>
          q.options.some((x) => x.letter === l),
        )
        if (Array.isArray(o[q.id])) state.questions[q.id] = letters
      }
      return
    }
    case 'env': {
      const o = value as Partial<EnvOut>
      if (Array.isArray(o.spaces)) {
        state.spaces = o.spaces
          .filter((s) => s && typeof s.space === 'string')
          .slice(0, MAX_SPACES)
          .map((s) => ({ space: s.space, variety: s.variety ?? null, own: str(s.own) }))
      }
      if (typeof o.atmosphere === 'string') state.atmosphere = o.atmosphere
      return
    }
  }
}

export const SECTION_KEYS: SectionKey[] = ['directions', 'draping', 'animals', 'plants', 'questions', 'env']

// ── полнота анкеты ───────────────────────────────────────────────────────────────────────────

export interface MissingItem {
  /** Ключ из `details.missing` контракта (или наш, если сервер такого не называет). */
  key: string
  /** Экран, на который ведёт «Вернуться». */
  screen: string
  /** Уточнение к подписи: «осталось 3». */
  note?: string
}

/** Что не дотянуто до отправки. Порядок как в анкете. */
export function missingItems(state: MoodState): MissingItem[] {
  const out: MissingItem[] = []
  const dirLeft = DIRECTIONS.filter((d) => !rateValid(state.dirs[d.n]))
  if (dirLeft.length) {
    out.push({ key: 'directions', screen: `dir-${dirLeft[0].n}`, note: `осталось ${dirLeft.length}` })
  }
  for (const kind of REQUIRED_PHOTOS) {
    if (!state.photos[kind]) out.push({ key: `photos.${kind}`, screen: 'photos' })
  }
  if (heightValue(state) === null) out.push({ key: 'height_cm', screen: 'photos' })
  const drapeLeft = DRAPING.filter((q) => !state.draping[q.key])
  if (drapeLeft.length) out.push({ key: 'draping', screen: `drape-${DRAPING.indexOf(drapeLeft[0]) + 1}` })
  const plantLeft = state.order.plants.filter((s) => !rateValid(state.plants[s]))
  if (plantLeft.length) {
    out.push({ key: 'plants', screen: `plant-${plantLeft[0]}`, note: `осталось ${plantLeft.length}` })
  }
  const qLeft = QUESTIONS.filter((q) => !questionValid(q.id, state.questions[q.id]))
  if (qLeft.length) out.push({ key: 'questions', screen: `q-${qLeft[0].id}` })
  const valid = state.spaces.filter(spaceValid)
  if (!valid.length || valid.length !== state.spaces.length) {
    const firstBad = state.spaces.find((s) => !spaceValid(s))
    out.push({ key: 'env', screen: firstBad ? `env-${firstBad.space}` : 'env-space' })
  } else if (!state.atmosphere) {
    out.push({ key: 'env', screen: 'env-atmo' })
  }
  return out
}
