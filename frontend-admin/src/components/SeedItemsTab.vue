<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { createItem, deleteItem, listCategories, listMyItems } from '../api/seedSession'
import SeedThumb from './SeedThumb.vue'
import { toast } from '../stores/toast'
import type { SeedCategory, SeedItem, SeedItemStatus } from '../types'

// D-86: публикация вещей от имени посевного аккаунта. Идёт РОВНО тем же `POST /items`, что и с
// телефона — та же суточная квота, тот же ресайз с EXIF-strip, та же нейромодерация. Никаких
// привилегий по флагу `is_seed`: иначе теряется весь смысл схемы, где поведение обязано
// совпадать с приложением (BA-гейт).

const CONDITIONS = [
  { key: 'NEW', label: 'Новое' },
  { key: 'GOOD', label: 'Хорошее' },
  { key: 'FAIR', label: 'Удовлетворительное' },
] as const

// Статус вещи — это ответ на «почему её ещё нет в ленте». Формулировки без жаргона: владелец
// смотрит сюда после каждой залитой партии.
const STATUS: Record<SeedItemStatus, { label: string; cls: string }> = {
  PENDING: { label: 'На проверке', cls: 'grey' },
  NEEDS_REVIEW: { label: 'Ручная очередь', cls: 'rose' },
  ACTIVE: { label: 'В ленте', cls: 'green' },
  PENDING_ACCEPTANCE: { label: 'Ждёт ответа', cls: 'rose' },
  RESERVED: { label: 'Забронирована', cls: 'rose' },
  HANDED_OVER: { label: 'Передана', cls: 'grey' },
  REJECTED: { label: 'Отклонена', cls: 'danger' },
  WITHDRAWN: { label: 'Снята', cls: 'grey' },
}

const items = ref<SeedItem[]>([])
const cats = ref<SeedCategory[]>([])
const groups = ref<Record<string, string>>({})
const loading = ref(true)
const busy = ref(false)
const files = ref<File[]>([])
const fileInput = ref<HTMLInputElement | null>(null)
const form = ref({ category_id: 0, title: '', declared_condition: 'GOOD', description: '' })

// У посевного аккаунта вещей копятся сотни, а нужны почти всегда последние. Полный список
// в один скролл — это пятнадцать тысяч пикселей и «где та, что я только что залил».
const PAGE = 30
const showAll = ref(false)
const shown = computed(() => (showAll.value ? items.value : items.value.slice(0, PAGE)))

const canSubmit = computed(
  () => files.value.length > 0 && form.value.category_id > 0 && form.value.title.trim().length >= 2,
)
// Категорий много и они атомарные (D-44: «Джинсы», а не «Низ») — плоский список на сотню
// позиций нечитаем. Группируем секциями, как пикер в приложении.
const grouped = computed(() => {
  const by = new Map<string, SeedCategory[]>()
  for (const c of [...cats.value].sort((a, b) => a.name.localeCompare(b.name))) {
    const k = c.group_key ?? 'other'
    by.set(k, [...(by.get(k) ?? []), c])
  }
  return [...by.entries()]
})

async function load(): Promise<void> {
  loading.value = true
  try {
    const [catalog, i] = await Promise.all([listCategories(), listMyItems()])
    cats.value = catalog.categories
    groups.value = Object.fromEntries(catalog.groups.map((g) => [g.key, g.name]))
    items.value = i
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

function onFiles(e: Event): void {
  // Пять фото и 8 МБ на каждое — те же лимиты, что в приложении; бэк отобьёт лишнее, но
  // говорить об этом ДО загрузки дешевле, чем после.
  files.value = Array.from((e.target as HTMLInputElement).files ?? []).slice(0, 5)
}

async function submit(): Promise<void> {
  busy.value = true
  try {
    const created = await createItem({
      photos: files.value,
      category_id: form.value.category_id,
      title: form.value.title.trim(),
      declared_condition: form.value.declared_condition,
      description: form.value.description.trim() || undefined,
    })
    items.value = [created, ...items.value]
    files.value = []
    if (fileInput.value) fileInput.value.value = ''
    form.value = { ...form.value, title: '', description: '' }
    toast.ok('Отправлено на проверку — появится в ленте после вердикта')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function remove(it: SeedItem): Promise<void> {
  if (!confirm(`Снять «${it.title}» с публикации? Действие необратимо.`)) return
  busy.value = true
  try {
    await deleteItem(it.id)
    items.value = items.value.filter((x) => x.id !== it.id)
    toast.ok('Вещь снята')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="card">
    <h2>Загрузить вещь</h2>
    <div class="field">
      <label for="it-photos">Фото</label>
      <input
        id="it-photos"
        ref="fileInput"
        type="file"
        accept="image/*"
        multiple
        :disabled="busy"
        @change="onFiles"
      />
      <span class="hint">
        До 5 фото. Первое станет обложкой. Проверку проходит каждая вещь — как с телефона.
      </span>
    </div>
    <div class="grid2">
      <div class="field">
        <label for="it-cat">Категория</label>
        <select id="it-cat" v-model.number="form.category_id">
          <option :value="0" disabled>Выберите</option>
          <optgroup v-for="[g, list] in grouped" :key="g" :label="groups[g] ?? g">
            <option v-for="c in list" :key="c.id" :value="c.id">{{ c.name }}</option>
          </optgroup>
        </select>
      </div>
      <div class="field">
        <label for="it-cond">Состояние</label>
        <select id="it-cond" v-model="form.declared_condition">
          <option v-for="c in CONDITIONS" :key="c.key" :value="c.key">{{ c.label }}</option>
        </select>
        <span class="hint">Заявленное. Нейромодерация проверит по фото и она же двигает баллы.</span>
      </div>
    </div>
    <div class="field">
      <label for="it-title">Название</label>
      <input id="it-title" v-model="form.title" maxlength="60" placeholder="Шерстяное пальто" />
    </div>
    <div class="field">
      <label for="it-desc">Описание</label>
      <input id="it-desc" v-model="form.description" maxlength="300" placeholder="Не обязательно" />
    </div>
    <button class="btn" type="button" :disabled="busy || !canSubmit" @click="submit">
      Отправить на проверку
    </button>
  </section>

  <section class="card">
    <h2>Вещи аккаунта</h2>
    <div v-if="loading" class="row"><div class="spinner" /></div>
    <p v-else-if="!items.length" class="muted">Пока ничего не загружено.</p>
    <table v-else class="table">
      <thead>
        <tr>
          <th />
          <th>Вещь</th>
          <th>Статус</th>
          <th class="num">Баллы</th>
          <th />
        </tr>
      </thead>
      <tbody>
        <tr v-for="it in shown" :key="it.id">
          <td>
            <SeedThumb :src="it.photos[0] ?? null" />
          </td>
          <td>
            <div class="name">{{ it.title }}</div>
            <div v-if="it.rejected_reason" class="muted small">{{ it.rejected_reason }}</div>
          </td>
          <td>
            <span class="badge" :class="STATUS[it.status].cls">{{ STATUS[it.status].label }}</span>
          </td>
          <td class="num">{{ it.price_points ?? '—' }}</td>
          <td>
            <button class="btn small ghost" type="button" :disabled="busy" @click="remove(it)">
              Снять
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    <button
      v-if="!showAll && items.length > PAGE"
      class="btn small ghost more"
      type="button"
      @click="showAll = true"
    >
      Показать все ({{ items.length }})
    </button>
  </section>
</template>

<style scoped>
h2 {
  margin: 0 0 14px;
  font-size: 16px;
}
.grid2 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 0 16px;
}
.name {
  font-weight: 600;
}
.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.more {
  margin-top: 12px;
}
</style>
