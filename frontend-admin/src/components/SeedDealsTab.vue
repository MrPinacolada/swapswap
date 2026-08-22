<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'

import {
  acceptDeal,
  cancelDeal,
  declineDeal,
  disputeDeal,
  giverConfirm,
  listChat,
  listDeals,
  listIncoming,
  sendChat,
} from '../api/seedSession'
import SeedThumb from './SeedThumb.vue'
import { fmtDate } from '../lib/format'
import { toast } from '../stores/toast'
import type { SeedChatMessage, SeedDeal, SeedDealStatus, SeedIncoming } from '../types'

// D-86: сделки и чат от имени посевного аккаунта — теми же ручками, что в приложении.
//
// На той стороне живой человек, который ждёт ответа и собирается ехать на встречу. Поэтому здесь
// нет ничего «админского»: тот же двухфазный порядок (принять → «я отдала» → получатель
// подтверждает), те же отказы, тот же чат. Разница только в том, что печатают с клавиатуры.

const props = defineProps<{ selfId: number }>()

const STATUS: Record<SeedDealStatus, { label: string; cls: string }> = {
  REQUESTED: { label: 'Ждёт ответа', cls: 'danger' },
  AGREED: { label: 'Договорились', cls: 'rose' },
  GIVER_CONFIRMED: { label: 'Отдала, ждём получателя', cls: 'rose' },
  DISPUTED: { label: 'Спор', cls: 'danger' },
  COMPLETED: { label: 'Передана', cls: 'green' },
  CANCELLED: { label: 'Отменена', cls: 'grey' },
}
const LIVE: SeedDealStatus[] = ['REQUESTED', 'AGREED', 'GIVER_CONFIRMED', 'DISPUTED']

const incoming = ref<SeedIncoming[]>([])
const deals = ref<SeedDeal[]>([])
const loading = ref(true)
const busy = ref<number | null>(null)
const openId = ref<number | null>(null)
const messages = ref<SeedChatMessage[]>([])
const draft = ref('')
let poll: number | undefined

const live = computed(() => deals.value.filter((d) => LIVE.includes(d.status)))
const done = computed(() => deals.value.filter((d) => !LIVE.includes(d.status)))

async function load(): Promise<void> {
  try {
    const [inc, ds] = await Promise.all([listIncoming(), listDeals()])
    incoming.value = inc
    deals.value = ds
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function openChat(dealId: number): Promise<void> {
  if (openId.value === dealId) {
    closeChat()
    return
  }
  openId.value = dealId
  messages.value = []
  await refreshChat()
  // Вебсокета в CRM нет, а человек на той стороне пишет и ждёт. Опрос раз в 10 секунд — грубо,
  // но честно: лучше небольшая задержка, чем «сообщение пришло, а ты его не увидел».
  window.clearInterval(poll)
  poll = window.setInterval(refreshChat, 10_000)
}
function closeChat(): void {
  openId.value = null
  messages.value = []
  window.clearInterval(poll)
}
onBeforeUnmount(() => window.clearInterval(poll))

async function refreshChat(): Promise<void> {
  if (openId.value == null) return
  try {
    messages.value = await listChat(openId.value)
  } catch (e) {
    toast.err(e)
    closeChat()
  }
}

async function send(): Promise<void> {
  const text = draft.value.trim()
  if (!text || openId.value == null) return
  busy.value = openId.value
  try {
    messages.value = [...messages.value, await sendChat(openId.value, text)]
    draft.value = ''
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = null
  }
}

/**
 * Обе кнопки ниже необратимы и видны живому человеку на том конце, поэтому спрашиваем.
 *
 * Про рейтинг в вопросе сказано не для строгости: отмена отдающей стороной списывает рейтинг
 * (`giver_cancel_penalty`), если не сработала квота честных отмен, а рейтинг посевного видят
 * реальные люди на карточке заявки. Молча тратить его нельзя.
 */
async function askCancel(d: SeedDeal): Promise<void> {
  const what = d.item_title ?? `вещь #${d.item_id}`
  const msg = `Отменить сделку по «${what}»?\n\nБаллы вернутся получателю, вещь — в ленту. Рейтинг аккаунта может просесть: отмена со стороны отдающей штрафуется, если не сработала квота честных отмен.`
  if (!confirm(msg)) return
  await act(d.id, cancelDeal, 'Сделка отменена, баллы вернулись')
}

async function askDispute(d: SeedDeal): Promise<void> {
  const what = d.item_title ?? `вещь #${d.item_id}`
  if (!confirm(`Открыть спор по «${what}»? Сделка замрёт и уйдёт к модератору.`)) return
  await act(d.id, disputeDeal, 'Спор открыт, сделка у модератора')
}

async function act(
  dealId: number,
  fn: (id: number) => Promise<SeedDeal>,
  okText: string,
): Promise<void> {
  busy.value = dealId
  try {
    const next = await fn(dealId)
    deals.value = deals.value.some((d) => d.id === next.id)
      ? deals.value.map((d) => (d.id === next.id ? next : d))
      : [next, ...deals.value]
    incoming.value = incoming.value.filter((i) => i.deal_id !== dealId)
    toast.ok(okText)
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = null
  }
}
</script>

<template>
  <div v-if="loading" class="row"><div class="spinner" /></div>

  <template v-else>
    <section v-if="incoming.length" class="card">
      <h2>Хотят забрать</h2>
      <p class="muted small lead">
        У ответа есть окно: пока вы молчите, человек ждёт, а его баллы заморожены.
      </p>
      <div v-for="r in incoming" :key="r.deal_id" class="req">
        <div>
          <div class="name">{{ r.item_title }}</div>
          <div class="muted small">
            {{ r.requester.name ?? 'Без имени' }} · ★ {{ r.requester.rating.toFixed(1) }} ·
            {{ r.requester.deal_count }} сделок · {{ fmtDate(r.created_at) }}
          </div>
        </div>
        <div class="req__actions">
          <button
            class="btn small"
            type="button"
            :disabled="busy === r.deal_id"
            @click="act(r.deal_id, acceptDeal, 'Договорились — открылся чат')"
          >
            Отдать этому
          </button>
          <button
            class="btn small ghost"
            type="button"
            :disabled="busy === r.deal_id"
            @click="act(r.deal_id, declineDeal, 'Заявка отклонена')"
          >
            Отказать
          </button>
        </div>
      </div>
    </section>

    <section class="card">
      <h2>Активные сделки</h2>
      <p v-if="!live.length" class="muted">Активных сделок нет.</p>
      <div v-for="d in live" :key="d.id" class="deal">
        <div class="deal__head">
          <SeedThumb :src="d.item_photo_url" />
          <div class="deal__title">
            <div class="name">{{ d.item_title ?? `Вещь #${d.item_id}` }}</div>
            <span class="badge" :class="STATUS[d.status].cls">{{ STATUS[d.status].label }}</span>
          </div>
          <div class="deal__actions">
            <button class="btn small ghost" type="button" @click="openChat(d.id)">
              {{ openId === d.id ? 'Свернуть чат' : 'Чат' }}
            </button>
            <button
              v-if="d.status === 'AGREED'"
              class="btn small"
              type="button"
              :disabled="busy === d.id"
              @click="act(d.id, giverConfirm, 'Отмечено: вещь отдана')"
            >
              Я отдала
            </button>
            <!-- Отмена и спор — выходы из застрявшей сделки. До этого их не было вовсе, и
                 пропавший получатель держал вещь и свои баллы до таймаута. -->
            <button
              v-if="d.status === 'AGREED'"
              class="btn small ghost"
              type="button"
              :disabled="busy === d.id"
              @click="askCancel(d)"
            >
              Отменить
            </button>
            <button
              class="btn small ghost"
              type="button"
              :disabled="busy === d.id"
              @click="askDispute(d)"
            >
              Есть проблема
            </button>
          </div>
        </div>

        <div v-if="openId === d.id" class="chat">
          <p v-if="!messages.length" class="muted small">Сообщений пока нет.</p>
          <div
            v-for="m in messages"
            :key="m.id"
            class="msg"
            :class="{ mine: m.sender_id === props.selfId }"
          >
            <img v-if="m.image_url" class="msg__img" :src="m.image_url" alt="" />
            <span v-if="m.text">{{ m.text }}</span>
            <time>{{ fmtDate(m.created_at) }}</time>
          </div>
          <form class="chat__send" @submit.prevent="send">
            <input
              v-model="draft"
              maxlength="1000"
              placeholder="Написать получателю"
              aria-label="Сообщение"
            />
            <button class="btn small" type="submit" :disabled="busy === d.id || !draft.trim()">
              Отправить
            </button>
          </form>
        </div>
      </div>
    </section>

    <section v-if="done.length" class="card">
      <h2>Закрытые</h2>
      <div v-for="d in done" :key="d.id" class="closed">
        <span class="name">{{ d.item_title ?? `Вещь #${d.item_id}` }}</span>
        <span class="badge" :class="STATUS[d.status].cls">{{ STATUS[d.status].label }}</span>
        <span class="muted small">{{ fmtDate(d.created_at) }}</span>
      </div>
    </section>
  </template>
</template>

<style scoped>
h2 {
  margin: 0 0 8px;
  font-size: 16px;
}
.lead {
  margin: 0 0 14px;
}
.name {
  font-weight: 600;
}

.req,
.deal {
  border-top: 1px solid var(--line);
  padding: 14px 0;
}
.req {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}
.req__actions,
.deal__actions {
  display: flex;
  gap: 8px;
}
/* Телефон: в строке сделки теперь до четырёх кнопок (чат, «Я отдала», отмена, спор) — без
   переноса они выдавливали заголовок вещи в нечитаемый огрызок. Кнопки уходят на свою строку и
   тянутся во всю ширину: попасть пальцем в узкую «Отменить» рядом с «Я отдала» — так и
   отменяют не то. */
@media (max-width: 720px) {
  .req__actions,
  .deal__actions {
    flex-wrap: wrap;
    width: 100%;
  }
  .req__actions > *,
  .deal__actions > * {
    flex: 1 1 auto;
    min-height: 40px;
  }
  .deal__title {
    min-width: 0;
    flex-basis: 100%;
  }
}
.deal__head {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.deal__title {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: 1;
  min-width: 180px;
  flex-wrap: wrap;
}

.chat {
  margin-top: 12px;
  padding: 12px;
  background: var(--surface-sunk);
  border-radius: var(--r-md);
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 340px;
  overflow-y: auto;
}
.msg {
  align-self: flex-start;
  max-width: 78%;
  background: var(--surface);
  border-radius: var(--r-md);
  padding: 8px 11px;
  font-size: 14px;
}
/* Свои сообщения справа — иначе в чате от чужого имени легко перепутать, кто что написал. */
.msg.mine {
  align-self: flex-end;
  background: var(--accent-tint);
}
.msg__img {
  display: block;
  max-width: 200px;
  border-radius: var(--r-sm);
  margin-bottom: 6px;
}
.msg time {
  display: block;
  margin-top: 3px;
  font-size: 11px;
  color: var(--muted);
}
.chat__send {
  display: flex;
  gap: 8px;
  position: sticky;
  bottom: 0;
}
.chat__send input {
  flex: 1;
}

.closed {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
  border-top: 1px solid var(--line);
  flex-wrap: wrap;
}
</style>
