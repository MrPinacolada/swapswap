<script setup lang="ts">
/**
 * «Деньги» → «Доступ» (SWAP 2.0, волна 6, `24-wave6-spec.md` 5.5): выручка по Basic, Pro и
 * пакетам за месяц, платящие сейчас, доля продливших (главная цифра «костыльной подписки»: без
 * автопродления срок оплачивают заново), маржа тарифа и доход года против лимита НПД 2,4 млн ₽.
 * Ручные периоды (демо для ревью, компенсации) не считаются ни выручкой, ни платящими.
 */
import { computed, ref, watch } from 'vue'

import { getMoneyAccess } from '../../api/access'
import { currentMonth, int, monthLabel, monthsBack, pct, rub } from '../../lib/money'
import type { AccessMoney } from '../../types'
import AsyncBlock from '../ui/AsyncBlock.vue'
import Section from '../ui/Section.vue'
import StatCard from '../ui/StatCard.vue'
import { useBlock } from '../ui/useBlock'

const month = ref(currentMonth())
const block = useBlock<AccessMoney>(() => getMoneyAccess(month.value))
watch(month, () => void block.load(), { immediate: true })

const NAMES = { basic: 'Basic', pro: 'Pro', packs: 'Пакеты примерок' } as const
const renewedPct = computed(() => {
  const d = block.data
  return d && d.ended ? (d.renewed * 100) / d.ended : null
})
</script>

<template>
  <label class="month">
    <span class="muted">Месяц</span>
    <select v-model="month" aria-label="Месяц">
      <option v-for="m in monthsBack(currentMonth(), 12)" :key="m" :value="m">{{ monthLabel(m) }}</option>
    </select>
  </label>

  <AsyncBlock :block="block" skeleton="kpi">
    <template v-if="block.data">
      <div class="grid">
        <StatCard
          label="Продлили"
          :value="renewedPct == null ? '—' : pct(renewedPct)"
          :sub="`${block.data.renewed} из ${block.data.ended} кончившихся сроков`"
          explain="Новый срок оплачен не позже чем через 3 дня после конца прежнего. Автопродления нет, поэтому это главная цифра доступа."
          hero
        />
        <StatCard label="Basic сейчас" :value="int(block.data.live_basic)" :sub="`вперёд оплачено: ${block.data.paid_ahead}`" />
        <StatCard label="Pro сейчас" :value="int(block.data.live_pro)" :sub="`переходов на Pro за месяц: ${block.data.upgrades}`" />
        <StatCard
          label="Доход года по НПД"
          :value="pct(block.data.npd_pct)"
          :sub="`${rub(block.data.npd_income_rub)} из ${rub(block.data.npd_limit_rub)} за ${block.data.npd_year}`"
          :tone="block.data.npd_pct >= 90 ? 'bad' : block.data.npd_pct >= 75 ? 'warn' : undefined"
        />
      </div>

      <Section title="Выручка" :meta="monthLabel(block.data.month)">
        <table class="t">
          <thead>
            <tr><th>Продукт</th><th>Оплат</th><th>Выручка</th><th>Возвраты</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in block.data.revenue" :key="r.product">
              <td>{{ NAMES[r.product] }}</td>
              <td>{{ int(r.payments) }}</td>
              <td>{{ rub(r.revenue_rub) }}</td>
              <td>{{ r.refunded_rub ? rub(r.refunded_rub) : '—' }}</td>
            </tr>
          </tbody>
        </table>
      </Section>

      <Section
        title="Маржа тарифа"
        meta="сроки за 90 дней"
        explain="Цена после НПД 4 % и эквайринга (≈ 0,925 с рубля) минус средний расход платных вызовов за срок."
      >
        <table class="t">
          <thead>
            <tr><th>Тариф</th><th>Сроков</th><th>Расход за срок</th><th>Чистая цена</th><th>Маржа</th></tr>
          </thead>
          <tbody>
            <tr v-for="m in block.data.margins" :key="m.plan">
              <td>{{ m.plan === 'pro' ? 'Pro' : 'Basic' }}</td>
              <td>{{ int(m.periods) }}</td>
              <td>{{ rub(m.avg_spend_rub) }}</td>
              <td>{{ rub(m.net_price_rub) }}</td>
              <td :class="{ bad: m.margin_rub < 0 }">{{ rub(m.margin_rub) }}</td>
            </tr>
          </tbody>
        </table>
      </Section>
    </template>
  </AsyncBlock>
</template>

<style scoped>
.month { display: inline-flex; align-items: center; gap: 8px; margin-bottom: var(--s-4, 16px); }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: var(--s-3, 12px); margin-bottom: var(--s-4, 16px); }
.t { width: 100%; border-collapse: collapse; font-size: 14px; }
.t th { text-align: left; font-weight: 600; color: var(--muted, #6b5e64); padding: 6px 8px 6px 0; }
.t td { padding: 8px 8px 8px 0; border-top: 1px solid var(--line, #e6d6dc); font-variant-numeric: tabular-nums; }
.bad { color: var(--danger, #b3261e); }
</style>
