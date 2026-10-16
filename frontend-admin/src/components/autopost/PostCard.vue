<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import {
  approvePost,
  clearPostImage,
  downloadPostPhotos,
  editPostText,
  setPostImageSubtitle,
  getPost,
  markPostPublished,
  packshotPost,
  regeneratePost,
  rejectPost,
  removePost,
  requestGptImage,
  retryPost,
  testSendPost,
  unapprovePost,
  uploadPostImage,
  type AutopostCreativeTemplate,
  type AutopostPost,
  type AutopostTextTemplate,
} from '../../api/autopost'
import { ApiError } from '../../api/client'
import {
  CAPTION_LIMIT,
  KIND_BUTTON,
  KIND_LABEL,
  OCCASION_LABEL,
  STATUS_BADGE,
  captionLength,
  checkErrorText,
  checkPostText,
  fmtForDate,
  fmtMsk,
  gptImageErrorText,
  isCheckError,
  isLookKind,
  isVersionConflict,
  packshotErrorText,
  packshotProgress,
  packshotUnrendered,
  sceneEditable,
  signBadge,
} from '../../lib/autopost'
import { toast } from '../../stores/toast'
import SceneEditor from './SceneEditor.vue'
import TgPostPreview from './TgPostPreview.vue'

/**
 * Карточка поста автопостинга (§7). Слева — пост так, как его увидят в канале (креатив крупно,
 * подпись обновляется по ходу правки). Справа — правка текста, состав, шаблоны и действия.
 * Каждое действие несёт `version` (оптимистичная блокировка): 409 → плашка «пост уже изменили».
 */
const props = defineProps<{
  post: AutopostPost
  textTemplates: AutopostTextTemplate[]
  creatives: AutopostCreativeTemplate[]
}>()
const emit = defineEmits<{ update: [post: AutopostPost] }>()

const p = computed(() => props.post)
const badge = computed(() => STATUS_BADGE[p.value.status] ?? { label: p.value.status, cls: 'grey' })

// ── Текст ───────────────────────────────────────────────────────────────────────────────────────

const canEdit = computed(() => p.value.status === 'draft' || p.value.status === 'approved')
const draft = ref(p.value.text)
const dirty = computed(() => draft.value !== p.value.text)
const serverError = ref<string | null>(null)
const serverErrorCode = ref<string | null>(null)
const length = computed(() => captionLength(draft.value))
const issues = computed(() =>
  canEdit.value ? checkPostText(draft.value).filter((i) => i.code !== serverErrorCode.value) : [],
)
const textareaId = computed(() => `post-text-${p.value.id}`)
const errorId = computed(() => `post-text-err-${p.value.id}`)

// Пришла новая версия поста (перегенерация, перезагрузка) — берём её текст, если правок нет.
watch(
  () => p.value.text,
  (t) => {
    if (!dirty.value || draft.value === t) draft.value = t
  },
)
watch(draft, () => {
  serverError.value = null
  serverErrorCode.value = null
})

function resetText(): void {
  draft.value = p.value.text
  serverError.value = null
}

// ── Подпись на картинке ─────────────────────────────────────────────────────────────────────────
// Владелец 12.10: правка текста поста в картинку не попадала, туда уходила фраза стилиста. Это
// отдельное поле: что окажется строкой под вещами в следующей генерации «Нарисовать GPT».

const SUBTITLE_MAX = 90
const subDraft = ref(p.value.image_subtitle ?? '')
const subSaved = computed(() => p.value.image_subtitle ?? '')
const subDirty = computed(() => subDraft.value !== subSaved.value)
const subtitleId = computed(() => `post-subtitle-${p.value.id}`)
watch(subSaved, (t) => {
  if (!subDirty.value || subDraft.value === t) subDraft.value = t
})

async function saveSubtitle(): Promise<void> {
  if (!subDirty.value) return
  const text = subDraft.value
  const done = await run(
    'subtitle',
    () => setPostImageSubtitle(p.value.id, { subtitle: text, version: p.value.version }),
    text.trim() ? 'Подпись на картинке сохранена' : 'Картинка будет без подписи',
  )
  if (done) subDraft.value = p.value.image_subtitle ?? ''
}

async function resetSubtitle(): Promise<void> {
  const done = await run(
    'subtitle',
    () => setPostImageSubtitle(p.value.id, { reset: true, version: p.value.version }),
    'Вернул фразу стилиста',
  )
  if (done) subDraft.value = p.value.image_subtitle ?? ''
}

// ── Действия ────────────────────────────────────────────────────────────────────────────────────

type Action =
  | 'save'
  | 'approve'
  | 'unapprove'
  | 'reject'
  | 'regen-text'
  | 'regen-creative'
  | 'test'
  | 'retry'
  | 'mark'
  | 'remove'
  | 'reload'
  | 'packshot'
  | 'image'
  | 'photos'
  | 'gpt'
  | 'subtitle'
const busy = ref<Action | null>(null)
const conflict = ref(false)
/** Несохранённая правка, которую перекрыла чужая версия: не выбрасываем молча. */
const lostDraft = ref<string | null>(null)

async function run(action: Action, fn: () => Promise<AutopostPost>, ok: string): Promise<boolean> {
  if (busy.value) return false
  busy.value = action
  try {
    const next = await fn()
    conflict.value = false
    emit('update', next)
    toast.ok(ok)
    return true
  } catch (e) {
    if (isVersionConflict(e)) {
      conflict.value = true
    } else if (action === 'save' && isCheckError(e)) {
      serverError.value = checkErrorText(e as ApiError)
      serverErrorCode.value = (e as ApiError).code
    } else {
      toast.err(e)
    }
    return false
  } finally {
    busy.value = null
  }
}

async function save(): Promise<void> {
  if (!dirty.value || !draft.value.trim()) return
  const text = draft.value
  const done = await run('save', () => editPostText(p.value.id, text, p.value.version), 'Текст сохранён')
  if (done) draft.value = text
}

async function reload(): Promise<void> {
  if (busy.value) return
  busy.value = 'reload'
  try {
    const fresh = await getPost(p.value.id)
    if (dirty.value && draft.value !== fresh.text) lostDraft.value = draft.value
    draft.value = fresh.text
    conflict.value = false
    emit('update', fresh)
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = null
  }
}

function restoreLost(): void {
  if (lostDraft.value == null) return
  draft.value = lostDraft.value
  lostDraft.value = null
}

// ── Пэкшоты образа (§12.1): без них образ не публикуется ───────────────────────────────────────

/** §18.1: образ дня и образ по знаку идут одним путём (пэкшоты, раскладка, GPT, гейты). */
const isLook = computed(() => isLookKind(p.value.kind))
/** §18: рубрика. Пост сгорает иначе и несёт знак; всё остальное как у образа дня. */
const isZodiac = computed(() => p.value.kind === 'zodiac_look')
const signLabel = computed(() => signBadge(p.value))
/** §18.4: вещь, по которой узнаётся знак (hero). У образа дня null. */
const heroId = computed(() => p.value.look?.hero_product_id ?? null)
const SCORE_FMT = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 })
function fmtScore(v: number): string {
  return SCORE_FMT.format(v)
}
/** §15: стоит своя картинка — в канал уйдёт она, пэкшоты и раскладка правят креатив под низом. */
const customImage = computed(() => p.value.image_custom)
const progress = computed(() => packshotProgress(p.value))
/** Ни одна вещь ещё не пэкшотилась (или все упали) — главная кнопка «Пэкшотить». */
const canPackshotAll = computed(
  () => isLook.value && progress.value.total > 0 && progress.value.pending === 0 && progress.value.done < progress.value.total,
)
/** Все пэкшоты есть, креатив не из них — «Перерисовать креатив» (бесплатно, без fashn, §12.4). */
const canRerender = computed(() => packshotUnrendered(p.value))
/** Почему пэкшот не стартовал (выключен, уже идёт) — висит у кнопки, а не только тостом. */
const packshotNote = ref<string | null>(null)
/** Вещь, по которой нажали «Пэкшотить заново» — её кнопка показывает «Запускаю…». */
const busyMember = ref<number | null>(null)

async function packshot(productId?: number): Promise<void> {
  if (busy.value || layoutDirty.value) return // пэкшот размонтирует редактор — сначала сохранить
  if (productId != null && !window.confirm('Сделать пэкшот этой вещи заново? Это новый платный пэкшот (≈6 ₽).')) return
  busy.value = 'packshot'
  busyMember.value = productId ?? null
  try {
    const next = await packshotPost(p.value.id, p.value.version, productId)
    conflict.value = false
    packshotNote.value = null
    emit('update', next)
    toast.ok(
      productId != null
        ? 'Пэкшот вещи запущен заново'
        : next.packshot_ready
          ? 'Креатив перерисован из пэкшотов'
          : 'Пэкшоты запущены, это около минуты',
    )
  } catch (e) {
    const text = packshotErrorText(e)
    if (isVersionConflict(e)) conflict.value = true
    else if (text) packshotNote.value = text
    else toast.err(e)
  } finally {
    busy.value = null
    busyMember.value = null
  }
}

const PACKSHOT_LABEL: Record<string, string> = {
  none: 'без пэкшота',
  pending: 'делается…',
  done: 'пэкшот готов',
  failed: 'не вышел',
}

// ── Раскладка холста (§14.3): редактор открыт только при готовых пэкшотах ──────────────────────

/** У шаблона есть холст — кнопка «Разложить» показывается; откроется, когда пэкшоты готовы. */
const hasScene = computed(() => isLook.value && p.value.scene != null)
const canLayout = computed(() => sceneEditable(p.value))
const laying = ref(false)
/** В редакторе несохранённые дельты (`update:dirty`): «Опубликовать» и всё, что его размонтирует
 *  (пэкшот заново, другой креатив), закрыто — иначе правки пропали бы молча. */
const layoutDirty = ref(false)
const LAYOUT_DIRTY_HINT = 'Сначала сохрани раскладку'
/** Почему «Опубликовать» закрыта у образа дня: сначала пэкшоты, потом раскладка. При своей
 *  картинке (§15) гейты пэкшотов и раскладки не действуют, держат только несохранённые правки. */
const publishBlock = computed<string | null>(() => {
  if (!isLook.value) return null
  if (customImage.value) return layoutDirty.value ? LAYOUT_DIRTY_HINT : null
  if (!p.value.packshot_ready) return 'Сначала пэкшоты всех вещей'
  if (layoutDirty.value) return LAYOUT_DIRTY_HINT
  if (!p.value.layout_ready) return 'Сначала сохрани раскладку в «Разложить»'
  return null
})
function onLayoutUpdate(next: AutopostPost): void {
  conflict.value = false
  emit('update', next)
}
function closeLayout(): void {
  laying.value = false
  layoutDirty.value = false
}
/** Кнопка «Разложить / Свернуть»: свернуть с несохранёнными правками — только с подтверждением. */
function toggleLayout(): void {
  if (!laying.value) {
    laying.value = true
    return
  }
  if (layoutDirty.value && !window.confirm('Раскладка не сохранена. Свернуть и потерять правки?')) return
  closeLayout()
}
// Вещь перепэкшотили или сменили креатив — редактор закрывается, чтобы не держать старую сцену.
// С несохранёнными правками он остаётся: сам замораживает полотно и показывает плашку.
watch(canLayout, (ok) => {
  if (!ok && !layoutDirty.value) laying.value = false
})

// ── Своя картинка (§15): в канал уйдёт она, собранный креатив лежит под ней ─────────────────

const fileInput = ref<HTMLInputElement | null>(null)
/** Что именно идёт под `busy = 'image'`: у двух кнопок разные подписи занятости. */
const imageOp = ref<'upload' | 'clear' | null>(null)

/** Кнопка открывает системный выбор файла; сам `<input type=file>` спрятан, фокус живёт на кнопке. */
function pickImage(): void {
  if (busy.value || layoutDirty.value) return // загрузка прячет редактор — сначала сохранить
  fileInput.value?.click()
}

async function onImageFile(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = '' // тот же файл можно выбрать ещё раз (например, после 422)
  if (!file) return
  imageOp.value = 'upload'
  // 422 `autopost_image_invalid` уходит тостом с сообщением бэка как есть, 409 — плашка версии:
  // всё это уже делает `run`.
  await run('image', () => uploadPostImage(p.value.id, p.value.version, file), 'Картинка заменена, в канал уйдёт она')
  imageOp.value = null
}

async function clearImage(): Promise<void> {
  imageOp.value = 'clear'
  await run('image', () => clearPostImage(p.value.id, p.value.version), 'Вернулся собранный креатив')
  imageOp.value = null
}

// Своя картинка встала (загрузили здесь или подтянули чужую версию) — редактор раскладки
// закрывается, как при смене креатива: раскладка правит креатив под низом, его в канале не будет.
// С несохранёнными правками остаётся, чтобы не выбросить их молча.
watch(customImage, (custom) => {
  if (custom && !layoutDirty.value) laying.value = false
})

// ── Картинка GPT (§16): постер по фото вещей образа встаёт как своя картинка ──────────────────

const gpt = computed(() => p.value.gpt_image)
const gptPending = computed(() => gpt.value?.status === 'pending')
const gptFailed = computed(() => gpt.value?.status === 'failed')
/** Своя картинка пришла от GPT, а не из загрузки руками: ручная загрузка и «Вернуть собранный»
 *  сбрасывают `gpt_image` в null, так что непустое состояние при своей картинке — её. Это и
 *  `done`, и `pending`/`failed` поверх прежней картинки GPT (повтор старую не снимает). */
// Не «запись есть», а «картинка применена»: повтор GPT поверх ручной своей картинки до итога
// держит запись `pending`/`failed`, а картинка под ней всё ещё ручная (tester §16 L-1).
const gptBadge = computed(() => customImage.value && gpt.value?.applied === true)
/** Почему «Нарисовать GPT» закрыта: несохранённая раскладка главнее (как у «Своя картинка»),
 *  дальше причина бэка (выключено, нет ключа), дальше уже идущий рисунок. */
const gptBlock = computed<string | null>(() => {
  if (layoutDirty.value) return LAYOUT_DIRTY_HINT
  if (p.value.gpt_image_reason) return p.value.gpt_image_reason
  if (gptPending.value) return 'GPT уже рисует картинку'
  return null
})

async function drawGpt(): Promise<void> {
  if (busy.value || gptBlock.value) return
  // Платно, и прежняя картинка (GPT или загруженная руками) заменится — спрашиваем в обоих случаях.
  if (
    (gpt.value?.status === 'done' || customImage.value) &&
    !window.confirm('Нарисовать заново? Это платно, прежняя картинка заменится')
  ) {
    return
  }
  busy.value = 'gpt'
  try {
    const next = await requestGptImage(p.value.id, p.value.version)
    conflict.value = false
    emit('update', next)
    toast.ok('GPT рисует картинку, это около минуты')
  } catch (e) {
    // 409 unavailable/busy и 429 quota — тостом с текстом бэка; остальные 409 — чужая версия.
    const text = gptImageErrorText(e)
    if (text) toast.warn(text)
    else if (isVersionConflict(e)) conflict.value = true
    else toast.err(e)
  } finally {
    busy.value = null
  }
}

// ── Скачать фото (§15.6): ZIP с фото вещей и пэкшотами, у сделки одно фото ───────────────────

async function downloadPhotos(): Promise<void> {
  if (busy.value) return
  busy.value = 'photos'
  try {
    await downloadPostPhotos(p.value.id)
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = null
  }
}

function approve(): Promise<boolean> {
  return run('approve', () => approvePost(p.value.id, p.value.version), 'Пост встал в очередь на отправку')
}
function unapprove(): Promise<boolean> {
  return run('unapprove', () => unapprovePost(p.value.id, p.value.version), 'Пост вернулся в черновики')
}

// Отклонение: причина обязательна, поле раскрывается на месте, без модалки.
const rejecting = ref(false)
const rejectReason = ref('')
const rejectInput = ref<HTMLInputElement | null>(null)
async function openReject(): Promise<void> {
  rejecting.value = true
  await nextTick()
  rejectInput.value?.focus()
}
async function reject(): Promise<void> {
  const reason = rejectReason.value.trim()
  if (!reason) return
  if (layoutDirty.value && !window.confirm('Раскладка не сохранена и пропадёт. Отклонить пост?')) return
  const done = await run('reject', () => rejectPost(p.value.id, reason, p.value.version), 'Пост отклонён')
  if (done) {
    rejecting.value = false
    rejectReason.value = ''
    closeLayout()
  }
}

async function testSend(): Promise<void> {
  if (busy.value) return
  busy.value = 'test'
  try {
    const res = await testSendPost(p.value.id)
    if (res.ok) toast.ok('Ушло в служебный чат. Проверь, как выглядит')
    else toast.warn(res.error ? `Не ушло: ${res.error}` : 'Не ушло в служебный чат')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = null
  }
}

function retry(): Promise<boolean> {
  return run('retry', () => retryPost(p.value.id), 'Пост снова в очереди на отправку')
}

const marking = ref(false)
const markUrl = ref('')
const markUrlOk = computed(() => {
  const v = markUrl.value.trim()
  return v === '' || /^https:\/\/t\.me\/\S+$/i.test(v)
})
async function markPublished(): Promise<void> {
  if (!markUrlOk.value) return
  const url = markUrl.value.trim() || undefined
  const done = await run('mark', () => markPostPublished(p.value.id, url), 'Отмечен опубликованным')
  if (done) {
    marking.value = false
    markUrl.value = ''
  }
}

function remove(): void {
  if (!window.confirm('Снять пост из канала? Сообщение удалится в Telegram у всех подписчиков.')) return
  void run('remove', () => removePost(p.value.id), 'Пост снят из канала')
}

// ── Перегенерация: другой текст / другой креатив с тем же образом или сделкой ──────────────────

const textOptions = computed(() =>
  props.textTemplates.filter((t) => t.kind === p.value.kind && t.is_active && !t.archived_at),
)
/** Число мест под фото, которое нужно креативу: состав образа (или 1 у сделки). */
const slotsNeeded = computed(() => (p.value.kind === 'deal_done' ? 1 : (p.value.look?.members.length ?? null)))
/** §14: у шаблона с холстом `layouts` пуст — он подходит под любое число вещей. */
const creativeOptions = computed(() =>
  props.creatives.filter(
    (c) =>
      c.kind === p.value.kind &&
      c.is_active &&
      (slotsNeeded.value == null || c.layouts.length === 0 || c.layouts.includes(slotsNeeded.value)),
  ),
)
const otherTexts = computed(() => textOptions.value.filter((t) => t.id !== p.value.text_template_id))
const otherCreatives = computed(() => creativeOptions.value.filter((c) => c.id !== p.value.creative_template_id))

const textMenu = ref<HTMLDetailsElement | null>(null)
const creativeMenu = ref<HTMLDetailsElement | null>(null)

function pickRandom<T>(list: T[]): T | undefined {
  return list[Math.floor(Math.random() * list.length)]
}

function regenText(id?: number): void {
  if (textMenu.value) textMenu.value.open = false
  const target = id ?? pickRandom(otherTexts.value)?.id
  if (target == null) return
  if (dirty.value && !window.confirm('Новый текст заменит твою несохранённую правку. Продолжить?')) return
  void run(
    'regen-text',
    () => regeneratePost(p.value.id, { text_template_id: target, version: p.value.version }),
    'Текст собран заново',
  ).then((done) => {
    if (done) serverError.value = null
  })
}

function regenCreative(id?: number): void {
  if (creativeMenu.value) creativeMenu.value.open = false
  if (layoutDirty.value) return // другой креатив = другой холст или его нет: сначала сохранить
  const target = id ?? pickRandom(otherCreatives.value)?.id
  if (target == null) return
  void run(
    'regen-creative',
    () => regeneratePost(p.value.id, { creative_template_id: target, version: p.value.version }),
    'Креатив собран заново',
  )
}

const textTemplateName = computed(() => {
  const id = p.value.text_template_id
  if (id == null) return null
  return props.textTemplates.find((t) => t.id === id)?.name ?? `#${id}`
})
const creativeKey = computed(() => {
  const id = p.value.creative_template_id
  if (id == null) return null
  return props.creatives.find((c) => c.id === id)?.key ?? `#${id}`
})

// ── Состав ──────────────────────────────────────────────────────────────────────────────────────

const SETTLED_BY: Record<string, string> = {
  receiver: 'забрала, подтвердила получательница',
  RECEIVER: 'забрала, подтвердила получательница',
  auto: 'автозачёт через 72 ч',
  AUTO: 'автозачёт через 72 ч',
  timeout: 'автозачёт через 72 ч',
  TIMEOUT: 'автозачёт через 72 ч',
}

function isInternal(url: string): boolean {
  return url.startsWith('/') && !url.startsWith('//')
}

const titleLine = computed(() => {
  if (isLook.value) {
    if (p.value.for_date) return `Образ на ${fmtForDate(p.value.for_date)}`
    return isZodiac.value ? 'Образ по знаку' : 'Образ дня'
  }
  const d = p.value.deal
  if (!d) return 'Сделка Даром'
  return d.city ? `Сделка #${d.id}, ${d.city}` : `Сделка #${d.id}`
})
</script>

<template>
  <article class="card post" :aria-labelledby="`post-title-${post.id}`">
    <div class="post__visual">
      <TgPostPreview :caption="canEdit ? draft : post.text" :image-url="post.image_url" :button="KIND_BUTTON[post.kind]" />
      <a v-if="post.image_url" :href="post.image_url" target="_blank" rel="noopener" class="small-link">
        {{ post.image_custom ? 'Картинка в полном размере ↗' : 'Креатив в полном размере ↗' }}
      </a>
      <!-- §15: своя картинка вместо собранного креатива. Бейдж виден в любом статусе, кнопки
           только там, где пост ещё можно править. -->
      <div v-if="canEdit || post.image_custom" class="post__visual-actions">
        <!-- §16: своя картинка от GPT получает свой бейдж; «своя картинка» остаётся у ручной. -->
        <span
          v-if="post.image_custom"
          class="badge rose"
          :title="
            gptBadge
              ? 'В канал уйдёт картинка GPT, а не собранный креатив'
              : 'В канал уйдёт эта картинка, а не собранный креатив'
          "
        >
          {{ gptBadge ? 'картинка GPT' : 'своя картинка' }}
        </span>
        <template v-if="canEdit">
          <input
            ref="fileInput"
            class="sr-only"
            type="file"
            accept="image/jpeg,image/png"
            tabindex="-1"
            aria-label="Файл своей картинки, JPEG или PNG"
            :disabled="busy !== null || layoutDirty"
            @change="onImageFile"
          />
          <button
            class="btn small ghost"
            type="button"
            :disabled="busy !== null || layoutDirty"
            :title="layoutDirty ? LAYOUT_DIRTY_HINT : 'JPEG или PNG до 8 МБ'"
            @click="pickImage"
          >
            {{
              busy === 'image' && imageOp === 'upload' ? 'Загружаю…' : post.image_custom ? 'Заменить картинку' : 'Своя картинка'
            }}
          </button>
          <!-- §16: постер от GPT по фото вещей образа; только у образа дня, платно, повтор с
               подтверждением. Закрыта с подсказкой-причиной, как «Разложить». -->
          <button
            v-if="isLook"
            class="btn small ghost"
            type="button"
            :disabled="busy !== null || gptBlock !== null"
            :title="gptBlock ?? 'GPT нарисует постер по фото вещей образа: платно, около минуты'"
            @click="drawGpt"
          >
            {{ busy === 'gpt' ? 'Запускаю…' : 'Нарисовать GPT' }}
          </button>
          <button
            v-if="post.image_custom"
            class="btn small ghost"
            type="button"
            :disabled="busy !== null"
            title="Снять свою картинку: собранный креатив лежит под ней, перерисовывать не надо"
            @click="clearImage"
          >
            {{ busy === 'image' && imageOp === 'clear' ? 'Возвращаю…' : 'Вернуть собранный' }}
          </button>
        </template>
      </div>
      <!-- §16: ход рисунка GPT под превью; итог приходит опросом страницы раз в 5 с, пока
           `pending` (AutopostQueuePage, как пэкшоты). Та же кнопка выше повторяет при `failed`. -->
      <p v-if="canEdit && isLook && gptPending" class="gpt-state" role="status">
        <span class="spinner spinner--inline" aria-hidden="true" />GPT рисует картинку, около минуты
      </p>
      <p v-else-if="canEdit && isLook && gptFailed" class="issue" role="status">
        GPT не нарисовал<template v-if="gpt?.error">: {{ gpt?.error }}</template
        ><template v-else>, причину не сообщил.</template>
      </p>
    </div>

    <div class="post__body">
      <header class="post__head">
        <div class="post__title">
          <h2 :id="`post-title-${post.id}`">{{ titleLine }}</h2>
          <p class="cap muted">{{ KIND_LABEL[post.kind] }} · #{{ post.id }} · собран {{ fmtMsk(post.created_at) }}</p>
        </div>
        <div class="post__badges">
          <span class="badge" :class="badge.cls">{{ badge.label }}</span>
          <!-- §18.7: знак поста рубрики; «· сезон» у поста в день смены знака. -->
          <span
            v-if="signLabel"
            class="badge rose"
            :title="post.occasion ? `Повод: ${OCCASION_LABEL[post.occasion]}` : 'Образ по знаку зодиака'"
            >{{ signLabel }}</span
          >
          <span v-if="post.out_of_turn" class="badge rose" title="Собран кнопкой, сверх образа дня">вне очереди</span>
          <span
            v-if="isLook && post.look?.stylist"
            class="badge"
            :class="post.look.stylist.ok ? 'green' : 'grey'"
            :title="
              post.look.stylist.ok
                ? 'Образ и фразу настроения подобрал Opus'
                : 'Образ собран подборщиком по правилам, без настроения'
            "
            >{{ post.look.stylist.ok ? 'Стилист: Opus' : 'Стилист: по правилам' }}</span
          >
          <span v-if="post.flags?.account_deleted" class="badge danger">аккаунт удалён</span>
        </div>
      </header>

      <!-- Статусная строка: то, что модератору надо знать раньше текста. -->
      <p v-if="post.status === 'draft' && post.out_of_turn" class="note">
        Внеочередной образ: после «Опубликовать» <strong>уйдёт в канал сразу</strong>, без окна 09:00–21:00 и паузы
        между постами. В конце дня не сгорает.
      </p>
      <p v-else-if="post.status === 'draft' && isZodiac && post.occasion === 'manual'" class="note">
        Собран кнопкой: после «Опубликовать» <strong>уйдёт в канал сразу</strong>, без окна 09:00–21:00 и паузы
        между постами. Сгорит через два дня, если не одобрить.
      </p>
      <p v-if="post.status === 'draft' && post.fail_reason" class="note note--bad" role="status">
        {{ post.fail_reason }}
      </p>
      <p v-if="post.status === 'approved' && post.scheduled_for" class="note">
        Уйдёт в канал <strong>{{ fmtMsk(post.scheduled_for) }}</strong>. До отправки можно вернуть в черновики.
      </p>
      <p v-else-if="post.status === 'approved'" class="note">Ждёт слота в окне 09:00–21:00 МСК.</p>
      <p v-else-if="post.status === 'publishing'" class="note">Отправляется в Telegram прямо сейчас.</p>
      <p v-else-if="post.status === 'published'" class="note">
        В канале с {{ fmtMsk(post.published_at) }}.
        <template v-if="post.flags?.account_deleted">
          Отдающая удалила аккаунт: пост лучше снять из канала.
        </template>
      </p>
      <p v-else-if="post.status === 'failed'" class="note note--bad" role="status">
        <strong>Не отправился.</strong> {{ post.fail_reason || 'Telegram отказал после повторов.' }}
        Перед «Повторить» загляни в канал: если пост уже там, жми «Отметить опубликованным», иначе выйдет дубль.
      </p>
      <p v-else-if="post.status === 'rejected'" class="note">
        Отклонён<template v-if="post.decided_at"> {{ fmtMsk(post.decided_at) }}</template
        ><template v-if="post.decided_by">, {{ post.decided_by }}</template
        >.<template v-if="post.fail_reason"> Причина: {{ post.fail_reason }}</template>
      </p>
      <!-- §18.5: сезонный пост рубрики сгорает в конце своего дня, «знак дня» и ручной через 2 дня. -->
      <p v-else-if="post.status === 'expired' && isZodiac && post.occasion !== 'season'" class="note">
        Пост рубрики не одобрили за два дня после своего дня.
      </p>
      <p v-else-if="post.status === 'expired'" class="note">Образ не одобрили до конца своего дня.</p>
      <p v-else-if="post.status === 'removed'" class="note">
        Снят из канала<template v-if="post.decided_at"> {{ fmtMsk(post.decided_at) }}</template>.
      </p>

      <div v-if="conflict" class="conflict" role="alert">
        <p>
          <strong>Пост уже изменили</strong> в другой вкладке или другой модератор. Загрузи свежую версию и
          повтори действие.
        </p>
        <button class="btn small" type="button" :disabled="busy === 'reload'" @click="reload">
          {{ busy === 'reload' ? 'Загружаю…' : 'Загрузить свежую версию' }}
        </button>
      </div>
      <div v-if="lostDraft != null" class="lost">
        <p class="cap">Твоя несохранённая правка:</p>
        <p class="lost__text">{{ lostDraft }}</p>
        <div class="row">
          <button class="btn small ghost" type="button" @click="restoreLost">Вернуть в редактор</button>
          <button class="btn small ghost" type="button" @click="lostDraft = null">Не нужна</button>
        </div>
      </div>

      <!-- Текст -->
      <div v-if="canEdit" class="field text-field">
        <div class="label-row">
          <label :for="textareaId">Подпись к посту</label>
          <span class="counter num" :class="{ over: length > CAPTION_LIMIT }" aria-live="polite">
            {{ length }} / {{ CAPTION_LIMIT }}
          </span>
        </div>
        <textarea
          :id="textareaId"
          v-model="draft"
          rows="6"
          :aria-invalid="serverError ? 'true' : undefined"
          :aria-describedby="serverError || issues.length ? errorId : undefined"
          @keydown.meta.enter.prevent="save"
          @keydown.ctrl.enter.prevent="save"
        />
        <div v-if="serverError || issues.length" :id="errorId" class="issues">
          <p v-if="serverError" class="issue issue--server" role="alert">{{ serverError }}</p>
          <p v-for="(it, i) in issues" :key="i" class="issue">{{ it.text }}</p>
        </div>
        <span class="hint">Можно &lt;b&gt;, &lt;i&gt;, &lt;u&gt;, &lt;s&gt;. Сохранить: Ctrl+Enter.</span>
        <div v-if="dirty" class="row">
          <button class="btn small" type="button" :disabled="busy !== null || !draft.trim()" @click="save">
            {{ busy === 'save' ? 'Сохраняю…' : 'Сохранить текст' }}
          </button>
          <button class="btn small ghost" type="button" :disabled="busy !== null" @click="resetText">
            Вернуть как было
          </button>
        </div>
      </div>

      <!-- Подпись на картинке (владелец 12.10) -->
      <div v-if="canEdit && isLook" class="field text-field">
        <div class="label-row">
          <label :for="subtitleId">Подпись на картинке</label>
          <span class="counter num" :class="{ over: subDraft.length > SUBTITLE_MAX }" aria-live="polite">
            {{ subDraft.length }} / {{ SUBTITLE_MAX }}
          </span>
        </div>
        <input
          :id="subtitleId"
          v-model="subDraft"
          type="text"
          :maxlength="SUBTITLE_MAX"
          placeholder="Без подписи"
          @keydown.enter.prevent="saveSubtitle"
        />
        <span class="hint">
          Строка под вещами на картинке GPT, уйдёт в следующую генерацию «Нарисовать GPT». Уже нарисованную
          картинку не меняет. Пусто — картинка без подписи.
          <template v-if="!post.image_subtitle_edited"> Сейчас здесь фраза стилиста.</template>
        </span>
        <div v-if="subDirty || post.image_subtitle_edited" class="row">
          <button
            v-if="subDirty"
            class="btn small"
            type="button"
            :disabled="busy !== null"
            @click="saveSubtitle"
          >
            {{ busy === 'subtitle' ? 'Сохраняю…' : 'Сохранить подпись' }}
          </button>
          <button
            v-if="subDirty"
            class="btn small ghost"
            type="button"
            :disabled="busy !== null"
            @click="subDraft = subSaved"
          >
            Вернуть как было
          </button>
          <button
            v-if="!subDirty && post.image_subtitle_edited"
            class="btn small ghost"
            type="button"
            :disabled="busy !== null"
            @click="resetSubtitle"
          >
            Вернуть фразу стилиста
          </button>
        </div>
      </div>

      <!-- Состав -->
      <section v-if="post.look?.members.length" class="block" aria-label="Состав образа">
        <div class="block__head">
          <h3 class="cap muted">Состав образа</h3>
          <div class="block__tools">
            <!-- При своей картинке (§15) счётчик пэкшотов не нужен: в канал они не попадут. -->
            <span
              v-if="isLook && !post.image_custom && (progress.done || progress.pending || progress.failed)"
              class="cap progress num"
              :class="{ 'progress--ok': post.packshot_ready }"
              role="status"
              aria-live="polite"
            >
              Пэкшоты: {{ progress.done }} из {{ progress.total }}<template v-if="progress.pending"> · делается…</template>
            </span>
            <!-- §15.6: один ZIP с фото вещей и готовыми пэкшотами, в любом статусе поста. -->
            <button
              class="btn small ghost"
              type="button"
              :disabled="busy !== null"
              title="ZIP: фото каждой вещи как в рендере и готовые пэкшоты"
              @click="downloadPhotos"
            >
              {{ busy === 'photos' ? 'Готовлю…' : 'Скачать фото' }}
            </button>
          </div>
        </div>
        <ul class="members">
          <li v-for="m in post.look.members" :key="m.product_id" class="member">
            <img
              v-if="m.packshot_url || m.photo_url"
              :src="m.packshot_url ?? m.photo_url ?? undefined"
              alt=""
              class="member__photo"
              :class="{ 'member__photo--shot': m.packshot_url }"
              loading="lazy"
            />
            <div v-else class="member__photo" />
            <div class="member__text">
              <span class="member__title">{{ m.title ?? `Товар #${m.product_id} (нет в каталоге)` }}</span>
              <span v-if="m.store_name" class="cap muted">{{ m.store_name }}</span>
              <!-- §18.4: hero-вещь рубрики и скор вещи под знак (0..1), чтобы было видно, почему она. -->
              <span v-if="heroId === m.product_id || m.sign_score != null" class="member__sign cap">
                <span
                  v-if="heroId === m.product_id"
                  class="badge rose"
                  title="Стилист выбрал её как вещь, по которой узнаётся знак"
                  >по ней узнаётся знак</span
                >
                <span v-if="m.sign_score != null" class="muted num" title="Скор вещи под знак, от 0 до 1"
                  >скор {{ fmtScore(m.sign_score) }}</span
                >
              </span>
              <span
                v-if="isLook && !post.image_custom && m.packshot_status !== 'none'"
                class="cap shot"
                :class="`shot--${m.packshot_status}`"
              >
                <span class="shot__dot" aria-hidden="true" />{{ PACKSHOT_LABEL[m.packshot_status] }}<template
                  v-if="m.packshot_status === 'failed' && m.packshot_error"
                  >: {{ m.packshot_error }}</template
                >
              </span>
            </div>
            <button
              v-if="
                isLook &&
                !post.image_custom &&
                post.status === 'draft' &&
                (m.packshot_status === 'done' || m.packshot_status === 'failed')
              "
              class="btn small ghost"
              type="button"
              :disabled="busy !== null || layoutDirty"
              :title="layoutDirty ? LAYOUT_DIRTY_HINT : undefined"
              @click="packshot(m.product_id)"
            >
              {{ busyMember === m.product_id ? 'Запускаю…' : 'Пэкшотить заново' }}
            </button>
            <!-- §15.6: публичные URL фото и пэкшота открываются во вкладке, сохранить можно оттуда. -->
            <span class="member__links cap">
              <a
                v-if="m.photo_url"
                :href="m.photo_url"
                target="_blank"
                rel="noopener"
                :aria-label="`Фото вещи «${m.title ?? m.product_id}» в новой вкладке`"
                >фото</a
              >
              <a
                v-if="m.packshot_url"
                :href="m.packshot_url"
                target="_blank"
                rel="noopener"
                :aria-label="`Пэкшот вещи «${m.title ?? m.product_id}» в новой вкладке`"
                >пэкшот</a
              >
              <template v-if="m.admin_url">
                <RouterLink v-if="isInternal(m.admin_url)" :to="m.admin_url">в CRM</RouterLink>
                <a v-else :href="m.admin_url" target="_blank" rel="noopener">в CRM ↗</a>
              </template>
            </span>
          </li>
        </ul>
        <!-- §13.8: одна фраза стилиста для модератора, почему вещи вместе. -->
        <p v-if="post.look.stylist?.why" class="why cap">
          <span class="muted">Стилист:</span> {{ post.look.stylist.why }}
        </p>
      </section>
      <section v-else-if="post.deal" class="block" aria-label="Сделка">
        <div class="block__head">
          <h3 class="cap muted">Сделка</h3>
          <!-- §15.6: у сделки в ZIP одно фото вещи. -->
          <button
            class="btn small ghost"
            type="button"
            :disabled="busy !== null"
            title="ZIP с фото вещи"
            @click="downloadPhotos"
          >
            {{ busy === 'photos' ? 'Готовлю…' : 'Скачать фото' }}
          </button>
        </div>
        <dl class="facts">
          <div v-if="post.deal.city"><dt>Город</dt><dd>{{ post.deal.city }}</dd></div>
          <div v-if="post.deal.category"><dt>Категория</dt><dd>{{ post.deal.category }}</dd></div>
          <div v-if="post.deal.settled_at">
            <dt>Передана</dt>
            <dd>
              {{ fmtMsk(post.deal.settled_at) }}
              <template v-if="post.deal.settled_by">
                · {{ SETTLED_BY[post.deal.settled_by] ?? post.deal.settled_by }}
              </template>
            </dd>
          </div>
        </dl>
        <RouterLink :to="`/deals/${post.deal.id}`" class="cap">Открыть сделку #{{ post.deal.id }} в CRM</RouterLink>
      </section>

      <dl class="facts facts--templates">
        <div><dt>Шаблон текста</dt><dd>{{ textTemplateName ?? 'не указан' }}</dd></div>
        <div><dt>Шаблон креатива</dt><dd class="mono">{{ creativeKey ?? 'не указан' }}</dd></div>
        <div v-if="isZodiac && post.occasion"><dt>Повод</dt><dd>{{ OCCASION_LABEL[post.occasion] }}</dd></div>
      </dl>

      <!-- Раскладка холста (§14.3) -->
      <SceneEditor
        v-if="laying && (canLayout || layoutDirty)"
        :post="post"
        :busy="busy !== null"
        @update="onLayoutUpdate"
        @update:dirty="layoutDirty = $event"
        @close="closeLayout"
      />

      <!-- Действия -->
      <!-- §15: при своей картинке пэкшоты, «Разложить», «Перерисовать» и «Другой креатив» спрятаны
           за одной строкой; с несохранённой раскладкой подсказка про неё главнее. -->
      <p v-if="canEdit && post.image_custom && !layoutDirty" class="hint" :id="`publish-hint-${post.id}`">
        <template v-if="isLook && gptBadge">В канал уйдёт картинка GPT, пэкшоты и раскладка не нужны.</template>
        <template v-else-if="isLook">В канал уйдёт твоя картинка, пэкшоты и раскладка не нужны.</template>
        <template v-else>В канал уйдёт твоя картинка, не собранный креатив.</template>
      </p>
      <p
        v-else-if="post.status === 'draft' && isLook && !post.packshot_ready"
        class="hint"
        :id="`publish-hint-${post.id}`"
      >
        <template v-if="progress.pending">Пэкшоты делаются, креатив перерисуется сам. Потом можно публиковать.</template>
        <template v-else-if="canRerender && !post.fail_reason">Пэкшоты готовы, креатив перерисовывается…</template>
        <template v-else-if="canRerender">Пэкшоты готовы, а креатив из них не собрался: «Перерисовать креатив» — бесплатно.</template>
        <template v-else>Образ публикуется только с пэкшотами всех вещей: сначала «Пэкшотить», потом посмотри креатив.</template>
      </p>
      <p v-else-if="post.status === 'draft' && isLook && layoutDirty" class="hint" :id="`publish-hint-${post.id}`">
        Раскладка не сохранена: «Сохранить и перерисовать» в редакторе, потом публиковать.
      </p>
      <p
        v-else-if="post.status === 'draft' && isLook && !post.layout_ready"
        class="hint"
        :id="`publish-hint-${post.id}`"
      >
        Креатив ещё не перерисован из текущей раскладки: открой «Разложить» и сохрани её.
      </p>
      <p v-if="post.status === 'draft' && packshotNote" class="issue" role="alert">{{ packshotNote }}</p>
      <div v-if="post.status === 'draft'" class="actions">
        <button
          v-if="canPackshotAll && !post.image_custom"
          class="btn small"
          type="button"
          :disabled="busy !== null || layoutDirty"
          :title="layoutDirty ? LAYOUT_DIRTY_HINT : undefined"
          @click="packshot()"
        >
          {{ busy === 'packshot' && busyMember == null ? 'Запускаю…' : progress.failed ? 'Пэкшотить остальные' : 'Пэкшотить' }}
        </button>
        <button
          v-if="canRerender"
          class="btn small"
          type="button"
          :disabled="busy !== null || layoutDirty"
          :title="layoutDirty ? LAYOUT_DIRTY_HINT : undefined"
          @click="packshot()"
        >
          {{ busy === 'packshot' && busyMember == null ? 'Перерисовываю…' : 'Перерисовать креатив' }}
        </button>
        <button
          v-if="hasScene && !post.image_custom"
          class="btn small"
          type="button"
          :disabled="busy !== null || (!canLayout && !laying)"
          :title="canLayout || laying ? undefined : 'Сначала пэкшоты всех вещей'"
          :aria-pressed="laying"
          @click="toggleLayout"
        >
          {{ laying ? 'Свернуть раскладку' : 'Разложить' }}
        </button>
        <button
          class="btn small give"
          type="button"
          :disabled="busy !== null || dirty || publishBlock !== null"
          :title="dirty ? 'Сначала сохрани текст' : (publishBlock ?? undefined)"
          :aria-describedby="publishBlock ? `publish-hint-${post.id}` : undefined"
          @click="approve"
        >
          {{ busy === 'approve' ? 'Ставлю в очередь…' : post.out_of_turn || (isZodiac && post.occasion === 'manual') ? 'Опубликовать сразу' : 'Опубликовать' }}
        </button>
        <details ref="textMenu" class="menu">
          <summary class="btn small ghost" :class="{ disabled: busy !== null || !otherTexts.length }">
            {{ busy === 'regen-text' ? 'Собираю…' : 'Другой текст' }}
          </summary>
          <div class="menu__list" role="menu">
            <button type="button" role="menuitem" :disabled="!otherTexts.length" @click="regenText()">
              Любой другой
            </button>
            <button
              v-for="t in textOptions"
              :key="t.id"
              type="button"
              role="menuitem"
              :disabled="t.id === post.text_template_id"
              @click="regenText(t.id)"
            >
              {{ t.name }}<span v-if="t.id === post.text_template_id" class="muted"> · сейчас</span>
            </button>
          </div>
        </details>
        <!-- §18.7: у вида ни одного активного шаблона. Рядом с кнопкой, не внутри закрытого меню. -->
        <span v-if="!textOptions.length" class="cap muted menu__note" role="note">Нет шаблонов для этого вида</span>
        <details v-if="!post.image_custom" ref="creativeMenu" class="menu">
          <summary
            class="btn small ghost"
            :class="{ disabled: busy !== null || !otherCreatives.length || layoutDirty }"
            :title="layoutDirty ? LAYOUT_DIRTY_HINT : undefined"
          >
            {{ busy === 'regen-creative' ? 'Собираю…' : 'Другой креатив' }}
          </summary>
          <div class="menu__list" role="menu">
            <button
              type="button"
              role="menuitem"
              :disabled="!otherCreatives.length || layoutDirty"
              @click="regenCreative()"
            >
              Любой другой
            </button>
            <button
              v-for="c in creativeOptions"
              :key="c.id"
              type="button"
              role="menuitem"
              :disabled="c.id === post.creative_template_id || layoutDirty"
              @click="regenCreative(c.id)"
            >
              <img :src="c.png_url" alt="" class="menu__thumb" loading="lazy" />
              <span class="mono">{{ c.key }}</span
              ><span v-if="c.id === post.creative_template_id" class="muted"> · сейчас</span>
            </button>
          </div>
        </details>
        <button class="btn small ghost" type="button" :disabled="busy !== null" @click="testSend">
          {{ busy === 'test' ? 'Отправляю…' : 'Тест в служебный чат' }}
        </button>
        <span class="spacer" />
        <button v-if="!rejecting" class="btn small ghost danger-ghost" type="button" :disabled="busy !== null" @click="openReject">
          Отклонить
        </button>
      </div>

      <form v-if="post.status === 'draft' && rejecting" class="inline-form" @submit.prevent="reject">
        <label :for="`reject-${post.id}`" class="cap">Причина отказа (видна в журнале)</label>
        <div class="row">
          <input
            :id="`reject-${post.id}`"
            ref="rejectInput"
            v-model="rejectReason"
            maxlength="300"
            placeholder="Например: на фото видно лицо"
            @keydown.esc="rejecting = false"
          />
          <button class="btn small danger" type="submit" :disabled="busy !== null || !rejectReason.trim()">
            {{ busy === 'reject' ? 'Отклоняю…' : 'Отклонить пост' }}
          </button>
          <button class="btn small ghost" type="button" @click="rejecting = false">Отмена</button>
        </div>
      </form>

      <div v-else-if="post.status === 'approved'" class="actions">
        <button class="btn small ghost" type="button" :disabled="busy !== null" @click="unapprove">
          {{ busy === 'unapprove' ? 'Возвращаю…' : 'Вернуть в черновики' }}
        </button>
        <button
          v-if="hasScene && !post.image_custom"
          class="btn small ghost"
          type="button"
          :disabled="busy !== null || (!canLayout && !laying)"
          :aria-pressed="laying"
          @click="toggleLayout"
        >
          {{ laying ? 'Свернуть раскладку' : 'Разложить' }}
        </button>
        <button class="btn small ghost" type="button" :disabled="busy !== null" @click="testSend">
          {{ busy === 'test' ? 'Отправляю…' : 'Тест в служебный чат' }}
        </button>
      </div>

      <div v-else-if="post.status === 'failed'" class="actions">
        <button class="btn small" type="button" :disabled="busy !== null" @click="retry">
          {{ busy === 'retry' ? 'Ставлю в очередь…' : 'Повторить' }}
        </button>
        <button v-if="!marking" class="btn small ghost" type="button" :disabled="busy !== null" @click="marking = true">
          Отметить опубликованным
        </button>
        <button class="btn small ghost" type="button" :disabled="busy !== null" @click="testSend">
          {{ busy === 'test' ? 'Отправляю…' : 'Тест в служебный чат' }}
        </button>
      </div>
      <form v-if="post.status === 'failed' && marking" class="inline-form" @submit.prevent="markPublished">
        <label :for="`mark-${post.id}`" class="cap">Ссылка на пост в канале (необязательно)</label>
        <div class="row">
          <input
            :id="`mark-${post.id}`"
            v-model="markUrl"
            type="url"
            inputmode="url"
            placeholder="https://t.me/канал/123"
            :aria-invalid="markUrlOk ? undefined : 'true'"
            @keydown.esc="marking = false"
          />
          <button class="btn small" type="submit" :disabled="busy !== null || !markUrlOk">
            {{ busy === 'mark' ? 'Отмечаю…' : 'Отметить' }}
          </button>
          <button class="btn small ghost" type="button" @click="marking = false">Отмена</button>
        </div>
        <p v-if="!markUrlOk" class="issue">Ссылка должна начинаться с https://t.me/</p>
      </form>

      <div v-if="post.status === 'published'" class="actions">
        <a
          v-if="post.tg_message_url"
          :href="post.tg_message_url"
          target="_blank"
          rel="noopener"
          class="btn small ghost"
        >
          Открыть в Telegram ↗
        </a>
        <button class="btn small ghost danger-ghost" type="button" :disabled="busy !== null" @click="remove">
          {{ busy === 'remove' ? 'Снимаю…' : 'Снять из канала' }}
        </button>
      </div>
    </div>
  </article>
</template>

<style scoped>
.post {
  display: grid;
  grid-template-columns: minmax(260px, 372px) minmax(0, 1fr);
  gap: var(--s-5);
  padding: var(--s-5);
  align-items: start;
}
.post__visual {
  display: grid;
  gap: var(--s-2);
  position: sticky;
  top: var(--s-4);
}
.small-link {
  font-size: var(--t-cap);
  justify-self: start;
}
/* §15: бейдж и кнопки своей картинки — строкой под превью, в один ряд с остальными действиями. */
.post__visual-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--s-2);
}
/* §16: строка «GPT рисует…» под превью, спиннер базовый, но в размер текста. */
.gpt-state {
  display: inline-flex;
  align-items: center;
  gap: var(--s-2);
  font-size: var(--t-sm);
  color: var(--muted);
}
.spinner--inline {
  width: 14px;
  height: 14px;
  border-width: 2px;
  flex: none;
}
/* Скрытый <input type=file>: кнопка рядом открывает выбор файла, фокус живёт на ней.
   Тот же класс, что в PromoCampaignsPage: не display:none, чтобы `.click()` работал везде. */
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
.post__body {
  display: grid;
  gap: var(--s-4);
  min-width: 0;
  align-content: start;
}
.post__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--s-3);
  flex-wrap: wrap;
}
.post__title {
  display: grid;
  gap: 2px;
  min-width: 0;
}
.post__badges {
  display: flex;
  gap: var(--s-2);
  flex-wrap: wrap;
}
.cap {
  font-size: var(--t-cap);
}
h3.cap {
  font-weight: 600;
  margin-bottom: var(--s-2);
}
.note {
  font-size: var(--t-sm);
  padding: var(--s-2) var(--s-3);
  border-radius: var(--r-sm);
  background: var(--surface-sunk);
  max-width: 68ch;
}
.note--bad {
  background: var(--bad-tint);
  color: var(--ink);
}
.conflict {
  display: flex;
  align-items: center;
  gap: var(--s-3);
  flex-wrap: wrap;
  padding: var(--s-3);
  border-radius: var(--r-sm);
  background: var(--warn-tint);
  font-size: var(--t-sm);
}
.conflict p {
  flex: 1 1 260px;
}
.lost {
  display: grid;
  gap: var(--s-2);
  padding: var(--s-3);
  border-radius: var(--r-sm);
  border: 1px dashed var(--line);
}
.lost__text {
  white-space: pre-wrap;
  font-size: var(--t-sm);
  max-height: 160px;
  overflow: auto;
}
.text-field {
  margin-bottom: 0;
}
.label-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--s-3);
}
.label-row label {
  font-weight: 600;
  font-size: var(--t-sm);
}
.counter {
  font-size: var(--t-cap);
  color: var(--muted);
}
.counter.over {
  color: var(--bad);
  font-weight: 700;
}
textarea {
  min-height: 132px;
  line-height: 1.45;
}
textarea[aria-invalid='true'] {
  border-color: var(--bad);
}
.issues {
  display: grid;
  gap: 2px;
}
.issue {
  font-size: var(--t-sm);
  color: var(--bad);
}
.issue--server {
  font-weight: 600;
}
.block {
  display: grid;
}
.members {
  list-style: none;
  padding: 0;
  display: grid;
  gap: var(--s-2);
}
.member {
  display: flex;
  align-items: center;
  gap: var(--s-3);
}
.member__photo {
  width: 44px;
  height: 55px;
  border-radius: var(--r-sm);
  object-fit: cover;
  background: var(--surface-sunk);
  flex: none;
}
.member__text {
  display: grid;
  min-width: 0;
  flex: 1;
}
.member__photo--shot {
  object-fit: contain;
  background: #fff;
  border: 1px solid var(--line);
}
.block__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--s-3);
  flex-wrap: wrap;
  margin-bottom: var(--s-2);
}
/* Отступ под заголовком несёт вся строка (в ней теперь кнопка), а не сам h3. */
.block__head h3 {
  margin-bottom: 0;
}
/* Справа от заголовка состава: счётчик пэкшотов и «Скачать фото» (§15.6). */
.block__tools {
  display: flex;
  align-items: center;
  gap: var(--s-3);
  flex-wrap: wrap;
}
/* §15.6: ссылки «фото · пэкшот · в CRM» у вещи, одной группой, чтобы не разъезжались по строке. */
.member__links {
  display: inline-flex;
  align-items: center;
  gap: var(--s-2);
  flex: none;
  white-space: nowrap;
}
.progress {
  color: var(--muted);
}
.progress--ok {
  color: var(--ok);
  font-weight: 600;
}
.shot {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--muted);
}
.shot__dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
  flex: none;
}
.shot--done {
  color: var(--ok);
}
.shot--failed {
  color: var(--bad);
}
.shot--pending .shot__dot {
  animation: shot-pulse 1s var(--ease-out) infinite alternate;
}
@keyframes shot-pulse {
  to {
    opacity: 0.3;
  }
}
@media (prefers-reduced-motion: reduce) {
  .shot--pending .shot__dot {
    animation: none;
  }
}
.member__title {
  font-size: var(--t-sm);
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* §18.4: метка hero-вещи и скор под знак, строкой под названием. */
.member__sign {
  display: inline-flex;
  align-items: center;
  gap: var(--s-2);
  flex-wrap: wrap;
  margin-top: 2px;
}
/* Подсказка пустого списка шаблонов: обычный элемент строки действий, рядом с «Другой текст». */
.menu__note {
  align-self: center;
}
.why {
  margin-top: var(--s-2);
  max-width: 68ch;
}
.facts {
  display: flex;
  flex-wrap: wrap;
  gap: var(--s-2) var(--s-5);
  margin-bottom: var(--s-2);
}
.facts div {
  display: grid;
  gap: 2px;
}
.facts dt {
  font-size: var(--t-cap);
  color: var(--muted);
}
.facts dd {
  margin: 0;
  font-size: var(--t-sm);
}
.facts--templates {
  padding-top: var(--s-3);
  border-top: 1px solid var(--line);
  margin-bottom: 0;
}
.mono {
  font-family: ui-monospace, 'SF Mono', Menlo, Consolas, monospace;
  font-size: var(--t-cap);
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--s-2);
  align-items: center;
}
.danger-ghost {
  color: var(--danger);
  border-color: var(--danger);
}
.inline-form {
  display: grid;
  gap: var(--s-2);
}
.inline-form .row {
  flex-wrap: wrap;
}
.inline-form input {
  flex: 1 1 260px;
  width: auto;
  min-height: 34px;
  padding: 6px 10px;
}
/* Меню перегенерации: нативный <details>, без библиотек. Карточка не режет overflow,
   поэтому абсолютный список не обрезается. */
.menu {
  position: relative;
}
.menu > summary {
  list-style: none;
  cursor: pointer;
}
.menu > summary::-webkit-details-marker {
  display: none;
}
.menu > summary::after {
  content: '▾';
  font-size: 10px;
  margin-left: 2px;
}
.menu > summary.disabled {
  opacity: 0.4;
  pointer-events: none;
}
.menu__list {
  position: absolute;
  z-index: var(--z-sticky);
  top: calc(100% + 4px);
  left: 0;
  min-width: 240px;
  max-height: 320px;
  overflow: auto;
  display: grid;
  padding: var(--s-1);
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  box-shadow: var(--shadow-float);
}
.menu__list button {
  display: flex;
  align-items: center;
  gap: var(--s-2);
  min-height: 36px;
  padding: var(--s-1) var(--s-2);
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ink);
  font-size: var(--t-sm);
  text-align: left;
}
.menu__list button:hover:not(:disabled) {
  background: var(--surface-sunk);
}
.menu__list button:disabled {
  color: var(--muted);
  cursor: default;
}
.menu__thumb {
  width: 24px;
  height: 30px;
  object-fit: cover;
  border-radius: 4px;
  background: var(--surface-sunk);
  flex: none;
}
@media (max-width: 860px) {
  .post {
    grid-template-columns: minmax(0, 1fr);
    padding: var(--s-4);
  }
  .post__visual {
    position: static;
    justify-items: center;
  }
  .small-link {
    justify-self: center;
  }
  .post__visual-actions {
    justify-content: center;
  }
}
</style>
