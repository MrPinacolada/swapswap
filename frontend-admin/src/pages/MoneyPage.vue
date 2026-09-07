<script setup lang="ts">
import { computed, defineAsyncComponent } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import PageHeader from '../components/ui/PageHeader.vue'
import SubNav from '../components/ui/SubNav.vue'
import type { SubNavItem } from '../components/ui/contracts'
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
} as const
const view = computed(() => views[tab.value as keyof typeof views])

/** «Сводка» активна и на `/money`, и на `/money/summary` — SubNav сравнивает путь точно. */
const activeKey = computed(() => tab.value)
</script>

<template>
  <PageHeader
    title="Деньги"
    subtitle="Сколько стоит SWAP: привлечение, постоянные, фичи по месяцам и часы — настоящая себестоимость."
  />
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
</style>
