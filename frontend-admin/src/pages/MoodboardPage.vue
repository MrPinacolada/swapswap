<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import { listMoodboardApplications, type MoodboardListItem, type MoodboardStatus } from '../api/moodboard'
import { EmptyState, PageHeader, Pager, SubNav, type SubNavItem } from '../components/ui'
import { fmtDate, plural } from '../lib/format'
import { DASH, STEPS, captchaWhere, statusOf } from '../lib/moodboard'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'

/**
 * «Твой мудборд» (mood-2026-10-10 README §6): анкеты с лендинга `/mood`. Только чтение, статусов и
 * полей оператора нет. Смотрят все модераторы; имя, ник и почту бэк отдаёт только супер-админу.
 * Вкладки как у «Моды» (`?tab=`), пока одна. Фильтр и страница тоже в адресе: «назад» из карточки
 * возвращает туда же.
 */
type Tab = 'applications'
const TABS: Tab[] = ['applications']
type StatusFilter = MoodboardStatus | 'all'
const LIMIT = 30

const route = useRoute()
const router = useRouter()

function tabFrom(v: unknown): Tab {
  return TABS.includes(v as Tab) ? (v as Tab) : 'applications'
}
function statusFrom(v: unknown): StatusFilter {
  return v === 'DRAFT' || v === 'SUBMITTED' ? v : 'all'
}
function pageFrom(v: unknown): number {
  const n = Number(v)
  return Number.isInteger(n) && n > 1 ? n : 1
}

const tab = ref<Tab>(tabFrom(route.query.tab))
const status = ref<StatusFilter>(statusFrom(route.query.status))
const page = ref(pageFrom(route.query.page))

const rows = ref<MoodboardListItem[]>([])
const total = ref(0)
const loading = ref(false)
const loaded = ref(false)
const loadFailed = ref(false)

const tabs: SubNavItem[] = [{ key: 'applications', label: 'Анкеты' }]

const STATUS_FILTERS: { v: StatusFilter; l: string }[] = [
  { v: 'all', l: 'Все' },
  { v: 'SUBMITTED', l: 'Отправленные' },
  { v: 'DRAFT', l: 'Черновики' },
]
const EMPTY: Record<StatusFilter, { text: string; hint: string }> = {
  all: {
    text: 'Анкет пока нет.',
    hint: 'Анкета появляется здесь, как только человек оставляет заявку на странице /mood. Набор включается флагом MOODBOARD_ENABLED.',
  },
  SUBMITTED: {
    text: 'Отправленных анкет нет.',
    hint: 'Черновики живут во вкладке «Черновики», пока человек не нажал «Отправить».',
  },
  DRAFT: {
    text: 'Черновиков нет.',
    hint: 'Черновик без движения удаляется через 3 дня вместе с фото.',
  },
}

const pages = computed(() => Math.max(1, Math.ceil(total.value / LIMIT)))
const hasNext = computed(() => page.value * LIMIT < total.value)
const canSeeContacts = computed(() => auth.isSuperadmin)

async function load(): Promise<void> {
  loading.value = true
  try {
    const out = await listMoodboardApplications({
      status: status.value === 'all' ? undefined : status.value,
      page: page.value,
      limit: LIMIT,
    })
    rows.value = out.items
    total.value = out.total
    loaded.value = true
    loadFailed.value = false
    // Ссылка на страницу, которой уже нет (анкеты удалились): уходим на последнюю живую.
    if (!out.items.length && out.total > 0 && page.value > 1) {
      goPage(Math.max(1, Math.ceil(out.total / LIMIT)))
    }
  } catch (e) {
    loadFailed.value = !loaded.value
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

function syncQuery(): void {
  const q: Record<string, string> = {}
  if (tab.value !== 'applications') q.tab = tab.value
  if (status.value !== 'all') q.status = status.value
  if (page.value > 1) q.page = String(page.value)
  void router.replace({ query: q })
}

function setTab(k: string): void {
  const next = tabFrom(k)
  if (next === tab.value) return
  tab.value = next
  syncQuery()
}
function setStatus(next: StatusFilter): void {
  if (next === status.value) return
  status.value = next
  page.value = 1
  syncQuery()
  void load()
}
function goPage(p: number): void {
  page.value = Math.max(1, p)
  syncQuery()
  void load()
  window.scrollTo({ top: 0 })
}

// Переход по пункту меню с открытой страницы сбрасывает адрес: подхватываем его.
watch(
  () => [route.query.tab, route.query.status, route.query.page],
  ([t, s, p]) => {
    const nt = tabFrom(t)
    const ns = statusFrom(s)
    const np = pageFrom(p)
    if (nt !== tab.value) tab.value = nt
    if (ns !== status.value || np !== page.value) {
      status.value = ns
      page.value = np
      void load()
    }
  },
)

function open(id: number): void {
  void router.push(`/moodboard/${id}`)
}
</script>

<template>
  <PageHeader
    title="Мудборд"
    subtitle="Анкеты «Твой мудборд» с лендинга: ответы, фото и время по экранам. Только чтение."
  >
    <template #actions>
      <button class="btn small ghost" type="button" :disabled="loading" @click="load">Обновить</button>
    </template>
  </PageHeader>

  <SubNav :items="tabs" :model-value="tab" aria-label="Разделы мудборда" class="tabs" @update:model-value="setTab" />

  <div class="toolbar">
    <div class="seg" role="group" aria-label="Статус анкеты">
      <button
        v-for="f in STATUS_FILTERS"
        :key="f.v"
        type="button"
        :aria-pressed="status === f.v"
        :class="{ on: status === f.v }"
        @click="setStatus(f.v)"
      >
        {{ f.l }}
      </button>
    </div>
    <span v-if="loaded && total" class="count muted">{{ plural(total, 'анкета', 'анкеты', 'анкет') }}</span>
  </div>
  <p v-if="!canSeeContacts" class="hint access">Имя, ник, почту и фото видит только супер-админ.</p>

  <div v-if="loading && !loaded" class="row"><div class="spinner" aria-label="Загружаю анкеты" /></div>
  <EmptyState v-else-if="loadFailed" text="Не удалось загрузить анкеты." hint="Проверь соединение и попробуй ещё раз.">
    <button class="btn small ghost" type="button" @click="load">Повторить</button>
  </EmptyState>
  <EmptyState v-else-if="loaded && !rows.length" :text="EMPTY[status].text" :hint="EMPTY[status].hint" />
  <template v-else>
    <table class="table list" :class="{ dim: loading }">
      <thead>
        <tr>
          <th>№</th>
          <th>Кто</th>
          <th>Статус</th>
          <th>Шаг</th>
          <th>Минуты</th>
          <th>Создана</th>
          <th>Отправлена</th>
          <th>Метки</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="r in rows" :key="r.id" class="clickable" @click="open(r.id)">
          <td>
            <RouterLink class="ref" :to="`/moodboard/${r.id}`" @click.stop>№{{ r.id }}</RouterLink>
          </td>
          <td class="who">
            <template v-if="r.name || r.telegram || r.email">
              <div class="who__name">{{ r.name ?? DASH }}</div>
              <div class="muted small">{{ r.telegram ? `@${r.telegram}` : DASH }}</div>
              <div class="muted small who__mail">{{ r.email ?? DASH }}</div>
            </template>
            <span v-else class="muted">{{ DASH }}</span>
          </td>
          <td>
            <span class="badge" :class="statusOf(r.status).cls">{{ statusOf(r.status).label }}</span>
          </td>
          <td class="nowrap">
            <span class="num">{{ r.step }}</span>
            <span v-if="STEPS[r.step]" class="muted small"> · {{ STEPS[r.step] }}</span>
          </td>
          <td class="num nowrap">{{ r.active_minutes != null ? `${r.active_minutes} мин` : DASH }}<span v-if="r.minutes != null && r.minutes !== r.active_minutes" class="muted"> из {{ r.minutes }}</span></td>
          <td class="muted nowrap">{{ fmtDate(r.created_at) }}</td>
          <td class="muted nowrap">{{ r.submitted_at ? fmtDate(r.submitted_at) : DASH }}</td>
          <td>
            <div class="flags">
              <RouterLink
                v-if="r.duplicate_of != null"
                class="badge warn flag-link"
                :to="`/moodboard/${r.duplicate_of}`"
                title="Тот же ник или почта уже были в более ранней анкете"
                @click.stop
              >
                дубль №{{ r.duplicate_of }}
              </RouterLink>
              <span
                v-if="r.captcha_unavailable || r.captcha_unavailable_submit"
                class="badge danger"
                :title="captchaWhere(r.captcha_unavailable, r.captcha_unavailable_submit) ?? undefined"
              >
                капча не грузилась
              </span>
              <span
                v-if="r.anonymized"
                class="badge grey"
                title="Прошло 30 дней с отправки: контакты и фото удалены, ответы остались"
              >
                обезличена
              </span>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
    <Pager
      v-if="total > LIMIT"
      class="pager"
      :page="page"
      :pages="pages"
      :has-next="hasNext"
      :disabled="loading"
      @change="goPage"
    />
  </template>
</template>

<style scoped>
.tabs {
  margin-bottom: var(--s-5);
}
.toolbar {
  display: flex;
  align-items: center;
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
.seg button:hover {
  color: var(--ink);
}
.seg button.on {
  background: var(--surface);
  color: var(--ink);
  box-shadow: 0 1px 2px rgba(44, 42, 38, 0.08);
}
.count {
  font-size: var(--t-sm);
}
.access {
  margin: calc(-1 * var(--s-2)) 0 var(--s-4);
}
.list {
  font-size: var(--t-sm);
  transition: opacity var(--dur-1) var(--ease-out);
}
.list.dim {
  opacity: 0.6;
}
.clickable {
  cursor: pointer;
}
.ref {
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.who {
  min-width: 180px;
}
.who__name {
  font-weight: 600;
}
.who__mail {
  overflow-wrap: anywhere;
}
.small {
  font-size: var(--t-cap);
}
.nowrap {
  white-space: nowrap;
}
.flags {
  display: flex;
  gap: var(--s-1);
  flex-wrap: wrap;
}
.flag-link {
  text-decoration: none;
}
.flag-link:hover {
  text-decoration: underline;
}
.pager {
  margin-top: var(--s-4);
}
@media (max-width: 720px) {
  .seg button {
    min-height: 40px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .list,
  .seg button {
    transition: none;
  }
}
</style>
