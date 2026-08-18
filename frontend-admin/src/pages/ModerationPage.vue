<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { approveItem, getCategories, moderationQueue, rejectItem } from '../api/moderation'
import LiveItemsTab from '../components/LiveItemsTab.vue'
import { toast } from '../stores/toast'
import type {
  CategoryCatalog,
  CategoryGroup,
  CategoryOption,
  ItemCondition,
  ModerationQueueItem,
  RejectionReason,
} from '../types'

// D-103: две РАЗНЫЕ работы под одной вывеской. «Очередь» — первичный вердикт по вещи, которую
// ещё никто не видел. «Опубликованные» — снятие той, что уже в ленте, у которой бывают живые
// сделки и замороженные баллы. Разводить по разным страницам не стали: разбирает их один
// человек за один заход, и жалоба одинаково часто приводит и туда, и туда.
const tab = ref<'queue' | 'live'>('queue')
const items = ref<ModerationQueueItem[]>([])
const loading = ref(true)
const busy = reactive<Record<number, boolean>>({})
const condition = reactive<Record<number, ItemCondition>>({})
const reason = reactive<Record<number, RejectionReason>>({})
// QS-L22 (B-65): the moderator can CORRECT a mis-categorised item on approve (the backend
// ManualApproveIn already takes category_id) instead of forcing a reject → resubmit round-trip.
const category = reactive<Record<number, number>>({})
const catalog = ref<CategoryCatalog | null>(null)
const groups = computed<CategoryGroup[]>(() => catalog.value?.groups ?? [])
const catsByGroup = computed<Record<string, CategoryOption[]>>(() => {
  const out: Record<string, CategoryOption[]> = {}
  for (const c of catalog.value?.categories ?? []) (out[c.group_key] ??= []).push(c)
  return out
})

const CONDITIONS: { v: ItemCondition; l: string }[] = [
  { v: 'NEW', l: 'Новое' },
  { v: 'LIKE_NEW', l: 'Почти новое' },
  { v: 'GOOD', l: 'Хорошее' },
  { v: 'FAIR', l: 'Поношенное' },
]
const REASONS: { v: RejectionReason; l: string }[] = [
  { v: 'prohibited', l: 'Запрещёнка' },
  { v: 'photo_unclear', l: 'Плохое фото' },
  { v: 'wrong_category', l: 'Не та категория' },
]

async function load(): Promise<void> {
  loading.value = true
  try {
    const list = await moderationQueue()
    for (const it of list) {
      condition[it.id] = it.declared_condition ?? 'GOOD'
      reason[it.id] = 'photo_unclear'
      category[it.id] = it.category_id // default to the declared category; moderator can correct it
    }
    items.value = list
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(async () => {
  try {
    catalog.value = await getCategories()
  } catch (e) {
    toast.err(e)
  }
  await load()
})

function drop(id: number): void {
  items.value = items.value.filter((x) => x.id !== id)
  // QS-M19 (B-65): the queue fetches only page 1 (limit 30). With >30 items a moderator would clear
  // 30, see «всё разобрано 🎉», and stop while page 2 sits unmoderated. Refetch when the batch empties
  // (the decided items are no longer NEEDS_REVIEW, so page 1 now returns the next unmoderated batch).
  if (items.value.length === 0) void load()
}

async function approve(it: ModerationQueueItem): Promise<void> {
  busy[it.id] = true
  try {
    await approveItem(it.id, condition[it.id], category[it.id] ?? it.category_id)
    toast.ok('Одобрено — вещь в ленте')
    drop(it.id)
  } catch (e) {
    toast.err(e)
  } finally {
    busy[it.id] = false
  }
}

async function reject(it: ModerationQueueItem): Promise<void> {
  busy[it.id] = true
  try {
    await rejectItem(it.id, reason[it.id])
    toast.ok('Отклонено')
    drop(it.id)
  } catch (e) {
    toast.err(e)
  } finally {
    busy[it.id] = false
  }
}

function pct(v: number | null): string {
  return v == null ? '—' : `${Math.round(v * 100)}%`
}
</script>

<template>
  <div class="page-head">
    <h1>Модерация вещей</h1>
    <div class="tabs">
      <button
        class="btn small"
        :class="tab === 'queue' ? '' : 'ghost'"
        type="button"
        @click="tab = 'queue'"
      >
        Очередь
      </button>
      <button
        class="btn small"
        :class="tab === 'live' ? '' : 'ghost'"
        type="button"
        @click="tab = 'live'"
      >
        Опубликованные
      </button>
    </div>
  </div>

  <!-- Условие таба навешено на существующую цепочку, а не обёрнуто в <template v-else>:
       обёртка сдвинула бы отступы всей разметки очереди и превратила бы правку в 150 строк
       диффа, где содержательных — четыре. -->
  <LiveItemsTab v-if="tab === 'live'" />

  <div v-else-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!items.length" class="empty">Очередь пуста — всё разобрано 🎉</div>

  <div v-else class="grid">
    <div v-for="it in items" :key="it.id" class="card item">
      <div class="photos">
        <img v-for="(p, i) in it.photos" :key="i" :src="p" class="photo" alt="" />
      </div>
      <div class="body">
        <strong>{{ it.title }}</strong>
        <div class="meta muted">
          Заявлено: {{ it.declared_condition ?? '—' }} · увер. кат {{ pct(it.confidence_category) }} / сост
          {{ pct(it.confidence_condition) }} · попыток {{ it.resubmit_count }}
        </div>

        <div v-if="groups.length" class="ctrl">
          <select v-model.number="category[it.id]" aria-label="Категория">
            <optgroup v-for="g in groups" :key="g.key" :label="g.name">
              <option v-for="c in catsByGroup[g.key]" :key="c.id" :value="c.id">{{ c.name }}</option>
            </optgroup>
          </select>
        </div>
        <div class="ctrl">
          <select v-model="condition[it.id]" aria-label="Состояние">
            <option v-for="c in CONDITIONS" :key="c.v" :value="c.v">{{ c.l }}</option>
          </select>
          <button class="btn small give" type="button" :disabled="busy[it.id]" @click="approve(it)">Одобрить</button>
        </div>
        <div class="ctrl">
          <select v-model="reason[it.id]" aria-label="Причина отказа">
            <option v-for="r in REASONS" :key="r.v" :value="r.v">{{ r.l }}</option>
          </select>
          <button class="btn small danger" type="button" :disabled="busy[it.id]" @click="reject(it)">Отклонить</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tabs {
  display: flex;
  gap: 8px;
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 16px;
}
.item {
  padding: 14px;
}
.photos {
  display: flex;
  gap: 6px;
  overflow-x: auto;
  margin-bottom: 12px;
}
.photo {
  width: 120px;
  height: 120px;
  border-radius: var(--r-md);
  object-fit: cover;
  background: var(--surface-sunk);
  flex: 0 0 auto;
}
.body {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.meta {
  font-size: 12px;
}
.ctrl {
  display: flex;
  gap: 8px;
}
.ctrl select {
  flex: 1;
}
</style>
