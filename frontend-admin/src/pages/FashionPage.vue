<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { getFashion, rebuildTrends, saveGuide, type FashionOverview } from '../api/fashion'
import FashionPhrases from '../components/fashion/FashionPhrases.vue'
import FashionTrends from '../components/fashion/FashionTrends.vue'
import { EmptyState, PageHeader, Section, SubNav } from '../components/ui'
import { fmtForDate, fmtMsk } from '../lib/autopost'
import { SOURCE_LABEL, SOURCE_STATUS, axisLabel, fmtAuthor, valueLabel } from '../lib/fashion'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'

/**
 * §17.6 «Мода»: сезонный гайд стилиста, тренды недели, взятые акценты, словарь фраз и сбор.
 * Смотрят все модераторы; править (гайд, выключатели, словарь, пересборка) может только
 * супер-админ, бэк сам отвечает 403. Чисел Wordstat на странице нет (license-гейт 17.8).
 */
type Tab = 'trends' | 'guide' | 'looks' | 'phrases' | 'sources'
const TABS: Tab[] = ['trends', 'guide', 'looks', 'phrases', 'sources']

const route = useRoute()
const router = useRouter()

function tabFrom(v: unknown): Tab {
  return TABS.includes(v as Tab) ? (v as Tab) : 'trends'
}
const tab = ref<Tab>(tabFrom(route.query.tab))
watch(
  () => route.query.tab,
  (v) => {
    tab.value = tabFrom(v)
  },
)
function setTab(k: string): void {
  const next = tabFrom(k)
  if (next === tab.value) return
  tab.value = next
  void router.replace({ query: next === 'trends' ? {} : { tab: next } })
}

const canEdit = computed(() => auth.isSuperadmin)

const data = ref<FashionOverview | null>(null)
const loading = ref(false)
const loadFailed = ref(false)

const guideText = ref('')
const guideSaving = ref(false)
const guideDirty = computed(() => guideText.value !== (data.value?.guide?.text ?? ''))

async function load(): Promise<void> {
  loading.value = true
  try {
    const next = await getFashion()
    // Несохранённую правку гайда не затираем повторной загрузкой.
    if (!data.value || !guideDirty.value) guideText.value = next.guide?.text ?? ''
    data.value = next
    loadFailed.value = false
  } catch (e) {
    loadFailed.value = !data.value
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

const sourceIssues = computed(
  () => data.value?.sources.filter((s) => s.status === 'error' || s.status === 'no_key').length ?? 0,
)
const tabs = computed(() => [
  { key: 'trends', label: 'Тренды' },
  { key: 'guide', label: 'Сезонный гайд' },
  { key: 'looks', label: 'Образы' },
  { key: 'phrases', label: 'Словарь фраз' },
  { key: 'sources', label: 'Сбор', badge: sourceIssues.value || undefined },
])

// ── Гайд ──────────────────────────────────────────────────────────────────────────────────────

async function submitGuide(): Promise<void> {
  if (!canEdit.value || guideSaving.value || !guideDirty.value || !guideText.value.trim()) return
  guideSaving.value = true
  try {
    const g = await saveGuide(guideText.value)
    guideText.value = g.text
    toast.ok('Гайд сохранён, стилист возьмёт его со следующего образа')
    // История версий и «кто правил» приходят только в общем ответе.
    await load()
  } catch (e) {
    toast.err(e)
  } finally {
    guideSaving.value = false
  }
}
function resetGuide(): void {
  guideText.value = data.value?.guide?.text ?? ''
}

// ── Пересборка трендов ───────────────────────────────────────────────────────────────────────

const rebuilding = ref(false)
async function rebuild(): Promise<void> {
  if (!canEdit.value || rebuilding.value || !data.value) return
  if (
    !window.confirm(
      'Пересобрать тренды недели из уже собранных данных? Внешних запросов не будет. Новый набор уйдёт стилисту со следующего образа.',
    )
  )
    return
  rebuilding.value = true
  try {
    data.value.week = await rebuildTrends()
    toast.ok('Тренды пересобраны')
  } catch (e) {
    toast.err(e)
  } finally {
    rebuilding.value = false
  }
}
</script>

<template>
  <PageHeader
    title="Мода"
    subtitle="Что стилист образа дня знает о сезоне и трендах, и что он из этого взял."
  >
    <template #actions>
      <button
        v-if="canEdit && data"
        class="btn small ghost"
        type="button"
        :disabled="rebuilding"
        @click="rebuild"
      >
        {{ rebuilding ? 'Пересобираем…' : 'Пересобрать тренды' }}
      </button>
    </template>
  </PageHeader>

  <div v-if="loading && !data" class="row"><div class="spinner" /></div>
  <EmptyState v-else-if="loadFailed" text="Не удалось загрузить раздел.">
    <button class="btn small ghost" type="button" @click="load">Повторить</button>
  </EmptyState>
  <template v-else-if="data">
    <p v-if="!data.enabled" class="banner" role="status">
      Сбор трендов выключен (FASHION_TRENDS_ENABLED). Справочник и сезонный гайд стилист получает
      всё равно, трендов в образе нет.
    </p>

    <SubNav :items="tabs" :model-value="tab" aria-label="Разделы моды" class="tabs" @update:model-value="setTab" />

    <!-- 2. Тренды недели -->
    <FashionTrends v-if="tab === 'trends'" :week="data.week" :enabled="data.enabled" :can-edit="canEdit" />

    <!-- 1. Сезонный гайд -->
    <div v-else-if="tab === 'guide'" class="page-body">
      <EmptyState
        v-if="!data.guide && !canEdit"
        text="Сезонного гайда пока нет."
        hint="Стилист работает по общему справочнику. Гайд пишет владелец."
      />
      <Section
        v-else
        title="Сезонный гайд"
        :meta="
          data.guide
            ? `правил ${fmtAuthor(data.guide.updated_by)}, ${fmtMsk(data.guide.updated_at)}`
            : 'ещё не написан'
        "
      >
        <form class="guide" @submit.prevent="submitGuide">
          <label for="guide-text" class="sr-only">Текст гайда</label>
          <textarea
            id="guide-text"
            v-model="guideText"
            rows="18"
            :readonly="!canEdit"
            :placeholder="
              canEdit ? 'Что носят в этом сезоне: цвета, принты, посадки, длины, материалы. Без брендов и цитат.' : ''
            "
          />
          <div v-if="canEdit" class="guide__actions">
            <button class="btn small" type="submit" :disabled="!guideDirty || !guideText.trim() || guideSaving">
              {{ guideSaving ? 'Сохраняем…' : 'Сохранить' }}
            </button>
            <button v-if="guideDirty" class="btn small ghost" type="button" :disabled="guideSaving" @click="resetGuide">
              Отменить правку
            </button>
            <span v-if="guideDirty" class="muted cap">Есть несохранённые изменения</span>
          </div>
        </form>
        <template #explain>
          Идёт в системный промпт стилиста после справочника. Одна активная версия; прошлые остаются
          в истории ниже. Без длинных тире: модель их повторяет.
        </template>
      </Section>

      <Section v-if="data.guide_history.length" title="Прошлые версии">
        <ul class="history">
          <li v-for="v in data.guide_history" :key="v.id">
            <span class="history__when">{{ fmtMsk(v.updated_at) }}</span>
            <span class="muted">{{ fmtAuthor(v.updated_by) }}</span>
            <span class="history__preview">{{ v.preview }}</span>
          </li>
        </ul>
      </Section>
    </div>

    <!-- 3. Образы -->
    <div v-else-if="tab === 'looks'" class="page-body">
      <EmptyState
        v-if="!data.looks.length"
        text="Образов дня пока нет."
        hint="Здесь появятся последние посты: какие вещи собрал стилист и какие тренды он взял."
      />
      <ul v-else class="looks">
        <li v-for="l in data.looks" :key="l.post_id" class="card look">
          <div class="look__head">
            <span class="look__date">{{ fmtForDate(l.for_date) || 'без даты' }}</span>
            <span class="muted cap">пост #{{ l.post_id }}</span>
            <span v-if="l.mood" class="badge rose">{{ l.mood }}</span>
          </div>
          <ul class="look__items">
            <li v-for="(it, i) in l.items" :key="i">
              {{ it.title ?? 'товар удалён' }}<span v-if="it.category" class="muted"> · {{ it.category }}</span>
            </li>
          </ul>
          <div class="look__accents">
            <span class="muted cap">Акценты:</span>
            <template v-if="l.accents.length">
              <span v-for="a in l.accents" :key="`${a.axis}:${a.value}`" class="chip">
                {{ axisLabel(a.axis) }}: {{ valueLabel(a.axis, a.value) }}
              </span>
            </template>
            <span v-else class="muted cap">не брал</span>
          </div>
          <p v-if="l.why" class="look__why">{{ l.why }}</p>
        </li>
      </ul>
    </div>

    <!-- 4. Словарь фраз -->
    <FashionPhrases v-else-if="tab === 'phrases'" :can-edit="canEdit" />

    <!-- 5. Сбор -->
    <div v-else class="page-body">
      <Section title="Сбор сигналов" meta="новая неделя с ночи на понедельник по Москве, недобранное каждый час">
        <EmptyState v-if="!data.sources.length" text="Сбор ещё ни разу не запускался." />
        <table v-else class="table sources">
          <thead>
            <tr>
              <th>Источник</th>
              <th>Последний прогон</th>
              <th>Статус</th>
              <th>Сообщение</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in data.sources" :key="s.source">
              <td>
                <div class="src__name">{{ SOURCE_LABEL[s.source]?.name ?? s.source }}</div>
                <div class="muted cap">{{ SOURCE_LABEL[s.source]?.what }}</div>
              </td>
              <td class="num">{{ s.last_run_at ? fmtMsk(s.last_run_at) : 'не было' }}</td>
              <td>
                <span class="badge" :class="SOURCE_STATUS[s.status]?.cls ?? 'grey'">
                  {{ SOURCE_STATUS[s.status]?.label ?? s.status }}
                </span>
              </td>
              <td class="src__msg">{{ s.message ?? '' }}</td>
            </tr>
          </tbody>
        </table>
        <template #explain>
          Ошибка или нет ключа у одного источника не мешает остальным: его вес в итоге делится между
          теми, что ответили. «Пересобрать тренды» в шапке считает заново из уже собранных данных.
        </template>
      </Section>
    </div>
  </template>
</template>

<style scoped>
.banner {
  margin-bottom: var(--s-4);
  padding: var(--s-3) var(--s-4);
  border-radius: var(--r-md);
  background: var(--warn-tint);
  color: var(--warn);
  font-size: var(--t-sm);
  font-weight: 600;
  max-width: 80ch;
}
.tabs {
  margin-bottom: var(--s-5);
}
.cap {
  font-size: var(--t-cap);
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
}
.guide {
  display: grid;
  gap: var(--s-3);
}
.guide textarea {
  min-height: 320px;
  line-height: 1.55;
  max-width: 88ch;
}
.guide textarea[readonly] {
  background: var(--surface-sunk);
}
.guide__actions {
  display: flex;
  align-items: center;
  gap: var(--s-2);
  flex-wrap: wrap;
}
.history {
  list-style: none;
  padding: 0;
  display: grid;
}
.history li {
  display: grid;
  grid-template-columns: max-content max-content minmax(0, 1fr);
  gap: var(--s-3);
  align-items: baseline;
  padding: var(--s-2) 0;
  border-bottom: 1px solid var(--line);
  font-size: var(--t-sm);
}
.history li:last-child {
  border-bottom: none;
}
.history__when {
  font-variant-numeric: tabular-nums;
}
.history__preview {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.looks {
  list-style: none;
  padding: 0;
  display: grid;
  gap: var(--s-3);
}
.look {
  display: grid;
  gap: var(--s-2);
}
.look__head {
  display: flex;
  align-items: center;
  gap: var(--s-2);
  flex-wrap: wrap;
}
.look__date {
  font-weight: 700;
}
.look__items {
  padding-left: 1.1em;
  font-size: var(--t-sm);
}
.look__accents {
  display: flex;
  align-items: center;
  gap: var(--s-2);
  flex-wrap: wrap;
}
.chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 10px;
  border-radius: var(--r-pill);
  background: var(--give-tint);
  color: var(--give-deep);
  font-size: var(--t-cap);
  font-weight: 700;
}
.look__why {
  font-size: var(--t-sm);
  color: var(--muted);
  max-width: 72ch;
  text-wrap: pretty;
}
.sources {
  font-size: var(--t-sm);
}
.src__name {
  font-weight: 600;
}
.src__msg {
  max-width: 48ch;
  white-space: normal;
  overflow-wrap: anywhere;
}
@media (max-width: 720px) {
  .history li {
    grid-template-columns: 1fr;
    gap: 2px;
  }
  .history__preview {
    white-space: normal;
  }
}
</style>
