<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import {
  createPhrase,
  listPhrases,
  updatePhrase,
  type FashionAxis,
  type FashionCountry,
  type FashionPhrase,
  type FashionPhraseInput,
} from '../../api/fashion'
import { AXES, AXIS_LABEL, AXIS_VALUES, COUNTRIES, axisLabel, valueLabel } from '../../lib/fashion'
import { plural } from '../../lib/format'
import { toast } from '../../stores/toast'
import { EmptyState, Pager } from '../ui'

/**
 * §17.2 / §17.6 п. 4: словарь поисковых фраз. Фразы только отсюда, никогда из поиска
 * пользователей (license-гейт). Смотрят все модераторы, правит супер-админ (бэк 403).
 */
const props = defineProps<{ canEdit: boolean }>()

const LIMIT = 50

const q = ref('')
const axis = ref<FashionAxis | ''>('')
const page = ref(1)
const rows = ref<FashionPhrase[]>([])
const total = ref(0)
const loading = ref(false)
const loaded = ref(false)
const loadFailed = ref(false)
const busyId = ref<number | null>(null)

const pages = computed(() => Math.max(1, Math.ceil(total.value / LIMIT)))
const filtered = computed(() => q.value.trim() !== '' || axis.value !== '')

let seq = 0
async function load(): Promise<void> {
  const my = ++seq
  loading.value = true
  try {
    const res = await listPhrases({ q: q.value, axis: axis.value, page: page.value, limit: LIMIT })
    if (my !== seq) return
    rows.value = res.items
    total.value = res.total
    loaded.value = true
    loadFailed.value = false
  } catch (e) {
    if (my !== seq) return
    loadFailed.value = !loaded.value
    toast.err(e)
  } finally {
    if (my === seq) loading.value = false
  }
}
onMounted(load)

let debounce: ReturnType<typeof setTimeout> | undefined
watch(q, () => {
  clearTimeout(debounce)
  debounce = setTimeout(() => {
    page.value = 1
    void load()
  }, 300)
})
onBeforeUnmount(() => clearTimeout(debounce))
watch(axis, () => {
  page.value = 1
  void load()
})
function goPage(p: number): void {
  page.value = p
  void load()
}

async function toggleEnabled(r: FashionPhrase, ev: Event): Promise<void> {
  const box = ev.target as HTMLInputElement
  if (!props.canEdit || busyId.value !== null) {
    box.checked = r.enabled
    return
  }
  busyId.value = r.id
  try {
    const next = await updatePhrase(r.id, { enabled: !r.enabled })
    rows.value = rows.value.map((x) => (x.id === r.id ? next : x))
    toast.ok(next.enabled ? 'Фраза включена' : 'Фраза выключена')
  } catch (e) {
    // `:checked` не перерисуется сам: значение в строке не поменялось, а галка уже щёлкнула.
    box.checked = r.enabled
    toast.err(e)
  } finally {
    busyId.value = null
  }
}

// ── Форма: добавить или изменить ────────────────────────────────────────────────────────────────

type Form = {
  axis: FashionAxis
  value: string
  category_key: string
  phrase_ru: string
  baseline_ru: string
  global: Record<FashionCountry, string>
  enabled: boolean
}

function emptyForm(): Form {
  return {
    axis: 'color',
    value: '',
    category_key: '',
    phrase_ru: '',
    baseline_ru: '',
    global: { GB: '', DE: '', FR: '', IT: '', ES: '' },
    enabled: true,
  }
}

const editingId = ref<number | null>(null)
const formOpen = ref(false)
const form = reactive<Form>(emptyForm())
const saving = ref(false)
const formEl = ref<HTMLElement | null>(null)

/** Значения оси из словаря; у правки незнакомое значение остаётся в списке, чтобы не потерять. */
const valueOptions = computed(() => {
  const dict = AXIS_VALUES[form.axis]
  // `MULTI` словарь бэка не принимает (у фраз нет «разноцветного» запроса): только подпись.
  const opts = Object.entries(dict)
    .filter(([code]) => !FORM_EXCLUDED.has(code))
    .map(([code, label]) => ({ code, label }))
  if (form.value && !opts.some((o) => o.code === form.value.toUpperCase())) {
    opts.unshift({ code: form.value, label: form.value })
  }
  return opts
})
const FORM_EXCLUDED = new Set(['MULTI'])
/** База категории нужна всем осям, кроме стиля: «олд мани стиль» ищут без категории. */
const needsBaseline = computed(() => form.axis !== 'style')
const formValid = computed(
  () =>
    form.value !== '' &&
    form.phrase_ru.trim() !== '' &&
    (!needsBaseline.value || form.baseline_ru.trim() !== ''),
)

function openNew(): void {
  Object.assign(form, emptyForm())
  if (axis.value) form.axis = axis.value
  editingId.value = null
  formOpen.value = true
  void nextTick(() => formEl.value?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }))
}

function openEdit(r: FashionPhrase): void {
  Object.assign(form, {
    axis: r.axis,
    value: AXIS_VALUES[r.axis]?.[r.value.toUpperCase()] ? r.value.toUpperCase() : r.value,
    category_key: r.category_key ?? '',
    phrase_ru: r.phrase_ru,
    baseline_ru: r.baseline_ru ?? '',
    global: {
      GB: r.phrases_global.GB ?? '',
      DE: r.phrases_global.DE ?? '',
      FR: r.phrases_global.FR ?? '',
      IT: r.phrases_global.IT ?? '',
      ES: r.phrases_global.ES ?? '',
    },
    enabled: r.enabled,
  })
  editingId.value = r.id
  formOpen.value = true
  void nextTick(() => formEl.value?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }))
}

function closeForm(): void {
  formOpen.value = false
  editingId.value = null
}

function onAxisChange(): void {
  form.value = ''
}

function toInput(): FashionPhraseInput {
  const phrases_global: Partial<Record<FashionCountry, string>> = {}
  for (const c of COUNTRIES) {
    const v = form.global[c.code].trim()
    if (v) phrases_global[c.code] = v
  }
  return {
    axis: form.axis,
    value: form.value,
    category_key: form.category_key.trim() || null,
    phrase_ru: form.phrase_ru.trim(),
    baseline_ru: form.baseline_ru.trim() || null,
    phrases_global,
    enabled: form.enabled,
  }
}

async function submit(): Promise<void> {
  if (!formValid.value || saving.value) return
  saving.value = true
  try {
    const body = toInput()
    if (editingId.value === null) {
      await createPhrase(body)
      toast.ok('Фраза добавлена')
      closeForm()
      await load()
    } else {
      const id = editingId.value
      const next = await updatePhrase(id, body)
      rows.value = rows.value.map((x) => (x.id === id ? next : x))
      toast.ok('Фраза сохранена')
      closeForm()
    }
  } catch (e) {
    toast.err(e)
  } finally {
    saving.value = false
  }
}

function globalSummary(r: FashionPhrase): string {
  return COUNTRIES.filter((c) => r.phrases_global[c.code]).map((c) => c.code).join(' · ')
}
function globalTitle(r: FashionPhrase): string {
  return COUNTRIES.filter((c) => r.phrases_global[c.code])
    .map((c) => `${c.code}: ${r.phrases_global[c.code]}`)
    .join('\n')
}
</script>

<template>
  <div class="phrases">
    <div class="toolbar">
      <input
        v-model="q"
        type="search"
        class="search"
        placeholder="Поиск по фразе"
        aria-label="Поиск по фразе"
      />
      <select v-model="axis" class="axis" aria-label="Ось">
        <option value="">Все оси</option>
        <option v-for="a in AXES" :key="a" :value="a">{{ AXIS_LABEL[a] }}</option>
      </select>
      <div class="spacer" />
      <button v-if="canEdit && !formOpen" class="btn small" type="button" @click="openNew">Добавить фразу</button>
    </div>
    <p v-if="!canEdit" class="muted readonly">Словарь правит владелец. Здесь его можно посмотреть.</p>

    <form v-if="formOpen" ref="formEl" class="card form" @submit.prevent="submit">
      <h2>{{ editingId === null ? 'Новая фраза' : 'Изменить фразу' }}</h2>
      <div class="grid">
        <div class="field">
          <label for="ph-axis">Ось</label>
          <select id="ph-axis" v-model="form.axis" @change="onAxisChange">
            <option v-for="a in AXES" :key="a" :value="a">{{ AXIS_LABEL[a] }}</option>
          </select>
        </div>
        <div class="field">
          <label for="ph-value">Значение</label>
          <select id="ph-value" v-model="form.value" required>
            <option value="" disabled>Выберите</option>
            <option v-for="o in valueOptions" :key="o.code" :value="o.code">{{ o.label }}</option>
          </select>
        </div>
        <div class="field">
          <label for="ph-cat">Категория</label>
          <input id="ph-cat" v-model="form.category_key" type="text" placeholder="skirts" autocomplete="off" />
          <span class="hint">Ключ категории каталога. У стилей пусто.</span>
        </div>
        <div class="field">
          <label for="ph-ru">Фраза по-русски</label>
          <input id="ph-ru" v-model="form.phrase_ru" type="text" placeholder="юбка миди атласная" required />
        </div>
        <div class="field">
          <label for="ph-base">Базовая фраза{{ needsBaseline ? '' : ' (у стиля не нужна)' }}</label>
          <input
            id="ph-base"
            v-model="form.baseline_ru"
            type="text"
            placeholder="юбка"
            :required="needsBaseline"
          />
          <span class="hint">С ней сравнивается доля фразы внутри категории.</span>
        </div>
      </div>
      <fieldset class="global">
        <legend>Фразы для Европы</legend>
        <div class="grid">
          <div v-for="c in COUNTRIES" :key="c.code" class="field">
            <label :for="`ph-${c.code}`">{{ c.code }} · {{ c.label }}</label>
            <input :id="`ph-${c.code}`" v-model="form.global[c.code]" type="text" autocomplete="off" />
          </div>
        </div>
        <p class="hint">Пустое поле значит, что по этой стране фразу не спрашиваем.</p>
      </fieldset>
      <label class="chk"><input v-model="form.enabled" type="checkbox" /> Включена</label>
      <div class="form-actions">
        <button class="btn small" type="submit" :disabled="!formValid || saving">
          {{ saving ? 'Сохраняем…' : editingId === null ? 'Добавить' : 'Сохранить' }}
        </button>
        <button class="btn small ghost" type="button" :disabled="saving" @click="closeForm">Отмена</button>
      </div>
    </form>

    <div v-if="loading && !rows.length" class="row"><div class="spinner" /></div>
    <EmptyState v-else-if="loadFailed" text="Не удалось загрузить словарь.">
      <button class="btn small ghost" type="button" @click="load">Повторить</button>
    </EmptyState>
    <EmptyState
      v-else-if="loaded && !rows.length"
      :text="filtered ? 'Ничего не нашлось.' : 'Словарь пуст.'"
      :hint="filtered ? 'Попробуйте другой запрос или ось.' : 'Без фраз Wordstat и Европе нечего спрашивать.'"
    />
    <template v-else-if="rows.length">
      <p class="count muted">{{ plural(total, 'фраза', 'фразы', 'фраз') }}</p>
      <table class="table list" :class="{ dim: loading }">
        <thead>
          <tr>
            <th>Ось</th>
            <th>Значение</th>
            <th>Категория</th>
            <th>Фраза</th>
            <th>Базовая</th>
            <th>Европа</th>
            <th>Вкл.</th>
            <th v-if="canEdit"><span class="sr-only">Действия</span></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id" :class="{ off: !r.enabled }">
            <td class="muted">{{ axisLabel(r.axis) }}</td>
            <td>{{ valueLabel(r.axis, r.value) }}</td>
            <td class="muted">{{ r.category_key ?? '—' }}</td>
            <td class="phrase">{{ r.phrase_ru }}</td>
            <td class="muted">{{ r.baseline_ru }}</td>
            <td class="muted" :title="globalTitle(r)">{{ globalSummary(r) || '—' }}</td>
            <td>
              <label v-if="canEdit" class="switch" :title="r.enabled ? 'Выключить' : 'Включить'">
                <input
                  type="checkbox"
                  :checked="r.enabled"
                  :disabled="busyId !== null"
                  :aria-label="`${r.enabled ? 'Выключить' : 'Включить'} «${r.phrase_ru}»`"
                  @change="toggleEnabled(r, $event)"
                />
              </label>
              <span v-else class="badge" :class="r.enabled ? 'green' : 'grey'">{{ r.enabled ? 'да' : 'нет' }}</span>
            </td>
            <td v-if="canEdit">
              <button class="btn small ghost" type="button" @click="openEdit(r)">Изменить</button>
            </td>
          </tr>
        </tbody>
      </table>
      <Pager v-if="pages > 1" :page="page" :pages="pages" :has-next="page < pages" :disabled="loading" @change="goPage" />
    </template>
  </div>
</template>

<style scoped>
.phrases {
  display: grid;
  gap: var(--s-3);
}
.toolbar {
  display: flex;
  align-items: center;
  gap: var(--s-2);
  flex-wrap: wrap;
}
.search {
  flex: 1 1 260px;
  max-width: 360px;
}
.axis {
  width: auto;
  min-width: 150px;
}
.readonly,
.count {
  font-size: var(--t-sm);
}
.form {
  display: grid;
  gap: var(--s-3);
}
.form h2 {
  margin-bottom: var(--s-1);
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 0 var(--s-4);
}
.global {
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  padding: var(--s-3) var(--s-4) var(--s-2);
}
.global legend {
  padding: 0 var(--s-1);
  font-weight: 600;
  font-size: var(--t-sm);
}
.form-actions {
  display: flex;
  gap: var(--s-2);
  flex-wrap: wrap;
}
.list {
  font-size: var(--t-sm);
  transition: opacity var(--dur-1) var(--ease-out);
}
.list.dim {
  opacity: 0.6;
}
.list th,
.list td {
  padding: var(--s-2) 10px;
}
.list tr.off td {
  color: var(--muted);
}
.phrase {
  font-weight: 600;
}
.switch {
  display: inline-flex;
  align-items: center;
  min-height: 34px;
  cursor: pointer;
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
}
@media (max-width: 720px) {
  .search {
    max-width: none;
  }
  .switch {
    min-height: 44px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .list {
    transition: none;
  }
}
</style>
