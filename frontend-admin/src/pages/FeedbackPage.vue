<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listFeedback, setFeedbackStatus } from '../api/feedback'
import { fmtDate } from '../lib/format'
import { toast } from '../stores/toast'
import type { AdminFeedbackItem, FeedbackKind, FeedbackStatus } from '../types'

// D-72: очередь «Написать нам». Открытые (NEW+SEEN) по умолчанию; статус двигается только вперёд.
const tab = ref<'open' | 'done'>('open')
const kindFilter = ref<FeedbackKind | ''>('')
const rows = ref<AdminFeedbackItem[]>([])
const loading = ref(true)
const busy = ref(false)

const KIND: Record<FeedbackKind, string> = { BUG: 'Баг', WISH: 'Пожелание', OTHER: 'Другое' }
const STATUS: Record<FeedbackStatus, string> = { NEW: 'Новое', SEEN: 'В работе', DONE: 'Закрыто' }

async function load(): Promise<void> {
  loading.value = true
  try {
    rows.value = await listFeedback({
      status: tab.value === 'done' ? 'DONE' : undefined,
      kind: kindFilter.value || undefined,
    })
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
function switchTab(next: 'open' | 'done'): void {
  if (tab.value === next) return
  tab.value = next
  void load()
}
onMounted(load)

async function move(r: AdminFeedbackItem, status: FeedbackStatus): Promise<void> {
  busy.value = true
  try {
    await setFeedbackStatus(r.id, status)
    toast.ok(status === 'DONE' ? 'Закрыто' : 'В работе')
    await load()
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="page-head">
    <h1>Обратная связь</h1>
    <div class="tabs">
      <button class="btn small" :class="tab === 'open' ? '' : 'ghost'" type="button" @click="switchTab('open')">
        Открытые
      </button>
      <button class="btn small" :class="tab === 'done' ? '' : 'ghost'" type="button" @click="switchTab('done')">
        Закрытые
      </button>
      <select class="select" v-model="kindFilter" @change="load">
        <option value="">Все типы</option>
        <option value="BUG">Баги</option>
        <option value="WISH">Пожелания</option>
        <option value="OTHER">Другое</option>
      </select>
    </div>
  </div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!rows.length" class="empty">
    {{ tab === 'done' ? 'Закрытых обращений нет.' : 'Открытых обращений нет.' }}
  </div>
  <table v-else class="table">
    <thead>
      <tr>
        <th>Кто</th>
        <th>Тип</th>
        <th>Сообщение</th>
        <th>Версия</th>
        <th>Когда</th>
        <th />
      </tr>
    </thead>
    <tbody>
      <tr v-for="r in rows" :key="r.id">
        <td>{{ r.user_name ?? '—' }} <span class="muted">#{{ r.user_id }}</span></td>
        <td><span class="badge grey">{{ KIND[r.kind] }}</span></td>
        <td class="note">{{ r.text }}</td>
        <td class="muted">
          {{ r.app_version ?? '—' }}<span v-if="r.platform"> · {{ r.platform }}</span>
        </td>
        <td class="muted">{{ fmtDate(r.created_at) }}</td>
        <td>
          <div v-if="r.status !== 'DONE'" class="actions">
            <span class="badge" :class="r.status === 'NEW' ? 'danger' : 'grey'">{{ STATUS[r.status] }}</span>
            <button v-if="r.status === 'NEW'" class="btn small ghost" type="button" :disabled="busy" @click="move(r, 'SEEN')">
              В работу
            </button>
            <button class="btn small" type="button" :disabled="busy" @click="move(r, 'DONE')">Закрыть</button>
          </div>
          <span v-else class="badge grey">{{ STATUS[r.status] }}</span>
        </td>
      </tr>
    </tbody>
  </table>
</template>

<style scoped>
.tabs {
  display: flex;
  gap: 8px;
  align-items: center;
}
.select {
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--ink);
  font: inherit;
}
.note {
  max-width: 380px;
  white-space: pre-wrap;
}
.actions {
  display: flex;
  gap: 6px;
  align-items: center;
  flex-wrap: wrap;
}
</style>
