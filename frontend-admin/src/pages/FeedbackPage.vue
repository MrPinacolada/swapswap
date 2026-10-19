<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import { listFeedback, replyFeedback, REPLY_MAX, setFeedbackStatus } from '../api/feedback'
import { fmtDate } from '../lib/format'
import { toast } from '../stores/toast'
import type { AdminFeedbackItem, FeedbackKind, FeedbackStatus } from '../types'

/**
 * D-72: очередь «Написать нам». Открытые (NEW+SEEN) по умолчанию; статус двигается только вперёд.
 *
 * Карточками, а не таблицей, как было раньше: в обращении теперь живут переписка и поле ввода, а
 * шестая колонка таблицы под ветку ответов и textarea не растягивается. Тот же приём и по той же
 * причине — в LiveItemsTab: форма должна стоять вплотную к тому, на что отвечаешь.
 */

const tab = ref<'open' | 'done'>('open')
const kindFilter = ref<FeedbackKind | ''>('')
const rows = ref<AdminFeedbackItem[]>([])
const loading = ref(true)
const busy = ref(false)
// Отправка ответа — по обращению, а не глобально: пока уходит один ответ, соседние не блокируем.
const sending = reactive<Record<number, boolean>>({})
// Черновики нарочно живут ОТДЕЛЬНО от rows и ключуются id обращения: список перечитывается после
// смены статуса, и набранный, но не отправленный текст не должен исчезать вместе со строкой.
const drafts = reactive<Record<number, string>>({})

const KIND: Record<FeedbackKind, string> = {
  BUG: 'Баг',
  WISH: 'Пожелание',
  OTHER: 'Другое',
  AI_IMAGE: 'Жалоба на картинку',
}
const STATUS: Record<FeedbackStatus, string> = { NEW: 'Новое', SEEN: 'В работе', DONE: 'Закрыто' }

function draft(r: AdminFeedbackItem): string {
  return (drafts[r.id] ?? '').trim()
}
function replies(r: AdminFeedbackItem): AdminFeedbackItem['replies'] {
  // Бэк отдаёт replies всегда; страховка на случай, если фронт уедет раньше бэка — пустая ветка
  // читается как «не отвечали», а падение шаблона снесло бы всю очередь.
  return r.replies ?? []
}

// `silent` — перечитать список, не гася его спиннером: после успешной отправки ответа гасить
// очередь нечестно, работа уже сделана и моргание читается как сбой.
async function load(silent = false): Promise<void> {
  if (!silent) loading.value = true
  try {
    rows.value = await listFeedback({
      status: tab.value === 'done' ? 'DONE' : undefined,
      kind: kindFilter.value || undefined,
    })
    for (const r of rows.value) drafts[r.id] ??= ''
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
function switchTab(next: 'open' | 'done'): void {
  if (tab.value === next) return
  tab.value = next
  void load()
}
onMounted(load)

async function move(r: AdminFeedbackItem, status: FeedbackStatus): Promise<void> {
  // Закрыть, не написав ни слова, по-прежнему можно — но не молча. Решает модератор.
  // Удалённый аккаунт из предупреждения исключён намеренно: там человек не увидит ни ответа, ни
  // «Учли, спасибо», и пугать сухой отпиской нечем — предупреждение было бы просто неправдой.
  if (status === 'DONE' && !replies(r).length && !r.user_deleted) {
    const ok = confirm(
      'Закрыть без ответа? В приложении человек увидит только «Учли, спасибо» — и ни слова о том, что с его сообщением стало.',
    )
    if (!ok) return
  }
  busy.value = true
  try {
    await setFeedbackStatus(r.id, status)
    toast.ok(status === 'DONE' ? 'Закрыто' : 'В работе')
    await load()
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function send(r: AdminFeedbackItem): Promise<void> {
  const text = draft(r)
  if (!text || sending[r.id]) return
  sending[r.id] = true
  try {
    const created = await replyFeedback(r.id, text)
    drafts[r.id] = ''
    toast.ok('Ответ отправлен')
    // Бэк на ответе сам переводит NEW → SEEN, а закрытое не трогает. Повторяем это локально,
    // чтобы бейдж не врал до следующего перечитывания.
    // Статус берём из ответа сервера (он и есть источник правды после вставки), а не угадываем
    // локально: бэк сам двигает NEW → SEEN на ответе, и повторять эту логику здесь — способ
    // однажды разойтись с ним.
    if (created?.status) r.status = created.status
    else if (r.status === 'NEW') r.status = 'SEEN'
    if (created) r.replies = [...replies(r), created]
    else await load(true)
  } catch (e) {
    // Текст черновика чистим ТОЛЬКО после успеха: набранный ответ не должен пропасть из-за 500.
    toast.err(e)
  } finally {
    sending[r.id] = false
  }
}
</script>

<template>
  <div class="page-head">
    <h1>Обратная связь</h1>
    <div class="tabs">
      <button class="btn small" :class="tab === 'open' ? '' : 'ghost'" type="button" @click="switchTab('open')">
        Открытые
      </button>
      <button class="btn small" :class="tab === 'done' ? '' : 'ghost'" type="button" @click="switchTab('done')">
        Закрытые
      </button>
      <select class="select" v-model="kindFilter" @change="load()">
        <option value="">Все типы</option>
        <option value="BUG">Баги</option>
        <option value="WISH">Пожелания</option>
        <option value="OTHER">Другое</option>
        <option value="AI_IMAGE">Жалобы на картинку</option>
      </select>
    </div>
  </div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!rows.length" class="empty">
    {{ tab === 'done' ? 'Закрытых обращений нет.' : 'Открытых обращений нет.' }}
  </div>
  <ul v-else class="list">
    <li v-for="r in rows" :key="r.id" class="card item">
      <div class="head">
        <div class="who">
          <div class="marks">
            <span class="badge grey">{{ KIND[r.kind] }}</span>
            <span class="badge" :class="r.status === 'NEW' ? 'danger' : 'grey'">{{ STATUS[r.status] }}</span>
            <!-- Ответы видно до раскрытия карточки: иначе второй модератор ответит вторым. -->
            <span v-if="replies(r).length" class="badge green">Ответов: {{ replies(r).length }}</span>
            <span v-if="r.user_deleted" class="badge danger">Аккаунт удалён</span>
          </div>
          <div class="meta muted">
            {{ r.user_name ?? '—' }} #{{ r.user_id }} · {{ r.app_version ?? 'версия —'
            }}<span v-if="r.platform"> · {{ r.platform }}</span> · {{ fmtDate(r.created_at) }}
          </div>
        </div>
        <div v-if="r.status !== 'DONE'" class="actions">
          <button v-if="r.status === 'NEW'" class="btn small ghost" type="button" :disabled="busy" @click="move(r, 'SEEN')">
            В работу
          </button>
          <button class="btn small" type="button" :disabled="busy" @click="move(r, 'DONE')">Закрыть</button>
        </div>
      </div>

      <p class="note">{{ r.text }}</p>

      <div v-if="replies(r).length" class="thread">
        <div v-for="rep in replies(r)" :key="rep.id" class="reply">
          <div class="reply-head muted">{{ rep.author_name ?? '—' }} · {{ fmtDate(rep.created_at) }}</div>
          <p class="reply-text">{{ rep.text }}</p>
        </div>
      </div>

      <form class="form" @submit.prevent="send(r)">
        <!-- Предупреждение стоит вплотную к полю, а не в шапке страницы: модератор должен увидеть
             его до того, как потратит время на ответ, который никто не прочитает. Поле при этом
             рабочее — ответ может понадобиться для истории. -->
        <p v-if="r.user_deleted" class="cost">
          Аккаунт удалён — войти человек больше не может, ответ он не увидит. Пиши, только если он
          нужен для истории.
        </p>
        <div class="field">
          <label :for="`reply-${r.id}`">Ответ</label>
          <textarea
            :id="`reply-${r.id}`"
            v-model="drafts[r.id]"
            :maxlength="REPLY_MAX"
            placeholder="Человек прочитает это в приложении. Коротко и по делу."
          />
          <span class="hint">{{ draft(r).length }} / {{ REPLY_MAX }}</span>
        </div>
        <div class="actions">
          <button class="btn small" type="submit" :disabled="!draft(r) || sending[r.id]">Ответить</button>
          <span v-if="r.status === 'DONE'" class="hint">Обращение закрыто — ответить можно, статус не изменится.</span>
          <span v-else-if="!replies(r).length" class="hint">Пока не отвечали.</span>
        </div>
      </form>
    </li>
  </ul>
</template>

<style scoped>
.tabs {
  display: flex;
  gap: 8px;
  align-items: center;
}
.select {
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--ink);
  font: inherit;
  width: auto;
}
.list {
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.item {
  padding: 16px 18px;
}
.head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
}
.who {
  flex: 1;
  min-width: 0;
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
.note {
  margin-top: 12px;
  white-space: pre-wrap;
  max-width: 70ch;
}
.thread {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-width: 70ch;
}
.reply {
  background: var(--surface-sunk);
  border-radius: var(--r-sm);
  padding: 10px 12px;
}
.reply-head {
  font-size: 12px;
  font-weight: 600;
  margin-bottom: 4px;
}
.reply-text {
  font-size: 14px;
  white-space: pre-wrap;
}
.form {
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
  max-width: 70ch;
}
.cost {
  background: var(--danger-tint);
  color: var(--ink);
  border-radius: var(--r-sm);
  padding: 10px 12px;
  margin-bottom: 16px;
  font-size: 13px;
  line-height: 1.5;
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
</style>
