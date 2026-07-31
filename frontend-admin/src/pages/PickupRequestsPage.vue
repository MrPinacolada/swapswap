<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { ApiError } from '../api/client'
import { listPickupRequests, setPickupRequestStatus } from '../api/pickupRequests'
import { fmtDate, fromLocalInput, toLocalInput } from '../lib/format'
import { toast } from '../stores/toast'
import type {
  AdminPickupRequestItem,
  PickupItemsEstimate,
  PickupRequestStatus,
} from '../types'

// D-78 «Заберём и выложим сами»: заявки с публичной формы лендинга. Открытые по умолчанию;
// статус двигается только вперёд, отказ — из любой живой стадии и обязательно с причиной.
const tab = ref<'open' | 'closed'>('open')
const cityFilter = ref('')
const rows = ref<AdminPickupRequestItem[]>([])
const loading = ref(true)
const busy = ref(false)
// Один открытый редактор на всю таблицу: два одновременно — это два визита, назначенных в
// разные строки одним набором полей.
const editing = ref<{ id: number; mode: 'schedule' | 'decline' } | null>(null)
const scheduleAt = ref('')
const declineReason = ref('')

const CLOSED_STATUSES: PickupRequestStatus[] = ['COMPLETED', 'DECLINED']
// Города, по которым услуга ездит. Свободный текст в БД, поэтому «Другие» — всё остальное.
const CITIES = ['Москва', 'Санкт-Петербург', 'Казань'] as const
const OTHER_CITY = '__other__'
const KNOWN_CITIES = new Set<string>(CITIES.map((c) => c.toLowerCase()))

const STATUS: Record<PickupRequestStatus, { label: string; cls: string }> = {
  NEW: { label: 'Новая', cls: 'danger' },
  CONTACTED: { label: 'Созвонились', cls: 'grey' },
  SCHEDULED: { label: 'Визит назначен', cls: 'rose' },
  COMPLETED: { label: 'Забрали', cls: 'green' },
  DECLINED: { label: 'Отклонена', cls: 'grey' },
}
const ESTIMATE: Record<PickupItemsEstimate, string> = {
  UP_TO_5: 'До 5 вещей',
  FROM_6_TO_15: '6-15 вещей',
  MORE_THAN_15: 'Больше 15',
}
const MOVED: Record<PickupRequestStatus, string> = {
  NEW: 'Готово',
  CONTACTED: 'Отметили: связались',
  SCHEDULED: 'Визит назначен',
  COMPLETED: 'Заявка закрыта: вещи забрали',
  DECLINED: 'Заявка отклонена',
}

function isOpen(status: PickupRequestStatus): boolean {
  return status !== 'COMPLETED' && status !== 'DECLINED'
}
function editorMode(id: number): 'schedule' | 'decline' | null {
  return editing.value?.id === id ? editing.value.mode : null
}
function closeEditor(): void {
  editing.value = null
  scheduleAt.value = ''
  declineReason.value = ''
}
function openEditor(r: AdminPickupRequestItem, mode: 'schedule' | 'decline'): void {
  closeEditor()
  if (mode === 'schedule' && r.scheduled_for) scheduleAt.value = toLocalInput(r.scheduled_for)
  editing.value = { id: r.id, mode }
}

async function load(): Promise<void> {
  loading.value = true
  closeEditor()
  try {
    const city = cityFilter.value && cityFilter.value !== OTHER_CITY ? cityFilter.value : undefined
    // «Закрытые» — это ДВА терминальных статуса, а ручка фильтрует по одному. Два запроса
    // дешевле, чем расширять согласованный контракт ради вкладки-архива.
    const list =
      tab.value === 'closed'
        ? (await Promise.all(CLOSED_STATUSES.map((s) => listPickupRequests({ status: s, city }))))
            .flat()
            .sort((a, b) => b.id - a.id)
        : await listPickupRequests({ city })
    // «Другие» бэк не выражает: город — свободный текст, а не enum, и NOT IN пришлось бы
    // зашивать список городов в контракт. На выдаче в 50 строк отсекаем на клиенте.
    rows.value =
      cityFilter.value === OTHER_CITY
        ? list.filter((r) => !KNOWN_CITIES.has(r.city.trim().toLowerCase()))
        : list
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
function switchTab(next: 'open' | 'closed'): void {
  if (tab.value === next) return
  tab.value = next
  void load()
}
onMounted(load)

async function move(
  r: AdminPickupRequestItem,
  status: PickupRequestStatus,
  extra: { decline_reason?: string; scheduled_for?: string } = {},
): Promise<void> {
  busy.value = true
  try {
    await setPickupRequestStatus(r.id, status, extra)
    toast.ok(MOVED[status])
    closeEditor()
    await load()
  } catch (e) {
    toast.err(e)
    // 409/404 означают одно: у этой вкладки устаревший снимок очереди (заявку уже двинул
    // другой модератор или соседняя вкладка). Перечитываем, иначе кнопка будет падать вечно.
    if (e instanceof ApiError && (e.status === 409 || e.status === 404)) await load()
  } finally {
    busy.value = false
  }
}

async function saveVisit(r: AdminPickupRequestItem): Promise<void> {
  if (!scheduleAt.value) return
  // Инпут отдаёт локальное время модератора, бэк хранит UTC — конверсия на этой границе.
  await move(r, 'SCHEDULED', { scheduled_for: fromLocalInput(scheduleAt.value) })
}

async function saveDecline(r: AdminPickupRequestItem): Promise<void> {
  const reason = declineReason.value.trim()
  if (!reason) return
  await move(r, 'DECLINED', { decline_reason: reason })
}
</script>

<template>
  <div class="page-head">
    <h1>Заявки на вывоз</h1>
    <div class="tabs">
      <button class="btn small" :class="tab === 'open' ? '' : 'ghost'" type="button" @click="switchTab('open')">
        Открытые
      </button>
      <button class="btn small" :class="tab === 'closed' ? '' : 'ghost'" type="button" @click="switchTab('closed')">
        Закрытые
      </button>
      <select class="select" v-model="cityFilter" aria-label="Город" @change="load">
        <option value="">Все города</option>
        <option v-for="c in CITIES" :key="c" :value="c">{{ c }}</option>
        <option :value="OTHER_CITY">Другие</option>
      </select>
    </div>
  </div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!rows.length" class="empty">
    {{ tab === 'closed' ? 'Закрытых заявок нет.' : 'Открытых заявок на вывоз нет.' }}
  </div>
  <table v-else class="table">
    <thead>
      <tr>
        <th>№</th>
        <th>Кто</th>
        <th>Город / район</th>
        <th>Объём</th>
        <th>Комментарий</th>
        <th>Когда</th>
        <th>Аккаунт</th>
        <th />
      </tr>
    </thead>
    <tbody>
      <tr v-for="r in rows" :key="r.id">
        <td>
          <span class="ref">{{ r.public_ref }}</span>
          <span v-if="r.captcha_unavailable" class="badge danger flag" title="Заявка прошла ослабленную проверку">
            капча не грузилась
          </span>
        </td>
        <td>
          <div>{{ r.contact_name }}</div>
          <a class="phone" :href="`tel:${r.phone}`">{{ r.phone }}</a>
        </td>
        <td>
          {{ r.city }}
          <div v-if="r.district" class="muted small">{{ r.district }}</div>
        </td>
        <td class="muted">{{ ESTIMATE[r.items_estimate] }}</td>
        <td class="note">{{ r.comment ?? '—' }}</td>
        <td class="muted">
          {{ fmtDate(r.created_at) }}
          <div v-if="r.scheduled_for" class="small">визит {{ fmtDate(r.scheduled_for) }}</div>
        </td>
        <td class="muted">
          <template v-if="r.matched_user">
            {{ r.matched_user.name ?? '—' }} <span class="muted">#{{ r.matched_user.id }}</span>
          </template>
          <template v-else>—</template>
        </td>
        <td>
          <div v-if="editorMode(r.id) === 'schedule'" class="editor">
            <input v-model="scheduleAt" type="datetime-local" aria-label="Дата и время визита" />
            <button class="btn small" type="button" :disabled="busy || !scheduleAt" @click="saveVisit(r)">
              Сохранить
            </button>
            <button class="btn small ghost" type="button" :disabled="busy" @click="closeEditor()">Отмена</button>
          </div>
          <div v-else-if="editorMode(r.id) === 'decline'" class="editor">
            <input
              v-model="declineReason"
              maxlength="200"
              placeholder="Причина отказа"
              aria-label="Причина отказа"
              @keyup.enter="saveDecline(r)"
            />
            <button
              class="btn small danger"
              type="button"
              :disabled="busy || !declineReason.trim()"
              @click="saveDecline(r)"
            >
              Отклонить
            </button>
            <button class="btn small ghost" type="button" :disabled="busy" @click="closeEditor()">Отмена</button>
          </div>
          <div v-else-if="isOpen(r.status)" class="actions">
            <span class="badge" :class="STATUS[r.status].cls">{{ STATUS[r.status].label }}</span>
            <button
              v-if="r.status === 'NEW'"
              class="btn small"
              type="button"
              :disabled="busy"
              @click="move(r, 'CONTACTED')"
            >
              Связались
            </button>
            <button
              v-else-if="r.status === 'CONTACTED'"
              class="btn small"
              type="button"
              :disabled="busy"
              @click="openEditor(r, 'schedule')"
            >
              Назначить визит
            </button>
            <button v-else class="btn small give" type="button" :disabled="busy" @click="move(r, 'COMPLETED')">
              Забрали
            </button>
            <button class="btn small ghost" type="button" :disabled="busy" @click="openEditor(r, 'decline')">
              Отклонить
            </button>
          </div>
          <div v-else class="actions">
            <span class="badge" :class="STATUS[r.status].cls">{{ STATUS[r.status].label }}</span>
            <span v-if="r.decline_reason" class="muted small">{{ r.decline_reason }}</span>
          </div>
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
  width: auto;
}
.ref {
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.04em;
  font-weight: 700;
  white-space: nowrap;
}
.flag {
  margin-left: 6px;
}
.phone {
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.note {
  max-width: 380px;
  white-space: pre-wrap;
}
.small {
  font-size: 12px;
}
.actions,
.editor {
  display: flex;
  gap: 6px;
  align-items: center;
  flex-wrap: wrap;
}
.editor input {
  width: auto;
  min-width: 190px;
}
</style>
