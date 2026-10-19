/**
 * Состояние анкеты v2.4 на странице и его перевод в разделы контракта (и обратно).
 *
 * Правило сохранения: каждый раздел уходит ЦЕЛИКОМ (бэк мержит по разделам). Любой вопрос можно
 * пропустить (v2.4, правило 1), поэтому обязательных полей нет: в раздел идёт только то, что
 * человек выбрал или написал. Хвосты прошлого выбора (контексты после смены реакции, «своё» без
 * варианта «своё») бэк сам обнуляет, а не отвергает.
 */
import { reactive } from 'vue'
import type {
  AnimalPick,
  AnimalsOut,
  Answers,
  ColorPickOut,
  ColorsOut,
  DetailsOut,
  FinalOut,
  PlaceOut,
  PlantsOut,
  SectionKey,
  SelfAnswersOut,
  StyleOut,
} from './api'
import {
  ANIMALS,
  COLORS,
  COMPARISONS,
  DETAILS,
  DIRECTIONS,
  FAVORITE_COLORS_MAX,
  OBSERVATIONS,
  PLANTS,
  REACTIONS,
  REACTIONS_WITH_OCCASIONS,
  SELF,
  type PhotoKind,
  type Reaction,
  type SelfKey,
  type SpaceSlug,
} from './content'

export const TEXT_MAX = 300
export const OWN_MAX = 100
export const ANIMAL_OWN_MAX = 60
export const COLOR_OWN_MAX = 60
export const FEATURE_OTHER_MAX = 100
export const FINAL_MISSING_MAX = 500
export const MAX_ME = 2
export const MAX_WISH = 2
export const MAX_FEATURES = 3
export const MAX_PLACES = 2

export interface StyleState {
  reaction: Reaction | null
  occasions: string[]
  occasionOther: string
  wearing: string | null
  liked: string
  disliked: string
}

export interface SelfState {
  options: string[]
  own: string
  where: string[]
  tooMuch: string
}

export interface PlaceState {
  space: SpaceSlug
  variety: string | null
  own: string
  relevance: string | null
  atmosphere: string | null
  atmosphereOwn: string
  main: string[]
  mainOther: string
}

export interface ComparisonState {
  answer: string | null
  noticed: string
  confidence: string | null
}

export interface PlantState {
  relevance: string | null
  refine: string[]
  text: string
}

export interface AnimalState {
  slug: string
  /** Код типа кошки, 'own' (свой текст) или null. */
  catType: string | null
  /** Свободный текст уточнения (для кошки — при catType === 'own'). */
  note: string
}

export interface MoodState {
  styles: Record<number, StyleState>
  details: Partial<Record<'form' | 'texture' | 'decor', string>>
  self: Partial<Record<SelfKey, SelfState>>
  places: PlaceState[]
  /** Любимые оттенки по порядку выбора: код палитры или свой текст. Вместе не больше трёх. */
  favorites: { slug?: string; own?: string }[]
  avoid: string
  comparisons: Record<string, ComparisonState>
  observations: Partial<Record<'black' | 'white' | 'metal', string>>
  portraitUse: boolean
  me: AnimalState[]
  wish: AnimalState[]
  animalOwn: string
  animalNone: boolean
  features: string[]
  featureOther: string
  animalText: string
  /** Выбранные растения: смысл и уточнения только у выбранных (v2.4, шаг 8). */
  plants: Record<string, PlantState>
  plantOwn: string
  plantNone: boolean
  finalMissing: string
  finalMain: string
  /** Рост в v2.4 не спрашиваем; поле осталось для общего стора сохранений. */
  height: string
  photos: Partial<Record<PhotoKind, { w: number; h: number }>>
  order: { animals: string[]; plants: string[] }
}

export function emptyStyle(): StyleState {
  return { reaction: null, occasions: [], occasionOther: '', wearing: null, liked: '', disliked: '' }
}

export function emptySelf(): SelfState {
  return { options: [], own: '', where: [], tooMuch: '' }
}

export function emptyComparison(): ComparisonState {
  return { answer: null, noticed: '', confidence: null }
}

export function emptyPlant(): PlantState {
  return { relevance: null, refine: [], text: '' }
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
    styles: {},
    details: {},
    self: {},
    places: [],
    favorites: [],
    avoid: '',
    comparisons: {},
    observations: {},
    portraitUse: false,
    me: [],
    wish: [],
    animalOwn: '',
    animalNone: false,
    features: [],
    featureOther: '',
    animalText: '',
    plants: {},
    plantOwn: '',
    plantNone: false,
    finalMissing: '',
    finalMain: '',
    height: '',
    photos: {},
    order: { animals: ANIMALS.map((a) => a.slug), plants: PLANTS.map((p) => p.slug) },
  }
}

/** Рост v2.4 не собирает; функция осталась для общего стора сохранений. */
export function heightValue(state: MoodState): number | null {
  const raw = state.height.trim()
  return /^\d{3}$/.test(raw) ? Number(raw) : null
}

// ── сериализация разделов ────────────────────────────────────────────────────────────────────

function clip(s: string, max: number): string {
  return s.trim().slice(0, max)
}

function stylesOut(state: MoodState): StyleOut[] {
  const out: StyleOut[] = []
  for (const d of DIRECTIONS) {
    const a = state.styles[d.n]
    if (!a) continue
    const liked = clip(a.liked, TEXT_MAX)
    const disliked = clip(a.disliked, TEXT_MAX)
    if (!a.reaction && !liked && !disliked) continue
    const withOccasions = !!a.reaction && REACTIONS_WITH_OCCASIONS.includes(a.reaction)
    const occasions = withOccasions ? [...a.occasions] : []
    out.push({
      n: d.n,
      reaction: a.reaction,
      occasions,
      occasion_other: occasions.includes('other') ? clip(a.occasionOther, OWN_MAX) || null : null,
      wearing: a.reaction === 'self_style' ? a.wearing : null,
      liked,
      disliked,
    })
  }
  return out
}

function detailsOut(state: MoodState): DetailsOut {
  const out: DetailsOut = {}
  for (const d of DETAILS) {
    const v = state.details[d.key]
    if (v) out[d.key] = v
  }
  return out
}

function selfOut(state: MoodState): SelfAnswersOut {
  const out: SelfAnswersOut = {}
  for (const q of SELF) {
    const a = state.self[q.key]
    if (!a || !a.options.length) continue
    const row: SelfAnswersOut[SelfKey] = {
      options: [...a.options],
      own: a.options.includes('own') ? clip(a.own, OWN_MAX) || null : null,
    }
    if (q.key === 'S2') row.where = [...a.where]
    if (q.key === 'S7') row.too_much = clip(a.tooMuch, TEXT_MAX) || null
    out[q.key] = row
  }
  return out
}

function placesOut(state: MoodState): PlaceOut[] {
  return state.places.map((p) => ({
    space: p.space,
    variety: p.variety,
    own: p.variety === 'own' ? clip(p.own, OWN_MAX) || null : null,
    relevance: p.relevance,
    atmosphere: p.atmosphere,
    atmosphere_own: p.atmosphere === 'own' ? clip(p.atmosphereOwn, OWN_MAX) || null : null,
    main: [...p.main],
    main_other: p.main.includes('other') ? clip(p.mainOther, OWN_MAX) || null : null,
  }))
}

function colorsOut(state: MoodState): ColorsOut {
  const favorite: ColorPickOut[] = []
  for (const f of state.favorites.slice(0, FAVORITE_COLORS_MAX)) {
    if (f.slug && COLORS.some((c) => c.value === f.slug)) favorite.push({ slug: f.slug })
    else if (f.own && clip(f.own, COLOR_OWN_MAX)) favorite.push({ own: clip(f.own, COLOR_OWN_MAX) })
  }
  const comparisons = COMPARISONS.filter((c) => {
    const a = state.comparisons[c.id]
    return a && (a.answer || a.confidence || a.noticed.trim())
  }).map((c) => {
    const a = state.comparisons[c.id]
    return { id: c.id, answer: a.answer, noticed: clip(a.noticed, TEXT_MAX), confidence: a.confidence }
  })
  const observations: Record<string, string> = {}
  for (const o of OBSERVATIONS) {
    const v = state.observations[o.key]
    if (v) observations[o.key] = v
  }
  return { favorite, avoid: clip(state.avoid, TEXT_MAX), comparisons, observations }
}

function pickOut(a: AnimalState): AnimalPick {
  if (a.slug === 'koshka') {
    if (a.catType === 'own') return { slug: a.slug, type: clip(a.note, ANIMAL_OWN_MAX) || null }
    return { slug: a.slug, type: a.catType }
  }
  return { slug: a.slug, type: clip(a.note, ANIMAL_OWN_MAX) || null }
}

// «Никого» и «Ни одно» сервер не принимает вместе с выбором (422 на весь раздел): экраны снимают
// одно другим, а здесь страховка на случай рассинхрона.
function animalsOut(state: MoodState): AnimalsOut {
  const none = state.animalNone
  return {
    me: none ? [] : state.me.map(pickOut),
    wish: none ? [] : state.wish.map(pickOut),
    own: state.animalNone ? null : clip(state.animalOwn, ANIMAL_OWN_MAX) || null,
    none: state.animalNone,
    features: [...state.features],
    feature_other: state.features.includes('other')
      ? clip(state.featureOther, FEATURE_OTHER_MAX) || null
      : null,
    text: clip(state.animalText, TEXT_MAX),
  }
}

function plantsOut(state: MoodState): PlantsOut {
  return {
    items: state.order.plants
      .filter((slug) => !state.plantNone && state.plants[slug])
      .map((slug) => {
        const p = state.plants[slug]
        return { slug, relevance: p.relevance, refine: [...p.refine], text: clip(p.text, TEXT_MAX) }
      }),
    own: state.plantNone ? null : clip(state.plantOwn, OWN_MAX) || null,
    none: state.plantNone,
  }
}

function finalOut(state: MoodState): FinalOut {
  return {
    missing: clip(state.finalMissing, FINAL_MISSING_MAX),
    main_association: clip(state.finalMain, TEXT_MAX),
  }
}

/** Раздел целиком в форме контракта. `undefined` — сохранять пока нечего. */
export function serializeSection(state: MoodState, key: SectionKey): Answers[SectionKey] | undefined {
  switch (key) {
    case 'styles': {
      const v = stylesOut(state)
      return v.length ? v : undefined
    }
    case 'details': {
      const v = detailsOut(state)
      return Object.keys(v).length ? v : undefined
    }
    case 'self_answers': {
      const v = selfOut(state)
      return Object.keys(v).length ? v : undefined
    }
    case 'places':
      return placesOut(state)
    case 'colors':
      return colorsOut(state)
    case 'photo':
      return { portrait_use: state.portraitUse }
    case 'animals':
      return animalsOut(state)
    case 'plants':
      return plantsOut(state)
    case 'final':
      return finalOut(state)
  }
}

// ── гидратация из черновика ──────────────────────────────────────────────────────────────────

function str(v: unknown): string {
  return typeof v === 'string' ? v : ''
}

function strOrNull(v: unknown): string | null {
  return typeof v === 'string' ? v : null
}

function strArr(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []
}

function obj(v: unknown): Record<string, unknown> {
  return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : {}
}

function pickIn(p: unknown): AnimalState | null {
  const o = obj(p)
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

/** Разделы черновика → состояние страницы. Неизвестные поля и коды молча отбрасываются. */
export function hydrateSection(state: MoodState, key: SectionKey, value: unknown): void {
  if (value === null || value === undefined) return
  switch (key) {
    case 'styles': {
      if (!Array.isArray(value)) return
      for (const raw of value) {
        const o = obj(raw)
        const n = typeof o.n === 'number' ? o.n : NaN
        if (!DIRECTIONS.some((d) => d.n === n)) continue
        const reaction = REACTIONS.find((r) => r.value === o.reaction)?.value ?? null
        state.styles[n] = {
          reaction,
          occasions: strArr(o.occasions),
          occasionOther: str(o.occasion_other),
          wearing: strOrNull(o.wearing),
          liked: str(o.liked),
          disliked: str(o.disliked),
        }
      }
      return
    }
    case 'details': {
      const o = obj(value)
      for (const d of DETAILS) {
        const v = o[d.key]
        if (typeof v === 'string' && d.options.some((x) => x.value === v)) state.details[d.key] = v
      }
      return
    }
    case 'self_answers': {
      const o = obj(value)
      for (const q of SELF) {
        const a = obj(o[q.key])
        const options = strArr(a.options).filter((x) => q.options.some((opt) => opt.value === x))
        if (!options.length) continue
        state.self[q.key] = {
          options,
          own: str(a.own),
          where: strArr(a.where),
          tooMuch: str(a.too_much),
        }
      }
      return
    }
    case 'places': {
      if (!Array.isArray(value)) return
      state.places = value
        .map(obj)
        .filter((p) => typeof p.space === 'string')
        .slice(0, MAX_PLACES)
        .map((p) => ({
          space: p.space as SpaceSlug,
          variety: strOrNull(p.variety),
          own: str(p.own),
          relevance: strOrNull(p.relevance),
          atmosphere: strOrNull(p.atmosphere),
          atmosphereOwn: str(p.atmosphere_own),
          main: strArr(p.main),
          mainOther: str(p.main_other),
        }))
      return
    }
    case 'colors': {
      const o = obj(value)
      state.favorites = (Array.isArray(o.favorite) ? o.favorite : [])
        .map(obj)
        .map((f) => (typeof f.slug === 'string' ? { slug: f.slug } : { own: str(f.own) }))
        .filter((f) => f.slug || f.own)
        .slice(0, FAVORITE_COLORS_MAX)
      state.avoid = str(o.avoid)
      for (const raw of Array.isArray(o.comparisons) ? o.comparisons : []) {
        const c = obj(raw)
        const id = str(c.id)
        if (!COMPARISONS.some((x) => x.id === id)) continue
        state.comparisons[id] = {
          answer: strOrNull(c.answer),
          noticed: str(c.noticed),
          confidence: strOrNull(c.confidence),
        }
      }
      const obs = obj(o.observations)
      for (const ob of OBSERVATIONS) {
        const v = obs[ob.key]
        if (typeof v === 'string' && ob.options.some((x) => x.value === v)) state.observations[ob.key] = v
      }
      return
    }
    case 'photo':
      state.portraitUse = obj(value).portrait_use === true
      return
    case 'animals': {
      const o = obj(value)
      state.me = (Array.isArray(o.me) ? o.me : []).map(pickIn).filter(Boolean).slice(0, MAX_ME) as AnimalState[]
      state.wish = (Array.isArray(o.wish) ? o.wish : []).map(pickIn).filter(Boolean).slice(0, MAX_WISH) as AnimalState[]
      state.animalOwn = str(o.own)
      state.animalNone = o.none === true
      state.features = strArr(o.features).slice(0, MAX_FEATURES)
      state.featureOther = str(o.feature_other)
      state.animalText = str(o.text)
      return
    }
    case 'plants': {
      const o = obj(value)
      for (const raw of Array.isArray(o.items) ? o.items : []) {
        const p = obj(raw)
        const slug = str(p.slug)
        if (!PLANTS.some((x) => x.slug === slug)) continue
        state.plants[slug] = { relevance: strOrNull(p.relevance), refine: strArr(p.refine), text: str(p.text) }
      }
      state.plantOwn = str(o.own)
      state.plantNone = o.none === true
      return
    }
    case 'final': {
      const o = obj(value)
      state.finalMissing = str(o.missing)
      state.finalMain = str(o.main_association)
      return
    }
  }
}

export const SECTION_KEYS: SectionKey[] = [
  'styles',
  'details',
  'self_answers',
  'places',
  'colors',
  'photo',
  'animals',
  'plants',
  'final',
]

// ── полнота анкеты ───────────────────────────────────────────────────────────────────────────

export interface MissingItem {
  /** Ключ из `details.missing` контракта (или наш, если сервер такого не называет). */
  key: string
  /** Экран, на который ведёт «Вернуться». */
  screen: string
  /** Уточнение к подписи: «осталось 3». */
  note?: string
}

/** В анкете v2.4 обязательного нет: любой вопрос и фото можно пропустить. */
export function missingItems(_state: MoodState): MissingItem[] {
  return []
}
