<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { getUserConsents } from '../api/access'
import { banUser, getUser, unbanUser } from '../api/users'
import AccessBlock from '../components/AccessBlock.vue'
import { fmtDate } from '../lib/format'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'
import type { AdminConsentRow, AdminUserDetail, ItemStatus } from '../types'

const route = useRoute()
const router = useRouter()
const id = Number(route.params.id)

const user = ref<AdminUserDetail | null>(null)
// Волна 7 (4.4): журнал согласий — что, когда, платформа, версия текста. `null` — не загрузился.
const consents = ref<AdminConsentRow[] | null>(null)
const PURPOSES: { key: keyof AdminConsentRow; label: string }[] = [
  { key: 'trans_border', label: 'За рубежом' },
  { key: 'geo', label: 'Гео' },
  { key: 'telegram', label: 'Telegram' },
  { key: 'mood_face', label: 'Фото в коллаже' },
  { key: 'tryon', label: 'Примерка' },
]
/** «25.10.2026, 14:03» — с годом: журнал хранится три года. */
function when(iso: string): string {
  return new Date(iso).toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}
/** Что изменилось относительно предыдущей (более старой) строки: журнал пишет флаги всех целей. */
function changed(i: number, key: keyof AdminConsentRow): boolean {
  const rows = consents.value
  if (!rows) return false
  const prev = rows[i + 1]
  return prev == null || prev[key] !== rows[i]![key]
}
const loading = ref(true)
const busy = ref(false)
const days = ref(30)

// Зеркало карты из SeedItemsTab: статус вещи — это ответ на «почему её нет в ленте».
const STATUS: Record<ItemStatus, { label: string; cls: string }> = {
  PENDING: { label: 'Проверяем', cls: 'grey' },
  NEEDS_REVIEW: { label: 'Ручная очередь', cls: 'rose' },
  ACTIVE: { label: 'В ленте', cls: 'green' },
  PENDING_ACCEPTANCE: { label: 'Хотят забрать', cls: 'rose' },
  RESERVED: { label: 'Забронирована', cls: 'rose' },
  HANDED_OVER: { label: 'Передана', cls: 'grey' },
  REJECTED: { label: 'Отклонена', cls: 'danger' },
  CHARITY_PENDING: { label: 'В благотворительность', cls: 'grey' },
  WITHDRAWN: { label: 'Снята', cls: 'grey' },
}
function statusOf(s: ItemStatus): { label: string; cls: string } {
  return STATUS[s] ?? { label: s, cls: 'grey' }
}

// Канал бота и уведомления — РАЗНЫЕ вещи, и путать их дорого: «согласие на уведомления» может
// стоять у человека, который бота вообще не подключал, а заблокировавший бота остаётся с
// галкой согласия навсегда. Здесь про сам канал.
const TG: Record<'ACTIVE' | 'BLOCKED' | 'DISABLED', { label: string; cls: string }> = {
  ACTIVE: { label: 'Бот подключён', cls: 'green' },
  BLOCKED: { label: 'Заблокировал бота', cls: 'danger' },
  DISABLED: { label: 'Отвязал бота', cls: 'grey' },
}

const isBanned = computed(
  () => user.value?.banned_until != null && new Date(user.value.banned_until).getTime() > Date.now(),
)

async function load(): Promise<void> {
  loading.value = true
  try {
    user.value = await getUser(id)
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(() => {
  void load()
  getUserConsents(id)
    .then((r) => (consents.value = r))
    .catch(() => (consents.value = null))
})

async function ban(): Promise<void> {
  const u = user.value
  if (!u) return
  const who = u.name ?? `#${u.id}`
  // Формулировка честная про границу D-22: бан отнимает действия, а не вход. Иначе через месяц
  // «я же его забанил, а он всё ещё в приложении» читается как поломка.
  const ok = confirm(
    `Забанить ${who} на ${days.value} дн.?\n\n` +
      'Он не сможет просить и отдавать вещи, выкладывать новые, пользоваться примеркой. ' +
      'Его вещи уйдут из ленты. Войти в приложение и читать чаты по старым сделкам он сможет.',
  )
  if (!ok) return
  busy.value = true
  try {
    await banUser(u.id, days.value)
    toast.ok('Забанен')
    await load()
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function unban(): Promise<void> {
  const u = user.value
  if (!u) return
  if (!confirm(`Снять бан с ${u.name ?? `#${u.id}`}? Он сразу сможет действовать как раньше.`)) return
  busy.value = true
  try {
    await unbanUser(u.id)
    toast.ok('Бан снят')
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
    <h1>
      <button class="btn small ghost" type="button" @click="router.back()">← Назад</button>
      Карточка
    </h1>
  </div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!user" class="empty">Пользователь не найден.</div>
  <template v-else>
    <div class="card head">
      <img v-if="user.avatar_url" :src="user.avatar_url" class="ava-big" alt="" />
      <div v-else class="ava-big" />
      <div class="who">
        <div class="name-row">
          <strong>{{ user.name ?? 'Без имени' }}</strong>
          <span class="muted">#{{ user.id }}</span>
          <span v-if="user.deleted_at" class="badge grey">Удалён</span>
          <span v-else-if="isBanned" class="badge danger">Забанен</span>
          <span v-if="user.is_moderator" class="badge rose">Модератор</span>
          <span v-if="user.is_seed" class="badge grey">Посевной</span>
          <span v-if="user.tg" class="badge" :class="TG[user.tg].cls">{{ TG[user.tg].label }}</span>
        </div>
        <div class="mono">{{ user.phone }}</div>
        <div class="muted">
          {{ user.city ?? 'город не указан' }}{{ user.district ? `, ${user.district}` : '' }} ·
          с {{ fmtDate(user.created_at) }}
        </div>
        <p v-if="user.bio" class="bio">{{ user.bio }}</p>
      </div>

      <div class="ban-box">
        <template v-if="isBanned">
          <div class="ban-until">Забанен до {{ fmtDate(user.banned_until!) }}</div>
          <button class="btn small ghost" type="button" :disabled="busy" @click="unban">
            Снять бан
          </button>
        </template>
        <template v-else-if="!user.is_moderator && !user.deleted_at">
          <label class="days">
            <span class="muted">Дней</span>
            <input v-model.number="days" type="number" min="1" max="365" />
          </label>
          <button class="btn small danger" type="button" :disabled="busy" @click="ban">
            Забанить
          </button>
        </template>
        <div v-else class="muted small-note">
          {{ user.is_moderator ? 'Модератора банить нельзя.' : 'Аккаунт удалён.' }}
        </div>
      </div>
    </div>

    <div class="grid">
      <!-- Волна 7 (4.2): баллы, сделки и рейтинг — Даром; при выключенном Даром их нет. -->
      <div v-if="!auth.daromOff" class="card stat">
        <div class="stat-label">Баллы</div>
        <div class="stat-value">{{ user.points }}</div>
        <div class="muted">заморожено {{ user.points_held }} · занято заявками {{ user.points_committed }}</div>
      </div>
      <div v-if="!auth.daromOff" class="card stat">
        <div class="stat-label">Сделки</div>
        <div class="stat-value">{{ user.deals_done }}</div>
        <div class="muted">
          сейчас {{ user.deals_live }}<span v-if="user.deals_disputed"> · споров {{ user.deals_disputed }}</span>
        </div>
      </div>
      <div v-if="!auth.daromOff" class="card stat">
        <div class="stat-label">Рейтинг</div>
        <div class="stat-value">{{ user.rating.toFixed(1) }}</div>
        <div class="muted">штраф {{ user.rating_penalty.toFixed(1) }}</div>
      </div>
      <div class="card stat">
        <div class="stat-label">Согласия</div>
        <div class="consents">
          <span class="badge" :class="user.consent_given_at ? 'green' : 'grey'">Оферта</span>
          <span class="badge" :class="user.geo_consent ? 'green' : 'grey'">Гео</span>
          <span class="badge" :class="user.trans_border_consent ? 'green' : 'grey'">Цель 4</span>
          <!-- Это про УВЕДОМЛЕНИЯ, а не про подключение бота: галка живёт отдельно от канала и
               остаётся стоять, даже когда человек бота заблокировал. -->
          <span class="badge" :class="user.telegram_consent ? 'green' : 'grey'">Уведомления</span>
        </div>
        <div v-if="user.acq_source" class="muted">
          пришёл: {{ user.acq_source }}<span v-if="user.acq_campaign"> / {{ user.acq_campaign }}</span>
        </div>
      </div>
    </div>

    <!-- Волна 6: доступ на 30 дней — сроки, расход, ручной период, расчёт возврата. -->
    <AccessBlock :user-id="user.id" />

    <h2 class="section">Журнал согласий <span v-if="consents" class="muted">{{ consents.length }}</span></h2>
    <!-- Только чтение: ответить на обращение о данных и разобрать спор о согласии. Изменившаяся
         цель в строке выделена — журнал пишет флаги всех целей на момент каждого изменения. -->
    <div v-if="consents == null" class="empty">Журнал не загрузился.</div>
    <div v-else-if="!consents.length" class="empty">Записей нет.</div>
    <div v-else class="card consent-log">
      <table class="t">
        <thead>
          <tr>
            <th>Когда</th>
            <th v-for="p in PURPOSES" :key="p.key">{{ p.label }}</th>
            <th>Платформа</th>
            <th>Версия текста</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(r, i) in consents" :key="`${r.created_at}-${i}`">
            <td class="nowrap" :title="r.created_at">{{ when(r.created_at) }}</td>
            <td v-for="p in PURPOSES" :key="p.key">
              <span class="badge" :class="[r[p.key] ? 'green' : 'grey', { hot: changed(i, p.key) }]">
                {{ r[p.key] ? 'да' : 'нет' }}
              </span>
            </td>
            <td>{{ r.platform ?? '—' }}</td>
            <td class="mono">{{ r.consent_version ?? '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <template v-if="!auth.daromOff">
    <h2 class="section">Вещи <span class="muted">{{ user.items.length }}</span></h2>
    <!-- ВСЕХ статусов, включая отклонённые: в карточку заходят, когда с человеком что-то не так,
         и «десять вещей подряд отклонены модерацией» — как раз тот ответ, за которым пришли. -->
    <div v-if="!user.items.length" class="empty">Вещей нет.</div>
    <div v-else class="items">
      <div v-for="it in user.items" :key="it.id" class="item">
        <img v-if="it.photos.length" :src="it.photos[0]" class="shot" alt="" />
        <div v-else class="shot" />
        <div class="item-body">
          <div class="item-title">{{ it.title ?? `#${it.id}` }}</div>
          <span class="badge" :class="statusOf(it.status).cls">{{ statusOf(it.status).label }}</span>
          <div class="muted">
            {{ it.price_points ?? '—' }} б · {{ fmtDate(it.created_at) }}
          </div>
        </div>
      </div>
    </div>
    </template>
  </template>
</template>

<style scoped>
.consent-log {
  overflow-x: auto;
  padding: 0 12px;
}
.t {
  width: 100%;
  border-collapse: collapse;
  font-size: 14px;
}
.t th {
  text-align: left;
  font-weight: 600;
  color: var(--muted);
  padding: 8px 8px 6px 0;
}
.t td {
  padding: 8px 8px 8px 0;
  border-top: 1px solid var(--line);
}
.nowrap {
  white-space: nowrap;
}
.hot {
  outline: 2px solid var(--ink, #272128);
  outline-offset: 1px;
}
.head {
  display: flex;
  gap: 16px;
  align-items: flex-start;
  flex-wrap: wrap;
}
.ava-big {
  width: 72px;
  height: 72px;
  border-radius: 50%;
  object-fit: cover;
  background: var(--surface-sunk);
  flex: 0 0 auto;
}
.who {
  flex: 1 1 260px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.name-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 18px;
}
.mono {
  font-variant-numeric: tabular-nums;
}
.bio {
  margin: 6px 0 0;
  white-space: pre-wrap;
}
.ban-box {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.ban-until {
  font-weight: 600;
}
.days {
  display: flex;
  align-items: center;
  gap: 6px;
}
.days input {
  width: 72px;
}
.small-note {
  font-size: 13px;
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 12px;
  margin-top: 12px;
}
.stat {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.stat-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--muted);
}
.stat-value {
  font-size: 28px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.consents {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.section {
  margin: 24px 0 12px;
  font-size: 18px;
}
.items {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  gap: 12px;
}
.item {
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow: hidden;
  background: var(--surface);
}
.shot {
  width: 100%;
  aspect-ratio: 3 / 4;
  object-fit: cover;
  display: block;
  background: var(--surface-sunk);
}
.item-body {
  padding: 8px 10px 10px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.item-title {
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
