<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listEvents } from '../api/analytics'
import {
  ANALYTICS_SUBNAV,
  AsyncBlock,
  DataTable,
  EmptyState,
  FilterBar,
  PageHeader,
  Pager,
  SubNav,
  useBlock,
} from '../components/ui'
import type { Column } from '../components/ui'
import { fmtDate } from '../lib/format'

// D-60: сырой поток analytics_events (второй экран — PM). Только чтение; session_id — псевдоним,
// обратного поиска «чей это session_id» в CRM нет и не будет (legal-gate).
const LIMIT = 50
const page = ref(1)
const typeFilter = ref('')
const expanded = ref<number | null>(null)

const events = useBlock(() => listEvents(page.value, typeFilter.value.trim() || null, LIMIT))
onMounted(() => void events.load())

function applyFilter(): void {
  page.value = 1
  void events.load()
}
function goTo(p: number): void {
  page.value = Math.max(1, p)
  expanded.value = null
  void events.load()
}
function toggleProps(id: number): void {
  expanded.value = expanded.value === id ? null : id
}

const COLUMNS: Column[] = [
  { key: 'created_at', label: 'Когда', nowrap: true },
  { key: 'event_type', label: 'Событие' },
  { key: 'item_id', label: 'item', align: 'right' },
  { key: 'deal_id', label: 'deal', align: 'right' },
  { key: 'session_id', label: 'Сессия' },
  { key: 'props', label: 'props' },
]

const KNOWN_EVENTS = [
  'sms_sent',
  'sms_verified',
  'feed_loaded',
  'swipe_right',
  'item_uploaded',
  'item_resubmitted',
  'item_moderated:active',
  'item_moderated:rejected',
  'item_moderated:needs_review',
  'deal_requested',
  'deal_accepted',
  'deal_completed',
  'deal_declined',
  'deal_cancelled',
  'deal_disputed',
  'post_dispute_opened',
  'post_dispute_resolved',
  'tryon_started',
  'tryon_succeeded',
  'tryon_failed',
  'event_seen',
  'client:session_end',
  'client:screen_view',
  'client:feed_opened',
  'client:deck_exhausted',
  'client:kids_mode_toggled',
  'client:tap',
  'client:tryon_viewed',
  'client:undo',
  // Аналитика v2, волны 1–2 (D-183): имена сверены с CLIENT_PROP_SCHEMAS в services/analytics.py.
  'client:episode_start',
  'client:feed_switch',
  'client:deck_end',
  'client:product_open',
  'client:tryon_photo_picked',
  'client:look_tryon_result_viewed',
  'client:chat_open',
  'client:ota_update',
]
</script>

<template>
  <PageHeader title="Сырые события" subtitle="Поток analytics_events как есть, новые сверху. Только чтение.">
    <template #actions><SubNav :items="ANALYTICS_SUBNAV" /></template>
  </PageHeader>

  <div class="page-body">
    <FilterBar submit-label="Фильтр" :busy="events.loading" @submit="applyFilter">
      <label class="fld wide">
        event_type
        <input
          v-model="typeFilter"
          type="text"
          placeholder="например deal_completed или client:session_end"
          list="known-events"
        />
      </label>
      <datalist id="known-events">
        <option v-for="e in KNOWN_EVENTS" :key="e" :value="e" />
      </datalist>
    </FilterBar>

    <AsyncBlock :block="events" skeleton="table">
      <template v-if="events.data">
        <EmptyState
          v-if="!events.data.length"
          :text="page > 1 ? 'Дальше пусто.' : 'Событий не найдено.'"
          :hint="page > 1 ? 'Вернись на страницу назад.' : typeFilter ? 'Проверь написание event_type — подсказки есть в поле.' : undefined"
        />
        <div v-else class="card table-card">
          <DataTable :columns="COLUMNS" :rows="events.data" row-key="id">
            <template #cell-created_at="{ row }"><span class="muted">{{ fmtDate(row.created_at) }}</span></template>
            <template #cell-event_type="{ row }"><code class="etype">{{ row.event_type }}</code></template>
            <template #cell-item_id="{ row }"><span class="muted">{{ row.item_id ?? '—' }}</span></template>
            <template #cell-deal_id="{ row }"><span class="muted">{{ row.deal_id ?? '—' }}</span></template>
            <template #cell-session_id="{ row }">
              <span class="muted mono">{{ row.session_id ? row.session_id.slice(0, 8) : '—' }}</span>
            </template>
            <template #cell-props="{ row }">
              <button v-if="row.props" class="btn small ghost" type="button" :aria-expanded="expanded === row.id" @click="toggleProps(row.id)">
                {{ expanded === row.id ? 'скрыть' : 'показать' }}
              </button>
              <span v-else class="muted">—</span>
              <pre v-if="expanded === row.id" class="props">{{ JSON.stringify(row.props, null, 1) }}</pre>
            </template>
          </DataTable>
        </div>
        <Pager :page="page" :has-next="events.data.length >= LIMIT" :disabled="events.loading" @change="goTo" />
      </template>
    </AsyncBlock>
  </div>
</template>

<style scoped>
.table-card {
  padding: var(--s-1) var(--s-2);
}
.etype {
  font-size: var(--t-cap);
  background: var(--surface-sunk);
  padding: 2px 7px;
  border-radius: var(--r-sm);
}
.mono {
  font-family: ui-monospace, monospace;
  font-size: var(--t-cap);
}
.props {
  margin-top: 6px;
  padding: var(--s-2) 10px;
  background: var(--surface-sunk);
  border-radius: var(--r-sm);
  font-size: var(--t-cap);
  max-width: 380px;
  overflow-x: auto;
  white-space: pre-wrap;
}
</style>
