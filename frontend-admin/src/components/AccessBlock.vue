<script setup lang="ts">
/**
 * Блок «Доступ» в карточке пользователя (SWAP 2.0, волна 6, `24-wave6-spec.md` 5.2–5.4).
 *
 * Сроки и тариф видит любой модератор: это нужно поддержке («почему у меня нет образа на мне»).
 * Суммы, расход в рублях, номер платежа ЮKassa и кнопки — только супер-админу (сервер их и не
 * отдаёт модератору). Возврат CRM только считает: деньги возвращают в кабинете ЮKassa (решение
 * владельца 5.8), период отзовёт вебхук или сверка.
 */
import { onMounted, reactive, ref } from 'vue'

import { getUserAccess, grantComp, refundQuote, revokeComp } from '../api/access'
import { fmtDate, rub } from '../lib/format'
import { toast } from '../stores/toast'
import type { AdminAccess, AdminCompIn, AdminPeriod, AdminRefundQuote } from '../types'

const props = defineProps<{ userId: number }>()

const access = ref<AdminAccess | null>(null)
const failed = ref(false)
const busy = ref(false)
const quotes = reactive<Record<number, AdminRefundQuote>>({})
const comp = reactive<Omit<AdminCompIn, 'user_id'>>({
  plan: 'pro',
  days: 30,
  ticket: '',
  reason: 'store_review',
})

const PLAN = { basic: 'Basic', pro: 'Pro' } as const
const SOURCE = { payment: 'оплата', upgrade: 'переход на Pro', comp: 'вручную' } as const
const STATE: Record<AdminPeriod['state'], { label: string; cls: string }> = {
  live: { label: 'идёт', cls: 'green' },
  ahead: { label: 'впереди', cls: 'rose' },
  ended: { label: 'закончился', cls: 'grey' },
  revoked: { label: 'отозван', cls: 'danger' },
}
const REVOKE = {
  refund: 'возврат',
  converted: 'пересчитан в Pro',
  manual: 'вручную',
  deleted: 'аккаунт удалён',
} as const
const REASONS = [
  { key: 'store_review', label: 'Демо для ревью сторов' },
  { key: 'downtime', label: 'Компенсация простоя' },
  { key: 'support', label: 'Поддержка' },
] as const

async function load(): Promise<void> {
  try {
    access.value = await getUserAccess(props.userId)
    failed.value = false
  } catch (e) {
    failed.value = true
    toast.err(e)
  }
}
onMounted(load)

async function quote(p: AdminPeriod): Promise<void> {
  try {
    quotes[p.id] = await refundQuote(p.id)
  } catch (e) {
    toast.err(e)
  }
}

async function revoke(p: AdminPeriod): Promise<void> {
  if (!confirm(`Отозвать ручной ${PLAN[p.plan]} до ${fmtDate(p.ends_at)}?`)) return
  busy.value = true
  try {
    await revokeComp(p.id)
    toast.ok('Отозван')
    await load()
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function give(): Promise<void> {
  if (comp.ticket.trim().length < 3) {
    toast.err(new Error('Номер обращения — от 3 символов'))
    return
  }
  busy.value = true
  try {
    await grantComp({ user_id: props.userId, ...comp, ticket: comp.ticket.trim() })
    toast.ok(`${PLAN[comp.plan]} на ${comp.days} дн. выдан`)
    comp.ticket = ''
    await load()
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

function copy(text: string): void {
  void navigator.clipboard?.writeText(text).then(() => toast.ok('Номер платежа скопирован'))
}
</script>

<template>
  <h2 class="section">Доступ</h2>
  <div v-if="failed" class="empty">Не удалось загрузить доступ.</div>
  <div v-else-if="!access" class="row"><div class="spinner" /></div>
  <div v-else class="card acc">
    <div class="acc-head">
      <strong v-if="access.plan === 'free'">Бесплатный доступ</strong>
      <strong v-else>{{ PLAN[access.plan] }} до {{ fmtDate(access.period_end!) }}</strong>
      <span v-if="access.next_plan" class="muted">
        · потом {{ PLAN[access.next_plan] }} до {{ fmtDate(access.next_period_end!) }}
      </span>
      <span class="muted"> · пакеты примерок: {{ access.tryon_wallet }}</span>
    </div>

    <div v-if="access.usage" class="muted acc-usage">
      Этот срок: образ на ней {{ access.usage.look }} из {{ access.usage.look_total }} · примерки
      {{ access.usage.tryon }} из {{ access.usage.tryon_total }} · Нить {{ access.usage.stylist }} ·
      видео {{ access.usage.video }} · мудборд {{ access.usage.mood }}
      <template v-if="access.usage.spent_rub != null">
        · платных вызовов {{ access.usage.paid_calls }}, расход {{ rub(access.usage.spent_rub) }}
      </template>
    </div>

    <table v-if="access.periods.length" class="acc-table">
      <thead>
        <tr>
          <th>Тариф</th>
          <th>Срок</th>
          <th>Откуда</th>
          <th>Состояние</th>
          <th v-if="access.can_manage">Сумма</th>
          <th v-if="access.can_manage" />
        </tr>
      </thead>
      <tbody>
        <template v-for="p in access.periods" :key="p.id">
          <tr>
            <td>{{ PLAN[p.plan] }}</td>
            <td>
              {{ fmtDate(p.starts_at) }} – {{ fmtDate(p.ends_at) }}
              <span v-if="p.ends_at_original" class="muted">(было до {{ fmtDate(p.ends_at_original) }})</span>
            </td>
            <td>
              {{ SOURCE[p.source] }}<span v-if="p.ticket" class="muted"> · {{ p.ticket }}</span>
            </td>
            <td>
              <span class="badge" :class="STATE[p.state].cls">{{ STATE[p.state].label }}</span>
              <span v-if="p.revoke_reason" class="muted"> {{ REVOKE[p.revoke_reason] }}</span>
            </td>
            <td v-if="access.can_manage">{{ p.amount_rub != null ? rub(p.amount_rub) : '—' }}</td>
            <td v-if="access.can_manage" class="acc-actions">
              <button
                v-if="
                  p.source !== 'comp' &&
                  (p.state !== 'revoked' || p.revoke_reason === 'converted') &&
                  p.amount_rub != null
                "
                class="btn small ghost"
                type="button"
                @click="quote(p)"
              >
                Посчитать возврат
              </button>
              <button
                v-if="p.source === 'comp' && p.state !== 'revoked'"
                class="btn small ghost"
                type="button"
                :disabled="busy"
                @click="revoke(p)"
              >
                Отозвать
              </button>
            </td>
          </tr>
          <tr v-if="quotes[p.id]" class="acc-quote">
            <td :colspan="access.can_manage ? 6 : 4">
              <strong>Вернуть {{ rub(quotes[p.id].amount_rub) }}</strong>
              <span class="muted">
                <template v-if="quotes[p.id].full"> · платных вызовов не было, возврат полный</template>
                <template v-else>
                  · {{ rub(quotes[p.id].price_rub) }} × {{ quotes[p.id].days_left }} дн. / 30 − расход
                  {{ rub(quotes[p.id].spent_rub) }} ({{ quotes[p.id].paid_calls }} вызовов)
                </template>
                <template v-if="quotes[p.id].already_refunded_rub">
                  · уже возвращено {{ rub(quotes[p.id].already_refunded_rub) }}
                </template>
              </span>
              <div v-if="quotes[p.id].converted_into_id" class="muted">
                Дни этого Basic пересчитаны в Pro #{{ quotes[p.id].converted_into_id }}: возврат срежет
                их с Pro.
              </div>
              <div v-if="quotes[p.id].yookassa_id" class="acc-yk">
                Платёж в кабинете ЮKassa:
                <button class="mono link" type="button" @click="copy(quotes[p.id].yookassa_id!)">
                  {{ quotes[p.id].yookassa_id }}
                </button>
                <span class="muted">— возврат делается там, период отзовётся сам.</span>
              </div>
            </td>
          </tr>
        </template>
      </tbody>
    </table>
    <div v-else class="muted">Сроков не было.</div>

    <form v-if="access.can_manage" class="acc-comp" @submit.prevent="give">
      <strong>Выдать период вручную</strong>
      <select v-model="comp.plan" aria-label="Тариф">
        <option value="basic">Basic</option>
        <option value="pro">Pro</option>
      </select>
      <label class="days">
        <span class="muted">Дней</span>
        <input v-model.number="comp.days" type="number" min="1" max="30" />
      </label>
      <select v-model="comp.reason" aria-label="Причина">
        <option v-for="r in REASONS" :key="r.key" :value="r.key">{{ r.label }}</option>
      </select>
      <input v-model="comp.ticket" placeholder="Номер обращения" maxlength="64" aria-label="Номер обращения" />
      <button class="btn small" type="submit" :disabled="busy">Выдать</button>
    </form>
  </div>
</template>

<style scoped>
.acc { display: grid; gap: 12px; }
.acc-head { font-size: 15px; }
.acc-usage { font-size: 13px; }
.acc-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.acc-table th { text-align: left; font-weight: 600; color: var(--muted, #6b5e64); padding: 6px 8px 6px 0; }
.acc-table td { padding: 8px 8px 8px 0; border-top: 1px solid var(--line, #e6d6dc); vertical-align: top; }
.acc-actions { text-align: right; white-space: nowrap; }
.acc-quote td { border-top: none; padding-top: 0; }
.acc-yk { margin-top: 4px; }
.link { background: none; border: none; padding: 0; color: inherit; text-decoration: underline; cursor: pointer; }
.acc-comp { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding-top: 8px; border-top: 1px solid var(--line, #e6d6dc); }
.acc-comp input[type='number'] { width: 64px; }
.days { display: flex; align-items: center; gap: 6px; }
</style>
