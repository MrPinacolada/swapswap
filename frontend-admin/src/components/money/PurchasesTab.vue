<script setup lang="ts">
/**
 * «Деньги» → «Покупки» (владелец 26.10): кто что купил — пакеты примерок и доступ на 30 дней, за
 * месяц по Москве. Человек — id со ссылкой на карточку и маска номера «***45», полного номера нет.
 * Только супер-админу: суммы по конкретным людям (ручка отвечает 403 остальным).
 */
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { getMoneyPurchases } from '../../api/access'
import { currentMonth, int, monthLabel, monthsBack, rub } from '../../lib/money'
import { auth } from '../../stores/auth'
import type { PurchaseKind, Purchases } from '../../types'
import AsyncBlock from '../ui/AsyncBlock.vue'
import Section from '../ui/Section.vue'
import { useBlock } from '../ui/useBlock'
import CsvButton from './CsvButton.vue'

const month = ref(currentMonth())
const kind = ref<PurchaseKind>('all')
const page = ref(1)
const block = useBlock<Purchases>(() => getMoneyPurchases(month.value, kind.value, page.value))
watch([month, kind], () => {
  page.value = 1
  void block.load()
})
watch(page, () => void block.load(), { immediate: true })

const KINDS: { key: PurchaseKind; label: string }[] = [
  { key: 'all', label: 'Всё' },
  { key: 'packs', label: 'Пакеты примерок' },
  { key: 'access', label: 'Доступ на 30 дней' },
]
const pages = computed(() => {
  const d = block.data
  return d ? Math.max(1, Math.ceil(d.total / d.limit)) : 1
})
const csvPath = computed(() => `/admin/money/purchases/export.csv?month=${month.value}&kind=${kind.value}`)

function when(iso: string): string {
  return new Date(iso).toLocaleString('ru-RU', {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
}
</script>

<template>
  <p v-if="!auth.isSuperadmin" class="muted">Покупки по людям видит только супер-админ.</p>
  <template v-else>
    <div class="bar">
      <label class="field">
        <span class="muted">Месяц</span>
        <select v-model="month" aria-label="Месяц">
          <option v-for="m in monthsBack(currentMonth(), 12)" :key="m" :value="m">{{ monthLabel(m) }}</option>
        </select>
      </label>
      <label class="field">
        <span class="muted">Что</span>
        <select v-model="kind" aria-label="Что купили">
          <option v-for="k in KINDS" :key="k.key" :value="k.key">{{ k.label }}</option>
        </select>
      </label>
      <CsvButton :path="csvPath" :filename="`swap-purchases-${month}.csv`" />
    </div>

    <AsyncBlock :block="block" skeleton="table">
      <template v-if="block.data">
        <Section
          title="Покупки"
          :meta="`${int(block.data.paid)} оплачено на ${rub(block.data.paid_rub)}${block.data.refunded_rub ? ` · возвращено ${rub(block.data.refunded_rub)}` : ''}`"
          explain="Все платежи месяца под фильтром, новые сверху: «Ожидает» — человек открыл оплату и не завершил, «Отменён» — платёж не прошёл. Оплачено — оплаченные и затем возвращённые; возвраты показаны отдельно."
        >
          <div v-if="!block.data.rows.length" class="empty">За месяц покупок нет.</div>
          <table v-else class="t">
            <thead>
              <tr>
                <th>Когда</th><th>Кто</th><th>Что</th><th>Сумма</th><th>Канал</th><th>Статус</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in block.data.rows" :key="`${r.created_at}-${r.user_id}-${r.product_key}`">
                <td>{{ when(r.created_at) }}</td>
                <td>
                  <RouterLink :to="`/users/${r.user_id}`">#{{ r.user_id }}</RouterLink>
                  <span class="muted"> {{ r.phone_mask }}</span>
                </td>
                <td>{{ r.product }}</td>
                <td>
                  {{ rub(r.amount_rub) }}
                  <span v-if="r.refunded_rub" class="bad"> −{{ rub(r.refunded_rub) }}</span>
                </td>
                <td>{{ r.channel }}</td>
                <td :class="{ muted: r.status !== 'Оплачен' }">{{ r.status }}</td>
              </tr>
            </tbody>
          </table>
          <div v-if="pages > 1" class="pager">
            <button class="btn small ghost" type="button" :disabled="page <= 1" @click="page -= 1">Назад</button>
            <span class="muted">{{ page }} из {{ pages }}</span>
            <button class="btn small ghost" type="button" :disabled="page >= pages" @click="page += 1">Дальше</button>
          </div>
        </Section>
      </template>
    </AsyncBlock>
  </template>
</template>

<style scoped>
.bar { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s-3, 12px); margin-bottom: var(--s-4, 16px); }
.field { display: inline-flex; align-items: center; gap: 8px; }
.t { width: 100%; border-collapse: collapse; font-size: 14px; }
.t th { text-align: left; font-weight: 600; color: var(--muted, #6b5e64); padding: 6px 8px 6px 0; }
.t td { padding: 8px 8px 8px 0; border-top: 1px solid var(--line, #e6d6dc); font-variant-numeric: tabular-nums; }
.bad { color: var(--danger, #b3261e); }
.empty { color: var(--muted, #6b5e64); padding: 8px 0; }
.pager { display: flex; align-items: center; gap: var(--s-3, 12px); margin-top: var(--s-3, 12px); }
</style>
