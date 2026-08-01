<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { getDeal, removeChatPhoto, resolveDeal, resolvePostDispute } from '../api/deals'
import { DEAL_STATUS, fmtDate } from '../lib/format'
import { toast } from '../stores/toast'
import type { AdminDealDetail } from '../types'

const route = useRoute()
const router = useRouter()
const dealId = Number(route.params.id)
const deal = ref<AdminDealDetail | null>(null)
const loading = ref(true)
const busy = ref(false)

async function load(): Promise<void> {
  loading.value = true
  try {
    deal.value = await getDeal(dealId)
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function resolve(outcome: 'giver' | 'receiver'): Promise<void> {
  const msg =
    outcome === 'giver'
      ? 'Решить в пользу отдающего? Вещь считается переданной, отдающему начисляются баллы.'
      : 'Решить в пользу забирающего? Возврат баллов + штраф рейтингу отдающего.'
  if (!confirm(msg)) return
  busy.value = true
  try {
    await resolveDeal(dealId, outcome)
    toast.ok('Спор разрешён')
    void router.push('/deals')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

// D-59: вердикт по пост-спору (сделка остаётся COMPLETED; деньги двигаются только при фроде).
async function resolvePost(outcome: 'REJECTED' | 'FRAUD_CONFIRMED'): Promise<void> {
  const msg =
    outcome === 'FRAUD_CONFIRMED'
      ? 'Подтвердить обман? Отдающему: списание баллов (до нуля), штраф рейтинга и временный бан. Получателю вернутся баллы.'
      : 'Отклонить пост-спор? Баллы и рейтинг не изменятся, повторно открыть спор будет нельзя.'
  if (!confirm(msg)) return
  busy.value = true
  try {
    await resolvePostDispute(dealId, outcome)
    toast.ok('Пост-спор рассмотрен')
    void router.push('/deals')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

function author(senderId: number | null): string {
  if (senderId === null) return 'Система'
  if (deal.value && senderId === deal.value.giver.id) return deal.value.giver.name ?? 'Отдающий'
  return deal.value?.receiver.name ?? 'Забирающий'
}

/** D-80: почему фото вообще показаны. Формулировка утвердительная — модератор должен видеть не
 *  «фото не грузятся», а на каком основании он их смотрит (и что этот просмотр в журнале). */
const TRIGGER_LABEL: Record<string, string> = {
  dispute: 'открыт спор',
  post_dispute: 'открыт пост-спор',
  report: 'есть жалоба по этой сделке',
}

// Якорь из жалобы (?msg=123): подсвечиваем нужное сообщение и прокручиваем к нему, иначе
// модератор ищет кадр глазами в переписке на восемьдесят реплик.
const anchorId = Number(route.query.msg) || null

async function removePhoto(messageId: number): Promise<void> {
  if (
    !confirm(
      'Удалить фото из этого сообщения? Само сообщение и подпись останутся — на месте кадра ' +
        'будет отметка об удалении. Действие необратимо.',
    )
  )
    return
  busy.value = true
  try {
    await removeChatPhoto(messageId)
    toast.ok('Фото удалено')
    await load()
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="page-head">
    <h1>Спор · сделка #{{ dealId }}</h1>
    <RouterLink class="btn ghost link" to="/deals">← К спорам</RouterLink>
  </div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <template v-else-if="deal">
    <div class="card summary">
      <img v-if="deal.item_photo_url" :src="deal.item_photo_url" class="hero" alt="" />
      <div v-else class="hero" />
      <div class="info">
        <h2>{{ deal.item_title }}</h2>
        <div class="muted">Отдаёт: <strong>{{ deal.giver.name ?? '—' }}</strong> · #{{ deal.giver.id }}</div>
        <div class="muted">Забирает: <strong>{{ deal.receiver.name ?? '—' }}</strong> · #{{ deal.receiver.id }}</div>
        <span class="badge danger">{{ DEAL_STATUS[deal.status] }}</span>
      </div>
    </div>

    <h2 class="chat-title">Переписка</h2>
    <!-- D-80: почему фото видны (или почему нет). Каждый такой просмотр пишется в журнал —
         говорим об этом прямо, чтобы доступ к чужой переписке не выглядел рутиной. -->
    <p class="access muted">
      <template v-if="deal.photo_access_trigger">
        Фото открыты: {{ TRIGGER_LABEL[deal.photo_access_trigger] ?? deal.photo_access_trigger }}.
        Просмотр записан в журнал.
      </template>
      <template v-else>
        Фото скрыты: по этой сделке нет ни спора, ни жалобы. Они откроются, когда появится повод.
      </template>
    </p>
    <div class="card chat">
      <div v-if="!deal.messages.length" class="empty">Сообщений нет.</div>
      <div
        v-for="m in deal.messages"
        :key="m.id"
        class="msg"
        :class="{
          sys: m.sender_id === null,
          mine: m.sender_id === deal.giver.id,
          anchor: m.id === anchorId,
        }"
      >
        <div class="who">
          {{ author(m.sender_id) }}<span class="ts muted"> · {{ fmtDate(m.created_at) }}</span>
          <span v-if="m.id === anchorId" class="badge danger anchor-tag">жалоба на это</span>
        </div>

        <template v-if="m.image_status === 'ready' && m.image_url">
          <!-- Прямая presigned-ссылка на наш S3, без проксирования через админку. no-referrer:
               подпись живёт в query, и она не должна утечь в Referer при переходе. -->
          <a :href="m.image_url" target="_blank" rel="noreferrer noopener">
            <img :src="m.image_url" class="shot" alt="Фото из переписки" />
          </a>
          <button class="btn ghost tiny" type="button" :disabled="busy" @click="removePhoto(m.id)">
            Удалить фото
          </button>
        </template>
        <div v-else-if="m.image_status === 'hidden'" class="stub">
          Фото есть, но показывать его нет основания.
        </div>
        <div v-else-if="m.image_status === 'removed'" class="stub">Изображение удалено.</div>

        <div v-if="m.text" class="txt">{{ m.text }}</div>
      </div>
    </div>

    <!-- D-59: открытый пост-спор — причина получателя + два вердикта. -->
    <template v-if="deal.post_dispute_opened_at && !deal.post_dispute_resolved_at">
      <div class="card post-dispute">
        <h2>Пост-спор: вещь не получена</h2>
        <p class="muted">
          Открыт {{ fmtDate(deal.post_dispute_opened_at) }} · сделка была закрыта автоматически
          (72ч без «Я забрала»)
        </p>
        <p class="reason">{{ deal.post_dispute_reason }}</p>
      </div>
      <div class="resolve">
        <button class="btn give" type="button" :disabled="busy" @click="resolvePost('REJECTED')">
          Отклонить
        </button>
        <button
          class="btn danger"
          type="button"
          :disabled="busy"
          @click="resolvePost('FRAUD_CONFIRMED')"
        >
          Подтверждён обман
        </button>
      </div>
    </template>
    <div v-else-if="deal.status === 'DISPUTED'" class="resolve">
      <button class="btn give" type="button" :disabled="busy" @click="resolve('giver')">
        В пользу отдающего
      </button>
      <button class="btn danger" type="button" :disabled="busy" @click="resolve('receiver')">
        В пользу забирающего
      </button>
    </div>
    <p v-else class="muted">
      Сделка в статусе «{{ DEAL_STATUS[deal.status] }}» — действий не требуется.
    </p>
  </template>
  <!-- QS-L23 (B-65): fetch failed (not loading, no deal) → show a recover card, not a blank body. -->
  <div v-else class="card empty">Не удалось загрузить сделку. Попробуй обновить страницу.</div>
</template>

<style scoped>
.link {
  text-decoration: none;
}
.summary {
  display: flex;
  gap: 18px;
  padding: 18px;
  margin-bottom: 24px;
}
.hero {
  width: 140px;
  height: 140px;
  border-radius: var(--r-md);
  object-fit: cover;
  background: var(--surface-sunk);
  flex: 0 0 auto;
}
.info {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.info .badge {
  align-self: flex-start;
  margin-top: 4px;
}
.chat-title {
  margin-bottom: 12px;
}
.chat {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.msg {
  max-width: 80%;
  padding: 10px 14px;
  border-radius: var(--r-md);
  background: var(--surface-sunk);
  align-self: flex-start;
}
.msg.mine {
  align-self: flex-end;
  background: #f3dde4;
}
.msg.sys {
  align-self: center;
  background: transparent;
  border: 1px dashed var(--line);
  color: var(--muted);
  font-size: 13px;
}
.who {
  font-size: 12px;
  font-weight: 700;
  margin-bottom: 3px;
}
.access {
  margin: -6px 0 12px;
  font-size: 13px;
}
/* Кадр в транскрипте — миниатюра: модератор просматривает переписку, а не листает галерею.
   Полный размер — по клику, в новой вкладке. */
.shot {
  display: block;
  max-width: 240px;
  max-height: 200px;
  border-radius: var(--r-md);
  object-fit: cover;
  margin: 4px 0 6px;
}
.stub {
  margin: 4px 0 6px;
  padding: 10px 12px;
  border: 1px dashed var(--line);
  border-radius: var(--r-md);
  color: var(--muted);
  font-size: 13px;
}
.tiny {
  padding: 4px 10px;
  font-size: 12px;
}
/* Сообщение, на которое пожаловались: обводка, а не заливка — заливка спорит с «моё/чужое». */
.msg.anchor {
  outline: 2px solid var(--danger);
  outline-offset: 2px;
}
.anchor-tag {
  margin-left: 8px;
  font-weight: 600;
}
.ts {
  font-weight: 400;
}
.resolve {
  display: flex;
  gap: 12px;
  margin-top: 24px;
}
.post-dispute {
  margin-top: 24px;
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.reason {
  padding: 10px 14px;
  border-radius: var(--r-md);
  background: var(--surface-sunk);
  white-space: pre-wrap;
}
</style>
