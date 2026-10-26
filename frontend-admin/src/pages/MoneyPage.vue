<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import PageHeader from '../components/ui/PageHeader.vue'
import SubNav from '../components/ui/SubNav.vue'
import type { SubNavItem } from '../components/ui/contracts'
import { getMoneyAccess } from '../api/access'
import { moneyBadge } from '../stores/money'

/**
 * D-138: раздел «Деньги» — пять вкладок = пять листов Excel владельца. Вводится только то, что
 * в Excel было синим (три таблицы + «Готовы вложить всего»); всё остальное считает бэк.
 *
 * Вкладки — сегмент пути (`/money/hours`), а не query: на них ссылаются из Сводки и из бейджа в
 * сайдбаре, и ссылка «/money/hours?pending=1» должна открываться сразу нужным видом.
 */
const TABS: { key: string; label: string }[] = [
  { key: 'summary', label: 'Сводка' },
  { key: 'acquisition', label: 'Реклама и офлайн' },
  { key: 'fixed', label: 'Постоянные' },
  { key: 'features', label: 'Фичи' },
  { key: 'hours', label: 'Часы' },
  // Волна 6: доступ на 30 дней — выручка по тарифам, продлившие, маржа, лимит НПД.
  { key: 'access', label: 'Доступ' },
  // Волна 7: расход тарифов против заложенного — окупаются ли Basic и Pro.
  { key: 'budgets', label: 'Бюджеты' },
  // Владелец 26.10: кто что купил — пакеты и доступ по людям (супер-админу).
  { key: 'purchases', label: 'Покупки' },
]

const route = useRoute()
const router = useRouter()
const tab = computed(() => {
  const t = String(route.params.tab ?? 'summary')
  return TABS.some((x) => x.key === t) ? t : 'summary'
})

// Пункты без `to`: SubNav сравнивает путь точно, а «Сводка» живёт и на /money, и на
// /money/summary. Переход делаем сами по `update:modelValue`.
const items = computed<SubNavItem[]>(() =>
  TABS.map((t) => ({
    key: t.key,
    label: t.label,
    badge: t.key === 'hours' && moneyBadge.pendingHours > 0 ? moneyBadge.pendingHours : undefined,
  })),
)
function go(k: string): void {
  void router.push(k === 'summary' ? '/money' : `/money/${k}`)
}

const views = {
  summary: defineAsyncComponent(() => import('../components/money/SummaryTab.vue')),
  acquisition: defineAsyncComponent(() => import('../components/money/AcquisitionTab.vue')),
  fixed: defineAsyncComponent(() => import('../components/money/FixedCostsTab.vue')),
  features: defineAsyncComponent(() => import('../components/money/FeaturesTab.vue')),
  hours: defineAsyncComponent(() => import('../components/money/HoursTab.vue')),
  access: defineAsyncComponent(() => import('../components/money/AccessTab.vue')),
  budgets: defineAsyncComponent(() => import('../components/money/BudgetsTab.vue')),
  purchases: defineAsyncComponent(() => import('../components/money/PurchasesTab.vue')),
} as const
const view = computed(() => views[tab.value as keyof typeof views])

/** «Сводка» активна и на `/money`, и на `/money/summary` — SubNav сравнивает путь точно. */
const activeKey = computed(() => tab.value)

// Волна 6 (5.5, гейт 10): плашка лимита НПД на всех вкладках «Денег» с 75 % дохода года.
const npd = ref<{ pct: number; income: number; limit: number; year: number } | null>(null)
onMounted(() => {
  getMoneyAccess()
    .then((d) => {
      npd.value = { pct: d.npd_pct, income: d.npd_income_rub, limit: d.npd_limit_rub, year: d.npd_year }
    })
    .catch(() => undefined)
})
</script>

<template>
  <PageHeader
    title="Деньги"
    subtitle="Сколько стоит SWAP: привлечение, постоянные, фичи по месяцам и часы — настоящая себестоимость."
  />
  <div v-if="npd && npd.pct >= 75" class="npd" :class="{ hard: npd.pct >= 90 }" role="status">
    Доход по НПД за {{ npd.year }}: {{ npd.income.toLocaleString('ru-RU') }} ₽, это
    {{ Math.round(npd.pct) }} % годового лимита {{ npd.limit.toLocaleString('ru-RU') }} ₽.
  </div>
  <SubNav
    class="tabs"
    :items="items"
    :model-value="activeKey"
    aria-label="Вкладки раздела «Деньги»"
    @update:model-value="go"
  />
  <component :is="view" :key="tab" />
</template>

<style scoped>
.tabs {
  margin-bottom: var(--s-5);
}
.npd {
  margin-bottom: var(--s-4, 16px);
  padding: 10px 14px;
  border-radius: 12px;
  background: color-mix(in srgb, #c98a00 14%, transparent);
  font-size: 14px;
}
.npd.hard {
  background: color-mix(in srgb, #b3261e 14%, transparent);
}
</style>
