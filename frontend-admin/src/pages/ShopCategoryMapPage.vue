<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { decideShopCategoryMap, listShopCategoryMap, listShopStores } from '../api/shop'
import { EmptyState, FilterBar, PageHeader, Pager, SubNav } from '../components/ui'
import { shopSubnav } from '../components/ui/shopNav'
import { fmtDate, plural } from '../lib/format'
import { toast } from '../stores/toast'
import type {
  AdminShopCategoryMapRow,
  AdminShopCategoryOption,
  AdminShopStoreRow,
  CategoryGroup,
  ShopCategoryMapStatus,
} from '../types'

/**
 * 19-feed-mapping §3.5: очередь узлов фида без нашей категории. Для каждого узла путь, число
 * товаров, примеры названий, селект атомика по группам (те же, что в пикере Даром, D-44),
 * «Сохранить» (→ MANUAL) и «Не показывать» (→ IGNORED, D-0.35). Решение применяется к карточкам
 * узла сразу и дальше подхватывается снятием фида автоматом; решённая строка уходит из pending.
 *
 * Фильтры живут в query (`?connector_key=&status=`): на них ссылается список магазинов.
 */
const route = useRoute()
const router = useRouter()

const LIMIT = 20
const STATUS: { v: ShopCategoryMapStatus | ''; l: string }[] = [
  { v: 'PENDING', l: 'Ждут решения' },
  { v: 'AUTO', l: 'Из словаря коннектора' },
  { v: 'MANUAL', l: 'Решены вручную' },
  { v: 'IGNORED', l: 'Не показываем' },
  { v: '', l: 'Все' },
]
const STATUS_BADGE: Record<ShopCategoryMapStatus, { l: string; cls: string }> = {
  PENDING: { l: 'ждёт', cls: 'warn' },
  AUTO: { l: 'словарь', cls: 'grey' },
  MANUAL: { l: 'вручную', cls: 'green' },
  IGNORED: { l: 'не показываем', cls: 'danger' },
}

/** `?status=` в адресе: статус узла, `all` — без фильтра, ничего или мусор — очередь (PENDING).
 *  «Все» кодируется словом, а не пустотой: пустой query иначе не отличить от «не задано». */
function statusFromQuery(v: unknown): ShopCategoryMapStatus | '' {
  const s = typeof v === 'string' ? v.toUpperCase() : ''
  if (s === 'ALL') return ''
  return STATUS.some((x) => x.v === s && s !== '') ? (s as ShopCategoryMapStatus) : 'PENDING'
}

const connectorKey = ref(typeof route.query.connector_key === 'string' ? route.query.connector_key : '')
const status = ref<ShopCategoryMapStatus | ''>(statusFromQuery(route.query.status))
const page = ref(1)

const stores = ref<AdminShopStoreRow[]>([])
const rows = ref<AdminShopCategoryMapRow[]>([])
const total = ref(0)
const groups = ref<CategoryGroup[]>([])
const categories = ref<AdminShopCategoryOption[]>([])
const loading = ref(true)
const busy = reactive<Record<number, boolean>>({})
// Выбор в селекте по строке; заполняется текущим `category_key` при загрузке.
const pick = reactive<Record<number, string>>({})

const catsByGroup = computed(() => {
  const m: Record<string, AdminShopCategoryOption[]> = {}
  for (const c of categories.value) (m[c.group_key] ??= []).push(c)
  return m
})
const catName = computed(() => new Map(categories.value.map((c) => [c.key, c.name])))
const pendingTotal = computed(() => stores.value.reduce((n, r) => n + r.pending_nodes, 0))
const subnav = computed(() => shopSubnav(pendingTotal.value))
const hasNext = computed(() => page.value * LIMIT < total.value)
const pages = computed(() => Math.max(1, Math.ceil(total.value / LIMIT)))

async function load(): Promise<void> {
  loading.value = true
  try {
    const [out, storeList] = await Promise.all([
      listShopCategoryMap({
        connector_key: connectorKey.value || undefined,
        status: status.value || undefined,
        page: page.value,
        limit: LIMIT,
      }),
      listShopStores().catch(() => stores.value),
    ])
    rows.value = out.rows
    total.value = out.total
    groups.value = out.groups
    categories.value = out.categories
    stores.value = storeList
    for (const r of out.rows) pick[r.id] = r.category_key ?? ''
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}

function apply(): void {
  page.value = 1
  void router.replace({
    query: {
      ...(connectorKey.value ? { connector_key: connectorKey.value } : {}),
      status: status.value || 'all',
    },
  })
  void load()
}
function goPage(p: number): void {
  page.value = Math.max(1, p)
  void load()
}
onMounted(load)
// Переход по ссылке из списка магазинов на уже открытой странице: query поменялся, фильтры надо
// перечитать (компонент не пересоздаётся).
watch(
  () => [route.query.connector_key, route.query.status],
  ([ck, st]) => {
    const nextKey = typeof ck === 'string' ? ck : ''
    const nextStatus = statusFromQuery(st)
    if (nextKey !== connectorKey.value || nextStatus !== status.value) {
      connectorKey.value = nextKey
      status.value = nextStatus
      page.value = 1
      void load()
    }
  },
)

function canSave(r: AdminShopCategoryMapRow): boolean {
  const k = pick[r.id]
  return !!k && !(r.status === 'MANUAL' && r.category_key === k)
}

async function decide(r: AdminShopCategoryMapRow, key: string | null): Promise<void> {
  busy[r.id] = true
  try {
    const out = await decideShopCategoryMap(r.id, key)
    const n = out.products_affected
    toast.ok(
      key
        ? `${catName.value.get(key) ?? key}: ${plural(n, 'карточка', 'карточки', 'карточек')} в ленте`
        : `Узел скрыт: ${plural(n, 'карточка скрыта', 'карточки скрыты', 'карточек скрыто')}`,
    )
    // Строка не подходит под фильтр статуса — уходит из списка; иначе обновляется на месте.
    if (status.value && out.row.status !== status.value) {
      rows.value = rows.value.filter((x) => x.id !== r.id)
      total.value = Math.max(0, total.value - 1)
      const s = stores.value.find((x) => x.connector_key === r.connector_key)
      if (s && r.status === 'PENDING') s.pending_nodes = Math.max(0, s.pending_nodes - 1)
      if (!rows.value.length && total.value > 0) void load()
    } else {
      const i = rows.value.findIndex((x) => x.id === r.id)
      if (i >= 0) rows.value[i] = out.row
      pick[r.id] = out.row.category_key ?? ''
    }
  } catch (e) {
    toast.err(e)
  } finally {
    busy[r.id] = false
  }
}
</script>

<template>
  <PageHeader
    title="Категории магазинов"
    subtitle="Узлы фидов без нашей категории. Решение применяется к карточкам узла сразу и дальше работает автоматически."
  />
  <SubNav :items="subnav" aria-label="Разделы магазинов" />

  <FilterBar :busy="loading" submit-label="Показать" @submit="apply">
    <label class="fld">
      Магазин
      <select v-model="connectorKey">
        <option value="">Все магазины</option>
        <option v-for="s in stores" :key="s.connector_key" :value="s.connector_key">
          {{ s.name ?? s.display_name }}<template v-if="s.pending_nodes"> · {{ s.pending_nodes }}</template>
        </option>
      </select>
    </label>
    <label class="fld">
      Статус
      <select v-model="status">
        <option v-for="s in STATUS" :key="s.v" :value="s.v">{{ s.l }}</option>
      </select>
    </label>
  </FilterBar>

  <div v-if="loading && !rows.length" class="row"><div class="spinner" /></div>
  <EmptyState
    v-else-if="!rows.length"
    :text="status === 'PENDING' ? 'Очередь пуста: все узлы разобраны.' : 'Узлов с таким фильтром нет.'"
    :hint="status === 'PENDING' ? 'Новые узлы появятся после следующего снятия фида.' : undefined"
  />
  <template v-else>
    <p class="muted count">{{ plural(total, 'узел', 'узла', 'узлов') }}</p>
    <table class="table nodes">
      <thead>
        <tr>
          <th>Магазин</th>
          <th>Узел фида</th>
          <th>Товаров</th>
          <th>Примеры названий</th>
          <th>Наш атомик</th>
          <th />
        </tr>
      </thead>
      <tbody>
        <tr v-for="r in rows" :key="r.id">
          <td>
            <div>{{ r.display_name }}</div>
            <span class="badge" :class="STATUS_BADGE[r.status].cls">{{ STATUS_BADGE[r.status].l }}</span>
          </td>
          <td class="node">
            <div class="path">{{ r.external_path ?? r.external_category_id }}</div>
            <div class="muted small mono">{{ r.external_category_id }}</div>
            <div v-if="r.decided_at" class="muted small">
              решено {{ fmtDate(r.decided_at) }}<template v-if="r.decided_by"> · #{{ r.decided_by }}</template>
            </div>
          </td>
          <td class="num">{{ r.products_count }}</td>
          <td class="examples">
            <ul v-if="r.examples.length">
              <li v-for="(t, i) in r.examples" :key="i">{{ t }}</li>
            </ul>
            <span v-else class="muted">—</span>
          </td>
          <td>
            <select v-model="pick[r.id]" class="atomic" :disabled="busy[r.id]" aria-label="Наш атомик">
              <option value="">Выберите категорию</option>
              <optgroup v-for="g in groups" :key="g.key" :label="g.name">
                <option v-for="c in catsByGroup[g.key] ?? []" :key="c.key" :value="c.key">{{ c.name }}</option>
              </optgroup>
            </select>
          </td>
          <td>
            <div class="actions">
              <button class="btn small give" type="button" :disabled="busy[r.id] || !canSave(r)" @click="decide(r, pick[r.id])">
                Сохранить
              </button>
              <button
                class="btn small ghost"
                type="button"
                :disabled="busy[r.id] || r.status === 'IGNORED'"
                @click="decide(r, null)"
              >
                Не показывать
              </button>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
    <Pager v-if="total > LIMIT" :page="page" :pages="pages" :has-next="hasNext" :disabled="loading" @change="goPage" />
  </template>
</template>

<style scoped>
.count {
  font-size: var(--t-sm);
  margin: var(--s-3) 0;
}
.nodes td {
  vertical-align: top;
}
.node {
  max-width: 320px;
}
.path {
  font-weight: 600;
  overflow-wrap: anywhere;
}
.small {
  font-size: var(--t-cap);
}
.mono {
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.02em;
}
.examples {
  max-width: 360px;
  font-size: var(--t-sm);
}
.examples ul {
  margin: 0;
  padding-left: 16px;
  display: grid;
  gap: 2px;
}
.atomic {
  min-width: 200px;
  min-height: 34px;
  padding: 6px 10px;
  width: auto;
}
.actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
</style>
