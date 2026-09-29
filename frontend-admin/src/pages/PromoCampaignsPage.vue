<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import {
  createPromoCampaign,
  listPromoCampaignRedemptions,
  listPromoCampaigns,
  revealPromoCampaignCode,
  revokePromoCampaign,
  type PromoCampaignFilter,
} from '../api/promoCampaigns'
import { EmptyState, PageHeader, Pager, PROMO_SUBNAV, SubNav } from '../components/ui'
import { fmtDate, int, plural } from '../lib/format'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'
import type {
  AdminPromoCampaignCreated,
  AdminPromoCampaignRedemption,
  AdminPromoCampaignRow,
  PromoCampaignStatus,
} from '../types'

/**
 * D-166, владелец 29.09: промокоды для листовок. Один код на многих, каждый человек гасит его один
 * раз. Всё только владелец (бэк отвечает 403 остальным). Полный код приходит в ответе создания и
 * по кнопке «Показать код»; каждый показ бэк пишет в журнал, поэтому код не подгружается заранее и
 * живёт только в ref этой страницы — ни localStorage, ни store.
 */
const route = useRoute()
const router = useRouter()

const LIMIT = 50
const REDEMPTIONS_LIMIT = 20
// Границы — те же, что у бэка (schemas/promo.py, CHECK в БД); номинал — `PROMO_CODE_MAX_POINTS`.
const POINTS_MAX = 20
const DAYS_MAX = 365
const TOTAL_MAX = 1000
const DAILY_DEFAULT = 30

const FILTERS: { v: PromoCampaignFilter; l: string }[] = [
  { v: 'all', l: 'Все' },
  { v: 'active', l: 'Активные' },
  { v: 'exhausted', l: 'Исчерпанные' },
  { v: 'expired', l: 'Истёкшие' },
  { v: 'revoked', l: 'Отозванные' },
]
const STATUS_BADGE: Record<PromoCampaignStatus, { l: string; cls: string }> = {
  active: { l: 'активен', cls: 'green' },
  exhausted: { l: 'исчерпан', cls: 'rose' },
  expired: { l: 'истёк', cls: 'grey' },
  revoked: { l: 'отозван', cls: 'danger' },
}

function filterFromQuery(v: unknown): PromoCampaignFilter {
  const s = typeof v === 'string' ? v.toLowerCase() : ''
  return FILTERS.some((f) => f.v === s) ? (s as PromoCampaignFilter) : 'all'
}

const status = ref<PromoCampaignFilter>(filterFromQuery(route.query.status))
const page = ref(1)
const rows = ref<AdminPromoCampaignRow[]>([])
const total = ref(0)
const todayEmitted = ref(0)
const dailyCap = ref(0)
const enabled = ref(true)
const loaded = ref(false)
const loading = ref(false)
const busyId = ref<number | null>(null)

const pages = computed(() => Math.max(1, Math.ceil(total.value / LIMIT)))
const hasNext = computed(() => page.value * LIMIT < total.value)

// ---- выпуск ----------------------------------------------------------------------------------

const labelDraft = ref('')
const pointsDraft = ref<number | ''>(POINTS_MAX)
const daysDraft = ref<number | ''>(90)
const totalDraft = ref<number | ''>(500)
const dailyDraft = ref<number | ''>(DAILY_DEFAULT)
// Пока «в сутки» не трогали руками, оно идёт за «всего»: 30, но не больше потолка кода.
const dailyTouched = ref(false)
watch(totalDraft, (t) => {
  if (!dailyTouched.value && typeof t === 'number' && t >= 1) dailyDraft.value = Math.min(DAILY_DEFAULT, t)
})

function intIn(v: number | '', min: number, max: number): v is number {
  return typeof v === 'number' && Number.isInteger(v) && v >= min && v <= max
}

// Название пустым быть не может, но подсказывать это не нужно: поле с примером и так видно.
const labelOk = computed(() => {
  const label = labelDraft.value.trim()
  return label.length >= 1 && label.length <= 80
})
const numbersError = computed<string | null>(() => {
  if (!intIn(pointsDraft.value, 1, POINTS_MAX)) return `Баллы: целое от 1 до ${POINTS_MAX}`
  if (!intIn(daysDraft.value, 1, DAYS_MAX)) return `Срок: от 1 до ${DAYS_MAX} дней`
  if (!intIn(totalDraft.value, 1, TOTAL_MAX)) return `Погашений всего: от 1 до ${int(TOTAL_MAX)}`
  if (!intIn(dailyDraft.value, 1, totalDraft.value)) return 'В сутки: от 1 и не больше, чем всего'
  return null
})
const formError = computed(() => !labelOk.value || numbersError.value !== null)
const budget = computed(() => {
  if (numbersError.value) return null
  const p = pointsDraft.value as number
  return { all: p * (totalDraft.value as number), day: p * (dailyDraft.value as number) }
})

const creating = ref(false)
const created = ref<AdminPromoCampaignCreated | null>(null)
const createdCopied = ref(false)

async function create(): Promise<void> {
  if (formError.value || creating.value) return
  created.value = null
  createdCopied.value = false
  creating.value = true
  try {
    created.value = await createPromoCampaign({
      label: labelDraft.value.trim(),
      points: pointsDraft.value as number,
      expires_in_days: daysDraft.value as number,
      max_redemptions: totalDraft.value as number,
      daily_max_redemptions: dailyDraft.value as number,
    })
    toast.ok(`Код «${created.value.label}» выпущен`)
    labelDraft.value = ''
    page.value = 1
    void load()
  } catch (e) {
    toast.err(e)
  } finally {
    creating.value = false
  }
}

async function copy(text: string, onDone: () => void): Promise<void> {
  try {
    await navigator.clipboard.writeText(text)
    onDone()
    toast.ok('Код скопирован')
  } catch {
    // Небезопасный контекст или запрет браузера: код выделяется целиком по клику (user-select: all).
    toast.warn('Не удалось скопировать. Выдели код и скопируй вручную.')
  }
}

// ---- список ----------------------------------------------------------------------------------

async function load(): Promise<void> {
  loading.value = true
  try {
    const out = await listPromoCampaigns({ status: status.value, page: page.value, limit: LIMIT })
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

function setFilter(v: PromoCampaignFilter): void {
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
onMounted(() => {
  if (auth.isSuperadmin) void load()
})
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

function share(r: AdminPromoCampaignRow): number {
  return r.max_redemptions > 0 ? Math.min(1, r.redemptions_count / r.max_redemptions) : 0
}

function replaceRow(next: AdminPromoCampaignRow): void {
  if (status.value !== 'all' && next.status !== status.value) {
    rows.value = rows.value.filter((x) => x.id !== next.id)
    total.value = Math.max(0, total.value - 1)
    if (!rows.value.length && total.value > 0) void load()
    return
  }
  const i = rows.value.findIndex((x) => x.id === next.id)
  if (i >= 0) rows.value[i] = next
}

// ---- строка: код, погасившие, отзыв ----------------------------------------------------------

const codes = ref<Record<number, string>>({})
const revealing = ref<number | null>(null)
const copiedId = ref<number | null>(null)

async function reveal(r: AdminPromoCampaignRow): Promise<void> {
  if (revealing.value !== null) return
  revealing.value = r.id
  try {
    const out = await revealPromoCampaignCode(r.id)
    codes.value = { ...codes.value, [r.id]: out.code }
  } catch (e) {
    toast.err(e)
  } finally {
    revealing.value = null
  }
}
function hideCode(id: number): void {
  const next = { ...codes.value }
  delete next[id]
  codes.value = next
  if (copiedId.value === id) copiedId.value = null
}

interface RedemptionsState {
  items: AdminPromoCampaignRedemption[]
  total: number
  page: number
  loading: boolean
}
const redemptions = ref<Record<number, RedemptionsState>>({})

async function loadRedemptions(id: number, nextPage: number): Promise<void> {
  const prev = redemptions.value[id]
  redemptions.value = {
    ...redemptions.value,
    [id]: { items: prev?.items ?? [], total: prev?.total ?? 0, page: prev?.page ?? 0, loading: true },
  }
  try {
    const out = await listPromoCampaignRedemptions(id, { page: nextPage, limit: REDEMPTIONS_LIMIT })
    const items = nextPage === 1 ? out.items : [...(prev?.items ?? []), ...out.items]
    redemptions.value = { ...redemptions.value, [id]: { items, total: out.total, page: nextPage, loading: false } }
  } catch (e) {
    toast.err(e)
    const next = { ...redemptions.value }
    if (prev && prev.page > 0) next[id] = { ...prev, loading: false }
    else delete next[id]
    redemptions.value = next
  }
}
function toggleRedemptions(r: AdminPromoCampaignRow): void {
  if (redemptions.value[r.id]) {
    const next = { ...redemptions.value }
    delete next[r.id]
    redemptions.value = next
    return
  }
  void loadRedemptions(r.id, 1)
}

async function revoke(r: AdminPromoCampaignRow): Promise<void> {
  const ok = window.confirm(
    `Отозвать код «${r.label}» (…${r.last4})?\n\nНовые погашения прекратятся. Баллы у тех, кто уже погасил, останутся.`,
  )
  if (!ok) return
  busyId.value = r.id
  try {
    const next = await revokePromoCampaign(r.id)
    toast.ok(`Код «${r.label}» отозван`)
    replaceRow(next)
  } catch (e) {
    toast.err(e)
  } finally {
    busyId.value = null
  }
}
</script>

<template>
  <PageHeader title="Промокоды" subtitle="Коды для листовок: один код на многих, каждый человек гасит его один раз.">
    <template #actions>
      <button v-if="auth.isSuperadmin" class="btn small ghost" type="button" :disabled="loading" @click="load">
        Обновить
      </button>
    </template>
  </PageHeader>
  <SubNav :items="PROMO_SUBNAV" aria-label="Виды промокодов" class="promo-subnav" />

  <p v-if="!auth.isSuperadmin" class="small muted readonly">Коды для листовок видит и выпускает только владелец.</p>
  <template v-else>
    <div v-if="loaded" class="status-line">
      <span class="num">
        Сегодня по листовкам выдано <strong>{{ int(todayEmitted) }}</strong> из
        {{ plural(dailyCap, 'балла', 'баллов', 'баллов') }}
      </span>
      <span v-if="!enabled" class="badge danger off">Выключено (PROMO_ENABLED)</span>
    </div>

    <section class="card create" aria-label="Новый код для листовок">
      <form class="create-form" novalidate @submit.prevent="create">
        <label class="fld fld-label">
          Название
          <input
            v-model="labelDraft"
            type="text"
            maxlength="80"
            autocomplete="off"
            placeholder="Листовки, Казань, октябрь"
          />
        </label>
        <label class="fld">
          Баллы
          <input v-model.number="pointsDraft" type="number" inputmode="numeric" min="1" :max="POINTS_MAX" step="1" />
        </label>
        <label class="fld">
          Действует, дней
          <input v-model.number="daysDraft" type="number" inputmode="numeric" min="1" :max="DAYS_MAX" step="1" />
        </label>
        <label class="fld">
          Погашений всего
          <input v-model.number="totalDraft" type="number" inputmode="numeric" min="1" :max="TOTAL_MAX" step="1" />
        </label>
        <label class="fld">
          В сутки
          <input
            v-model.number="dailyDraft"
            type="number"
            inputmode="numeric"
            min="1"
            :max="typeof totalDraft === 'number' ? totalDraft : TOTAL_MAX"
            step="1"
            @input="dailyTouched = true"
          />
        </label>
        <button class="btn small" type="submit" :disabled="creating || formError">
          {{ creating ? 'Выпускаем…' : 'Выпустить код' }}
        </button>
      </form>
      <p v-if="numbersError" class="small bad" role="alert">{{ numbersError }}</p>
      <p v-else-if="budget" class="small muted budget">
        Код выдаст не больше {{ plural(budget.all, 'балла', 'баллов', 'баллов') }} за всё время и
        {{ plural(budget.day, 'балла', 'баллов', 'баллов') }} в сутки. Все листовки вместе — до
        {{ plural(dailyCap, 'балла', 'баллов', 'баллов') }} в сутки.
      </p>

      <div v-if="created" class="reveal" role="status">
        <div class="reveal-head">
          <span class="small muted">
            «{{ created.label }}» · {{ plural(created.points, 'балл', 'балла', 'баллов') }} · до
            {{ plural(created.max_redemptions, 'погашения', 'погашений', 'погашений') }}
          </span>
          <button class="btn small ghost" type="button" @click="created = null">Скрыть</button>
        </div>
        <code class="code">{{ created.code }}</code>
        <div class="reveal-actions">
          <button class="btn small give" type="button" @click="copy(created.code, () => (createdCopied = true))">
            {{ createdCopied ? 'Скопировано' : 'Скопировать' }}
          </button>
          <span class="small muted">действует до {{ fmtDate(created.expires_at) }}</span>
        </div>
        <p class="reveal-note">
          Код можно открыть снова кнопкой «Показать код» в списке. Каждый показ записывается в журнал.
        </p>
      </div>
    </section>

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
    <EmptyState
      v-else-if="loaded && !rows.length"
      :text="status === 'all' ? 'Кодов для листовок пока нет. Выпусти первый формой выше.' : 'Кодов с таким статусом нет.'"
    />
    <template v-else-if="rows.length">
      <p class="muted count">{{ plural(total, 'код', 'кода', 'кодов') }}</p>
      <div class="table-wrap">
        <table class="table campaigns">
          <thead>
            <tr>
              <th>Кампания</th>
              <th>Баллы</th>
              <th>Погашено</th>
              <th>Сегодня</th>
              <th>Выдано</th>
              <th>Статус</th>
              <th>Срок до</th>
              <th><span class="sr-only">Действия</span></th>
            </tr>
          </thead>
          <tbody>
            <template v-for="r in rows" :key="r.id">
              <tr>
                <td class="campaign">
                  <div class="label">{{ r.label }}</div>
                  <div class="small muted">
                    <span class="mono">…{{ r.last4 }}</span>
                    · {{ fmtDate(r.created_at) }}<template v-if="r.created_by_name">, {{ r.created_by_name }}</template>
                  </div>
                </td>
                <td class="num">{{ r.points }}</td>
                <td class="num">
                  <div>{{ int(r.redemptions_count) }} из {{ int(r.max_redemptions) }}</div>
                  <div
                    class="meter"
                    :class="{ hot: share(r) >= 0.9 }"
                    role="progressbar"
                    :aria-valuenow="r.redemptions_count"
                    aria-valuemin="0"
                    :aria-valuemax="r.max_redemptions"
                    :aria-label="`Погашено ${r.redemptions_count} из ${r.max_redemptions}`"
                  >
                    <span :style="{ transform: `scaleX(${share(r)})` }" />
                  </div>
                </td>
                <td class="num" :class="{ full: r.today_redemptions >= r.daily_max_redemptions }">
                  {{ int(r.today_redemptions) }} из {{ int(r.daily_max_redemptions) }}
                </td>
                <td class="num">{{ int(r.emitted_points) }}</td>
                <td>
                  <span class="badge" :class="STATUS_BADGE[r.status]?.cls ?? 'grey'">
                    {{ STATUS_BADGE[r.status]?.l ?? r.status }}
                  </span>
                  <div v-if="r.revoked_at" class="small muted">{{ fmtDate(r.revoked_at) }}</div>
                </td>
                <td>{{ fmtDate(r.expires_at) }}</td>
                <td>
                  <div class="actions">
                    <button
                      class="btn small ghost"
                      type="button"
                      :disabled="revealing === r.id"
                      :aria-expanded="!!codes[r.id]"
                      @click="codes[r.id] ? hideCode(r.id) : reveal(r)"
                    >
                      {{ codes[r.id] ? 'Скрыть код' : revealing === r.id ? 'Открываем…' : 'Показать код' }}
                    </button>
                    <button
                      class="btn small ghost"
                      type="button"
                      :disabled="r.redemptions_count === 0"
                      :aria-expanded="!!redemptions[r.id]"
                      @click="toggleRedemptions(r)"
                    >
                      Погасившие
                    </button>
                    <button
                      v-if="r.status === 'active' || r.status === 'exhausted'"
                      class="btn small ghost"
                      type="button"
                      :disabled="busyId === r.id"
                      @click="revoke(r)"
                    >
                      {{ busyId === r.id ? 'Отзываем…' : 'Отозвать' }}
                    </button>
                  </div>
                </td>
              </tr>
              <tr v-if="codes[r.id] || redemptions[r.id]" class="detail">
                <td colspan="8">
                  <div v-if="codes[r.id]" class="row-code">
                    <code class="code small-code">{{ codes[r.id] }}</code>
                    <button
                      class="btn small give"
                      type="button"
                      @click="copy(codes[r.id]!, () => (copiedId = r.id))"
                    >
                      {{ copiedId === r.id ? 'Скопировано' : 'Скопировать' }}
                    </button>
                  </div>
                  <div v-if="redemptions[r.id]" class="redemptions">
                    <p class="small muted">
                      {{ plural(redemptions[r.id]!.total, 'человек погасил', 'человека погасили', 'человек погасили') }}
                    </p>
                    <ul v-if="redemptions[r.id]!.items.length" class="red-list">
                      <li v-for="(x, i) in redemptions[r.id]!.items" :key="`${x.user_id ?? 'x'}-${i}`">
                        <RouterLink v-if="x.user_id != null" :to="`/users/${x.user_id}`">
                          {{ x.user_name || `#${x.user_id}` }}
                        </RouterLink>
                        <span v-else class="muted">учётка удалена</span>
                        <span class="small muted">{{ fmtDate(x.created_at) }} · +{{ x.points }}</span>
                      </li>
                    </ul>
                    <div v-if="redemptions[r.id]!.loading" class="row"><div class="spinner" /></div>
                    <button
                      v-else-if="redemptions[r.id]!.items.length < redemptions[r.id]!.total"
                      class="btn small ghost"
                      type="button"
                      @click="loadRedemptions(r.id, redemptions[r.id]!.page + 1)"
                    >
                      Показать ещё
                    </button>
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
      <Pager v-if="total > LIMIT" :page="page" :pages="pages" :has-next="hasNext" :disabled="loading" @change="goPage" />
    </template>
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
.readonly {
  margin: 0 0 var(--s-4);
}
.create {
  margin-bottom: var(--s-5);
  display: grid;
  gap: var(--s-3);
}
.create-form {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: var(--s-3);
}
.fld {
  display: flex;
  flex-direction: column;
  gap: var(--s-1);
  font-size: var(--t-cap);
  font-weight: 600;
  color: var(--muted);
}
.fld input {
  width: 112px;
  min-height: 34px;
  padding: 6px 10px;
}
.fld-label {
  flex: 1 1 240px;
}
.fld-label input {
  width: 100%;
}
.budget,
.bad {
  margin: 0;
}
.bad {
  color: var(--bad);
}
.small {
  font-size: var(--t-cap);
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
.reveal-note {
  margin: 0;
  font-size: var(--t-sm);
  color: var(--muted);
  line-height: 1.45;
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
.small-code {
  font-size: 1.25rem;
}
/* Сегментный переключатель как на соседней вкладке: кнопки-состояния (aria-pressed), не вкладки. */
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
.count {
  font-size: var(--t-sm);
  margin: var(--s-3) 0;
}
.table-wrap {
  overflow-x: auto;
  margin-bottom: var(--s-4);
}
.campaigns td {
  vertical-align: top;
}
.campaign {
  min-width: 200px;
}
.label {
  font-weight: 600;
  color: var(--ink);
  overflow-wrap: anywhere;
}
.mono {
  font-family: ui-monospace, 'SF Mono', Menlo, Consolas, monospace;
  letter-spacing: 0.04em;
}
.num {
  white-space: nowrap;
}
.full {
  color: var(--warn);
  font-weight: 600;
}
/* Доля погашений: полоса масштабом, а не шириной — без перекладки строки. */
.meter {
  margin-top: 6px;
  width: 96px;
  height: 4px;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
  overflow: hidden;
}
.meter span {
  display: block;
  height: 100%;
  background: var(--accent);
  transform-origin: left center;
  transition: transform var(--dur-2) var(--ease-out);
}
.meter.hot span {
  background: var(--warn);
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--s-2);
  justify-content: flex-end;
  min-width: 220px;
}
.detail td {
  background: var(--surface-sunk);
}
.table tbody tr.detail:hover {
  background: transparent;
}
.row-code {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--s-3);
}
.row-code + .redemptions {
  margin-top: var(--s-4);
}
.redemptions p {
  margin: 0 0 var(--s-2);
}
.red-list {
  list-style: none;
  margin: 0 0 var(--s-3);
  padding: 0;
  display: grid;
  gap: var(--s-2);
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
}
.red-list li {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
@media (prefers-reduced-motion: reduce) {
  .seg button,
  .meter span {
    transition: none;
  }
}
</style>
