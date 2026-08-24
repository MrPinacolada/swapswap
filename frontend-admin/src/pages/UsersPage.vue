<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listUsers, telegramStats } from '../api/users'
import { fmtDate } from '../lib/format'
import { toast } from '../stores/toast'
import type { AdminTelegramStats, AdminUserListItem } from '../types'

// Раздел «Люди» (owner 2026-08-23). До него человека можно было найти только через жалобу на
// него — то есть на того, на кого никто не пожаловался, управы не было вовсе.
const users = ref<AdminUserListItem[]>([])
const loading = ref(true)
const q = ref('')
const banned = ref(false)
const seed = ref(false)
const tg = ref(false)
const stats = ref<AdminTelegramStats | null>(null)
let debounce: ReturnType<typeof setTimeout> | null = null

async function load(): Promise<void> {
  loading.value = true
  try {
    users.value = await listUsers({
      q: q.value.trim(),
      banned: banned.value,
      seed: seed.value,
      tg: tg.value,
    })
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}

/** Поиск идёт на бэк, поэтому ждём паузу в наборе: иначе каждая буква — запрос. */
function onSearch(): void {
  if (debounce) clearTimeout(debounce)
  debounce = setTimeout(load, 300)
}

function toggle(which: 'banned' | 'seed' | 'tg'): void {
  if (which === 'banned') banned.value = !banned.value
  else if (which === 'seed') seed.value = !seed.value
  else tg.value = !tg.value
  void load()
}

/** Охват бота считается по ВСЕЙ базе и не зависит от фильтров списка — иначе цифра менялась бы
 *  от того, что сейчас набрано в поиске, и перестала бы отвечать на вопрос «сколько всего». */
async function loadStats(): Promise<void> {
  try {
    stats.value = await telegramStats()
  } catch {
    stats.value = null // цифры не критичны для работы со списком — молча без них
  }
}

onMounted(() => {
  void load()
  void loadStats()
})

const TG: Record<'ACTIVE' | 'BLOCKED' | 'DISABLED', { label: string; cls: string }> = {
  ACTIVE: { label: 'Бот', cls: 'green' },
  BLOCKED: { label: 'Заблокировал', cls: 'danger' },
  DISABLED: { label: 'Отвязал', cls: 'grey' },
}

function pct(part: number, whole: number): string {
  return whole > 0 ? `${Math.round((part / whole) * 100)}%` : '—'
}

/** Забанен ПРЯМО СЕЙЧАС. Истёкший бан — уже история, и красным он гореть не должен. */
function isBanned(u: AdminUserListItem): boolean {
  return u.banned_until != null && new Date(u.banned_until).getTime() > Date.now()
}
</script>

<template>
  <div class="page-head">
    <h1>Люди</h1>
    <div class="filters">
      <input
        v-model="q"
        class="search"
        type="search"
        placeholder="Номер, имя или id"
        @input="onSearch"
      />
      <button class="btn small" :class="banned ? '' : 'ghost'" type="button" @click="toggle('banned')">
        Забаненные
      </button>
      <button class="btn small" :class="tg ? '' : 'ghost'" type="button" @click="toggle('tg')">
        С ботом
      </button>
      <button class="btn small" :class="seed ? '' : 'ghost'" type="button" @click="toggle('seed')">
        Посевные
      </button>
    </div>
  </div>

  <!-- Охват бота. Не одна цифра «сколько привязок»: заблокированная привязка из базы не
       исчезает, и суммарный счётчик рос бы вечно, показывая охват, которого нет. -->
  <div v-if="stats" class="tg-bar">
    <span class="tg-main">
      Бот подключён у <strong>{{ stats.active }}</strong> из {{ stats.users_total }}
      <span class="muted">({{ pct(stats.active, stats.users_total) }})</span>
    </span>
    <span v-if="stats.blocked" class="muted">заблокировали бота: {{ stats.blocked }}</span>
    <span v-if="stats.disabled" class="muted">отвязались: {{ stats.disabled }}</span>
  </div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!users.length" class="empty">
    {{ q ? 'Никого не нашли по этому запросу.' : 'Пока никого нет.' }}
  </div>
  <table v-else class="table">
    <thead>
      <tr>
        <th>Кто</th>
        <th>Телефон</th>
        <th>Где</th>
        <th>Вещи</th>
        <th>Сделки</th>
        <th>Рейтинг</th>
        <th>Бот</th>
        <th>Пришёл</th>
        <th />
      </tr>
    </thead>
    <tbody>
      <tr v-for="u in users" :key="u.id">
        <td>
          <RouterLink class="person" :to="`/users/${u.id}`">
            <img v-if="u.avatar_url" :src="u.avatar_url" class="ava" alt="" />
            <div v-else class="ava" />
            <span>
              <strong>{{ u.name ?? '—' }}</strong>
              <span class="muted"> #{{ u.id }}</span>
            </span>
          </RouterLink>
        </td>
        <td class="mono">{{ u.phone }}</td>
        <td class="muted">{{ u.city ?? '—' }}{{ u.district ? `, ${u.district}` : '' }}</td>
        <td>
          {{ u.items_live }}
          <span v-if="u.items_total !== u.items_live" class="muted">/ {{ u.items_total }}</span>
        </td>
        <td>{{ u.deals_done }}</td>
        <td>{{ u.rating.toFixed(1) }}</td>
        <td>
          <span v-if="u.tg" class="badge" :class="TG[u.tg].cls">{{ TG[u.tg].label }}</span>
          <span v-else class="muted">—</span>
        </td>
        <td class="muted">{{ fmtDate(u.created_at) }}</td>
        <td>
          <span v-if="u.deleted_at" class="badge grey">Удалён</span>
          <span v-else-if="isBanned(u)" class="badge danger">Забанен</span>
          <span v-else-if="u.is_moderator" class="badge rose">Модератор</span>
          <span v-else-if="u.is_seed" class="badge grey">Посевной</span>
        </td>
      </tr>
    </tbody>
  </table>
</template>

<style scoped>
.tg-bar {
  display: flex;
  gap: 16px;
  align-items: baseline;
  flex-wrap: wrap;
  padding: 10px 14px;
  margin-bottom: 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface);
}
.tg-main {
  font-variant-numeric: tabular-nums;
}
.filters {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.search {
  min-width: 220px;
}
.person {
  display: flex;
  align-items: center;
  gap: 8px;
  color: inherit;
  text-decoration: none;
}
.person:hover strong {
  text-decoration: underline;
}
.ava {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  object-fit: cover;
  background: var(--surface-sunk);
  flex: 0 0 auto;
}
.mono {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
@media (max-width: 720px) {
  .search {
    min-width: 0;
    flex: 1 1 100%;
  }
}
</style>
