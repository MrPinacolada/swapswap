<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import YandexCaptcha from '../YandexCaptcha.vue'
import { metrikaClientId } from '../../lib/analytics'
import { storedUtm } from '../../lib/acquisition'
import { useLegalModal } from '../../lib/useLegalModal'
import { APPLY } from '../../lib/moodboard/content'
import { createApplication, MoodApiError, NetworkError, type Draft } from '../../lib/moodboard/api'

/**
 * Шаг 1: контакты и согласие. Создаёт заявку (`POST /moodboard/application`), бэк в ответ
 * ставит HttpOnly-куку черновика; здесь её не видно и не нужно видеть (спека §4а).
 *
 * Защиты те же, что у формы вывоза (PickupRequestForm): honeypot `hp_website`, время с
 * открытия формы `form_open_ms` (сервер режет быстрее 3 с), SmartCaptcha с флагом
 * `captcha_unavailable`, если виджет не загрузился. Контакты в localStorage не пишутся никогда:
 * в очередь недоставленного уходят только ответы анкеты.
 */
const emit = defineEmits<{ created: [draft: Draft]; closed: [] }>()

const legal = useLegalModal()
const SITEKEY = ((import.meta.env.VITE_SMARTCAPTCHA_CLIENT_KEY as string | undefined) ?? '').trim()

const TG_RE = /^@?[a-zA-Z0-9_]{5,32}$/
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

const telegram = ref('')
const email = ref('')
const name = ref('')
const consent = ref(false)
const hpWebsite = ref('')
const captchaToken = ref('')
const captchaBroken = ref(false)
const captchaRef = ref<InstanceType<typeof YandexCaptcha> | null>(null)

const showErrors = ref(false)
const busy = ref(false)
const failed = ref<string | null>(null)
const root = ref<HTMLElement | null>(null)
const ymClientId = ref<string | null>(null)
let openedAt = 0
let controller: AbortController | null = null

const tgNorm = computed(() => telegram.value.trim().replace(/^@/, '').toLowerCase())
const emailNorm = computed(() => email.value.trim().toLowerCase())

const tgError = computed(() => (TG_RE.test(telegram.value.trim()) ? null : APPLY.errors.telegram))
const emailError = computed(() =>
  emailNorm.value.length <= 254 && EMAIL_RE.test(emailNorm.value) ? null : APPLY.errors.email,
)
const nameError = computed(() => {
  const n = name.value.trim().length
  return n >= 2 && n <= 40 ? null : APPLY.errors.name
})
const consentError = computed(() => (consent.value ? null : APPLY.errors.consent))
const valid = computed(() => !tgError.value && !emailError.value && !nameError.value && !consentError.value)

async function submit() {
  showErrors.value = true
  if (!valid.value || busy.value) {
    await nextTick()
    root.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
    return
  }
  busy.value = true
  failed.value = null
  controller?.abort()
  controller = new AbortController()
  try {
    const draft = await createApplication(
      {
        telegram: tgNorm.value,
        email: emailNorm.value,
        name: name.value.trim(),
        consent: true,
        captcha_token: captchaToken.value || null,
        captcha_unavailable: captchaBroken.value || !SITEKEY,
        hp_website: hpWebsite.value,
        form_open_ms: Date.now() - openedAt,
        ym_client_id: ymClientId.value ?? undefined,
        ...storedUtm(),
      },
      controller.signal,
    )
    emit('created', draft)
  } catch (e) {
    if ((e as Error)?.name === 'AbortError') return
    if (e instanceof MoodApiError && e.code === 'captcha_failed') {
      failed.value = APPLY.errors.captcha
      // Токен SmartCaptcha одноразовый и уже сгорел.
      captchaRef.value?.reset()
    } else if (e instanceof MoodApiError && e.status === 429) {
      failed.value = APPLY.errors.rate
    } else if (e instanceof MoodApiError && e.status === 404) {
      emit('closed')
    } else if (e instanceof MoodApiError && e.status === 422) {
      failed.value = APPLY.errors.invalid
    } else if (e instanceof NetworkError) {
      failed.value = APPLY.errors.network
    } else {
      failed.value = APPLY.errors.network
    }
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  openedAt = Date.now()
  void metrikaClientId().then((id) => {
    ymClientId.value = id
  })
})
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <form ref="root" class="apply" novalidate @submit.prevent="submit">
    <div class="apply__head">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ APPLY.title }}</h2>
      <p class="mb-lead">{{ APPLY.lead }}</p>
    </div>

    <label class="mb-field">
      <span class="mb-label">{{ APPLY.telegram.label }}</span>
      <input
        v-model="telegram"
        class="mb-input"
        type="text"
        inputmode="text"
        autocomplete="off"
        autocapitalize="none"
        autocorrect="off"
        spellcheck="false"
        maxlength="33"
        :placeholder="APPLY.telegram.placeholder"
        :aria-invalid="showErrors && !!tgError"
        :aria-describedby="showErrors && tgError ? 'mb-tg-err' : undefined"
      />
      <span v-if="showErrors && tgError" id="mb-tg-err" class="mb-error">{{ tgError }}</span>
    </label>

    <label class="mb-field">
      <span class="mb-label">{{ APPLY.email.label }}</span>
      <input
        v-model="email"
        class="mb-input"
        type="email"
        inputmode="email"
        autocomplete="email"
        autocapitalize="none"
        spellcheck="false"
        maxlength="254"
        :placeholder="APPLY.email.placeholder"
        :aria-invalid="showErrors && !!emailError"
        :aria-describedby="showErrors && emailError ? 'mb-email-err' : undefined"
      />
      <span v-if="showErrors && emailError" id="mb-email-err" class="mb-error">{{ emailError }}</span>
    </label>

    <label class="mb-field">
      <span class="mb-label">{{ APPLY.name.label }}</span>
      <input
        v-model="name"
        class="mb-input"
        type="text"
        autocomplete="given-name"
        maxlength="40"
        :placeholder="APPLY.name.placeholder"
        :aria-invalid="showErrors && !!nameError"
        :aria-describedby="showErrors && nameError ? 'mb-name-err' : undefined"
      />
      <span v-if="showErrors && nameError" id="mb-name-err" class="mb-error">{{ nameError }}</span>
    </label>

    <div class="consent">
      <div class="consent__row">
        <!-- Галка 24 px, а тач-зона 48: её даёт обёртка-label с полями по 12 px. -->
        <label class="consent__hit">
          <input
            id="mb-consent"
            v-model="consent"
            class="consent__box"
            type="checkbox"
            :aria-invalid="showErrors && !!consentError"
            :aria-describedby="showErrors && consentError ? 'mb-consent-err' : 'mb-consent-note'"
          />
        </label>
        <div class="consent__body">
          <label for="mb-consent" class="consent__text">{{ APPLY.consent }}</label>
          <!-- Ссылки вне <label>: тап по ним не должен ставить и снимать галку. -->
          <span class="consent__more">
            <span>{{ APPLY.consentMore }}</span>
            <button type="button" class="mb-linklike" @click="legal.open('pd-consent')">
              {{ APPLY.consentDoc }}
            </button>
            <button type="button" class="mb-linklike" @click="legal.open('privacy')">
              {{ APPLY.privacyDoc }}
            </button>
          </span>
        </div>
      </div>
      <p id="mb-consent-note" class="mb-help">{{ APPLY.consentNote }}</p>
      <p v-if="showErrors && consentError" id="mb-consent-err" class="mb-error">{{ consentError }}</p>
    </div>

    <!-- Honeypot: вне экрана и вне табуляции, человек его не заполнит. -->
    <div class="mb-hp" aria-hidden="true">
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
    <p v-if="captchaBroken" class="mb-help">{{ APPLY.captchaBroken }}</p>

    <p v-if="failed" class="mb-error" role="alert">{{ failed }}</p>

    <button type="submit" class="btn btn--primary btn--block" :disabled="busy">
      {{ busy ? APPLY.busy : APPLY.submit }}
    </button>
    <p v-if="SITEKEY && !captchaBroken" class="mb-help">{{ APPLY.captchaNote }}</p>
  </form>
</template>

<style scoped>
.apply {
  display: grid;
  gap: 1.1rem;
}
.apply__head {
  display: grid;
  gap: 0.6rem;
  margin-bottom: 0.2rem;
}

.consent {
  display: grid;
  gap: 0.5rem;
  padding: 1rem;
  border-radius: var(--r-md);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
}
.consent__row {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 0.8rem;
  align-items: start;
}
.consent__hit {
  display: grid;
  place-items: center;
  padding: 12px;
  margin: -10px -12px -12px;
  cursor: pointer;
}
.consent__box {
  width: 24px;
  height: 24px;
  margin: 0;
  accent-color: var(--primary-deep);
  cursor: pointer;
}
.consent__body {
  display: grid;
  gap: 0.35rem;
  font-size: var(--step--1);
  line-height: 1.5;
}
.consent__text {
  cursor: pointer;
  color: var(--ink);
}
/* Ссылки на документы отдельной строкой и с полной тач-зоной 48 px: в тексте согласия они
   были бы мелкими целями посреди абзаца. */
.consent__more {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  column-gap: 1rem;
  color: var(--muted);
}
.consent__more .mb-linklike {
  display: inline-flex;
  align-items: center;
  min-height: 48px;
  font-weight: 600;
}
.btn:disabled {
  opacity: 0.6;
  cursor: progress;
  transform: none;
}
</style>
