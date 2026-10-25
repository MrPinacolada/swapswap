<script setup lang="ts">
/**
 * «Деньги» → «Бюджеты» (SWAP 2.0, волна 7, `27-wave7-spec.md` 4.3): сколько тарифы реально тратят
 * против заложенного в них (`entitlements.LIMITS`), чтобы видеть, окупается ли Basic за 399 ₽ и Pro
 * за 699 ₽. Агрегат без ПД: разбивки по людям нет. Маржа грубая, до налога и комиссии; точная — во
 * вкладке «Доступ».
 */
import { ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { getMoneyBudgets } from '../../api/access'
import { currentMonth, int, monthLabel, monthsBack, pct, rub } from '../../lib/money'
import type { BudgetPlan, BudgetsMoney } from '../../types'
import AsyncBlock from '../ui/AsyncBlock.vue'
import Section from '../ui/Section.vue'
import { useBlock } from '../ui/useBlock'

const month = ref(currentMonth())
const block = useBlock<BudgetsMoney>(() => getMoneyBudgets(month.value))
watch(month, () => void block.load(), { immediate: true })

const PLAN: Record<BudgetPlan['plan'], string> = { free: 'Бесплатный', basic: 'Basic', pro: 'Pro' }
const PART: Record<string, string> = {
  look: 'Образ на ней',
  new_item: 'Новые вещи на ней',
  tryon: 'Примерки',
  tryon_sign: 'Образ под знак',
  video: 'Видео образа',
  stylist: 'Нить',
  mood: 'Мудборд',
}

function meta(p: BudgetPlan): string {
  if (!p.people) return 'трат нет'
  const head = `${int(p.people)} чел. · ${rub(p.cost_per_person_rub)} на человека`
  return p.price_rub == null ? head : `${head} · цена ${rub(p.price_rub)}`
}
</script>

<template>
  <label class="month">
    <span class="muted">Месяц</span>
    <select v-model="month" aria-label="Месяц">
      <option v-for="m in monthsBack(currentMonth(), 12)" :key="m" :value="m">{{ monthLabel(m) }}</option>
    </select>
  </label>

  <AsyncBlock :block="block" skeleton="table">
    <template v-if="block.data">
      <Section
        v-for="p in block.data.plans"
        :key="p.plan"
        :title="PLAN[p.plan]"
        :meta="meta(p)"
        explain="«Потрачено из заложенного» — для частей с потолком в кредитах на период: образ, новые вещи, примерки. «Упёрлись» — доля людей, потративших всю часть или получивших отказ по лимиту в этом месяце. У бесплатного потолок зависит от её вещей, поэтому заложенного у него нет."
      >
        <p v-if="p.margin_rub != null" class="margin" :class="{ bad: p.margin_rub < 0 }">
          Цена минус расход на человека: {{ rub(p.margin_rub) }} (до налога и комиссии)
        </p>
        <div v-if="!p.parts.length" class="empty">За месяц трат нет.</div>
        <table v-else class="t">
          <thead>
            <tr>
              <th>Часть</th><th>Людей</th><th>Кредитов</th><th>Потрачено из заложенного</th>
              <th>Упёрлись</th><th>Расход</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="x in p.parts" :key="x.part">
              <td>{{ PART[x.part] ?? x.part }}</td>
              <td>{{ int(x.people) }}</td>
              <td>{{ int(x.credits) }}</td>
              <td>{{ x.avg_used_pct == null ? '—' : pct(x.avg_used_pct) }}</td>
              <td :class="{ warn: (x.capped_pct ?? 0) >= 50 }">
                {{ x.capped_pct == null ? '—' : pct(x.capped_pct) }}
              </td>
              <td>{{ rub(x.cost_rub) }}</td>
            </tr>
          </tbody>
        </table>
      </Section>
      <p class="muted foot">
        Курс {{ block.data.usd_rub.toFixed(2) }} ₽ за доллар.
        <RouterLink :to="{ path: '/money/features', query: { month: block.data.month } }">
          Расход по фичам за {{ monthLabel(block.data.month) }} ›
        </RouterLink>
      </p>
    </template>
  </AsyncBlock>
</template>

<style scoped>
.month { display: inline-flex; align-items: center; gap: 8px; margin-bottom: var(--s-4, 16px); }
.margin { margin: 0 0 8px; font-weight: 600; font-variant-numeric: tabular-nums; }
.t { width: 100%; border-collapse: collapse; font-size: 14px; }
.t th { text-align: left; font-weight: 600; color: var(--muted, #6b5e64); padding: 6px 8px 6px 0; }
.t td { padding: 8px 8px 8px 0; border-top: 1px solid var(--line, #e6d6dc); font-variant-numeric: tabular-nums; }
.bad { color: var(--danger, #b3261e); }
.warn { color: var(--warn, #9a5b00); font-weight: 600; }
.foot { margin-top: var(--s-4, 16px); font-size: 13px; }
</style>
