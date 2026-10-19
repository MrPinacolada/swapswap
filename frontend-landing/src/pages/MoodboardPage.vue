<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, provide, ref, watch } from 'vue'
import '../components/moodboard/moodboard.css'
import LegalModal from '../components/LegalModal.vue'
import MbAnimalReason from '../components/moodboard/MbAnimalReason.vue'
import MbAnimalRefine from '../components/moodboard/MbAnimalRefine.vue'
import MbAnimals from '../components/moodboard/MbAnimals.vue'
import MbApply from '../components/moodboard/MbApply.vue'
import MbColors from '../components/moodboard/MbColors.vue'
import MbCompare from '../components/moodboard/MbCompare.vue'
import MbIntro from '../components/moodboard/MbIntro.vue'
import MbOptions from '../components/moodboard/MbOptions.vue'
import MbPhotos from '../components/moodboard/MbPhotos.vue'
import MbPlace from '../components/moodboard/MbPlace.vue'
import MbPlant from '../components/moodboard/MbPlant.vue'
import MbPlants from '../components/moodboard/MbPlants.vue'
import MbProgress from '../components/moodboard/MbProgress.vue'
import MbSelf from '../components/moodboard/MbSelf.vue'
import MbSpaces from '../components/moodboard/MbSpaces.vue'
import MbStyle from '../components/moodboard/MbStyle.vue'
import MbSubmit from '../components/moodboard/MbSubmit.vue'
import MbThanks from '../components/moodboard/MbThanks.vue'
import type { Goal } from '../lib/analytics'
import { legalLabel } from '../lib/legalDocs'
import { MERCHANT } from '../lib/merchant'
import { useLegalModal } from '../lib/useLegalModal'
import { getApplication, getStatus, type Draft } from '../lib/moodboard/api'
import {
  DETAILS,
  DETAILS_TEXT,
  DIRECTIONS,
  FINAL_TEXT,
  LOAD_ERROR,
  LOST,
  NAV,
  RESUME,
  SAVE_STRIP,
  SELF,
  boardSrc,
  stepTitle,
  type SelfKey,
} from '../lib/moodboard/content'
import { FINAL_MISSING_MAX, TEXT_MAX } from '../lib/moodboard/model'
import { preloadImage } from '../lib/moodboard/image'
import { buildScreens, minutesLeftLabel, type Screen } from '../lib/moodboard/screens'
import {
  MOOD_STORE,
  createMoodboardStore,
  reachMoodGoal,
  resetMoodGoals,
} from '../lib/moodboard/store'

/**
 * /mood — анкета «Твой мудборд» v2.4 (docs/research/mood-2026-10-10/v2-4/README.md).
 *
 * Страница — дирижёр: держит текущий экран, «Назад / Дальше», прогресс, события экранов и цели
 * Метрики. Ответы и их сохранение живут в сторе (lib/moodboard/store.ts), экраны — компоненты в
 * components/moodboard/; здесь собраны только два простых экрана (детали и финал).
 *
 * В v2.4 любой вопрос можно пропустить (правило 1), поэтому «Дальше» никогда не заперт: на
 * пустом экране кнопка говорит «Пропустить», и это честная подпись, а не ошибка.
 *
 * Возврат (спека §4а): на открытии `GET /moodboard/application` по HttpOnly-куке. 200 — экран
 * «С возвращением», 404 — интро. Ссылок возврата и токенов в JS нет. Черновики прошлых версий
 * анкеты сервер не отдаёт, человек начинает v2.4 заново.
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

/** Шаг из куки, внутри него первый экран без ответа. Доски и вопросы S, на которые уже
 *  ответили, пропускаем; остальные экраны (сетки, цвет, фото) открываем как есть. */
function resumeTarget(): string {
  for (const sc of screens.value) {
    if (sc.step < resumeStep.value || sc.step === 9) continue
    if ((sc.kind === 'style' || sc.kind === 'self' || sc.kind === 'details') && answered(sc)) continue
    return sc.id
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

/** Есть ли на экране хоть какой-то ответ. Только для подписи кнопки и точки возврата: пустой
 *  экран не ошибка (v2.4, правило 1). */
function answered(sc: Screen): boolean {
  const key = sc.key ?? ''
  switch (sc.kind) {
    case 'style': {
      const a = s.styles[Number(key)]
      return !!a && (!!a.reaction || !!a.liked.trim() || !!a.disliked.trim())
    }
    case 'details':
      return Object.values(s.details).some(Boolean)
    case 'self':
      return !!s.self[key as SelfKey]?.options.length
    case 'places':
      return s.places.length > 0
    case 'place': {
      const p = s.places.find((x) => x.space === key)
      return !!p && (!!p.variety || !!p.relevance || !!p.atmosphere || p.main.length > 0)
    }
    case 'colors':
      return s.favorites.length > 0 || !!s.avoid.trim()
    case 'compare':
      return Object.values(s.comparisons).some((c) => !!c.answer) || Object.values(s.observations).some(Boolean)
    case 'photo':
      return Object.keys(s.photos).length > 0 || s.portraitUse
    case 'animals-grid':
      return s.me.length > 0 || s.wish.length > 0 || !!s.animalOwn.trim() || s.animalNone
    case 'animal': {
      const list = sc.role === 'me' ? s.me : s.wish
      const pick = list.find((a) => a.slug === key)
      return !!pick && (!!pick.catType || !!pick.note.trim())
    }
    case 'animals-why':
      return s.features.length > 0 || !!s.animalText.trim()
    case 'plants-grid':
      return Object.keys(s.plants).length > 0 || !!s.plantOwn.trim() || s.plantNone
    case 'plant':
      return !!s.plants[key]?.relevance || !!s.plants[key]?.text.trim()
    case 'final':
      return !!s.finalMissing.trim() || !!s.finalMain.trim()
    default:
      return true
  }
}

/** Раздел, который пишет экран: при уходе вперёд он отправляется ещё раз целиком. Так раздел
 *  появляется на сервере, даже если человек ничего не менял («пропуск» тоже ответ для пакета). */
function saveFor(sc: Screen) {
  switch (sc.kind) {
    case 'style':
      return store.saveSection('styles')
    case 'details':
      return store.saveSection('details')
    case 'self':
      return store.saveSection('self_answers')
    case 'places':
    case 'place':
      return store.saveSection('places')
    case 'colors':
    case 'compare':
      return store.saveSection('colors')
    case 'photo':
      return store.saveSection('photo')
    case 'animals-grid':
    case 'animal':
    case 'animals-why':
      return store.saveSection('animals')
    case 'plants-grid':
    case 'plant':
      return store.saveSection('plants')
    case 'final':
      return store.saveSection('final')
  }
}

function next() {
  const sc = screen.value
  // Пропуск тоже `done`: воронка CRM считает уход с экрана вперёд, а пустой ответ виден в разделе.
  store.event('done', sc.id)
  saveFor(sc)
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
  if (store.active.value && (sc.id === 'style-1' || sc.kind === 'apply')) return false
  return true
})

// ── события экранов, создающих и закрывающих заявку ─────────────────────────────────────────

function onStart() {
  reachMoodGoal('moodboard_start')
  store.event('done', 'intro')
  show('apply', 'fwd')
}

function onCreated(draft: Draft) {
  store.start(draft)
  store.event('done', 'apply')
  show('style-1', 'fwd')
}

function onSubmitted() {
  reachMoodGoal('moodboard_done')
  resetMoodGoals()
  store.finish()
  window.scrollTo({ top: 0 })
  view.value = 'thanks'
}

// ── два простых экрана: детали и финал ──────────────────────────────────────────────────────

function onDetail(key: 'form' | 'texture' | 'decor', v: string | string[]) {
  s.details[key] = String(v)
  store.saveSection('details')
}

function onFinal(field: 'finalMissing' | 'finalMain', e: Event) {
  const max = field === 'finalMissing' ? FINAL_MISSING_MAX : TEXT_MAX
  s[field] = (e.target as HTMLTextAreaElement).value.slice(0, max)
  store.saveSection('final', 800)
}

// ── подписи панели действий и прогресса ─────────────────────────────────────────────────────

const showActions = computed(
  () => view.value === 'flow' && !['intro', 'apply', 'submit'].includes(screen.value.kind),
)
const showBackOnly = computed(
  () => view.value === 'flow' && ['apply', 'submit'].includes(screen.value.kind) && canBack.value,
)

const nextLabel = computed(() => (answered(screen.value) ? NAV.next : NAV.skip))

const progress = computed(() => {
  const sc = screen.value
  if (view.value !== 'flow' || sc.step < 1) return null
  if (sc.step === 9) return { step: 9, fraction: 1, inStep: null, minutes: null }
  const same = screens.value.filter((x) => x.step === sc.step)
  let pos = same.findIndex((x) => x.id === sc.id) + 1
  let total = same.length
  let inStep: string | null = null
  if (sc.kind === 'style') {
    pos = Number(sc.key)
    total = DIRECTIONS.length
  } else if (sc.kind === 'self') {
    pos = SELF.findIndex((q) => q.key === sc.key) + 1
    total = SELF.length
  }
  // «N из M» только там, где экраны одного рода идут подряд: у шагов со смешанными экранами
  // (места, животные, растения) счётчик врал бы при каждом новом выборе.
  if ((sc.kind === 'style' || sc.kind === 'self') && total > 1) inStep = `${pos} из ${total}`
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

function reduceMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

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

          <MbStyle v-else-if="screen.kind === 'style'" :key="screen.id" :n="Number(screen.key)" />

          <template v-else-if="screen.kind === 'details'">
            <div class="mbp__titled">
              <h2 class="mb-h mb-focus" tabindex="-1">{{ DETAILS_TEXT.title }}</h2>
              <p class="mb-help">{{ DETAILS_TEXT.lead }}</p>
            </div>
            <MbOptions
              v-for="d in DETAILS"
              :key="d.key"
              :name="`details-${d.key}`"
              :legend="d.label"
              :legend-hidden="false"
              :options="d.options"
              :model-value="s.details[d.key] ?? null"
              @update:model-value="(v) => onDetail(d.key, v)"
            />
          </template>

          <MbSelf v-else-if="screen.kind === 'self'" :key="screen.id" :qkey="screen.key as SelfKey" />

          <MbSpaces v-else-if="screen.kind === 'places'" />

          <MbPlace v-else-if="screen.kind === 'place' && screen.key" :key="screen.id" :space="screen.key" />

          <MbColors v-else-if="screen.kind === 'colors'" />

          <MbCompare v-else-if="screen.kind === 'compare'" />

          <MbPhotos v-else-if="screen.kind === 'photo'" />

          <MbAnimals v-else-if="screen.kind === 'animals-grid'" />

          <MbAnimalRefine
            v-else-if="screen.kind === 'animal' && screen.key && screen.role"
            :key="screen.id"
            :slug="screen.key"
            :role="screen.role"
          />

          <MbAnimalReason v-else-if="screen.kind === 'animals-why'" />

          <MbPlants v-else-if="screen.kind === 'plants-grid'" />

          <MbPlant v-else-if="screen.kind === 'plant' && screen.key" :key="screen.id" :slug="screen.key" />

          <template v-else-if="screen.kind === 'final'">
            <h2 class="mb-h mb-focus" tabindex="-1">{{ FINAL_TEXT.title }}</h2>
            <label class="mb-field">
              <span class="mb-label">{{ FINAL_TEXT.main }}</span>
              <span class="mb-help">{{ FINAL_TEXT.mainHint }}</span>
              <textarea
                class="mb-input"
                rows="2"
                :maxlength="TEXT_MAX"
                :placeholder="FINAL_TEXT.placeholder"
                :value="s.finalMain"
                @input="onFinal('finalMain', $event)"
              ></textarea>
            </label>
            <label class="mb-field">
              <span class="mb-label">{{ FINAL_TEXT.missing }}</span>
              <span class="mb-help">{{ FINAL_TEXT.missingHint }}</span>
              <textarea
                class="mb-input"
                rows="3"
                :maxlength="FINAL_MISSING_MAX"
                :placeholder="FINAL_TEXT.placeholder"
                :value="s.finalMissing"
                @input="onFinal('finalMissing', $event)"
              ></textarea>
            </label>
          </template>

          <MbSubmit
            v-else-if="screen.kind === 'submit'"
            @done="onSubmitted"
            @goto="(id) => show(id, 'back')"
          />
        </section>
      </Transition>

      <!-- Панель действий в зоне большого пальца: всегда внизу экрана, пока он прокручивается. -->
      <div v-if="showActions" class="mbp__actions" :class="{ 'mbp__actions--typing': typing }">
        <div class="mbp__row">
          <button v-if="canBack" type="button" class="btn btn--ghost mbp__back" @click="back">
            {{ NAV.back }}
          </button>
          <button type="button" class="btn btn--primary mbp__next" @click="next()">
            {{ nextLabel }}
          </button>
        </div>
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
