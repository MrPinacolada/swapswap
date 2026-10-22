<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  listStylistReports,
  resolveStylistReport,
  type StylistReportItem,
  type StylistReportLook,
  type StylistReportReason,
  type StylistReportStatus,
} from '../api/stylistReports'
import { fmtDate, plural } from '../lib/format'
import { toast } from '../stores/toast'
import { EmptyState, Pager } from './ui'

/**
 * «Жалобы» → «Нить» (волна 4, 5.3): жалобы на ответы Нити снимком — вопрос, ответ, образы словами,
 * модель и версия промпта. «Разобрано» — посмотрели, править нечего; «Исправлено» — поправили
 * промпт, проверку или шаблон. Каждое открытие очереди бэк пишет в журнал CRM: в снимке переписка.
 */
const LIMIT = 20
const NOTE_MAX = 500

const status = ref<StylistReportStatus>('new')
const page = ref(1)
const rows = ref<StylistReportItem[]>([])
const total = ref(0)
const loading = ref(false)
const loaded = ref(false)
const loadFailed = ref(false)
const busy = ref(false)
const notes = reactive<Record<number, string>>({})

const FILTERS: { v: StylistReportStatus; l: string }[] = [
  { v: 'new', l: 'Новые' },
  { v: 'reviewed', l: 'Разобранные' },
  { v: 'actioned', l: 'Исправленные' },
]
const REASON: Record<StylistReportReason, string> = {
  body_health: 'Про фигуру, вес или здоровье',
  offensive: 'Обидно или грубо',
  wrong: 'Неправда или не по вопросу',
  ads: 'Слишком навязывает покупки',
  other: 'Другое',
}
const STATUS: Record<StylistReportStatus, string> = {
  new: 'Новая',
  reviewed: 'Разобрано',
  actioned: 'Исправлено',
}
const EMPTY: Record<StylistReportStatus, string> = {
  new: 'Новых жалоб на Нить нет.',
  reviewed: 'Разобранных жалоб нет.',
  actioned: 'Исправленных жалоб нет.',
}

const pages = computed(() => Math.max(1, Math.ceil(total.value / LIMIT)))
const hasNext = computed(() => page.value < pages.value)

function lookLine(look: StylistReportLook): string {
  if ('shop_line' in look) return `Где взять: ${look.shop_line ?? '—'}`
  return look.members.map((m) => (m.role === 'shop' ? `${m.word} (магазин)` : m.word)).join(' + ')
}

async function load(): Promise<void> {
  loading.value = true
  loadFailed.value = false
  try {
    const res = await listStylistReports(status.value, page.value, LIMIT)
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
function setStatus(next: StylistReportStatus): void {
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

async function resolve(r: StylistReportItem, next: 'reviewed' | 'actioned'): Promise<void> {
  busy.value = true
  try {
    await resolveStylistReport(r.id, next, (notes[r.id] ?? r.note ?? '').trim() || null)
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
    hint="Жалоба появляется здесь, когда человек выбирает «Плохой ответ» на ответе Нити. Хранится 90 дней."
  />
  <template v-else>
    <ul class="list" :class="{ dim: loading }">
      <li v-for="r in rows" :key="r.id" class="card item">
        <div class="head">
          <div class="who">
            <div class="marks">
              <span class="badge" :class="r.reason === 'body_health' ? 'danger' : 'grey'">{{ REASON[r.reason] }}</span>
              <span v-if="r.status !== 'new'" class="badge green">{{ STATUS[r.status] }}</span>
              <span v-if="r.user_id == null" class="badge grey">Аккаунт удалён</span>
            </div>
            <div class="meta muted">
              №{{ r.id }}<span v-if="r.user_id != null"> · #{{ r.user_id }}</span> · {{ fmtDate(r.created_at) }}
              · {{ r.model ?? 'модель —' }} · {{ r.prompt_v ?? 'промпт —' }}
            </div>
          </div>
        </div>

        <p v-if="r.comment" class="comment">«{{ r.comment }}»</p>

        <div class="thread">
          <div class="msg">
            <div class="msg-head muted">Вопрос</div>
            <p class="msg-text">{{ r.question_text ?? '—' }}</p>
          </div>
          <div class="msg nit">
            <div class="msg-head muted">Ответ Нити</div>
            <p class="msg-text">{{ r.answer_text ?? '—' }}</p>
            <ul v-if="r.answer_looks.length" class="looks">
              <li v-for="(look, i) in r.answer_looks" :key="i">{{ lookLine(look) }}</li>
            </ul>
          </div>
        </div>

        <form class="form" @submit.prevent>
          <div class="field">
            <label :for="`nit-note-${r.id}`">Заметка</label>
            <textarea
              :id="`nit-note-${r.id}`"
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
            <span v-if="r.reviewed_at" class="hint">
              {{ STATUS[r.status] }} · #{{ r.reviewed_by }} · {{ fmtDate(r.reviewed_at) }}
            </span>
          </div>
        </form>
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
.who {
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
  margin-top: 12px;
  max-width: 70ch;
  white-space: pre-wrap;
}
.thread {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-width: 70ch;
}
.msg {
  background: var(--surface-sunk);
  border-radius: var(--r-sm);
  padding: 10px 12px;
}
.msg.nit {
  background: var(--surface);
  border: 1px solid var(--line);
}
.msg-head {
  font-size: 12px;
  font-weight: 600;
  margin-bottom: 4px;
}
.msg-text {
  font-size: 14px;
  white-space: pre-wrap;
}
.looks {
  margin-top: 8px;
  padding-left: 18px;
  font-size: 13px;
  color: var(--muted);
}
.form {
  margin-top: 16px;
  padding-top: 16px;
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
