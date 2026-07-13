<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { cancelEvent, deleteEvent, listEvents, publishEvent } from '../api/events'
import { EVENT_STATUS, fmtWhen } from '../lib/format'
import { toast } from '../stores/toast'
import type { EventAdminRead, EventStatus } from '../types'

const events = ref<EventAdminRead[]>([])
const loading = ref(true)
const filter = ref<EventStatus | 'ALL'>('ALL')

const FILTERS: { key: EventStatus | 'ALL'; label: string }[] = [
  { key: 'ALL', label: 'Все' },
  { key: 'PUBLISHED', label: 'Опубликованные' },
  { key: 'DRAFT', label: 'Черновики' },
  { key: 'ENDED', label: 'Завершённые' },
  { key: 'CANCELLED', label: 'Отменённые' },
]

async function load(): Promise<void> {
  loading.value = true
  try {
    events.value = await listEvents(filter.value === 'ALL' ? undefined : filter.value)
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}

function setFilter(f: EventStatus | 'ALL'): void {
  filter.value = f
  void load()
}

onMounted(load)

async function doPublish(id: number): Promise<void> {
  try {
    await publishEvent(id)
    toast.ok('Опубликовано — участники в городе увидят анонс')
    void load()
  } catch (e) {
    toast.err(e)
  }
}

async function doCancel(id: number): Promise<void> {
  if (!confirm('Отменить эвент? У тех, кто видел, анонс пропадёт.')) return
  try {
    await cancelEvent(id)
    toast.ok('Эвент отменён')
    void load()
  } catch (e) {
    toast.err(e)
  }
}

async function doDelete(id: number): Promise<void> {
  if (!confirm('Удалить черновик безвозвратно?')) return
  try {
    await deleteEvent(id)
    toast.ok('Черновик удалён')
    void load()
  } catch (e) {
    toast.err(e)
  }
}
</script>

<template>
  <div class="page-head">
    <h1>Эвенты</h1>
    <RouterLink class="btn rose" to="/events/new">+ Создать эвент</RouterLink>
  </div>

  <div class="filters">
    <button
      v-for="f in FILTERS"
      :key="f.key"
      type="button"
      class="chip"
      :class="{ active: filter === f.key }"
      @click="setFilter(f.key)"
    >
      {{ f.label }}
    </button>
  </div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!events.length" class="empty">Пока нет эвентов. Создай первый — кнопка справа сверху.</div>
  <table v-else class="table">
    <thead>
      <tr>
        <th />
        <th>Название</th>
        <th>Город</th>
        <th>Когда</th>
        <th>Статус</th>
        <th />
      </tr>
    </thead>
    <tbody>
      <tr v-for="ev in events" :key="ev.id">
        <td>
          <img v-if="ev.cover_image_url" :src="ev.cover_image_url" class="thumb" alt="" />
          <div v-else class="thumb" />
        </td>
        <td><strong>{{ ev.title }}</strong></td>
        <td>{{ ev.city }}</td>
        <td class="muted">{{ fmtWhen(ev.starts_at, ev.ends_at) }}</td>
        <td><span class="badge" :class="EVENT_STATUS[ev.status].cls">{{ EVENT_STATUS[ev.status].label }}</span></td>
        <td>
          <div class="row actions">
            <button v-if="ev.status === 'DRAFT'" type="button" class="btn small give" @click="doPublish(ev.id)">
              Опубликовать
            </button>
            <button v-if="ev.status === 'PUBLISHED'" type="button" class="btn small danger" @click="doCancel(ev.id)">
              Отменить
            </button>
            <RouterLink
              v-if="ev.status === 'DRAFT' || ev.status === 'PUBLISHED'"
              class="btn small ghost"
              :to="`/events/${ev.id}`"
            >
              Изменить
            </RouterLink>
            <button v-if="ev.status === 'DRAFT'" type="button" class="btn small ghost" @click="doDelete(ev.id)">
              Удалить
            </button>
          </div>
        </td>
      </tr>
    </tbody>
  </table>
</template>

<style scoped>
.filters {
  display: flex;
  gap: 8px;
  margin-bottom: 18px;
  flex-wrap: wrap;
}
.chip {
  padding: 7px 14px;
  border-radius: var(--r-pill);
  border: 1.5px solid var(--line);
  background: var(--surface);
  color: var(--muted);
  font-weight: 600;
  font-size: 13px;
}
.chip.active {
  background: #f3dde4;
  border-color: transparent;
  color: var(--accent-deep);
}
.actions {
  justify-content: flex-end;
}
.actions .btn {
  text-decoration: none;
}
</style>
