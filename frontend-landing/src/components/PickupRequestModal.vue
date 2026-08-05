<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { isTopModal, popModal, pushModal } from '../lib/modalStack'
import PickupRequestForm from './PickupRequestForm.vue'

/**
 * Окно заявки «Заберём и выложим сами» на главной.
 *
 * Здесь остался ТОЛЬКО каркас окна: фокус-ловушка, Esc, лок фокуса внутри панели, возврат
 * фокуса, bottom-sheet на мобиле. Поля, валидация, капча и отправка живут в
 * PickupRequestForm — той же формой набрана страница /zaberem, куда идёт платный трафик.
 * Каркас повторяет LegalModal.vue: он уже обкатан на юр-документах, изобретать второй незачем.
 *
 * Отличия от читалки — там, где форма отличается от текста: во время отправки закрыть окно
 * нельзя (иначе человек не узнает, доехала ли заявка), и рендер идёт через Teleport в body —
 * кнопка живёт внутри секции с `overflow: clip`, а фиксированный слой из такого контейнера
 * лучше выносить явно.
 *
 * Форма лежит под тем же v-if, что и панель: на каждом открытии она монтируется заново, а
 * значит и поля чистые, и отсчёт «форма открыта N мс» (анти-бот) начинается там же, где
 * человек её увидел. Отдельный reset() для этого не нужен.
 */
const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ 'update:open': [value: boolean] }>()

const busy = ref(false)
const panel = ref<HTMLElement | null>(null)
const titleId = 'pickup-modal-title'
const MODAL_ID = 'pickup'
let lastFocused: HTMLElement | null = null

function close() {
  if (busy.value) return // отправка идёт — не бросаем человека в неизвестности
  emit('update:open', false)
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    // Только если сверху именно мы: поверх формы может быть открыта юр-читалка, и один Esc
    // не должен закрывать заодно форму со всем набранным (гейты 2026-07-31).
    if (!isTopModal(MODAL_ID)) return
    e.stopPropagation()
    close()
    return
  }
  if (e.key !== 'Tab' || !panel.value) return
  // :not([tabindex="-1"]) — иначе в кольцо попадает honeypot (он скрыт и обязан быть вне
  // табуляции); iframe — потому что виджет капчи фокусируемый и должен быть внутри ловушки.
  const focusables = Array.from(
    panel.value.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), iframe, input:not([disabled]):not([tabindex="-1"]), ' +
        'select:not([disabled]):not([tabindex="-1"]), textarea:not([disabled]):not([tabindex="-1"]), ' +
        '[tabindex]:not([tabindex="-1"])',
    ),
  ).filter((el) => !el.closest('[aria-hidden="true"]'))
  if (focusables.length === 0) {
    e.preventDefault()
    panel.value.focus()
    return
  }
  const first = focusables[0]
  const last = focusables[focusables.length - 1]
  const active = document.activeElement as HTMLElement | null
  if (e.shiftKey && (active === first || active === panel.value)) {
    e.preventDefault()
    last.focus()
  } else if (!e.shiftKey && active === last) {
    e.preventDefault()
    first.focus()
  }
}

watch(
  () => props.open,
  (open, prev) => {
    if (open && !prev) {
      lastFocused = document.activeElement as HTMLElement | null
      busy.value = false
      pushModal(MODAL_ID)
      window.addEventListener('keydown', onKeydown, true)
      // Фокус на панель, а не на первый инпут: на iOS автофокус в поле мгновенно
      // выбрасывает клавиатуру и прячет половину формы (тот же приём в LegalModal).
      nextTick(() => panel.value?.focus())
    } else if (!open && prev) {
      window.removeEventListener('keydown', onKeydown, true)
      popModal(MODAL_ID)
      lastFocused?.focus()
      lastFocused = null
    }
  },
)

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown, true)
  popModal(MODAL_ID)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="pk">
      <div v-if="open" class="pk__backdrop" @click.self="close">
        <div
          ref="panel"
          class="pk"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="titleId"
          tabindex="-1"
        >
          <header class="pk__head">
            <h2 :id="titleId" class="pk__title">Заберём и выложим сами</h2>
            <button
              type="button"
              class="pk__close"
              aria-label="Закрыть"
              :disabled="busy"
              @click="close"
            >
              <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false">
                <path
                  d="M6 6l12 12M18 6L6 18"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                />
              </svg>
            </button>
          </header>

          <div class="pk__body">
            <!-- source="modal": вводная строка (в окне вокруг формы нет ни строки текста, и
                 «пока только Казань» сказать больше негде) + цель заявки БЕЗ уточняющей
                 `pickup_request_zaberem` — это органический вход, не оплаченный. -->
            <PickupRequestForm source="modal" @busy="busy = $event">
              <template #done-actions>
                <button type="button" class="btn btn--primary pk__doneBtn" @click="close">
                  Готово
                </button>
              </template>
            </PickupRequestForm>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.pk__backdrop {
  position: fixed;
  inset: 0;
  z-index: var(--z-modal);
  display: grid;
  place-items: end center;
  padding: clamp(0px, 4vh, 48px) var(--gutter) 0;
  background: color-mix(in srgb, var(--ink) 46%, transparent);
  backdrop-filter: blur(4px);
}
@media (min-width: 641px) {
  .pk__backdrop {
    place-items: center;
    padding-block: 5vh;
  }
}

.pk {
  display: flex;
  flex-direction: column;
  width: 100%;
  max-width: 560px;
  max-height: min(92vh, 880px);
  background: var(--surface);
  border-radius: var(--r-lg) var(--r-lg) 0 0;
  box-shadow: var(--shadow-float);
  overflow: hidden;
}
@media (min-width: 641px) {
  .pk {
    border-radius: var(--r-lg);
  }
}
.pk:focus,
.pk:focus-visible {
  outline: none;
}

.pk__head {
  display: flex;
  align-items: flex-start;
  gap: 1rem;
  padding: clamp(1.1rem, 3vw, 1.5rem) clamp(1.1rem, 3vw, 1.6rem);
  border-bottom: 1px solid var(--line);
}
.pk__title {
  font-size: var(--step-2);
  line-height: 1.15;
}
.pk__close {
  flex: none;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  margin: -0.3rem -0.4rem -0.3rem 0;
  border: 0;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
  color: var(--ink);
  transition: background var(--dur-1) var(--ease-out), transform var(--dur-1) var(--ease-out);
}
.pk__close:hover:not(:disabled) {
  background: color-mix(in srgb, var(--primary-deep) 14%, var(--surface-sunk));
  transform: rotate(90deg);
}
.pk__close:disabled {
  opacity: 0.45;
  cursor: default;
}

.pk__body {
  overflow-y: auto;
  overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch;
  padding: clamp(1.1rem, 3vw, 1.5rem) clamp(1.1rem, 3vw, 1.6rem) clamp(1.5rem, 4vw, 2rem);
}

.pk__doneBtn {
  margin-top: 0.4rem;
}

/* Панель приезжает снизу на мобиле, подложка кроссфейдится. */
.pk-enter-active,
.pk-leave-active {
  transition: opacity var(--dur-2) var(--ease-out);
}
.pk-enter-active .pk,
.pk-leave-active .pk {
  transition: transform var(--dur-2) var(--ease-out), opacity var(--dur-2) var(--ease-out);
}
.pk-enter-from,
.pk-leave-to {
  opacity: 0;
}
.pk-enter-from .pk,
.pk-leave-to .pk {
  opacity: 0;
  transform: translateY(16px);
}

@media (prefers-reduced-motion: reduce) {
  .pk-enter-active,
  .pk-leave-active,
  .pk-enter-active .pk,
  .pk-leave-active .pk {
    transition: opacity var(--dur-1) linear;
  }
  .pk-enter-from .pk,
  .pk-leave-to .pk {
    transform: none;
  }
  .pk__close:hover:not(:disabled) {
    transform: none;
  }
}
</style>
