<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import { ApiError } from '../api/client'
import { createPromoCode, listPromoCodes, revokePromoCode, type PromoCodeFilter } from '../api/promoCodes'
import { EmptyState, PageHeader, Pager, PROMO_SUBNAV, SubNav } from '../components/ui'
import { fmtDate, plural } from '../lib/format'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'
import type { AdminPromoCodeCreated, AdminPromoCodeRow, PromoCodeStatus } from '../types'

/**
 * D-151, владелец 24.09: промокоды на баллы. Создавать и отзывать может только владелец (бэк
 * отвечает 403 остальным) — приглашённым страница только для чтения, как бюджет кадров на
 * «Магазинах». Полный код приходит один раз, в ответе создания, и живёт только в ref этой
 * страницы: ни localStorage, ни store, ни консоль. Уход со страницы или следующий код — и его нет.
 */
const route = useRoute()
const router = useRouter()

const LIMIT = 50
const POINTS_MIN = 1
const POINTS_MAX = 20

const FILTERS: { v: PromoCodeFilter; l: string }[] = [
  { v: 'all', l: 'Все' },
  { v: 'active', l: 'Активные' },
  { v: 'redeemed', l: 'Погашенные' },
  { v: 'revoked', l: 'Отозванные' },
  { v: 'expired', l: 'Истёкшие' },
]
const STATUS_BADGE: Record<PromoCodeStatus, { l: string; cls: string }> = {
  active: { l: 'активен', cls: 'green' },
  redeemed: { l: 'погашен', cls: 'rose' },
  revoked: { l: 'отозван', cls: 'danger' },
  expired: { l: 'истёк', cls: 'grey' },
}

function filterFromQuery(v: unknown): PromoCodeFilter {
  const s = typeof v === 'string' ? v.toLowerCase() : ''
  return FILTERS.some((f) => f.v === s) ? (s as PromoCodeFilter) : 'all'
}

const status = ref<PromoCodeFilter>(filterFromQuery(route.query.status))
const page = ref(1)
const rows = ref<AdminPromoCodeRow[]>([])
const total = ref(0)
const todayEmitted = ref(0)
const dailyCap = ref(0)
const enabled = ref(true)
const loaded = ref(false)
const loading = ref(true)
const busyId = ref<number | null>(null)

const pages = computed(() => Math.max(1, Math.ceil(total.value / LIMIT)))
const hasNext = computed(() => page.value * LIMIT < total.value)

// Форма создания (только владелец).
const pointsDraft = ref<number | ''>(POINTS_MAX)
const creating = ref(false)
const created = ref<AdminPromoCodeCreated | null>(null)
const copied = ref(false)

const pointsValid = computed(() => {
  const n = pointsDraft.value
  return typeof n === 'number' && Number.isInteger(n) && n >= POINTS_MIN && n <= POINTS_MAX
})
const overCap = computed(
  () => pointsValid.value && dailyCap.value > 0 && todayEmitted.value + (pointsDraft.value as number) > dailyCap.value,
)

async function load(): Promise<void> {
  loading.value = true
  try {
    const out = await listPromoCodes({ status: status.value, page: page.value, limit: LIMIT })
    rows.value = out.items
    total.value = out.total
    todayEmitted.value = out.today_emitted
    dailyCap.value = out.daily_cap
    enabled.value = out.enabled
    loaded.value = true
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}

function setFilter(v: PromoCodeFilter): void {
  if (v === status.value) return
  status.value = v
  page.value = 1
  void router.replace({ query: v === 'all' ? {} : { status: v } })
  void load()
}
function goPage(p: number): void {
  page.value = Math.max(1, p)
  void load()
}
onMounted(load)
watch(
  () => route.query.status,
  (st) => {
    const next = filterFromQuery(st)
    if (next !== status.value) {
      status.value = next
      page.value = 1
      void load()
    }
  },
)

async function create(): Promise<void> {
  if (!pointsValid.value || creating.value) return
  // Прошлый код убираем ДО запроса: на экране не должно оказаться двух кодов сразу.
  created.value = null
  copied.value = false
  creating.value = true
  try {
    created.value = await createPromoCode(pointsDraft.value as number)
    toast.ok(`Код на ${plural(created.value.points, 'балл', 'балла', 'баллов')} создан`)
    page.value = 1
    void load()
  } catch (e) {
    toast.err(e)
  } finally {
    creating.value = false
  }
}

async function copyCode(): Promise<void> {
  if (!created.value) return
  try {
    await navigator.clipboard.writeText(created.value.code)
    copied.value = true
    toast.ok('Код скопирован')
  } catch {
    // Небезопасный контекст или запрет браузера: код выделяется целиком по клику (user-select: all).
    toast.warn('Не удалось скопировать. Выдели код и скопируй вручную.')
  }
}

function hideCode(): void {
  created.value = null
  copied.value = false
}

async function revoke(r: AdminPromoCodeRow): Promise<void> {
  const ok = window.confirm(
    `Отозвать код …${r.last4} на ${plural(r.points, 'балл', 'балла', 'баллов')}?\n\nПогасить его после этого будет нельзя.`,
  )
  if (!ok) return
  busyId.value = r.id
  try {
    const next = await revokePromoCode(r.id)
    toast.ok(`Код …${r.last4} отозван`)
    if (status.value !== 'all' && next.status !== status.value) {
      rows.value = rows.value.filter((x) => x.id !== r.id)
      total.value = Math.max(0, total.value - 1)
      if (!rows.value.length && total.value > 0) void load()
    } else {
      const i = rows.value.findIndex((x) => x.id === r.id)
      if (i >= 0) rows.value[i] = next
    }
  } catch (e) {
    toast.err(e)
    // 409: код успели погасить — подтянуть актуальный статус.
    if (e instanceof ApiError && e.status === 409) void load()
  } finally {
    busyId.value = null
  }
}
</script>

<template>
  <PageHeader title="Промокоды" subtitle="Одноразовые коды на баллы. Код гасится в приложении один раз.">
    <template #actions>
      <button class="btn small ghost" type="button" :disabled="loading" @click="load">Обновить</button>
    </template>
  </PageHeader>
  <SubNav :items="PROMO_SUBNAV" aria-label="Виды промокодов" class="promo-subnav" />

  <div v-if="loaded" class="status-line">
    <span class="num">
      Сегодня выдано <strong>{{ todayEmitted }}</strong> из {{ plural(dailyCap, 'балла', 'баллов', 'баллов') }}
    </span>
    <span v-if="!enabled" class="badge danger off">Выключено (PROMO_ENABLED)</span>
  </div>

  <!-- Создание — только владелец; бэк отвечает 403 остальным. -->
  <section v-if="auth.isSuperadmin" class="card create" aria-label="Новый промокод">
    <form class="create-form" @submit.prevent="create">
      <label class="fld">
        Баллы
        <input
          v-model.number="pointsDraft"
          type="number"
          inputmode="numeric"
          :min="POINTS_MIN"
          :max="POINTS_MAX"
          step="1"
          autocomplete="off"
        />
      </label>
      <button class="btn small" type="submit" :disabled="creating || !pointsValid">
        {{ creating ? 'Создаём…' : 'Создать код' }}
      </button>
      <span v-if="!pointsValid" class="small bad">От {{ POINTS_MIN }} до {{ POINTS_MAX }}, целое число</span>
      <span v-else-if="overCap" class="small warn">Больше дневного лимита: бэк, скорее всего, откажет</span>
    </form>

    <div v-if="created" class="reveal" role="status">
      <div class="reveal-head">
        <span class="small muted">Код на {{ plural(created.points, 'балл', 'балла', 'баллов') }}</span>
        <button class="btn small ghost" type="button" @click="hideCode">Скрыть</button>
      </div>
      <code class="code">{{ created.code }}</code>
      <div class="reveal-actions">
        <button class="btn small give" type="button" @click="copyCode">{{ copied ? 'Скопировано' : 'Скопировать' }}</button>
        <span v-if="created.expires_at" class="small muted">действует до {{ fmtDate(created.expires_at) }}</span>
      </div>
      <p class="reveal-warn">
        Код показан один раз. Сохрани его сейчас — потом будет видно только …{{ created.last4 }}
      </p>
    </div>
  </section>
  <p v-else class="small muted readonly">Создавать и отзывать коды может только владелец.</p>

  <div class="seg" role="group" aria-label="Статус кода">
    <button
      v-for="f in FILTERS"
      :key="f.v"
      type="button"
      :aria-pressed="status === f.v"
      :class="{ on: status === f.v }"
      :disabled="loading && status !== f.v"
      @click="setFilter(f.v)"
    >
      {{ f.l }}
    </button>
  </div>

  <div v-if="loading && !rows.length" class="row"><div class="spinner" /></div>
  <EmptyState v-else-if="!rows.length" :text="status === 'all' ? 'Кодов пока нет.' : 'Кодов с таким статусом нет.'" />
  <template v-else>
    <p class="muted count">{{ plural(total, 'код', 'кода', 'кодов') }}</p>
    <div class="table-wrap">
      <table class="table codes">
        <thead>
          <tr>
            <th>Код</th>
            <th>Баллы</th>
            <th>Статус</th>
            <th>Создан</th>
            <th>Срок до</th>
            <th>Погашен</th>
            <th v-if="auth.isSuperadmin" />
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id">
            <td class="mono">…{{ r.last4 }}</td>
            <td class="num">{{ r.points }}</td>
            <td>
              <span class="badge" :class="STATUS_BADGE[r.status]?.cls ?? 'grey'">{{ STATUS_BADGE[r.status]?.l ?? r.status }}</span>
              <div v-if="r.revoked_at" class="small muted">{{ fmtDate(r.revoked_at) }}</div>
            </td>
            <td>
              <div>{{ fmtDate(r.created_at) }}</div>
              <div v-if="r.created_by_name" class="small muted">{{ r.created_by_name }}</div>
            </td>
            <td>
              <span v-if="r.expires_at">{{ fmtDate(r.expires_at) }}</span>
              <span v-else class="muted">бессрочно</span>
            </td>
            <td>
              <template v-if="r.redeemed_at">
                <div>{{ fmtDate(r.redeemed_at) }}</div>
                <RouterLink v-if="r.redeemed_by_id != null" class="small" :to="`/users/${r.redeemed_by_id}`">
                  {{ r.redeemed_by_name || `#${r.redeemed_by_id}` }}
                </RouterLink>
                <div v-else-if="r.redeemed_by_name" class="small muted">{{ r.redeemed_by_name }}</div>
              </template>
              <span v-else class="muted">—</span>
            </td>
            <td v-if="auth.isSuperadmin">
              <button
                v-if="r.status === 'active'"
                class="btn small ghost"
                type="button"
                :disabled="busyId === r.id"
                @click="revoke(r)"
              >
                {{ busyId === r.id ? 'Отзываем…' : 'Отозвать' }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <Pager v-if="total > LIMIT" :page="page" :pages="pages" :has-next="hasNext" :disabled="loading" @change="goPage" />
  </template>
</template>

<style scoped>
.promo-subnav {
  margin-bottom: var(--s-4);
}
.status-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--s-3);
  margin-bottom: var(--s-4);
  font-size: var(--t-sm);
}
.off {
  font-size: var(--t-sm);
  padding: 6px 12px;
}
.create {
  margin-bottom: var(--s-5);
  display: grid;
  gap: var(--s-4);
}
.create-form {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: var(--s-3);
}
.create-form .fld {
  display: flex;
  flex-direction: column;
  gap: var(--s-1);
  font-size: var(--t-cap);
  font-weight: 600;
  color: var(--muted);
}
.create-form input {
  width: 96px;
  min-height: 34px;
  padding: 6px 10px;
}
.create-form .small {
  align-self: center;
}
.bad {
  color: var(--bad);
}
.warn {
  color: var(--warn);
}
.readonly {
  margin: 0 0 var(--s-4);
}
.reveal {
  display: grid;
  gap: var(--s-3);
  padding: var(--s-4);
  border-radius: var(--r-md);
  background: var(--surface-sunk);
  border: 1px solid var(--line);
}
.reveal-head,
.reveal-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--s-3);
}
.reveal-actions {
  justify-content: flex-start;
}
.code {
  font-family: ui-monospace, 'SF Mono', Menlo, Consolas, monospace;
  font-size: 1.75rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--ink);
  overflow-wrap: anywhere;
  user-select: all;
}
.reveal-warn {
  margin: 0;
  padding: 10px var(--s-3);
  border-radius: var(--r-sm);
  background: var(--warn-tint);
  color: var(--warn);
  font-size: var(--t-sm);
  font-weight: 600;
  line-height: 1.45;
}
/* Сегментный переключатель как на входе: кнопки-состояния (aria-pressed), не вкладки. */
.seg {
  display: inline-flex;
  flex-wrap: wrap;
  gap: var(--s-1);
  padding: var(--s-1);
  background: var(--surface-sunk);
  border-radius: var(--r-md);
  max-width: 100%;
}
.seg button {
  min-height: 34px;
  padding: 0 var(--s-3);
  border: none;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
  font-size: var(--t-sm);
  font-weight: 600;
  transition:
    background var(--dur-1) var(--ease-out),
    color var(--dur-1) var(--ease-out);
}
.seg button.on {
  background: var(--surface);
  color: var(--ink);
  box-shadow: 0 1px 2px rgba(44, 42, 38, 0.08);
}
@media (prefers-reduced-motion: reduce) {
  .seg button {
    transition: none;
  }
}
.count {
  font-size: var(--t-sm);
  margin: var(--s-3) 0;
}
.table-wrap {
  overflow-x: auto;
  margin-bottom: var(--s-4);
}
.codes td {
  vertical-align: top;
}
.mono {
  font-family: ui-monospace, 'SF Mono', Menlo, Consolas, monospace;
  letter-spacing: 0.04em;
}
.small {
  font-size: var(--t-cap);
}
</style>
