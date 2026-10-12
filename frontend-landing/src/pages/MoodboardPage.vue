<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, provide, ref, watch } from 'vue'
import '../components/moodboard/moodboard.css'
import LegalModal from '../components/LegalModal.vue'
import MbAnimalReason from '../components/moodboard/MbAnimalReason.vue'
import MbAnimalRefine from '../components/moodboard/MbAnimalRefine.vue'
import MbAnimals from '../components/moodboard/MbAnimals.vue'
import MbApply from '../components/moodboard/MbApply.vue'
import MbBoard from '../components/moodboard/MbBoard.vue'
import MbImage from '../components/moodboard/MbImage.vue'
import MbIntro from '../components/moodboard/MbIntro.vue'
import MbOptions from '../components/moodboard/MbOptions.vue'
import MbPhotos from '../components/moodboard/MbPhotos.vue'
import MbProgress from '../components/moodboard/MbProgress.vue'
import MbRate from '../components/moodboard/MbRate.vue'
import MbSpaces from '../components/moodboard/MbSpaces.vue'
import MbSubmit from '../components/moodboard/MbSubmit.vue'
import MbThanks from '../components/moodboard/MbThanks.vue'
import type { Goal } from '../lib/analytics'
import { legalLabel } from '../lib/legalDocs'
import { MERCHANT } from '../lib/merchant'
import { useLegalModal } from '../lib/useLegalModal'
import { getApplication, getStatus, type Draft } from '../lib/moodboard/api'
import {
  ATMOSPHERES,
  BLOCK_HINT,
  BOARD,
  DIRECTIONS,
  DRAPE_HINT,
  DRAPING,
  ENV_TEXT,
  LOAD_ERROR,
  LOST,
  NAV,
  PLANTS,
  PLANT_ASPIRATION,
  QUESTIONS,
  QUESTION_HINT,
  RATE_BOARD,
  RESUME,
  REQUIRED_PHOTOS,
  SAVE_STRIP,
  boardSrc,
  chipsOf,
  spaceBySlug,
  stepTitle,
  type Atmosphere,
  type Letter,
  type Question,
} from '../lib/moodboard/content'
import {
  OWN_MAX,
  emptyRate,
  heightValue,
  missingItems,
  questionValid,
  rateValid,
  spaceValid,
  type RateAnswer,
} from '../lib/moodboard/model'
import { preloadImage } from '../lib/moodboard/image'
import { buildScreens, minutesLeftLabel, type Screen } from '../lib/moodboard/screens'
import {
  MOOD_STORE,
  createMoodboardStore,
  reachMoodGoal,
  resetMoodGoals,
} from '../lib/moodboard/store'

/**
 * /mood — анкета «Твой мудборд» (docs/research/mood-2026-10-10, спека и contract.md).
 *
 * Страница — дирижёр: держит текущий экран, «Назад / Дальше», прогресс, события экранов и цели
 * Метрики. Ответы и их сохранение живут в сторе (lib/moodboard/store.ts), экраны со своей
 * логикой (фото, животные, отправка) — компоненты в components/moodboard/, простые экраны с
 * одним вопросом собраны прямо здесь из общих примитивов.
 *
 * Возврат (спека §4а): на открытии `GET /moodboard/application` по HttpOnly-куке. 200 — экран
 * «С возвращением», 404 — интро. Ссылок возврата и токенов в JS нет.
 */
const store = createMoodboardStore()
provide(MOOD_STORE, store)
const s = store.state
const { activeSlug } = useLegalModal()

type View = 'loading' | 'error' | 'resume' | 'lost' | 'flow' | 'thanks'
const view = ref<View>('loading')
const closed = ref(false)

const screens = computed(() => buildScreens(s))
const screenId = ref('intro')
let lastScreen: Screen = { id: 'intro', kind: 'intro', step: 0 }
const screen = computed<Screen>(() => screens.value.find((x) => x.id === screenId.value) ?? lastScreen)
watch(screen, (v) => {
  lastScreen = v
})
const index = computed(() => screens.value.findIndex((x) => x.id === screen.value.id))

const direction = ref<'fwd' | 'back'>('fwd')
/** Человек нажал «Дальше» на неполном экране: показать, чего не хватает. */
const tried = ref(false)
/** Пришли с экрана отправки по «Вернуться»: «Дальше» ведёт к следующему пропуску, а не по порядку. */
const returnToSubmit = ref(false)
const stage = ref<HTMLElement | null>(null)

// ── загрузка и возврат ───────────────────────────────────────────────────────────────────────

async function load() {
  view.value = 'loading'
  const [st, draft] = await Promise.allSettled([getStatus(), getApplication()])
  if (draft.status === 'rejected') {
    view.value = 'error'
    return
  }
  // Ручка статуса не ответила (сеть) — не закрываем набор вслепую: заявку проверит сам POST.
  closed.value = st.status === 'fulfilled' ? !st.value.enabled : false
  if (draft.value) {
    store.resume(draft.value)
    view.value = 'resume'
  } else {
    store.dropPending()
    show('intro', 'fwd')
  }
}

const resumeStep = computed(() => Math.min(Math.max(store.maxStep.value, 2), 8))

/** Шаг из куки, внутри него первый неотвеченный экран. Фото и сетку животных открываем как
 *  есть: там «готово» не определить (фото можно отложить, животных можно не выбирать). */
function resumeTarget(): string {
  for (const sc of screens.value) {
    if (sc.step < resumeStep.value || sc.step === 9) continue
    if (sc.kind === 'photos' || sc.kind === 'animals-grid') return sc.id
    if (sc.kind === 'animal' || sc.kind === 'animals-why') continue
    if (!isDone(sc)) return sc.id
  }
  return 'submit'
}

function continueDraft() {
  show(resumeTarget(), 'fwd')
}

function restart() {
  closed.value = false
  store.dropPending()
  show('intro', 'fwd')
}

watch(store.lost, (lost) => {
  if (!lost) return
  // Ни одно сохранение не прошло: черновика и не было (honeypot или форма быстрее 3 с — бэк
  // отвечает 201 без куки). Тихо на интро, без «черновик не нашёлся» про то, чего не было.
  if (!store.confirmed.value) {
    show('intro', 'back')
    return
  }
  view.value = 'lost'
})

// ── навигация ────────────────────────────────────────────────────────────────────────────────

function show(id: string, dir: 'fwd' | 'back') {
  direction.value = dir
  tried.value = false
  window.scrollTo({ top: 0 })
  screenId.value = id
  view.value = 'flow'
  const sc = screens.value.find((x) => x.id === id)
  if (sc) onEnter(sc)
}

// Цели шагов уходят только после первого удачного сохранения (tester L7): на honeypot и
// слишком быструю форму бэк отвечает «как будто 201», и без этой задержки бот успевал
// засчитать `moodboard_step_1` до первого 404.
const pendingGoals: Goal[] = []
function sendGoals() {
  if (!store.confirmed.value) return
  while (pendingGoals.length) reachMoodGoal(pendingGoals.shift() as Goal)
}
watch(store.confirmed, (ok) => {
  if (ok) sendGoals()
  else pendingGoals.length = 0
})

function onEnter(sc: Screen) {
  if (sc.id === 'submit') returnToSubmit.value = false
  // Первая доска направлений грузится, пока человек заполняет заявку: дальше её подгружает сама
  // доска, по одной вперёд.
  if (sc.kind === 'apply') preloadImage(boardSrc(1))
  store.event('enter', sc.id)
  if (store.active.value && sc.step >= 2) {
    // Цель шага N уходит, когда человек впервые попал на шаг N + 1 (или на отправку после 8-го).
    const prev = Math.max(store.maxStep.value, 1)
    for (let j = prev; j < Math.min(sc.step, 9); j++) pendingGoals.push(`moodboard_step_${j}` as Goal)
    sendGoals()
    if (sc.step <= 8) store.reachStep(sc.step)
  }
  store.flushSoon()
}

function onAfterEnter() {
  // Фокус на заголовок нового экрана: скринридер читает его, Tab идёт с начала экрана.
  stage.value?.querySelector<HTMLElement>('.mb-focus')?.focus({ preventScroll: true })
}

function isDone(sc: Screen): boolean {
  const key = sc.key ?? ''
  switch (sc.kind) {
    case 'dir':
      return rateValid(s.dirs[Number(key)])
    case 'photos':
      return REQUIRED_PHOTOS.every((k) => !!s.photos[k]) && heightValue(s) !== null
    case 'drape':
      return !!s.draping[key as keyof typeof s.draping]
    case 'plant':
      return rateValid(s.plants[key])
    case 'plant-asp':
      return !!s.plants[key]?.aspiration
    case 'q':
      return questionValid(key, s.questions[key])
    case 'env-space':
      return s.spaces.length > 0
    case 'env-variety': {
      const sp = s.spaces.find((x) => x.space === key)
      return !!sp && spaceValid(sp)
    }
    case 'env-atmo':
      return !!s.atmosphere
    default:
      return true
  }
}

const canNext = computed(() => {
  const sc = screen.value
  if (sc.kind === 'q' && sc.key === '7') return true
  return isDone(sc)
})

/** Раздел, который пишет экран: при уходе вперёд он отправляется ещё раз целиком. Так раздел
 *  появляется на сервере, даже если человек ничего не менял (животных можно не выбирать). */
function saveFor(sc: Screen) {
  switch (sc.kind) {
    case 'dir':
      return store.saveSection('directions')
    case 'drape':
      return store.saveSection('draping')
    case 'animals-grid':
    case 'animal':
    case 'animals-why':
      return store.saveSection('animals')
    case 'plant':
    case 'plant-asp':
      return store.saveSection('plants')
    case 'q':
      if (sc.key === '7' && !s.questions['7']) s.questions['7'] = []
      return store.saveSection('questions')
    case 'env-space':
    case 'env-variety':
    case 'env-atmo':
      return store.saveSection('env')
    case 'photos': {
      const h = heightValue(s)
      if (h !== null) store.saveHeight(h)
      return
    }
  }
}

async function next(skip = false) {
  const sc = screen.value
  if (!skip && !canNext.value) {
    tried.value = true
    await nextTick()
    stage.value?.querySelector<HTMLElement>('[aria-invalid="true"], .mb-error')?.scrollIntoView({
      block: 'center',
      behavior: reduceMotion() ? 'auto' : 'smooth',
    })
    return
  }
  store.event('done', sc.id)
  saveFor(sc)
  if (returnToSubmit.value) {
    const rest = missingItems(s).filter((m) => m.screen !== sc.id)
    show(rest.length ? rest[0].screen : 'submit', 'fwd')
    return
  }
  const list = screens.value
  const i = list.findIndex((x) => x.id === sc.id)
  const target = list[i + 1]
  if (target) show(target.id, 'fwd')
}

function back() {
  const i = index.value
  if (i <= 0) return
  show(screens.value[i - 1].id, 'back')
}

const canBack = computed(() => {
  const sc = screen.value
  if (sc.kind === 'intro') return false
  // После создания заявки назад к форме нельзя: повторный POST создал бы вторую заявку.
  if (store.active.value && (sc.id === 'dir-1' || sc.kind === 'apply')) return false
  return true
})

function reduceMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

// ── события экранов, создающих и закрывающих заявку ─────────────────────────────────────────

function onStart() {
  reachMoodGoal('moodboard_start')
  store.event('done', 'intro')
  show('apply', 'fwd')
}

function onCreated(draft: Draft) {
  store.start(draft)
  store.event('done', 'apply')
  show('dir-1', 'fwd')
}

function onSubmitted() {
  reachMoodGoal('moodboard_done')
  resetMoodGoals()
  store.finish()
  window.scrollTo({ top: 0 })
  view.value = 'thanks'
}

function gotoFromSubmit(id: string) {
  returnToSubmit.value = true
  show(id, 'back')
}

// ── ответы простых экранов ───────────────────────────────────────────────────────────────────

const dirOf = (sc: Screen) => DIRECTIONS.find((d) => String(d.n) === sc.key)
const plantOf = (sc: Screen) => PLANTS.find((p) => p.slug === sc.key)
const drapeOf = (sc: Screen) => DRAPING.find((q) => q.key === sc.key)
const questionOf = (sc: Screen) => QUESTIONS.find((q) => q.id === sc.key)

function onDir(n: number, value: RateAnswer, typing: boolean) {
  s.dirs[n] = value
  store.saveSection('directions', typing ? 800 : 0)
}

function onPlant(slug: string, value: RateAnswer, typing: boolean) {
  const prev = s.plants[slug]
  s.plants[slug] = { ...value, aspiration: value.mark === 'love' ? (prev?.aspiration ?? null) : null }
  store.saveSection('plants', typing ? 800 : 0)
}

function onAspiration(slug: string, v: string | string[]) {
  const p = s.plants[slug]
  if (!p) return
  p.aspiration = v === 'me' || v === 'wish' ? v : null
  store.saveSection('plants')
}

function onDrape(key: string, v: string | string[]) {
  s.draping[key as keyof typeof s.draping] = String(v)
  store.saveSection('draping')
}

/** Варианты вопроса перемешиваются один раз за визит: «Назад» не должен их перетасовывать. */
const shuffled = new Map<string, Question['options']>()
function optionsFor(q: Question): { value: string; label: string }[] {
  let opts = shuffled.get(q.id)
  if (!opts) {
    opts = [...q.options]
    for (let i = opts.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1))
      ;[opts[i], opts[j]] = [opts[j], opts[i]]
    }
    shuffled.set(q.id, opts)
  }
  return opts.map((o) => ({ value: o.letter, label: o.label }))
}

function onQuestion(id: string, v: string | string[]) {
  s.questions[id] = (Array.isArray(v) ? v : [v]) as Letter[]
  store.saveSection('questions')
}

function spaceState(slug: string | undefined) {
  return s.spaces.find((x) => x.space === slug)
}

function onVariety(slug: string, v: string | string[]) {
  const sp = spaceState(slug)
  if (!sp) return
  sp.variety = String(v)
  store.saveSection('env')
}

function onVarietyOwn(slug: string, e: Event) {
  const sp = spaceState(slug)
  if (!sp) return
  sp.own = (e.target as HTMLInputElement).value.slice(0, OWN_MAX)
  store.saveSection('env', 800)
}

function onAtmosphere(v: string | string[]) {
  s.atmosphere = String(v) as Atmosphere
  store.saveSection('env')
}

// ── подписи панели действий и прогресса ─────────────────────────────────────────────────────

const showActions = computed(
  () => view.value === 'flow' && !['intro', 'apply', 'submit'].includes(screen.value.kind),
)
const showBackOnly = computed(
  () => view.value === 'flow' && ['apply', 'submit'].includes(screen.value.kind) && canBack.value,
)

const nextLabel = computed(() => {
  const sc = screen.value
  if (sc.kind === 'animal') {
    const list = sc.role === 'me' ? s.me : s.wish
    const pick = list.find((a) => a.slug === sc.key)
    return pick && (pick.catType || pick.note.trim()) ? NAV.next : NAV.skip
  }
  return NAV.next
})

const blockHint = computed(() => {
  if (!tried.value || canNext.value) return null
  const sc = screen.value
  switch (sc.kind) {
    case 'dir':
    case 'plant': {
      // Оценка есть, не хватает чипа или текста: это объясняет ошибка под полем в MbRate.
      const a = sc.kind === 'dir' ? s.dirs[Number(sc.key)] : s.plants[sc.key ?? '']
      return a?.mark ? null : BLOCK_HINT.rate
    }
    case 'photos':
      return BLOCK_HINT.photos
    case 'q':
      return questionOf(sc)?.multiple ? BLOCK_HINT.multiple : BLOCK_HINT.single
    case 'env-space':
      return BLOCK_HINT.spaces
    case 'env-variety':
      return spaceState(sc.key)?.variety === 'own' ? BLOCK_HINT.own : BLOCK_HINT.generic
    default:
      return BLOCK_HINT.generic
  }
})

const progress = computed(() => {
  const sc = screen.value
  if (view.value !== 'flow' || sc.step < 1) return null
  if (sc.step === 9) return { step: 9, fraction: 1, inStep: null, minutes: null }
  const same = screens.value.filter((x) => x.step === sc.step)
  let pos = same.findIndex((x) => x.id === sc.id) + 1
  let total = same.length
  let inStep: string | null = null
  if (sc.kind === 'dir') {
    pos = Number(sc.key)
    total = DIRECTIONS.length
  } else if (sc.kind === 'plant' || sc.kind === 'plant-asp') {
    pos = s.order.plants.indexOf(sc.key ?? '') + 1
    total = s.order.plants.length
  } else if (sc.kind === 'q') {
    pos = Number(sc.key)
    total = QUESTIONS.length
  } else if (sc.kind === 'drape') {
    pos = DRAPING.findIndex((q) => q.key === sc.key) + 1
    total = DRAPING.length
  }
  if (total > 1) inStep = `${pos} из ${total}`
  return {
    step: sc.step,
    fraction: total > 0 ? pos / total : 1,
    inStep,
    minutes: minutesLeftLabel(screens.value, index.value),
  }
})

const transitionName = computed(() => (direction.value === 'back' ? 'mb-back' : 'mb-fwd'))
const stageKey = computed(() => (view.value === 'flow' ? screen.value.id : view.value))

// ── клавиатура телефона ──────────────────────────────────────────────────────────────────────
//
// Поле не должно уходить под клавиатуру (экран заявки, комментарии, «своё»). Браузеры сами
// прокручивают к полю не всегда: iOS Safari сжимает только видимую область, WebView Telegram на
// Android сжимает окно целиком, и тогда низ окна занимает наша липкая панель. Поэтому: пока
// текстовое поле в фокусе, панель уходит в поток (`typing`), а поле после выезда клавиатуры
// подкручивается в середину ВИДИМОЙ области (visualViewport, где он есть).

const typing = ref(false)
let typingTimer: number | undefined
const TEXT_FIELD = 'input:not([type=checkbox]):not([type=radio]):not([type=file]), textarea'

function keepInView(el: HTMLElement) {
  const vv = window.visualViewport
  const r = el.getBoundingClientRect()
  const top = vv ? vv.offsetTop : 0
  const height = vv ? vv.height : window.innerHeight
  // Шапка сайта фиксированная (68 px): поле под ней тоже невидимо.
  if (r.top < top + 76 || r.bottom > top + height - 16) {
    el.scrollIntoView({ block: 'center', behavior: reduceMotion() ? 'auto' : 'smooth' })
  }
}

function onFocusIn(e: FocusEvent) {
  const el = e.target as HTMLElement | null
  if (!el?.matches?.(TEXT_FIELD)) return
  window.clearTimeout(typingTimer)
  typing.value = true
  // Клавиатура выезжает ~250–300 мс; мерить видимую область раньше бессмысленно.
  typingTimer = window.setTimeout(() => keepInView(el), 320)
}

function onFocusOut(e: FocusEvent) {
  const next = e.relatedTarget as HTMLElement | null
  if (next?.matches?.(TEXT_FIELD)) return
  window.clearTimeout(typingTimer)
  // Небольшая задержка: тап по «Дальше» сразу после ввода не должен попасть в прыгнувшую панель.
  typingTimer = window.setTimeout(() => {
    typing.value = false
  }, 120)
}

function onViewportResize() {
  const el = document.activeElement as HTMLElement | null
  if (typing.value && el?.matches?.(TEXT_FIELD)) keepInView(el)
}

// ── жизненный цикл ───────────────────────────────────────────────────────────────────────────

function onVisible() {
  if (document.visibilityState === 'visible') void store.flush()
}

onMounted(() => {
  void load()
  document.addEventListener('visibilitychange', onVisible)
  document.addEventListener('focusin', onFocusIn)
  document.addEventListener('focusout', onFocusOut)
  window.visualViewport?.addEventListener('resize', onViewportResize)
})

onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', onVisible)
  document.removeEventListener('focusin', onFocusIn)
  document.removeEventListener('focusout', onFocusOut)
  window.visualViewport?.removeEventListener('resize', onViewportResize)
  window.clearTimeout(typingTimer)
  store.dispose()
})
</script>

<template>
  <div class="mbp">
    <div class="mbp__col">
      <MbProgress
        v-if="progress"
        :step="progress.step"
        :fraction="progress.fraction"
        :in-step="progress.inStep"
        :minutes="progress.minutes"
      />

      <p v-if="store.saveState.value === 'retrying'" class="mbp__strip" role="status">
        <span class="mbp__stripDot" aria-hidden="true"></span>{{ SAVE_STRIP }}
      </p>

      <Transition :name="transitionName" mode="out-in" @after-enter="onAfterEnter">
        <section :key="stageKey" ref="stage" class="mb-screen mbp__stage">
          <!-- ── служебные состояния ── -->
          <p v-if="view === 'loading'" class="mbp__loading" role="status">{{ NAV.loading }}</p>

          <div v-else-if="view === 'error'" class="mbp__state">
            <h1 class="mb-h mb-focus" tabindex="-1">{{ LOAD_ERROR.title }}</h1>
            <p class="mb-lead">{{ LOAD_ERROR.text }}</p>
            <button type="button" class="btn btn--primary" @click="load">{{ LOAD_ERROR.action }}</button>
          </div>

          <div v-else-if="view === 'resume'" class="mbp__state">
            <h1 class="mb-h mbp__big mb-focus" tabindex="-1">{{ RESUME.title }}</h1>
            <p class="mbp__resumeT">{{ RESUME.text(resumeStep, stepTitle(resumeStep)) }}</p>
            <button type="button" class="btn btn--primary btn--block" @click="continueDraft">
              {{ RESUME.action }}
            </button>
          </div>

          <div v-else-if="view === 'lost'" class="mbp__state">
            <h1 class="mb-h mb-focus" tabindex="-1">{{ LOST.title }}</h1>
            <p class="mb-lead">{{ LOST.text }}</p>
            <button type="button" class="btn btn--primary btn--block" @click="restart">
              {{ LOST.action }}
            </button>
          </div>

          <MbThanks v-else-if="view === 'thanks'" />

          <!-- ── экраны анкеты ── -->
          <MbIntro v-else-if="screen.kind === 'intro'" :closed="closed" @start="onStart" />

          <MbApply
            v-else-if="screen.kind === 'apply'"
            @created="onCreated"
            @closed="closed = true; show('intro', 'back')"
          />

          <template v-else-if="screen.kind === 'dir' && dirOf(screen)">
            <MbBoard
              :key="`board-${screen.id}`"
              :src="boardSrc(dirOf(screen)!.n)"
              :next="dirOf(screen)!.n < DIRECTIONS.length ? boardSrc(dirOf(screen)!.n + 1) : undefined"
              :title="dirOf(screen)!.title"
              :desc="dirOf(screen)!.desc"
              :alt="BOARD.alt(dirOf(screen)!)"
            />
            <MbRate
              :name="screen.id"
              :texts="RATE_BOARD"
              :model-value="s.dirs[dirOf(screen)!.n] ?? emptyRate()"
              :show-error="tried"
              @change="(v, typing) => onDir(dirOf(screen)!.n, v, typing)"
            />
          </template>

          <MbPhotos v-else-if="screen.kind === 'photos'" />

          <template v-else-if="screen.kind === 'drape' && drapeOf(screen)">
            <div v-if="screen.id === 'drape-1'" class="mb-note">
              <b>{{ DRAPE_HINT.title }}</b>
              <span>{{ DRAPE_HINT.text }}</span>
            </div>
            <h2 class="mb-h mb-focus" tabindex="-1">{{ drapeOf(screen)!.text }}</h2>
            <MbOptions
              :name="screen.id"
              :legend="drapeOf(screen)!.text"
              :options="drapeOf(screen)!.options"
              :model-value="s.draping[drapeOf(screen)!.key] ?? null"
              @update:model-value="(v) => onDrape(drapeOf(screen)!.key, v)"
            />
          </template>

          <MbAnimals v-else-if="screen.kind === 'animals-grid'" />

          <MbAnimalRefine
            v-else-if="screen.kind === 'animal' && screen.key && screen.role"
            :key="screen.id"
            :slug="screen.key"
            :role="screen.role"
          />

          <MbAnimalReason v-else-if="screen.kind === 'animals-why'" />

          <template v-else-if="screen.kind === 'plant' && plantOf(screen)">
            <MbImage
              :key="`img-${screen.id}`"
              :src="`/mood-img/plant-${plantOf(screen)!.slug}.jpg`"
              :alt="plantOf(screen)!.name"
              ratio="4 / 3"
              eager
              class="mbp__hero"
            />
            <div class="mbp__titled">
              <h2 class="mb-h mb-focus" tabindex="-1">{{ plantOf(screen)!.name }}</h2>
              <p class="mb-desc">{{ plantOf(screen)!.desc }}</p>
            </div>
            <MbRate
              :name="screen.id"
              :chips="chipsOf(plantOf(screen)!.desc)"
              :model-value="s.plants[plantOf(screen)!.slug] ?? emptyRate()"
              :show-error="tried"
              @change="(v, typing) => onPlant(plantOf(screen)!.slug, v, typing)"
            />
          </template>

          <template v-else-if="screen.kind === 'plant-asp' && plantOf(screen)">
            <p class="mb-count">{{ plantOf(screen)!.name }}</p>
            <h2 class="mb-h mb-focus" tabindex="-1">{{ PLANT_ASPIRATION.title }}</h2>
            <MbOptions
              :name="screen.id"
              :legend="PLANT_ASPIRATION.title"
              :options="PLANT_ASPIRATION.options"
              :model-value="s.plants[plantOf(screen)!.slug]?.aspiration ?? null"
              @update:model-value="(v) => onAspiration(plantOf(screen)!.slug, v)"
            />
          </template>

          <template v-else-if="screen.kind === 'q' && questionOf(screen)">
            <div class="mbp__titled">
              <h2 class="mb-h mb-focus" tabindex="-1">{{ questionOf(screen)!.text }}</h2>
              <p class="mb-help">
                {{
                  questionOf(screen)!.allowEmpty
                    ? QUESTION_HINT.empty
                    : questionOf(screen)!.multiple
                      ? QUESTION_HINT.multiple
                      : QUESTION_HINT.single
                }}
              </p>
            </div>
            <MbOptions
              :name="screen.id"
              :legend="questionOf(screen)!.text"
              :options="optionsFor(questionOf(screen)!)"
              :model-value="s.questions[questionOf(screen)!.id] ?? (questionOf(screen)!.multiple ? [] : null)"
              :multiple="questionOf(screen)!.multiple"
              @update:model-value="(v) => onQuestion(questionOf(screen)!.id, v)"
            />
          </template>

          <MbSpaces v-else-if="screen.kind === 'env-space'" />

          <template v-else-if="screen.kind === 'env-variety' && spaceBySlug(screen.key ?? '')">
            <p class="mb-count">{{ spaceBySlug(screen.key ?? '')!.label }}</p>
            <div class="mbp__titled">
              <h2 class="mb-h mb-focus" tabindex="-1">{{ spaceBySlug(screen.key ?? '')!.varietyTitle }}</h2>
              <p class="mb-help">{{ ENV_TEXT.varietyLead }}</p>
            </div>
            <MbOptions
              :name="screen.id"
              :legend="spaceBySlug(screen.key ?? '')!.varietyTitle"
              :options="[...spaceBySlug(screen.key ?? '')!.varieties, { value: 'own', label: ENV_TEXT.own }]"
              :model-value="spaceState(screen.key)?.variety ?? null"
              @update:model-value="(v) => onVariety(screen.key ?? '', v)"
            >
              <label v-if="spaceState(screen.key)?.variety === 'own'" class="mb-field">
                <span class="mb-sr">{{ ENV_TEXT.own }}</span>
                <input
                  class="mb-input"
                  type="text"
                  :maxlength="OWN_MAX"
                  :placeholder="ENV_TEXT.ownPlaceholder"
                  :value="spaceState(screen.key)?.own ?? ''"
                  :aria-invalid="tried && !spaceState(screen.key)?.own.trim() ? 'true' : undefined"
                  @input="onVarietyOwn(screen.key ?? '', $event)"
                />
              </label>
            </MbOptions>
          </template>

          <template v-else-if="screen.kind === 'env-atmo'">
            <div class="mbp__titled">
              <h2 class="mb-h mb-focus" tabindex="-1">{{ ENV_TEXT.atmoTitle }}</h2>
              <p class="mb-help">{{ ENV_TEXT.atmoLead }}</p>
            </div>
            <MbOptions
              name="env-atmo"
              :legend="ENV_TEXT.atmoTitle"
              :options="ATMOSPHERES"
              :model-value="s.atmosphere"
              @update:model-value="onAtmosphere"
            />
          </template>

          <MbSubmit
            v-else-if="screen.kind === 'submit'"
            @done="onSubmitted"
            @goto="gotoFromSubmit"
          />
        </section>
      </Transition>

      <!-- Панель действий в зоне большого пальца: всегда внизу экрана, пока он прокручивается. -->
      <div v-if="showActions" class="mbp__actions" :class="{ 'mbp__actions--typing': typing }">
        <p v-if="blockHint" class="mbp__hint" role="alert">{{ blockHint }}</p>
        <div class="mbp__row">
          <button v-if="canBack" type="button" class="btn btn--ghost mbp__back" @click="back">
            {{ NAV.back }}
          </button>
          <button
            type="button"
            class="btn btn--primary mbp__next"
            :class="{ 'mbp__next--off': !canNext }"
            :aria-disabled="!canNext ? 'true' : undefined"
            @click="next()"
          >
            {{ nextLabel }}
          </button>
        </div>
        <button
          v-if="screen.kind === 'photos'"
          type="button"
          class="mbp__later"
          @click="next(true)"
        >
          {{ NAV.later }}
        </button>
      </div>
      <div v-else-if="showBackOnly" class="mbp__row mbp__row--static">
        <button type="button" class="btn btn--ghost mbp__back" @click="back">{{ NAV.back }}</button>
      </div>

      <footer v-if="view !== 'flow' || screen.kind === 'intro'" class="mbp__req">
        {{ MERCHANT.shortName }} ·
        <a :href="`mailto:${MERCHANT.email}`">{{ MERCHANT.email }}</a> ·
        <RouterLink to="/legal/privacy">{{ legalLabel('privacy') }}</RouterLink>
      </footer>
    </div>

    <LegalModal v-model:slug="activeSlug" />
  </div>
</template>

<style scoped>
.mbp {
  /* Шапка фиксированная (68 px), без компенсации прогресс уезжает под неё. */
  --mbp-top: calc(68px + clamp(1rem, 4vw, 2rem));
  padding-top: var(--mbp-top);
}
/* Колонка не ниже окна, экран растягивается: на коротком экране (один вопрос) панель
   «Назад / Дальше» стоит внизу окна, в зоне большого пальца, а не висит под последним вариантом. */
.mbp__col {
  display: flex;
  flex-direction: column;
  gap: clamp(1.2rem, 4vw, 1.6rem);
  min-height: calc(100vh - var(--mbp-top));
  /* dvh: высота окна без панелей браузера в текущий момент; vh выше — запасной путь. */
  min-height: calc(100dvh - var(--mbp-top));
  width: 100%;
  max-width: 600px;
  margin-inline: auto;
  padding-inline: var(--gutter);
}

.mbp__stage {
  flex: 1 0 auto;
  padding-bottom: 0.5rem;
}
.mbp__hero {
  border-radius: var(--r-xl);
  max-height: 46vh;
  max-height: 46svh;
}
.mbp__titled {
  display: grid;
  gap: 0.5rem;
}

.mbp__state {
  display: grid;
  gap: 1rem;
  justify-items: start;
  padding-top: clamp(1rem, 6vw, 3rem);
}
.mbp__state .btn--block {
  justify-self: stretch;
}
/* Golos, а не Unbounded: «С возвращением!» в широком Unbounded на 390 px рвалось на «С» и
   остальное слово отдельной строкой. */
.mbp__big {
  font-size: var(--step-3);
  letter-spacing: -0.025em;
  line-height: 1.05;
}
.mbp__resumeT {
  font-size: var(--step-1);
  line-height: 1.45;
  max-width: 32ch;
}
.mbp__loading {
  padding-top: 3rem;
  color: var(--muted);
}

/* Полоска «не сохранилось»: тонкая, под шапкой, не перекрывает ввод. */
.mbp__strip {
  position: sticky;
  top: 76px;
  z-index: var(--z-sticky);
  align-self: center;
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.4rem 0.9rem;
  border-radius: var(--r-pill);
  background: var(--warn-tint);
  color: var(--warn);
  font-size: var(--step--1);
  font-weight: 600;
  line-height: 1.3;
  box-shadow: var(--shadow-card);
}
.mbp__stripDot {
  width: 8px;
  height: 8px;
  border-radius: var(--r-pill);
  background: currentColor;
}

/* Панель «Назад / Дальше» прилипает к низу окна, сплошная бумага, без стекла. */
.mbp__actions {
  position: sticky;
  bottom: 0;
  z-index: var(--z-sticky);
  display: grid;
  gap: 0.4rem;
  margin-inline: calc(-1 * var(--gutter));
  padding: 0.75rem var(--gutter) calc(0.75rem + env(safe-area-inset-bottom, 0px));
  background: var(--bg);
  border-top: 1px solid var(--line);
  box-shadow: 0 -12px 24px -18px rgba(124, 51, 80, 0.35);
}
/* Пока в текстовом поле открыта клавиатура, панель встаёт в поток: липкая, она ложилась бы поверх
   поля (WebView Telegram на Android сжимает окно под клавиатуру, и низ окна это как раз поле). */
.mbp__actions--typing {
  position: static;
  box-shadow: none;
}
.mbp__row {
  display: flex;
  gap: 0.6rem;
}
.mbp__row--static {
  padding-bottom: clamp(1.5rem, 5vw, 3rem);
}
.mbp__back {
  flex: none;
  min-height: 56px;
  padding-inline: 1.2rem;
}
.mbp__next {
  flex: 1;
}
/* Неполный экран: кнопка остаётся нажимаемой (объясняет, чего не хватает), но читается как
   неактивная. Выключенный disabled нельзя нажать и узнать, почему он серый. */
.mbp__next--off {
  background: color-mix(in srgb, var(--btn-bg) 45%, var(--bg));
  box-shadow: none;
}
.mbp__next--off:hover {
  background: color-mix(in srgb, var(--btn-bg) 55%, var(--bg));
  transform: none;
}
.mbp__hint {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--accent-deep);
}
.mbp__later {
  justify-self: center;
  min-height: 48px;
  padding: 0 1rem;
  border: 0;
  background: none;
  color: var(--primary-deep);
  font-size: var(--step--1);
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.mbp__req {
  padding-block: 1rem clamp(1.5rem, 5vw, 2.5rem);
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 0.8rem;
  line-height: 1.6;
}

/* Смена экранов: вперёд въезжает справа, назад слева; уход быстрее входа. */
.mb-fwd-enter-active,
.mb-back-enter-active {
  transition: opacity var(--dur-2) var(--ease-out), transform var(--dur-2) var(--ease-out);
}
.mb-fwd-leave-active,
.mb-back-leave-active {
  transition: opacity 140ms ease-in;
}
.mb-fwd-enter-from {
  opacity: 0;
  transform: translateX(18px);
}
.mb-back-enter-from {
  opacity: 0;
  transform: translateX(-18px);
}
.mb-fwd-leave-to,
.mb-back-leave-to {
  opacity: 0;
}

@media (prefers-reduced-motion: reduce) {
  .mb-fwd-enter-active,
  .mb-back-enter-active,
  .mb-fwd-leave-active,
  .mb-back-leave-active {
    transition: opacity 120ms linear;
  }
  .mb-fwd-enter-from,
  .mb-back-enter-from {
    transform: none;
  }
}
</style>
