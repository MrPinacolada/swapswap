<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'

import {
  createTextTemplate,
  listCreativeTemplates,
  listPlaceholders,
  listTextTemplates,
  previewTextTemplate,
  updateTextTemplate,
  type AutopostCreativeTemplate,
  type AutopostKind,
  type AutopostPlaceholder,
  type AutopostPreview,
  type AutopostTextTemplate,
} from '../api/autopost'
import { ApiError } from '../api/client'
import TgPostPreview from '../components/autopost/TgPostPreview.vue'
import { PageHeader } from '../components/ui'
import {
  AUTOPOST_KINDS,
  CAPTION_LIMIT,
  KIND_BUTTON,
  KIND_LABEL,
  checkErrorText,
  checkTemplateBody,
  isAutopostKind,
  isCheckError,
} from '../lib/autopost'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'

/**
 * §7 форма шаблона текста. Слева — поля и панель плейсхолдеров, справа — превью на примерах
 * в виде поста Telegram (сервер подставляет примеры из реестра и считает длину). Проверки §2
 * идут двумя слоями: клиентская подсказка по ходу набора и ответ сервера 422 у поля при сохранении.
 */
const route = useRoute()
const router = useRouter()

const editId = computed(() => (route.params.id && route.params.id !== 'new' ? Number(route.params.id) : null))
const isEdit = computed(() => editId.value !== null)

const original = ref<AutopostTextTemplate | null>(null)
const loadError = ref(false)
const loadingTpl = ref(false)

const kind = ref<AutopostKind>(isAutopostKind(route.query.kind) ? route.query.kind : 'daily_look')
const name = ref('')
const body = ref('')
const isActive = ref(true)
/** §18.4: шаблон для поста в день смены знака (`occasion: 'season'`). Только у `zodiac_look`;
 *  в остальные дни рубрики берутся шаблоны без метки. */
const seasonOnly = ref(false)
const isZodiac = computed(() => kind.value === 'zodiac_look')

const readOnly = computed(() => !auth.isSuperadmin || original.value?.archived_at != null)

const placeholders = ref<AutopostPlaceholder[]>([])
const placeholdersFailed = ref(false)
const creatives = ref<AutopostCreativeTemplate[]>([])

const nameError = ref<string | null>(null)
const bodyError = ref<string | null>(null)
/** Код ошибки сервера: клиентскую подсказку того же кода не дублируем под полем. */
const bodyErrorCode = ref<string | null>(null)
const saving = ref(false)

const dirty = computed(() => {
  const o = original.value
  if (!o) return name.value.trim() !== '' || body.value.trim() !== ''
  return (
    name.value !== o.name ||
    body.value !== o.body ||
    isActive.value !== o.is_active ||
    (isZodiac.value && seasonOnly.value !== (o.occasion === 'season'))
  )
})

// ── Загрузка ─────────────────────────────────────────────────────────────────────────────────

async function loadTemplate(id: number): Promise<void> {
  loadingTpl.value = true
  try {
    // В §11 нет GET одного шаблона: ищем в обоих списках (рабочие и архив).
    const [a, b] = await Promise.all([listTextTemplates({ archived: false }), listTextTemplates({ archived: true })])
    const t = [...a, ...b].find((x) => x.id === id)
    if (!t) {
      loadError.value = true
      return
    }
    original.value = t
    kind.value = t.kind
    name.value = t.name
    body.value = t.body
    isActive.value = t.is_active
    seasonOnly.value = t.occasion === 'season'
  } catch (e) {
    loadError.value = true
    toast.err(e)
  } finally {
    loadingTpl.value = false
  }
}

async function loadPlaceholders(): Promise<void> {
  try {
    placeholders.value = await listPlaceholders(kind.value)
    placeholdersFailed.value = false
  } catch {
    placeholders.value = []
    placeholdersFailed.value = true
  }
}

onMounted(async () => {
  if (editId.value != null) await loadTemplate(editId.value)
  void loadPlaceholders()
  try {
    creatives.value = await listCreativeTemplates()
  } catch {
    creatives.value = [] // превью без подложки — не повод ругаться
  }
  schedulePreview(0)
})

watch(kind, () => {
  void loadPlaceholders()
  schedulePreview(0)
})

// ── Превью на примерах ───────────────────────────────────────────────────────────────────────

const preview = ref<AutopostPreview | null>(null)
const previewFor = ref('') // для какого тела превью актуально
const previewError = ref<string | null>(null)
const previewLoading = ref(false)
let previewTimer: number | undefined
let previewSeq = 0

function schedulePreview(delay = 350): void {
  window.clearTimeout(previewTimer)
  previewTimer = window.setTimeout(runPreview, delay)
}

async function runPreview(): Promise<void> {
  const text = body.value
  const seq = ++previewSeq
  if (!text.trim()) {
    preview.value = null
    previewFor.value = text
    previewError.value = null
    return
  }
  previewLoading.value = true
  try {
    const res = await previewTextTemplate(kind.value, text)
    if (seq !== previewSeq) return
    preview.value = res
    previewFor.value = text
    previewError.value = null
  } catch (e) {
    if (seq !== previewSeq) return
    previewError.value = isCheckError(e) ? checkErrorText(e as ApiError) : 'Превью не собралось. Проверь соединение.'
    previewFor.value = text
  } finally {
    if (seq === previewSeq) previewLoading.value = false
  }
}

watch(body, () => {
  bodyError.value = null
  bodyErrorCode.value = null
  schedulePreview()
})
watch(name, () => (nameError.value = null))
onBeforeUnmount(() => window.clearTimeout(previewTimer))

const previewStale = computed(() => previewLoading.value || previewFor.value !== body.value)
const previewLength = computed(() => preview.value?.length ?? 0)
const overLimit = computed(() => previewLength.value > CAPTION_LIMIT)
const previewImage = computed(
  () => creatives.value.find((c) => c.kind === kind.value && c.is_active)?.png_url ?? null,
)

// ── Проверки по ходу набора ──────────────────────────────────────────────────────────────────

const issues = computed(() =>
  body.value.trim()
    ? checkTemplateBody(body.value, placeholders.value).filter((i) => i.code !== bodyErrorCode.value)
    : [],
)

// ── Вставка плейсхолдера в позицию курсора ───────────────────────────────────────────────────

const bodyEl = ref<HTMLTextAreaElement | null>(null)
const insertMenu = ref<HTMLDetailsElement | null>(null)

async function insert(ph: AutopostPlaceholder): Promise<void> {
  if (readOnly.value) return
  if (insertMenu.value) insertMenu.value.open = false
  const el = bodyEl.value
  const token = `{{${ph.name}}}`
  const start = el?.selectionStart ?? body.value.length
  const end = el?.selectionEnd ?? body.value.length
  body.value = body.value.slice(0, start) + token + body.value.slice(end)
  await nextTick()
  if (el) {
    el.focus()
    const pos = start + token.length
    el.setSelectionRange(pos, pos)
  }
}

/** Обернуть выделение в <b>/<i>: разметку §2 руками набирать неудобно. */
async function wrap(tag: 'b' | 'i'): Promise<void> {
  const el = bodyEl.value
  if (readOnly.value || !el) return
  const start = el.selectionStart
  const end = el.selectionEnd
  const sel = body.value.slice(start, end)
  body.value = `${body.value.slice(0, start)}<${tag}>${sel}</${tag}>${body.value.slice(end)}`
  await nextTick()
  el.focus()
  const inner = start + tag.length + 2
  el.setSelectionRange(inner, inner + sel.length)
}

/** `{{name}}` для шаблона: усы прямо в разметке Vue принял бы за свою интерполяцию. */
function tok(n: string): string {
  return `{{${n}}}`
}

const usedNames = computed(() => new Set([...body.value.matchAll(/\{\{\s*([^{}\s]*)\s*\}\}/g)].map((m) => m[1])))

// ── Сохранение ───────────────────────────────────────────────────────────────────────────────

async function save(): Promise<void> {
  if (readOnly.value || saving.value) return
  const n = name.value.trim()
  if (!n) {
    nameError.value = 'Назови шаблон: имя видно в карточке поста.'
    return
  }
  if (!body.value.trim()) {
    bodyError.value = 'Текст шаблона пустой.'
    return
  }
  saving.value = true
  try {
    if (original.value) {
      const o = original.value
      const patch: Parameters<typeof updateTextTemplate>[1] = {}
      if (n !== o.name) patch.name = n
      if (body.value !== o.body) patch.body = body.value
      if (isActive.value !== o.is_active) patch.is_active = isActive.value
      if (isZodiac.value && seasonOnly.value !== (o.occasion === 'season')) {
        patch.occasion = seasonOnly.value ? 'season' : null
      }
      const next = await updateTextTemplate(o.id, patch)
      original.value = next
      name.value = next.name
      body.value = next.body
      isActive.value = next.is_active
      seasonOnly.value = next.occasion === 'season'
      toast.ok('Шаблон сохранён')
    } else {
      const next = await createTextTemplate({
        kind: kind.value,
        name: n,
        body: body.value,
        is_active: isActive.value,
        // `occasion` понимает только рубрика (§18.8): другим видам поле не шлём.
        ...(isZodiac.value ? { occasion: seasonOnly.value ? ('season' as const) : null } : {}),
      })
      original.value = next
      name.value = next.name
      body.value = next.body
      seasonOnly.value = next.occasion === 'season'
      toast.ok('Шаблон создан')
      void router.replace(`/autopost/text-templates/${next.id}`)
    }
  } catch (e) {
    if (isCheckError(e)) {
      bodyError.value = checkErrorText(e as ApiError)
      bodyErrorCode.value = (e as ApiError).code
      bodyEl.value?.focus()
    } else if (e instanceof ApiError && e.status === 422 && /name/i.test(JSON.stringify(e.details ?? ''))) {
      nameError.value = e.message
    } else {
      toast.err(e)
    }
  } finally {
    saving.value = false
  }
}

onBeforeRouteLeave(() => {
  if (!readOnly.value && dirty.value && !saving.value) {
    return window.confirm('Изменения не сохранены. Уйти со страницы?')
  }
  return true
})

const title = computed(() => {
  if (!isEdit.value) return 'Новый шаблон текста'
  return original.value ? original.value.name : 'Шаблон текста'
})
const backTo = computed(() => ({
  path: '/autopost/text-templates',
  query: kind.value === 'daily_look' ? {} : { kind: kind.value },
}))

/** Подсказка в пустом поле: пример тела под вид, с плейсхолдерами этого вида. */
const bodyPlaceholder = computed(() => {
  if (kind.value === 'deal_done') return '{{city}}: ещё одна вещь нашла новую хозяйку {{days_text}}.'
  if (kind.value === 'zodiac_look') return '{{mood}}\nОбраз для {{sign_gen}}: {{items}}.\n{{temps}}, {{weather}}.'
  return 'Что надеть {{weekday}}? {{items}}.\nПогода: {{temps}}.'
})
</script>

<template>
  <PageHeader :title="title" :subtitle="`${KIND_LABEL[kind]} · подпись к посту в Telegram`">
    <template #actions>
      <RouterLink class="btn small ghost" :to="backTo">← К шаблонам</RouterLink>
    </template>
  </PageHeader>

  <div v-if="loadingTpl" class="row"><div class="spinner" /></div>
  <div v-else-if="loadError" class="card failed">
    <p>Шаблон не нашёлся. Возможно, его удалили, или не загрузился список.</p>
    <RouterLink class="btn small ghost" :to="backTo">← К шаблонам</RouterLink>
  </div>

  <div v-else class="layout">
    <form class="card form" novalidate @submit.prevent="save">
      <p v-if="!auth.isSuperadmin" class="readonly">Шаблоны правит владелец. Здесь можно посмотреть текст и превью.</p>
      <p v-else-if="original?.archived_at" class="readonly">
        Шаблон в архиве. Чтобы править, верни его из архива в списке.
      </p>

      <div v-if="!isEdit" class="field">
        <span class="label">Вид поста</span>
        <div class="seg" role="radiogroup" aria-label="Вид поста">
          <button
            v-for="k in AUTOPOST_KINDS"
            :key="k"
            type="button"
            role="radio"
            :aria-checked="kind === k"
            :class="{ on: kind === k }"
            @click="kind = k"
          >
            {{ KIND_LABEL[k] }}
          </button>
        </div>
      </div>

      <div class="field">
        <label for="tpl-name">Название</label>
        <input
          id="tpl-name"
          v-model="name"
          maxlength="80"
          autocomplete="off"
          placeholder="Например: Что надеть утром"
          :disabled="readOnly"
          :aria-invalid="nameError ? 'true' : undefined"
          aria-describedby="tpl-name-err"
        />
        <p v-if="nameError" id="tpl-name-err" class="err" role="alert">{{ nameError }}</p>
      </div>

      <div class="field body-field">
        <div class="label-row">
          <label for="tpl-body">Текст</label>
          <span class="counter num" :class="{ over: overLimit }" aria-live="polite">
            <template v-if="preview">{{ previewLength }} / {{ CAPTION_LIMIT }}</template>
            <template v-else>0 / {{ CAPTION_LIMIT }}</template>
            <span class="muted"> на примерах</span>
          </span>
        </div>
        <div v-if="!readOnly" class="toolbar" role="toolbar" aria-label="Вставка в текст">
          <details ref="insertMenu" class="menu">
            <summary class="btn small ghost" :class="{ disabled: !placeholders.length }">Вставить плейсхолдер</summary>
            <div class="menu__list" role="menu">
              <button v-for="ph in placeholders" :key="ph.name" type="button" role="menuitem" @click="insert(ph)">
                <span class="mono" v-text="tok(ph.name)" />
                <span class="muted">{{ ph.label }}</span>
              </button>
            </div>
          </details>
          <button class="btn small ghost fmt" type="button" title="Жирный: обернуть выделение в <b>" @click="wrap('b')">
            <b>Ж</b>
          </button>
          <button class="btn small ghost fmt" type="button" title="Курсив: обернуть выделение в <i>" @click="wrap('i')">
            <i>К</i>
          </button>
        </div>
        <textarea
          id="tpl-body"
          ref="bodyEl"
          v-model="body"
          rows="7"
          :disabled="readOnly"
          :placeholder="bodyPlaceholder"
          :aria-invalid="bodyError ? 'true' : undefined"
          aria-describedby="tpl-body-err tpl-body-hint"
          @keydown.meta.enter.prevent="save"
          @keydown.ctrl.enter.prevent="save"
        />
        <div v-if="bodyError || issues.length || preview?.warnings.length" id="tpl-body-err" class="issues">
          <p v-if="bodyError" class="err strong" role="alert">{{ bodyError }}</p>
          <p v-for="(it, i) in issues" :key="`i${i}`" class="err">{{ it.text }}</p>
          <p v-for="(w, i) in preview?.warnings ?? []" :key="`w${i}`" class="warn">{{ w }}</p>
        </div>
        <p id="tpl-body-hint" class="hint">
          Плейсхолдер пишется как <span class="mono" v-text="tok('name')" />. Из разметки можно &lt;b&gt;, &lt;i&gt;,
          &lt;u&gt;, &lt;s&gt;. Глагол не ставь прямо к категории: «куртка нашла» и «джинсы нашла» не согласуются,
          лучше «вещь … : куртка».
        </p>
      </div>

      <label class="chk">
        <input v-model="isActive" type="checkbox" :disabled="readOnly" />
        Активен: генератор может его взять
      </label>
      <!-- §18.4: у рубрики два повода. Сезонный пост берёт шаблон с меткой (нет ни одного — любой),
           «знак дня» и ручной — только без метки. -->
      <div v-if="isZodiac" class="field occasion">
        <label class="chk">
          <input v-model="seasonOnly" type="checkbox" :disabled="readOnly" />
          Для поста в день смены знака (сезон)
        </label>
        <p class="hint">
          С меткой шаблон берётся для поста в первый день знака; без метки для «знака дня» по расписанию и
          для сборки кнопкой. Если сезонных шаблонов нет, сезонный пост возьмёт любой активный.
        </p>
      </div>

      <div v-if="!readOnly" class="row submit">
        <button class="btn" type="submit" :disabled="saving || (isEdit && !dirty)">
          {{ saving ? 'Сохраняю…' : isEdit ? 'Сохранить' : 'Создать шаблон' }}
        </button>
        <span v-if="isEdit && !dirty" class="cap muted">Изменений нет</span>
      </div>
    </form>

    <aside class="side">
      <section class="card side__block" aria-labelledby="pv-title">
        <div class="side__head">
          <h2 id="pv-title">Превью на примерах</h2>
          <span v-if="previewLoading" class="spinner small-spin" aria-label="Собираю превью" />
        </div>
        <TgPostPreview
          :caption="preview?.text ?? ''"
          :image-url="previewImage"
          :button="KIND_BUTTON[kind]"
          :stale="previewStale"
        />
        <p v-if="previewError" class="err">{{ previewError }}</p>
        <p class="hint">Значения подставлены из примеров реестра. Настоящий пост соберётся с погодой и вещами дня.</p>
      </section>

      <section class="card side__block" aria-labelledby="ph-title">
        <h2 id="ph-title">Что можно вставить</h2>
        <p v-if="placeholdersFailed" class="err">Список плейсхолдеров не загрузился.</p>
        <ul v-else class="ph-list">
          <li v-for="ph in placeholders" :key="ph.name" class="ph">
            <div class="ph__head">
              <span class="mono ph__name" v-text="tok(ph.name)" />
              <span v-if="ph.required" class="badge" :class="usedNames.has(ph.name) ? 'green' : 'warn'">
                обязательный
              </span>
              <span class="spacer" />
              <button
                v-if="!readOnly"
                class="btn small ghost ph__insert"
                type="button"
                :aria-label="`Вставить ${ph.name}`"
                @click="insert(ph)"
              >
                Вставить
              </button>
            </div>
            <p class="ph__label">{{ ph.label }}</p>
            <p v-if="ph.description" class="cap muted">{{ ph.description }}</p>
            <p class="cap">Пример: <span class="ph__ex">{{ ph.example }}</span></p>
          </li>
        </ul>
      </section>
    </aside>
  </div>
</template>

<style scoped>
.layout {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(300px, 1fr);
  gap: var(--s-5);
  align-items: start;
}
.form {
  padding: var(--s-5);
}
.failed {
  display: grid;
  gap: var(--s-3);
  justify-items: start;
}
.readonly {
  font-size: var(--t-sm);
  color: var(--muted);
  padding: var(--s-2) var(--s-3);
  border-radius: var(--r-sm);
  background: var(--surface-sunk);
  margin-bottom: var(--s-4);
}
.label {
  font-weight: 600;
  font-size: var(--t-sm);
}
.label-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: var(--s-3);
}
.label-row label {
  font-weight: 600;
  font-size: var(--t-sm);
}
.counter {
  font-size: var(--t-cap);
  color: var(--ink);
}
.counter.over {
  color: var(--bad);
  font-weight: 700;
}
.toolbar {
  display: flex;
  gap: var(--s-2);
  flex-wrap: wrap;
}
.fmt {
  min-width: 34px;
  padding: 0 var(--s-2);
}
textarea {
  min-height: 168px;
  line-height: 1.5;
}
textarea[aria-invalid='true'],
input[aria-invalid='true'] {
  border-color: var(--bad);
}
textarea:disabled,
input:disabled {
  color: var(--ink);
  background: var(--surface-sunk);
}
.issues {
  display: grid;
  gap: 2px;
}
.err {
  font-size: var(--t-sm);
  color: var(--bad);
}
.err.strong {
  font-weight: 600;
}
.warn {
  font-size: var(--t-sm);
  color: var(--warn);
}
.mono {
  font-family: ui-monospace, 'SF Mono', Menlo, Consolas, monospace;
  font-size: var(--t-cap);
}
.submit {
  margin-top: var(--s-4);
}
.occasion {
  margin-top: var(--s-2);
  margin-bottom: 0;
  gap: 2px;
}
.cap {
  font-size: var(--t-cap);
}
.seg {
  display: inline-flex;
  gap: var(--s-1);
  padding: var(--s-1);
  background: var(--surface-sunk);
  border-radius: var(--r-md);
  width: max-content;
}
.seg button {
  min-height: 34px;
  padding: 0 var(--s-3);
  border: none;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
  font-size: var(--t-sm);
  font-weight: 600;
}
.seg button.on {
  background: var(--surface);
  color: var(--ink);
  box-shadow: 0 1px 2px rgba(44, 42, 38, 0.08);
}
.side {
  display: grid;
  gap: var(--s-4);
  position: sticky;
  top: var(--s-4);
}
.side__block {
  display: grid;
  gap: var(--s-3);
}
.side__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.small-spin {
  width: 16px;
  height: 16px;
}
.ph-list {
  list-style: none;
  padding: 0;
  display: grid;
  gap: var(--s-3);
  max-height: 46vh;
  overflow: auto;
}
.ph {
  display: grid;
  gap: 2px;
  padding-bottom: var(--s-3);
  border-bottom: 1px solid var(--line);
}
.ph:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}
.ph__head {
  display: flex;
  align-items: center;
  gap: var(--s-2);
}
.ph__name {
  font-weight: 700;
  color: var(--primary-deep);
}
.ph__insert {
  min-height: 28px;
}
.ph__label {
  font-size: var(--t-sm);
  font-weight: 600;
}
.ph__ex {
  color: var(--ink);
}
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
  min-width: 280px;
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
  align-items: baseline;
  justify-content: space-between;
  gap: var(--s-3);
  min-height: 36px;
  padding: var(--s-1) var(--s-2);
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ink);
  font-size: var(--t-sm);
  text-align: left;
}
.menu__list button:hover {
  background: var(--surface-sunk);
}
@media (max-width: 960px) {
  .layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .side {
    position: static;
  }
  .ph-list {
    max-height: none;
  }
}
@media (max-width: 720px) {
  .form {
    padding: var(--s-4);
  }
  .ph__insert {
    min-height: 40px;
  }
}
</style>
