<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { reachGoal } from '../lib/analytics'
import { ApiError, submitPickupRequest, type PickupItemsEstimate } from '../lib/api'
import { isTopModal, popModal, pushModal } from '../lib/modalStack'
import { useLegalModal } from '../lib/useLegalModal'
import YandexCaptcha from './YandexCaptcha.vue'

/**
 * Форма заявки «Заберём и выложим сами».
 *
 * Каркас (фокус-ловушка, Esc, лок скролла, возврат фокуса, bottom-sheet на мобиле) повторяет
 * LegalModal.vue — он уже обкатан на юр-документах, изобретать второй незачем. Отличия только
 * там, где форма отличается от читалки: во время отправки закрыть модалку нельзя (иначе человек
 * не узнает, доехала заявка или нет), и рендер идёт через Teleport в body — кнопка живёт внутри
 * секции с `overflow: clip`, а фиксированный слой из такого контейнера лучше выносить явно.
 */
const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ 'update:open': [value: boolean] }>()

const legal = useLegalModal()

// Ключ клиента SmartCaptcha приезжает на СБОРКЕ (Vite инлайнит env в бандл). Пусто — виджета
// нет вообще: форма работает, сервер знает про этот путь и режет квоту жёстче.
const SITEKEY = ((import.meta.env.VITE_SMARTCAPTCHA_CLIENT_KEY as string | undefined) ?? '').trim()

const ESTIMATES: { value: PickupItemsEstimate; label: string }[] = [
  { value: 'UP_TO_5', label: 'До 5 вещей' },
  { value: 'FROM_6_TO_15', label: '6-15 вещей' },
  { value: 'MORE_THAN_15', label: 'Больше 15' },
]

const name = ref('')
const phone = ref('')
const district = ref('')
const estimate = ref<PickupItemsEstimate>('FROM_6_TO_15')
const comment = ref('')
const hpWebsite = ref('') // honeypot — скрыт от людей, заполняют только боты
const captchaToken = ref('')
const captchaBroken = ref(false)

const busy = ref(false)
const failed = ref<string | null>(null)
const ticket = ref<string | null>(null)
const showErrors = ref(false)
const captchaRef = ref<InstanceType<typeof YandexCaptcha> | null>(null)

const panel = ref<HTMLElement | null>(null)
const done = ref<HTMLElement | null>(null)
const titleId = 'pickup-modal-title'
const MODAL_ID = 'pickup'
let lastFocused: HTMLElement | null = null
let openedAt = 0
let controller: AbortController | null = null

const nameError = computed(() => (name.value.trim() ? null : 'Напиши, как к тебе обращаться'))
const phoneError = computed(() => {
  const digits = phone.value.replace(/\D/g, '')
  if (!digits) return 'Укажи номер - без него не сможем перезвонить'
  // Мягкая проверка: настоящая нормализация живёт на сервере, здесь только отсечь опечатки.
  if (digits.length < 11 || digits.length > 15) return 'Похоже, номер введён неверно'
  return null
})
const valid = computed(() => !nameError.value && !phoneError.value)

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

function reset() {
  name.value = ''
  phone.value = ''
  district.value = ''
  estimate.value = 'FROM_6_TO_15'
  comment.value = ''
  hpWebsite.value = ''
  captchaToken.value = ''
  captchaBroken.value = false
  failed.value = null
  ticket.value = null
  showErrors.value = false
  busy.value = false
}

async function submit() {
  showErrors.value = true
  if (!valid.value || busy.value) {
    // Тело модалки скроллится: кнопка внизу, а ошибки появляются выше линии сгиба — без
    // переноса фокуса нажатие выглядит как «кнопка не сработала» (гейты 2026-07-31).
    await nextTick()
    panel.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
    return
  }
  busy.value = true
  failed.value = null
  controller?.abort()
  controller = new AbortController()
  try {
    const out = await submitPickupRequest(
      {
        contact_name: name.value.trim(),
        phone: phone.value.trim(),
        city: 'Казань', // пока принимаем только Казань, см. селект ниже
        district: district.value.trim() || undefined,
        items_estimate: estimate.value,
        comment: comment.value.trim() || undefined,
        captcha_token: captchaToken.value || undefined,
        captcha_unavailable: captchaBroken.value || !SITEKEY,
        hp_website: hpWebsite.value,
        form_open_ms: Date.now() - openedAt,
      },
      controller.signal,
    )
    ticket.value = out.ticket
    // Цель шлём здесь, а не в обработчике клика: засчитывать надо принятую заявку, иначе в
    // статистику попадут отвалы по валидации и капче, и VK будет учиться на них.
    reachGoal('pickup_request')
    // Форма заменяется экраном успеха, сфокусированная кнопка исчезает из DOM — без явного
    // переноса фокус падает на body и следующий Tab уходит на страницу ЗА модалкой.
    await nextTick()
    done.value?.focus()
  } catch (e) {
    if ((e as Error)?.name === 'AbortError') return
    if (e instanceof ApiError && e.code === 'captcha_failed') {
      failed.value = 'Проверка не прошла. Пройди её ещё раз и отправь заявку заново'
      captchaRef.value?.reset()
    } else if (e instanceof ApiError && e.status === 429) {
      failed.value = 'Слишком часто. Попробуй чуть позже.'
    } else {
      failed.value =
        'Не получилось отправить. Проверь интернет и попробуй ещё раз или напиши на support@swapswap.ru'
    }
  } finally {
    busy.value = false
  }
}

watch(
  () => props.open,
  (open, prev) => {
    if (open && !prev) {
      lastFocused = document.activeElement as HTMLElement | null
      openedAt = Date.now()
      reset()
      pushModal(MODAL_ID)
      window.addEventListener('keydown', onKeydown, true)
      // Фокус на панель, а не на первый инпут: на iOS автофокус в поле мгновенно
      // выбрасывает клавиатуру и прячет половину формы (тот же приём в LegalModal).
      nextTick(() => panel.value?.focus())
    } else if (!open && prev) {
      window.removeEventListener('keydown', onKeydown, true)
      popModal(MODAL_ID)
      controller?.abort()
      lastFocused?.focus()
      lastFocused = null
    }
  },
)

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown, true)
  popModal(MODAL_ID)
  controller?.abort()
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
            <!-- Успех: форму убираем целиком. Человек уже всё сделал, показывать ему поля,
                 которые он может случайно отправить второй раз, незачем. -->
            <div
              v-if="ticket !== null"
              ref="done"
              class="pk__done"
              role="status"
              tabindex="-1"
            >
              <p class="pk__doneH">Заявка у нас!</p>
              <p class="pk__doneT">
                <template v-if="ticket">Номер обращения <b>{{ ticket }}</b>. </template>
                Перезвоним, как только разберём очередь. Вещи выложим от аккаунта SWAP и сами
                найдём им новых хозяев: баллы за них не начисляются, зато делать тебе ничего
                не придётся.
              </p>
              <button type="button" class="btn btn--primary" @click="close">Готово</button>
            </div>

            <form v-else class="pk__form" novalidate @submit.prevent="submit">
              <!-- Одной строкой: «Оставь контакты» форма из полей «имя» и «телефон» сообщает
                   собой, повторять это словами — тратить высоту, которой не хватает кнопке. -->
              <p class="pk__sub">
                Сначала перезвоним и обо всём договоримся — время встречи выбираешь ты.
              </p>

              <label class="fld">
                <span class="fld__l">Как к тебе обращаться</span>
                <input
                  v-model="name"
                  class="fld__i"
                  type="text"
                  maxlength="80"
                  autocomplete="given-name"
                  placeholder="Например, Мария"
                  :aria-invalid="showErrors && !!nameError"
                  :aria-describedby="showErrors && nameError ? 'pk-name-err' : undefined"
                />
                <span v-if="showErrors && nameError" id="pk-name-err" class="fld__e">
                  {{ nameError }}
                </span>
              </label>

              <label class="fld">
                <span class="fld__l">Телефон для связи</span>
                <input
                  v-model="phone"
                  class="fld__i"
                  type="tel"
                  inputmode="tel"
                  maxlength="20"
                  autocomplete="tel"
                  placeholder="+7 900 000-00-00"
                  :aria-invalid="showErrors && !!phoneError"
                  :aria-describedby="showErrors && phoneError ? 'pk-phone-err' : undefined"
                />
                <span v-if="showErrors && phoneError" id="pk-phone-err" class="fld__e">
                  {{ phoneError }}
                </span>
              </label>

              <!-- Отдельного поля «Город» здесь больше нет (owner 2026-08-01: кнопка не влезала
                   в попап). Оно занимало четыре строки — подпись, значение и двухстрочную
                   сноску — ради величины, которую нельзя изменить: город захардкожен в payload
                   (`city: 'Казань'` выше), а выбирать не из чего, пока город один.
                   Оба факта уцелели в подсказке под районом. Селекта тут не было и раньше:
                   выключенный контрол не получает фокус, его подпись не читается скринридером,
                   а по контрасту неотличим от активного — только приглашает нажать. Настоящий
                   select вернём, когда городов станет больше (гейты 2026-07-31). -->
              <label class="fld">
                <span class="fld__l">Район или метро <i>необязательно</i></span>
                <input
                  v-model="district"
                  class="fld__i"
                  type="text"
                  maxlength="80"
                  placeholder="Например, Вахитовский"
                />
                <span class="fld__h">
                  Приезжаем пока только по Казани. Точный адрес не нужен — уточним по телефону.
                </span>
              </label>

              <fieldset class="fld fld--set">
                <legend class="fld__l">Сколько примерно вещей</legend>
                <div class="chips">
                  <label v-for="e in ESTIMATES" :key="e.value" class="chip">
                    <input v-model="estimate" type="radio" name="estimate" :value="e.value" />
                    <span>{{ e.label }}</span>
                  </label>
                </div>
              </fieldset>

              <label class="fld">
                <span class="fld__l">Ещё что-то важное <i>необязательно</i></span>
                <textarea
                  v-model="comment"
                  class="fld__i fld__i--area"
                  maxlength="500"
                  rows="2"
                  placeholder="Например: вещей много, лучше приехать на машине"
                />
              </label>

              <!-- Honeypot: поле вне табуляции и вне экрана. Человек его не видит и не заполнит. -->
              <div class="hp" aria-hidden="true">
                <label>
                  Сайт
                  <input v-model="hpWebsite" type="text" tabindex="-1" autocomplete="off" />
                </label>
              </div>

              <YandexCaptcha
                v-if="SITEKEY && !captchaBroken"
                ref="captchaRef"
                v-model="captchaToken"
                :sitekey="SITEKEY"
                @error="captchaBroken = true"
              />
              <p v-if="SITEKEY && !captchaBroken" class="pk__note">
                Форма защищена SmartCaptcha от Яндекса: сервис смотрит на технические данные
                браузера, чтобы отличить человека от робота.
              </p>
              <p v-if="captchaBroken" class="pk__note">
                Проверка на робота сейчас не грузится. Ничего, отправляй заявку так - если
                понадобится, уточним детали по телефону.
              </p>

              <p v-if="failed" class="pk__err" role="alert">{{ failed }}</p>

              <button type="submit" class="btn btn--primary btn--block" :disabled="busy">
                {{ busy ? 'Отправляем…' : failed ? 'Попробовать снова' : 'Отправить заявку' }}
              </button>

              <p class="pk__legal">
                Оставляя заявку, ты подтверждаешь: тебе есть 18 лет, а вещи принадлежат тебе или
                ты вправе ими распорядиться.
              </p>
              <p class="pk__legal">
                Отправляя заявку, ты разрешаешь использовать имя и телефон, чтобы мы договорились
                о вывозе. Отдельного согласия это не требует: обращение по твоей инициативе,
                п. 5 ч. 1 ст. 6 152-ФЗ. Как мы храним данные - в
                <button type="button" class="linklike" @click="legal.open('privacy')">
                  Политике конфиденциальности</button>.
              </p>
            </form>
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

.pk__form {
  display: grid;
  gap: 1.05rem;
}
.pk__sub {
  color: var(--muted);
  font-size: var(--step--1);
  margin-bottom: 0.2rem;
}

.fld {
  display: grid;
  gap: 0.4rem;
  border: 0;
  padding: 0;
  min-width: 0;
}
.fld--set {
  margin: 0;
}
.fld__l {
  font-weight: 600;
  font-size: var(--step--1);
  color: var(--ink);
  padding: 0;
}
.fld__l i {
  font-style: normal;
  font-weight: 400;
  color: var(--muted);
}
.fld__i {
  width: 100%;
  min-height: 48px;
  padding: 0.7rem 0.9rem;
  font: inherit;
  /* 16px минимум — иначе iOS зумит страницу на фокусе поля. */
  font-size: max(16px, var(--step-0));
  color: var(--ink);
  background: var(--bg);
  border: 1.5px solid var(--line);
  border-radius: var(--r-sm);
  transition: border-color var(--dur-1) var(--ease-out);
}
.fld__i::placeholder {
  /* Плейсхолдер тоже обязан читаться: --muted даёт ~5:1 на светлой бумаге. */
  color: var(--muted);
}
.fld__i:focus {
  border-color: var(--primary);
  outline: none;
}
.fld__i[aria-invalid='true'] {
  border-color: var(--accent-deep);
}
.fld__i--area {
  min-height: 88px;
  resize: vertical;
  line-height: 1.5;
}
.fld__h {
  font-size: var(--step--1);
  color: var(--muted);
}
.fld__e {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--accent-deep);
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.chip input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.chip span {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  padding: 0 1rem;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
  color: var(--ink);
  font-size: var(--step--1);
  font-weight: 600;
  transition: background var(--dur-1) var(--ease-out), color var(--dur-1) var(--ease-out);
}
.chip input:checked + span {
  background: var(--primary-deep);
  color: var(--surface);
}
.chip input:focus-visible + span {
  outline: 2px solid var(--primary);
  outline-offset: 3px;
}

.hp {
  position: absolute;
  left: -9999px;
  width: 1px;
  height: 1px;
  overflow: hidden;
}

.pk__note,
.pk__legal {
  font-size: var(--step--1);
  color: var(--muted);
  line-height: 1.5;
}
.pk__err {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--accent-deep);
}
.linklike {
  border: 0;
  padding: 0;
  background: none;
  color: var(--primary-deep);
  font: inherit;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.pk__done:focus {
  outline: none;
}
.pk__done {
  display: grid;
  gap: 0.7rem;
  justify-items: start;
  padding-block: 0.5rem;
}
.pk__doneH {
  font-size: var(--step-1);
  font-weight: 700;
}
.pk__doneT {
  color: var(--muted);
}
.pk__done .btn {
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
