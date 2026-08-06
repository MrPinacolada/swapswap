<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import { neuroAudit } from '../api/neuroAudit'
import { getCategories } from '../api/moderation'
import { toast } from '../stores/toast'
import type { CategoryCatalog, ItemStatus, NeuroAuditItem } from '../types'

/**
 * D-85 — разбор вердиктов нейромодерации глазами.
 *
 * Зачем страница. Золотой набор (D-83 фаза 3) закрыл безопасность и воронку, но НЕ цену: у
 * тестовых кадров не было эталонного состояния, сверять было не с чем. Ось решено закрывать
 * наблюдением на проде, а для этого нужно видеть рядом фото, назначенные баллы и то, что
 * модель написала своими словами.
 *
 * Почему цена показана арифметикой, а не числом. `price_points = round(база × множитель)`
 * (D-02), и разброс между NEW и FAIR — ровно вдвое. Голое «7 баллов» не даёт заметить ошибку;
 * «6 × 1.15 (Хорошее) = 7» показывает, какое звено врёт.
 */

const items = ref<NeuroAuditItem[]>([])
const loading = ref(true)
const page = ref(1)
const branch = ref<'adult' | 'kids' | ''>('')
const status = ref<ItemStatus | ''>('')
const group = ref('')
const raw = ref<Record<number, boolean>>({})
const catalog = ref<CategoryCatalog | null>(null)

const STATUSES: { v: ItemStatus | ''; l: string }[] = [
  { v: '', l: 'Любой статус' },
  { v: 'ACTIVE', l: 'В ленте' },
  { v: 'REJECTED', l: 'Отклонено' },
  { v: 'NEEDS_REVIEW', l: 'К модератору' },
]
const CONDITION_RU: Record<string, string> = {
  NEW: 'Новое',
  LIKE_NEW: 'Почти новое',
  GOOD: 'Хорошее',
  FAIR: 'С историей',
}

async function load(): Promise<void> {
  loading.value = true
  try {
    items.value = await neuroAudit({
      page: page.value,
      branch: branch.value,
      status: status.value,
      group: group.value,
    })
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  try {
    catalog.value = await getCategories()
  } catch {
    /* каталог только для выпадашки групп — без него страница работает */
  }
  await load()
})
// Смена фильтра всегда возвращает на первую страницу: иначе фильтр применяется к 3-й странице
// прошлой выборки и выдача выглядит пустой.
watch([branch, status, group], () => {
  page.value = 1
  void load()
})
watch(page, () => void load())

const groups = computed(() => catalog.value?.groups ?? [])

function pct(v: number | null): string {
  return v == null ? '—' : `${Math.round(v * 100)}%`
}
/** Множитель как его писали в D-02 — «1.15», а не «1.1499999». */
function factor(v: number | null): string {
  return v == null ? '—' : String(Math.round(v * 100) / 100)
}
function statusClass(s: ItemStatus): string {
  if (s === 'ACTIVE') return 'ok'
  if (s === 'REJECTED') return 'bad'
  if (s === 'NEEDS_REVIEW') return 'warn'
  return ''
}
/** Разошлись ли модель и человек по состоянию — самый дешёвый сигнал о кривой цене. */
function conditionClash(it: NeuroAuditItem): boolean {
  return (
    it.declared_condition != null &&
    it.condition != null &&
    it.declared_condition !== it.condition
  )
}
</script>

<template>
  <div class="page-head"><h1>Вердикты нейронки</h1></div>

  <div class="filters">
    <select v-model="branch" aria-label="Ветка">
      <option value="">Обе ветки</option>
      <option value="adult">Взрослая</option>
      <option value="kids">Детская</option>
    </select>
    <select v-model="status" aria-label="Статус">
      <option v-for="s in STATUSES" :key="s.v" :value="s.v">{{ s.l }}</option>
    </select>
    <select v-model="group" aria-label="Группа">
      <option value="">Все группы</option>
      <option v-for="g in groups" :key="g.key" :value="g.key">{{ g.name }}</option>
    </select>
    <div class="spacer" />
    <button class="btn small" type="button" :disabled="page === 1" @click="page--">←</button>
    <span class="muted">стр. {{ page }}</span>
    <button class="btn small" type="button" :disabled="items.length < 20" @click="page++">→</button>
  </div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!items.length" class="empty">Вердиктов с такими фильтрами нет</div>

  <div v-else class="stack">
    <div v-for="it in items" :key="it.id" class="card verdict">
      <div class="photos">
        <a v-for="(p, i) in it.photos" :key="i" :href="p" target="_blank" rel="noreferrer">
          <img :src="p" class="photo" alt="" loading="lazy" />
        </a>
        <div v-if="!it.photos.length" class="photo empty-photo">без фото</div>
      </div>

      <div class="body">
        <div class="head">
          <span class="badge" :class="statusClass(it.status)">{{ it.status }}</span>
          <span v-if="it.branch" class="badge" :class="{ kids: it.branch === 'kids' }">
            {{ it.branch === 'kids' ? 'детская ветка' : 'взрослая' }}
          </span>
          <span class="muted">#{{ it.id }} · {{ it.category_name }} ({{ it.group_key }})</span>
        </div>

        <!-- Цена: видно каждое звено, а не только результат -->
        <div class="price" :class="{ clash: conditionClash(it) }">
          <template v-if="it.condition">
            <b>{{ it.base_price_points }}</b> × <b>{{ factor(it.condition_factor) }}</b>
            <span class="muted">({{ CONDITION_RU[it.condition] ?? it.condition }})</span>
            = <b class="pts">{{ it.price_points ?? '—' }}</b> баллов
          </template>
          <template v-else>
            <span class="muted">цена не назначена — вещь не в ленте</span>
          </template>
          <span v-if="conditionClash(it)" class="clash-note">
            человек заявил {{ CONDITION_RU[it.declared_condition!] ?? it.declared_condition }}
          </span>
        </div>

        <!-- Собственные слова модели: она фиксирует увиденное ДО того, как её якорит категория -->
        <blockquote v-if="it.visible_summary" class="summary">{{ it.visible_summary }}</blockquote>
        <div v-else class="muted small">модель не описала кадр (вердикт по тексту или сбой)</div>

        <div class="axes muted small">
          <span>увер. категория {{ pct(it.confidence_category) }}</span>
          <span>состояние {{ pct(it.confidence_condition) }}</span>
          <span v-if="it.detected_group">увидела {{ it.detected_group }}</span>
          <span v-if="it.declared_group_match">
            сверка «{{ it.declared_group_match }}» {{ pct(it.confidence_declared_match) }}
          </span>
          <span v-if="it.visible_item_count != null">предметов {{ it.visible_item_count }}</span>
          <span v-if="it.vision_calls != null">вызовов {{ it.vision_calls }}</span>
          <span v-if="it.resubmit_count">перезаливок {{ it.resubmit_count }}</span>
        </div>

        <div v-if="it.item_labels.length || it.defect_flags.length || it.photo_issues.length" class="tags">
          <span v-for="l in it.item_labels" :key="'l' + l" class="badge">{{ l }}</span>
          <span v-for="d in it.defect_flags" :key="'d' + d" class="badge warn">{{ d }}</span>
          <span v-for="p in it.photo_issues" :key="'p' + p" class="badge">📷 {{ p }}</span>
        </div>

        <div v-if="it.reason_code || it.fallback" class="why small">
          <span v-if="it.reason_code" class="badge bad">{{ it.reason_code }}</span>
          <span v-if="it.mismatch_kind" class="badge">{{ it.mismatch_kind }}</span>
          <span v-if="it.fallback" class="badge warn">к человеку: {{ it.fallback }}</span>
          <span v-if="it.rejected_reason" class="muted">{{ it.rejected_reason }}</span>
        </div>

        <button class="link-btn" type="button" @click="raw[it.id] = !raw[it.id]">
          {{ raw[it.id] ? 'скрыть' : 'сырая мета' }}
        </button>
        <pre v-if="raw[it.id]" class="raw">{{ JSON.stringify(it.meta, null, 2) }}</pre>
      </div>
    </div>
  </div>
</template>

<style scoped>
.filters {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 16px;
  flex-wrap: wrap;
}
.verdict {
  display: flex;
  gap: 16px;
  padding: 14px;
  align-items: flex-start;
}
.photos {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: 0 0 auto;
}
.photo {
  width: 132px;
  height: 132px;
  border-radius: var(--r-md);
  object-fit: cover;
  background: var(--surface-sunk);
  display: block;
}
.empty-photo {
  display: grid;
  place-items: center;
  color: var(--muted);
  font-size: 12px;
}
.body {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  flex: 1;
}
.head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.price {
  font-size: 15px;
  display: flex;
  align-items: baseline;
  gap: 6px;
  flex-wrap: wrap;
}
.pts {
  font-size: 18px;
  color: var(--primary-deep);
}
/* Расхождение «модель ↔ человек» по состоянию — самый дешёвый признак кривой цены. */
.price.clash {
  background: var(--danger-tint);
  border-radius: var(--r-sm);
  padding: 6px 10px;
}
.clash-note {
  font-size: 12px;
  color: var(--danger);
}
.summary {
  margin: 0;
  padding: 8px 12px;
  border-radius: var(--r-sm);
  background: var(--surface-sunk);
  font-size: 14px;
  line-height: 1.45;
}
.axes,
.tags,
.why {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  align-items: center;
}
.small {
  font-size: 12px;
}
.badge.kids {
  background: var(--primary-soft);
}
.link-btn {
  align-self: flex-start;
  background: none;
  border: none;
  padding: 0;
  color: var(--muted);
  font-size: 12px;
  cursor: pointer;
  text-decoration: underline;
}
.raw {
  max-height: 320px;
  overflow: auto;
  font-size: 11px;
  background: var(--surface-sunk);
  border-radius: var(--r-sm);
  padding: 10px;
  margin: 0;
}
@media (max-width: 720px) {
  .verdict {
    flex-direction: column;
  }
  .photos {
    flex-direction: row;
    overflow-x: auto;
  }
}
</style>
