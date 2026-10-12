<script setup lang="ts">
import { computed, ref } from 'vue'
import PhIcon from '../home/PhIcon.vue'
import { PHOTO_TEXT, type PhotoKind } from '../../lib/moodboard/content'
import { deletePhoto, MoodApiError, NetworkError, uploadPhoto } from '../../lib/moodboard/api'
import { compressImage } from '../../lib/moodboard/image'
import { useMood } from '../../lib/moodboard/store'

/**
 * Один слот фото: добавить, превью, заменить, удалить.
 *
 * Один `<input type="file" accept="image/*">` БЕЗ `capture`: тогда телефон сам предлагает выбор
 * «снять сейчас / из галереи» (iOS Safari, Chrome на Android), и так же ведёт себя встроенный
 * браузер Telegram, откуда придёт большая часть людей. С `capture` камера открывается сразу,
 * а в части WebView галереи нет вовсе: человек с готовым снимком упирается в камеру.
 *
 * Сжатие до 1600 по длинной стороне на телефоне (lib/moodboard/image.ts; поворот по EXIF
 * применяется при отрисовке), отправка multipart. Неудачная загрузка держит сжатый файл в памяти:
 * «Попробовать ещё раз» не заставляет выбирать снимок заново.
 */
const props = defineProps<{
  kind: PhotoKind
  /** Подпись слота для скринридера и alt превью. */
  title: string
}>()

const store = useMood()

const status = ref<'idle' | 'preparing' | 'uploading' | 'removing'>('idle')
const error = ref<string | null>(null)
let retryBlob: Blob | null = null
const canRetry = ref(false)

const input = ref<HTMLInputElement | null>(null)

const uploaded = computed(() => store.state.photos[props.kind])
const preview = computed(() => store.previews[props.kind] ?? null)
const busy = computed(() => status.value !== 'idle')

function pick() {
  error.value = null
  input.value?.click()
}

async function onFile(e: Event) {
  const el = e.target as HTMLInputElement
  const file = el.files?.[0]
  el.value = '' // тот же файл второй раз тоже должен вызвать change
  if (!file) return
  error.value = null
  canRetry.value = false
  status.value = 'preparing'
  let blob: Blob
  try {
    blob = (await compressImage(file)).blob
  } catch {
    status.value = 'idle'
    error.value = PHOTO_TEXT.errors.decode
    return
  }
  await send(blob)
}

async function send(blob: Blob, busyTries = 0) {
  status.value = 'uploading'
  error.value = null
  canRetry.value = false
  try {
    const draft = await uploadPhoto(props.kind, blob)
    store.setPhotos(draft)
    store.setPreview(props.kind, URL.createObjectURL(blob))
    retryBlob = null
  } catch (e) {
    retryBlob = blob
    if (e instanceof MoodApiError && e.status === 404) {
      store.markLost()
    } else if (e instanceof MoodApiError && e.code === 'invalid_image') {
      error.value = PHOTO_TEXT.errors.invalid
      retryBlob = null
    } else if (e instanceof MoodApiError && e.status === 413) {
      error.value = PHOTO_TEXT.errors.tooLarge
      retryBlob = null
    } else if (e instanceof MoodApiError && e.status === 409) {
      error.value = PHOTO_TEXT.errors.limit
      retryBlob = null
    } else if (e instanceof MoodApiError && e.code === 'moodboard_upload_busy' && busyTries < 6) {
      // Бэк принимает одну загрузку на анкету за раз (security H-1): пока догружается соседний
      // слот, этот тихо ждёт и пробует снова, слот остаётся в «загружается». Только на этот код:
      // часовой лимит фото (`rate_limit_exceeded`) повтором не лечится (tester N3).
      await new Promise((r) => setTimeout(r, 2000))
      return await send(blob, busyTries + 1)
    } else if (e instanceof MoodApiError && e.status === 429) {
      error.value = PHOTO_TEXT.errors.rate
      canRetry.value = true
    } else {
      if (!(e instanceof NetworkError)) console.warn('[moodboard] photo upload failed', e)
      error.value = PHOTO_TEXT.errors.network
      canRetry.value = true
    }
  } finally {
    status.value = 'idle'
  }
}

function retry() {
  if (retryBlob) void send(retryBlob)
}

async function remove() {
  status.value = 'removing'
  error.value = null
  try {
    const draft = await deletePhoto(props.kind)
    store.setPhotos(draft)
    store.setPreview(props.kind, null)
  } catch (e) {
    if (e instanceof MoodApiError && e.status === 404) store.markLost()
    else error.value = PHOTO_TEXT.errors.network
  } finally {
    status.value = 'idle'
  }
}

const statusText = computed(() =>
  status.value === 'preparing'
    ? PHOTO_TEXT.preparing
    : status.value === 'uploading' || status.value === 'removing'
      ? PHOTO_TEXT.uploading
      : '',
)
</script>

<template>
  <div class="ps" :aria-busy="busy">
    <input
      ref="input"
      class="ps__file"
      type="file"
      accept="image/*"
      tabindex="-1"
      aria-hidden="true"
      @change="onFile"
    />

    <div v-if="uploaded" class="ps__done">
      <img v-if="preview" class="ps__thumb" :src="preview" :alt="PHOTO_TEXT.previewAlt(title)" />
      <span v-else class="ps__thumb ps__thumb--blank" aria-hidden="true">
        <PhIcon name="user" />
      </span>
      <div class="ps__doneBody">
        <span class="ps__ok"><span class="ps__tick" aria-hidden="true"></span>{{ PHOTO_TEXT.uploaded }}</span>
        <div class="ps__acts">
          <button type="button" class="btn btn--ghost ps__btn" :disabled="busy" @click="pick">
            {{ PHOTO_TEXT.replace }}<span class="mb-sr">: {{ title }}</span>
          </button>
          <button type="button" class="ps__remove" :disabled="busy" @click="remove">
            {{ PHOTO_TEXT.remove }}<span class="mb-sr">: {{ title }}</span>
          </button>
        </div>
      </div>
    </div>

    <button
      v-else
      type="button"
      class="ps__add"
      :disabled="busy"
      @click="pick"
    >
      <span class="ps__plus" aria-hidden="true"><PhIcon name="plus" /></span>
      <span class="ps__addText">
        <span class="ps__addLabel">{{ PHOTO_TEXT.add }}<span class="mb-sr">: {{ title }}</span></span>
        <span class="ps__addHint">{{ PHOTO_TEXT.addHint }}</span>
      </span>
    </button>

    <p v-if="busy" class="ps__status" role="status">
      <span class="ps__spin" aria-hidden="true"></span>{{ statusText }}
    </p>
    <div v-if="error" class="ps__err" role="alert">
      <span class="mb-error">{{ error }}</span>
      <button v-if="canRetry" type="button" class="mb-linklike ps__retry" @click="retry">
        {{ PHOTO_TEXT.errors.retry }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.ps {
  display: grid;
  gap: 0.6rem;
  min-width: 0;
}
.ps__file {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

/* Пустой слот — одна большая кнопка во всю ширину: пунктир читается как «сюда положить». */
.ps__add {
  display: flex;
  align-items: center;
  gap: 0.9rem;
  width: 100%;
  min-height: 72px;
  padding: 0.8rem 1rem;
  border: 1.5px dashed color-mix(in srgb, var(--primary-deep) 55%, transparent);
  border-radius: var(--r-md);
  background: var(--surface);
  color: var(--ink);
  text-align: left;
  transition: background var(--dur-1) var(--ease-out), border-color var(--dur-1) var(--ease-out);
}
.ps__add:active {
  background: color-mix(in srgb, var(--primary-deep) 6%, var(--surface));
}
@media (hover: hover) {
  .ps__add:hover {
    border-color: var(--primary-deep);
  }
}
.ps__add:disabled {
  opacity: 0.6;
  cursor: progress;
}
.ps__plus {
  flex: none;
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border-radius: var(--r-pill);
  background: var(--btn-bg);
  color: #fff;
  font-size: 1.2rem;
}
.ps__addText {
  display: grid;
  gap: 0.1rem;
  min-width: 0;
  line-height: 1.3;
}
.ps__addLabel {
  font-weight: 700;
}
.ps__addHint {
  font-size: var(--step--1);
  color: var(--muted);
}

.ps__acts {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.ps__btn {
  min-height: 48px;
  padding-inline: 1.1rem;
  font-size: var(--step--1);
}
.ps__btn:disabled,
.ps__remove:disabled {
  opacity: 0.55;
  cursor: progress;
  transform: none;
}

.ps__done {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 0.9rem;
  align-items: center;
  padding: 0.6rem;
  border-radius: var(--r-md);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
}
.ps__thumb {
  width: 88px;
  height: 110px;
  border-radius: var(--r-sm);
  object-fit: cover;
  background: var(--surface-sunk);
}
.ps__thumb--blank {
  display: grid;
  place-items: center;
  font-size: 2rem;
  color: var(--muted);
}
.ps__doneBody {
  display: grid;
  gap: 0.5rem;
  justify-items: start;
  min-width: 0;
}
.ps__ok {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  font-weight: 600;
  font-size: var(--step--1);
  color: var(--ink);
}
.ps__tick {
  position: relative;
  width: 18px;
  height: 18px;
  border-radius: var(--r-pill);
  background: var(--primary-deep);
}
.ps__tick::after {
  content: '';
  position: absolute;
  left: 5px;
  top: 5px;
  width: 8px;
  height: 4px;
  border-left: 2px solid var(--surface);
  border-bottom: 2px solid var(--surface);
  transform: rotate(-45deg);
}
.ps__remove {
  min-height: 48px;
  padding: 0 0.6rem;
  border: 0;
  background: none;
  color: var(--muted);
  font-size: var(--step--1);
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.ps__remove:hover {
  color: var(--accent-deep);
}

.ps__status {
  display: inline-flex;
  align-items: center;
  gap: 0.55rem;
  font-size: var(--step--1);
  color: var(--muted);
}
.ps__spin {
  width: 16px;
  height: 16px;
  border-radius: var(--r-pill);
  border: 2px solid var(--line);
  border-top-color: var(--primary-deep);
  animation: ps-spin 0.8s linear infinite;
}
@keyframes ps-spin {
  to {
    transform: rotate(360deg);
  }
}
.ps__err {
  display: grid;
  gap: 0.2rem;
  justify-items: start;
}
.ps__retry {
  min-height: 48px;
  font-weight: 600;
  font-size: var(--step--1);
}

@media (prefers-reduced-motion: reduce) {
  .ps__add {
    transition: none;
  }
  .ps__spin {
    animation-duration: 2.4s;
  }
}
</style>
