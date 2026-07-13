<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { getDeal, resolveDeal } from '../api/deals'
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

function author(senderId: number | null): string {
  if (senderId === null) return 'Система'
  if (deal.value && senderId === deal.value.giver.id) return deal.value.giver.name ?? 'Отдающий'
  return deal.value?.receiver.name ?? 'Забирающий'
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
    <div class="card chat">
      <div v-if="!deal.messages.length" class="empty">Сообщений нет.</div>
      <div
        v-for="m in deal.messages"
        :key="m.id"
        class="msg"
        :class="{ sys: m.sender_id === null, mine: m.sender_id === deal.giver.id }"
      >
        <div class="who">
          {{ author(m.sender_id) }}<span class="ts muted"> · {{ fmtDate(m.created_at) }}</span>
        </div>
        <div class="txt">{{ m.text }}</div>
      </div>
    </div>

    <div v-if="deal.status === 'DISPUTED'" class="resolve">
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
.ts {
  font-weight: 400;
}
.resolve {
  display: flex;
  gap: 12px;
  margin-top: 24px;
}
</style>
