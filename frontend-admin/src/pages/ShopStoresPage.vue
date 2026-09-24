<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'

import { ApiError } from '../api/client'
import { getCities } from '../api/events'
import {
  getShopFrames,
  listShopStores,
  patchShopStore,
  putShopFramesBudget,
  shopMediaBackfill,
  syncShopStore,
} from '../api/shop'
import { PageHeader, SubNav } from '../components/ui'
import { shopSubnav } from '../components/ui/shopNav'
import { fmtDate, plural } from '../lib/format'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'
import type {
  AdminShopFramesOut,
  AdminShopMediaBackfill,
  AdminShopStorePatch,
  AdminShopStoreRow,
  ShopNetwork,
  ShopPlacement,
} from '../types'

/**
 * D-0.36, 08-ui-final §3: список коннекторов со статусом (включён / выключен в CRM / выключен
 * env / не снимался), последнее снятие с раскрывашкой статистики, счётчики карточек по
 * статусам, города присутствия чипами (D-0.28), «Снять фид сейчас» и переключатель.
 *
 * Строки идут по реестру коннекторов, а не по базе: магазин, который ни разу не снимался,
 * тоже виден — с подсказкой, что править его пока нечего (бэк ответит 409), только снять.
 */
const rows = ref<AdminShopStoreRow[]>([])

/** D-0.46, владелец 23.09: «в админке поставлю 10 баксов в сутки — и максимум в сутки
 *  прогонится кадров на 10 баксов, и так каждый день, пока есть что прогонять». Бюджет живёт в
 *  базе (`money_settings`), а не в env: цифра принадлежит владельцу и не должна требовать
 *  деплоя. Пустое поле = не задан (прогон под env-флагом и потолком позиций), 0 = остановить. */
const frames = ref<AdminShopFramesOut | null>(null)
const framesDraft = ref('')
const framesSaving = ref(false)
function framesValue(): number | null {
  const raw = framesDraft.value.replace(/\s/g, '').replace(',', '.')
  if (raw === '') return null
  const v = Number(raw)
  return Number.isFinite(v) && v >= 0 ? v : Number.NaN
}
const framesDirty = computed(() => {
  const cur = frames.value?.budget_usd
  return (cur == null ? '' : String(cur)) !== framesDraft.value.replace(/\s/g, '').replace(',', '.')
})
const framesHint = computed(() => {
  const f = frames.value
  if (!f) return ''
  const usd = (v: number) => `$${v.toLocaleString('en-US', { maximumFractionDigits: 2 })}`
  const parts: string[] = []
  if (f.budget_usd == null) {
    parts.push(f.env_enabled ? 'бюджет не задан: работает потолок позиций из env' : 'выключено: бюджет не задан')
  } else if (f.budget_usd === 0) {
    parts.push('остановлено: бюджет 0')
  } else {
    parts.push(`сегодня потрачено ${usd(f.spent_today_usd)} из ${usd(f.budget_usd)}`)
    parts.push(`≈ ${Math.floor(f.budget_usd / f.position_usd).toLocaleString('ru-RU')} позиций в сутки`)
  }
  if (f.in_flight_positions) parts.push(`в полёте ${f.in_flight_positions.toLocaleString('ru-RU')}`)
  parts.push(`без порядка ${f.pending_positions.toLocaleString('ru-RU')} позиций`)
  return parts.join(' · ')
})
async function loadFrames(): Promise<void> {
  try {
    frames.value = await getShopFrames()
    framesDraft.value = frames.value.budget_usd == null ? '' : String(frames.value.budget_usd)
  } catch (e) {
    toast.err(e)
  }
}
async function saveFramesBudget(): Promise<void> {
  const v = framesValue()
  if (Number.isNaN(v)) {
    toast.err(new Error('Бюджет: число долларов в сутки, 0 чтобы остановить, пусто чтобы снять'))
    return
  }
  framesSaving.value = true
  try {
    frames.value = await putShopFramesBudget(v)
    framesDraft.value = frames.value.budget_usd == null ? '' : String(frames.value.budget_usd)
    toast.ok(
      v == null
        ? 'Бюджет снят: прогон кадров живёт по env-флагу'
        : v === 0
          ? 'Прогон кадров остановлен'
          : `Бюджет ${v} $ в сутки сохранён: прогон идёт каждый день, пока есть что прогонять`,
    )
  } catch (e) {
    toast.err(e)
  } finally {
    framesSaving.value = false
  }
}
const cities = ref<string[]>([])
const loading = ref(true)
const busy = reactive<Record<string, boolean>>({})
const expanded = reactive<Record<string, boolean>>({})
const cityPick = reactive<Record<string, string>>({})

const NETWORK: Record<ShopNetwork, string> = { ADMITAD: 'Admitad', GDESLON: 'GdeSlon' }
const PLACEMENT: { v: ShopPlacement; l: string; patch: AdminShopStorePatch['placement'] }[] = [
  { v: 'MAIN', l: 'Shop', patch: 'main' },
  { v: 'KIDS', l: 'Kids', patch: 'kids' },
  { v: 'BOTH', l: 'Shop и Kids', patch: 'both' },
]
// Ключи `SyncStats.as_json()` с подписями. Остальное (`excluded_by_reason`, `unmapped_nodes`,
// `error`) рисуется отдельно ниже.
const STAT_FIELDS: { k: string; l: string }[] = [
  { k: 'offers_total', l: 'офферов в фиде' },
  { k: 'products_total', l: 'карточек после склейки' },
  { k: 'created', l: 'новых' },
  { k: 'updated', l: 'обновлено' },
  { k: 'unchanged', l: 'без изменений' },
  { k: 'missing', l: 'не было в фиде' },
  { k: 'duplicates', l: 'дублей' },
  { k: 'duration_ms', l: 'мс' },
]

const pendingTotal = computed(() => rows.value.reduce((n, r) => n + r.pending_nodes, 0))
const subnav = computed(() => shopSubnav(pendingTotal.value))

type StatusView = { label: string; cls: string }
function statusOf(r: AdminShopStoreRow): StatusView {
  if (r.env_disabled) return { label: 'выключен env', cls: 'danger' }
  if (r.enabled === null) return { label: 'не снимался', cls: 'grey' }
  if (!r.enabled) return { label: 'выключен в CRM', cls: 'warn' }
  return { label: 'включён', cls: 'green' }
}
function placementLabel(v: ShopPlacement): string {
  return PLACEMENT.find((p) => p.v === v)?.l ?? v
}
function statError(r: AdminShopStoreRow): string | null {
  const e = r.last_sync_stats?.error
  return typeof e === 'string' && e ? e : null
}
function statNum(r: AdminShopStoreRow, k: string): string {
  const v = r.last_sync_stats?.[k]
  return typeof v === 'number' ? v.toLocaleString('ru-RU') : '—'
}
function excluded(r: AdminShopStoreRow): [string, number][] {
  const v = r.last_sync_stats?.excluded_by_reason
  if (!v || typeof v !== 'object') return []
  return Object.entries(v as Record<string, unknown>)
    .filter((e): e is [string, number] => typeof e[1] === 'number')
    .sort((a, b) => b[1] - a[1])
}
type UnmappedNode = { external_category_id: string; external_path: string | null; products: number; examples: string[] }
function unmappedNodes(r: AdminShopStoreRow): UnmappedNode[] {
  const v = r.last_sync_stats?.unmapped_nodes
  return Array.isArray(v) ? (v as UnmappedNode[]) : []
}
function freeCities(r: AdminShopStoreRow): string[] {
  const has = new Set(r.cities)
  return cities.value.filter((c) => !has.has(c))
}

async function load(): Promise<void> {
  loading.value = true
  try {
    const [stores, cityList] = await Promise.all([
      listShopStores(),
      cities.value.length ? Promise.resolve(cities.value) : getCities().catch(() => [] as string[]),
    ])
    rows.value = stores
    cities.value = cityList
    syncPolling()
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(() => {
  void load()
  void loadFrames()
})

function replace(row: AdminShopStoreRow): void {
  const i = rows.value.findIndex((r) => r.connector_key === row.connector_key)
  if (i >= 0) rows.value[i] = row
  syncPolling()
}

async function patch(r: AdminShopStoreRow, data: AdminShopStorePatch, okText: string): Promise<boolean> {
  busy[r.connector_key] = true
  try {
    replace(await patchShopStore(r.connector_key, data))
    toast.ok(okText)
    return true
  } catch (e) {
    toast.err(e)
    // 409 = снимок устарел (env-выключатель, строка ещё не создана снятием): перечитываем,
    // чтобы переключатель не висел в положении, которого на бэке нет.
    if (e instanceof ApiError && e.status === 409) await load()
    return false
  } finally {
    busy[r.connector_key] = false
  }
}

async function toggle(r: AdminShopStoreRow, ev: Event): Promise<void> {
  const input = ev.target as HTMLInputElement
  const next = input.checked
  const ok = await patch(
    r,
    { enabled: next },
    next
      ? 'Магазин включён: карточки со смапленной категорией вернулись в ленту'
      : 'Магазин выключен: все его карточки скрыты',
  )
  // Отказ бэка: Vue не тронет DOM, если привязанное значение не менялось, а чекбокс уже
  // щёлкнут рукой — возвращаем его к тому, что на самом деле в базе.
  if (!ok) input.checked = r.enabled === true
}

async function changePlacement(r: AdminShopStoreRow, ev: Event): Promise<void> {
  const select = ev.target as HTMLSelectElement
  const v = select.value as ShopPlacement
  const p = PLACEMENT.find((x) => x.v === v)
  if (!p || v === r.placement) return
  const ok = await patch(r, { placement: p.patch }, `Размещение: ${p.l}`)
  if (!ok) select.value = r.placement
}

function addCity(r: AdminShopStoreRow): void {
  const c = cityPick[r.connector_key]
  if (!c || r.cities.includes(c)) return
  cityPick[r.connector_key] = ''
  void patch(r, { cities: [...r.cities, c] }, `Город добавлен: ${c}`)
}

function removeCity(r: AdminShopStoreRow, c: string): void {
  void patch(r, { cities: r.cities.filter((x) => x !== c) }, `Город убран: ${c}`)
}

async function sync(r: AdminShopStoreRow): Promise<void> {
  busy[r.connector_key] = true
  try {
    await syncShopStore(r.connector_key)
    toast.ok('Снятие поставлено в очередь. Результат появится в «Последнее снятие» через несколько минут.')
  } catch (e) {
    toast.err(e)
  } finally {
    busy[r.connector_key] = false
  }
}

function countsTitle(r: AdminShopStoreRow): string {
  const c = r.counts
  return `в ленте ${c.active} · без категории ${c.unmapped} · скрыто ${c.hidden} · распродано ${c.sold_out}`
}

/** D-0.46: «кадры 37 / 379» — сколько карточек с галереей уже получили порядок кадров от
 *  нейронки. Ноль из нуля (магазин без галерей или без снятия) — строки нет. */
function framesLine(r: AdminShopStoreRow): string | null {
  const c = r.counts
  if (!c.frames_eligible) return null
  return `кадры ${c.frames_analyzed} / ${c.frames_eligible}`
}

// ── D-0.48: выпуск магазина в ленту и прогон «обработать все фото» ───────────────────────────

/** Состояние прогона; `null` — ни разу не запускали. */
function job(r: AdminShopStoreRow): AdminShopMediaBackfill | null {
  return r.media_backfill ?? null
}
function jobStatus(r: AdminShopStoreRow): 'idle' | 'running' | 'paused' | 'done' {
  return job(r)?.status ?? 'idle'
}
/** Кадры: «1 041 / 7 402» с процентом. Кадров нет вовсе — строки нет (магазин без фото или без
 *  снятия), иначе «0 / 0» читалось бы как незавершённая работа. */
function mediaLine(r: AdminShopStoreRow): string | null {
  const c = r.counts
  if (!c.media_total) return null
  const pct = Math.floor((c.media_done / c.media_total) * 100)
  return `${c.media_done.toLocaleString('ru-RU')} / ${c.media_total.toLocaleString('ru-RU')} · ${pct}%`
}
function mediaPct(r: AdminShopStoreRow): number {
  const c = r.counts
  return c.media_total ? Math.min(100, Math.round((c.media_done / c.media_total) * 100)) : 0
}
/** Подпись под прогрессом: что происходит прямо сейчас. */
function mediaHint(r: AdminShopStoreRow): string {
  const c = r.counts
  const st = jobStatus(r)
  // Кадры, которые не скачались после трёх попыток (`shop_sync_service.MEDIA_DEAD_AFTER`): в
  // «осталось» они входят, но 100 % без них не будет — мёртвая ссылка в фиде магазина. Снятие
  // их больше не гоняет; повторный «Обработать все фото» даёт им ещё одну попытку.
  const dead = c.media_dead
    ? ` · ${c.media_dead.toLocaleString('ru-RU')} кадров не скачались после 3 попыток`
    : ''
  if (st === 'running') return `обрабатываем · осталось ${c.media_pending.toLocaleString('ru-RU')} карточек${dead}`
  if (st === 'paused') return `на паузе · осталось ${c.media_pending.toLocaleString('ru-RU')} карточек${dead}`
  // Снятие фида готовит только первые кадры карточки (`FEED_PREFETCH_FRAMES` = 3, их видно в
  // ленте), остальные — только прогоном. Прежняя подпись «N карточек без обработанных кадров»
  // читалась как «у N карточек нет ни одного кадра», и прогресс ~50 % после снятия выглядел
  // зависшим (owner 2026-09-24, Finn Flare на 48 %).
  if (c.media_pending)
    return `снятие фида готовит первые 3 кадра карточки · у ${c.media_pending.toLocaleString('ru-RU')} карточек остальные ждут «Обработать все фото»${dead}`
  return 'все кадры обработаны'
}

async function runBackfill(r: AdminShopStoreRow, action: 'start' | 'stop' | 'resume'): Promise<void> {
  busy[r.connector_key] = true
  try {
    replace(await shopMediaBackfill(r.connector_key, action))
    toast.ok(
      action === 'start'
        ? 'Обработка запущена: кадры уезжают в очередь порциями, прогресс обновляется сам'
        : action === 'stop'
          ? 'Обработка остановлена. Задания, которые уже в очереди, доработают'
          : 'Обработка продолжена с того же места',
    )
  } catch (e) {
    toast.err(e)
    if (e instanceof ApiError && e.status === 409) await load()
  } finally {
    busy[r.connector_key] = false
  }
}

/** D-0.48: галку снять нельзя, поэтому перед выпуском спрашиваем — и показываем, сколько
 *  кадров ещё не обработано. Жёсткого порога нет намеренно: пара мёртвых ссылок в фиде не
 *  должна запирать магазин навсегда. */
async function release(r: AdminShopStoreRow): Promise<void> {
  const left = r.counts.media_pending
  const tail = left
    ? `\n\nВнимание: у ${left.toLocaleString('ru-RU')} карточек кадры ещё не обработаны — они поедут в ленту с прямыми ссылками на сайт магазина.`
    : ''
  const ok = window.confirm(
    `Выпустить «${r.display_name}» в ленту?\n\nСнять эту отметку потом нельзя: товары попадут людям в сохранённое и в гардероб.${tail}`,
  )
  if (!ok) return
  await patch(r, { ready_for_feed: true }, 'Магазин выпущен в ленту')
}

// Поллинг прогресса: живёт, только пока хоть у одного магазина идёт прогон, и умирает вместе
// со страницей. Без этого таймер продолжал бы дёргать бэк после ухода с раздела.
let poll: ReturnType<typeof setInterval> | null = null
function syncPolling(): void {
  const active = rows.value.some((r) => jobStatus(r) === 'running')
  if (active && poll === null) poll = setInterval(() => void load(), 10_000)
  if (!active && poll !== null) {
    clearInterval(poll)
    poll = null
  }
}
onUnmounted(() => {
  if (poll !== null) clearInterval(poll)
  poll = null
})
</script>

<template>
  <PageHeader
    title="Магазины"
    subtitle="Партнёрские фиды: включение, города присутствия, снятие. Выключатель окружения сильнее CRM."
  >
    <template #actions>
      <button class="btn small ghost" type="button" :disabled="loading" @click="load">Обновить</button>
    </template>
  </PageHeader>
  <SubNav :items="subnav" aria-label="Разделы магазинов" />

  <!-- D-0.46, владелец 23.09: бюджет на порядок кадров от нейронки, $ на московские сутки.
       Один блок на все магазины (партия собирается по всему каталогу), поэтому он над таблицей,
       а не в строке магазина. Сумма тратится на Anthropic, а не на нас — отсюда доллары. -->
  <section v-if="frames" class="frames" aria-label="Порядок кадров от нейронки">
    <div class="frames-text">
      <strong>Порядок кадров от нейронки</strong>
      <span class="small muted">{{ framesHint }}</span>
    </div>
    <!-- Security 24.09 (M-4): бюджет двигает реальный расход, менять его может только владелец
         (бэк отвечает 403 остальным). Приглашённым оставляем чтение цифры, форму не рисуем. -->
    <span v-if="!auth.isSuperadmin" class="small muted">
      {{ frames.budget_usd == null ? 'Бюджет не задан' : `Бюджет ${frames.budget_usd} $ в сутки` }} · менять может
      только владелец
    </span>
    <form v-else class="frames-form" @submit.prevent="saveFramesBudget">
      <label class="fld">
        $ в сутки
        <input v-model="framesDraft" type="text" inputmode="decimal" placeholder="10" autocomplete="off" />
      </label>
      <button class="btn small" type="submit" :disabled="framesSaving || !framesDirty">
        {{ framesSaving ? 'Сохраняем…' : 'Сохранить' }}
      </button>
    </form>
  </section>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!rows.length" class="empty">Коннекторов в реестре нет.</div>
  <table v-else class="table stores">
    <thead>
      <tr>
        <th>Сеть</th>
        <th>Магазин</th>
        <th>Размещение</th>
        <th>Статус</th>
        <th>Последнее снятие</th>
        <th>Товары</th>
        <th>Фото и выпуск</th>
        <th>Города присутствия</th>
        <th />
      </tr>
    </thead>
    <tbody>
      <template v-for="r in rows" :key="r.connector_key">
        <tr :class="{ dim: r.env_disabled }">
          <td class="muted">{{ NETWORK[r.network] ?? r.network }}</td>
          <td>
            <div class="name-row">
              <!-- D-0.45: широкий логотип из сети, как в шапке экрана магазина; пока его нет —
                   буква имени, как увидит пользователь. На карточке логотипа нет: там строка
                   бренда (`display_name`). -->
              <span class="mark" :class="{ empty: !r.logo_wide_url }" aria-hidden="true">
                <img v-if="r.logo_wide_url" :src="r.logo_wide_url" alt="" />
                <template v-else>{{ r.display_name.slice(0, 1).toUpperCase() }}</template>
              </span>
              <div>
                <div class="name">{{ r.display_name }}</div>
                <div class="muted small mono">{{ r.connector_key }} · id {{ r.external_id }}</div>
              </div>
            </div>
          </td>
          <td>
            <select
              v-if="r.store_id !== null"
              class="select"
              :value="r.placement"
              :disabled="busy[r.connector_key]"
              aria-label="Размещение"
              @change="changePlacement(r, $event)"
            >
              <option v-for="p in PLACEMENT" :key="p.v" :value="p.v">{{ p.l }}</option>
            </select>
            <span v-else class="muted">{{ placementLabel(r.placement) }}</span>
          </td>
          <td>
            <span class="badge" :class="statusOf(r).cls">{{ statusOf(r).label }}</span>
            <div v-if="r.pending_nodes" class="small">
              <RouterLink :to="`/shop/category-map?connector_key=${r.connector_key}&status=PENDING`">
                {{ plural(r.pending_nodes, 'узел ждёт', 'узла ждут', 'узлов ждут') }} категории
              </RouterLink>
            </div>
          </td>
          <td>
            <template v-if="r.last_sync_at">
              <div class="muted">{{ fmtDate(r.last_sync_at) }}</div>
              <div v-if="statError(r)" class="small danger-text">ошибка снятия</div>
              <button
                v-if="r.last_sync_stats"
                class="btn small ghost"
                type="button"
                :aria-expanded="expanded[r.connector_key] ? 'true' : 'false'"
                @click="expanded[r.connector_key] = !expanded[r.connector_key]"
              >
                {{ expanded[r.connector_key] ? 'Скрыть' : 'Статистика' }}
              </button>
            </template>
            <span v-else class="muted">—</span>
          </td>
          <td class="num counts" :title="countsTitle(r)">
            <span class="c-active">{{ r.counts.active }}</span>
            <span class="muted"> / {{ r.counts.unmapped }} / {{ r.counts.hidden }} / {{ r.counts.sold_out }}</span>
            <div class="small muted">в ленте / без кат. / скрыто / распр.</div>
            <div
              v-if="framesLine(r)"
              class="small muted"
              title="Порядок кадров от нейронки: проанализировано / карточек с галереей"
            >
              {{ framesLine(r) }}
            </div>
          </td>
          <td class="release">
            <!-- D-0.48. Три вещи в одной ячейке, потому что это один вопрос: готов ли каталог
                 и выпущен ли он. Прогресс — по КАДРАМ (карточка с одним готовым фото из шести
                 не готова ни для галереи, ни для примерки). -->
            <template v-if="r.store_id !== null">
              <div v-if="mediaLine(r)" class="progress" :title="mediaHint(r)">
                <div class="bar"><div class="fill" :style="{ width: mediaPct(r) + '%' }" /></div>
                <div class="small mono">{{ mediaLine(r) }}</div>
                <div class="small muted">{{ mediaHint(r) }}</div>
              </div>
              <div v-else class="small muted">кадров нет</div>
              <div class="actions tight">
                <button
                  v-if="jobStatus(r) === 'running'"
                  class="btn small ghost"
                  type="button"
                  :disabled="busy[r.connector_key]"
                  @click="runBackfill(r, 'stop')"
                >
                  Остановить
                </button>
                <button
                  v-else-if="jobStatus(r) === 'paused'"
                  class="btn small"
                  type="button"
                  :disabled="busy[r.connector_key] || r.env_disabled"
                  @click="runBackfill(r, 'resume')"
                >
                  Продолжить
                </button>
                <button
                  v-else
                  class="btn small"
                  type="button"
                  :disabled="busy[r.connector_key] || r.env_disabled || !r.counts.media_pending"
                  :title="
                    r.env_disabled
                      ? 'Выключен окружением'
                      : !r.counts.media_pending
                        ? 'Все кадры уже обработаны'
                        : 'Поставит все кадры магазина в очередь порциями'
                  "
                  @click="runBackfill(r, 'start')"
                >
                  Обработать все фото
                </button>
              </div>
              <label class="ready" :title="r.ready_for_feed ? 'Снять эту отметку нельзя' : ''">
                <input
                  type="checkbox"
                  :checked="r.ready_for_feed"
                  :disabled="r.ready_for_feed || busy[r.connector_key]"
                  @change="release(r)"
                />
                <span :class="{ 'green-text': r.ready_for_feed }">
                  {{ r.ready_for_feed ? 'В ленте' : 'Выпустить в ленту' }}
                </span>
              </label>
              <div v-if="r.ready_for_feed_at" class="small muted">
                с {{ fmtDate(r.ready_for_feed_at) }}
              </div>
            </template>
            <span v-else class="muted">—</span>
          </td>
          <td>
            <div class="chips">
              <span v-for="c in r.cities" :key="c" class="chip">
                {{ c }}
                <button
                  v-if="r.store_id !== null"
                  class="chip-x"
                  type="button"
                  :disabled="busy[r.connector_key]"
                  :aria-label="`Убрать ${c}`"
                  @click="removeCity(r, c)"
                >
                  ×
                </button>
              </span>
              <span v-if="!r.cities.length" class="muted small">везде</span>
            </div>
            <div v-if="r.store_id !== null && freeCities(r).length" class="add-city">
              <select
                v-model="cityPick[r.connector_key]"
                class="select"
                :disabled="busy[r.connector_key]"
                aria-label="Добавить город"
              >
                <option value="">Добавить город</option>
                <option v-for="c in freeCities(r)" :key="c" :value="c">{{ c }}</option>
              </select>
              <button
                class="btn small ghost"
                type="button"
                :disabled="busy[r.connector_key] || !cityPick[r.connector_key]"
                @click="addCity(r)"
              >
                Добавить
              </button>
            </div>
          </td>
          <td>
            <div class="actions">
              <label
                class="switch"
                :title="
                  r.env_disabled
                    ? 'Выключен окружением: включить из CRM нельзя'
                    : r.store_id === null
                      ? 'Появится после первого снятия'
                      : ''
                "
              >
                <input
                  type="checkbox"
                  :checked="r.enabled === true"
                  :disabled="r.env_disabled || r.store_id === null || busy[r.connector_key]"
                  @change="toggle(r, $event)"
                />
                <span class="switch-ui" aria-hidden="true" />
                <span class="switch-label">{{ r.enabled ? 'Включён' : 'Выключен' }}</span>
              </label>
              <button
                class="btn small"
                type="button"
                :disabled="r.env_disabled || busy[r.connector_key]"
                :title="r.env_disabled ? 'Выключен окружением' : ''"
                @click="sync(r)"
              >
                Снять фид сейчас
              </button>
            </div>
          </td>
        </tr>
        <tr v-if="expanded[r.connector_key] && r.last_sync_stats" class="details">
          <td colspan="9">
            <div v-if="statError(r)" class="err-box">{{ statError(r) }}</div>
            <dl class="stats">
              <template v-for="f in STAT_FIELDS" :key="f.k">
                <dt>{{ f.l }}</dt>
                <dd class="num">{{ statNum(r, f.k) }}</dd>
              </template>
            </dl>
            <div v-if="excluded(r).length" class="stats-block">
              <div class="stats-title">Исключено по причинам</div>
              <span v-for="[k, n] in excluded(r)" :key="k" class="chip quiet">{{ k }} · {{ n }}</span>
            </div>
            <div v-if="unmappedNodes(r).length" class="stats-block">
              <div class="stats-title">Несматченные узлы в этом снятии (первые {{ unmappedNodes(r).length }})</div>
              <ul class="nodes">
                <li v-for="n in unmappedNodes(r)" :key="n.external_category_id">
                  <span>{{ n.external_path ?? n.external_category_id }}</span>
                  <span class="muted"> · {{ plural(n.products, 'товар', 'товара', 'товаров') }}</span>
                  <div v-if="n.examples?.length" class="small muted">{{ n.examples.join(' · ') }}</div>
                </li>
              </ul>
            </div>
          </td>
        </tr>
      </template>
    </tbody>
  </table>
</template>

<style scoped>
.frames {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--s-3);
  flex-wrap: wrap;
  margin-bottom: var(--s-4);
}
.frames-text {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 240px;
}
.frames-form {
  display: flex;
  align-items: flex-end;
  gap: var(--s-3);
}
.frames-form input {
  width: 120px;
}

.stores td {
  vertical-align: top;
}
.dim > td {
  opacity: 0.72;
}
.name {
  font-weight: 600;
}
/* D-0.45: широкий логотип из сети на светлой плашке, как в шапке экрана магазина; без него
   буква имени в чернильном квадрате. */
.name-row {
  display: flex;
  align-items: center;
  gap: 10px;
}
.mark {
  flex: 0 0 auto;
  height: 32px;
  min-width: 32px;
  max-width: 120px;
  padding: 0 8px;
  border-radius: 8px;
  background: var(--surface-sunk, #f1eef0);
  display: grid;
  place-items: center;
  overflow: hidden;
}
.mark img {
  height: 20px;
  width: auto;
  max-width: 104px;
  object-fit: contain;
  display: block;
}
.mark.empty {
  width: 32px;
  padding: 0;
  background: var(--ink, #272128);
  color: #fff;
  font-weight: 700;
  font-size: 14px;
}
.small {
  font-size: var(--t-cap);
}
.mono {
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.02em;
}
.select {
  padding: 6px 10px;
  border-radius: var(--r-sm);
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--ink);
  font: inherit;
  width: auto;
  min-height: 34px;
}
/* D-0.48: ячейка «Фото и выпуск». Полоса прогресса тонкая и без анимации: это отчёт о
   состоянии, а не индикатор ожидания — он обновляется раз в десять секунд поллингом. */
.release {
  min-width: 210px;
}
.release .progress {
  display: grid;
  gap: 3px;
}
.release .bar {
  height: 6px;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
  border: 1px solid var(--line);
  overflow: hidden;
}
.release .fill {
  height: 100%;
  background: var(--give-deep);
}
.release .actions.tight {
  flex-direction: row;
  gap: 6px;
  margin-top: 8px;
}
.ready {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
  cursor: pointer;
  user-select: none;
}
/* Выпущенный магазин: галка задизейблена и читается как факт, а не как ручка. */
.ready input:disabled {
  cursor: default;
}
.green-text {
  color: var(--give-deep);
  font-weight: 600;
}

.counts {
  white-space: nowrap;
}
.c-active {
  font-weight: 700;
  color: var(--give-deep);
}
.danger-text {
  color: var(--danger);
  font-weight: 600;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px 3px 10px;
  border-radius: var(--r-pill);
  background: var(--accent-tint);
  color: var(--accent-deep);
  font-size: var(--t-cap);
  font-weight: 600;
  white-space: nowrap;
}
.chip.quiet {
  background: var(--surface-sunk);
  color: var(--muted);
  margin: 2px 6px 2px 0;
}
.chip-x {
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 14px;
  line-height: 1;
  padding: 0 2px;
  cursor: pointer;
}
.chip-x:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.add-city {
  display: flex;
  gap: 6px;
  align-items: center;
  margin-top: 8px;
}
.actions {
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: flex-start;
}
/* Переключатель: нативный checkbox под визуальной дорожкой, чтобы клавиатура и ридер видели
   обычный чекбокс. */
.switch {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  user-select: none;
}
.switch input {
  position: absolute;
  opacity: 0;
  width: 1px;
  height: 1px;
}
.switch-ui {
  width: 36px;
  height: 20px;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
  border: 1px solid var(--line);
  position: relative;
  transition: background-color var(--dur-1) var(--ease-out);
}
.switch-ui::after {
  content: '';
  position: absolute;
  top: 2px;
  left: 2px;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: var(--surface);
  box-shadow: var(--shadow-card);
  transition: transform var(--dur-1) var(--ease-out);
}
.switch input:checked + .switch-ui {
  background: var(--give-deep);
  border-color: var(--give-deep);
}
.switch input:checked + .switch-ui::after {
  transform: translateX(16px);
}
.switch input:focus-visible + .switch-ui {
  outline: 2px solid var(--primary-deep);
  outline-offset: 2px;
}
.switch input:disabled ~ * {
  opacity: 0.5;
  cursor: not-allowed;
}
.switch-label {
  font-size: var(--t-sm);
  font-weight: 600;
}
.details > td {
  background: var(--surface-sunk);
}
.err-box {
  padding: var(--s-2) var(--s-3);
  border-radius: var(--r-sm);
  background: var(--danger-tint);
  color: var(--danger);
  font-size: var(--t-sm);
  margin-bottom: var(--s-3);
  word-break: break-word;
}
.stats {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: var(--s-2) var(--s-4);
  margin: 0;
}
.stats dt {
  font-size: var(--t-cap);
  color: var(--muted);
}
.stats dd {
  margin: 0;
  font-weight: 600;
}
.stats-block {
  margin-top: var(--s-3);
}
.stats-title {
  font-size: var(--t-cap);
  text-transform: uppercase;
  letter-spacing: 0.03em;
  color: var(--muted);
  margin-bottom: 6px;
}
.nodes {
  margin: 0;
  padding-left: 18px;
  display: grid;
  gap: 6px;
}
</style>
