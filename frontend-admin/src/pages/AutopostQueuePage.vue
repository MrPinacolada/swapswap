<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import {
  generateDailyLook,
  listCreativeTemplates,
  listPosts,
  listTextTemplates,
  type AutopostCreativeTemplate,
  type AutopostKind,
  type AutopostPost,
  type AutopostStatus,
  type AutopostTextTemplate,
} from '../api/autopost'
import { ApiError } from '../api/client'
import PostCard from '../components/autopost/PostCard.vue'
import { EmptyState, PageHeader, Pager, SubNav, type SubNavItem } from '../components/ui'
import {
  AUTOPOST_KINDS,
  AUTOPOST_SUBNAV,
  KIND_LABEL,
  gptImagePending,
  isAutopostKind,
  packshotPending,
} from '../lib/autopost'
import { plural } from '../lib/format'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'

/**
 * D-175/D-176 §7: очередь автопостинга. Модератор открывает раздел утром, видит черновик образа
 * дня и сделок, правит подпись и одобряет. Вкладки — по стадиям поста; во «Запланированы»
 * попадает и `publishing` (пост в эту минуту уходит), в последнюю — всё, что закончилось без канала
 * или после него.
 */
type TabKey = 'draft' | 'approved' | 'published' | 'closed'
const TABS: Record<TabKey, { label: string; statuses: AutopostStatus[]; empty: string; hint?: string }> = {
  draft: {
    label: 'Ждут',
    statuses: ['draft'],
    empty: 'Черновиков нет.',
    hint: 'Образ дня собирается в 07:00 МСК, сделки Даром в 07:10, образ по знаку зодиака в 07:29 в свои дни (вкладка «Звёзды»). Образы публикуются только с пэкшотами вещей: «Пэкшотить» в карточке.',
  },
  approved: {
    label: 'Запланированы',
    statuses: ['approved', 'publishing'],
    empty: 'В очереди на отправку пусто.',
    hint: 'Одобренный пост встаёт сюда со временем отправки: окно 09:00–21:00 МСК, между постами не меньше 2 часов.',
  },
  published: {
    label: 'Опубликованы',
    statuses: ['published'],
    empty: 'В канале пока ничего нет.',
  },
  closed: {
    label: 'Отклонённые и ошибки',
    statuses: ['failed', 'rejected', 'expired', 'removed'],
    empty: 'Ни отказов, ни ошибок.',
  },
}
const TAB_KEYS = Object.keys(TABS) as TabKey[]
const LIMIT = 10

const route = useRoute()
const router = useRouter()

function tabFromQuery(v: unknown): TabKey {
  return typeof v === 'string' && (TAB_KEYS as string[]).includes(v) ? (v as TabKey) : 'draft'
}
function kindFromQuery(v: unknown): AutopostKind | 'all' {
  return isAutopostKind(v) ? v : 'all'
}

const tab = ref<TabKey>(tabFromQuery(route.query.tab))
const kind = ref<AutopostKind | 'all'>(kindFromQuery(route.query.kind))
const page = ref(1)
const posts = ref<AutopostPost[]>([])
const total = ref(0)
const loading = ref(false)
const loaded = ref(false)
const loadFailed = ref(false)

const counts = ref<{ draft: number; failed: number }>({ draft: 0, failed: 0 })
const textTemplates = ref<AutopostTextTemplate[]>([])
const creatives = ref<AutopostCreativeTemplate[]>([])

const tabItems = computed<SubNavItem[]>(() =>
  TAB_KEYS.map((k) => ({
    key: k,
    label: TABS[k].label,
    badge: k === 'draft' ? counts.value.draft : k === 'closed' ? counts.value.failed : undefined,
  })),
)
const pages = computed(() => Math.max(1, Math.ceil(total.value / LIMIT)))
const hasNext = computed(() => page.value * LIMIT < total.value)

/** Фильтр вида: «Звёзды» — как вкладка раздела, чтобы одно слово значило одно и то же. */
const KIND_FILTERS: { v: AutopostKind | 'all'; l: string }[] = [
  { v: 'all', l: 'Все' },
  ...AUTOPOST_KINDS.map((k) => ({ v: k, l: k === 'zodiac_look' ? 'Звёзды' : KIND_LABEL[k] })),
]

async function load(silent = false): Promise<void> {
  if (!silent) loading.value = true
  try {
    const out = await listPosts({
      status: TABS[tab.value].statuses,
      kind: kind.value === 'all' ? undefined : kind.value,
      page: page.value,
      limit: LIMIT,
    })
    posts.value = out.items
    total.value = out.total
    loaded.value = true
    loadFailed.value = false
  } catch (e) {
    if (!silent) {
      loadFailed.value = !loaded.value
      toast.err(e)
    }
  } finally {
    if (!silent) loading.value = false
  }
}

/** Бейджи вкладок: сколько ждёт решения и сколько упало. Ошибка — молча ноль. */
async function loadCounts(): Promise<void> {
  const [d, f] = await Promise.allSettled([
    listPosts({ status: 'draft', limit: 1 }),
    listPosts({ status: 'failed', limit: 1 }),
  ])
  counts.value = {
    draft: d.status === 'fulfilled' ? d.value.total : 0,
    failed: f.status === 'fulfilled' ? f.value.total : 0,
  }
}

/** Шаблоны нужны карточкам: имена у поста и списки «Другой текст / Другой креатив». */
async function loadTemplates(): Promise<void> {
  const [active, archived, cr] = await Promise.allSettled([
    listTextTemplates({ archived: false }),
    listTextTemplates({ archived: true }),
    listCreativeTemplates(),
  ])
  textTemplates.value = [
    ...(active.status === 'fulfilled' ? active.value : []),
    ...(archived.status === 'fulfilled' ? archived.value : []),
  ]
  creatives.value = cr.status === 'fulfilled' ? cr.value : []
}

function syncQuery(): void {
  const q: Record<string, string> = {}
  if (tab.value !== 'draft') q.tab = tab.value
  if (kind.value !== 'all') q.kind = kind.value
  void router.replace({ query: q })
}

function setTab(k: string): void {
  const next = tabFromQuery(k)
  if (next === tab.value) return
  tab.value = next
  page.value = 1
  syncQuery()
  void load()
}
function setKind(k: AutopostKind | 'all'): void {
  if (k === kind.value) return
  kind.value = k
  page.value = 1
  syncQuery()
  void load()
}
function goPage(p: number): void {
  page.value = Math.max(1, p)
  void load()
  window.scrollTo({ top: 0 })
}

function refresh(): void {
  void load()
  void loadCounts()
}

watch(
  () => [route.query.tab, route.query.kind],
  ([t, k]) => {
    const nt = tabFromQuery(t)
    const nk = kindFromQuery(k)
    if (nt !== tab.value || nk !== kind.value) {
      tab.value = nt
      kind.value = nk
      page.value = 1
      void load()
    }
  },
)

onMounted(() => {
  void load()
  void loadCounts()
  void loadTemplates()
})

/** Карточка вернула новую версию поста. Ушёл из этой вкладки — убираем, бейджи пересчитываем. */
function onUpdate(next: AutopostPost): void {
  const stays = TABS[tab.value].statuses.includes(next.status)
  if (stays) {
    posts.value = posts.value.map((x) => (x.id === next.id ? next : x))
  } else {
    posts.value = posts.value.filter((x) => x.id !== next.id)
    total.value = Math.max(0, total.value - 1)
    if (!posts.value.length && total.value > 0) {
      page.value = Math.max(1, page.value - (page.value > pages.value ? 1 : 0))
      void load()
    }
  }
  void loadCounts()
}

// Пока какой-то пост «уходит в канал», у образа делаются пэкшоты (§12.1) или GPT рисует картинку
// (§16), тихо обновляем список: без опроса карточка так и висела бы в «Уходит в канал» /
// «делается…» / «GPT рисует…», а креатив не сменился бы на перерисованный из пэкшотов или на
// картинку GPT. Пэкшот — десятки секунд, поэтому опрос чаще; GPT — около минуты, раз в 5 с.
let poll: number | undefined
const pollEvery = computed<number | null>(() => {
  if (posts.value.some(packshotPending)) return 4000
  if (posts.value.some(gptImagePending)) return 5000
  if (posts.value.some((x) => x.status === 'publishing')) return 8000
  return null
})
watch(
  pollEvery,
  (ms) => {
    window.clearInterval(poll)
    if (ms != null) {
      poll = window.setInterval(() => {
        if (document.visibilityState === 'visible') void load(true)
      }, ms)
    }
  },
  { immediate: true },
)
onBeforeUnmount(() => window.clearInterval(poll))

// ── Супер-админ: собрать образ дня заново (день отклонён или сгорел) ─────────────────────────

const generating = ref<'day' | 'out' | null>(null)

/** §12.2: внеочередной образ (модератор) — собирается всегда, сверх образа дня; одобренный уходит
 *  сразу. Дальше тот же путь: «Пэкшотить» → «Опубликовать». */
async function generateOutOfTurn(): Promise<void> {
  if (generating.value) return
  if (!window.confirm('Собрать ещё один образ вне очереди? После одобрения он уйдёт в канал сразу, без окна и паузы.')) {
    return
  }
  generating.value = 'out'
  try {
    const p = await generateDailyLook({ outOfTurn: true })
    if (p.status === 'failed') toast.warn(`Образ не собрался: ${p.fail_reason ?? 'причина в карточке'}`)
    else toast.ok('Образ вне очереди собран, он во вкладке «Ждут». Дальше «Пэкшотить»')
    if (tab.value !== 'draft' && p.status !== 'failed') setTab('draft')
    else void load()
    void loadCounts()
  } catch (e) {
    toast.err(e)
  } finally {
    generating.value = null
  }
}

async function regenerateDay(): Promise<void> {
  if (generating.value) return
  if (
    !window.confirm(
      'Собрать образ дня заново? Это получится, только если сегодняшний образ отклонили или он сгорел.',
    )
  ) {
    return
  }
  generating.value = 'day'
  try {
    await generateDailyLook()
    toast.ok('Новый образ дня собран, он во вкладке «Ждут»')
    if (tab.value !== 'draft') setTab('draft')
    else void load()
    void loadCounts()
  } catch (e) {
    // Только «день занят» — своя подсказка; остальные 409 (автопостинг выключен и т.п.) показываем
    // словами сервера: иначе выключенный флаг выглядел как «уже есть образ» (владелец 07.10).
    if (e instanceof ApiError && e.code === 'autopost_day_taken') {
      toast.warn('У сегодняшнего дня уже есть живой образ. Отклони его, если нужен другой.')
    } else {
      toast.err(e)
    }
  } finally {
    generating.value = null
  }
}
</script>

<template>
  <PageHeader
    title="Автопостинг"
    subtitle="Посты в Telegram-канал: образ дня, образы по знакам зодиака и вещи Даром, нашедшие новую хозяйку. Без одобрения ничего не уходит."
  >
    <template #actions>
      <button class="btn small ghost" type="button" :disabled="loading" @click="refresh">Обновить</button>
      <button
        class="btn small ghost"
        type="button"
        :disabled="generating !== null"
        title="Ещё один образ сверх образа дня: после одобрения уходит сразу"
        @click="generateOutOfTurn"
      >
        {{ generating === 'out' ? 'Собираю…' : 'Собрать образ вне очереди' }}
      </button>
      <button
        v-if="auth.isSuperadmin"
        class="btn small"
        type="button"
        :disabled="generating !== null"
        title="Если сегодняшний образ отклонён или сгорел"
        @click="regenerateDay"
      >
        {{ generating === 'day' ? 'Собираю…' : 'Собрать образ заново' }}
      </button>
    </template>
  </PageHeader>
  <SubNav :items="AUTOPOST_SUBNAV" aria-label="Разделы автопостинга" class="section-nav" />

  <div class="toolbar">
    <SubNav :items="tabItems" :model-value="tab" aria-label="Стадия поста" @update:model-value="setTab" />
    <div class="seg" role="group" aria-label="Вид поста">
      <button
        v-for="f in KIND_FILTERS"
        :key="f.v"
        type="button"
        :aria-pressed="kind === f.v"
        :class="{ on: kind === f.v }"
        @click="setKind(f.v)"
      >
        {{ f.l }}
      </button>
    </div>
  </div>

  <div v-if="loading && !posts.length" class="skeleton" aria-busy="true" aria-label="Загружаю посты">
    <div class="card sk-card"><div class="sk-photo" /><div class="sk-lines"><span /><span /><span /></div></div>
  </div>
  <EmptyState v-else-if="loadFailed" text="Не удалось загрузить посты." hint="Проверь соединение и попробуй ещё раз.">
    <button class="btn small ghost" type="button" @click="refresh">Повторить</button>
  </EmptyState>
  <EmptyState v-else-if="loaded && !posts.length" :text="TABS[tab].empty" :hint="TABS[tab].hint" />
  <template v-else>
    <p v-if="total > posts.length" class="count muted">{{ plural(total, 'пост', 'поста', 'постов') }}</p>
    <div class="list" :class="{ dim: loading }">
      <PostCard
        v-for="p in posts"
        :key="p.id"
        :post="p"
        :text-templates="textTemplates"
        :creatives="creatives"
        @update="onUpdate"
      />
    </div>
    <Pager v-if="total > LIMIT" :page="page" :pages="pages" :has-next="hasNext" :disabled="loading" @change="goPage" />
  </template>
</template>

<style scoped>
.section-nav {
  margin-bottom: var(--s-5);
}
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--s-3);
  flex-wrap: wrap;
  margin-bottom: var(--s-4);
}
.seg {
  display: inline-flex;
  gap: var(--s-1);
  padding: var(--s-1);
  background: var(--surface-sunk);
  border-radius: var(--r-md);
}
.seg button {
  min-height: 30px;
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
  margin-bottom: var(--s-3);
}
.list {
  display: grid;
  gap: var(--s-5);
  margin-bottom: var(--s-5);
  transition: opacity var(--dur-1) var(--ease-out);
}
.list.dim {
  opacity: 0.6;
}
.sk-card {
  display: grid;
  grid-template-columns: minmax(200px, 340px) 1fr;
  gap: var(--s-5);
  padding: var(--s-5);
}
.sk-photo {
  aspect-ratio: 4 / 5;
  border-radius: var(--r-md);
  background: var(--surface-sunk);
}
.sk-lines {
  display: grid;
  gap: var(--s-3);
  align-content: start;
}
.sk-lines span {
  height: 14px;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
}
.sk-lines span:nth-child(1) {
  width: 40%;
  height: 20px;
}
.sk-lines span:nth-child(2) {
  width: 90%;
  height: 120px;
  border-radius: var(--r-sm);
}
.sk-lines span:nth-child(3) {
  width: 60%;
}
.sk-photo,
.sk-lines span {
  animation: pulse 1.4s var(--ease-out) infinite alternate;
}
@keyframes pulse {
  to {
    opacity: 0.55;
  }
}
@media (max-width: 720px) {
  .sk-card {
    grid-template-columns: 1fr;
  }
  .seg button {
    min-height: 40px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .sk-photo,
  .sk-lines span {
    animation: none;
  }
  .list,
  .seg button {
    transition: none;
  }
}
</style>
