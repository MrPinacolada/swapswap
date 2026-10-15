<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import PhIcon from '../home/PhIcon.vue'
import { BOARD, BOARD_RATIO } from '../../lib/moodboard/content'
import { preloadImage } from '../../lib/moodboard/image'

/**
 * Доска направления (владелец 12.10): одна вертикальная картинка с названием, коллажем,
 * палитрой, ключевыми вещами и настроением. Под ней идут вопросы направления (MbStyle), в потоке, а
 * не липкой панелью: её должны увидеть после доски, а не поверх (UX-гейт 12.10).
 *
 * Название и описание из кода стоят в разметке всегда: для скринридера и как запасной экран, если
 * доска не загрузилась. Видимыми они становятся только во втором случае, иначе дублировали бы
 * шапку самой доски.
 *
 * Крупный просмотр — нативный `<dialog>`: доска шире экрана телефона примерно вдвое, двигается
 * пальцем, родной щипок тоже работает (свой жест не пишем). Системное «Назад» закрывает
 * просмотр, а не уводит со страницы: на открытии кладём запись в историю, копируя состояние
 * vue-router (позиция та же, роутер увидит возврат на тот же адрес и ничего не сделает).
 */
const props = defineProps<{
  src: string
  alt: string
  title: string
  desc: string
  /** Следующая доска: подгружается заранее, когда эта показалась. */
  next?: string
}>()

type State = 'loading' | 'ready' | 'failed'
const state = ref<State>('loading')
const attempt = ref(0)
// Повтор с меткой в адресе: иначе браузер может отдать тот же неудачный ответ из памяти.
const url = computed(() => (attempt.value ? `${props.src}?r=${attempt.value}` : props.src))

function onLoad() {
  state.value = 'ready'
  if (props.next) preloadImage(props.next)
}

function retry() {
  attempt.value += 1
  state.value = 'loading'
}

// ── крупный просмотр ──────────────────────────────────────────────────────────────────────────

const dlg = ref<HTMLDialogElement | null>(null)
const scroller = ref<HTMLElement | null>(null)
const closeBtn = ref<HTMLButtonElement | null>(null)
const zoomBtn = ref<HTMLButtonElement | null>(null)
let pushed = false

function open() {
  const d = dlg.value
  if (!d || d.open || state.value !== 'ready') return
  d.showModal()
  document.documentElement.classList.add('mb-noscroll')
  history.pushState({ ...(history.state ?? {}), mbZoom: true }, '')
  pushed = true
  window.addEventListener('popstate', onPop)
  void nextTick(() => {
    const sc = scroller.value
    if (sc) {
      // Название и палитра на доске по центру: начинаем с середины, а не с левого края.
      sc.scrollTop = 0
      sc.scrollLeft = Math.max(0, (sc.scrollWidth - sc.clientWidth) / 2)
    }
    closeBtn.value?.focus()
  })
}

function onPop() {
  pushed = false
  shut()
}

function close() {
  if (pushed) history.back()
  else shut()
}

function shut() {
  window.removeEventListener('popstate', onPop)
  document.documentElement.classList.remove('mb-noscroll')
  if (dlg.value?.open) dlg.value.close()
  zoomBtn.value?.focus({ preventScroll: true })
}

/** Тап по пустому полю вокруг доски (на широком экране) закрывает просмотр, по самой доске нет. */
function onDialogClick(e: MouseEvent) {
  if (e.target === scroller.value) close()
}

onBeforeUnmount(() => {
  window.removeEventListener('popstate', onPop)
  document.documentElement.classList.remove('mb-noscroll')
})
</script>

<template>
  <div class="board">
    <div class="board__head" :class="{ 'mb-sr': state !== 'failed' }">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ title }}</h2>
      <p class="mb-desc">{{ desc }}</p>
    </div>

    <div
      v-if="state !== 'failed'"
      class="board__frame"
      :class="{ 'board__frame--loading': state === 'loading' }"
      :style="state === 'loading' ? { aspectRatio: BOARD_RATIO } : undefined"
      @click="open"
    >
      <img
        :key="url"
        class="board__img"
        :src="url"
        :alt="alt"
        decoding="async"
        @load="onLoad"
        @error="state = 'failed'"
      />
    </div>
    <div v-else class="mb-note board__failed" role="status">
      <span>{{ BOARD.failed }}</span>
      <button type="button" class="mb-linklike board__retry" @click="retry">{{ BOARD.retry }}</button>
    </div>

    <button v-if="state === 'ready'" ref="zoomBtn" type="button" class="board__zoom" @click="open">
      <PhIcon name="magnifying-glass-plus" />
      <span>{{ BOARD.zoom }}</span>
    </button>

    <dialog
      ref="dlg"
      class="board__dlg"
      :aria-label="BOARD.zoomLabel(title)"
      @cancel.prevent="close"
      @click="onDialogClick"
    >
      <div ref="scroller" class="board__scroller">
        <img v-if="state === 'ready'" class="board__big" :src="url" alt="" decoding="async" />
      </div>
      <button ref="closeBtn" type="button" class="board__close" :aria-label="BOARD.close" @click="close">
        <PhIcon name="x" />
      </button>
    </dialog>
  </div>
</template>

<style scoped>
.board {
  display: grid;
  gap: 0.55rem;
}

.board__frame {
  overflow: hidden;
  border-radius: var(--r-lg);
  background: var(--surface-sunk);
  box-shadow: var(--shadow-card);
  cursor: zoom-in;
}
.board__img {
  display: block;
  width: 100%;
  height: auto;
}
.board__frame--loading .board__img {
  /* Пока грузится, у тега нет высоты: рост задаёт заглушка с пропорцией доски. */
  opacity: 0;
}
@media (prefers-reduced-motion: no-preference) {
  .board__frame--loading {
    animation: board-wait 1.4s var(--ease-out) infinite alternate;
  }
  /* Анимация назначается, когда снимается класс загрузки: так проявление совпадает с приходом
     картинки, а не с появлением пустого тега. */
  .board__frame:not(.board__frame--loading) .board__img {
    animation: board-show var(--dur-2) var(--ease-out);
  }
}
@keyframes board-wait {
  to {
    background: color-mix(in srgb, var(--surface-sunk) 55%, var(--surface));
  }
}
@keyframes board-show {
  from {
    opacity: 0;
  }
}

.board__failed {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.3rem 0.8rem;
}
.board__retry {
  min-height: 44px;
  font-weight: 600;
}

.board__zoom {
  justify-self: end;
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  min-height: 48px;
  margin: -0.3rem -0.4rem -0.3rem 0;
  padding: 0 0.4rem;
  border: 0;
  background: none;
  color: var(--primary-deep);
  font: inherit;
  font-size: var(--step--1);
  font-weight: 600;
  cursor: zoom-in;
}
.board__zoom .ph {
  font-size: 1.15rem;
}
.board__zoom:focus-visible {
  outline: 2px solid var(--primary);
  outline-offset: 2px;
  border-radius: var(--r-sm);
}

/* Крупный просмотр на весь экран. Фон сплошной, без стекла. */
.board__dlg {
  width: 100vw;
  height: 100vh;
  height: 100dvh;
  max-width: none;
  max-height: none;
  margin: 0;
  padding: 0;
  border: 0;
  background: color-mix(in srgb, var(--ink) 94%, transparent);
  overflow: hidden;
}
.board__dlg::backdrop {
  background: transparent;
}
.board__scroller {
  width: 100%;
  height: 100%;
  overflow: auto;
  overscroll-behavior: contain;
  touch-action: pan-x pan-y pinch-zoom;
  padding: calc(env(safe-area-inset-top, 0px) + 68px) 0 calc(env(safe-area-inset-bottom, 0px) + 24px);
}
/* Вдвое шире телефона, но не больше исходника; шире экрана — уезжает вправо и прокручивается
   (margin auto, а не центрирование гридом: у гридового переполнения левый край не прокрутить). */
.board__big {
  display: block;
  width: min(max(100%, 760px), 1080px);
  height: auto;
  margin-inline: auto;
}
.board__close {
  position: absolute;
  top: calc(env(safe-area-inset-top, 0px) + 10px);
  right: 10px;
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  border: 0;
  border-radius: var(--r-pill);
  background: var(--surface);
  color: var(--ink);
  font-size: 1.35rem;
  box-shadow: var(--shadow-float);
  cursor: pointer;
}
.board__close:focus-visible {
  outline: 2px solid var(--surface);
  outline-offset: 3px;
}
@media (prefers-reduced-motion: no-preference) {
  .board__dlg[open] {
    animation: board-open var(--dur-2) var(--ease-out);
  }
}
@keyframes board-open {
  from {
    opacity: 0;
  }
}
</style>
