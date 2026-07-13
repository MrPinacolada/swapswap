<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import { approveItem, moderationQueue, rejectItem } from '../api/moderation'
import { toast } from '../stores/toast'
import type { ItemCondition, ModerationQueueItem, RejectionReason } from '../types'

const items = ref<ModerationQueueItem[]>([])
const loading = ref(true)
const busy = reactive<Record<number, boolean>>({})
const condition = reactive<Record<number, ItemCondition>>({})
const reason = reactive<Record<number, RejectionReason>>({})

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
    }
    items.value = list
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

function drop(id: number): void {
  items.value = items.value.filter((x) => x.id !== id)
}

async function approve(it: ModerationQueueItem): Promise<void> {
  busy[it.id] = true
  try {
    await approveItem(it.id, condition[it.id], it.category_id)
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
  <div class="page-head"><h1>Модерация вещей</h1></div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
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
