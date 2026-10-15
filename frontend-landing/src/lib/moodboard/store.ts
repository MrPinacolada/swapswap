/**
 * Автосохранение анкеты, очередь недоставленного, события экранов и цели Метрики.
 *
 * Как сохраняется (спека §4а, ТЗ §3):
 *  - каждый ответ кладёт свой раздел ЦЕЛИКОМ в `pending` и сразу пытается отправить PATCH;
 *  - `pending` зеркалится в localStorage (`swap.moodboard.pending`): только разделы ответов,
 *    рост, шаг и события. Контактов там нет никогда: заявка с контактами уходит одним POST и в
 *    очередь не попадает;
 *  - сеть упала — `pending` остаётся, над анкетой тонкая полоска «не сохранилось, пробую ещё»,
 *    повтор с нарастающей паузой, по событию `online` и с любым следующим ответом;
 *  - в полёте всегда один PATCH: новые ответы за это время копятся и уходят следом.
 *
 * Отказ 422 (бэк не принял форму раздела) не должен отравить очередь: иначе одна кривая строка
 * блокировала бы все будущие сохранения. Пачку из нескольких разделов при 422 разбираем по
 * одному и выбрасываем только тот раздел, который бэк отверг сам по себе. Разделы пишутся
 * целиком, так что следующий ответ в этом разделе отправит его заново.
 */
import { inject, reactive, ref, type InjectionKey } from 'vue'
import type { PhotoKind } from './content'
import { reachGoal, type Goal } from '../analytics'
import {
  EVENTS_PER_PATCH,
  MoodApiError,
  NetworkError,
  patchApplication,
  type Answers,
  type Draft,
  type MoodEvent,
  type PatchIn,
  type SectionKey,
} from './api'
import {
  createState,
  heightValue,
  hydrateSection,
  resetState,
  SECTION_KEYS,
  serializeSection,
  type MoodState,
} from './model'

// v2.4: новый ключ, чтобы недосланные ответы прежней анкеты не ушли в новую.
const PENDING_KEY = 'swap.moodboard.pending.v24'
const GOALS_KEY = 'swap.moodboard.goals'

interface Pending {
  answers: Answers
  height_cm?: number
  step?: number
  events: MoodEvent[]
}

function emptyPending(): Pending {
  return { answers: {}, events: [] }
}

function readPending(): Pending {
  try {
    const raw = localStorage.getItem(PENDING_KEY)
    if (!raw) return emptyPending()
    const p = JSON.parse(raw) as Partial<Pending>
    return {
      answers: p.answers && typeof p.answers === 'object' ? p.answers : {},
      height_cm: typeof p.height_cm === 'number' ? p.height_cm : undefined,
      step: typeof p.step === 'number' ? p.step : undefined,
      events: Array.isArray(p.events) ? p.events.slice(-1000) : [],
    }
  } catch {
    return emptyPending()
  }
}

function writePending(p: Pending): void {
  try {
    if (isEmpty(p)) localStorage.removeItem(PENDING_KEY)
    else localStorage.setItem(PENDING_KEY, JSON.stringify(p))
  } catch {
    /* приватный режим или квота: очередь живёт только в памяти этой вкладки */
  }
}

function isEmpty(p: Pending): boolean {
  return (
    Object.keys(p.answers).length === 0 &&
    p.height_cm === undefined &&
    p.step === undefined &&
    p.events.length === 0
  )
}

/** Более новое (`top`) поверх старого (`base`): разделы заменяются, события копятся по порядку. */
function mergePending(base: Pending, top: Pending): Pending {
  return {
    answers: { ...base.answers, ...top.answers },
    height_cm: top.height_cm ?? base.height_cm,
    step: Math.max(base.step ?? 0, top.step ?? 0) || undefined,
    events: [...base.events, ...top.events],
  }
}

// ── цели Метрики без дублей ──────────────────────────────────────────────────────────────────

function sentGoals(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(GOALS_KEY) ?? '[]') as string[])
  } catch {
    return new Set()
  }
}

/** Одна цель на шаг на анкету: возврат к черновику и «Назад-Дальше» её не повторяют. */
export function reachMoodGoal(goal: Goal): void {
  const sent = sentGoals()
  if (sent.has(goal)) return
  sent.add(goal)
  try {
    localStorage.setItem(GOALS_KEY, JSON.stringify([...sent]))
  } catch {
    /* без памяти цель может уйти повторно на следующем визите; это лучше, чем не уйти вовсе */
  }
  reachGoal(goal)
}

/** После отправки анкеты счёт начинается заново: следующая анкета в этом браузере — новая. */
export function resetMoodGoals(): void {
  try {
    localStorage.removeItem(GOALS_KEY)
  } catch {
    /* ignore */
  }
}

// ── стор ─────────────────────────────────────────────────────────────────────────────────────

export type SaveState = 'idle' | 'saving' | 'retrying'

export function createMoodboardStore() {
  const state: MoodState = createState()
  /** Превью загруженных в этой вкладке фото (object URL сжатого файла). После перезагрузки их
   *  нет: бэк фото наружу не отдаёт, и слот показывает «Загружено» без картинки. */
  const previews = reactive<Partial<Record<PhotoKind, string>>>({})
  /** Заявка создана и кука стоит: можно слать PATCH. */
  const active = ref(false)
  /** Максимум достигнутого шага (контракт `step`). */
  const maxStep = ref(0)
  const saveState = ref<SaveState>('idle')
  /** Бэк ответил 404 на сохранение: черновик истёк или отправлен из другой вкладки. */
  const lost = ref(false)
  /** Хотя бы одно сохранение этого черновика прошло. Нужно странице, чтобы отличить «черновик
   *  истёк» от «черновика и не было»: на honeypot и слишком быструю форму бэк отвечает 201 без
   *  куки, и первый же PATCH получает 404 (контракт, бэкенд-линия 10.10). */
  const confirmed = ref(false)

  let pending = emptyPending()
  let inflight = false
  let retryTimer: number | undefined
  let retryDelay = 2000
  /** События до создания заявки (интро, заявка): шлём с первым PATCH после неё. */
  let preEvents: MoodEvent[] = []
  const textTimers = new Map<string, number>()

  function persist(): void {
    writePending(pending)
  }

  /** Разделы, рост и шаг из черновика сервера, затем поверх — неотправленное из прошлого визита. */
  function hydrate(draft: Draft, restorePending: boolean): void {
    for (const key of SECTION_KEYS) hydrateSection(state, key, draft.answers[key])
    if (draft.height_cm) state.height = String(draft.height_cm)
    state.photos = {}
    for (const p of draft.photos) state.photos[p.kind] = { w: p.w, h: p.h }
    if (draft.metaphor_order.animals.length === 12) state.order.animals = [...draft.metaphor_order.animals]
    if (draft.metaphor_order.plants.length === 10) state.order.plants = [...draft.metaphor_order.plants]
    maxStep.value = Math.max(maxStep.value, draft.step)

    if (restorePending) {
      const stale = readPending()
      for (const key of SECTION_KEYS) hydrateSection(state, key, stale.answers[key])
      if (stale.height_cm) state.height = String(stale.height_cm)
      if (stale.step) maxStep.value = Math.max(maxStep.value, stale.step)
      pending = mergePending(stale, pending)
      persist()
    }
  }

  /** Черновик создан заново: всё, что лежало в очереди от прошлой анкеты, к этой не относится. */
  function start(draft: Draft): void {
    pending = emptyPending()
    persist()
    resetState(state)
    for (const kind of Object.keys(previews) as PhotoKind[]) setPreview(kind, null)
    maxStep.value = 0
    hydrate(draft, false)
    active.value = true
    lost.value = false
    confirmed.value = false
    if (preEvents.length) {
      pending.events.push(...preEvents)
      preEvents = []
      persist()
    }
  }

  function resume(draft: Draft): void {
    hydrate(draft, true)
    active.value = true
    lost.value = false
    // Черновик пришёл GET'ом по куке: он точно существовал.
    confirmed.value = true
    preEvents = []
    void flush()
  }

  /** Анкета отправлена, кука погашена сервером: больше ничего не шлём. */
  function finish(): void {
    active.value = false
    window.clearTimeout(retryTimer)
    for (const t of textTimers.values()) window.clearTimeout(t)
    textTimers.clear()
    saveState.value = 'idle'
    dropPending()
  }

  /** Ничего не шлём и очередь чистим: черновика больше нет (404 на старте или после отправки). */
  function dropPending(): void {
    pending = emptyPending()
    persist()
  }

  function event(kind: MoodEvent['kind'], screen: string): void {
    const e: MoodEvent = { kind, screen: screen.slice(0, 40), at: new Date().toISOString() }
    if (!active.value) {
      preEvents.push(e)
      return
    }
    pending.events.push(e)
    persist()
  }

  /** Раздел целиком в очередь. `debounce` — для набора текста: не PATCH на каждую букву. */
  function saveSection(key: SectionKey, debounce = 0): void {
    const value = serializeSection(state, key)
    if (value === undefined) return
    ;(pending.answers as Record<string, unknown>)[key] = value
    persist()
    schedule(key, debounce)
  }

  function saveHeight(value: number, debounce = 0): void {
    pending.height_cm = value
    persist()
    schedule('height', debounce)
  }

  /** События экранов копятся и уходят пачкой: PATCH на каждый вход в экран был бы лишним. */
  function flushSoon(): void {
    schedule('events', 1500)
  }

  /** Шаг только растёт: «Назад» его не уменьшает (ТЗ §3). */
  function reachStep(step: number): void {
    if (step <= maxStep.value) return
    maxStep.value = step
    pending.step = step
    persist()
  }

  function schedule(tag: string, debounce: number): void {
    if (!debounce) {
      void flush()
      return
    }
    window.clearTimeout(textTimers.get(tag))
    textTimers.set(
      tag,
      window.setTimeout(() => {
        textTimers.delete(tag)
        void flush()
      }, debounce),
    )
  }

  /** Срезает из очереди то, что уйдёт одним PATCH (события пачками по 200). */
  function takeSnapshot(): Pending {
    const snap: Pending = {
      answers: pending.answers,
      height_cm: pending.height_cm,
      step: pending.step,
      events: pending.events.slice(0, EVENTS_PER_PATCH),
    }
    pending = { answers: {}, events: pending.events.slice(EVENTS_PER_PATCH) }
    return snap
  }

  function body(p: Pending): PatchIn {
    const out: PatchIn = {}
    if (Object.keys(p.answers).length) out.answers = p.answers
    if (p.height_cm !== undefined) out.height_cm = p.height_cm
    if (p.step !== undefined) out.step = p.step
    if (p.events.length) out.events = p.events
    return out
  }

  function scheduleRetry(): void {
    window.clearTimeout(retryTimer)
    retryTimer = window.setTimeout(() => void flush(), retryDelay)
    retryDelay = Math.min(retryDelay * 2, 30000)
  }

  /** 422 на пачке: шлём по частям, отвергнутое выбрасываем (см. шапку файла). */
  async function salvage(snap: Pending): Promise<void> {
    const parts: Pending[] = []
    const meta: Pending = { answers: {}, height_cm: snap.height_cm, step: snap.step, events: snap.events }
    if (!isEmpty(meta)) parts.push(meta)
    for (const key of Object.keys(snap.answers) as SectionKey[]) {
      parts.push({ answers: { [key]: snap.answers[key] } as Answers, events: [] })
    }
    if (parts.length <= 1) {
      console.warn('[moodboard] save rejected', snap)
      return
    }
    for (const part of parts) {
      try {
        await patchApplication(body(part))
      } catch (e) {
        if (e instanceof MoodApiError && e.status === 422) {
          console.warn('[moodboard] section rejected', Object.keys(part.answers))
          continue
        }
        // Сеть или 5xx посреди разбора: остаток возвращаем в очередь.
        pending = mergePending(part, pending)
        throw e
      }
    }
  }

  async function flush(): Promise<void> {
    if (!active.value || lost.value || inflight || isEmpty(pending)) return
    inflight = true
    window.clearTimeout(retryTimer)
    if (saveState.value === 'idle') saveState.value = 'saving'
    const snap = takeSnapshot()
    persist()
    try {
      await patchApplication(body(snap))
      retryDelay = 2000
      saveState.value = 'idle'
      confirmed.value = true
    } catch (e) {
      if (e instanceof MoodApiError && e.status === 404) {
        markLost()
        saveState.value = 'idle'
      } else if (e instanceof MoodApiError && e.status === 422) {
        try {
          await salvage(snap)
          saveState.value = 'idle'
        } catch {
          saveState.value = 'retrying'
          scheduleRetry()
        }
      } else {
        // Сеть, 429, 5xx: возвращаем снимок в очередь под более новыми ответами.
        if (!(e instanceof NetworkError)) console.warn('[moodboard] save failed', e)
        pending = mergePending(snap, pending)
        saveState.value = 'retrying'
        scheduleRetry()
      }
    } finally {
      inflight = false
      persist()
    }
    // Пока летел запрос, могли прийти новые ответы.
    if (!lost.value && saveState.value !== 'retrying' && !isEmpty(pending)) void flush()
  }

  /** Перед отправкой: всё из очереди должно доехать. `false` — не доехало. */
  async function flushAll(): Promise<boolean> {
    for (const t of textTimers.values()) window.clearTimeout(t)
    textTimers.clear()
    for (let i = 0; i < 6 && !isEmpty(pending) && !lost.value; i++) {
      while (inflight) await new Promise((r) => window.setTimeout(r, 50))
      saveState.value = 'idle'
      await flush()
      // flush() меняет состояние асинхронно, сужение типа здесь TS не видит.
      if ((saveState.value as SaveState) === 'retrying') return false
    }
    while (inflight) await new Promise((r) => window.setTimeout(r, 50))
    return isEmpty(pending) && !lost.value
  }

  /** Сервер не видит раздела, который на странице есть (например, его отверг 422 раньше): кладём
   *  в очередь всё заново, разделы идемпотентны. */
  function resaveAll(): void {
    for (const key of SECTION_KEYS) {
      const value = serializeSection(state, key)
      if (value !== undefined) (pending.answers as Record<string, unknown>)[key] = value
    }
    const h = heightValue(state)
    if (h !== null) pending.height_cm = h
    persist()
  }

  /** Ответ ручек фото: берём из черновика только слоты, ответы на странице свежее сервера. */
  function setPhotos(draft: Draft): void {
    confirmed.value = true
    state.photos = {}
    for (const p of draft.photos) state.photos[p.kind] = { w: p.w, h: p.h }
  }

  function markLost(): void {
    lost.value = true
    active.value = false
    dropPending()
  }

  function onOnline(): void {
    retryDelay = 2000
    void flush()
  }

  function setPreview(kind: PhotoKind, url: string | null): void {
    const old = previews[kind]
    if (old) URL.revokeObjectURL(old)
    if (url) previews[kind] = url
    else delete previews[kind]
  }

  function dispose(): void {
    for (const url of Object.values(previews)) if (url) URL.revokeObjectURL(url)
    window.clearTimeout(retryTimer)
    for (const t of textTimers.values()) window.clearTimeout(t)
    textTimers.clear()
    window.removeEventListener('online', onOnline)
  }

  window.addEventListener('online', onOnline)

  return {
    state,
    previews,
    setPreview,
    active,
    maxStep,
    saveState,
    lost,
    confirmed,
    start,
    resume,
    finish,
    dropPending,
    event,
    saveSection,
    saveHeight,
    reachStep,
    flush,
    flushSoon,
    flushAll,
    setPhotos,
    markLost,
    resaveAll,
    dispose,
  }
}

export type MoodboardStore = ReturnType<typeof createMoodboardStore>

/** Стор раздаётся экранам через provide/inject: страница создаёт, экраны берут. */
export const MOOD_STORE: InjectionKey<MoodboardStore> = Symbol('moodboard-store')

export function useMood(): MoodboardStore {
  const store = inject(MOOD_STORE)
  if (!store) throw new Error('useMood() вне MoodboardPage')
  return store
}
