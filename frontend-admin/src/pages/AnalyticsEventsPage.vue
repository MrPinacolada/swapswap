<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listEvents } from '../api/analytics'
import { fmtDate } from '../lib/format'
import { toast } from '../stores/toast'
import type { AnalyticsEventRow } from '../types'

// D-60: сырой поток analytics_events (второй экран — PM). Только чтение; session_id — псевдоним,
// обратного поиска «чей это session_id» в CRM нет и не будет (legal-gate).
const LIMIT = 50
const rows = ref<AnalyticsEventRow[]>([])
const page = ref(1)
const typeFilter = ref('')
const loading = ref(true)
const expanded = ref<number | null>(null)

async function load(): Promise<void> {
  loading.value = true
  try {
    rows.value = await listEvents(page.value, typeFilter.value.trim() || null, LIMIT)
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

function applyFilter(): void {
  page.value = 1
  void load()
}
function go(delta: number): void {
  page.value = Math.max(1, page.value + delta)
  void load()
}
function toggleProps(id: number): void {
  expanded.value = expanded.value === id ? null : id
}
</script>

<template>
  <div class="page-head">
    <h1>Сырые события</h1>
    <RouterLink class="btn ghost link" to="/analytics">← К аналитике</RouterLink>
  </div>

  <form class="filters" @submit.prevent="applyFilter">
    <input
      v-model="typeFilter"
      class="input"
      type="text"
      placeholder="event_type, например deal_completed или client:session_end"
      list="known-events"
    />
    <datalist id="known-events">
      <option value="sms_sent" />
      <option value="sms_verified" />
      <option value="feed_loaded" />
      <option value="swipe_right" />
      <option value="item_uploaded" />
      <option value="item_resubmitted" />
      <option value="item_moderated:active" />
      <option value="item_moderated:rejected" />
      <option value="item_moderated:needs_review" />
      <option value="deal_requested" />
      <option value="deal_accepted" />
      <option value="deal_completed" />
      <option value="deal_declined" />
      <option value="deal_cancelled" />
      <option value="deal_disputed" />
      <option value="post_dispute_opened" />
      <option value="post_dispute_resolved" />
      <option value="tryon_started" />
      <option value="tryon_succeeded" />
      <option value="tryon_failed" />
      <option value="event_seen" />
      <option value="charity_handoff" />
      <option value="client:session_end" />
      <option value="client:screen_view" />
      <option value="client:feed_opened" />
      <option value="client:deck_exhausted" />
      <option value="client:kids_mode_toggled" />
      <option value="client:tap" />
      <option value="client:tryon_viewed" />
      <option value="client:undo" />
    </datalist>
    <button class="btn small" type="submit">Фильтр</button>
  </form>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!rows.length" class="empty">
    {{ page > 1 ? 'Дальше пусто — вернись назад.' : 'Событий не найдено.' }}
  </div>
  <table v-else class="table">
    <thead>
      <tr>
        <th>Когда</th>
        <th>Событие</th>
        <th>item</th>
        <th>deal</th>
        <th>Сессия</th>
        <th>props</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="r in rows" :key="r.id">
        <td class="muted nowrap">{{ fmtDate(r.created_at) }}</td>
        <td><code class="etype">{{ r.event_type }}</code></td>
        <td class="muted">{{ r.item_id ?? '—' }}</td>
        <td class="muted">{{ r.deal_id ?? '—' }}</td>
        <td class="muted mono">{{ r.session_id ? r.session_id.slice(0, 8) : '—' }}</td>
        <td>
          <button
            v-if="r.props"
            class="btn small ghost"
            type="button"
            @click="toggleProps(r.id)"
          >
            {{ expanded === r.id ? 'скрыть' : 'показать' }}
          </button>
          <span v-else class="muted">—</span>
          <pre v-if="expanded === r.id" class="props">{{ JSON.stringify(r.props, null, 1) }}</pre>
        </td>
      </tr>
    </tbody>
  </table>

  <div class="pager">
    <button class="btn small ghost" type="button" :disabled="page <= 1 || loading" @click="go(-1)">
      ← Назад
    </button>
    <span class="muted">стр. {{ page }}</span>
    <button
      class="btn small ghost"
      type="button"
      :disabled="rows.length < LIMIT || loading"
      @click="go(1)"
    >
      Вперёд →
    </button>
  </div>
</template>

<style scoped>
.link {
  text-decoration: none;
}
.filters {
  display: flex;
  gap: 10px;
  margin-bottom: 16px;
}
.filters .input {
  flex: 1;
  max-width: 460px;
}
.etype {
  font-size: 12px;
  background: var(--surface-sunk);
  padding: 2px 7px;
  border-radius: var(--r-sm);
}
.mono {
  font-family: ui-monospace, monospace;
  font-size: 12px;
}
.nowrap {
  white-space: nowrap;
}
.props {
  margin-top: 6px;
  padding: 8px 10px;
  background: var(--surface-sunk);
  border-radius: var(--r-sm);
  font-size: 12px;
  max-width: 380px;
  overflow-x: auto;
}
.pager {
  display: flex;
  align-items: center;
  gap: 14px;
  margin: 18px 0 24px;
}
</style>
