<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  listMoodReports,
  resolveMoodReport,
  type MoodReportItem,
  type MoodReportReason,
  type MoodReportStatus,
} from '../api/moodReports'
import { fmtDate, plural } from '../lib/format'
import { toast } from '../stores/toast'
import { EmptyState, Pager } from './ui'

/**
 * «Жалобы» → «Мудборд» (волна 5, 9.4): жалобы на коллаж снимком — картинка, причина, комментарий,
 * модель. «Разобрано» — посмотрели, править нечего; «Исправлено» — поправили текст для модели,
 * референсы или проверку. Коллаж с её лицом видит только супер-админ (владелец 23.10, как фото анкеты
 * D-182): остальным бэк отдаёт жалобу без картинки. Каждое открытие очереди пишется в журнал CRM.
 */
const LIMIT = 20
const NOTE_MAX = 500

const status = ref<MoodReportStatus>('new')
const page = ref(1)
const rows = ref<MoodReportItem[]>([])
const total = ref(0)
const loading = ref(false)
const loaded = ref(false)
const loadFailed = ref(false)
const busy = ref(false)
const notes = reactive<Record<number, string>>({})

const FILTERS: { v: MoodReportStatus; l: string }[] = [
  { v: 'new', l: 'Новые' },
  { v: 'reviewed', l: 'Разобранные' },
  { v: 'actioned', l: 'Исправленные' },
]
const REASON: Record<MoodReportReason, string> = {
  not_me: 'Не похожа на себя, искажена фигура',
  indecent: 'Неприличное',
  someone_else: 'Чужое лицо',
  other: 'Другое',
}
const STATUS: Record<MoodReportStatus, string> = {
  new: 'Новая',
  reviewed: 'Разобрано',
  actioned: 'Исправлено',
}
const EMPTY: Record<MoodReportStatus, string> = {
  new: 'Новых жалоб на коллаж нет.',
  reviewed: 'Разобранных жалоб нет.',
  actioned: 'Исправленных жалоб нет.',
}

const pages = computed(() => Math.max(1, Math.ceil(total.value / LIMIT)))
const hasNext = computed(() => page.value < pages.value)

async function load(): Promise<void> {
  loading.value = true
  loadFailed.value = false
  try {
    const res = await listMoodReports(status.value, page.value, LIMIT)
    rows.value = res.items
    total.value = res.total
    loaded.value = true
  } catch (e) {
    loadFailed.value = true
    toast.err(e)
  } finally {
    loading.value = false
  }
}
function setStatus(next: MoodReportStatus): void {
  if (status.value === next) return
  status.value = next
  page.value = 1
  void load()
}
function goPage(next: number): void {
  page.value = next
  void load()
}
onMounted(load)

async function resolve(r: MoodReportItem, next: 'reviewed' | 'actioned'): Promise<void> {
  busy.value = true
  try {
    await resolveMoodReport(r.id, next, (notes[r.id] ?? r.note ?? '').trim() || null)
    toast.ok(next === 'actioned' ? 'Отмечено: исправлено' : 'Отмечено: разобрано')
    await load()
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="toolbar">
    <div class="seg" role="group" aria-label="Статус жалобы">
      <button
        v-for="f in FILTERS"
        :key="f.v"
        type="button"
        :aria-pressed="status === f.v"
        :class="{ on: status === f.v }"
        @click="setStatus(f.v)"
      >
        {{ f.l }}
      </button>
    </div>
    <span v-if="loaded && total" class="count muted">{{ plural(total, 'жалоба', 'жалобы', 'жалоб') }}</span>
    <button class="btn small ghost" type="button" :disabled="loading" @click="load">Обновить</button>
  </div>

  <div v-if="loading && !loaded" class="row"><div class="spinner" aria-label="Загружаю жалобы" /></div>
  <EmptyState v-else-if="loadFailed" text="Не удалось загрузить жалобы." hint="Проверь соединение и попробуй ещё раз.">
    <button class="btn small ghost" type="button" @click="load">Повторить</button>
  </EmptyState>
  <EmptyState
    v-else-if="loaded && !rows.length"
    :text="EMPTY[status]"
    hint="Жалоба появляется здесь, когда человек выбирает «Пожаловаться на коллаж» в шторке «Что не так?». Хранится 90 дней."
  />
  <template v-else>
    <ul class="list" :class="{ dim: loading }">
      <li v-for="r in rows" :key="r.id" class="card item">
        <div class="body">
          <a v-if="r.image_url" :href="r.image_url" target="_blank" rel="noopener noreferrer" class="shot">
            <img :src="r.image_url" alt="Коллаж из жалобы" loading="lazy" />
          </a>
          <div v-else class="shot empty">
            {{ r.image_hidden ? 'На коллаже её лицо. Видит только супер-админ.' : 'Коллажа уже нет.' }}
          </div>

          <div class="info">
            <div class="marks">
              <span class="badge" :class="r.reason === 'someone_else' || r.reason === 'indecent' ? 'danger' : 'grey'">
                {{ REASON[r.reason] }}
              </span>
              <span v-if="r.face_used" class="badge grey">С её фото</span>
              <span v-if="r.status !== 'new'" class="badge green">{{ STATUS[r.status] }}</span>
            </div>
            <div class="meta muted">
              №{{ r.id }} · сборка {{ r.build_id }} · {{ fmtDate(r.created_at) }} · {{ r.model ?? 'модель —' }}
            </div>
            <p v-if="r.comment" class="comment">«{{ r.comment }}»</p>

            <form class="form" @submit.prevent>
              <div class="field">
                <label :for="`mood-note-${r.id}`">Заметка</label>
                <textarea
                  :id="`mood-note-${r.id}`"
                  :value="notes[r.id] ?? r.note ?? ''"
                  :maxlength="NOTE_MAX"
                  placeholder="Что поправили или почему править нечего. Видят только операторы."
                  @input="notes[r.id] = ($event.target as HTMLTextAreaElement).value"
                />
              </div>
              <div class="actions">
                <button class="btn small ghost" type="button" :disabled="busy" @click="resolve(r, 'reviewed')">
                  Разобрано
                </button>
                <button class="btn small" type="button" :disabled="busy" @click="resolve(r, 'actioned')">
                  Исправлено
                </button>
                <span v-if="r.reviewed_at" class="hint">{{ STATUS[r.status] }} · {{ fmtDate(r.reviewed_at) }}</span>
              </div>
            </form>
          </div>
        </div>
      </li>
    </ul>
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
.list {
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.list.dim {
  opacity: 0.6;
}
.item {
  padding: 16px 18px;
}
.body {
  display: flex;
  gap: 18px;
  align-items: flex-start;
  flex-wrap: wrap;
}
/* Коллаж 2:3 — как в приложении. */
.shot {
  flex: none;
  width: 160px;
  aspect-ratio: 2 / 3;
  border-radius: var(--r-sm);
  overflow: hidden;
  background: var(--surface-sunk);
}
.shot img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.shot.empty {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
  text-align: center;
  font-size: 13px;
  color: var(--muted);
}
.info {
  flex: 1;
  min-width: 260px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.marks {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.meta {
  font-size: 12px;
}
.comment {
  margin-top: 6px;
  max-width: 70ch;
  white-space: pre-wrap;
}
.form {
  margin-top: 10px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
  max-width: 70ch;
}
.field {
  margin-bottom: 12px;
}
.actions {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
}
.pager {
  margin-top: var(--s-4);
}
</style>
