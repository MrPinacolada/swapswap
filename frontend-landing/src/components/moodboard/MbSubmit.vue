<script setup lang="ts">
import { computed, ref } from 'vue'
import YandexCaptcha from '../YandexCaptcha.vue'
import { APPLY, MISSING_LABELS, SUBMIT } from '../../lib/moodboard/content'
import { MoodApiError, NetworkError, submitApplication } from '../../lib/moodboard/api'
import { missingItems, type MissingItem } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Отправка: проверка, что всё на месте (три фото, рост, ответы), капча второй раз (спека §4) и
 * `POST /moodboard/application/submit`. Сервер на успехе гасит куку: после этого черновик не
 * открыть, страница показывает только «Спасибо».
 *
 * Список «не хватает» считаем сами (по ответам на странице) и сверяем с `details.missing`
 * сервера, если он всё же отказал: пункты, которых мы не знаем, показываем общей строкой, чтобы
 * человек не упёрся в отказ без объяснения.
 */
const emit = defineEmits<{ done: []; goto: [screen: string] }>()
const store = useMood()

const SITEKEY = ((import.meta.env.VITE_SMARTCAPTCHA_CLIENT_KEY as string | undefined) ?? '').trim()
const captchaToken = ref('')
const captchaBroken = ref(false)
const captchaRef = ref<InstanceType<typeof YandexCaptcha> | null>(null)

const busy = ref(false)
const failed = ref<string | null>(null)
/** Пункты, которые назвал сервер, а мы локально не видим. */
const serverMissing = ref<string[]>([])

const missing = computed<MissingItem[]>(() => missingItems(store.state))
const extra = computed(() =>
  serverMissing.value.filter((k) => !missing.value.some((m) => m.key === k || k.startsWith(`${m.key}.`))),
)

/** Куда вести по пункту, который назвал сервер. */
function screenFor(key: string): string {
  if (key.startsWith('photos') || key === 'height_cm') return 'photos'
  const first: Record<string, string> = {
    directions: 'dir-1',
    draping: 'drape-1',
    animals: 'animals-grid',
    plants: `plant-${store.state.order.plants[0]}`,
    questions: 'q-1',
    env: 'env-space',
  }
  return first[key.split('.')[0]] ?? 'dir-1'
}

function label(m: MissingItem): string {
  const base = MISSING_LABELS[m.key] ?? m.key
  return m.note ? `${base}: ${m.note}` : base
}

async function submit() {
  if (busy.value || missing.value.length) return
  busy.value = true
  failed.value = null
  serverMissing.value = []
  // `done` экрана отправки уходит ДО самой отправки: после неё кука погашена и PATCH не пройдёт.
  store.event('done', 'submit')
  try {
    const saved = await store.flushAll()
    if (store.lost.value) return
    if (!saved) {
      failed.value = SUBMIT.unsaved
      return
    }
    await submitApplication({
      captcha_token: captchaToken.value || null,
      captcha_unavailable: captchaBroken.value || !SITEKEY,
    })
    emit('done')
  } catch (e) {
    if (e instanceof MoodApiError && e.code === 'moodboard_incomplete') {
      const details = e.details as { missing?: unknown } | null
      serverMissing.value = Array.isArray(details?.missing)
        ? details.missing.filter((x): x is string => typeof x === 'string')
        : []
      // Если на странице всё есть, а сервер не видит, значит раздел когда-то не доехал:
      // кладём всё в очередь заново, следующая попытка отправит уже полную анкету.
      store.resaveAll()
      void store.flush()
      failed.value = SUBMIT.errors.incomplete
      // Капчу не сбрасываем: бэк проверяет полноту ДО неё, токен не сгорел.
    } else if (e instanceof MoodApiError && e.code === 'captcha_failed') {
      failed.value = SUBMIT.errors.captcha
      captchaRef.value?.reset()
    } else if (e instanceof MoodApiError && e.status === 404) {
      store.markLost()
    } else if (e instanceof MoodApiError && e.status === 429) {
      failed.value = SUBMIT.errors.rate
    } else {
      if (!(e instanceof NetworkError)) console.warn('[moodboard] submit failed', e)
      failed.value = SUBMIT.errors.network
    }
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="sb">
    <div class="sb__head">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ SUBMIT.title }}</h2>
      <p v-if="!missing.length && !extra.length" class="mb-lead">{{ SUBMIT.ready }}</p>
    </div>

    <div v-if="missing.length || extra.length" class="sb__miss">
      <p class="sb__missLead">{{ SUBMIT.missingLead }}</p>
      <ul class="sb__list">
        <li v-for="m in missing" :key="m.key" class="sb__item">
          <span>{{ label(m) }}</span>
          <button type="button" class="btn btn--ghost sb__go" @click="emit('goto', m.screen)">
            {{ SUBMIT.goTo }}<span class="mb-sr">: {{ label(m) }}</span>
          </button>
        </li>
        <li v-for="k in extra" :key="k" class="sb__item">
          <span>{{ MISSING_LABELS[k] ?? MISSING_LABELS[k.split('.')[0]] ?? k }}</span>
          <button type="button" class="btn btn--ghost sb__go" @click="emit('goto', screenFor(k))">
            {{ SUBMIT.goTo }}
          </button>
        </li>
      </ul>
    </div>

    <template v-if="!missing.length">
      <YandexCaptcha
        v-if="SITEKEY && !captchaBroken"
        ref="captchaRef"
        v-model="captchaToken"
        :sitekey="SITEKEY"
        @error="captchaBroken = true"
      />
      <p v-if="captchaBroken" class="mb-help">{{ APPLY.captchaBroken }}</p>

      <p v-if="failed" class="mb-error" role="alert">{{ failed }}</p>

      <button type="button" class="btn btn--primary btn--block" :disabled="busy" @click="submit">
        {{ busy ? SUBMIT.busy : SUBMIT.submit }}
      </button>
    </template>
  </div>
</template>

<style scoped>
.sb {
  display: grid;
  gap: 1.1rem;
}
.sb__head {
  display: grid;
  gap: 0.55rem;
}
.sb__miss {
  display: grid;
  gap: 0.6rem;
}
.sb__missLead {
  font-weight: 600;
}
.sb__list {
  display: grid;
  gap: 0.5rem;
  padding: 0;
  margin: 0;
  list-style: none;
}
.sb__item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.8rem;
  min-height: 56px;
  padding: 0.4rem 0.5rem 0.4rem 1rem;
  border-radius: var(--r-md);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
}
.sb__go {
  flex: none;
  min-height: 48px;
  padding-inline: 1rem;
  font-size: var(--step--1);
}
.btn:disabled {
  opacity: 0.6;
  cursor: progress;
  transform: none;
}
</style>
