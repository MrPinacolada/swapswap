<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import { listTextTemplates, updateTextTemplate, type AutopostKind, type AutopostTextTemplate } from '../api/autopost'
import { EmptyState, PageHeader, SubNav } from '../components/ui'
import { AUTOPOST_KINDS, AUTOPOST_SUBNAV, KIND_LABEL, captionLength, fmtMsk, isAutopostKind } from '../lib/autopost'
import { plural } from '../lib/format'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'

/**
 * §7 «Шаблоны текста». Модераторы смотрят, правит только супер-админ (бэк сам отвечает 403).
 * Генератор берёт случайный АКТИВНЫЙ шаблон вида, не тот же, что в прошлый раз (§8): поэтому
 * переключатель «активен» здесь важнее архива, архив — чтобы убрать шаблон с глаз совсем.
 */
const route = useRoute()
const router = useRouter()

function kindFromQuery(v: unknown): AutopostKind {
  return isAutopostKind(v) ? v : 'daily_look'
}

const kind = ref<AutopostKind>(kindFromQuery(route.query.kind))
const archived = ref(route.query.archived === '1')
const rows = ref<AutopostTextTemplate[]>([])
const loading = ref(false)
const loaded = ref(false)
const loadFailed = ref(false)
const busyId = ref<number | null>(null)

/** Вкладки видов: «Звёзды» — как в подменю раздела (§18.7). */
const kindTabs = computed(() =>
  AUTOPOST_KINDS.map((k) => ({ key: k, label: k === 'zodiac_look' ? 'Звёзды' : KIND_LABEL[k] })),
)
const activeCount = computed(() => rows.value.filter((r) => r.is_active).length)

async function load(): Promise<void> {
  loading.value = true
  try {
    rows.value = await listTextTemplates({ kind: kind.value, archived: archived.value })
    loaded.value = true
    loadFailed.value = false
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
  if (kind.value !== 'daily_look') q.kind = kind.value
  if (archived.value) q.archived = '1'
  void router.replace({ query: q })
}
function setKind(k: string): void {
  const next = kindFromQuery(k)
  if (next === kind.value) return
  kind.value = next
  syncQuery()
  void load()
}
function setArchived(v: boolean): void {
  if (v === archived.value) return
  archived.value = v
  syncQuery()
  void load()
}
watch(
  () => [route.query.kind, route.query.archived],
  ([k, a]) => {
    const nk = kindFromQuery(k)
    const na = a === '1'
    if (nk !== kind.value || na !== archived.value) {
      kind.value = nk
      archived.value = na
      void load()
    }
  },
)

async function patch(
  r: AutopostTextTemplate,
  body: { is_active?: boolean; archived?: boolean },
  ok: string,
): Promise<void> {
  if (busyId.value !== null) return
  busyId.value = r.id
  try {
    const next = await updateTextTemplate(r.id, body)
    const leaves = body.archived !== undefined && body.archived !== archived.value
    rows.value = leaves ? rows.value.filter((x) => x.id !== r.id) : rows.value.map((x) => (x.id === r.id ? next : x))
    toast.ok(ok)
  } catch (e) {
    toast.err(e)
  } finally {
    busyId.value = null
  }
}

function toggleActive(r: AutopostTextTemplate): void {
  if (r.is_active && activeCount.value <= 1) {
    if (!window.confirm('Это последний активный шаблон этого вида. Без активных шаблонов посты собираться не будут. Выключить?')) return
  }
  void patch(r, { is_active: !r.is_active }, r.is_active ? 'Шаблон выключен' : 'Шаблон включён')
}
function archive(r: AutopostTextTemplate): void {
  if (!window.confirm(`Убрать «${r.name}» в архив? Генератор перестанет его брать.`)) return
  void patch(r, { archived: true, is_active: false }, 'Шаблон в архиве')
}
function unarchive(r: AutopostTextTemplate): void {
  void patch(r, { archived: false }, 'Шаблон вернулся из архива, он выключен')
}
</script>

<template>
  <PageHeader
    title="Автопостинг"
    subtitle="Шаблоны подписи к постам. Генератор берёт случайный активный шаблон, не тот же, что в прошлый раз."
  >
    <template #actions>
      <RouterLink
        v-if="auth.isSuperadmin"
        class="btn small"
        :to="{ path: '/autopost/text-templates/new', query: { kind } }"
      >
        Новый шаблон
      </RouterLink>
    </template>
  </PageHeader>
  <SubNav :items="AUTOPOST_SUBNAV" aria-label="Разделы автопостинга" class="section-nav" />

  <div class="toolbar">
    <SubNav :items="kindTabs" :model-value="kind" aria-label="Вид поста" @update:model-value="setKind" />
    <div class="seg" role="group" aria-label="Активные или архив">
      <button type="button" :aria-pressed="!archived" :class="{ on: !archived }" @click="setArchived(false)">
        Рабочие
      </button>
      <button type="button" :aria-pressed="archived" :class="{ on: archived }" @click="setArchived(true)">Архив</button>
    </div>
  </div>
  <p v-if="!auth.isSuperadmin" class="readonly muted">Шаблоны правит владелец. Здесь их можно посмотреть.</p>
  <p v-else-if="loaded && !archived && rows.length && activeCount === 0" class="warn-line" role="status">
    Ни одного активного шаблона: посты этого вида собираться не будут.
  </p>

  <div v-if="loading && !rows.length" class="row"><div class="spinner" /></div>
  <EmptyState v-else-if="loadFailed" text="Не удалось загрузить шаблоны.">
    <button class="btn small ghost" type="button" @click="load">Повторить</button>
  </EmptyState>
  <EmptyState
    v-else-if="loaded && !rows.length"
    :text="archived ? 'В архиве пусто.' : 'Шаблонов этого вида пока нет.'"
    :hint="archived ? undefined : 'Без шаблона генератор не соберёт пост этого вида.'"
  >
    <RouterLink
      v-if="!archived && auth.isSuperadmin"
      class="btn small"
      :to="{ path: '/autopost/text-templates/new', query: { kind } }"
    >
      Создать шаблон
    </RouterLink>
  </EmptyState>
  <template v-else>
    <p class="count muted">{{ plural(rows.length, 'шаблон', 'шаблона', 'шаблонов') }}</p>
    <ul class="tpl-list" :class="{ dim: loading }">
      <li v-for="r in rows" :key="r.id" class="card tpl">
        <div class="tpl__main">
          <div class="tpl__head">
            <RouterLink :to="`/autopost/text-templates/${r.id}`" class="tpl__name">{{ r.name }}</RouterLink>
            <!-- §18.4: сезонный пост берёт шаблон с этой меткой, остальные дни рубрики — без неё. -->
            <span v-if="r.occasion === 'season'" class="badge rose" title="Для поста в день смены знака">сезон</span>
            <span v-if="r.archived_at" class="badge grey">в архиве</span>
            <span v-else class="badge" :class="r.is_active ? 'green' : 'grey'">
              {{ r.is_active ? 'активен' : 'выключен' }}
            </span>
          </div>
          <p class="tpl__body">{{ r.body }}</p>
          <p class="cap muted">
            ~{{ captionLength(r.body) }} символов без подстановки
            · изменён {{ fmtMsk(r.updated_at) }}<template v-if="r.updated_by">, {{ r.updated_by }}</template>
          </p>
        </div>
        <div class="tpl__actions">
          <RouterLink :to="`/autopost/text-templates/${r.id}`" class="btn small ghost">
            {{ auth.isSuperadmin && !r.archived_at ? 'Изменить' : 'Открыть' }}
          </RouterLink>
          <template v-if="auth.isSuperadmin">
            <template v-if="!r.archived_at">
              <button class="btn small ghost" type="button" :disabled="busyId !== null" @click="toggleActive(r)">
                {{ r.is_active ? 'Выключить' : 'Включить' }}
              </button>
              <button class="btn small ghost" type="button" :disabled="busyId !== null" @click="archive(r)">В архив</button>
            </template>
            <button v-else class="btn small ghost" type="button" :disabled="busyId !== null" @click="unarchive(r)">
              Вернуть из архива
            </button>
          </template>
        </div>
      </li>
    </ul>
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
}
.seg button.on {
  background: var(--surface);
  color: var(--ink);
  box-shadow: 0 1px 2px rgba(44, 42, 38, 0.08);
}
.readonly,
.warn-line {
  font-size: var(--t-sm);
  margin-bottom: var(--s-4);
}
.warn-line {
  color: var(--warn);
  font-weight: 600;
}
.count {
  font-size: var(--t-sm);
  margin-bottom: var(--s-3);
}
.tpl-list {
  list-style: none;
  padding: 0;
  display: grid;
  gap: var(--s-3);
  transition: opacity var(--dur-1) var(--ease-out);
}
.tpl-list.dim {
  opacity: 0.6;
}
.tpl {
  display: flex;
  gap: var(--s-4);
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
}
.tpl__main {
  display: grid;
  gap: var(--s-2);
  flex: 1 1 380px;
  min-width: 0;
}
.tpl__head {
  display: flex;
  align-items: center;
  gap: var(--s-2);
  flex-wrap: wrap;
}
.tpl__name {
  font-weight: 700;
  color: var(--ink);
  text-decoration: none;
}
.tpl__name:hover {
  text-decoration: underline;
}
.tpl__body {
  font-size: var(--t-sm);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-width: 72ch;
  color: var(--ink);
}
.cap {
  font-size: var(--t-cap);
}
.tpl__actions {
  display: flex;
  gap: var(--s-2);
  flex-wrap: wrap;
}
@media (max-width: 720px) {
  .seg button {
    min-height: 40px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .tpl-list {
    transition: none;
  }
}
</style>
